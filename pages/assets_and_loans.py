import importlib
import pandas as pd
import streamlit as st
import config
import ui
from backend.domain import assets_logic, stocks_logic
from backend.infrastructure import db_client, pension_parsers, queries, stock_parsers
from backend.services import assets_service, market_data_service, mortgage_service, stocks_service

if "_assets_modules_reloaded_v3" not in st.session_state:
    importlib.reload(config)
    importlib.reload(queries)
    importlib.reload(db_client)
    importlib.reload(pension_parsers)
    importlib.reload(assets_logic)
    importlib.reload(stocks_logic)
    importlib.reload(assets_service)
    importlib.reload(stocks_service)
    importlib.reload(ui)
    st.session_state["_assets_modules_reloaded_v3"] = True


@st.fragment
def _render_stock_simulator_fragment(
    stock_kpis: dict,
    held_lots_df: pd.DataFrame,
    stock_info: dict | None = None,
    price_meta: dict | None = None,
):
    """Isolated fragment for interactive FIFO CGT Sale & Price/FX Stress-Test calculators."""
    sim_tab_fifo, sim_tab_stress = st.tabs([
        "🧮 FIFO Sale & CGT Calculator",
        "🎯 Price & USD/EUR Stress-Test",
    ])

    spot_eur = float(stock_kpis.get("spot_eur") or (stock_info or {}).get("price_eur") or 0.0)
    spot_usd = float((stock_info or {}).get("price") or (price_meta or {}).get("goog_usd") or 0.0)
    spot_fx = float((stock_info or {}).get("usd_eur") or (price_meta or {}).get("usd_eur") or 0.85)
    max_shares = float(stock_kpis.get("net_shares_held") or 0.0)

    with sim_tab_fifo:
        if held_lots_df is None or held_lots_df.empty or max_shares <= 0:
            st.info("No realized held share lots available to simulate.")
        else:
            default_sell = round(min(50.0, max_shares), 2)
            fc1, fc2, fc3, fc4 = st.columns([1.4, 1.1, 0.9, 1.1])
            with fc1:
                shares_to_sell = st.number_input(
                    f"Shares to Sell (max {max_shares:,.2f})",
                    min_value=0.0,
                    max_value=float(round(max_shares, 3)),
                    value=float(default_sell),
                    step=5.0,
                    key="stock_fifo_shares_input",
                )
            with fc2:
                sell_price = st.number_input(
                    "Sale Price (€/share)",
                    min_value=0.0,
                    max_value=5000.0,
                    value=float(round(spot_eur, 2)) if spot_eur > 0 else 200.0,
                    step=5.0,
                    key="stock_fifo_price_input",
                )
            with fc3:
                cgt_rate = st.number_input(
                    "CGT Rate (%)",
                    min_value=0.0,
                    max_value=60.0,
                    value=float(config.CGT_RATE_PCT),
                    step=1.0,
                    key="stock_fifo_cgt_rate",
                )
            with fc4:
                st.write("")
                _exemp_amt = float(config.CGT_ANNUAL_EXEMPTION_EUR)
                use_exemption = st.toggle(
                    f"Apply €{_exemp_amt:,.0f} Exemption" if _exemp_amt > 0 else "Apply Annual Exemption",
                    value=_exemp_amt > 0,
                    help="Annual personal CGT exemption configured in settings/secrets.",
                    key="stock_fifo_exemption_toggle",
                )

            res = stocks_logic.simulate_fifo_sale(
                held_lots_df=held_lots_df,
                shares_to_sell=shares_to_sell,
                sell_price_eur=sell_price,
                cgt_rate_pct=cgt_rate,
                annual_exemption_eur=_exemp_amt if use_exemption else 0.0,
            )

            sm1, sm2, sm3, sm4 = st.columns(4)
            sm1.metric(
                "Net EUR Cash-in-Hand",
                f"€{res['net_proceeds_eur']:,.0f}",
                delta=f"{res['remaining_shares']:,.2f} shares left",
                delta_color="off",
            )
            sm2.metric(
                "Gross Sale Proceeds",
                f"€{res['gross_proceeds_eur']:,.0f}",
                delta=f"Gain: {res['gross_gain_eur']:+,.0f} €",
                delta_color="off",
            )
            sm3.metric(
                f"Estimated CGT ({cgt_rate:g}%)",
                f"€{res['cgt_eur']:,.0f}",
                delta=f"{res['effective_cgt_pct']:.1f}% of proceeds",
                delta_color="off",
                help=f"Taxable gain: €{res['taxable_gain_eur']:,.2f} (after €{res['exemption_used_eur']:,.0f} exemption).",
            )
            sm4.metric(
                "FIFO Cost Basis",
                f"€{res['fifo_cost_basis_eur']:,.0f}",
                delta=f"Avg €{res['avg_fifo_cost_eur']:,.2f}/sh",
                delta_color="off",
                help="First-In, First-Out lot ordering (oldest lots sold first).",
            )

            consumed_df = res.get("lots_consumed_df")
            if consumed_df is not None and not consumed_df.empty:
                with st.expander(f"🔍 Inspect {len(consumed_df)} FIFO Lot(s) Consumed", expanded=False):
                    st.dataframe(
                        consumed_df,
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "vest_date": st.column_config.DateColumn("Vest Date", format="YYYY-MM-DD", width="small"),
                            "grant_id": st.column_config.TextColumn("Grant", width="small"),
                            "shares_sold": st.column_config.NumberColumn("Shares Sold", format="%.4f", width="small"),
                            "vest_fmv_eur": st.column_config.NumberColumn("Vest Basis (€/sh)", format="€%.2f", width="small"),
                            "cost_basis_eur": st.column_config.NumberColumn("Cost Basis (€)", format="euro", step=1, width="small"),
                            "proceeds_eur": st.column_config.NumberColumn("Proceeds (€)", format="euro", step=1, width="small"),
                            "gain_eur": st.column_config.NumberColumn("Capital Gain (€)", format="%+.0f €", width="small"),
                        },
                    )

    with sim_tab_stress:
        sc1, sc2 = st.columns(2)
        with sc1:
            sim_usd = st.number_input(
                f"Hypothetical {config.STOCK_TICKER} Price ($)",
                min_value=10.0,
                max_value=5000.0,
                value=float(round(spot_usd, 2)) if spot_usd > 0 else 200.0,
                step=10.0,
                key="stock_stress_usd",
            )
        with sc2:
            sim_fx = st.number_input(
                "Hypothetical USD/EUR Rate",
                min_value=0.50,
                max_value=1.50,
                value=float(round(spot_fx, 4)) if spot_fx > 0 else 0.85,
                step=0.02,
                format="%.4f",
                key="stock_stress_fx",
            )

        st_res = stocks_logic.simulate_price_fx_scenario(stock_kpis, sim_usd, sim_fx)
        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "Simulated EUR Price",
            f"€{st_res['sim_eur_price']:,.2f}",
            delta=f"${sim_usd:,.2f} × {sim_fx:.4f}",
            delta_color="off",
        )
        k2.metric(
            "Simulated Vested Value",
            f"€{st_res['sim_vested_val']:,.0f}",
            delta=f"{st_res['vested_delta']:+,.0f} € vs today",
        )
        k3.metric(
            "Simulated After-CGT",
            f"€{st_res['sim_after_cgt_val']:,.0f}",
        )
        k4.metric(
            "Simulated Unvested",
            f"€{st_res['sim_unvested_val']:,.0f}",
            delta=f"{st_res['unvested_delta']:+,.0f} € vs today",
        )


