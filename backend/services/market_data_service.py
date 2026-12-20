import datetime
from datetime import timezone

import pandas as pd
import streamlit as st
import yfinance as yf

import config


def fetch_goog_eur_monthly_history(
    ticker: str | None = None,
    fx_ticker: str = "USDEUR=X",
    start_date: str = "2021-05-01",
) -> tuple[pd.DataFrame, dict]:
    """
    Fetches split-adjusted monthly month-end closing prices for `ticker` (USD) and
    `fx_ticker` (USD -> EUR) from Yahoo Finance, plus the latest available spot price.

    Returns:
        (monthly_df, spot_info) where `monthly_df` has columns:
        ['month', 'price_date', 'goog_usd', 'usd_eur', 'goog_eur', 'is_latest', 'updated_at']
    """
    ticker = ticker or config.STOCK_TICKER
    goog_hist = yf.Ticker(ticker).history(start=start_date, auto_adjust=False)
    fx_hist = yf.Ticker(fx_ticker).history(start=start_date, auto_adjust=False)

    if goog_hist is None or goog_hist.empty:
        raise RuntimeError(f"No historical price data returned by yfinance for {ticker}")
    if fx_hist is None or fx_hist.empty:
        raise RuntimeError(f"No historical FX data returned by yfinance for {fx_ticker}")

    g_s = goog_hist["Close"].copy()
    g_s.index = pd.to_datetime(g_s.index).tz_localize(None).normalize()
    g_s = g_s[~g_s.index.duplicated(keep="last")]

    f_s = fx_hist["Close"].copy()
    f_s.index = pd.to_datetime(f_s.index).tz_localize(None).normalize()
    f_s = f_s[~f_s.index.duplicated(keep="last")]

    # Merge daily series on trading dates, forward-filling across US/FX holiday mismatches
    daily = pd.DataFrame({"goog_usd": g_s}).join(pd.DataFrame({"usd_eur": f_s}), how="outer").sort_index()
    daily["goog_usd"] = daily["goog_usd"].ffill()
    daily["usd_eur"] = daily["usd_eur"].ffill()
    daily = daily.dropna(subset=["goog_usd", "usd_eur"])
    daily["goog_eur"] = daily["goog_usd"] * daily["usd_eur"]

    # Pick the last available trading day of each calendar month
    daily["month_end"] = daily.index.to_period("M").to_timestamp("M")
    monthly = daily.groupby("month_end", as_index=False).tail(1).copy()
    monthly["price_date"] = monthly.index.date
    monthly["month"] = monthly["month_end"].dt.date

    # Also check fast_info for fresher intraday spot if available
    spot_usd = float(monthly["goog_usd"].iloc[-1])
    spot_fx = float(monthly["usd_eur"].iloc[-1])
    try:
        fi_g = yf.Ticker(ticker).fast_info
        live_g = fi_g.get("lastPrice") or fi_g.get("previousClose")
        if live_g and float(live_g) > 0:
            spot_usd = float(live_g)
    except Exception:
        pass
    try:
        fi_fx = yf.Ticker(fx_ticker).fast_info
        live_fx = fi_fx.get("lastPrice") or fi_fx.get("previousClose")
        if live_fx and float(live_fx) > 0:
            spot_fx = float(live_fx)
    except Exception:
        pass

    spot_eur = spot_usd * spot_fx

    # Ensure current calendar month row reflects freshest spot price
    now_utc = datetime.datetime.now(timezone.utc)
    cur_month_end = (pd.Timestamp(now_utc.date()).to_period("M").to_timestamp("M")).date()
    if monthly["month"].iloc[-1] == cur_month_end:
        idx_last = monthly.index[-1]
        monthly.loc[idx_last, "goog_usd"] = spot_usd
        monthly.loc[idx_last, "usd_eur"] = spot_fx
        monthly.loc[idx_last, "goog_eur"] = spot_eur
        monthly.loc[idx_last, "price_date"] = max(monthly.loc[idx_last, "price_date"], now_utc.date())
    else:
        extra = pd.DataFrame(
            [
                {
                    "month": cur_month_end,
                    "price_date": now_utc.date(),
                    "goog_usd": spot_usd,
                    "usd_eur": spot_fx,
                    "goog_eur": spot_eur,
                }
            ]
        )
        monthly = pd.concat([monthly[["month", "price_date", "goog_usd", "usd_eur", "goog_eur"]], extra], ignore_index=True)

    monthly = monthly[["month", "price_date", "goog_usd", "usd_eur", "goog_eur"]].sort_values("month").reset_index(drop=True)
    monthly["is_latest"] = False
    if not monthly.empty:
        monthly.loc[monthly.index[-1], "is_latest"] = True
    monthly["updated_at"] = now_utc

    spot_info = {
        "goog_usd": round(spot_usd, 4),
        "usd_eur": round(spot_fx, 6),
        "goog_eur": round(spot_eur, 4),
        "price_date": str(monthly["price_date"].iloc[-1]),
        "updated_at": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
    }
    return monthly, spot_info


@st.cache_data(ttl=3600)  # Cache for 1 hour to avoid excessive API calls
def get_stock_price(ticker):
    """
    Fetches current price, info, and history for a stock ticker, plus EUR conversion.
    Returns a dictionary with price info and history DataFrame, or None if it fails.
    """
    if not ticker:
        return None

    try:
        stock = yf.Ticker(ticker)
        info = stock.info
        hist = stock.history(period="max")

        if hist.empty:
            print(f"Could not fetch historical data for {ticker}")
            return None

        if not info or "currentPrice" not in info or "previousClose" not in info:
            if len(hist) < 2:
                return None
            price = float(hist["Close"].iloc[-1])
            previous_close = float(hist["Close"].iloc[-2])
            day_high = None
            day_low = None
        else:
            price = float(info.get("currentPrice"))
            previous_close = float(info.get("previousClose"))
            day_high = info.get("dayHigh")
            day_low = info.get("dayLow")

        # Also fetch USD -> EUR rate for EUR display
        usd_eur = None
        price_eur = None
        try:
            fx_fi = yf.Ticker("USDEUR=X").fast_info
            usd_eur = fx_fi.get("lastPrice") or fx_fi.get("previousClose")
            if usd_eur:
                usd_eur = float(usd_eur)
                price_eur = price * usd_eur
        except Exception:
            pass

        return {
            "price": price,
            "currency": info.get("currency", "USD"),
            "price_eur": price_eur,
            "usd_eur": usd_eur,
            "previous_close": previous_close,
            "day_high": day_high,
            "day_low": day_low,
            "name": info.get("shortName", ticker),
            "history": hist,
        }
    except Exception as e:
        print(f"Could not fetch stock data for {ticker}: {e}")
        return None
