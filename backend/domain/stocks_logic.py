import pandas as pd
import config
from backend.domain.assets_logic import _compute_xirr


DEFAULT_CGT_RATE_PCT = config.CGT_RATE_PCT
DEFAULT_CGT_ANNUAL_EXEMPTION_EUR = config.CGT_ANNUAL_EXEMPTION_EUR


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

        unit_label = f"{next_day_gsus:.1f}" if abs(next_day_gsus - round(next_day_gsus)) >= 0.05 else f"{int(round(next_day_gsus))}"
        next_vest_msg = f"{unit_label} units in {days_to_vest}d"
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


def _lot_eur_multiplier(row) -> float:
    """Returns 1.0 if row is already in EUR, or fx_rate if quoted in USD."""
    curr = str(row.get("currency") or "EUR").strip().upper()
    if curr == "USD":
        fx = pd.to_numeric(row.get("fx_rate"), errors="coerce")
        if pd.notna(fx) and float(fx) > 0:
            return float(fx)
    return 1.0


def build_stock_analytics(
    stocks_df: pd.DataFrame,
    vests_df: pd.DataFrame | None = None,
    unvested_df: pd.DataFrame | None = None,
    sales_df: pd.DataFrame | None = None,
    monthly_history_df: pd.DataFrame | None = None,
    spot_eur: float | None = None,
) -> dict:
    """
    Builds comprehensive equity analytics from native broker tables + materialized `assets.stocks`:
      - Cost basis, unrealized gain, XIRR, effective vest tax rate, and after-CGT liquidation value
      - Remaining FIFO tax lots (`held_lots_df`) after deducting logged sales
      - Monthly Mark-to-Market vs. Cost Basis attribution (`monthly_attribution_df`)
      - Upcoming vesting runway by Grant (`upcoming_runway_df`)
      - Grant-by-Grant progress & runoff table (`grants_df`)
      - Annual realized & scheduled vesting/tax scorecard (`annual_df`)
    """
    base = calculate_stock_metrics(stocks_df)
    today = pd.to_datetime("today").normalize()

    # Determine effective spot EUR price
    eff_spot_eur = float(spot_eur) if spot_eur and float(spot_eur) > 0 else 0.0
    if eff_spot_eur <= 0 and monthly_history_df is not None and not monthly_history_df.empty:
        valid_p = monthly_history_df["goog_eur"].dropna()
        if not valid_p.empty:
            eff_spot_eur = float(valid_p.iloc[-1])
    if eff_spot_eur <= 0 and base["net_shares_held"] > 0:
        eff_spot_eur = base["current_vested_val"] / base["net_shares_held"]

    # 1. Normalize realized broker vests into EUR lots
    lots = []
    vests_norm = pd.DataFrame()
    if vests_df is not None and not vests_df.empty:
        v = vests_df.copy()
        v["vest_date"] = pd.to_datetime(v.get("vest_date"), errors="coerce")
        v["award_date"] = pd.to_datetime(v.get("award_date"), errors="coerce")
        v = v[v["vest_date"].notna()].copy()
        v["gsus_vested"] = pd.to_numeric(v.get("gsus_vested"), errors="coerce").fillna(0.0)
        v["shares_deposited"] = pd.to_numeric(v.get("shares_deposited"), errors="coerce").fillna(0.0)
        v["fmv"] = pd.to_numeric(v.get("fmv"), errors="coerce").fillna(0.0)
        v["taxable_amount"] = pd.to_numeric(v.get("taxable_amount"), errors="coerce").fillna(0.0)
        v["tax_withheld"] = pd.to_numeric(v.get("tax_withheld"), errors="coerce").fillna(0.0)
        v["mult"] = v.apply(_lot_eur_multiplier, axis=1)
        v["fmv_eur"] = (v["fmv"] * v["mult"]).round(4)
        v["taxable_eur"] = (v["taxable_amount"] * v["mult"]).round(2)
        v["tax_withheld_eur"] = (v["tax_withheld"] * v["mult"]).round(2)
        v["grant_id"] = v.get("grant_id", "").fillna("").astype(str).str.strip()
        v["purno"] = v.get("purno", "").fillna("").astype(str).str.strip()
        v = v.sort_values(["vest_date", "grant_id", "purno"], ascending=True).reset_index(drop=True)
        vests_norm = v

        for _, r in v.iterrows():
            sh = float(r["shares_deposited"])
            if sh <= 0:
                continue
            fmv_e = float(r["fmv_eur"]) if float(r["fmv_eur"]) > 0 else eff_spot_eur
            lots.append(
                {
                    "vest_date": r["vest_date"],
                    "grant_id": r["grant_id"],
                    "purno": r["purno"],
                    "status": "Realized",
                    "original_shares": sh,
                    "remaining_shares": sh,
                    "cost_basis_per_share_eur": fmv_e,
                }
            )

    # Also include any Auto-Vested rows from stocks_df not yet in realized vests_df
    if stocks_df is not None and not stocks_df.empty and "Status" in stocks_df.columns:
        auto_df = stocks_df[stocks_df["Status"] == "Auto-Vested"].copy()
        for _, r in auto_df.iterrows():
            sh = float(pd.to_numeric(r.get("Net_Shares"), errors="coerce") or 0.0)
            if sh <= 0:
                continue
            fmv_e = float(pd.to_numeric(r.get("Vest_FMV_EUR"), errors="coerce") or eff_spot_eur)
            lots.append(
                {
                    "vest_date": pd.to_datetime(r["Date"]),
                    "grant_id": str(r.get("Grant") or "").strip(),
                    "purno": "Auto-Vested",
                    "status": "Auto-Vested",
                    "original_shares": sh,
                    "remaining_shares": sh,
                    "cost_basis_per_share_eur": fmv_e,
                }
            )

    lots.sort(key=lambda x: (x["vest_date"], x["grant_id"], x["purno"]))

    # Deduct any logged share sales in strict FIFO order
    total_shares_sold = 0.0
    if sales_df is not None and not sales_df.empty and "shares_sold" in sales_df.columns:
        total_shares_sold = float(pd.to_numeric(sales_df["shares_sold"], errors="coerce").fillna(0.0).sum())

    rem_to_deduct = total_shares_sold
    for lot in lots:
        if rem_to_deduct <= 1e-9:
            break
        take = min(lot["remaining_shares"], rem_to_deduct)
        lot["remaining_shares"] = round(lot["remaining_shares"] - take, 6)
        rem_to_deduct = round(rem_to_deduct - take, 6)

    held_rows = []
    for lot in lots:
        rem = float(lot["remaining_shares"])
        if rem <= 1e-6:
            continue
        cb_ps = float(lot["cost_basis_per_share_eur"])
        cb_tot = rem * cb_ps
        cur_val = rem * eff_spot_eur
        gain_e = cur_val - cb_tot
        gain_p = (gain_e / cb_tot * 100.0) if cb_tot > 0 else 0.0
        held_rows.append(
            {
                "vest_date": lot["vest_date"],
                "grant_id": lot["grant_id"],
                "purno": lot["purno"],
                "status": lot["status"],
                "remaining_shares": round(rem, 4),
                "cost_basis_per_share_eur": round(cb_ps, 2),
                "cost_basis_total_eur": round(cb_tot, 2),
                "current_value_eur": round(cur_val, 2),
                "unrealized_gain_eur": round(gain_e, 2),
                "gain_pct": round(gain_p, 1),
            }
        )
    held_lots_df = pd.DataFrame(held_rows)

    # 2. Core Portfolio KPIs
    if not held_lots_df.empty:
        net_shares_held = float(held_lots_df["remaining_shares"].sum())
        cost_basis_eur = float(held_lots_df["cost_basis_total_eur"].sum())
        current_vested_val = round(net_shares_held * eff_spot_eur, 2) if eff_spot_eur > 0 else base["current_vested_val"]
    else:
        net_shares_held = base["net_shares_held"]
        cost_basis_eur = 0.0
        current_vested_val = base["current_vested_val"]

    avg_cost_basis_eur = (cost_basis_eur / net_shares_held) if net_shares_held > 0 else 0.0
    unrealized_gain_eur = round(current_vested_val - cost_basis_eur, 2) if cost_basis_eur > 0 else 0.0
    unrealized_gain_pct = round((unrealized_gain_eur / cost_basis_eur) * 100.0, 1) if cost_basis_eur > 0 else 0.0

    # Estimated CGT on full liquidation using configured CGT rate and annual exemption
    est_taxable_gain = max(0.0, unrealized_gain_eur - config.CGT_ANNUAL_EXEMPTION_EUR)
    est_cgt_eur = round(est_taxable_gain * (config.CGT_RATE_PCT / 100.0), 2)
    after_cgt_value_eur = round(current_vested_val - est_cgt_eur, 2)

    # XIRR on held lots
    xirr_pct = None
    if not held_lots_df.empty and current_vested_val > 0:
        cfs = [
            (r["vest_date"], -float(r["cost_basis_total_eur"]))
            for _, r in held_lots_df.iterrows()
            if float(r["cost_basis_total_eur"]) > 0
        ]
        cfs.append((today, current_vested_val))
        xirr_pct = _compute_xirr(cfs)

    # Realized tax withholding totals
    if not vests_norm.empty:
        total_taxable_vested_eur = round(float(vests_norm["taxable_eur"].sum()), 2)
        total_tax_withheld_eur = round(float(vests_norm["tax_withheld_eur"].sum()), 2)
        tot_gsus_realized = float(vests_norm["gsus_vested"].sum())
        tot_dep_realized = float(vests_norm["shares_deposited"].sum())
        eff_deposit_ratio = (tot_dep_realized / tot_gsus_realized) if tot_gsus_realized > 0 else 0.50
        eff_tax_rate_pct = (
            round((total_tax_withheld_eur / total_taxable_vested_eur) * 100.0, 1)
            if total_taxable_vested_eur > 0
            else round((1.0 - eff_deposit_ratio) * 100.0, 1)
        )
    else:
        total_taxable_vested_eur = 0.0
        total_tax_withheld_eur = 0.0
        eff_deposit_ratio = 0.50
        eff_tax_rate_pct = 50.0

    # 3. Monthly Portfolio Value vs. Cost Basis Attribution
    monthly_attribution_df = pd.DataFrame()
    if monthly_history_df is not None and not monthly_history_df.empty:
        mh = monthly_history_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
        mh["month_dt"] = pd.to_datetime(mh["month"])
        mh["month_str"] = mh["month_dt"].dt.strftime("%Y-%m")

        # Compute cumulative cost basis of net deposited shares as of each month end
        lot_dates = [l["vest_date"] for l in lots]
        lot_costs = [l["original_shares"] * l["cost_basis_per_share_eur"] for l in lots]
        lot_shares = [l["original_shares"] for l in lots]

        cb_series = []
        for _, mrow in mh.iterrows():
            mdt = mrow["month_dt"]
            held_m = float(mrow.get("net_shares_held", 0.0) or 0.0)
            cum_cost = sum(c for dt, c in zip(lot_dates, lot_costs) if dt <= mdt)
            cum_sh = sum(s for dt, s in zip(lot_dates, lot_shares) if dt <= mdt)
            # Adjust proportionally if shares were sold
            if cum_sh > 0 and held_m < cum_sh:
                cum_cost = cum_cost * (held_m / cum_sh)
            cb_series.append(round(cum_cost, 2))

        mh["cost_basis_eur"] = cb_series
        mh["market_value_eur"] = mh["balance"].fillna(0.0).round(2)
        mh["unrealized_gain_eur"] = (mh["market_value_eur"] - mh["cost_basis_eur"]).round(2)
        monthly_attribution_df = mh[
            ["month_str", "month_dt", "net_shares_held", "goog_eur", "cost_basis_eur", "market_value_eur", "unrealized_gain_eur"]
        ]

    # 4. Upcoming Vesting Runway by Grant (Quarterly & Monthly)
    upcoming_runway_df = pd.DataFrame()
    unv_norm = pd.DataFrame()
    if unvested_df is not None and not unvested_df.empty:
        u = unvested_df.copy()
        u["vest_date"] = pd.to_datetime(u.get("vest_date"), errors="coerce")
        u["grant_date"] = pd.to_datetime(u.get("grant_date"), errors="coerce")
        u = u[u["vest_date"].notna()].copy()
        u["total_gsus"] = pd.to_numeric(u.get("total_gsus"), errors="coerce").fillna(0.0)
        u["deus"] = pd.to_numeric(u.get("deus"), errors="coerce").fillna(0.0)
        u["grant_id"] = u.get("grant_id", "").fillna("").astype(str).str.strip()
        unv_norm = u

    if stocks_df is not None and not stocks_df.empty:
        fut = stocks_df[stocks_df["Date"] > today].copy()
        if not fut.empty:
            fut["year"] = fut["Date"].dt.strftime("%Y")
            fut["quarter"] = fut["Date"].dt.to_period("Q").astype(str)
            fut["quarter_sort"] = fut["Date"].dt.year * 10 + fut["Date"].dt.quarter
            fut["grant_id"] = fut.get("Grant", "Unknown").fillna("Unknown").astype(str).str.strip()
            fut["gsus"] = pd.to_numeric(fut.get("GSUs"), errors="coerce").fillna(0.0)
            fut["est_net_shares"] = pd.to_numeric(fut.get("Net_Shares"), errors="coerce").fillna(
                fut["gsus"] * eff_deposit_ratio
            )
            fut["est_after_tax_eur"] = (fut["est_net_shares"] * eff_spot_eur).round(0)
            upcoming_runway_df = (
                fut.groupby(["quarter", "quarter_sort", "grant_id"], as_index=False)
                .agg(
                    gsus=("gsus", "sum"),
                    est_net_shares=("est_net_shares", "sum"),
                    est_after_tax_eur=("est_after_tax_eur", "sum"),
                )
                .sort_values(["quarter_sort", "grant_id"])
                .reset_index(drop=True)
            )
            upcoming_runway_df["gsus"] = upcoming_runway_df["gsus"].round(2)
            upcoming_runway_df["est_after_tax_eur"] = upcoming_runway_df["est_after_tax_eur"].round(0)

    # 5. Grant-by-Grant Progress & Runoff Table
    grant_ids = set()
    if not vests_norm.empty:
        grant_ids |= set(vests_norm["grant_id"].unique().tolist())
    if not unv_norm.empty:
        grant_ids |= set(unv_norm["grant_id"].unique().tolist())
    if stocks_df is not None and not stocks_df.empty and "Grant" in stocks_df.columns:
        grant_ids |= set(stocks_df["Grant"].dropna().astype(str).str.strip().unique().tolist())
    grant_ids.discard("")

    grant_rows = []
    for gid in sorted(grant_ids):
        v_g = vests_norm[vests_norm["grant_id"] == gid] if not vests_norm.empty else pd.DataFrame()
        u_g = unv_norm[(unv_norm["grant_id"] == gid) & (unv_norm["vest_date"] > today)] if not unv_norm.empty else pd.DataFrame()
        h_g = held_lots_df[held_lots_df["grant_id"] == gid] if not held_lots_df.empty else pd.DataFrame()

        award_dt = None
        if not v_g.empty and v_g["award_date"].notna().any():
            award_dt = v_g["award_date"].dropna().min()
        elif not u_g.empty and u_g["grant_date"].notna().any():
            award_dt = u_g["grant_date"].dropna().min()

        vested_gsus = float(v_g["gsus_vested"].sum()) if not v_g.empty else 0.0
        unvested_gsus_g = float(u_g["total_gsus"].sum()) if not u_g.empty else 0.0
        tot_gsus_g = vested_gsus + unvested_gsus_g
        vested_pct = round((vested_gsus / tot_gsus_g) * 100.0, 1) if tot_gsus_g > 0 else 100.0

        deus_g = float(u_g["deus"].sum()) if not u_g.empty else 0.0
        held_sh_g = float(h_g["remaining_shares"].sum()) if not h_g.empty else 0.0
        cb_g = float(h_g["cost_basis_total_eur"].sum()) if not h_g.empty else 0.0
        cur_val_g = float(h_g["current_value_eur"].sum()) if not h_g.empty else 0.0
        gain_g = round(cur_val_g - cb_g, 0) if cb_g > 0 else 0.0
        gain_pct_g = round((gain_g / cb_g) * 100.0, 1) if cb_g > 0 else 0.0
        avg_vest_p = round(cb_g / held_sh_g, 2) if held_sh_g > 0 else 0.0
        unv_val_g = round(unvested_gsus_g * eff_deposit_ratio * eff_spot_eur, 0)

        final_vest_dt = None
        if not u_g.empty:
            final_vest_dt = u_g["vest_date"].max()
        elif not v_g.empty:
            final_vest_dt = v_g["vest_date"].max()

        grant_rows.append(
            {
                "grant_id": gid,
                "award_date": str(award_dt.date()) if pd.notna(award_dt) else "—",
                "status": "Active" if unvested_gsus_g > 0.01 else "Fully Vested",
                "vested_pct": vested_pct,
                "vested_gsus": round(vested_gsus, 1),
                "unvested_gsus": round(unvested_gsus_g, 1),
                "deus": round(deus_g, 2),
                "net_shares_held": round(held_sh_g, 2),
                "avg_vest_price_eur": avg_vest_p,
                "current_value_eur": round(cur_val_g, 0),
                "unrealized_gain_eur": round(gain_g, 0),
                "gain_pct": gain_pct_g,
                "unvested_value_eur": unv_val_g,
                "final_vest_date": str(final_vest_dt.date()) if pd.notna(final_vest_dt) else "—",
            }
        )
    grants_df = (
        pd.DataFrame(grant_rows).sort_values(["award_date", "grant_id"], ascending=[False, True]).reset_index(drop=True)
        if grant_rows
        else pd.DataFrame()
    )

    # 6. Annual Equity & Tax Scorecard (Realized + Scheduled Future Years)
    all_years = set()
    if not vests_norm.empty:
        all_years |= set(vests_norm["vest_date"].dt.year.unique().tolist())
    if stocks_df is not None and not stocks_df.empty:
        all_years |= set(stocks_df["Date"].dt.year.unique().tolist())

    annual_rows = []
    for yr in sorted(all_years, reverse=True):
        v_y = vests_norm[vests_norm["vest_date"].dt.year == yr] if not vests_norm.empty else pd.DataFrame()
        s_fut_y = (
            stocks_df[(stocks_df["Date"].dt.year == yr) & (stocks_df["Date"] > today)]
            if stocks_df is not None and not stocks_df.empty
            else pd.DataFrame()
        )

        r_gsus = float(v_y["gsus_vested"].sum()) if not v_y.empty else 0.0
        f_gsus = float(s_fut_y["GSUs"].sum()) if not s_fut_y.empty else 0.0
        gross_eur = float(v_y["taxable_eur"].sum()) if not v_y.empty else 0.0
        tax_eur = float(v_y["tax_withheld_eur"].sum()) if not v_y.empty else 0.0
        net_sh = float(v_y["shares_deposited"].sum()) if not v_y.empty else 0.0
        cb_y = float((v_y["shares_deposited"] * v_y["fmv_eur"]).sum()) if not v_y.empty else 0.0
        cur_val_y = net_sh * eff_spot_eur
        gain_pct_y = round(((cur_val_y - cb_y) / cb_y) * 100.0, 1) if cb_y > 0 else None
        eff_tax_y = round((tax_eur / gross_eur) * 100.0, 1) if gross_eur > 0 else None
        fut_after_tax = round(f_gsus * eff_deposit_ratio * eff_spot_eur, 0)

        if r_gsus > 0 and f_gsus > 0:
            p_type = "In Progress"
        elif f_gsus > 0:
            p_type = "Scheduled"
        else:
            p_type = "Realized"

        annual_rows.append(
            {
                "year": str(yr),
                "status": p_type,
                "gsus": round(r_gsus + f_gsus, 1),
                "gross_vested_eur": round(gross_eur, 0) if gross_eur > 0 else None,
                "tax_withheld_eur": round(tax_eur, 0) if tax_eur > 0 else None,
                "eff_tax_pct": eff_tax_y,
                "net_shares": round(net_sh, 2) if net_sh > 0 else None,
                "vest_cost_basis_eur": round(cb_y, 0) if cb_y > 0 else None,
                "current_value_eur": round(cur_val_y, 0) if net_sh > 0 else None,
                "gain_pct": gain_pct_y,
                "scheduled_after_tax_eur": fut_after_tax if f_gsus > 0 else None,
            }
        )
    annual_df = pd.DataFrame(annual_rows)

    kpis = {
        **base,
        "current_vested_val": current_vested_val,
        "net_shares_held": round(net_shares_held, 3),
        "spot_eur": round(eff_spot_eur, 2),
        "cost_basis_eur": round(cost_basis_eur, 2),
        "avg_cost_basis_eur": round(avg_cost_basis_eur, 2),
        "unrealized_gain_eur": unrealized_gain_eur,
        "unrealized_gain_pct": unrealized_gain_pct,
        "est_cgt_eur": est_cgt_eur,
        "after_cgt_value_eur": after_cgt_value_eur,
        "xirr_pct": xirr_pct,
        "total_taxable_vested_eur": total_taxable_vested_eur,
        "total_tax_withheld_eur": total_tax_withheld_eur,
        "effective_tax_rate_pct": eff_tax_rate_pct,
        "effective_deposit_ratio": eff_deposit_ratio,
        "total_shares_sold": round(total_shares_sold, 3),
    }

    return {
        "kpis": kpis,
        "held_lots_df": held_lots_df,
        "monthly_attribution_df": monthly_attribution_df,
        "upcoming_runway_df": upcoming_runway_df,
        "grants_df": grants_df,
        "annual_df": annual_df,
    }


