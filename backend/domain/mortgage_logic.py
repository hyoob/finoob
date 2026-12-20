import pandas as pd

def _prepare_event_list(events_df):
    """Helper to clean and sort events for processing."""
    if events_df is not None and not events_df.empty:
        valid_events = events_df.dropna(subset=['date', 'event_type', 'value']).copy()
        if not valid_events.empty:
            valid_events['date'] = pd.to_datetime(valid_events['date'])
            return valid_events.sort_values('date').to_dict('records')
    return []

def _get_snapshot_date(events_df):
    """Determines the snapshot date: Max of (Today, Last Event Date)."""
    snapshot_date = pd.to_datetime("today").normalize()
    
    if events_df is not None and not events_df.empty:
        valid_dates = pd.to_datetime(events_df['date'], errors='coerce').dropna()
        if not valid_dates.empty:
            snapshot_date = max(snapshot_date, valid_dates.max())
    return snapshot_date

def calculate_amortization_schedule(principal, annual_rate_pct, monthly_payment, start_date, events=None, monthly_extra_payment=0):
    """
    Generates an amortization schedule based on simulation inputs.
    Returns a DataFrame with the schedule or an empty DataFrame if inputs are invalid.
    """
    principal = float(principal)
    rate_pct = float(annual_rate_pct)
    payment = float(monthly_payment)
    extra_payment = float(monthly_extra_payment)
    
    if principal <= 0 or payment <= 0:
        return pd.DataFrame()

    monthly_rate = rate_pct / 100 / 12
    
    # Infinite loop protection: Payment must cover interest
    # If monthly interest is greater than payment, the loan never pays off.
    if principal * monthly_rate >= (payment + extra_payment):
        return pd.DataFrame()

    schedule = []
    balance = principal
    cumulative_interest = 0.0
    cumulative_principal = 0.0
    
    # Convert start_date to Timestamp for easy arithmetic
    current_date = pd.to_datetime(start_date)

    # Safety cap: 100 years (1200 months) to prevent infinite loops in edge cases
    max_months = 1200 

    # Prepare events queue
    event_list = _prepare_event_list(events)
    
    for _ in range(max_months):
        # Process events that happen on or before this payment date
        while event_list and event_list[0]['date'] <= current_date:
            ev = event_list.pop(0)
            val = float(ev['value'])
            etype = ev['event_type']
            
            if etype == "Lump Sum Payment":
                balance -= val
                # Treat lump sum as principal paid for cumulative stats
                cumulative_principal += val
            elif etype == "New Monthly Payment":
                payment = val
            elif etype == "New Interest Rate":
                monthly_rate = val / 100 / 12

        if balance <= 0.01:
            break
            
        interest_payment = balance * monthly_rate
        principal_payment = (payment + extra_payment) - interest_payment
        
        # Handle final payment (don't overpay)
        if balance < principal_payment:
            principal_payment = balance
            payment = principal_payment + interest_payment
        
        balance -= principal_payment
        cumulative_interest += interest_payment
        cumulative_principal += principal_payment
        
        schedule.append({
            "month": current_date,
            "balance": balance,
            "monthly_total_paid": payment + extra_payment,
            "monthly_principal": principal_payment,
            "monthly_interest": interest_payment,
            "cumulative_principal": cumulative_principal,
            "cumulative_interest": cumulative_interest
        })
        
        current_date = current_date + pd.DateOffset(months=1)
        
    return pd.DataFrame(schedule)

def calculate_summary_metrics(sim_df, baseline_df=None):
    """Calculates high-level KPIs for the simulation."""
    if sim_df.empty:
        return {}
    
    total_interest = sim_df["monthly_interest"].sum()
    payoff_date = sim_df.iloc[-1]["month"]
    months_duration = len(sim_df)
    years_duration = months_duration / 12
    
    interest_saved = 0.0
    if baseline_df is not None and not baseline_df.empty:
        baseline_interest = baseline_df["monthly_interest"].sum()
        interest_saved = baseline_interest - total_interest

    return {
        "total_interest": total_interest,
        "interest_saved": interest_saved,
        "years_duration": years_duration,
        "payoff_date": payoff_date
    }

