import importlib
import pandas as pd
import streamlit as st
import config
import ui
from backend.domain import assets_logic, mortgage_logic
from backend.services import assets_service, mortgage_service

if "_liabilities_modules_reloaded_v3" not in st.session_state:
    importlib.reload(config)
    importlib.reload(assets_logic)
    importlib.reload(mortgage_logic)
    importlib.reload(assets_service)
    importlib.reload(mortgage_service)
    importlib.reload(ui)
    st.session_state["_liabilities_modules_reloaded_v3"] = True

ui.init_page("Liabilities")
st.title("📉 Liabilities")

if st.session_state.get("liabilities_save_banner"):
    st.success(st.session_state.pop("liabilities_save_banner"))

try:
    terms_df = mortgage_service.get_mortgage_terms(config.MORTGAGE_TABLE_ID)
    schedule_df = mortgage_service.get_mortgage_schedule(config.MORTGAGE_SCHEDULE_VIEW_ID)
    prop_df = assets_service.get_dim_property_assets(config.PROPERTY_ASSETS_TABLE_ID)
except Exception as e:
    st.error(f"Error loading mortgage data: {e}")
    st.stop()

prop_summary = assets_logic.calculate_property_summary(prop_df, schedule_df)
latest_prop_val = float(prop_summary.get("latest_valuation", 0.0) or 0.0)

defaults, saved_events_df = mortgage_service.get_simulation_defaults(terms_df)
mort_analytics = mortgage_logic.build_official_mortgage_analytics(
    terms_df=terms_df,
    schedule_df=schedule_df,
    property_valuation=latest_prop_val,
)
official_kpis = mort_analytics["kpis"]