@st.fragment
def _render_pension_retirement_simulator_fragment(pen_kpis: dict):
    """Isolated fragment for interactive retirement projection without jumping tabs."""
    default_mo = round(float(pen_kpis.get("current_monthly_contribution") or 1000.0), 0)
    if default_mo <= 0:
        default_mo = 1000.0
    start_bal = float(pen_kpis.get("current_balance") or 0.0)

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        years_to_ret = st.slider(
            "Years to Retirement",
            min_value=5,
            max_value=40,
            value=25,
            step=1,
            key="pen_sim_years",
        )
    with c2:
        mo_contrib = st.number_input(
            "Monthly Contribution (€)",
            min_value=0.0,
            max_value=20000.0,
            value=float(default_mo),
            step=50.0,
            help="Total monthly inflow (Employee + Employer Match). Pre-filled from your latest monthly deposit.",
            key="pen_sim_mo_contrib",
        )
    with c3:
        exp_return = st.number_input(
            "Expected Return (%/yr)",
            min_value=0.0,
            max_value=15.0,
            value=7.0,
            step=0.5,
            key="pen_sim_return",
        )
    with c4:
        inflation_pct = st.number_input(
            "Inflation (%/yr)",
            min_value=0.0,
            max_value=8.0,
            value=2.0,
            step=0.5,
            help="Used to discount future values into today's purchasing power.",
            key="pen_sim_inflation",
        )
    with c5:
        swr_pct = st.number_input(
            "Withdrawal Rate (%/yr)",
            min_value=2.0,
            max_value=8.0,
            value=4.0,
            step=0.25,
            help="Safe Withdrawal Rate (e.g. 4% rule) used to estimate monthly retirement income.",
            key="pen_sim_swr",
        )

    proj_df, summary = assets_logic.project_pension_retirement(
        current_balance=start_bal,
        monthly_contribution=mo_contrib,
        years_to_retire=years_to_ret,
        annual_return_pct=exp_return,
        inflation_pct=inflation_pct,
        swr_pct=swr_pct,
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        f"Projected Pot ({summary['target_year']})",
        f"€{summary['projected_nominal']:,.0f}",
        delta=f"{summary['growth_share_pct']:.0f}% from compounding",
        delta_color="off",
    )
    m2.metric(
        "In Today's Euros (Real)",
        f"€{summary['projected_real']:,.0f}",
        delta=f"Discounted at {inflation_pct:.1f}%/yr",
        delta_color="off",
    )
    m3.metric(
        f"Est. Monthly Income ({swr_pct:g}%)",
        f"€{summary['monthly_income_real']:,.0f}/mo",
        delta=f"Nominal: €{summary['monthly_income_nominal']:,.0f}/mo",
        delta_color="off",
        help="Estimated gross monthly income in today's purchasing power at the selected withdrawal rate.",
    )
    m4.metric(
        "Future Contributions",
        f"€{summary['total_future_contributions']:,.0f}",
        delta=f"Growth: +€{summary['total_compounding_growth']:,.0f}",
        delta_color="off",
    )

    ui.render_pension_projection_chart(proj_df)