def simulate_fifo_sale(
    held_lots_df: pd.DataFrame,
    shares_to_sell: float,
    sell_price_eur: float,
    cgt_rate_pct: float | None = None,
    annual_exemption_eur: float | None = None,
) -> dict:
    """
    Simulates selling `shares_to_sell` under strict FIFO (First-In, First-Out)
    lot order, returning exact cost basis, taxable gain, CGT liability, net EUR cash-in-hand,
    and the itemized list of lots consumed.
    """
    if cgt_rate_pct is None:
        cgt_rate_pct = config.CGT_RATE_PCT
    if annual_exemption_eur is None:
        annual_exemption_eur = config.CGT_ANNUAL_EXEMPTION_EUR
    empty = {
        "shares_sold": 0.0,
        "gross_proceeds_eur": 0.0,
        "fifo_cost_basis_eur": 0.0,
        "avg_fifo_cost_eur": 0.0,
        "gross_gain_eur": 0.0,
        "exemption_used_eur": 0.0,
        "taxable_gain_eur": 0.0,
        "cgt_eur": 0.0,
        "net_proceeds_eur": 0.0,
        "effective_cgt_pct": 0.0,
        "remaining_shares": 0.0,
        "lots_consumed_df": pd.DataFrame(),
    }
    if held_lots_df is None or held_lots_df.empty or shares_to_sell <= 0 or sell_price_eur <= 0:
        if held_lots_df is not None and not held_lots_df.empty:
            empty["remaining_shares"] = round(float(held_lots_df["remaining_shares"].sum()), 3)
        return empty

    lots = held_lots_df.sort_values(["vest_date", "grant_id", "purno"], ascending=True).reset_index(drop=True)
    total_avail = float(lots["remaining_shares"].sum())
    target = min(float(shares_to_sell), total_avail)

    rem = target
    consumed_rows = []
    tot_cost = 0.0
    for _, r in lots.iterrows():
        if rem <= 1e-9:
            break
        avail = float(r["remaining_shares"])
        take = min(avail, rem)
        cb_ps = float(r["cost_basis_per_share_eur"])
        lot_cost = take * cb_ps
        lot_proc = take * float(sell_price_eur)
        lot_gain = lot_proc - lot_cost
        tot_cost += lot_cost
        consumed_rows.append(
            {
                "vest_date": pd.to_datetime(r["vest_date"]).date(),
                "grant_id": r["grant_id"],
                "shares_sold": round(take, 4),
                "vest_fmv_eur": round(cb_ps, 2),
                "cost_basis_eur": round(lot_cost, 2),
                "proceeds_eur": round(lot_proc, 2),
                "gain_eur": round(lot_gain, 2),
            }
        )
        rem = round(rem - take, 6)

    gross_proceeds = round(target * float(sell_price_eur), 2)
    fifo_cost = round(tot_cost, 2)
    gross_gain = round(gross_proceeds - fifo_cost, 2)
    exemption = min(max(0.0, gross_gain), max(0.0, float(annual_exemption_eur)))
    taxable_gain = max(0.0, round(gross_gain - exemption, 2))
    cgt_eur = round(taxable_gain * (float(cgt_rate_pct) / 100.0), 2)
    net_proceeds = round(gross_proceeds - cgt_eur, 2)
    eff_cgt_pct = round((cgt_eur / gross_proceeds) * 100.0, 1) if gross_proceeds > 0 else 0.0

    return {
        "shares_sold": round(target, 3),
        "gross_proceeds_eur": gross_proceeds,
        "fifo_cost_basis_eur": fifo_cost,
        "avg_fifo_cost_eur": round(fifo_cost / target, 2) if target > 0 else 0.0,
        "gross_gain_eur": gross_gain,
        "exemption_used_eur": round(exemption, 2),
        "taxable_gain_eur": taxable_gain,
        "cgt_eur": cgt_eur,
        "net_proceeds_eur": net_proceeds,
        "effective_cgt_pct": eff_cgt_pct,
        "remaining_shares": round(max(0.0, total_avail - target), 3),
        "lots_consumed_df": pd.DataFrame(consumed_rows),
    }


