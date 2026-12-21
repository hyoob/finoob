"""
DuckDB storage, reconciliation, and Mark-to-Market valuation engine for Stocks & GSUs.

Tables in `assets` schema:
  - `assets.stock_vests`:          Realized broker vests (deduplicated by `purno`).
  - `assets.stock_unvested`:       Future vesting schedule from broker export or manual edits.
  - `assets.stock_sales`:          Optional manual log of share sales/adjustments.
  - `assets.stock_prices_monthly`: Cached monthly month-end & spot stock/USD/EUR prices from yfinance.
  - `assets.stocks`:               Materialized unified schedule (Realized + Auto-Vested + Unvested)
                                   preserving backwards compatibility for UI & Dashboard projections.

Views:
  - `assets.view_stocks_monthly`:  Monthly Mark-to-Market EUR equity balance (`net_shares_held * month_goog_eur`).
"""

from __future__ import annotations

import datetime
from datetime import timezone
from typing import Any

import duckdb
import pandas as pd

DEFAULT_NET_DEPOSIT_RATIO = 0.50

STOCKS_MONTHLY_VIEW_SQL = """
CREATE OR REPLACE VIEW assets.view_stocks_monthly AS
WITH
    ratio_cfg AS (
        SELECT
            COALESCE(
                (SELECT SUM(shares_deposited) / NULLIF(SUM(gsus_vested), 0.0) FROM assets.stock_vests),
                0.50
            ) AS est_net_ratio
    ),
    unvested_dedup AS (
        SELECT u.*
        FROM assets.stock_unvested u
        WHERE NOT EXISTS (
            SELECT 1
            FROM assets.stock_vests v
            WHERE v.grant_id = u.grant_id
              AND ABS(DATEDIFF('day', CAST(v.vest_date AS DATE), CAST(u.vest_date AS DATE))) <= 5
        )
    ),
    all_vest_events AS (
        SELECT
            CAST(vest_date AS DATE) AS event_date,
            CAST(shares_deposited AS DOUBLE) AS net_shares
        FROM assets.stock_vests
        WHERE vest_date IS NOT NULL
        UNION ALL
        SELECT
            CAST(u.vest_date AS DATE) AS event_date,
            CAST(u.total_gsus AS DOUBLE) * r.est_net_ratio AS net_shares
        FROM unvested_dedup u
        CROSS JOIN ratio_cfg r
        WHERE u.vest_date IS NOT NULL
          AND CAST(u.vest_date AS DATE) <= CURRENT_DATE
    ),
    date_bounds AS (
        SELECT MIN(event_date) AS first_vest_date
        FROM all_vest_events
    ),
    months_series AS (
        SELECT LAST_DAY(CAST(m.month AS DATE)) AS month
        FROM date_bounds b,
        UNNEST(
            generate_series(
                DATE_TRUNC('month', b.first_vest_date),
                DATE_TRUNC('month', CURRENT_DATE),
                INTERVAL 1 MONTH
            )
        ) AS m(month)
        WHERE b.first_vest_date IS NOT NULL
    ),
    monthly_shares AS (
        SELECT
            ms.month,
            COALESCE(
                (SELECT SUM(e.net_shares)
                 FROM all_vest_events e
                 WHERE e.event_date <= LEAST(ms.month, CURRENT_DATE)),
                0.0
            )
            - COALESCE(
                (SELECT SUM(CAST(ss.shares_sold AS DOUBLE))
                 FROM assets.stock_sales ss
                 WHERE ss.sale_date IS NOT NULL
                   AND CAST(ss.sale_date AS DATE) <= LEAST(ms.month, CURRENT_DATE)),
                0.0
            ) AS net_shares_held
        FROM months_series ms
    ),
    priced AS (
        SELECT
            m.month,
            m.net_shares_held,
            COALESCE(
                p.goog_eur,
                LAST_VALUE(p.goog_eur IGNORE NULLS) OVER (
                    ORDER BY m.month
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ),
                (SELECT goog_eur FROM assets.stock_prices_monthly ORDER BY month DESC LIMIT 1)
            ) AS goog_eur
        FROM monthly_shares m
        LEFT JOIN assets.stock_prices_monthly p
            ON CAST(p.month AS DATE) = m.month
    )
SELECT
    month,
    'Stocks' AS account,
    ROUND(GREATEST(net_shares_held, 0.0), 4) AS net_shares_held,
    ROUND(COALESCE(goog_eur, 0.0), 4) AS goog_eur,
    ROUND(GREATEST(net_shares_held, 0.0) * COALESCE(goog_eur, 0.0), 2) AS balance
FROM priced
WHERE net_shares_held > 0
ORDER BY month DESC;
"""