ui.init_page("Assets & Investments")
st.title("📈 Assets & Investments")

if st.session_state.get("assets_save_banner"):
    st.success(st.session_state.pop("assets_save_banner"))

if config.is_family_mode():
    from backend import i18n
    from backend.services import settings_service
    _hh = settings_service.get_household_settings()
    _tab_specs = [
        ("loans", i18n.t("settings.mod_loans"), bool(_hh.get("module_loans", False))),
        ("property", i18n.t("settings.mod_property"), bool(_hh.get("module_property", False))),
        ("stocks", i18n.t("settings.mod_stocks"), bool(_hh.get("module_stocks", False))),
        ("pension", i18n.t("settings.mod_pension"), bool(_hh.get("module_pension", False))),
    ]
    _enabled = [(k, lbl) for k, lbl, on in _tab_specs if on]
    if not _enabled:
        st.info("Enable at least one Asset module in Settings to use this page.")
        st.stop()
    _rendered = st.tabs([lbl for _, lbl in _enabled])
    _tmap = {k: tab for (k, _), tab in zip(_enabled, _rendered)}
    tab_loans = _tmap.get("loans")
    tab_property = _tmap.get("property")
    tab_stocks = _tmap.get("stocks")
    tab_pension = _tmap.get("pension")
else:
    tab_loans, tab_property, tab_stocks, tab_pension = st.tabs([
        "🤝 Loans & Receivables",
        "🏡 Property Valuations",
        "📈 Stocks & Vesting",
        "🧓 Pension",
    ])

