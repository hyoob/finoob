import pandas as pd


def calculate_stock_metrics(df):
    """
    Calculates vesting metrics from the materialized `assets.stocks` DataFrame.
    Properly tie-breaks same-day multi-grant vests and aggregates all grants
    vesting on the next upcoming vest date.
    """
    if df is None or df.empty:
        return {
            "current_vested_val": 0.0,
            "future_val": 0.0,
            "total_potential_val": 0.0,
            "net_shares_held": 0.0,
            "unvested_gsus": 0.0,
            "realized_count": 0,
            "auto_vested_count": 0,
            "next_vest_msg": "No data",
            "next_vest_help": None,
        }

    today = pd.to_datetime("today").normalize()
    sort_cols = ["Date"]
    if "Total_Vested_GSUs" in df.columns:
        sort_cols.append("Total_Vested_GSUs")
    elif "Total_Vested_after_tax" in df.columns:
        sort_cols.append("Total_Vested_after_tax")

    df_sorted = df.sort_values(sort_cols).copy()

    # Past/Vested
    vested_df = df_sorted[df_sorted["Date"] <= today]
    if not vested_df.empty:
        last_vested = vested_df.iloc[-1]
        current_vested_val = float(last_vested.get("Total_Vested_after_tax", 0.0) or 0.0)
        net_shares_held = float(last_vested.get("Total_Net_Shares", 0.0) or 0.0)
    else:
        current_vested_val = 0.0
        net_shares_held = 0.0

    # Status breakdown
    realized_count = int((df_sorted["Status"] == "Realized").sum()) if "Status" in df_sorted.columns else len(vested_df)
    auto_vested_count = int((df_sorted["Status"] == "Auto-Vested").sum()) if "Status" in df_sorted.columns else 0

    # Future/Unvested
    unvested_df = df_sorted[df_sorted["Date"] > today]
    if not unvested_df.empty:
        total_potential_val = float(df_sorted.iloc[-1].get("Total_Vested_after_tax", 0.0) or 0.0)
        future_val = max(0.0, total_potential_val - current_vested_val)
        unvested_gsus = float(unvested_df["GSUs"].sum())

        # Aggregate ALL grants vesting on the next vesting date
        next_vest_date = unvested_df["Date"].min()
        next_day_rows = unvested_df[unvested_df["Date"] == next_vest_date]
        next_day_gsus = float(next_day_rows["GSUs"].sum())
        next_day_grants = sorted(set(str(g) for g in next_day_rows["Grant"].dropna().tolist()))
        days_to_vest = int((next_vest_date - today).days)

        gsu_label = f"{next_day_gsus:.1f}" if abs(next_day_gsus - round(next_day_gsus)) >= 0.05 else f"{int(round(next_day_gsus))}"
        next_vest_msg = f"{gsu_label} GSUs in {days_to_vest}d"
        grants_str = ", ".join(next_day_grants)
        next_vest_help = f"On {next_vest_date.strftime('%b %d, %Y')} ({len(next_day_grants)} grant{'s' if len(next_day_grants) != 1 else ''}: {grants_str})"
    else:
        total_potential_val = current_vested_val
        future_val = 0.0
        unvested_gsus = 0.0
        next_vest_msg = "All vested"
        next_vest_help = "All shares have been vested."

    future_val = 0.0 if pd.isna(future_val) else future_val
    total_potential_val = 0.0 if pd.isna(total_potential_val) else total_potential_val

    return {
        "current_vested_val": current_vested_val,
        "future_val": future_val,
        "total_potential_val": total_potential_val,
        "net_shares_held": net_shares_held,
        "unvested_gsus": unvested_gsus,
        "realized_count": realized_count,
        "auto_vested_count": auto_vested_count,
        "next_vest_msg": next_vest_msg,
        "next_vest_help": next_vest_help,
    }
