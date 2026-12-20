import pandas as pd


def calculate_loan_portfolio_summary(loans_df, loan_tx_df):
    """
    Computes per-loan funding/repayment progress and overall portfolio KPIs
    by combining dim_loans with matched bank transactions.
    Returns (summary_df, kpis_dict).
    """
    empty_kpis = {
        "total_principal": 0.0,
        "total_funded": 0.0,
        "total_repaid": 0.0,
        "total_remaining": 0.0,
        "overall_repaid_pct": 0.0,
        "active_count": 0,
    }
    if loans_df is None or loans_df.empty:
        return pd.DataFrame(), empty_kpis

    funded_by_loan = {}
    repaid_by_loan = {}
    if loan_tx_df is not None and not loan_tx_df.empty and "loan_id" in loan_tx_df.columns:
        for lid, grp in loan_tx_df.groupby("loan_id"):
            debits = pd.to_numeric(grp.get("debit", 0.0), errors="coerce").fillna(0.0)
            credits = pd.to_numeric(grp.get("credit", 0.0), errors="coerce").fillna(0.0)
            # Net outflow on funding / repayment labels mirrors view_loan_receivables: SUM(debit - credit)
            funded_mask = grp.get("loan_flow_type", "") == "Funding (Outflow)"
            repaid_mask = grp.get("loan_flow_type", "") == "Repayment (Inflow)"
            funded_amt = float((debits[funded_mask] - credits[funded_mask]).sum())
            repaid_amt = float((credits[repaid_mask] - debits[repaid_mask]).sum())
            funded_by_loan[str(lid)] = round(max(0.0, funded_amt), 2)
            repaid_by_loan[str(lid)] = round(max(0.0, repaid_amt), 2)

    rows = []
    for _, r in loans_df.iterrows():
        lid = str(r.get("loan_id") or "").strip()
        if not lid:
            continue
        principal = round(float(pd.to_numeric(r.get("initial_principal"), errors="coerce") or 0.0), 2)
        funded = funded_by_loan.get(lid, principal)
        repaid = repaid_by_loan.get(lid, 0.0)
        base_amt = funded if funded > 0 else principal
        remaining = round(max(0.0, base_amt - repaid), 2)
        repaid_pct = round((repaid / base_amt) * 100.0, 1) if base_amt > 0 else 0.0
        status_str = str(r.get("status") or "Active").strip()

        rows.append({
            "loan_id": lid,
            "borrower_name": str(r.get("borrower_name") or "").strip(),
            "status": status_str,
            "start_date": r.get("start_date"),
            "initial_principal": principal,
            "total_funded": funded,
            "total_repaid": repaid,
            "remaining_balance": remaining,
            "repaid_pct": min(100.0, max(0.0, repaid_pct)),
            "funding_label": str(r.get("funding_label") or "").strip(),
            "transaction_label": str(r.get("transaction_label") or "").strip(),
        })

    summary_df = pd.DataFrame(rows)
    if summary_df.empty:
        return summary_df, empty_kpis

    total_principal = round(float(summary_df["initial_principal"].sum()), 2)
    total_funded = round(float(summary_df["total_funded"].sum()), 2)
    total_repaid = round(float(summary_df["total_repaid"].sum()), 2)
    total_remaining = round(float(summary_df["remaining_balance"].sum()), 2)
    denom = total_funded if total_funded > 0 else total_principal
    overall_repaid_pct = round((total_repaid / denom) * 100.0, 1) if denom > 0 else 0.0
    active_count = int((summary_df["status"].str.lower() == "active").sum())

    return summary_df, {
        "total_principal": total_principal,
        "total_funded": total_funded,
        "total_repaid": total_repaid,
        "total_remaining": total_remaining,
        "overall_repaid_pct": overall_repaid_pct,
        "active_count": active_count,
    }


