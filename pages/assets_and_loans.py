import importlib
import pandas as pd
import streamlit as st
import config
import ui
from backend.domain import assets_logic, stocks_logic
from backend.infrastructure import db_client, queries
from backend.infrastructure import stock_parsers
from backend.services import assets_service, market_data_service, mortgage_service, stocks_service

if "_assets_modules_reloaded_v1" not in st.session_state:
    importlib.reload(config)
    importlib.reload(queries)
    importlib.reload(db_client)
    importlib.reload(assets_logic)
    importlib.reload(assets_service)
    importlib.reload(ui)
    st.session_state["_assets_modules_reloaded_v1"] = True

ui.init_page("Assets & Investments")
st.title("📈 Assets & Investments")

if st.session_state.get("assets_save_banner"):
    st.success(st.session_state.pop("assets_save_banner"))

tab_loans, tab_property, tab_stocks, tab_pension = st.tabs([
    "🤝 Loans & Receivables",
    "🏡 Property Valuations",
    "📈 Stocks & Vesting",
    "🧓 Pension",
])

# =====================================================================
# TAB 1: LOANS & RECEIVABLES (assets.dim_loans)
# =====================================================================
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
with tab_stocks:
    price_meta = stocks_service.get_latest_stock_price_meta()
    hdr_col1, hdr_col2 = st.columns([3, 1])
    with hdr_col1:
        if price_meta and price_meta.get("goog_eur"):
            upd_raw = price_meta.get("updated_at")
            upd_str = pd.to_datetime(upd_raw).strftime("%Y-%m-%d %H:%M UTC") if upd_raw is not None else "N/A"
            st.caption(
                f"Mark-to-Market Valuation active · Cached `{config.STOCK_TICKER}`: "
                f"**€{float(price_meta['goog_eur']):,.2f}** "
                f"(${float(price_meta['goog_usd']):,.2f} × {float(price_meta['usd_eur']):.4f}) · "
                f"Updated: {upd_str}"
            )
    with hdr_col2:
        if st.button(
            "🔄 Refresh Prices & Vesting",
            use_container_width=True,
            key="refresh_stocks_prices_btn",
            help="Fetches latest STOCK & USD/EUR prices via yfinance, auto-promotes passed vest dates, and updates Net Worth.",
        ):
            with st.spinner("Refreshing STOCK/EUR prices & rebuilding Net Worth..."):
                ok, msg, _ = stocks_service.refresh_prices_and_vesting()
            if ok:
                st.session_state.assets_save_banner = f"🎉 {msg}"
                st.rerun()
            else:
                st.error(f"🚨 {msg}")

    stocks_df = None
    monthly_history_df = pd.DataFrame()
    try:
        stocks_df = stocks_service.get_stocks_data(config.STOCKS_TABLE_ID)
        monthly_history_df = stocks_service.get_stocks_monthly_history()
    except Exception as e:
        st.error(f"Error fetching stock data: {e}")

    if stocks_df is not None and stocks_df.empty:
        st.info("No stock data available. Upload your broker broker exports below to get started.")
    elif stocks_df is not None:
        with st.spinner(f"Fetching live price for {config.STOCK_TICKER}..."):
            stock_info = market_data_service.get_stock_price(config.STOCK_TICKER)

        stock_metrics = stocks_logic.calculate_stock_metrics(stocks_df)

        if stock_info:
            ui.render_stock_price_card(stock_info)
            st.divider()
        else:
            st.warning(f"Could not retrieve live market data for ticker: **{config.STOCK_TICKER}**")

        ui.render_stock_metrics(stock_metrics)
        if stock_metrics.get("auto_vested_count", 0) > 0:
            st.info(
                f"ℹ️ **{stock_metrics['auto_vested_count']} vest(s)** have auto-promoted from your unvested schedule "
                f"using your historical net deposit ratio. Drop in a fresh broker Stock Statement below anytime to reconcile exact deposited shares."
            )
        st.divider()
        ui.render_stock_visualizations(stocks_df, monthly_history_df=monthly_history_df)

    st.divider()
    with st.expander("📥 Import Broker Exports (broker CSV / Excel)", expanded=False):
        st.caption(
            "Upload your **Stock Statement** (realized vests, deduplicated by `Purno`) and/or "
            "**Restricted Shares Vesting** (unvested schedule) CSV/XLSX exports from broker at Work. "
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
                    f"**{merged_unvested_df['total_gsus'].sum():,.3f}** total GSUs across "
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
# TAB 4: PENSION OVERVIEW (NATIVE DUCKDB TABLE + OPTIONAL GSHEET SYNC)
# =====================================================================
with tab_pension:
    _, p_hdr2 = st.columns([3, 1])
    with p_hdr2:
        if st.button(
            "🔄 Sync from Google Sheet",
            use_container_width=True,
            key="sync_pension_gsheet_btn",
            help="Pulls the latest Pension contributions from Google Sheets into `assets.raw_pension_gsheet`.",
        ):
            with st.spinner("Pulling latest Pension rows from Google Sheets..."):
                ok, msg = assets_service.sync_pension_from_google_sheet()
            if ok:
                st.session_state.assets_save_banner = f"🎉 {msg}"
                st.rerun()
            else:
                st.error(f"🚨 {msg}")

    try:
        pension_monthly_df, pension_raw_df = assets_service.get_pension_overview_data(
            config.PENSION_MONTHLY_VIEW_ID,
            config.PENSION_RAW_TABLE_ID,
        )
    except Exception as e:
        st.error(f"Error loading pension data: {e}")
        st.stop()

    pen_kpis = assets_logic.calculate_pension_summary(pension_monthly_df, pension_raw_df)

    r1, r2, r3, r4 = st.columns(4)
    r1.metric(
        "Current Pension Value",
        f"{pen_kpis['current_balance']:,.0f} €",
        delta=f"As of {pen_kpis['latest_month']}",
        delta_color="off",
    )
    r2.metric(
        "Total Regular Contributions",
        f"{pen_kpis['total_contributions']:,.0f} €",
    )
    r3.metric(
        "Investment Gain",
        f"{pen_kpis['investment_gain']:+,.0f} €",
        delta=f"{pen_kpis['investment_gain_pct']:+.1f}%",
    )
    r4.metric(
        "Accumulated Units",
        f"{pen_kpis['total_units']:,.2f}",
        delta=f"Latest Price: {pen_kpis['latest_unit_price']:.2f}",
        delta_color="off",
    )

    st.divider()
    st.markdown("#### 📅 Monthly Pension Balance & Contributions")
    if pension_monthly_df.empty:
        st.info("No pension monthly data available.")
    else:
        st.dataframe(
            pension_monthly_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "month": st.column_config.DateColumn("Month", format="YYYY-MM-DD", width="small"),
                "account": st.column_config.TextColumn("Account", width="small"),
                "balance": st.column_config.NumberColumn("Pension Balance (€)", format="euro", step=0.01, width="medium"),
                "total_contributions": st.column_config.NumberColumn(
                    "Cumulative Regular Contributions (€)", format="euro", step=0.01, width="medium"
                ),
            },
        )

    with st.expander("✏️ Edit Raw Pension Contributions", expanded=False):
        if pension_raw_df.empty:
            st.info("No raw pension rows found.")
        else:
            edited_pension_df = st.data_editor(
                pension_raw_df,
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
