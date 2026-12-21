"""
Standalone DuckDB schema bootstrapper, analytical views, macros, and mortgage
schedule computation.

Zero dependency on BigQuery or `scripts/migrate_bq_to_duckdb.py` so brand-new
family households can initialize a complete, empty `finoob.duckdb` cleanly in
~20 ms inside `/dev/shm`.
"""

import datetime
import os

import duckdb
import pandas as pd

from backend import i18n
from backend.infrastructure import stocks_store

EXCLUDED_TRANSFER_CATEGORIES_SQL = (
    "'Transfer from/to self', 'Reimbursement', 'Virement interne', 'Remboursement'"
)


def compute_mortgage_schedule_df(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """
    Computes the daily-interest mortgage schedule (matching the original
    amortization logic) from `liabilities.dim_mortgage_terms` and actual
    mortgage payment transactions.
    """
    empty_cols = [
        "account",
        "month",
        "balance",
        "monthly_total_paid",
        "monthly_principal",
        "monthly_interest",
        "cumulative_principal",
        "cumulative_interest",
        "status",
    ]
    terms_rows = con.execute("SELECT * FROM liabilities.dim_mortgage_terms").fetchall()
    terms_cols = [d[0] for d in con.description]
    if not terms_rows:
        return pd.DataFrame(columns=empty_cols)

    tx_overrides = con.execute(
        """
        SELECT
            CAST(date AS DATE) AS event_date,
            'Payment Override' AS event_type,
            CAST(debit AS DOUBLE) AS event_value
        FROM bank_transactions.transactions
        WHERE category IN ('Mortgage', 'Prêt immobilier')
          AND label IN ('House Mortgage', 'House Mortgage Overpayment')
        ORDER BY date ASC
        """
    ).fetchall()

    out_rows = []
    for trow in terms_rows:
        t = dict(zip(terms_cols, trow))
        mortgage_name = t.get("mortgage_name") or "House Mortgage"
        raw_start = t.get("drawdown_date") or t.get("start_date")
        if raw_start is None:
            continue
        start_date = pd.to_datetime(raw_start).date()
        balance = float(t.get("start_balance") or 0.0)
        rate_pct = float(t.get("interest_rate_pct") or 0.0)
        payment = float(t.get("monthly_payment") or 0.0)
        if balance <= 0 or payment <= 0:
            continue

        events = []
        if mortgage_name == "House Mortgage":
            for ev_dt, ev_type, ev_val in tx_overrides:
                if ev_dt is not None and ev_val is not None:
                    events.append(
                        {
                            "event_date": pd.to_datetime(ev_dt).date(),
                            "event_type": str(ev_type),
                            "event_value": float(ev_val),
                        }
                    )

        raw_planned = t.get("events")
        if raw_planned is not None and len(raw_planned) > 0:
            for pev in raw_planned:
                if isinstance(pev, dict):
                    p_dt = pev.get("date") or pev.get("event_date")
                    p_type = pev.get("event_type")
                    p_val = pev.get("value") if pev.get("value") is not None else pev.get("event_value")
                    if p_dt is not None and p_type and p_val is not None:
                        events.append(
                            {
                                "event_date": pd.to_datetime(p_dt).date(),
                                "event_type": str(p_type),
                                "event_value": float(p_val),
                            }
                        )

        events.sort(key=lambda e: e["event_date"])
        actual_events = [e for e in events if e["event_type"] == "Payment Override"]
        last_actual_date = actual_events[-1]["event_date"] if actual_events else None

        start_year = start_date.year
        start_month = start_date.month
        cumulative_interest = 0.0
        cumulative_principal = 0.0
        current_date = start_date
        payment_day = 26
        monthly_interest_accrued = 0.0
        monthly_total_paid = 0.0
        is_actual = False
        max_days = 36500
        ev_idx = 0
        n_ev = len(events)

        for _ in range(max_days):
            if balance <= 0.01 and monthly_interest_accrued <= 0.01:
                break

            today_payment = 0.0
            while ev_idx < n_ev and events[ev_idx]["event_date"] == current_date:
                ev = events[ev_idx]
                ev_idx += 1
                val = float(ev["event_value"])
                etype = ev["event_type"]

                if etype == "Lump Sum Payment":
                    if last_actual_date and current_date <= last_actual_date:
                        pass
                    else:
                        today_payment += val
                elif etype == "New Monthly Payment":
                    payment = val
                elif etype == "New Interest Rate":
                    rate_pct = val
                elif etype == "Payment Override":
                    today_payment += val
                    is_actual = True

            is_initial_partial_month = current_date.year == start_year and current_date.month == start_month
            if current_date.day == payment_day and today_payment == 0.0 and not is_initial_partial_month:
                has_actual_later_this_month = any(
                    ev["event_date"].year == current_date.year
                    and ev["event_date"].month == current_date.month
                    and ev["event_type"] == "Payment Override"
                    for ev in events[ev_idx:]
                )
                if not is_actual and not has_actual_later_this_month:
                    today_payment = payment

            if today_payment > 0.0:
                if balance + monthly_interest_accrued < today_payment:
                    today_payment = balance + monthly_interest_accrued
                balance -= today_payment
                monthly_total_paid += today_payment

            daily_rate = (rate_pct / 100.0) / 365.0
            daily_interest = balance * daily_rate
            monthly_interest_accrued += daily_interest

            tomorrow = current_date + datetime.timedelta(days=1)
            if tomorrow.day == 1:
                net_monthly_principal = monthly_total_paid - monthly_interest_accrued
                balance += monthly_interest_accrued
                cumulative_interest += monthly_interest_accrued
                cumulative_principal += net_monthly_principal

                clamped_bal = 0.0 if balance < 0 else balance
                status_str = (
                    "Actual"
                    if (is_actual or (last_actual_date and current_date <= last_actual_date))
                    else "Projected"
                )
                out_rows.append(
                    {
                        "account": mortgage_name,
                        "month": current_date,
                        "balance": round(clamped_bal, 2) * -1.0,
                        "monthly_total_paid": round(monthly_total_paid, 2),
                        "monthly_principal": round(net_monthly_principal, 2),
                        "monthly_interest": round(monthly_interest_accrued, 2),
                        "cumulative_principal": round(cumulative_principal, 2),
                        "cumulative_interest": round(cumulative_interest, 2),
                        "status": status_str,
                    }
                )
                monthly_interest_accrued = 0.0
                monthly_total_paid = 0.0
                is_actual = False

            current_date = tomorrow

    if not out_rows:
        return pd.DataFrame(columns=empty_cols)
    return pd.DataFrame(out_rows)


def create_base_tables(con: duckdb.DuckDBPyConnection) -> None:
    """Creates all schemas and canonical base tables if they do not exist."""
    for schema in (
        "accounts",
        "assets",
        "bank_transactions",
        "categories",
        "liabilities",
        "reporting",
        "settings",
    ):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts.dim_accounts (
            account_id VARCHAR,
            account_name VARCHAR,
            bank VARCHAR,
            account_type VARCHAR,
            "owner" VARCHAR,
            active BOOLEAN,
            enable_banking_uid VARCHAR,
            enable_banking_iban VARCHAR,
            enable_banking_valid_until TIMESTAMP WITH TIME ZONE,
            updated_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts.dim_owners (
            owner_name VARCHAR,
            sort_order INTEGER,
            updated_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS categories.dim_categories (
            category VARCHAR,
            spend_bucket VARCHAR,
            rules STRUCT(keyword VARCHAR, "label" VARCHAR, min_amount DOUBLE, max_amount DOUBLE, rule_order BIGINT)[],
            updated_at TIMESTAMP WITH TIME ZONE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS bank_transactions.transactions (
            account VARCHAR,
            date DATE,
            "month" VARCHAR,
            "year" BIGINT,
            transaction_number BIGINT,
            transaction_type VARCHAR,
            description VARCHAR,
            "label" VARCHAR,
            category VARCHAR,
            debit DOUBLE,
            credit DOUBLE,
            ingestion_timestamp TIMESTAMP WITH TIME ZONE,
            balance DOUBLE,
            last_updated TIMESTAMP WITH TIME ZONE,
            reimbursement STRUCT(
                is_reimbursement BOOLEAN,
                has_reimbursement BOOLEAN,
                to_transaction_id VARCHAR,
                linked_at TIMESTAMP WITH TIME ZONE,
                reimbursement_list STRUCT(
                    from_transaction_id VARCHAR,
                    amount DOUBLE,
                    linked_at TIMESTAMP WITH TIME ZONE
                )[]
            ),
            original_debit DOUBLE,
            account_id VARCHAR,
            transaction_id VARCHAR
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.dim_loans (
            loan_id VARCHAR,
            borrower_name VARCHAR,
            transaction_label VARCHAR,
            start_date DATE,
            full_funding_date DATE,
            initial_principal DOUBLE,
            status VARCHAR,
            notes VARCHAR,
            funding_label VARCHAR
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.dim_property_assets (
            property_name VARCHAR,
            valuation_date DATE,
            valuation_amount DOUBLE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.raw_pension_gsheet (
            Member_Reference_Number BIGINT,
            Member_Name VARCHAR,
            Effective_Date DATE,
            Processing_Date DATE,
            Transaction_Type VARCHAR,
            Contribution_Type VARCHAR,
            Fund VARCHAR,
            Units DOUBLE,
            Unit_Type VARCHAR,
            Amount DOUBLE,
            Price DOUBLE
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS assets.stocks (
            Date DATE,
            GSUs DOUBLE,
            "Grant" VARCHAR,
            Vested_GSUs DOUBLE,
            Net_Shares DOUBLE,
            Total_Vested_GSUs DOUBLE,
            Total_Net_Shares DOUBLE,
            Total_unvested_GSU DOUBLE,
            Total_Vested_before_tax DOUBLE,
            Date__text_ DATE,
            Total_Vested_after_tax DOUBLE,
            Status VARCHAR,
            Purno VARCHAR,
            Vest_FMV_EUR DOUBLE
        );
        """
    )
    stocks_store.ensure_stocks_schema_in_con(con)

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS liabilities.dim_mortgage_terms (
            mortgage_name VARCHAR,
            start_date DATE,
            end_date DATE,
            start_balance DOUBLE,
            interest_rate_pct DOUBLE,
            monthly_payment DOUBLE,
            drawdown_date DATE,
            events STRUCT(date DATE, event_type VARCHAR, "value" DOUBLE)[]
        );
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS settings.dim_config (
            key VARCHAR PRIMARY KEY,
            value VARCHAR,
            updated_at TIMESTAMP WITH TIME ZONE
        );
        """
    )


def get_canonical_view_statements() -> list[tuple[str, str]]:
    """
    Single source of truth for all SQL compatibility macros and analytical views.
    Any change to any SQL statement here automatically changes the views checksum
    tracked by `db_migrations`, causing existing databases (personal & family) to
    re-apply `CREATE OR REPLACE VIEW` on next open/login.
    """
    macros_sql = """
        CREATE OR REPLACE MACRO SAFE_DIVIDE(a, b) AS
            CASE WHEN b = 0 OR b IS NULL THEN NULL ELSE CAST(a AS DOUBLE) / CAST(b AS DOUBLE) END;
        CREATE OR REPLACE MACRO FORMAT_DATE(fmt, dt) AS
            strftime(CAST(dt AS DATE), fmt);
        CREATE OR REPLACE MACRO PARSE_DATE(fmt, s) AS
            CAST(strptime(s, fmt) AS DATE);
    """

    loan_receivables_sql = """
        CREATE OR REPLACE VIEW assets.view_loan_receivables AS
        WITH months AS (
            SELECT LAST_DAY(CAST(month AS DATE)) AS report_month
            FROM UNNEST(
                generate_series(
                    COALESCE((SELECT MIN(CAST(start_date AS DATE)) FROM assets.dim_loans), CURRENT_DATE),
                    LAST_DAY(CURRENT_DATE),
                    INTERVAL 1 MONTH
                )
            ) AS t(month)
        ),
        loan_ids AS (
            SELECT
                loan_id,
                initial_principal,
                transaction_label AS repayment_label,
                funding_label,
                CAST(start_date AS DATE) AS start_date
            FROM assets.dim_loans
        ),
        transactions_flat AS (
            SELECT
                l.loan_id,
                LAST_DAY(CAST(t.date AS DATE)) AS report_month,
                SUM(COALESCE(t.debit, 0) - COALESCE(t.credit, 0)) AS net_change
            FROM bank_transactions.transactions t
            INNER JOIN loan_ids l
                ON t.label = l.repayment_label
                OR t.label = l.funding_label
            GROUP BY 1, 2
        ),
        running_balance AS (
            SELECT
                l.loan_id,
                m.report_month,
                COALESCE(t.net_change, 0) AS monthly_net_change
            FROM months m
            CROSS JOIN loan_ids l
            LEFT JOIN transactions_flat t
                ON l.loan_id = t.loan_id
                AND m.report_month = t.report_month
            WHERE m.report_month >= LAST_DAY(l.start_date)
        )
        SELECT
            loan_id,
            report_month,
            SUM(monthly_net_change) OVER (PARTITION BY loan_id ORDER BY report_month) AS remaining_asset_value
        FROM running_balance
        ORDER BY report_month DESC, loan_id;
    """

    pension_monthly_sql = """
        CREATE OR REPLACE VIEW assets.view_pension_monthly AS
        WITH raw_data AS (
            SELECT
                CAST(Effective_Date AS DATE) AS effective_date,
                CAST(Units AS DOUBLE) AS units,
                CAST(Amount AS DOUBLE) AS amount,
                CAST(Price AS DOUBLE) AS price,
                Transaction_Type,
                Fund
            FROM assets.raw_pension_gsheet
        ),
        calculated_steps AS (
            SELECT
                effective_date,
                SUM(units) OVER (
                    PARTITION BY Fund
                    ORDER BY effective_date
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS running_units,
                SUM(IF(Transaction_Type = 'Regular Premium', amount, 0)) OVER (
                    ORDER BY effective_date
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS running_contributions,
                price
            FROM raw_data
        )
        SELECT
            LAST_DAY(effective_date) AS month,
            'Pension' AS account,
            ROUND(MAX(running_units * price) / 100.0, 2) AS balance,
            ROUND(MAX(running_contributions), 2) AS total_contributions
        FROM calculated_steps
        GROUP BY 1, 2
        ORDER BY month DESC;
    """

    mortgage_view_sql = """
        CREATE OR REPLACE VIEW liabilities.view_mortgage_full_schedule AS
        SELECT * FROM liabilities.mortgage_schedule ORDER BY month ASC;
    """

    monthly_finance_sql = f"""
        CREATE OR REPLACE VIEW reporting.view_monthly_finance AS
        WITH
        net_worth_monthly AS (
            SELECT
                PARSE_DATE('%Y-%m-%d', CONCAT(month_string, '-01')) AS report_date,
                SUM(closing_balance) AS total_balance
            FROM reporting.table_net_worth
            GROUP BY 1
        ),
        cash_flow_monthly AS (
            SELECT
                PARSE_DATE('%Y-%m-%d', CONCAT(month, '-01')) AS report_date,
                SUM(credit) AS credit,
                SUM(debit) AS debit,
                SUM(credit - debit) AS profit
            FROM bank_transactions.transactions
            WHERE COALESCE(transaction_type, '') != 'Info'
              AND COALESCE(category, '') NOT IN ({EXCLUDED_TRANSFER_CATEGORIES_SQL})
            GROUP BY 1
        ),
        joined_data AS (
            SELECT
                cf.report_date,
                cf.credit,
                cf.debit,
                cf.profit,
                nw.total_balance
            FROM cash_flow_monthly cf
            LEFT JOIN net_worth_monthly nw USING (report_date)
        )
        SELECT
            FORMAT_DATE('%Y-%m', report_date) AS month,
            credit,
            debit,
            profit,
            SAFE_DIVIDE(profit, credit) AS savings_rate,
            total_balance AS EOM_total_balance,
            total_balance - LAG(total_balance) OVER (ORDER BY report_date ASC) AS MoM_total_balance,
            SAFE_DIVIDE(
                total_balance - LAG(total_balance) OVER (ORDER BY report_date ASC),
                LAG(total_balance) OVER (ORDER BY report_date ASC)
            ) AS MoM_total_balance_percent
        FROM joined_data
        ORDER BY report_date DESC;
    """

    yearly_finance_sql = f"""
        CREATE OR REPLACE VIEW reporting.view_yearly_finance AS
        WITH
        net_worth_yearly AS (
            SELECT
                CAST(year AS BIGINT) AS year,
                EOY_total_balance,
                YoY_total_balance,
                YoY_total_balance_percent
            FROM reporting.table_net_worth
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY year
                ORDER BY YoY_total_balance IS NULL ASC, month DESC
            ) = 1
        ),
        cash_flow_yearly AS (
            SELECT
                CAST(year AS BIGINT) AS year,
                SUM(credit) AS credit,
                SUM(debit) AS debit,
                SUM(credit - debit) AS profit,
                SAFE_DIVIDE(SUM(credit), COUNT(DISTINCT month)) AS credit_per_month,
                SAFE_DIVIDE(SUM(debit), COUNT(DISTINCT month)) AS debit_per_month
            FROM bank_transactions.transactions
            WHERE COALESCE(transaction_type, '') != 'Info'
              AND COALESCE(category, '') NOT IN ({EXCLUDED_TRANSFER_CATEGORIES_SQL})
            GROUP BY 1
        )
        SELECT
            cf.year,
            PARSE_DATE('%Y-%m-%d', CONCAT(CAST(cf.year AS VARCHAR), '-01-01')) AS report_date,
            cf.credit,
            cf.debit,
            cf.profit,
            SAFE_DIVIDE(cf.profit, cf.credit) AS savings_rate,
            cf.credit_per_month,
            cf.debit_per_month,
            nw.EOY_total_balance,
            nw.YoY_total_balance,
            nw.YoY_total_balance_percent
        FROM cash_flow_yearly AS cf
        LEFT JOIN net_worth_yearly AS nw USING (year);
    """

    yearly_nw_accounts_sql = """
        CREATE OR REPLACE VIEW reporting.view_yearly_net_worth_accounts AS
        SELECT
            CAST(year AS BIGINT) AS year,
            PARSE_DATE('%Y-%m-%d', CONCAT(CAST(year AS VARCHAR), '-01-01')) AS report_date,
            wealth_source,
            wealth_category,
            EOY_account_balance,
            EOY_total_balance
        FROM reporting.table_net_worth
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY year, wealth_source
            ORDER BY month DESC
        ) = 1;
    """

    return [
        ("macros", macros_sql),
        ("assets.view_loan_receivables", loan_receivables_sql),
        ("assets.view_pension_monthly", pension_monthly_sql),
        ("assets.view_stocks_monthly", stocks_store.STOCKS_MONTHLY_VIEW_SQL),
        ("liabilities.view_mortgage_full_schedule", mortgage_view_sql),
        ("reporting.view_net_worth", stocks_store.NET_WORTH_VIEW_SQL),
        ("reporting.view_monthly_finance", monthly_finance_sql),
        ("reporting.view_yearly_finance", yearly_finance_sql),
        ("reporting.view_yearly_net_worth_accounts", yearly_nw_accounts_sql),
    ]


def _ensure_mortgage_schedule_table(con: duckdb.DuckDBPyConnection, force_rebuild: bool = False) -> None:
    """Ensures `liabilities.mortgage_schedule` exists (and optionally rebuilds it from terms)."""
    exists = con.execute(
        """
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema = 'liabilities' AND table_name = 'mortgage_schedule'
        """
    ).fetchone()[0] > 0
    if exists and not force_rebuild:
        return
    sched_df = compute_mortgage_schedule_df(con)
    con.register("_tmp_mortgage_sched_df", sched_df)
    con.execute(
        """
        CREATE OR REPLACE TABLE liabilities.mortgage_schedule AS
        SELECT
            CAST(account AS VARCHAR) AS account,
            CAST(month AS DATE) AS month,
            CAST(balance AS DOUBLE) AS balance,
            CAST(monthly_total_paid AS DOUBLE) AS monthly_total_paid,
            CAST(monthly_principal AS DOUBLE) AS monthly_principal,
            CAST(monthly_interest AS DOUBLE) AS monthly_interest,
            CAST(cumulative_principal AS DOUBLE) AS cumulative_principal,
            CAST(cumulative_interest AS DOUBLE) AS cumulative_interest,
            CAST(status AS VARCHAR) AS status
        FROM _tmp_mortgage_sched_df
        ORDER BY month ASC;
        """
    )
    con.unregister("_tmp_mortgage_sched_df")


def initialize_duckdb_views_and_macros(
    con: duckdb.DuckDBPyConnection,
    rebuild_mortgage_table: bool = True,
    refresh_net_worth_table: bool = True,
) -> None:
    """
    Creates/refreshes SQL compatibility macros, mortgage schedule table, and all
    canonical analytical views (including Mark-to-Market equity valuation and
    empty-DB / property-without-mortgage safety).
    """
    _ensure_mortgage_schedule_table(con, force_rebuild=rebuild_mortgage_table)

    stmts = dict(get_canonical_view_statements())
    # Apply prerequisites before reporting.view_net_worth
    for name in (
        "macros",
        "assets.view_loan_receivables",
        "assets.view_pension_monthly",
        "assets.view_stocks_monthly",
        "liabilities.view_mortgage_full_schedule",
        "reporting.view_net_worth",
    ):
        con.execute(stmts[name])

    nw_table_exists = con.execute(
        """
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema = 'reporting' AND table_name = 'table_net_worth'
        """
    ).fetchone()[0] > 0
    if refresh_net_worth_table or not nw_table_exists:
        con.execute("CREATE OR REPLACE TABLE reporting.table_net_worth AS SELECT * FROM reporting.view_net_worth;")

    for name in (
        "reporting.view_monthly_finance",
        "reporting.view_yearly_finance",
        "reporting.view_yearly_net_worth_accounts",
    ):
        con.execute(stmts[name])


def init_empty_db(db_path: str, language: str = "en") -> str:
    """
    Creates a brand-new, empty Finoob DuckDB database at `db_path` with all schemas,
    base tables, localized starter categories, default owner, modular settings,
    SQL macros, and analytical views.
    """
    lang = "fr" if str(language or "en").strip().lower() == "fr" else "en"
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    con = duckdb.connect(db_path)
    try:
        create_base_tables(con)

        # Seed default owner if empty
        owner_cnt = con.execute("SELECT COUNT(*) FROM accounts.dim_owners").fetchone()[0]
        if owner_cnt == 0:
            default_owner = "Commun" if lang == "fr" else "Joint"
            con.execute(
                "INSERT INTO accounts.dim_owners (owner_name, sort_order, updated_at) VALUES (?, 1, CURRENT_TIMESTAMP)",
                [default_owner],
            )

        # Seed localized starter categories if empty
        cat_cnt = con.execute("SELECT COUNT(*) FROM categories.dim_categories").fetchone()[0]
        if cat_cnt == 0:
            starter = i18n.STARTER_CATEGORIES_FR if lang == "fr" else i18n.STARTER_CATEGORIES_EN
            for cat_name, bucket in starter:
                con.execute(
                    """
                    INSERT INTO categories.dim_categories (category, spend_bucket, rules, updated_at)
                    VALUES (?, ?, [], CURRENT_TIMESTAMP)
                    """,
                    [cat_name, bucket],
                )

        # Seed default modular settings for a clean, uncluttered family start
        default_settings = {
            "language": lang,
            "module_property": "false",
            "module_mortgage": "false",
            "module_loans": "false",
            "module_pension": "false",
            "module_stocks": "false",
            "onboarding_dismissed": "false",
        }
        for k, v in default_settings.items():
            con.execute(
                """
                INSERT INTO settings.dim_config (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT (key) DO NOTHING
                """,
                [k, v],
            )

        initialize_duckdb_views_and_macros(con)
        from backend.infrastructure import db_migrations
        db_migrations.stamp_latest_schema_metadata(con)
        con.execute("CHECKPOINT;")
    finally:
        con.close()

    return db_path