def simulate_price_fx_scenario(kpis: dict, sim_goog_usd: float, sim_usd_eur: float) -> dict:
    """Revalues vested & unvested holdings under a hypothetical USD stock price and USD/EUR FX rate."""
    sim_eur = float(sim_goog_usd) * float(sim_usd_eur)
    net_sh = float(kpis.get("net_shares_held", 0.0) or 0.0)
    unv_gsus = float(kpis.get("unvested_gsus", 0.0) or 0.0)
    dep_ratio = float(kpis.get("effective_deposit_ratio", 0.50) or 0.50)
    cost_basis = float(kpis.get("cost_basis_eur", 0.0) or 0.0)

    sim_vested = round(net_sh * sim_eur, 2)
    sim_unvested = round(unv_gsus * dep_ratio * sim_eur, 2)
    sim_gain = round(sim_vested - cost_basis, 2) if cost_basis > 0 else 0.0
    sim_cgt = round(max(0.0, sim_gain - config.CGT_ANNUAL_EXEMPTION_EUR) * (config.CGT_RATE_PCT / 100.0), 2)
    sim_after_cgt = round(sim_vested - sim_cgt, 2)

    cur_vested = float(kpis.get("current_vested_val", 0.0) or 0.0)
    cur_unvested = float(kpis.get("future_val", 0.0) or 0.0)
    return {
        "sim_eur_price": round(sim_eur, 2),
        "sim_vested_val": sim_vested,
        "vested_delta": round(sim_vested - cur_vested, 2),
        "sim_after_cgt_val": sim_after_cgt,
        "sim_unvested_val": sim_unvested,
        "unvested_delta": round(sim_unvested - cur_unvested, 2),
        "sim_total_potential": round(sim_vested + sim_unvested, 2),
        "total_delta": round((sim_vested + sim_unvested) - (cur_vested + cur_unvested), 2),
    }