NET_WORTH_VIEW_SQL = """
CREATE OR REPLACE VIEW reporting.view_net_worth AS
WITH
dates_config AS (
    SELECT
        (SELECT CAST(drawdown_date AS DATE) FROM liabilities.dim_mortgage_terms LIMIT 1) AS mortgage_drawdown,
        (SELECT MIN(CAST(valuation_date AS DATE)) FROM assets.dim_property_assets) AS first_property_date,
        (SELECT MIN(CAST(start_date AS DATE)) FROM assets.dim_loans) AS loan_funding
),
loan_source AS (
    SELECT l.loan_id AS account, l.report_month AS month, l.remaining_asset_value AS balance
    FROM assets.view_loan_receivables l
),
mortgage_schedule AS (
    SELECT account, month, balance FROM liabilities.view_mortgage_full_schedule
),
property_source AS (
    SELECT property_name AS account, CAST(valuation_date AS DATE) AS month, valuation_amount AS balance
    FROM assets.dim_property_assets
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY property_name, LAST_DAY(CAST(valuation_date AS DATE))
        ORDER BY CAST(valuation_date AS DATE) DESC
    ) = 1
),
pension_source AS (
    SELECT account, month, balance
    FROM assets.view_pension_monthly
),
stocks_source AS (
    SELECT account, month, balance
    FROM assets.view_stocks_monthly
    UNION ALL
    SELECT
        'Stocks' AS account,
        LAST_DAY(CAST(s.Date AS DATE)) AS month,
        CAST(s.Total_Vested_after_tax AS DOUBLE) AS balance
    FROM assets.stocks s
    WHERE NOT EXISTS (SELECT 1 FROM assets.view_stocks_monthly)
      AND s.Date IS NOT NULL
      AND s.Total_Vested_after_tax IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY LAST_DAY(CAST(s.Date AS DATE))
        ORDER BY CAST(s.Date AS DATE) DESC, s.Total_Vested_GSUs DESC NULLS LAST
    ) = 1
),
earliest_date AS (
    SELECT COALESCE(
        LEAST(
            (SELECT MIN(CAST(date AS DATE)) FROM bank_transactions.transactions),
            (SELECT MIN(CAST(valuation_date AS DATE)) FROM assets.dim_property_assets),
            (SELECT MIN(CAST(start_date AS DATE)) FROM assets.dim_loans),
            (SELECT MIN(CAST(Effective_Date AS DATE)) FROM assets.raw_pension_gsheet),
            (SELECT MIN(CAST(month AS DATE)) FROM assets.view_stocks_monthly)
        ),
        CURRENT_DATE
    ) AS min_dt
),
all_accounts_and_months AS (
    SELECT account, LAST_DAY(CAST(month AS DATE)) AS month
    FROM (
        SELECT DISTINCT t.account_id AS account
        FROM bank_transactions.transactions t
        INNER JOIN accounts.dim_accounts da ON t.account_id = da.account_id
        UNION
        SELECT 'Stocks'
        UNION
        SELECT 'Pension'
        UNION
        SELECT DISTINCT account FROM loan_source
        UNION
        SELECT DISTINCT account FROM mortgage_schedule
        UNION
        SELECT DISTINCT account FROM property_source
    )
    CROSS JOIN UNNEST(
        generate_series(
            (SELECT min_dt FROM earliest_date),
            CURRENT_DATE,
            INTERVAL 1 MONTH
        )
    ) AS m(month)
),
monthly_balance AS (
    SELECT
        aam.account,
        aam.month,
        CASE
            WHEN aam.account = 'Stocks' THEN
                LAST_VALUE(stk.balance IGNORE NULLS) OVER (
                    PARTITION BY aam.account
                    ORDER BY aam.month
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )
            WHEN aam.account IN (SELECT property_name FROM assets.dim_property_assets) THEN
                IF(
                    aam.month >= LAST_DAY(COALESCE(cfg.mortgage_drawdown, cfg.first_property_date)),
                    COALESCE(
                        LAST_VALUE(p.balance IGNORE NULLS) OVER (
                            PARTITION BY aam.account
                            ORDER BY aam.month
                            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                        ),
                        (SELECT valuation_amount FROM assets.dim_property_assets ORDER BY valuation_date ASC LIMIT 1)
                    ),
                    NULL
                )
            WHEN aam.account IN (SELECT mortgage_name FROM liabilities.dim_mortgage_terms) THEN
                IF(
                    aam.month >= LAST_DAY(cfg.mortgage_drawdown),
                    COALESCE(
                        LAST_VALUE(m_sched.balance IGNORE NULLS) OVER (
                            PARTITION BY aam.account
                            ORDER BY aam.month
                            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                        ),
                        (SELECT start_balance * -1 FROM liabilities.dim_mortgage_terms LIMIT 1)
                    ),
                    NULL
                )
            WHEN aam.account IN (SELECT loan_id FROM assets.dim_loans) THEN
                IF(aam.month >= LAST_DAY(cfg.loan_funding), l.balance, NULL)
            WHEN aam.account = 'Pension' THEN
                LAST_VALUE(pen.balance IGNORE NULLS) OVER (
                    PARTITION BY aam.account
                    ORDER BY aam.month
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )
            ELSE
                LAST_VALUE(t.balance IGNORE NULLS) OVER (
                    PARTITION BY aam.account
                    ORDER BY aam.month, t.transaction_number
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )
        END AS closing_balance
    FROM all_accounts_and_months AS aam
    CROSS JOIN dates_config cfg
    LEFT JOIN bank_transactions.transactions AS t
        ON aam.account = t.account_id
        AND LAST_DAY(CAST(t.date AS DATE)) = aam.month
        AND COALESCE(t.transaction_type, '') != 'Info'
    LEFT JOIN stocks_source stk
        ON aam.account = stk.account
        AND aam.month = stk.month
    LEFT JOIN property_source p
        ON aam.account = p.account
        AND LAST_DAY(p.month) = aam.month
    LEFT JOIN mortgage_schedule m_sched
        ON aam.account = m_sched.account
        AND m_sched.month = aam.month
    LEFT JOIN loan_source l
        ON aam.account = l.account
        AND l.month = aam.month
    LEFT JOIN pension_source pen
        ON aam.account = pen.account
        AND aam.month = pen.month
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY aam.account, aam.month
        ORDER BY t.date DESC NULLS LAST, t.transaction_number DESC NULLS LAST
    ) = 1
),
calculated_totals AS (
    SELECT
        *,
        SUM(COALESCE(closing_balance, 0)) OVER (PARTITION BY month) AS EOM_total_balance
    FROM monthly_balance
),
year_end_lookup AS (
    SELECT DISTINCT
        account,
        EXTRACT(YEAR FROM month) AS data_year,
        LAST_VALUE(closing_balance IGNORE NULLS) OVER (
            PARTITION BY account, EXTRACT(YEAR FROM month)
            ORDER BY month
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS december_account_balance,
        LAST_VALUE(EOM_total_balance IGNORE NULLS) OVER (
            PARTITION BY EXTRACT(YEAR FROM month)
            ORDER BY month
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS december_total_balance
    FROM calculated_totals
)
SELECT
    COALESCE(da.account_name, t.account) AS wealth_source,
    CASE
        WHEN t.account = 'Stocks' THEN 'Equity'
        WHEN t.account = 'Pension' THEN 'Retirement'
        WHEN t.account IN (SELECT mortgage_name FROM liabilities.dim_mortgage_terms) THEN 'Debt'
        WHEN t.account IN (SELECT loan_id FROM assets.dim_loans) THEN 'Receivables'
        WHEN t.account IN (SELECT property_name FROM assets.dim_property_assets) THEN 'Real Estate'
        WHEN da.account_id IS NOT NULL THEN COALESCE(da.account_type, 'Cash')
        ELSE 'Cash'
    END AS wealth_category,
    FORMAT_DATE('%Y', t.month) AS year,
    FORMAT_DATE('%Y-%m', t.month) AS month_string,
    t.month,
    t.closing_balance,
    t.EOM_total_balance,
    LAST_VALUE(t.closing_balance IGNORE NULLS) OVER (
        PARTITION BY t.account, EXTRACT(YEAR FROM t.month)
        ORDER BY t.month
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS EOY_account_balance,
    LAST_VALUE(t.EOM_total_balance IGNORE NULLS) OVER (
        PARTITION BY EXTRACT(YEAR FROM t.month)
        ORDER BY t.month
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS EOY_total_balance,
    LAG(t.closing_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month) AS previous_month_account_balance,
    LAG(t.EOM_total_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month) AS previous_month_total_balance,
    t.closing_balance - LAG(t.closing_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month) AS MoM_account_balance,
    SAFE_DIVIDE(t.closing_balance, LAG(t.closing_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month)) - 1 AS MoM_account_balance_percent,
    t.EOM_total_balance - LAG(t.EOM_total_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month) AS MoM_total_balance,
    SAFE_DIVIDE(t.EOM_total_balance, LAG(t.EOM_total_balance, 1) OVER (PARTITION BY t.account ORDER BY t.month)) - 1 AS MoM_total_balance_percent,
    LAST_VALUE(t.closing_balance IGNORE NULLS) OVER (
        PARTITION BY t.account, EXTRACT(YEAR FROM t.month)
        ORDER BY t.month
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) - y.december_account_balance AS YoY_account_balance,
    SAFE_DIVIDE(
        LAST_VALUE(t.closing_balance IGNORE NULLS) OVER (
            PARTITION BY t.account, EXTRACT(YEAR FROM t.month)
            ORDER BY t.month
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ),
        y.december_account_balance
    ) - 1 AS YoY_account_balance_percent,
    LAST_VALUE(t.EOM_total_balance IGNORE NULLS) OVER (
        PARTITION BY EXTRACT(YEAR FROM t.month)
        ORDER BY t.month
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) - y.december_total_balance AS YoY_total_balance,
    SAFE_DIVIDE(
        LAST_VALUE(t.EOM_total_balance IGNORE NULLS) OVER (
            PARTITION BY EXTRACT(YEAR FROM t.month)
            ORDER BY t.month
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ),
        y.december_total_balance
    ) - 1 AS YoY_total_balance_percent
FROM calculated_totals AS t
LEFT JOIN accounts.dim_accounts AS da ON t.account = da.account_id
LEFT JOIN year_end_lookup AS y
    ON t.account = y.account
    AND EXTRACT(YEAR FROM t.month) - 1 = y.data_year
WHERE t.closing_balance IS NOT NULL
ORDER BY t.month DESC, wealth_category ASC;
"""