# =====================================================================
# TAB 1: LOANS & RECEIVABLES (assets.dim_loans)
# =====================================================================
if tab_loans is not None:
    with tab_loans:
        tx_table_id = config.get_table_id()
        try:
            loans_df = assets_service.get_dim_loans(config.LOANS_TABLE_ID)
            loan_tx_df = assets_service.get_loan_transactions(tx_table_id, config.LOANS_TABLE_ID)
            loan_receivables_df = assets_service.get_loan_receivables(config.LOAN_RECEIVABLES_VIEW_ID)
        except Exception as e:
            st.error(f"Error loading loans data: {e}")
            st.stop()

        summary_df, loan_kpis = assets_logic.calculate_loan_portfolio_summary(loans_df, loan_tx_df)

        # 1. KPI Summary Cards
        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "Active Loans",
            f"{loan_kpis['active_count']} / {len(summary_df)}",
            help="Number of active loans vs total tracked loans in dim_loans.",
        )
        k2.metric(
            "Total Disbursed (Funded)",
            f"{loan_kpis['total_funded']:,.0f} €",
            delta=f"Principal: {loan_kpis['total_principal']:,.0f} €",
            delta_color="off",
        )
        k3.metric(
            "Total Repaid to Date",
            f"{loan_kpis['total_repaid']:,.0f} €",
            delta=f"{loan_kpis['overall_repaid_pct']:.1f}% repaid",
        )
        k4.metric(
            "Remaining Receivable",
            f"{loan_kpis['total_remaining']:,.0f} €",
            help="Total remaining loan balance included under 'Receivables' in Net Worth.",
        )

        if not summary_df.empty:
            st.markdown("#### 📊 Repayment Progress by Loan")
            st.dataframe(
                summary_df,
                use_container_width=True,
                hide_index=True,
                column_order=[
                    "borrower_name",
                    "loan_id",
                    "status",
                    "start_date",
                    "initial_principal",
                    "total_funded",
                    "total_repaid",
                    "remaining_balance",
                    "repaid_pct",
                ],
                column_config={
                    "borrower_name": st.column_config.TextColumn("Borrower", width="small"),
                    "loan_id": st.column_config.TextColumn("Loan ID", width="medium"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "start_date": st.column_config.DateColumn("Start Date", format="YYYY-MM-DD", width="small"),
                    "initial_principal": st.column_config.NumberColumn("Initial Principal", format="euro", step=0.01, width="small"),
                    "total_funded": st.column_config.NumberColumn("Funded (Outflow)", format="euro", step=0.01, width="small"),
                    "total_repaid": st.column_config.NumberColumn("Repaid (Inflow)", format="euro", step=0.01, width="small"),
                    "remaining_balance": st.column_config.NumberColumn("Remaining Balance", format="euro", step=0.01, width="small"),
                    "repaid_pct": st.column_config.ProgressColumn(
                        "% Repaid",
                        format="%.1f%%",
                        min_value=0.0,
                        max_value=100.0,
                        width="medium",
                    ),
                },
            )

        st.divider()
        st.markdown(
            "#### ✏️ Manage Loans",
            help="Table: `assets.dim_loans`. Ensure Funding Label and Repayment Label match the exact `label` values on your bank transactions.",
        )

        edited_loans_df = st.data_editor(
            loans_df,
            column_config=ui.get_loans_editor_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="dim_loans_editor",
        )

        if st.button("💾 Save Loans & Refresh Net Worth", type="primary", key="save_dim_loans_btn"):
            with st.spinner("Saving loans and refreshing Net Worth..."):
                ok, msg = assets_service.save_dim_loans(config.LOANS_TABLE_ID, edited_loans_df)
            if ok:
                st.session_state.assets_save_banner = msg
                st.rerun()
            else:
                st.error(f"🚨 {msg}")

        st.divider()
        with st.expander("🔍 Inspect Matched Loan Transactions & Monthly Receivable History", expanded=False):
            loan_filter_opts = ["ALL"] + (loans_df["loan_id"].dropna().astype(str).tolist() if not loans_df.empty else [])
            selected_loan_filter = st.selectbox(
                "Filter by Loan:",
                options=loan_filter_opts,
                format_func=lambda x: "All Loans" if x == "ALL" else x,
                key="loan_inspector_filter",
            )

            st.markdown("##### 💳 Matched Bank Transactions (`funding_label` & `transaction_label`)")
            if loan_tx_df.empty:
                st.info("No bank transactions matched any loan's funding or repayment labels.")
            else:
                filtered_tx = (
                    loan_tx_df
                    if selected_loan_filter == "ALL"
                    else loan_tx_df[loan_tx_df["loan_id"] == selected_loan_filter]
                )
                st.dataframe(
                    filtered_tx,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "loan_id": st.column_config.TextColumn("Loan ID", width="medium"),
                        "borrower_name": st.column_config.TextColumn("Borrower", width="small"),
                        "date": st.column_config.DateColumn("Date", format="YYYY-MM-DD", width="small"),
                        "account": st.column_config.TextColumn("Account", width="small"),
                        "loan_flow_type": st.column_config.TextColumn("Type", width="medium"),
                        "description": st.column_config.TextColumn("Description", width="large"),
                        "label": st.column_config.TextColumn("Label", width="medium"),
                        "debit": st.column_config.NumberColumn("Debit (Outflow)", format="euro", step=0.01, width="small"),
                        "credit": st.column_config.NumberColumn("Credit (Repayment)", format="euro", step=0.01, width="small"),
                    },
                )

            st.markdown("##### 📅 Monthly Receivable Balance (`view_loan_receivables`)")
            if loan_receivables_df.empty:
                st.info("No rows returned from `view_loan_receivables`.")
            else:
                filtered_rec = (
                    loan_receivables_df
                    if selected_loan_filter == "ALL"
                    else loan_receivables_df[loan_receivables_df["loan_id"] == selected_loan_filter]
                )
                st.dataframe(
                    filtered_rec,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "loan_id": st.column_config.TextColumn("Loan ID", width="medium"),
                        "report_month": st.column_config.DateColumn("Month", format="YYYY-MM-DD", width="small"),
                        "remaining_asset_value": st.column_config.NumberColumn(
                            "Remaining Receivable (€)", format="euro", step=0.01, width="medium"
                        ),
                    },
                )