def validate_loans_dataframe(loans_df):
    """
    Validates edited dim_loans rows before saving to BigQuery.
    Returns (is_valid, error_message).
    """
    if loans_df is None or loans_df.empty:
        return False, "At least one loan row is required."

    seen_ids = set()
    valid_rows = 0
    for idx, r in loans_df.iterrows():
        lid = str(r.get("loan_id") or "").strip()
        borrower = str(r.get("borrower_name") or "").strip()
        if not lid and not borrower:
            continue
        valid_rows += 1
        if not lid:
            return False, f"Row {idx + 1}: `loan_id` is required."
        if not borrower:
            return False, f"Row {idx + 1} (`{lid}`): `borrower_name` is required."
        if lid in seen_ids:
            return False, f"Duplicate `loan_id` found: `{lid}`."
        seen_ids.add(lid)

        if pd.isna(pd.to_datetime(r.get("start_date"), errors="coerce")):
            return False, f"Row {idx + 1} (`{lid}`): Valid `start_date` is required."

    if valid_rows == 0:
        return False, "At least one valid loan row is required."

    return True, None


def calculate_property_summary(prop_df, mortgage_schedule_df=None):
    """
    Computes latest property valuation(s), current mortgage balance, net home equity, and LTV %.
    """
    latest_val_total = 0.0
    latest_date_str = "—"

    if prop_df is not None and not prop_df.empty:
        work = prop_df.copy()
        work["property_name"] = work["property_name"].fillna("").astype(str).str.strip()
        work = work[work["property_name"] != ""]
        if not work.empty:
            work["_dt"] = pd.to_datetime(work["valuation_date"], errors="coerce")
            work["valuation_amount"] = pd.to_numeric(work["valuation_amount"], errors="coerce").fillna(0.0)
            work = work.sort_values(by=["property_name", "_dt"], ascending=[True, False])
            latest_per_prop = work.groupby("property_name", as_index=False).first()
            latest_val_total = round(float(latest_per_prop["valuation_amount"].sum()), 2)
            max_dt = latest_per_prop["_dt"].max()
            if pd.notna(max_dt):
                latest_date_str = str(max_dt.date())

    current_mortgage_bal = 0.0
    if mortgage_schedule_df is not None and not mortgage_schedule_df.empty:
        sched = mortgage_schedule_df.copy()
        sched["_month_dt"] = pd.to_datetime(sched["month"], errors="coerce")
        today_dt = pd.Timestamp.today()
        past_or_cur = sched[sched["_month_dt"] <= today_dt]
        target_row = past_or_cur.sort_values("_month_dt").iloc[-1] if not past_or_cur.empty else sched.iloc[0]
        current_mortgage_bal = round(abs(float(target_row.get("balance") or 0.0)), 2)

    net_equity = round(latest_val_total - current_mortgage_bal, 2)
    ltv_pct = round((current_mortgage_bal / latest_val_total) * 100.0, 1) if latest_val_total > 0 else 0.0

    return {
        "latest_valuation": latest_val_total,
        "latest_valuation_date": latest_date_str,
        "current_mortgage_balance": current_mortgage_bal,
        "net_home_equity": net_equity,
        "ltv_pct": ltv_pct,
    }


def validate_property_assets_dataframe(prop_df):
    """
    Validates edited dim_property_assets rows before saving to BigQuery.
    Returns (is_valid, error_message).
    """
    if prop_df is None or prop_df.empty:
        return False, "At least one property valuation row is required."

    valid_rows = 0
    for idx, r in prop_df.iterrows():
        pname = str(r.get("property_name") or "").strip()
        if not pname:
            continue
        valid_rows += 1
        if pd.isna(pd.to_datetime(r.get("valuation_date"), errors="coerce")):
            return False, f"Row {idx + 1} (`{pname}`): Valid `valuation_date` is required."
        amt = pd.to_numeric(r.get("valuation_amount"), errors="coerce")
        if pd.isna(amt) or float(amt) <= 0:
            return False, f"Row {idx + 1} (`{pname}`): `valuation_amount` must be greater than 0."

    if valid_rows == 0:
        return False, "At least one valid property valuation row is required."

    return True, None


