import importlib
import streamlit as st
import config
import ui
from backend import i18n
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

ui.init_page("Cash & Accounts", header_title=i18n.t("page.accounts.title"))
categories, category_options, account_map, table_id = app_service.load_global_context()

if st.session_state.get("accounts_save_banner"):
    st.success(st.session_state.pop("accounts_save_banner"))

tab_overview, tab_manage = st.tabs([
    i18n.t("acc.tab.overview"),
    i18n.t("acc.tab.manage"),
])

# =====================================================================
# TAB 1: ACCOUNTS OVERVIEW & SYNC AUDIT
# =====================================================================
with tab_overview:
    f_col1, f_col2 = st.columns([1.5, 2.5])
    with f_col1:
        show_archived = st.toggle(i18n.t("acc.show_archived"), value=False)
    full_df = accounts_service.get_accounts_dataframe(show_archived=show_archived)
    owner_options = ["All"] + sorted(
        full_df["owner"].dropna().astype(str).unique().tolist()
        if not full_df.empty and "owner" in full_df.columns
        else ["Joint"]
    )
    with f_col2:
        selected_owner = st.segmented_control(
            i18n.t("acc.filter_owner"),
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
    k1.metric(i18n.t("acc.kpi.total"), f"€{total_balance:,.2f}")
    k2.metric(i18n.t("acc.kpi.checking"), f"€{cash_total:,.2f}")
    k3.metric(i18n.t("acc.kpi.savings"), f"€{savings_total:,.2f}")
    k4.metric(
        i18n.t("acc.kpi.by_owner", labels=o_labels),
        o_vals,
        help="Total Cash & Savings grouped by account owner.",
    )

    st.write("")

    # Alert banner with direct 1-click link if any Open Banking consent is expired or expiring within 14 days
    if "consent_days_left" in df.columns:
        expiring_df = df[df["consent_days_left"].notna() & (df["consent_days_left"] <= 14)]
        for _, exp_row in expiring_df.iterrows():
            days_left = int(exp_row["consent_days_left"])
            al_c1, al_c2 = st.columns([4.5, 1.2])
            with al_c1:
                if days_left < 0:
                    st.error(
                        f"Open Banking link for **{exp_row['account_name']}** expired {abs(days_left)} day(s) ago.",
                        icon=":material/link_off:",
                    )
                else:
                    st.warning(
                        f"Open Banking link for **{exp_row['account_name']}** expires in **{days_left} day(s)**.",
                        icon=":material/schedule:",
                    )
            with al_c2:
                st.page_link("pages/import_sync.py", label="Reconnect", icon=":material/sync:", use_container_width=True)

    with st.container(border=True):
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
    st.subheader(i18n.t("acc.audit.title"))

    if st.button(
        i18n.t("acc.audit.btn"),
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

    with st.expander(i18n.t("acc.manage.owners", owners=", ".join(owner_options)), expanded=False):
        dim_owners_df = accounts_service.get_dim_owners_df(config.OWNERS_TABLE_ID)
        edited_owners_df = st.data_editor(
            dim_owners_df,
            column_config=ui.get_owners_editor_config(),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="dim_owners_editor",
        )
        if st.button(i18n.t("acc.manage.save_owners"), type="primary", key="save_dim_owners_btn"):
            with st.spinner("Saving account owners..."):
                ok_o, msg_o = accounts_service.save_dim_owners(edited_owners_df, config.OWNERS_TABLE_ID)
            if ok_o:
                st.session_state.accounts_save_banner = msg_o
                st.rerun()
            else:
                st.error(f"🚨 {msg_o}")

    st.markdown(
        i18n.t("acc.manage.accounts"),
        help="Keep existing Canonical IDs (`account_id`) unchanged so they remain linked to historical transactions.",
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

    if st.button(i18n.t("acc.manage.save_accounts"), type="primary", key="save_dim_accounts_btn"):
        with st.spinner("Saving accounts and refreshing Net Worth..."):
            ok, msg = accounts_service.save_dim_accounts(edited_accounts_df, config.ACCOUNTS_TABLE_ID)
        if ok:
            st.session_state.pop("balance_audit_df", None)
            st.session_state.accounts_save_banner = msg
            st.rerun()
        else:
            st.error(f"🚨 {msg}")