@st.fragment
def _render_mortgage_sandbox_fragment(forward_defaults: dict, future_events_df: pd.DataFrame, cur_kpis: dict):
    """Isolated fragment so What-If simulator tweaks update in-place without jumping tabs."""
    top_c1, top_c2 = st.columns([3.5, 1])
    with top_c1:
        rate_val = float(cur_kpis.get("current_rate", 0.0) or 0.0)
        pre_cgt_eq = float(cur_kpis.get("pre_cgt_equiv_pct", rate_val) or rate_val)
        if config.is_family_mode():
            st.caption(
                f"Forward simulation from current balance (`€{forward_defaults['balance']:,.0f}`) vs. your current mortgage trajectory."
            )
        else:
            st.caption(
                f"Forward simulation from current balance (`€{forward_defaults['balance']:,.0f}`) vs. your current official trajectory · "
                f"Overpaying a **{rate_val:.2f}%** mortgage ≈ **{pre_cgt_eq:.2f}%** guaranteed pre-33%-CGT investment return."
            )
    with top_c2:
        if st.button(
            "🔄 Reset to Current Terms",
            use_container_width=True,
            help="Read-only sandbox: changes in this tab are never saved to the database.",
            key="sandbox_reset_btn",
        ):
            for k in [
                "sim_input_balance",
                "sim_input_rate",
                "sim_input_payment",
                "sim_input_extra",
                "sim_input_start_date",
                "sim_ann_lump_mode",
                "sim_ann_lump_eur",
                "sim_ann_lump_pct",
                "sim_ann_cap_pct",
                "sim_enforce_cap",
                "sim_fixed_yrs",
                "sim_rev_rate",
                "sandbox_sim_events_editor",
            ]:
                st.session_state.pop(k, None)
            st.rerun()

    # Row 1: Core Loan Parameters
    sim_balance, sim_rate, sim_payment, sim_extra, sim_start_date = ui.render_simulation_inputs(
        forward_defaults,
        include_extra_payment=True,
    )

    # Row 2: Recurring Annual Lump Sum, Overpayment Cap, and Fixed-Term Rate Reversion
    r2c1, r2c2, r2c3, r2c4, r2c5 = st.columns([1.1, 1.1, 1.0, 0.9, 1.0])
    with r2c1:
        lump_mode = st.selectbox(
            "Annual Lump Sum Mode",
            options=["Fixed (€/yr)", "% of Balance / yr"],
            index=0,
            key="sim_ann_lump_mode",
            help="Apply a recurring yearly overpayment every 12 months, either as a fixed EUR amount or a % of the remaining balance.",
        )
    with r2c2:
        if lump_mode == "Fixed (€/yr)":
            ann_lump_eur = st.number_input(
                "Annual Lump Sum (€/yr)",
                min_value=0.0,
                max_value=float(max(sim_balance, 100000.0)),
                value=0.0,
                step=1000.0,
                format="%.0f",
                key="sim_ann_lump_eur",
            )
            ann_lump_pct = 0.0
        else:
            ann_lump_pct = st.number_input(
                "Annual Lump Sum (% of bal)",
                min_value=0.0,
                max_value=50.0,
                value=0.0,
                step=1.0,
                format="%.1f",
                key="sim_ann_lump_pct",
            )
            ann_lump_eur = 0.0
    with r2c3:
        ann_cap_pct = st.number_input(
            "ERC-Free Cap (%/yr)",
            min_value=0.0,
            max_value=100.0,
            value=10.0,
            step=1.0,
            format="%.1f",
            help="Max annual penalty-free overpayment allowed during a fixed term (typically 10% of remaining balance in Ireland). Set 0 to disable.",
            key="sim_ann_cap_pct",
        )
    with r2c4:
        fixed_yrs = st.number_input(
            "Fixed Term (yrs)",
            min_value=0,
            max_value=30,
            value=0,
            step=1,
            help="Optional fixed-rate period before reverting to a renewal/variable rate (0 = keep rate for full term).",
            key="sim_fixed_yrs",
        )
    with r2c5:
        rev_rate = st.number_input(
            "Post-Fixed Rate (%)",
            min_value=0.0,
            max_value=15.0,
            value=float(forward_defaults["rate"]),
            step=0.1,
            format="%.2f",
            disabled=(fixed_yrs == 0),
            help="Interest rate applied after the fixed-rate period ends.",
            key="sim_rev_rate",
        )

    eff_cap = float(ann_cap_pct) if ann_cap_pct > 0 else None
    eff_rev_rate = float(rev_rate) if fixed_yrs > 0 else None

    # Compact Helpers (Standard Contractual Payment by Term + Optional One-Off Events)
    h_col1, h_col2 = st.columns(2)
    with h_col1:
        with st.expander("🧮 Contractual Payment Lookup (at Simulated Rate)", expanded=False):
            term_rows = []
            for ty in [15, 20, 22, 25, 28, 30]:
                pmt = mortgage_logic.calculate_contractual_monthly_payment(sim_balance, sim_rate, ty)
                term_rows.append(
                    {
                        "Term (yrs)": ty,
                        f"Monthly Payment @ {sim_rate:.2f}%": f"€{pmt:,.2f}",
                        "vs Current Payment": f"{pmt - forward_defaults['payment']:+,.2f} €/mo",
                    }
                )
            st.dataframe(pd.DataFrame(term_rows), use_container_width=True, hide_index=True)

    with h_col2:
        with st.expander("🧪 Add One-Off Future Events (Optional)", expanded=not future_events_df.empty):
            sim_events_df = st.data_editor(
                future_events_df.copy()
                if not future_events_df.empty
                else pd.DataFrame(columns=["date", "event_type", "value"]),
                column_config=ui.get_simulation_events_config(),
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                key="sandbox_sim_events_editor",
            )

    # Baseline = Current Official Forward Trajectory (no extra payment, only committed future events)
    baseline_df = mortgage_logic.calculate_amortization_schedule(
        forward_defaults["balance"],
        forward_defaults["rate"],
        forward_defaults["payment"],
        forward_defaults["start_date"],
        events=future_events_df,
        monthly_extra_payment=0,
    )
    sim_df = mortgage_logic.calculate_amortization_schedule(
        sim_balance,
        sim_rate,
        sim_payment,
        sim_start_date,
        events=sim_events_df,
        monthly_extra_payment=sim_extra,
        annual_lump_sum_eur=ann_lump_eur,
        annual_lump_sum_pct=ann_lump_pct,
        annual_cap_pct=eff_cap,
        enforce_cap=False,
        reversion_after_years=fixed_yrs,
        reversion_rate_pct=eff_rev_rate,
    )

    if sim_df.empty:
        st.warning("⚠️ Unable to calculate schedule. The monthly payment might be too low to cover the monthly interest.")
        return

    if eff_cap and "cap_exceeded" in sim_df.columns and sim_df["cap_exceeded"].any():
        first_breach = sim_df[sim_df["cap_exceeded"]].iloc[0]
        st.warning(
            f"⚠️ Planned annual lump sum exceeds the **{eff_cap:g}%** ERC-free cap starting in "
            f"**{pd.to_datetime(first_breach['month']).strftime('%Y-%m')}**."
        )

    # Goal-Seek Solver: Equivalent Annual Lump Sums vs. Current Official Trajectory
    solver = mortgage_logic.solve_equivalent_annual_lump_sums(
        principal=sim_balance,
        sim_rate_pct=sim_rate,
        sim_payment=sim_payment,
        start_date=sim_start_date,
        baseline_df=baseline_df,
        baseline_payment=forward_defaults["payment"],
        events=sim_events_df,
        monthly_extra_payment=sim_extra,
        reversion_after_years=fixed_yrs,
        reversion_rate_pct=eff_rev_rate,
        annual_cap_pct=eff_cap,
        enforce_cap=False,
    )

    if solver.get("valid"):
        st.divider()
        st.markdown(
            "#### 🎯 Annual Lump Sum Goal-Seek (vs. Current Official Trajectory)",
            help=(
                "Automatically computes the recurring yearly lump sum (€/yr) needed at your simulated rate & monthly payment "
                "to match your current remaining interest, match your current payoff date, or keep total annual cash outflow unchanged."
            ),
        )
        g1, g2, g3 = st.columns(3)
        lump_int = solver.get("lump_to_match_interest")
        lump_pay = solver.get("lump_to_match_payoff")
        same_cf = float(solver.get("same_cashflow_lump", 0.0) or 0.0)
        yr1_cap = solver.get("year1_cap_eur")
        cap_note = f" (Yr 1 {eff_cap:g}% cap: €{yr1_cap:,.0f})" if yr1_cap else ""

        if lump_int is not None and lump_int <= 0:
            g1.metric(
                "To Match Current Interest",
                "€0 / yr",
                delta=f"Already saves €{solver['interest_diff_at_zero']:,.0f}!",
                delta_color="normal",
                help=f"Even with €0 annual lump sums, this rate/payment already pays less interest than your current trajectory{cap_note}.",
            )
        elif lump_int is not None:
            g1.metric(
                "To Match Current Interest",
                f"€{lump_int:,.0f} / yr",
                delta=f"€{lump_int/12.0:,.0f}/mo equiv",
                delta_color="off",
                help=f"Recurring yearly lump sum needed to match your current remaining interest{cap_note}.",
            )
        else:
            g1.metric("To Match Current Interest", "N/A")

        if lump_pay is not None and lump_pay <= 0:
            g2.metric(
                "To Match Current Payoff",
                "€0 / yr",
                delta="Already pays off faster!",
                delta_color="normal",
                help=f"Even with €0 annual lump sums, this scenario pays off on or before your current payoff date{cap_note}.",
            )
        elif lump_pay is not None:
            pct_of_yr1 = (lump_pay / sim_balance * 100.0) if sim_balance > 0 else 0.0
            g2.metric(
                "To Match Current Payoff",
                f"€{lump_pay:,.0f} / yr",
                delta=f"{pct_of_yr1:.1f}% of Yr 1 bal",
                delta_color="off",
                help=f"Recurring yearly lump sum needed to hit your current official payoff date{cap_note}.",
            )
        else:
            g2.metric("To Match Current Payoff", "N/A")

        if same_cf > 0:
            g3.metric(
                "Same Cash-Flow Lump Sum",
                f"€{same_cf:,.0f} / yr",
                delta=f"Saves €{solver['same_cashflow_interest_saved']:,.0f} · {solver['same_cashflow_years_saved']:+.1f} yrs",
                delta_color="normal" if solver["same_cashflow_interest_saved"] >= 0 else "inverse",
                help=(
                    f"If you save the €{same_cf/12.0:,.2f}/mo payment drop into 1 annual lump sum (€{same_cf:,.0f}/yr), "
                    f"your total annual outlay stays identical and payoff moves to {solver['same_cashflow_payoff']}."
                ),
            )
        else:
            g3.metric(
                "Year 1 ERC-Free Cap",
                f"€{yr1_cap:,.0f} / yr" if yr1_cap else "Unlimited",
                delta=f"{eff_cap:g}% of balance" if eff_cap else "No cap set",
                delta_color="off",
                help="Maximum penalty-free annual lump sum allowed in Year 1 under your configured cap.",
            )

    sim_metrics = mortgage_logic.calculate_summary_metrics(sim_df, baseline_df)
    base_yrs = len(baseline_df) / 12.0 if not baseline_df.empty else sim_metrics["years_duration"]
    yrs_saved = round(base_yrs - sim_metrics["years_duration"], 1)
    int_saved = float(sim_metrics.get("interest_saved", 0.0) or 0.0)
    tot_lumps = float(sim_df["lump_sum_paid"].sum()) if "lump_sum_paid" in sim_df.columns else 0.0

    st.divider()
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Simulated Remaining Interest",
        f"€{sim_metrics['total_interest']:,.0f}",
        delta=f"Baseline: €{baseline_df['monthly_interest'].sum():,.0f}" if not baseline_df.empty else None,
        delta_color="off",
    )
    k2.metric(
        "Incremental Interest Saved",
        f"{int_saved:+,.0f} €",
        delta=f"{yrs_saved:+.1f} yrs saved" if abs(yrs_saved) >= 0.1 else "Same duration",
        delta_color="normal" if int_saved >= 0 else "inverse",
    )
    k3.metric(
        "Simulated Duration",
        f"{sim_metrics['years_duration']:.1f} yrs",
        delta=f"Total lumps: €{tot_lumps:,.0f}" if tot_lumps > 0 else f"{len(sim_df)} months",
        delta_color="off",
    )
    k4.metric(
        "New Payoff Date",
        sim_metrics["payoff_date"].strftime("%Y-%m"),
        delta=f"Baseline: {baseline_df.iloc[-1]['month'].strftime('%Y-%m')}" if not baseline_df.empty else None,
        delta_color="off",
    )

    # Build Vega-Lite comparison curve (Simulated vs. Current Official Forward Baseline)
    s_m = sim_df.copy()
    s_m["month_str"] = pd.to_datetime(s_m["month"]).dt.strftime("%Y-%m")
    s_m = s_m[["month_str", "balance"]].rename(columns={"balance": "official_balance"})

    if not baseline_df.empty:
        b_m = baseline_df.copy()
        b_m["month_str"] = pd.to_datetime(b_m["month"]).dt.strftime("%Y-%m")
        b_m = b_m[["month_str", "balance"]].rename(columns={"balance": "baseline_balance"})
        sim_comp = pd.merge(b_m, s_m, on="month_str", how="outer").sort_values("month_str").reset_index(drop=True)
        sim_comp["official_balance"] = sim_comp["official_balance"].fillna(0.0).round(0)
        sim_comp["baseline_balance"] = sim_comp["baseline_balance"].ffill().fillna(0.0).round(0)
    else:
        sim_comp = s_m.copy()
        sim_comp["baseline_balance"] = sim_comp["official_balance"]

    st.markdown("#### 📉 Simulated vs. Current Official Balance")
    ui.render_mortgage_balance_comparison_chart(
        sim_comp,
        label_primary="Simulated Scenario",
        label_baseline="Current Official",
        primary_color="#10b981",
    )

    with st.expander("📋 View Simulated Monthly Schedule", expanded=False):
        df_disp = sim_df.copy()
        df_disp["month"] = pd.to_datetime(df_disp["month"])
        disp_cols = [
            c
            for c in [
                "month",
                "balance",
                "monthly_total_paid",
                "monthly_principal",
                "monthly_interest",
                "lump_sum_paid",
                "cumulative_principal",
                "cumulative_interest",
            ]
            if c in df_disp.columns
        ]
        df_disp = df_disp[disp_cols]
        currency_cols = [c for c in disp_cols if c != "month"]
        format_dict = {col: "€{:,.2f}" for col in currency_cols}
        st.dataframe(
            df_disp.style.format(format_dict),
            use_container_width=True,
            hide_index=True,
            column_config={"month": st.column_config.DateColumn("Month", format="YYYY-MM")},
        )