def calculate_pension_summary(pension_monthly_df, pension_raw_df=None):
    """
    Computes summary KPIs from view_pension_monthly and raw_pension_gsheet.
    """
    if pension_monthly_df is None or pension_monthly_df.empty:
        return {
            "current_balance": 0.0,
            "total_contributions": 0.0,
            "investment_gain": 0.0,
            "investment_gain_pct": 0.0,
            "latest_month": "—",
            "total_units": 0.0,
            "latest_unit_price": 0.0,
        }

    work = pension_monthly_df.copy()
    work["_dt"] = pd.to_datetime(work["month"], errors="coerce")
    work = work.sort_values("_dt", ascending=False).reset_index(drop=True)
    latest = work.iloc[0]

    cur_bal = round(float(latest.get("balance") or 0.0), 2)
    tot_contrib = round(float(latest.get("total_contributions") or 0.0), 2)
    gain = round(cur_bal - tot_contrib, 2)
    gain_pct = round((gain / tot_contrib) * 100.0, 1) if tot_contrib > 0 else 0.0
    latest_month_str = str(latest["_dt"].date()) if pd.notna(latest["_dt"]) else "—"

    total_units = 0.0
    latest_price = 0.0
    if pension_raw_df is not None and not pension_raw_df.empty:
        raw = pension_raw_df.copy()
        total_units = round(float(pd.to_numeric(raw.get("Units"), errors="coerce").fillna(0.0).sum()), 2)
        raw["_dt"] = pd.to_datetime(raw.get("Effective_Date"), errors="coerce")
        raw = raw.sort_values("_dt", ascending=False)
        latest_price = round(float(pd.to_numeric(raw.iloc[0].get("Price"), errors="coerce") or 0.0), 2)

    return {
        "current_balance": cur_bal,
        "total_contributions": tot_contrib,
        "investment_gain": gain,
        "investment_gain_pct": gain_pct,
        "latest_month": latest_month_str,
        "total_units": total_units,
        "latest_unit_price": latest_price,
    }


def _compute_xirr(cashflows: list[tuple[pd.Timestamp, float]]) -> float | None:
    """
    Computes annualized money-weighted internal rate of return (XIRR, as a percentage)
    from a list of `(date, amount)` cashflows (negative = contribution, positive = ending value).
    Uses Newton-Raphson with a bisection fallback for stability.
    """
    if not cashflows or len(cashflows) < 2:
        return None

    clean = [(pd.Timestamp(dt), float(amt)) for dt, amt in cashflows if pd.notna(dt) and amt != 0.0]
    if len(clean) < 2:
        return None

    has_pos = any(a > 0 for _, a in clean)
    has_neg = any(a < 0 for _, a in clean)
    if not (has_pos and has_neg):
        return None

    clean.sort(key=lambda x: x[0])
    d0 = clean[0][0]
    years = [((dt - d0).days / 365.0) for dt, _ in clean]
    amounts = [a for _, a in clean]
    if max(years) <= 0.0:
        return None

    def _npv(rate: float) -> float:
        if rate <= -0.9999:
            return float("inf")
        return sum(a / ((1.0 + rate) ** t) for a, t in zip(amounts, years))

    def _dnpv(rate: float) -> float:
        return sum(-t * a / ((1.0 + rate) ** (t + 1.0)) for a, t in zip(amounts, years))

    # Newton-Raphson
    r = 0.08
    for _ in range(60):
        f_val = _npv(r)
        if abs(f_val) < 1e-4:
            return round(r * 100.0, 2)
        df_val = _dnpv(r)
        if abs(df_val) < 1e-12:
            break
        r_next = r - f_val / df_val
        if r_next <= -0.99 or r_next > 10.0:
            break
        if abs(r_next - r) < 1e-7:
            return round(r_next * 100.0, 2)
        r = r_next

    # Bisection fallback
    lo, hi = -0.95, 5.0
    f_lo, f_hi = _npv(lo), _npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        f_mid = _npv(mid)
        if abs(f_mid) < 1e-4 or (hi - lo) < 1e-7:
            return round(mid * 100.0, 2)
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return round(0.5 * (lo + hi) * 100.0, 2)


def _classify_pension_contribution(contrib_type: str) -> str:
    """Normalizes pension Contribution_Type into 'Employee', 'Employer', or 'Other'."""
    s = str(contrib_type or "").strip().lower()
    if "employer" in s:
        return "Employer"
    if "employee" in s or "avc" in s or "additional voluntary" in s or "personal" in s:
        return "Employee"
    return "Other"