def calculate_snapshot_metrics(sim_df, events_df, default_payment):
    """Calculates metrics as of the snapshot date (max of today or last event)."""
    if sim_df.empty:
        return None

    snapshot_date = _get_snapshot_date(events_df)

    # Find the schedule row closest to (<=) the snapshot date
    past_rows = sim_df[pd.to_datetime(sim_df['month']) <= snapshot_date]
    
    if not past_rows.empty:
        snapshot = past_rows.iloc[-1]
        current_overpayment = snapshot['monthly_total_paid'] - default_payment
        
        return {
            "date": snapshot_date,
            "cumulative_interest": snapshot['cumulative_interest'],
            "cumulative_principal": snapshot['cumulative_principal'],
            "monthly_overpayment": current_overpayment
        }
    return None


def calculate_official_mortgage_kpis(terms_df, schedule_df):
    """
    Computes live summary KPIs for the official mortgage from dim_mortgage_terms
    and view_mortgage_full_schedule.
    """
    start_balance = 0.0
    initial_rate = 0.0
    initial_payment = 0.0
    current_rate = 0.0
    current_payment = 0.0
    today_dt = pd.Timestamp.today().normalize()

    if terms_df is not None and not terms_df.empty:
        row = terms_df.iloc[0]
        start_balance = float(row.get("start_balance") or 0.0)
        initial_rate = float(row.get("interest_rate_pct") or 0.0)
        initial_payment = float(row.get("monthly_payment") or 0.0)
        current_rate = initial_rate
        current_payment = initial_payment

        raw_events = row.get("events")
        if raw_events is not None and len(raw_events) > 0:
            ev_df = pd.DataFrame(list(raw_events))
            if not ev_df.empty and "date" in ev_df.columns:
                ev_df["_dt"] = pd.to_datetime(ev_df["date"], errors="coerce")
                ev_df = ev_df.dropna(subset=["_dt"]).sort_values("_dt")
                for _, ev in ev_df.iterrows():
                    if ev["_dt"] <= today_dt:
                        etype = str(ev.get("event_type") or "")
                        val = float(ev.get("value") or 0.0)
                        if etype == "New Interest Rate" and val > 0:
                            current_rate = val
                        elif etype == "New Monthly Payment" and val > 0:
                            current_payment = val

    current_balance = start_balance
    principal_paid = 0.0
    interest_paid = 0.0
    as_of_month = "—"
    payoff_date_str = "—"
    remaining_years = 0.0
    total_projected_interest = 0.0

    if schedule_df is not None and not schedule_df.empty:
        sched = schedule_df.copy()
        sched["_month_dt"] = pd.to_datetime(sched["month"], errors="coerce")
        sched = sched.dropna(subset=["_month_dt"]).sort_values("_month_dt").reset_index(drop=True)

        if not sched.empty:
            actual_rows = sched[sched.get("status", pd.Series(dtype=str)) == "Actual"] if "status" in sched.columns else pd.DataFrame()
            past_rows = sched[sched["_month_dt"] <= today_dt]
            ref_rows = actual_rows if not actual_rows.empty else (past_rows if not past_rows.empty else sched.iloc[:1])
            latest_row = ref_rows.iloc[-1]

            current_balance = round(abs(float(latest_row.get("balance") or 0.0)), 2)
            principal_paid = round(float(latest_row.get("cumulative_principal") or 0.0), 2)
            interest_paid = round(float(latest_row.get("cumulative_interest") or 0.0), 2)
            as_of_month = latest_row["_month_dt"].strftime("%Y-%m")

            last_row = sched.iloc[-1]
            payoff_date_str = last_row["_month_dt"].strftime("%Y-%m")
            total_projected_interest = round(float(last_row.get("cumulative_interest") or 0.0), 2)

            future_rows = sched[sched["_month_dt"] > latest_row["_month_dt"]]
            remaining_years = round(len(future_rows) / 12.0, 1)

    repaid_pct = round(((start_balance - current_balance) / start_balance) * 100.0, 1) if start_balance > 0 else 0.0

    return {
        "start_balance": start_balance,
        "current_balance": current_balance,
        "repaid_pct": repaid_pct,
        "principal_paid": principal_paid,
        "interest_paid": interest_paid,
        "as_of_month": as_of_month,
        "initial_rate": initial_rate,
        "current_rate": current_rate,
        "initial_payment": initial_payment,
        "current_payment": current_payment,
        "payoff_date": payoff_date_str,
        "remaining_years": remaining_years,
        "total_projected_interest": total_projected_interest,
    }


