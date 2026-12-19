import pandas as pd
import streamlit as st

from backend.infrastructure import db_client, queries


def get_stocks_data(table_id):
    """Fetches unified stock vesting schedule (`assets.stocks`)."""
    query = queries.get_stocks_data_query(table_id)
    rows = db_client.run_query(query)
    df = pd.DataFrame(rows)

    if not df.empty:
        numeric_cols = [
            "GSUs",
            "Vested_GSUs",
            "Net_Shares",
            "Total_Vested_GSUs",
            "Total_Net_Shares",
            "Total_unvested_GSU",
            "Total_Vested_before_tax",
            "Total_Vested_after_tax",
            "Vest_FMV_EUR",
        ]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        if "Date" in df.columns:
            df["Date"] = pd.to_datetime(df["Date"])

        df.dropna(subset=["Date", "Total_Vested_after_tax"], inplace=True)

    return df


def get_stocks_monthly_history() -> pd.DataFrame:
    """Fetches monthly Mark-to-Market EUR valuation history (`assets.view_stocks_monthly`)."""
    try:
        rows = db_client.run_query(queries.get_stocks_monthly_history_query())
        df = pd.DataFrame(rows)
        if not df.empty:
            df["month"] = pd.to_datetime(df["month"])
            for col in ("net_shares_held", "goog_eur", "balance"):
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
        return df
    except Exception:
        return pd.DataFrame()


def get_stock_vests() -> pd.DataFrame:
    """Fetches realized broker vests (`assets.stock_vests`)."""
    try:
        rows = db_client.run_query(queries.get_stock_vests_query())
        return pd.DataFrame(rows)
    except Exception:
        return pd.DataFrame()


def get_stock_unvested() -> pd.DataFrame:
    """Fetches raw unvested schedule (`assets.stock_unvested`)."""
    try:
        rows = db_client.run_query(queries.get_stock_unvested_query())
        return pd.DataFrame(rows)
    except Exception:
        return pd.DataFrame()


def get_stock_sales() -> pd.DataFrame:
    """Fetches share sales log (`assets.stock_sales`)."""
    try:
        rows = db_client.run_query(queries.get_stock_sales_query())
        if rows:
            return pd.DataFrame(rows)
    except Exception:
        pass
    return pd.DataFrame(columns=["sale_date", "shares_sold", "price_eur", "notes"])


def get_latest_stock_price_meta() -> dict:
    """Returns metadata on the most recent cached STOCK/EUR market price."""
    try:
        rows = db_client.run_query(queries.get_latest_stock_price_meta_query())
        return rows[0] if rows else {}
    except Exception:
        return {}


def import_broker_upload(
    vests_df: pd.DataFrame | None = None,
    unvested_df: pd.DataFrame | None = None,
) -> tuple[bool, str, dict]:
    """Imports parsed broker broker exports, rebuilds stocks & Net Worth, and clears cache."""
    ok, msg, summary = db_client.import_stock_bundle(vests_df=vests_df, unvested_df=unvested_df)
    if ok:
        st.cache_data.clear()
    return ok, msg, summary


def save_unvested_schedule(unvested_df: pd.DataFrame) -> tuple[bool, str]:
    """Saves edited unvested schedule to DuckDB, rebuilds stocks & Net Worth, and backs up."""
    ok, msg, _ = db_client.import_stock_bundle(unvested_df=unvested_df)
    if ok:
        st.cache_data.clear()
    return ok, msg


def save_stock_sales(sales_df: pd.DataFrame) -> tuple[bool, str]:
    """Saves edited share sales log to DuckDB, rebuilds stocks & Net Worth, and backs up."""
    ok, msg = db_client.save_stock_sales_table(sales_df)
    if ok:
        st.cache_data.clear()
    return ok, msg


def refresh_prices_and_vesting() -> tuple[bool, str, dict]:
    """Refreshes STOCK/USDEUR prices from yfinance, auto-promotes passed vests, and updates Net Worth."""
    ok, msg, info = db_client.refresh_stock_prices_and_vesting(trigger_backup=True, background_backup=True)
    if ok:
        st.cache_data.clear()
    return ok, msg, info


def save_stocks_data(edited_df: pd.DataFrame) -> tuple[bool, str]:
    """Legacy direct save for `assets.stocks`."""
    ok, msg = db_client.save_stocks_table(edited_df)
    if ok:
        st.cache_data.clear()
    return ok, msg


def sync_stocks_from_google_sheet() -> tuple[bool, str]:
    """Legacy Google Sheet sync for `assets.stocks`."""
    ok, msg = db_client.sync_stocks_from_gsheet()
    if ok:
        st.cache_data.clear()
    return ok, msg
