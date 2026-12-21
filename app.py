import streamlit as st

import config
from backend import i18n


def _build_personal_navigation():
    return {
        "": [
            st.Page("pages/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
        ],
        "Balance Sheet": [
            st.Page("pages/accounts.py", title="Cash & Accounts", icon=":material/account_balance:", url_path="accounts"),
            st.Page("pages/assets_and_loans.py", title="Assets & Investments", icon=":material/trending_up:", url_path="assets-loans"),
            st.Page("pages/liabilities.py", title="Liabilities", icon=":material/home:", url_path="liabilities"),
        ],
        "Transactions": [
            st.Page("pages/import_sync.py", title="Import & Sync", icon=":material/sync:", url_path="import"),
            st.Page("pages/rules_and_backfill.py", title="Rules & Backfill", icon=":material/sell:", url_path="rules-backfill"),
        ],
        "Tools": [
            st.Page("pages/sql_explorer.py", title="SQL Explorer", icon=":material/database:", url_path="sql-explorer"),
        ],
    }


def _build_family_navigation():
    from backend.services import settings_service

    hh = settings_service.get_household_settings()
    has_any_asset = any(
        bool(hh.get(k, False))
        for k in ("module_property", "module_loans", "module_pension", "module_stocks")
    )
    has_mortgage = bool(hh.get("module_mortgage", False))

    balance_pages = [
        st.Page("pages/accounts.py", title=i18n.t("nav.accounts"), icon=":material/account_balance:", url_path="accounts"),
    ]
    if has_any_asset:
        balance_pages.append(
            st.Page("pages/assets_and_loans.py", title=i18n.t("nav.assets"), icon=":material/trending_up:", url_path="assets-loans")
        )
    if has_mortgage:
        balance_pages.append(
            st.Page("pages/liabilities.py", title=i18n.t("nav.liabilities"), icon=":material/home:", url_path="liabilities")
        )

    return {
        "": [
            st.Page("pages/dashboard.py", title=i18n.t("nav.dashboard"), icon=":material/dashboard:", default=True),
        ],
        i18n.t("nav.section.balance_sheet"): balance_pages,
        i18n.t("nav.section.transactions"): [
            st.Page("pages/import_sync.py", title=i18n.t("nav.import"), icon=":material/sync:", url_path="import"),
            st.Page("pages/rules_and_backfill.py", title=i18n.t("nav.rules"), icon=":material/sell:", url_path="rules-backfill"),
        ],
        i18n.t("nav.section.tools"): [
            st.Page("pages/settings.py", title=i18n.t("nav.settings"), icon=":material/settings:", url_path="settings"),
        ],
    }


if config.is_family_mode():
    # Phase 4 hooks Google OAuth & Google Drive session gate right here before rendering pages
    try:
        from backend.infrastructure import google_auth
        if not google_auth.ensure_authenticated_family_session():
            st.stop()
    except ImportError:
        pass
    nav_pages = _build_family_navigation()
else:
    nav_pages = _build_personal_navigation()

pg = st.navigation(nav_pages)
pg.run()