def build_pension_analytics(pension_monthly_df, pension_raw_df=None) -> dict:
    """
    Builds comprehensive pension analytics from `assets.raw_pension_gsheet` (and `view_pension_monthly`):
      - KPI summary (current value, employee vs employer contributions, gain, XIRR, unit price vs avg cost, monthly run-rate)
      - Monthly growth & attribution time series (`monthly_df`)
      - Annual scorecard (`annual_df`) with Modified Dietz annual returns
      - Per-fund summary (`funds_df`) & detected fund switches (`fund_switches`)
    """
    base_summary = calculate_pension_summary(pension_monthly_df, pension_raw_df)
    empty_result = {
        "kpis": {
            **base_summary,
            "latest_date": base_summary.get("latest_month", "—"),
            "active_fund": "—",
            "employee_contributions": 0.0,
            "employer_contributions": 0.0,
            "other_contributions": 0.0,
            "xirr_pct": None,
            "latest_unit_price_eur": round(base_summary.get("latest_unit_price", 0.0) / 100.0, 4),
            "avg_unit_cost_eur": 0.0,
            "unit_price_gain_pct": 0.0,
            "current_monthly_contribution": 0.0,
            "current_monthly_employee": 0.0,
            "current_monthly_employer": 0.0,
            "fund_switches": [],
        },
        "monthly_df": pd.DataFrame(),
        "annual_df": pd.DataFrame(),
        "funds_df": pd.DataFrame(),
    }

    if pension_raw_df is None or pension_raw_df.empty:
        return empty_result

    raw = pension_raw_df.copy()
    raw["_dt"] = pd.to_datetime(raw.get("Effective_Date"), errors="coerce")
    raw = raw[raw["_dt"].notna()].copy()
    if raw.empty:
        return empty_result

    raw["Units"] = pd.to_numeric(raw.get("Units"), errors="coerce").fillna(0.0)
    raw["Amount"] = pd.to_numeric(raw.get("Amount"), errors="coerce").fillna(0.0)
    raw["Price"] = pd.to_numeric(raw.get("Price"), errors="coerce").fillna(0.0)
    raw["Transaction_Type"] = raw.get("Transaction_Type", "").fillna("").astype(str).str.strip()
    raw["Contribution_Type"] = raw.get("Contribution_Type", "").fillna("").astype(str).str.strip()
    raw["Fund"] = raw.get("Fund", "Pension Fund").fillna("Pension Fund").astype(str).str.strip()
    raw.loc[raw["Fund"] == "", "Fund"] = "Pension Fund"

    # Detect whether Price is quoted in cents (e.g. 214.2 -> €2.142) vs euros
    pos_rows = raw[(raw["Units"].abs() > 0.01) & (raw["Amount"].abs() > 0.01) & (raw["Price"] > 0)]
    if not pos_rows.empty:
        implied_ratio = (pos_rows["Price"] * pos_rows["Units"].abs() / pos_rows["Amount"].abs()).median()
        price_divisor = 100.0 if implied_ratio > 20.0 else 1.0
    else:
        price_divisor = 100.0

    raw["price_eur"] = raw["Price"] / price_divisor
    raw["month"] = raw["_dt"].dt.strftime("%Y-%m")
    raw["year"] = raw["_dt"].dt.strftime("%Y")
    raw["contrib_bucket"] = raw["Contribution_Type"].map(_classify_pension_contribution)

    # Identify contribution rows (exclude internal fund switches / transfers)
    is_switch = raw["Transaction_Type"].str.lower().str.contains("switch|realign|transfer", na=False)
    raw["is_switch"] = is_switch
    raw["is_contrib"] = ~is_switch

    raw = raw.sort_values(["_dt", "Fund", "Transaction_Type"], ascending=True).reset_index(drop=True)

    # Detect fund switches for chart annotations
    fund_switches = []
    sw_df = raw[raw["is_switch"]]
    if not sw_df.empty:
        for sw_dt, grp in sw_df.groupby("_dt"):
            out_funds = grp[grp["Units"] < 0]["Fund"].unique().tolist()
            in_funds = grp[grp["Units"] > 0]["Fund"].unique().tolist()
            sw_amt = float(grp[grp["Amount"] > 0]["Amount"].sum())
            if out_funds or in_funds:
                fund_switches.append(
                    {
                        "date": str(sw_dt.date()),
                        "month": sw_dt.strftime("%Y-%m"),
                        "from_fund": ", ".join(out_funds) if out_funds else "—",
                        "to_fund": ", ".join(in_funds) if in_funds else "—",
                        "amount": round(sw_amt, 2),
                    }
                )

    # Build chronological monthly series (per-fund running units * latest fund price)
    all_months = sorted(raw["month"].unique().tolist())
    all_funds = sorted(raw["Fund"].unique().tolist())

    fund_units = {f: 0.0 for f in all_funds}
    fund_price = {f: 0.0 for f in all_funds}
    cum_emp = 0.0
    cum_empr = 0.0
    cum_other = 0.0

    monthly_rows = []
    for m_str in all_months:
        m_sub = raw[raw["month"] == m_str]
        m_emp = float(m_sub[m_sub["is_contrib"] & (m_sub["contrib_bucket"] == "Employee")]["Amount"].sum())
        m_empr = float(m_sub[m_sub["is_contrib"] & (m_sub["contrib_bucket"] == "Employer")]["Amount"].sum())
        m_other = float(m_sub[m_sub["is_contrib"] & (m_sub["contrib_bucket"] == "Other")]["Amount"].sum())
        m_tot_contrib = m_emp + m_empr + m_other

        cum_emp += m_emp
        cum_empr += m_empr
        cum_other += m_other
        cum_tot_contrib = cum_emp + cum_empr + cum_other

        for f_name, f_grp in m_sub.groupby("Fund"):
            fund_units[f_name] += float(f_grp["Units"].sum())
            latest_f_price = float(f_grp[f_grp["price_eur"] > 0]["price_eur"].iloc[-1]) if (f_grp["price_eur"] > 0).any() else fund_price[f_name]
            if latest_f_price > 0:
                fund_price[f_name] = latest_f_price

        # Active funds are those with > 0.5 units (ignores tiny rounding dust after a full fund switch)
        active_vals = {
            f: fund_units[f] * fund_price[f]
            for f in all_funds
            if fund_units[f] > 0.5 and fund_price[f] > 0
        }
        market_val = round(sum(active_vals.values()), 2)
        active_units = round(sum(u for f, u in fund_units.items() if u > 0.5), 2)

        if active_vals:
            primary_fund = max(active_vals, key=active_vals.get)
            primary_price = round(fund_price[primary_fund], 4)
        else:
            primary_fund = all_funds[-1]
            primary_price = round(fund_price.get(primary_fund, 0.0), 4)

        avg_cost = round(cum_tot_contrib / active_units, 4) if active_units > 0 else 0.0
        inv_gain = round(market_val - cum_tot_contrib, 2)

        monthly_rows.append(
            {
                "month": m_str,
                "year": m_str[:4],
                "month_date": pd.to_datetime(m_str + "-01"),
                "employee_monthly": round(m_emp, 2),
                "employer_monthly": round(m_empr, 2),
                "other_monthly": round(m_other, 2),
                "monthly_contrib": round(m_tot_contrib, 2),
                "employee_cum": round(cum_emp, 2),
                "employer_cum": round(cum_empr, 2),
                "other_cum": round(cum_other, 2),
                "total_contributions": round(cum_tot_contrib, 2),
                "market_value": market_val,
                "investment_gain": inv_gain,
                "gain_pct": round((inv_gain / cum_tot_contrib) * 100.0, 1) if cum_tot_contrib > 0 else 0.0,
                "units_cum": active_units,
                "unit_price_eur": primary_price,
                "avg_cost_eur": avg_cost,
                "active_fund": primary_fund,
            }
        )

    monthly_df = pd.DataFrame(monthly_rows)

    # Latest KPIs
    latest_row = monthly_df.iloc[-1]
    latest_dt = raw["_dt"].max()
    cur_bal = float(latest_row["market_value"])
    tot_contrib = float(latest_row["total_contributions"])
    emp_contrib = float(latest_row["employee_cum"])
    empr_contrib = float(latest_row["employer_cum"])
    other_contrib = float(latest_row["other_cum"])
    inv_gain = round(cur_bal - tot_contrib, 2)
    inv_gain_pct = round((inv_gain / tot_contrib) * 100.0, 1) if tot_contrib > 0 else 0.0

    # Compute XIRR across all contribution cashflows + final balance
    contrib_rows = raw[raw["is_contrib"] & (raw["Amount"] != 0.0)]
    cashflows = [
        (r["_dt"], -float(r["Amount"]))
        for _, r in contrib_rows.iterrows()
    ]
    cashflows.append((latest_dt, cur_bal))
    xirr_pct = _compute_xirr(cashflows)

    latest_price_eur = float(latest_row["unit_price_eur"])
    avg_cost_eur = float(latest_row["avg_cost_eur"])
    unit_price_gain_pct = round(((latest_price_eur / avg_cost_eur) - 1.0) * 100.0, 1) if avg_cost_eur > 0 else 0.0

    # Current monthly run-rate (use latest month with contributions)
    contrib_months = monthly_df[monthly_df["monthly_contrib"] > 0]
    if not contrib_months.empty:
        last_cm = contrib_months.iloc[-1]
        cur_mo_total = round(float(last_cm["monthly_contrib"]), 2)
        cur_mo_emp = round(float(last_cm["employee_monthly"]), 2)
        cur_mo_empr = round(float(last_cm["employer_monthly"]), 2)
    else:
        cur_mo_total = 0.0
        cur_mo_emp = 0.0
        cur_mo_empr = 0.0

    # Annual Scorecard (2021 -> Present) with Modified Dietz annual return
    annual_rows = []
    prev_eoy = 0.0
    for yr, grp in monthly_df.groupby("year", sort=True):
        yr_emp = float(grp["employee_monthly"].sum())
        yr_empr = float(grp["employer_monthly"].sum())
        yr_other = float(grp["other_monthly"].sum())
        yr_tot = yr_emp + yr_empr + yr_other
        eoy_bal = float(grp.iloc[-1]["market_value"])
        eoy_price = float(grp.iloc[-1]["unit_price_eur"])
        yoy_mkt_gain = round(eoy_bal - prev_eoy - yr_tot, 2)
        denom = prev_eoy + 0.5 * yr_tot
        ann_ret_pct = round((yoy_mkt_gain / denom) * 100.0, 1) if denom > 0 else 0.0
        annual_rows.append(
            {
                "year": str(yr),
                "employee_contrib": round(yr_emp, 0),
                "employer_contrib": round(yr_empr, 0),
                "total_contrib": round(yr_tot, 0),
                "yoy_market_gain": round(yoy_mkt_gain, 0),
                "eoy_balance": round(eoy_bal, 0),
                "annual_return_pct": ann_ret_pct,
                "eoy_unit_price_eur": round(eoy_price, 3),
                "months_active": int(len(grp)),
            }
        )
        prev_eoy = eoy_bal
    annual_df = pd.DataFrame(annual_rows).sort_values("year", ascending=False).reset_index(drop=True)

    # Per-fund summary
    fund_rows = []
    for f_name in all_funds:
        f_sub = raw[raw["Fund"] == f_name]
        u_held = round(float(fund_units[f_name]), 2)
        p_eur = round(float(fund_price[f_name]), 4)
        is_active = u_held > 0.5
        val_eur = round(u_held * p_eur, 2) if is_active else 0.0
        invested = round(float(f_sub[f_sub["is_contrib"]]["Amount"].sum()), 2)
        fund_rows.append(
            {
                "fund": f_name,
                "status": "Active" if is_active else "Switched Out",
                "units_held": u_held if is_active else 0.0,
                "latest_price_eur": p_eur,
                "current_value": val_eur,
                "direct_contributions": invested,
                "first_date": str(f_sub["_dt"].min().date()),
                "last_date": str(f_sub["_dt"].max().date()),
            }
        )
    funds_df = pd.DataFrame(fund_rows).sort_values(["current_value", "last_date"], ascending=[False, False]).reset_index(drop=True)

    return {
        "kpis": {
            "current_balance": cur_bal,
            "total_contributions": tot_contrib,
            "employee_contributions": emp_contrib,
            "employer_contributions": empr_contrib,
            "other_contributions": other_contrib,
            "investment_gain": inv_gain,
            "investment_gain_pct": inv_gain_pct,
            "xirr_pct": xirr_pct,
            "latest_month": str(latest_dt.date()),
            "latest_date": str(latest_dt.date()),
            "active_fund": str(latest_row["active_fund"]),
            "total_units": float(latest_row["units_cum"]),
            "latest_unit_price": round(latest_price_eur * price_divisor, 2),
            "latest_unit_price_eur": latest_price_eur,
            "avg_unit_cost_eur": avg_cost_eur,
            "unit_price_gain_pct": unit_price_gain_pct,
            "current_monthly_contribution": cur_mo_total,
            "current_monthly_employee": cur_mo_emp,
            "current_monthly_employer": cur_mo_empr,
            "fund_switches": fund_switches,
        },
        "monthly_df": monthly_df,
        "annual_df": annual_df,
        "funds_df": funds_df,
    }