# =====================================================================
# TAB 2: PROPERTY VALUATIONS (assets.dim_property_assets)
# =====================================================================
if tab_property is not None:
    with tab_property:
        try:
            prop_df = assets_service.get_dim_property_assets(config.PROPERTY_ASSETS_TABLE_ID)
            mortgage_sched_df = mortgage_service.get_mortgage_schedule(config.MORTGAGE_SCHEDULE_VIEW_ID)
        except Exception as e:
            st.error(f"Error loading property valuation data: {e}")
            st.stop()

        prop_kpis = assets_logic.calculate_property_summary(prop_df, mortgage_sched_df)

        p1, p2, p3, p4 = st.columns(4)
        p1.metric(
            "Latest Property Valuation",
            f"{prop_kpis['latest_valuation']:,.0f} €",
            delta=f"As of {prop_kpis['latest_valuation_date']}",
            delta_color="off",
        )
        p2.metric(
            "Current Mortgage Debt",
            f"{prop_kpis['current_mortgage_balance']:,.0f} €",
            help="Latest actual/current balance from view_mortgage_full_schedule.",
        )
        p3.metric(
            "Estimated Net Home Equity",
            f"{prop_kpis['net_home_equity']:,.0f} €",
            delta=f"{100.0 - prop_kpis['ltv_pct']:.1f}% equity",
        )
        p4.metric(
            "Loan-to-Value (LTV)",
            f"{prop_kpis['ltv_pct']:.1f}%",
            help="Current Mortgage Debt divided by Latest Property Valuation.",
        )

        st.divider()
        st.markdown(
            "#### ✏️ Manage Property Valuations",
            help="Table: `assets.dim_property_assets`. Add a new row with a newer Valuation Date to record a valuation update without overwriting prior Net Worth months.",
        )

        edited_prop_df = st.data_editor(
            prop_df,
            column_config=ui.get_property_assets_editor_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="dim_property_assets_editor",
        )

        if st.button("💾 Save Property Valuations & Refresh Net Worth", type="primary", key="save_dim_prop_btn"):
            with st.spinner("Saving property valuations and refreshing Net Worth..."):
                ok, msg = assets_service.save_dim_property_assets(config.PROPERTY_ASSETS_TABLE_ID, edited_prop_df)
            if ok:
                st.session_state.assets_save_banner = msg
                st.rerun()
            else:
                st.error(f"🚨 {msg}")