def ensure_stocks_schema_in_con(con: duckdb.DuckDBPyConnection, upgrade_net_worth_view: bool = False):
    """Creates stock source tables and `assets.view_stocks_monthly` if missing."""
    con.execute("CREATE SCHEMA IF NOT EXISTS assets;")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.stock_vests (
            purno VARCHAR,
            vest_date DATE,
            award_date DATE,
            grant_id VARCHAR,
            gsus_vested DOUBLE,
            shares_deposited DOUBLE,
            fmv DOUBLE,
            currency VARCHAR,
            fx_rate DOUBLE,
            taxable_amount DOUBLE,
            tax_withheld DOUBLE,
            release_type VARCHAR,
            jurisdiction VARCHAR,
            imported_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.stock_unvested (
            vest_date DATE,
            grant_id VARCHAR,
            grant_date DATE,
            total_gsus DOUBLE,
            original_gsus DOUBLE,
            deus DOUBLE,
            plan_name VARCHAR,
            award_name VARCHAR,
            imported_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.stock_sales (
            sale_date DATE,
            shares_sold DOUBLE,
            price_eur DOUBLE,
            notes VARCHAR
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.stock_prices_monthly (
            month DATE,
            price_date DATE,
            goog_usd DOUBLE,
            usd_eur DOUBLE,
            goog_eur DOUBLE,
            is_latest BOOLEAN,
            updated_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(STOCKS_MONTHLY_VIEW_SQL)

    if upgrade_net_worth_view:
        con.execute(NET_WORTH_VIEW_SQL)
    else:
        # Auto-upgrade view_net_worth once native stock tables are populated
        v_cnt = con.execute("SELECT COUNT(*) FROM assets.stock_vests").fetchall()[0][0]
        u_cnt = con.execute("SELECT COUNT(*) FROM assets.stock_unvested").fetchall()[0][0]
        if v_cnt > 0 or u_cnt > 0:
            con.execute(NET_WORTH_VIEW_SQL)


def get_effective_deposit_ratio(con: duckdb.DuckDBPyConnection) -> float:
    """Computes realized `shares_deposited / gsus_vested` ratio from `assets.stock_vests`."""
    rows = con.execute(
        "SELECT SUM(shares_deposited), SUM(gsus_vested) FROM assets.stock_vests"
    ).fetchall()
    row = rows[0] if rows else None
    if row and row[0] and row[1] and float(row[1]) > 0:
        return float(row[0]) / float(row[1])
    return DEFAULT_NET_DEPOSIT_RATIO


def get_latest_goog_eur(con: duckdb.DuckDBPyConnection) -> float:
    """Returns latest cached stock EUR price from `assets.stock_prices_monthly`."""
    rows = con.execute(
        "SELECT goog_eur FROM assets.stock_prices_monthly ORDER BY is_latest DESC, month DESC LIMIT 1"
    ).fetchall()
    row = rows[0] if rows else None
    if row and row[0] and float(row[0]) > 0:
        return float(row[0])
    # Fallback to implied price in legacy assets.stocks if prices table hasn't been populated yet
    try:
        r2_rows = con.execute(
            "SELECT Total_Vested_before_tax / NULLIF(Total_Vested_GSUs, 0) FROM assets.stocks WHERE Total_Vested_GSUs > 0 ORDER BY Date DESC LIMIT 1"
        ).fetchall()
        r2 = r2_rows[0] if r2_rows else None
        if r2 and r2[0] and float(r2[0]) > 0:
            return float(r2[0])
    except Exception:
        pass
    return 0.0


def rebuild_stocks_materialized_in_con(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """
    Rebuilds `assets.stocks` from (`stock_vests`, `stock_unvested`, `stock_sales`, `stock_prices_monthly`),
    automatically promoting unvested rows with `vest_date <= TODAY` to `Auto-Vested` (without
    double-counting realized broker vests), and updates `view_stocks_monthly` + `reporting.view_net_worth`.
    """
    ensure_stocks_schema_in_con(con, upgrade_net_worth_view=True)

    est_ratio = get_effective_deposit_ratio(con)
    spot_eur = get_latest_goog_eur(con)
    today = datetime.date.today()

    vests_df = con.execute(
        """
        SELECT
            CAST(vest_date AS DATE) AS Date,
            CAST(grant_id AS VARCHAR) AS Grant,
            CAST(gsus_vested AS DOUBLE) AS GSUs,
            CAST(shares_deposited AS DOUBLE) AS Net_Shares,
            CAST(purno AS VARCHAR) AS Purno,
            CASE
                WHEN UPPER(COALESCE(currency, '')) = 'EUR' THEN CAST(fmv AS DOUBLE)
                WHEN UPPER(COALESCE(currency, '')) = 'USD' AND fx_rate IS NOT NULL AND fx_rate > 0 THEN CAST(fmv * fx_rate AS DOUBLE)
                ELSE NULL
            END AS Vest_FMV_EUR
        FROM assets.stock_vests
        WHERE vest_date IS NOT NULL
        ORDER BY Date ASC, Grant ASC, Purno ASC
        """
    ).df()

    unvested_df = con.execute(
        """
        SELECT
            CAST(u.vest_date AS DATE) AS Date,
            CAST(u.grant_id AS VARCHAR) AS Grant,
            CAST(u.total_gsus AS DOUBLE) AS GSUs
        FROM assets.stock_unvested u
        WHERE u.vest_date IS NOT NULL
          AND NOT EXISTS (
              SELECT 1
              FROM assets.stock_vests v
              WHERE v.grant_id = u.grant_id
                AND ABS(DATEDIFF('day', CAST(v.vest_date AS DATE), CAST(u.vest_date AS DATE))) <= 5
          )
        ORDER BY Date ASC, Grant ASC
        """
    ).df()

    sales_df = con.execute(
        """
        SELECT CAST(sale_date AS DATE) AS sale_date, CAST(shares_sold AS DOUBLE) AS shares_sold
        FROM assets.stock_sales
        WHERE sale_date IS NOT NULL AND shares_sold > 0
        ORDER BY sale_date ASC
        """
    ).df()

    frames = []
    if not vests_df.empty:
        v = vests_df.copy()
        v["Date"] = pd.to_datetime(v["Date"]).dt.date
        v["Status"] = "Realized"
        frames.append(v[["Date", "GSUs", "Grant", "Net_Shares", "Status", "Purno", "Vest_FMV_EUR"]])

    auto_vested_count = 0
    unvested_count = 0
    if not unvested_df.empty:
        u = unvested_df.copy()
        u["Date"] = pd.to_datetime(u["Date"]).dt.date
        u["Net_Shares"] = u["GSUs"] * est_ratio
        u["Status"] = u["Date"].apply(lambda d: "Auto-Vested" if d <= today else "Unvested")
        u["Purno"] = pd.Series([None] * len(u), dtype="object")
        u["Vest_FMV_EUR"] = pd.Series([float("nan")] * len(u), dtype="float64")
        auto_vested_count = int((u["Status"] == "Auto-Vested").sum())
        unvested_count = int((u["Status"] == "Unvested").sum())
        frames.append(u[["Date", "GSUs", "Grant", "Net_Shares", "Status", "Purno", "Vest_FMV_EUR"]])

    if not frames:
        empty_df = pd.DataFrame(
            columns=[
                "Date", "GSUs", "Grant", "Vested_GSUs", "Net_Shares",
                "Total_Vested_GSUs", "Total_Net_Shares", "Total_unvested_GSU",
                "Total_Vested_before_tax", "Date__text_", "Total_Vested_after_tax",
                "Status", "Purno", "Vest_FMV_EUR",
            ]
        )
        con.register("_tmp_stocks_mat", empty_df)
        con.execute("CREATE OR REPLACE TABLE assets.stocks AS SELECT * FROM _tmp_stocks_mat")
        con.unregister("_tmp_stocks_mat")
        return {
            "total_rows": 0,
            "realized_rows": 0,
            "auto_vested_rows": 0,
            "unvested_rows": 0,
            "est_net_ratio": est_ratio,
            "spot_eur": spot_eur,
        }

    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values(["Date", "Grant", "Status"]).reset_index(drop=True)

    total_all_gsus = float(combined["GSUs"].sum())
    combined["Vested_GSUs"] = combined.apply(
        lambda r: float(r["GSUs"]) if r["Date"] <= today else 0.0, axis=1
    )
    combined["Total_Vested_GSUs"] = combined["GSUs"].cumsum().round(4)
    combined["Total_unvested_GSU"] = (total_all_gsus - combined["Total_Vested_GSUs"]).clip(lower=0.0).round(4)

    # Cumulative net shares minus any sales occurring on or before each row's Date
    cum_net = combined["Net_Shares"].cumsum()
    if not sales_df.empty:
        sales_df["sale_date"] = pd.to_datetime(sales_df["sale_date"]).dt.date
        sold_at_row = combined["Date"].apply(
            lambda d: float(sales_df.loc[sales_df["sale_date"] <= d, "shares_sold"].sum())
        )
        cum_net = (cum_net - sold_at_row).clip(lower=0.0)

    combined["Total_Net_Shares"] = cum_net.round(4)
    combined["Total_Vested_before_tax"] = (combined["Total_Vested_GSUs"] * spot_eur).round(2)
    combined["Total_Vested_after_tax"] = (combined["Total_Net_Shares"] * spot_eur).round(2)
    combined["Date__text_"] = combined["Date"]

    out_cols = [
        "Date",
        "GSUs",
        "Grant",
        "Vested_GSUs",
        "Net_Shares",
        "Total_Vested_GSUs",
        "Total_Net_Shares",
        "Total_unvested_GSU",
        "Total_Vested_before_tax",
        "Date__text_",
        "Total_Vested_after_tax",
        "Status",
        "Purno",
        "Vest_FMV_EUR",
    ]
    out_df = combined[out_cols].copy()

    con.register("_tmp_stocks_mat", out_df)
    con.execute(
        """
        CREATE OR REPLACE TABLE assets.stocks AS
        SELECT
            CAST(Date AS DATE) AS Date,
            CAST(GSUs AS DOUBLE) AS GSUs,
            CAST(Grant AS VARCHAR) AS Grant,
            CAST(Vested_GSUs AS DOUBLE) AS Vested_GSUs,
            CAST(Net_Shares AS DOUBLE) AS Net_Shares,
            CAST(Total_Vested_GSUs AS DOUBLE) AS Total_Vested_GSUs,
            CAST(Total_Net_Shares AS DOUBLE) AS Total_Net_Shares,
            CAST(Total_unvested_GSU AS DOUBLE) AS Total_unvested_GSU,
            CAST(Total_Vested_before_tax AS DOUBLE) AS Total_Vested_before_tax,
            CAST(Date__text_ AS DATE) AS Date__text_,
            CAST(Total_Vested_after_tax AS DOUBLE) AS Total_Vested_after_tax,
            CAST(Status AS VARCHAR) AS Status,
            CAST(Purno AS VARCHAR) AS Purno,
            CAST(Vest_FMV_EUR AS DOUBLE) AS Vest_FMV_EUR
        FROM _tmp_stocks_mat
        ORDER BY Date ASC, Total_Vested_GSUs ASC;
        """
    )
    con.unregister("_tmp_stocks_mat")

    vested_slice = out_df[out_df["Date"] <= today]
    cur_net_shares = float(vested_slice["Total_Net_Shares"].iloc[-1]) if not vested_slice.empty else 0.0
    return {
        "total_rows": len(out_df),
        "realized_rows": len(vests_df),
        "auto_vested_rows": auto_vested_count,
        "unvested_rows": unvested_count,
        "est_net_ratio": est_ratio,
        "spot_eur": spot_eur,
        "cur_net_shares": cur_net_shares,
        "cur_net_value_eur": round(cur_net_shares * spot_eur, 2),
    }


def upsert_stock_vests_in_con(con: duckdb.DuckDBPyConnection, vests_df: pd.DataFrame) -> dict[str, int]:
    """Upserts realized broker vests into `assets.stock_vests` deduplicated by `purno`."""
    ensure_stocks_schema_in_con(con, upgrade_net_worth_view=True)
    if vests_df is None or vests_df.empty:
        return {"inserted": 0, "updated": 0, "total": 0}

    df = vests_df.copy()
    now_utc = datetime.datetime.now(timezone.utc)
    df["imported_at"] = now_utc

    existing_purnos = {
        str(r[0]) for r in con.execute("SELECT purno FROM assets.stock_vests WHERE purno IS NOT NULL").fetchall()
    }
    incoming_purnos = set(df["purno"].astype(str).tolist())
    new_count = len(incoming_purnos - existing_purnos)
    upd_count = len(incoming_purnos & existing_purnos)

    con.register("_tmp_in_vests", df)
    # Delete matching purnos then insert fresh rows (clean upsert)
    con.execute("DELETE FROM assets.stock_vests WHERE purno IN (SELECT purno FROM _tmp_in_vests)")
    con.execute(
        """
        INSERT INTO assets.stock_vests (
            purno, vest_date, award_date, grant_id, gsus_vested, shares_deposited,
            fmv, currency, fx_rate, taxable_amount, tax_withheld,
            release_type, jurisdiction, imported_at
        )
        SELECT
            CAST(purno AS VARCHAR),
            CAST(vest_date AS DATE),
            CAST(award_date AS DATE),
            CAST(grant_id AS VARCHAR),
            CAST(gsus_vested AS DOUBLE),
            CAST(shares_deposited AS DOUBLE),
            CAST(fmv AS DOUBLE),
            CAST(currency AS VARCHAR),
            CAST(fx_rate AS DOUBLE),
            CAST(taxable_amount AS DOUBLE),
            CAST(tax_withheld AS DOUBLE),
            CAST(release_type AS VARCHAR),
            CAST(jurisdiction AS VARCHAR),
            CAST(imported_at AS TIMESTAMPTZ)
        FROM _tmp_in_vests
        """
    )
    con.unregister("_tmp_in_vests")

    total = con.execute("SELECT COUNT(*) FROM assets.stock_vests").fetchall()[0][0]
    return {"inserted": new_count, "updated": upd_count, "total": int(total)}


def replace_stock_unvested_in_con(con: duckdb.DuckDBPyConnection, unvested_df: pd.DataFrame) -> int:
    """Replaces `assets.stock_unvested` with the normalized unvested schedule DataFrame."""
    ensure_stocks_schema_in_con(con, upgrade_net_worth_view=True)
    if unvested_df is None or unvested_df.empty:
        con.execute("DELETE FROM assets.stock_unvested")
        return 0

    df = unvested_df.copy()
    now_utc = datetime.datetime.now(timezone.utc)
    if "grant_date" not in df.columns:
        df["grant_date"] = None
    if "original_gsus" not in df.columns:
        df["original_gsus"] = df["total_gsus"]
    if "deus" not in df.columns:
        df["deus"] = 0.0
    if "plan_name" not in df.columns:
        df["plan_name"] = "Stock Plan"
    if "award_name" not in df.columns:
        df["award_name"] = "GSU"
    df["imported_at"] = now_utc

    df["vest_date"] = pd.to_datetime(df["vest_date"], errors="coerce").dt.date
    df["grant_date"] = pd.to_datetime(df["grant_date"], errors="coerce").dt.date
    df = df[df["vest_date"].notna() & df["grant_id"].notna()].copy()
    df["grant_id"] = df["grant_id"].astype(str).str.strip()
    df = df[df["grant_id"] != ""]
    df["total_gsus"] = pd.to_numeric(df["total_gsus"], errors="coerce").fillna(0.0)
    df["original_gsus"] = pd.to_numeric(df["original_gsus"], errors="coerce").fillna(df["total_gsus"])
    df["deus"] = pd.to_numeric(df["deus"], errors="coerce").fillna(0.0)
    df = df[df["total_gsus"] > 0].reset_index(drop=True)

    con.register("_tmp_in_unvested", df)
    con.execute(
        """
        CREATE OR REPLACE TABLE assets.stock_unvested AS
        SELECT
            CAST(vest_date AS DATE) AS vest_date,
            CAST(grant_id AS VARCHAR) AS grant_id,
            CAST(grant_date AS DATE) AS grant_date,
            CAST(total_gsus AS DOUBLE) AS total_gsus,
            CAST(original_gsus AS DOUBLE) AS original_gsus,
            CAST(deus AS DOUBLE) AS deus,
            CAST(plan_name AS VARCHAR) AS plan_name,
            CAST(award_name AS VARCHAR) AS award_name,
            CAST(imported_at AS TIMESTAMPTZ) AS imported_at
        FROM _tmp_in_unvested
        ORDER BY vest_date ASC, grant_id ASC;
        """
    )
    con.unregister("_tmp_in_unvested")
    return len(df)


def replace_stock_sales_in_con(con: duckdb.DuckDBPyConnection, sales_df: pd.DataFrame) -> int:
    """Replaces `assets.stock_sales` with the edited share-sales DataFrame."""
    ensure_stocks_schema_in_con(con, upgrade_net_worth_view=True)
    if sales_df is None or sales_df.empty:
        con.execute("DELETE FROM assets.stock_sales")
        return 0

    df = sales_df.copy()
    df["sale_date"] = pd.to_datetime(df["sale_date"], errors="coerce").dt.date
    df["shares_sold"] = pd.to_numeric(df["shares_sold"], errors="coerce").fillna(0.0)
    if "price_eur" not in df.columns:
        df["price_eur"] = None
    else:
        df["price_eur"] = pd.to_numeric(df["price_eur"], errors="coerce")
    if "notes" not in df.columns:
        df["notes"] = ""
    else:
        df["notes"] = df["notes"].fillna("").astype(str)

    df = df[df["sale_date"].notna() & (df["shares_sold"] > 0)].reset_index(drop=True)
    con.register("_tmp_in_sales", df)
    con.execute(
        """
        CREATE OR REPLACE TABLE assets.stock_sales AS
        SELECT
            CAST(sale_date AS DATE) AS sale_date,
            CAST(shares_sold AS DOUBLE) AS shares_sold,
            CAST(price_eur AS DOUBLE) AS price_eur,
            CAST(notes AS VARCHAR) AS notes
        FROM _tmp_in_sales
        ORDER BY sale_date ASC;
        """
    )
    con.unregister("_tmp_in_sales")
    return len(df)


def replace_stock_prices_in_con(con: duckdb.DuckDBPyConnection, monthly_df: pd.DataFrame) -> int:
    """Replaces `assets.stock_prices_monthly` with the latest yfinance monthly + spot series."""
    ensure_stocks_schema_in_con(con)
    if monthly_df is None or monthly_df.empty:
        return 0

    con.register("_tmp_stock_prices", monthly_df)
    con.execute(
        """
        CREATE OR REPLACE TABLE assets.stock_prices_monthly AS
        SELECT
            CAST(month AS DATE) AS month,
            CAST(price_date AS DATE) AS price_date,
            CAST(goog_usd AS DOUBLE) AS goog_usd,
            CAST(usd_eur AS DOUBLE) AS usd_eur,
            CAST(goog_eur AS DOUBLE) AS goog_eur,
            CAST(is_latest AS BOOLEAN) AS is_latest,
            CAST(updated_at AS TIMESTAMPTZ) AS updated_at
        FROM _tmp_stock_prices
        ORDER BY month ASC;
        """
    )
    con.unregister("_tmp_stock_prices")
    return len(monthly_df)
