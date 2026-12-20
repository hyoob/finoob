import importlib
import pandas as pd
import streamlit as st
import config
import ui
from backend.domain import assets_logic, mortgage_logic
from backend.services import assets_service, mortgage_service

if "_liabilities_modules_reloaded_v2" not in st.session_state:
    importlib.reload(config)
    importlib.reload(assets_logic)
    importlib.reload(mortgage_logic)
    importlib.reload(assets_service)
    importlib.reload(mortgage_service)
    importlib.reload(ui)
    st.session_state["_liabilities_modules_reloaded_v2"] = True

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
                "sandbox_sim_events_editor",
            ]:
                st.session_state.pop(k, None)
            st.rerun()

    sim_balance, sim_rate, sim_payment, sim_extra, sim_start_date = ui.render_simulation_inputs(
        forward_defaults,
        include_extra_payment=True,
    )

    st.markdown(
        "##### 🧪 Hypothetical Future Events (Sandbox Only)",
        help="Add future lump sums, rate drops at renewal, or payment changes to test incremental savings from today forward.",
    )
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
    )

    if sim_df.empty:
        st.warning("⚠️ Unable to calculate schedule. The monthly payment might be too low to cover the monthly interest.")
        return

    sim_metrics = mortgage_logic.calculate_summary_metrics(sim_df, baseline_df)
    base_yrs = len(baseline_df) / 12.0 if not baseline_df.empty else sim_metrics["years_duration"]
    yrs_saved = round(base_yrs - sim_metrics["years_duration"], 1)
    int_saved = float(sim_metrics.get("interest_saved", 0.0) or 0.0)

    st.divider()
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Simulated Remaining Interest",
        f"€{sim_metrics['total_interest']:,.0f}",
        delta=f"Current baseline: €{baseline_df['monthly_interest'].sum():,.0f}" if not baseline_df.empty else None,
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
        delta=f"{len(sim_df)} months",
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
        currency_cols = [
            "balance",
            "monthly_total_paid",
            "monthly_principal",
            "monthly_interest",
            "cumulative_principal",
            "cumulative_interest",
        ]
        format_dict = {col: "€{:,.2f}" for col in currency_cols if col in df_disp.columns}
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