# =====================================================================
# TAB 3: STOCKS & VESTING (NATIVE BROKER IMPORTER + LIVE YFINANCE MARK-TO-MARKET)
# =====================================================================
if tab_stocks is not None:
    with tab_stocks:
        price_meta = stocks_service.get_latest_stock_price_meta()

        stocks_df = None
        monthly_history_df = pd.DataFrame()
        vests_df = pd.DataFrame()
        unvested_df = pd.DataFrame()
        sales_df = pd.DataFrame()
        try:
            stocks_df = stocks_service.get_stocks_data(config.STOCKS_TABLE_ID)
            monthly_history_df = stocks_service.get_stocks_monthly_history()
            vests_df = stocks_service.get_stock_vests()
            unvested_df = stocks_service.get_stock_unvested()
            sales_df = stocks_service.get_stock_sales()
        except Exception as e:
            st.error(f"Error fetching stock data: {e}")

        if stocks_df is not None and stocks_df.empty:
            st.info("No stock data available. Upload your broker equity exports below to get started.")
        elif stocks_df is not None:
            with st.spinner(f"Fetching live price for {config.STOCK_TICKER}..."):
                stock_info = market_data_service.get_stock_price(config.STOCK_TICKER)

            live_spot_eur = (
                float(stock_info["price_eur"])
                if stock_info and stock_info.get("price_eur")
                else (float(price_meta["goog_eur"]) if price_meta and price_meta.get("goog_eur") else None)
            )
            stock_analytics = stocks_logic.build_stock_analytics(
                stocks_df=stocks_df,
                vests_df=vests_df,
                unvested_df=unvested_df,
                sales_df=sales_df,
                monthly_history_df=monthly_history_df,
                spot_eur=live_spot_eur,
            )
            stock_kpis = stock_analytics["kpis"]

            ui.render_stock_metrics(stock_kpis)
            if stock_kpis.get("auto_vested_count", 0) > 0:
                st.info(
                    f"ℹ️ **{stock_kpis['auto_vested_count']} vest(s)** have auto-promoted from your unvested schedule "
                    f"using your historical net deposit ratio. Drop in a fresh Stock Statement below anytime to reconcile exact deposited shares."
                )

            st.divider()
            if stock_info:
                ui.render_stock_price_card(stock_info, avg_cost_eur=stock_kpis.get("avg_cost_basis_eur"))
            else:
                st.warning(f"Could not retrieve live market data for ticker: **{config.STOCK_TICKER}**")

            st.divider()
            sc1, sc2 = st.columns([1.2, 1.0])
            with sc1:
                st.markdown(
                    "#### 📈 Portfolio Value vs. Vest Cost Basis",
                    help="Historical monthly Mark-to-Market EUR value split into Vest Cost Basis and Unrealized Market Gain.",
                )
                ui.render_stock_attribution_chart(stock_analytics["monthly_attribution_df"])
            with sc2:
                st.markdown(
                    "#### 🗓️ Upcoming Vesting Runway by Grant",
                    help="Quarterly scheduled after-tax vests color-coded by Grant ID so upcoming vesting cliffs are immediately visible.",
                )
                ui.render_stock_runway_by_grant_chart(stock_analytics["upcoming_runway_df"])

            st.divider()
            ui.render_stock_grants_and_annual_tables(
                grants_df=stock_analytics["grants_df"],
                annual_df=stock_analytics["annual_df"],
                schedule_df=stocks_df,
            )

            st.divider()
            st.markdown(
                "#### 🔮 Sale (FIFO CGT) & Price/FX Simulator",
                help=f"Simulate selling shares under FIFO CGT rules ({config.CGT_RATE_PCT:g}% rate, €{config.CGT_ANNUAL_EXEMPTION_EUR:,.0f} exemption) or stress-test {config.STOCK_TICKER} price & USD/EUR FX changes.",
            )
            _render_stock_simulator_fragment(
                stock_kpis=stock_kpis,
                held_lots_df=stock_analytics["held_lots_df"],
                stock_info=stock_info,
                price_meta=price_meta,
            )

        st.divider()
        with st.expander("📥 Import Broker Exports (CSV / Excel)", expanded=False):
            st.caption(
                "Upload your **Stock Statement** (realized vests, deduplicated by `Purno`) and/or "
                "**Restricted Shares Vesting** (unvested schedule) CSV/XLSX exports from your equity broker. "
                "You can upload one or both files at once (or a single workbook containing both sheets)."
            )
            uploaded_files = st.file_uploader(
                "Drop broker CSV or Excel export(s)",
                type=["csv", "xlsx", "xls"],
                accept_multiple_files=True,
                key="broker_stock_uploader",
            )
            if uploaded_files:
                combined_vests = []
                combined_unvested = []
                parse_errors = []

                for uf in uploaded_files:
                    parsed = stock_parsers.detect_and_parse_stock_upload(uf.getvalue(), filename=uf.name)
                    if parsed["vests_df"] is not None:
                        combined_vests.append(parsed["vests_df"])
                    if parsed["unvested_df"] is not None:
                        combined_unvested.append(parsed["unvested_df"])
                    parse_errors.extend(parsed["errors"])

                for err in parse_errors:
                    st.warning(f"⚠️ {err}")

                merged_vests_df = (
                    pd.concat(combined_vests, ignore_index=True).drop_duplicates(subset=["purno"], keep="last")
                    if combined_vests
                    else None
                )
                merged_unvested_df = (
                    pd.concat(combined_unvested, ignore_index=True)
                    .drop_duplicates(subset=["vest_date", "grant_id"], keep="last")
                    if combined_unvested
                    else None
                )

                if merged_vests_df is not None:
                    st.success(
                        f"✅ Detected **Realized Stock Statement**: **{len(merged_vests_df)}** vests "
                        f"({merged_vests_df['vest_date'].min()} → {merged_vests_df['vest_date'].max()}, "
                        f"**{merged_vests_df['shares_deposited'].sum():,.3f}** net shares deposited across "
                        f"{merged_vests_df['grant_id'].nunique()} grants)."
                    )
                    st.dataframe(merged_vests_df.head(5), use_container_width=True, hide_index=True)

                if merged_unvested_df is not None:
                    st.success(
                        f"✅ Detected **Unvested Schedule**: **{len(merged_unvested_df)}** rows "
                        f"({merged_unvested_df['vest_date'].min()} → {merged_unvested_df['vest_date'].max()}, "
                        f"**{merged_unvested_df['total_gsus'].sum():,.3f}** total units across "
                        f"{merged_unvested_df['grant_id'].nunique()} grants)."
                    )
                    st.dataframe(merged_unvested_df.head(5), use_container_width=True, hide_index=True)

                if merged_vests_df is not None or merged_unvested_df is not None:
                    if st.button("🚀 Import Broker Data & Refresh Net Worth", type="primary", key="commit_broker_import_btn"):
                        with st.spinner("Importing broker data, rebuilding stocks & refreshing Net Worth..."):
                            ok, msg, _ = stocks_service.import_broker_upload(
                                vests_df=merged_vests_df,
                                unvested_df=merged_unvested_df,
                            )
                        if ok:
                            st.session_state.assets_save_banner = f"🎉 {msg}"
                            st.rerun()
                        else:
                            st.error(f"🚨 {msg}")

        with st.expander("✏️ Manage Unvested Schedule, Share Sales & Realized Records", expanded=False):
            sub_unv, sub_sales, sub_real = st.tabs([
                "🗓️ Unvested Schedule",
                "💸 Share Sales Log",
                "📜 Realized Broker Vests",
            ])

            with sub_unv:
                unv_df = stocks_service.get_stock_unvested()
                if not unv_df.empty:
                    for dcol in ("vest_date", "grant_date"):
                        if dcol in unv_df.columns:
                            unv_df[dcol] = pd.to_datetime(unv_df[dcol], errors="coerce").dt.date
                else:
                    unv_df = pd.DataFrame(columns=["vest_date", "grant_id", "grant_date", "total_gsus", "original_gsus", "deus"])

                edited_unv_df = st.data_editor(
                    unv_df,
                    num_rows="dynamic",
                    use_container_width=True,
                    hide_index=True,
                    key="stock_unvested_editor",
                )
                if st.button("💾 Save Unvested Schedule & Refresh Net Worth", type="primary", key="save_unvested_btn"):
                    with st.spinner("Saving unvested schedule and refreshing Net Worth..."):
                        ok, msg = stocks_service.save_unvested_schedule(edited_unv_df)
                    if ok:
                        st.session_state.assets_save_banner = f"🎉 {msg}"
                        st.rerun()
                    else:
                        st.error(f"🚨 {msg}")

            with sub_sales:
                st.caption("Log any share sales here to deduct sold shares from Net Shares Held and Net Worth.")
                sales_df = stocks_service.get_stock_sales()
                if not sales_df.empty and "sale_date" in sales_df.columns:
                    sales_df["sale_date"] = pd.to_datetime(sales_df["sale_date"], errors="coerce").dt.date
                edited_sales_df = st.data_editor(
                    sales_df,
                    num_rows="dynamic",
                    use_container_width=True,
                    hide_index=True,
                    key="stock_sales_editor",
                    column_config={
                        "sale_date": st.column_config.DateColumn("Sale Date"),
                        "shares_sold": st.column_config.NumberColumn("Shares Sold", format="%.4f", min_value=0.0),
                        "price_eur": st.column_config.NumberColumn("Sale Price (€)", format="€%,.2f"),
                        "notes": st.column_config.TextColumn("Notes"),
                    },
                )
                if st.button("💾 Save Share Sales & Refresh Net Worth", type="primary", key="save_stock_sales_btn"):
                    with st.spinner("Saving share sales and refreshing Net Worth..."):
                        ok, msg = stocks_service.save_stock_sales(edited_sales_df)
                    if ok:
                        st.session_state.assets_save_banner = f"🎉 {msg}"
                        st.rerun()
                    else:
                        st.error(f"🚨 {msg}")

            with sub_real:
                real_df = stocks_service.get_stock_vests()
                if real_df.empty:
                    st.info("No realized broker vests imported yet.")
                else:
                    st.caption(f"{len(real_df)} realized broker releases · {real_df['shares_deposited'].sum():,.3f} total net shares deposited")
                    st.dataframe(real_df, use_container_width=True, hide_index=True)