def project_pension_retirement(
    current_balance: float,
    monthly_contribution: float,
    years_to_retire: int = 25,
    annual_return_pct: float = 7.0,
    inflation_pct: float = 2.0,
    swr_pct: float = 4.0,
    annual_contrib_growth_pct: float = 0.0,
) -> tuple[pd.DataFrame, dict]:
    """
    Projects pension growth over `years_to_retire` years with monthly compounding.
    Returns `(proj_df, summary_dict)` with nominal and inflation-adjusted (today's €) values
    plus Safe Withdrawal Rate monthly retirement income estimates.
    """
    years = max(1, int(years_to_retire))
    r_monthly = ((1.0 + float(annual_return_pct) / 100.0) ** (1.0 / 12.0)) - 1.0
    inf_rate = float(inflation_pct) / 100.0
    swr = float(swr_pct) / 100.0
    contrib_growth = float(annual_contrib_growth_pct) / 100.0

    start_year = pd.Timestamp.now().year
    start_bal = max(0.0, float(current_balance))
    bal = start_bal
    cum_contrib = 0.0
    mo_contrib = max(0.0, float(monthly_contribution))

    rows = [
        {
            "year_offset": 0,
            "calendar_year": start_year,
            "starting_balance": round(start_bal),
            "future_contributions": 0,
            "compounding_growth": 0,
            "nominal_value": round(start_bal),
            "real_value": round(start_bal),
            "monthly_income_nominal": round(start_bal * swr / 12.0),
            "monthly_income_real": round(start_bal * swr / 12.0),
        }
    ]

    for yr in range(1, years + 1):
        yr_mo_contrib = mo_contrib * ((1.0 + contrib_growth) ** (yr - 1))
        for _ in range(12):
            bal = bal * (1.0 + r_monthly) + yr_mo_contrib
            cum_contrib += yr_mo_contrib

        real_val = bal / ((1.0 + inf_rate) ** yr) if inf_rate > -0.99 else bal
        growth = max(0.0, bal - start_bal - cum_contrib)
        rows.append(
            {
                "year_offset": yr,
                "calendar_year": start_year + yr,
                "starting_balance": round(start_bal),
                "future_contributions": round(cum_contrib),
                "compounding_growth": round(growth),
                "nominal_value": round(bal),
                "real_value": round(real_val),
                "monthly_income_nominal": round(bal * swr / 12.0),
                "monthly_income_real": round(real_val * swr / 12.0),
            }
        )

    proj_df = pd.DataFrame(rows)
    end_row = rows[-1]
    summary = {
        "target_year": end_row["calendar_year"],
        "projected_nominal": end_row["nominal_value"],
        "projected_real": end_row["real_value"],
        "total_future_contributions": end_row["future_contributions"],
        "total_compounding_growth": end_row["compounding_growth"],
        "monthly_income_nominal": end_row["monthly_income_nominal"],
        "monthly_income_real": end_row["monthly_income_real"],
        "growth_share_pct": round((end_row["compounding_growth"] / end_row["nominal_value"]) * 100.0, 1)
        if end_row["nominal_value"] > 0
        else 0.0,
    }
    return proj_df, summary