tab_official, tab_sandbox = st.tabs([
    "🏠 Official Mortgage",
    "🧪 What-If Simulator (Sandbox)",
])

# =====================================================================
# TAB 1: OFFICIAL MORTGAGE
# =====================================================================
with tab_official:
    ui.render_official_mortgage_metrics(official_kpis)

    st.divider()
    ch1, ch2 = st.columns([1.15, 1.0])
    with ch1:
        st.markdown(
            "#### 📉 Balance Paydown vs. Original Contract",
            help="Compares your official trajectory (including lump sums & higher payment) against your original baseline contract.",
        )
        ui.render_mortgage_balance_comparison_chart(
            mort_analytics["comparison_df"],
            label_primary="Official Trajectory",
            label_baseline="Original Contract",
            primary_color="#3b82f6",
        )
    with ch2:
        st.markdown(
            "#### 📊 Annual Principal vs. Interest Split",
            help="Stacked annual payments showing equity built (Principal) vs. Interest cost across the life of the mortgage.",
        )
        ui.render_mortgage_annual_split_chart(mort_analytics["annual_df"])

    st.divider()
    ui.render_mortgage_milestones_and_schedules(
        milestones_df=mort_analytics["milestones_df"],
        annual_df=mort_analytics["annual_df"],
        schedule_df=schedule_df,
    )

    st.divider()
    with st.expander("✏️ Manage Official Mortgage Terms & Committed Events", expanded=False):
        st.markdown(
            "##### 1. Base Contractual Terms",
            help="Table: `liabilities.dim_mortgage_terms`. Feeds directly into `view_mortgage_full_schedule` and Net Worth.",
        )
        edited_terms_df = st.data_editor(
            terms_df,
            column_config=ui.get_mortgage_editor_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="official_mortgage_terms_editor",
        )

        st.markdown(
            "##### 2. Committed Mortgage Events",
            help="Record official rate changes, payment changes, or planned lump sums. Historical lump sums in bank transactions (`House Mortgage Overpayment`) are reconciled automatically.",
        )
        events_schema = pd.DataFrame(columns=["date", "event_type", "value"])
        edited_official_events_df = st.data_editor(
            saved_events_df if not saved_events_df.empty else events_schema,
            column_config=ui.get_simulation_events_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="official_mortgage_events_editor",
        )

        if st.button("💾 Save Official Mortgage & Refresh Net Worth", type="primary", key="save_official_mortgage_btn"):
            with st.spinner("Saving mortgage terms and refreshing Net Worth..."):
                success, msg = mortgage_service.save_mortgage_terms(
                    config.MORTGAGE_TABLE_ID,
                    edited_terms_df,
                    edited_official_events_df,
                )
            if success:
                st.session_state.liabilities_save_banner = msg
                st.rerun()
            else:
                st.error(f"🚨 Failed to save: {msg}")


# =====================================================================
# TAB 2: WHAT-IF SIMULATOR (READ-ONLY SANDBOX)
# =====================================================================
with tab_sandbox:
    _render_mortgage_sandbox_fragment(
        forward_defaults=mort_analytics["forward_defaults"],
        future_events_df=mort_analytics["future_events_df"],
        cur_kpis=official_kpis,
    )