def build_official_mortgage_analytics(
    terms_df: pd.DataFrame,
    schedule_df: pd.DataFrame,
    property_valuation: float = 0.0,
    cgt_rate_pct: float = 33.0,
) -> dict:
    """
    Computes rich mortgage analytics for Tab 1 (Official Mortgage):
      - Headline KPIs + current payment Principal/Interest split + daily interest burn
      - Comparison vs. Original Contract Baseline (years & interest already saved by overpayments)
      - Equity & ltv tier milestones (60% LTV, 50% LTV, Principal > Interest crossover, Mortgage-Free)
      - Combined Official vs. Original Baseline monthly curve (`comparison_df`)
      - Annual Amortization Scorecard (`annual_df`)
      - Forward-looking defaults for Tab 2 What-If Simulator (`forward_defaults`, `future_events_df`)
    """
    kpis = calculate_official_mortgage_kpis(terms_df, schedule_df)
    prop_val = float(property_valuation or 0.0)
    cur_bal = float(kpis["current_balance"])
    cur_rate = float(kpis["current_rate"])
    cur_pay = float(kpis["current_payment"])

    ltv_pct = round((cur_bal / prop_val) * 100.0, 1) if prop_val > 0 else None
    net_equity = round(prop_val - cur_bal, 2) if prop_val > 0 else None
    daily_interest_eur = round(cur_bal * (cur_rate / 100.0) / 365.0, 2) if cur_bal > 0 else 0.0
    pre_cgt_equiv_pct = round(cur_rate / (1.0 - cgt_rate_pct / 100.0), 2) if cur_rate > 0 and cgt_rate_pct < 100 else cur_rate

    empty_out = {
        "kpis": {
            **kpis,
            "property_valuation": prop_val,
            "ltv_pct": ltv_pct,
            "net_equity": net_equity,
            "daily_interest_eur": daily_interest_eur,
            "current_principal_mo": 0.0,
            "current_interest_mo": 0.0,
            "current_principal_share_pct": 0.0,
            "remaining_interest": 0.0,
            "baseline_total_interest": 0.0,
            "interest_already_saved": 0.0,
            "years_already_saved": 0.0,
            "baseline_payoff_date": "—",
            "crossover_month": "—",
            "pre_cgt_equiv_pct": pre_cgt_equiv_pct,
        },
        "comparison_df": pd.DataFrame(),
        "annual_df": pd.DataFrame(),
        "milestones_df": pd.DataFrame(),
        "forward_defaults": {
            "balance": cur_bal,
            "rate": cur_rate,
            "payment": cur_pay,
            "start_date": pd.Timestamp.today().date(),
        },
        "future_events_df": pd.DataFrame(columns=["date", "event_type", "value"]),
    }

    if schedule_df is None or schedule_df.empty:
        return empty_out

    sched = schedule_df.copy()
    sched["_dt"] = pd.to_datetime(sched["month"], errors="coerce")
    sched = sched.dropna(subset=["_dt"]).sort_values("_dt").reset_index(drop=True)
    if sched.empty:
        return empty_out

    sched["balance_abs"] = pd.to_numeric(sched["balance"], errors="coerce").abs().fillna(0.0)
    sched["monthly_total_paid"] = pd.to_numeric(sched["monthly_total_paid"], errors="coerce").fillna(0.0)
    sched["monthly_principal"] = pd.to_numeric(sched["monthly_principal"], errors="coerce").fillna(0.0)
    sched["monthly_interest"] = pd.to_numeric(sched["monthly_interest"], errors="coerce").fillna(0.0)
    sched["cumulative_principal"] = pd.to_numeric(sched["cumulative_principal"], errors="coerce").fillna(0.0)
    sched["cumulative_interest"] = pd.to_numeric(sched["cumulative_interest"], errors="coerce").fillna(0.0)
    sched["month_str"] = sched["_dt"].dt.strftime("%Y-%m")
    sched["year"] = sched["_dt"].dt.strftime("%Y")

    today_dt = pd.Timestamp.today().normalize()
    actual_rows = sched[sched["status"] == "Actual"] if "status" in sched.columns else sched[sched["_dt"] <= today_dt]
    latest_row = actual_rows.iloc[-1] if not actual_rows.empty else sched.iloc[0]
    latest_dt = latest_row["_dt"]

    cur_prin_mo = round(float(latest_row["monthly_principal"]), 2)
    cur_int_mo = round(float(latest_row["monthly_interest"]), 2)
    cur_tot_mo = cur_prin_mo + cur_int_mo
    cur_prin_share = round((cur_prin_mo / cur_tot_mo) * 100.0, 1) if cur_tot_mo > 0 else 0.0
    remaining_interest = round(max(0.0, float(kpis["total_projected_interest"]) - float(kpis["interest_paid"])), 2)

    # 1. Original Contract Baseline (start_balance, initial_rate, initial_payment, no events/extra)
    start_dt = sched["_dt"].iloc[0]
    if terms_df is not None and not terms_df.empty and pd.notna(terms_df.iloc[0].get("start_date")):
        start_dt = pd.to_datetime(terms_df.iloc[0]["start_date"])

    baseline_df = calculate_amortization_schedule(
        principal=kpis["start_balance"],
        annual_rate_pct=kpis["initial_rate"],
        monthly_payment=kpis["initial_payment"],
        start_date=start_dt,
        events=None,
        monthly_extra_payment=0,
    )

    baseline_total_interest = 0.0
    baseline_payoff_str = "—"
    interest_already_saved = 0.0
    years_already_saved = 0.0

    if not baseline_df.empty:
        baseline_df["_dt"] = pd.to_datetime(baseline_df["month"])
        baseline_df["month_str"] = baseline_df["_dt"].dt.strftime("%Y-%m")
        baseline_total_interest = round(float(baseline_df["monthly_interest"].sum()), 2)
        baseline_payoff_dt = baseline_df["_dt"].iloc[-1]
        baseline_payoff_str = baseline_payoff_dt.strftime("%Y-%m")
        interest_already_saved = round(max(0.0, baseline_total_interest - float(kpis["total_projected_interest"])), 2)
        official_payoff_dt = sched["_dt"].iloc[-1]
        months_shaved = (baseline_payoff_dt.year - official_payoff_dt.year) * 12 + (
            baseline_payoff_dt.month - official_payoff_dt.month
        )
        years_already_saved = round(max(0.0, months_shaved / 12.0), 1)

    # Build unified Official vs. Original Baseline comparison series (annual / semi-annual or monthly)
    off_m = sched[["month_str", "balance_abs", "status"]].rename(columns={"balance_abs": "official_balance"})
    if not baseline_df.empty:
        base_m = baseline_df[["month_str", "balance"]].rename(columns={"balance": "baseline_balance"})
        comp_df = pd.merge(base_m, off_m, on="month_str", how="outer").sort_values("month_str").reset_index(drop=True)
        comp_df["official_balance"] = comp_df["official_balance"].fillna(0.0).round(0)
        comp_df["baseline_balance"] = comp_df["baseline_balance"].ffill().fillna(0.0).round(0)
        comp_df["status"] = comp_df["status"].fillna("Paid Off")
    else:
        comp_df = off_m.copy()
        comp_df["official_balance"] = comp_df["official_balance"].round(0)
        comp_df["baseline_balance"] = comp_df["official_balance"]

    # 2. Principal > Interest Crossover Month (ignoring one-off lump sum spikes > 1.5 * current_payment)
    normal_rows = sched[sched["monthly_total_paid"] <= max(cur_pay * 1.5, 1.0)]
    cross_rows = normal_rows[normal_rows["monthly_principal"] > normal_rows["monthly_interest"]]
    crossover_month = cross_rows.iloc[0]["month_str"] if not cross_rows.empty else "—"
    crossover_bal = round(float(cross_rows.iloc[0]["balance_abs"]), 0) if not cross_rows.empty else 0.0

    # 3. Equity & ltv Milestone Tracker
    milestones = []
    if prop_val > 0:
        for tier_pct, desc in [
            (70, "70% LTV Tier"),
            (60, "60% LTV (Lowest Irish Fixed-Rate Tier)"),
            (50, "50% LTV (Half Paid Off)"),
            (25, "25% LTV Milestone"),
        ]:
            target_bal = round(prop_val * (tier_pct / 100.0), 0)
            if cur_bal <= target_bal:
                hit_rows = sched[sched["balance_abs"] <= target_bal]
                hit_m = hit_rows.iloc[0]["month_str"] if not hit_rows.empty else kpis["as_of_month"]
                milestones.append(
                    {
                        "milestone": desc,
                        "target_balance": target_bal,
                        "remaining_to_reach": 0.0,
                        "projected_date": hit_m,
                        "status": "✅ Reached",
                    }
                )
            else:
                hit_rows = sched[sched["balance_abs"] <= target_bal]
                hit_m = hit_rows.iloc[0]["month_str"] if not hit_rows.empty else kpis["payoff_date"]
                milestones.append(
                    {
                        "milestone": desc,
                        "target_balance": target_bal,
                        "remaining_to_reach": round(cur_bal - target_bal, 0),
                        "projected_date": hit_m,
                        "status": "🔜 Upcoming",
                    }
                )

    if crossover_month != "—":
        is_crossed = crossover_month <= kpis["as_of_month"]
        milestones.append(
            {
                "milestone": "Principal > Interest Crossover (>50% Equity/mo)",
                "target_balance": crossover_bal,
                "remaining_to_reach": 0.0 if is_crossed else round(max(0.0, cur_bal - crossover_bal), 0),
                "projected_date": crossover_month,
                "status": "✅ Reached" if is_crossed else "🔜 Upcoming",
            }
        )

    milestones.append(
        {
            "milestone": "🎉 Mortgage-Free (0% LTV)",
            "target_balance": 0.0,
            "remaining_to_reach": round(cur_bal, 0),
            "projected_date": kpis["payoff_date"],
            "status": "✅ Reached" if cur_bal <= 0.01 else "🏁 Final Goal",
        }
    )
    milestones_df = pd.DataFrame(milestones)

    # 4. Annual Amortization Scorecard (2025 -> Payoff Year)
    ann_rows = []
    for yr, grp in sched.groupby("year", sort=True):
        tot_p = float(grp["monthly_total_paid"].sum())
        prin_p = float(grp["monthly_principal"].sum())
        int_p = float(grp["monthly_interest"].sum())
        eoy_bal = float(grp.iloc[-1]["balance_abs"])
        eoy_ltv = round((eoy_bal / prop_val) * 100.0, 1) if prop_val > 0 else None
        prin_share = round((prin_p / tot_p) * 100.0, 1) if tot_p > 0 else 0.0
        statuses = set(grp["status"].unique().tolist()) if "status" in grp.columns else {"Projected"}
        if statuses == {"Actual"}:
            yr_status = "Actual"
        elif "Actual" in statuses:
            yr_status = "In Progress"
        else:
            yr_status = "Projected"
        ann_rows.append(
            {
                "year": str(yr),
                "status": yr_status,
                "total_paid": round(tot_p, 0),
                "principal_paid": round(prin_p, 0),
                "interest_paid": round(int_p, 0),
                "principal_share_pct": prin_share,
                "eoy_balance": round(eoy_bal, 0),
                "eoy_ltv_pct": eoy_ltv,
            }
        )
    annual_df = pd.DataFrame(ann_rows)

    # 5. Forward-looking defaults for Tab 2 What-If Simulator (starting from next month after latest actual)
    next_sim_dt = (latest_dt + pd.DateOffset(months=1)).replace(day=min(25, 28)).date()
    future_events = []
    if terms_df is not None and not terms_df.empty and "events" in terms_df.columns:
        raw_evs = terms_df.iloc[0].get("events")
        if raw_evs is not None and len(raw_evs) > 0:
            for ev in list(raw_evs):
                ev_dt = pd.to_datetime(ev.get("date"), errors="coerce")
                if pd.notna(ev_dt) and ev_dt > latest_dt:
                    future_events.append(
                        {
                            "date": ev_dt.date(),
                            "event_type": ev.get("event_type"),
                            "value": float(ev.get("value") or 0.0),
                        }
                    )
    future_events_df = (
        pd.DataFrame(future_events) if future_events else pd.DataFrame(columns=["date", "event_type", "value"])
    )

    return {
        "kpis": {
            **kpis,
            "property_valuation": prop_val,
            "ltv_pct": ltv_pct,
            "net_equity": net_equity,
            "daily_interest_eur": daily_interest_eur,
            "current_principal_mo": cur_prin_mo,
            "current_interest_mo": cur_int_mo,
            "current_principal_share_pct": cur_prin_share,
            "remaining_interest": remaining_interest,
            "baseline_total_interest": baseline_total_interest,
            "interest_already_saved": interest_already_saved,
            "years_already_saved": years_already_saved,
            "baseline_payoff_date": baseline_payoff_str,
            "crossover_month": crossover_month,
            "pre_cgt_equiv_pct": pre_cgt_equiv_pct,
        },
        "comparison_df": comp_df,
        "annual_df": annual_df,
        "milestones_df": milestones_df,
        "forward_defaults": {
            "balance": cur_bal,
            "rate": cur_rate,
            "payment": cur_pay,
            "start_date": next_sim_dt,
        },
        "future_events_df": future_events_df,
    }