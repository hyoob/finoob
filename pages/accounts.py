import importlib
import streamlit as st
import config
import ui
from backend.domain import account_logic
from backend.infrastructure import db_client, enable_banking_client, queries
from backend.services import accounts_service, app_service

if "_accounts_modules_reloaded_v3" not in st.session_state:
    importlib.reload(config)
    importlib.reload(queries)
    importlib.reload(db_client)
    importlib.reload(enable_banking_client)
    importlib.reload(account_logic)
    importlib.reload(accounts_service)
    importlib.reload(ui)
    st.session_state["_accounts_modules_reloaded_v3"] = True

ui.init_page("Cash & Accounts")
categories, category_options, account_map, table_id = app_service.load_global_context()

st.title("💳 Cash & Accounts")

if st.session_state.get("accounts_save_banner"):
    st.success(st.session_state.pop("accounts_save_banner"))

tab_overview, tab_manage = st.tabs([
    "🏦 Accounts Overview & Sync Audit",
    "✏️ Manage Accounts",
])

# =====================================================================
# TAB 1: ACCOUNTS OVERVIEW & SYNC AUDIT
# =====================================================================
with tab_overview:
    f_col1, f_col2 = st.columns([1.5, 2.5])
    with f_col1:
        show_archived = st.toggle("Show Archived Accounts", value=False)
    full_df = accounts_service.get_accounts_dataframe(show_archived=show_archived)
    owner_options = ["All"] + sorted(
        full_df["owner"].dropna().astype(str).unique().tolist()
        if not full_df.empty and "owner" in full_df.columns
        else ["Joint"]
    )
    with f_col2:
        selected_owner = st.segmented_control(
            "Filter by Owner",
            options=owner_options,
            default="All",
            key="accounts_owner_filter",
        ) or "All"

    df = (
        full_df[full_df["owner"] == selected_owner].copy()
        if selected_owner != "All" and "owner" in full_df.columns
        else full_df.copy()
    )

    total_balance = accounts_service.calculate_total_balance(df)
    cash_total = float(df[df["account_type"] == "Cash"]["balance"].sum()) if not df.empty and "account_type" in df.columns else 0.0
    savings_total = float(df[df["account_type"] == "Savings"]["balance"].sum()) if not df.empty and "account_type" in df.columns else 0.0
    owner_totals = (
        full_df.groupby("owner")["balance"].sum().sort_values(ascending=False)
        if not full_df.empty and "owner" in full_df.columns
        else None
    )
    if owner_totals is not None and not owner_totals.empty:
        o_labels = " / ".join(str(o) for o in owner_totals.index[:3])
        o_vals = " / ".join(f"€{float(v):,.0f}" for v in owner_totals.values[:3])
    else:
        o_labels = "Owner"
        o_vals = "€0"

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Cash & Savings", f"€{total_balance:,.2f}")
    k2.metric("Checking / Cash Accounts", f"€{cash_total:,.2f}")
    k3.metric("Savings Accounts", f"€{savings_total:,.2f}")
    k4.metric(
        f"By Owner ({o_labels})",
        o_vals,
        help="Total Cash & Savings grouped by account owner.",
    )

    st.divider()

    # Alert banner if any linked Open Banking consent is expired or expiring within 14 days
    if "consent_days_left" in df.columns:
        expiring_df = df[df["consent_days_left"].notna() & (df["consent_days_left"] <= 14)]
        for _, exp_row in expiring_df.iterrows():
            days_left = int(exp_row["consent_days_left"])
            if days_left < 0:
                st.error(
                    f"🚨 Open Banking link for **{exp_row['account_name']}** expired {abs(days_left)} day(s) ago. "
                    "Re-authorize it on the **📥 Import & Sync** page."
                )
            else:
                st.warning(
                    f"⚠️ Open Banking link for **{exp_row['account_name']}** expires in **{days_left} day(s)**. "
                    "Re-authorize it soon on the **📥 Import & Sync** page."
                )

    styled_df = ui.format_accounts_table(df)
    st.dataframe(
        styled_df,
        column_config=ui.get_accounts_table_config(),
        use_container_width=True,
        hide_index=True,
        column_order=[
            "account_name",
            "owner",
            "bank",
            "account_type",
            "balance",
            "last_updated",
            "open_banking_status",
            "consent_expiry",
        ],
    )

    st.divider()
    st.subheader("🩺 Account Sync & Balance Audit")

    if st.button(
        "🔍 Run Balance & Sync Audit",
        type="primary",
        key="run_balance_audit_btn",
        help="Compares each account's latest recorded balance against its live Open Banking API balance.",
    ):
        with st.spinner("Auditing balances against Live Bank APIs..."):
            st.session_state.balance_audit_df = accounts_service.run_accounts_health_audit(
                table_id, show_archived=True
            )

    if "balance_audit_df" in st.session_state:
        audit_df = st.session_state.balance_audit_df
        if not show_archived:
            if "active" in audit_df.columns:
                audit_df = audit_df[audit_df["active"] == True]
            else:
                audit_df = audit_df[audit_df["account_id"].isin(df["account_id"])]
        st.dataframe(
            audit_df,
            use_container_width=True,
            hide_index=True,
            column_order=[
                "account_name",
                "bq_balance",
                "live_bank_balance",
                "bank_diff",
                "bank_balance_type",
                "last_bq_date",
                "status",
            ],
            column_config={
                "account_name": st.column_config.TextColumn("Account"),
                "bq_balance": st.column_config.NumberColumn("Recorded Balance", format="euro", step=0.01),
                "live_bank_balance": st.column_config.NumberColumn("Live Bank Balance", format="euro", step=0.01),
                "bank_diff": st.column_config.NumberColumn("Difference", format="euro", step=0.01),
                "bank_balance_type": st.column_config.TextColumn("API Balance Type"),
                "last_bq_date": st.column_config.TextColumn("Last Tx Date"),
                "status": st.column_config.TextColumn("Sync Status"),
            },
        )