# =====================================================================
# TAB 4: PENSION OVERVIEW (NATIVE DUCKDB TABLE + PORTAL CSV & GSHEET SYNC)
# =====================================================================
if tab_pension is not None:
    with tab_pension:
        try:
            pension_monthly_df, pension_raw_df = assets_service.get_pension_overview_data(
                config.PENSION_MONTHLY_VIEW_ID,
                config.PENSION_RAW_TABLE_ID,
            )
        except Exception as e:
            st.error(f"Error loading pension data: {e}")
            st.stop()

        pen_analytics = assets_logic.build_pension_analytics(pension_monthly_df, pension_raw_df)
        pen_kpis = pen_analytics["kpis"]
        pen_monthly_series = pen_analytics["monthly_df"]
        pen_annual_df = pen_analytics["annual_df"]
        pen_funds_df = pen_analytics["funds_df"]

        if pen_kpis.get("active_fund") and pen_kpis["active_fund"] != "—":
            st.caption(
                f"Active Fund: **{pen_kpis['active_fund']}** · "
                f"NAV: **€{pen_kpis['latest_unit_price_eur']:.3f}** "
                f"(Avg cost: €{pen_kpis['avg_unit_cost_eur']:.3f}, {pen_kpis['unit_price_gain_pct']:+.1f}%) · "
                f"{pen_kpis['total_units']:,.2f} units"
            )

        ui.render_pension_metrics(pen_kpis)

        st.divider()
        ch1, ch2 = st.columns([1.2, 1.0])
        with ch1:
            st.markdown(
                "#### 📈 Value Growth & Attribution",
                help="Cumulative Employee Contributions, Employer Match, and Investment Gain with total Market Value line.",
            )
            ui.render_pension_growth_chart(pen_monthly_series)
        with ch2:
            st.markdown(
                "#### 📊 Fund Unit Price (NAV) vs. Avg Cost",
                help="Monthly unit price (€/unit) compared against your cumulative weighted average purchase price. Vertical line marks a fund switch.",
            )
            ui.render_pension_nav_chart(pen_monthly_series, fund_switches=pen_kpis.get("fund_switches"))

        st.divider()
        st.markdown(
            "#### 📆 Annual Pension Scorecard",
            help="Year-by-year contributions, market gain/loss, ending balance, and Modified Dietz annual return.",
        )
        ui.render_pension_annual_scorecard(pen_annual_df, funds_df=pen_funds_df)

        st.divider()
        st.markdown(
            "#### 🔮 Retirement Trajectory Simulator",
            help="Compounds your current balance and ongoing monthly contributions into nominal and inflation-adjusted retirement projections.",
        )
        _render_pension_retirement_simulator_fragment(pen_kpis)

        st.divider()
        with st.expander("📥 Import Pension Portal Export (CSV / Excel)", expanded=False):
            pen_upload = st.file_uploader(
                "Drop pension portal transaction history export (CSV or Excel)",
                type=["csv", "xlsx", "xls"],
                key="pension_portal_uploader",
                help="Automatically maps columns and skips duplicate rows already stored in DuckDB.",
            )
            if pen_upload is not None:
                parsed_pen = pension_parsers.parse_pension_upload(pen_upload.getvalue(), filename=pen_upload.name)
                for err in parsed_pen["errors"]:
                    st.warning(f"⚠️ {err}")
                parsed_pen_df = parsed_pen["df"]
                if parsed_pen_df is not None and not parsed_pen_df.empty:
                    st.success(
                        f"✅ Parsed **{len(parsed_pen_df)}** row(s) "
                        f"({parsed_pen_df['Effective_Date'].min()} → {parsed_pen_df['Effective_Date'].max()}, "
                        f"€{parsed_pen_df['Amount'].sum():,.2f} net amount across {parsed_pen_df['Fund'].nunique()} fund(s))."
                    )
                    st.dataframe(parsed_pen_df.tail(6), use_container_width=True, hide_index=True)
                    if st.button(
                        "🚀 Import New Rows & Refresh Net Worth",
                        type="primary",
                        key="commit_pension_import_btn",
                    ):
                        with st.spinner("Importing new pension rows and refreshing Net Worth..."):
                            ok, msg, _ = assets_service.import_pension_upload(parsed_pen_df)
                        if ok:
                            st.session_state.assets_save_banner = f"🎉 {msg}"
                            st.rerun()
                        else:
                            st.error(f"🚨 {msg}")

        with st.expander("📅 Monthly History & Raw Contributions Editor", expanded=False):
            p_sub_monthly, p_sub_raw = st.tabs(["📊 Monthly Balances", "✏️ Edit Raw Rows"])
            with p_sub_monthly:
                if pen_monthly_series.empty:
                    st.info("No pension monthly data available.")
                else:
                    st.dataframe(
                        pen_monthly_series.sort_values("month", ascending=False),
                        use_container_width=True,
                        hide_index=True,
                        column_order=[
                            "month",
                            "active_fund",
                            "monthly_contrib",
                            "total_contributions",
                            "market_value",
                            "investment_gain",
                            "gain_pct",
                            "unit_price_eur",
                        ],
                        column_config={
                            "month": st.column_config.TextColumn("Month", width="small"),
                            "active_fund": st.column_config.TextColumn("Fund", width="medium"),
                            "monthly_contrib": st.column_config.NumberColumn("Added (€)", format="euro", step=1, width="small"),
                            "total_contributions": st.column_config.NumberColumn("Cum. Contribs (€)", format="euro", step=1, width="small"),
                            "market_value": st.column_config.NumberColumn("Balance (€)", format="euro", step=1, width="small"),
                            "investment_gain": st.column_config.NumberColumn("Cum. Gain (€)", format="euro", step=1, width="small"),
                            "gain_pct": st.column_config.NumberColumn("Gain %", format="%+.1f%%", width="small"),
                            "unit_price_eur": st.column_config.NumberColumn("NAV (€)", format="€%.3f", width="small"),
                        },
                    )
            with p_sub_raw:
                if pension_raw_df.empty:
                    st.info("No raw pension rows found.")
                else:
                    edit_pen_df = pension_raw_df.copy()
                    for dcol in ("Effective_Date", "Processing_Date"):
                        if dcol in edit_pen_df.columns:
                            edit_pen_df[dcol] = pd.to_datetime(edit_pen_df[dcol], errors="coerce").dt.date
                    edited_pension_df = st.data_editor(
                        edit_pen_df,
                        num_rows="dynamic",
                        use_container_width=True,
                        hide_index=True,
                        key="pension_raw_editor",
                    )
                    if st.button("💾 Save Pension Contributions & Refresh Net Worth", type="primary", key="save_pension_btn"):
                        with st.spinner("Saving pension contributions and refreshing Net Worth..."):
                            ok, msg = assets_service.save_pension_raw_data(edited_pension_df)
                        if ok:
                            st.session_state.assets_save_banner = f"🎉 {msg}"
                            st.rerun()
                        else:
                            st.error(f"🚨 {msg}")