# =====================================================================
# TAB 2: MANAGE ACCOUNTS (accounts.dim_accounts & accounts.dim_owners)
# =====================================================================
with tab_manage:
    owner_options = accounts_service.get_owner_options(config.OWNERS_TABLE_ID)

    with st.expander(f"👥 Manage Account Owners ({', '.join(owner_options)})", expanded=False):
        dim_owners_df = accounts_service.get_dim_owners_df(config.OWNERS_TABLE_ID)
        edited_owners_df = st.data_editor(
            dim_owners_df,
            column_config=ui.get_owners_editor_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="dim_owners_editor",
        )
        if st.button("💾 Save Owners", type="primary", key="save_dim_owners_btn"):
            with st.spinner("Saving account owners..."):
                ok_o, msg_o = accounts_service.save_dim_owners(edited_owners_df, config.OWNERS_TABLE_ID)
            if ok_o:
                st.session_state.accounts_save_banner = msg_o
                st.rerun()
            else:
                st.error(f"🚨 {msg_o}")

    st.markdown(
        "#### ✏️ Manage Accounts",
        help="Table: `accounts.dim_accounts`. Keep existing Canonical IDs (`account_id`) unchanged so they remain linked to historical transactions.",
    )

    dim_accounts_df = accounts_service.get_dim_accounts_df(config.ACCOUNTS_TABLE_ID)

    edited_accounts_df = st.data_editor(
        dim_accounts_df,
        column_config=ui.get_accounts_editor_config(owner_options=owner_options),
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key="dim_accounts_editor",
    )

    if st.button("💾 Save Accounts & Refresh Net Worth", type="primary", key="save_dim_accounts_btn"):
        with st.spinner("Saving accounts and refreshing Net Worth..."):
            ok, msg = accounts_service.save_dim_accounts(edited_accounts_df, config.ACCOUNTS_TABLE_ID)
        if ok:
            st.session_state.pop("balance_audit_df", None)
            st.session_state.accounts_save_banner = msg
            st.rerun()
        else:
            st.error(f"🚨 {msg}")
