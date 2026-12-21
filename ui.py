import base64
from functools import lru_cache
import html
import os
import streamlit as st
import config
from datetime import datetime
import pandas as pd

def clear_session_state_data():
    """Clears transactions from session state."""
    if 'uncategorized_df' in st.session_state:
        del st.session_state.uncategorized_df
    if 'reimbursements_df' in st.session_state:
        del st.session_state.reimbursements_df
    if 'api_sync_result' in st.session_state:
        del st.session_state.api_sync_result
    # Optional: Clear the success/error message too
    if 'status_message' in st.session_state:
        st.session_state.status_message = None

def pick_account(account_map, picker_message, key, on_change=None, stop_if_empty=True):
    """
    Helper function to pick account from dropdown.
    Args:
        picker_message (str): Label for the dropdown.
        key (str): Unique ID for this widget (required when using multiple pickers).
        on_change (callable): Function to run ONLY when the selection changes.
        stop_if_empty (bool): Whether to call st.stop() if no account is selected yet.
    """
    PLACEHOLDER_ID = "-- Select an account --"
    account_options = [PLACEHOLDER_ID] + list(account_map.keys())    

    # 3. Define the formatter (Converts ID -> Readable Name)
    def format_func(option_id):
        if option_id == PLACEHOLDER_ID:
            return "-- Select an account --"
        return account_map.get(option_id, option_id)

    # We pass the on_change function directly to Streamlit
    account = st.selectbox(
        picker_message, 
        options=account_options,
        format_func=format_func, 
        key=key, 
        on_change=on_change
    )

    # Prevent continuing unless user has selected a real account
    if account == "-- Select an account --":
        st.warning("⚠️ Please select an account to continue.")
        if stop_if_empty:
            st.stop()
        return None

    return account

def display_status_message():
    """Displays a persistent status message from session state."""
    if 'status_message' in st.session_state and st.session_state.status_message:
        # Check if it was an error or success to choose the color
        if st.session_state.status_message.startswith("🎉"):
            st.success(st.session_state.status_message)
        else:
            st.error(st.session_state.status_message)

        # Clear the message so it doesn't show up again on the next action
        st.session_state.status_message = None

@lru_cache(maxsize=4)
def _load_image_data_uri(path: str) -> str:
    """Returns a cached base64 PNG data URI for crisp inline brand rendering."""
    if not path or not os.path.exists(path):
        return ""
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def get_page_icon() -> str | None:
    """Returns the Finoob favicon path if present."""
    return config.APP_ICON_PATH if os.path.exists(config.APP_ICON_PATH) else None


def render_sidebar_logo() -> None:
    """Renders the Finoob horizontal logo in the sidebar header and icon when collapsed."""
    if os.path.exists(config.APP_LOGO_PATH) and os.path.exists(config.APP_ICON_PATH):
        try:
            st.logo(config.APP_LOGO_PATH, icon_image=config.APP_ICON_PATH, size="large")
        except TypeError:
            st.logo(config.APP_LOGO_PATH, icon_image=config.APP_ICON_PATH)
    elif os.path.exists(config.APP_ICON_PATH):
        try:
            st.logo(config.APP_ICON_PATH, size="medium")
        except TypeError:
            st.logo(config.APP_ICON_PATH)


def render_brand_header(
    title: str = "Finoob",
    badge_text: str | None = None,
    badge_bg: str | None = None,
    badge_fg: str | None = None,
) -> None:
    """Renders the Finoob rounded brand icon inline next to the page heading (works in light & dark mode)."""
    icon_uri = _load_image_data_uri(config.APP_ICON_PATH)
    safe_title = html.escape(str(title))
    icon_html = (
        f'<img src="{icon_uri}" alt="Finoob" '
        f'style="width:38px;height:38px;border-radius:9px;flex-shrink:0;box-shadow:0 1px 4px rgba(0,0,0,0.18);" />'
        if icon_uri
        else ""
    )
    badge_html = ""
    if badge_text:
        bg = badge_bg or "rgba(22, 184, 130, 0.16)"
        fg = badge_fg or "#16B882"
        badge_html = (
            f'<span style="font-size:0.78rem;font-weight:600;padding:3px 10px;'
            f'border-radius:999px;background:{bg};color:{fg};'
            f'border:1px solid {fg}44;letter-spacing:0.02em;">{html.escape(badge_text)}</span>'
        )
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:12px;margin:0 0 0.6rem 0;">'
        f'{icon_html}'
        f'<span style="font-size:2.1rem;font-weight:700;line-height:1.15;letter-spacing:-0.02em;">{safe_title}</span>'
        f'{badge_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


BRAND_COLORS = {
    "navy": "#1F2A3C",
    "emerald": "#16B882",
    "amber": "#F6A412",
    "slate_blue": "#3B82F6",
    "indigo": "#6366F1",
    "coral": "#EF4444",
    "muted": "#64748B",
    "grid": "#E2E8F0",
}

BRAND_CHART_PALETTE = [
    "#16B882",  # Finoob Emerald
    "#1F2A3C",  # Finoob Navy
    "#F6A412",  # Finoob Amber
    "#3B82F6",  # Slate Blue
    "#6366F1",  # Indigo
    "#06B6D4",  # Cyan
    "#EC4899",  # Rose
    "#64748B",  # Muted Slate
]


def apply_brand_vega_config(spec: dict) -> dict:
    """Applies cohesive Finoob Vega-Lite typography, subtle dashed gridlines, and clean axes."""
    cfg = dict(spec.get("config") or {})
    cfg.setdefault("font", "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif")
    cfg.setdefault("background", "transparent")
    cfg.setdefault("view", {"stroke": "transparent"})
    cfg.setdefault(
        "axis",
        {
            "domain": False,
            "tickColor": "transparent",
            "gridColor": "rgba(100, 116, 139, 0.16)",
            "gridDash": [3, 3],
            "labelColor": "#64748B",
            "titleColor": "#475569",
            "labelFontSize": 11,
            "titleFontSize": 11,
            "titleFontWeight": 600,
            "labelPadding": 6,
            "titlePadding": 10,
        },
    )
    cfg.setdefault(
        "axisX",
        {
            "grid": False,
        },
    )
    cfg.setdefault(
        "legend",
        {
            "labelColor": "#475569",
            "titleColor": "#1F2A3C",
            "labelFontSize": 11,
            "symbolType": "circle",
            "symbolSize": 70,
        },
    )
    out = dict(spec)
    out["config"] = cfg
    return out


def render_vega_chart(data_or_spec=None, spec=None, use_container_width=True, **kwargs):
    """Renders a Vega-Lite chart with unified Finoob typography, gridlines, and axis polish."""
    if spec is None and isinstance(data_or_spec, dict):
        return st.vega_lite_chart(
            spec=apply_brand_vega_config(data_or_spec),
            use_container_width=use_container_width,
            **kwargs,
        )
    return st.vega_lite_chart(
        data_or_spec,
        apply_brand_vega_config(spec) if isinstance(spec, dict) else spec,
        use_container_width=use_container_width,
        **kwargs,
    )


def inject_brand_css() -> None:
    """Injects lightweight Finoob design-system CSS (cards, KPI styling, spacing, tabular numerals)."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        }

        /* Tighter, modern main canvas padding */
        .block-container {
            padding-top: 1.5rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1440px;
        }

        /* Crisp sidebar separation */
        section[data-testid="stSidebar"] {
            border-right: 1px solid rgba(31, 42, 60, 0.08);
        }
        section[data-testid="stSidebar"] [data-testid="stSidebarNav"] {
            padding-top: 0.25rem;
        }
        section[data-testid="stSidebar"] [data-testid="stSidebarNavSeparator"] {
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #64748B;
            margin-top: 0.5rem;
        }

        /* KPI Metric Cards */
        [data-testid="stMetric"] {
            background: var(--secondary-background-color);
            border: 1px solid rgba(31, 42, 60, 0.09);
            border-radius: 12px;
            padding: 0.85rem 1.05rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            transition: border-color 0.16s ease, box-shadow 0.16s ease;
        }
        [data-testid="stMetric"]:hover {
            border-color: rgba(22, 184, 130, 0.45);
            box-shadow: 0 3px 10px rgba(15, 23, 42, 0.06);
        }
        [data-testid="stMetricLabel"] {
            font-size: 0.78rem !important;
            font-weight: 600 !important;
            color: #64748B !important;
            letter-spacing: 0.01em;
        }
        [data-testid="stMetricValue"] {
            font-size: 1.55rem !important;
            font-weight: 700 !important;
            font-variant-numeric: tabular-nums;
            letter-spacing: -0.02em;
        }
        [data-testid="stMetricDelta"] {
            font-size: 0.78rem !important;
            font-weight: 500 !important;
            font-variant-numeric: tabular-nums;
        }

        /* Elevated bordered containers (cards) */
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--secondary-background-color);
            border: 1px solid rgba(31, 42, 60, 0.09) !important;
            border-radius: 14px !important;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
        }

        /* Cleaner Tab Strip */
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.35rem;
            border-bottom: 1px solid rgba(31, 42, 60, 0.1);
            padding-bottom: 0.1rem;
        }
        .stTabs [data-baseweb="tab"] {
            font-weight: 500;
            font-size: 0.9rem;
            padding: 0.45rem 0.85rem;
            border-radius: 8px 8px 0 0;
        }
        .stTabs [aria-selected="true"] {
            font-weight: 600 !important;
        }

        /* Buttons & Expanders */
        .stButton > button, .stDownloadButton > button {
            border-radius: 9px !important;
            font-weight: 500 !important;
            transition: all 0.15s ease;
        }
        [data-testid="stExpander"] {
            background: var(--secondary-background-color);
            border: 1px solid rgba(31, 42, 60, 0.09) !important;
            border-radius: 12px !important;
        }
        [data-testid="stDataFrame"] {
            font-variant-numeric: tabular-nums;
        }

        /* Subtler dividers when still used */
        hr {
            margin: 1.1rem 0 !important;
            border-color: rgba(31, 42, 60, 0.08) !important;
        }

        /* Typography polish */
        h1 {
            font-size: 1.75rem !important;
            font-weight: 700 !important;
            letter-spacing: -0.025em !important;
            margin-bottom: 0.25rem !important;
        }
        h2, h3 {
            font-weight: 650 !important;
            letter-spacing: -0.015em !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str | None = None) -> None:
    """
    Renders a single, compact, modern page header row.
    In personal mode, adds a subtle Dev/Prod pill aligned to the right so there's
    no redundant double H1 above the fold.
    """
    safe_title = html.escape(str(title))
    badge_html = ""
    if not config.is_family_mode():
        if config.ENV == "dev":
            badge_html = (
                '<span style="font-size:0.74rem;font-weight:600;padding:3px 10px;'
                'border-radius:999px;background:rgba(22,184,130,0.14);color:#0F8B62;'
                'border:1px solid rgba(22,184,130,0.35);letter-spacing:0.03em;text-transform:uppercase;">'
                'Dev Sandbox</span>'
            )
        else:
            badge_html = (
                '<span style="font-size:0.74rem;font-weight:600;padding:3px 10px;'
                'border-radius:999px;background:rgba(31,42,60,0.08);color:#475569;'
                'border:1px solid rgba(31,42,60,0.15);letter-spacing:0.03em;text-transform:uppercase;">'
                'Live</span>'
            )
    sub_html = (
        f'<div style="font-size:0.88rem;color:#64748B;margin-top:2px;">{html.escape(subtitle)}</div>'
        if subtitle
        else ""
    )
    st.markdown(
        f'<div style="display:flex;align-items:center;justify-content:space-between;'
        f'gap:12px;margin:0 0 0.85rem 0;">'
        f'<div>'
        f'<div style="font-size:1.65rem;font-weight:700;line-height:1.2;letter-spacing:-0.025em;">{safe_title}</div>'
        f'{sub_html}'
        f'</div>'
        f'<div>{badge_html}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def display_title(env):
    """Legacy wrapper kept for backwards compatibility; prefer `init_page(..., header_title=...)`."""
    if not config.is_family_mode() and env == "dev":
        st.markdown(
            '<div style="display:flex;justify-content:flex-end;margin:-0.35rem 0 0.25rem 0;">'
            '<span style="font-size:0.72rem;font-weight:600;padding:2px 9px;border-radius:999px;'
            'background:rgba(22,184,130,0.14);color:#0F8B62;border:1px solid rgba(22,184,130,0.35);'
            'letter-spacing:0.03em;text-transform:uppercase;">Dev Sandbox</span></div>',
            unsafe_allow_html=True,
        )

def get_categorization_editor_config(category_options):
    """Returns the column configuration for the categorization editor."""
    return {
        # Disable editing for identifier/data columns
        "transaction_number": st.column_config.NumberColumn("ID", disabled=True),
        "date": st.column_config.DateColumn("Date", format="YYYY-MM-DD", disabled=True),
        "description": st.column_config.TextColumn("Description", disabled=True),
        "debit": st.column_config.NumberColumn("Debit", format="euro", step=0.01, disabled=True),
        "credit": st.column_config.NumberColumn("Credit", format="euro", step=0.01, disabled=True),
        "account": st.column_config.TextColumn("Account", disabled=True, width="small"),
        "account_id": None,  # Hide account_id column
        
        # Enable editing for category and label
        "category": st.column_config.SelectboxColumn(
            "category",
            help="The category of the transaction",
            width="medium",
            options=category_options,
            required=False,
        ),
        "label": st.column_config.TextColumn(
            "label",
            help="The subcategory or label",
            required=False,
        ),       
    }

def get_import_editor_config(category_options, include_account_col=False):
    """
    Returns config for MODE 1: Import Transactions.
    Shows Date/Label/Category, plus inline rule columns (and Account if include_account_col=True).
    Hides balance column and auto-sizes Account, Date, Debit, and Credit to fit their max values.
    """
    cfg = {
        "bulk_select": st.column_config.CheckboxColumn(
            "☑️ Select",
            help="Tick one or more rows on the left to Bulk Categorize them or Link Reimbursement(s).",
            width="small",
            pinned=True,
        ),
        "date": st.column_config.DateColumn(
            "date",
            format="YYYY-MM-DD",
            width=None,
            pinned=True,
        ),
        "amount": st.column_config.NumberColumn(
            "amount",
            format="euro",
            step=0.01,
            disabled=True,
            width=None,
            pinned=True,
        ),
        "description": st.column_config.TextColumn(
            "description",
            width="large",
        ),
        "debit": None,
        "credit": None,
        "balance": None,
        "label": st.column_config.TextColumn(
            "label",
            help="The subcategory of the transaction",
            width="medium",
            required=True,
        ),
        "category": st.column_config.SelectboxColumn(
            "category",
            help="The category of the transaction",
            width="medium",
            options=category_options,
            required=True,
        ),
        "save_as_rule": st.column_config.CheckboxColumn(
            "➕ Rule",
            help="Tick to create a categorization rule for this row (pre-filled with its Description).",
            width="small",
        ),
        "link_reimb": None,
        "rule_keyword": None,
        "_row_id": None,
    }
    if include_account_col:
        cfg["account_id"] = None
        cfg["account"] = st.column_config.TextColumn("Account", disabled=True, width="small", pinned=True)
    return cfg


def style_credit_column(df):
    """
    Returns a pandas Styler that highlights positive 'amount' or 'credit' values (> 0) in green.
    Requires the styled column(s) to be non-editable (disabled=True) in st.data_editor.
    """
    if df is None or df.empty:
        return df

    target_cols = [c for c in ("amount", "credit") if c in df.columns]
    if not target_cols:
        return df

    if df.size > int(pd.options.styler.render.max_elements):
        pd.set_option("styler.render.max_elements", df.size + 1000)

    def _credit_css(val):
        try:
            if pd.notna(val) and float(val) > 0:
                return "color: #22c55e; font-weight: 600"
        except (ValueError, TypeError):
            pass
        return ""

    return df.style.map(_credit_css, subset=target_cols)


def init_page(page_title_suffix=None, header_title=None, subtitle=None):
    """
    Standard page initializer:
      1. Sets browser tab title, layout, and Finoob favicon
      2. Injects Finoob design-system CSS and renders the sidebar logo
      3. Renders streamlined Sidebar controls (Family Mode vs. Personal Mode)
      4. Renders a single crisp page header when `header_title` is provided
    """
    browser_title = "Finoob"
    if page_title_suffix:
        browser_title += f" · {page_title_suffix}"

    st.set_page_config(layout="wide", page_title=browser_title, page_icon=get_page_icon())
    inject_brand_css()
    render_sidebar_logo()

    # 1. Sync environment from session state
    current_env = config.sync_environment()

    # 2. Sidebar Controls (Family Mode vs. Personal Mode)
    if config.is_family_mode():
        from backend import i18n
        from backend.infrastructure import google_auth, storage_backend, user_context
        from backend.services import settings_service

        google_auth.flush_pending_cookie()
        hh_settings = settings_service.get_household_settings()
        ctx = user_context.get_current_context()
        with st.sidebar:
            st.divider()
            who = ctx.display_name or ctx.email or ""
            if who:
                st.caption(f"**{who}**")

            # Compact Drive sync status + 1-click sync icon button
            sync_info = storage_backend.get_sync_status()
            if sync_info.get("status") == "error":
                st.error(f"{i18n.t('sidebar.drive_error')}: {sync_info.get('error', '')}", icon=":material/cloud_off:")
            else:
                ts_lbl = sync_info.get("last_sync_utc") or ""
                st.caption(
                    f":material/cloud_done: {i18n.t('sidebar.drive_synced')}"
                    + (f" · `{ts_lbl}`" if ts_lbl else "")
                )

            # Quick Language segmented control (FR | EN)
            cur_lang = hh_settings.get("language", "en")
            lang_opts = ["fr", "en"]
            new_lang = st.segmented_control(
                i18n.t("sidebar.language"),
                options=lang_opts,
                default=cur_lang if cur_lang in lang_opts else "fr",
                format_func=lambda c: "FR" if c == "fr" else "EN",
                label_visibility="collapsed",
                key="sidebar_lang_seg",
            )
            if new_lang and new_lang != cur_lang:
                settings_service.save_household_settings({"language": new_lang})
                st.rerun()

            sb_c1, sb_c2 = st.columns(2)
            with sb_c1:
                if st.button(
                    "Sync",
                    icon=":material/sync:",
                    use_container_width=True,
                    help=i18n.t("sidebar.drive_sync_now"),
                    key="sidebar_drive_sync_btn",
                ):
                    with st.spinner(i18n.t("sidebar.drive_syncing")):
                        ok, msg = storage_backend.sync_after_write(reason="manual_drive_sync", background=False)
                    if ok:
                        st.toast(msg, icon=":material/cloud_done:")
                        st.rerun()
                    else:
                        st.error(msg)
            with sb_c2:
                if st.button(
                    i18n.t("sidebar.sign_out"),
                    icon=":material/logout:",
                    use_container_width=True,
                    key="sidebar_sign_out_btn",
                ):
                    st.session_state["finoob_trigger_logout"] = True
                    st.rerun()

        if header_title:
            render_page_header(header_title, subtitle=subtitle)
        google_auth.render_conflict_banner_if_needed()
        return

    with st.sidebar:
        st.divider()
        env_options = ["dev", "prod"]
        env_labels = {"dev": "Dev", "prod": "Production"}
        selected_env = st.segmented_control(
            "Environment",
            options=env_options,
            default=current_env if current_env in env_options else "prod",
            format_func=lambda e: env_labels.get(e, e),
            help="Switch between the isolated `finoob_dev.duckdb` sandbox and live `finoob.duckdb` database.",
            key="sidebar_env_seg",
        ) or current_env
        if selected_env != current_env:
            config.set_environment(selected_env)
            st.cache_data.clear()
            for k in (
                "dashboard_analytics_bundle",
                "uncategorized_df",
                "reimbursements_df",
                "api_sync_result",
                "status_message",
            ):
                st.session_state.pop(k, None)
            st.toast(f"Switched to {env_labels[selected_env]}", icon=":material/swap_horiz:")
            st.rerun()

        if config.ENV == "dev":
            if st.button(
                "Reset Dev from Prod",
                icon=":material/refresh:",
                use_container_width=True,
                help="Copies `finoob.duckdb` into `finoob_dev.duckdb` in ~2 ms so your sandbox matches production.",
            ):
                from backend.infrastructure import db_client
                ok, msg = db_client.sync_dev_sandbox_from_prod()
                st.cache_data.clear()
                st.session_state.pop("dashboard_analytics_bundle", None)
                if ok:
                    st.toast(msg, icon=":material/check_circle:")
                    st.rerun()
                else:
                    st.sidebar.error(f"Failed to sync dev sandbox: {msg}")

        from backend.infrastructure import db_client
        sync_info = db_client.get_cloud_sync_status(env=config.ENV)
        env_upper = config.ENV.upper()
        bq_target_desc = "`finoob.dev.*`" if config.ENV == "dev" else "`finoob.<schema>.*`"
        gcs_target_desc = "`finoob_dev_latest.duckdb`" if config.ENV == "dev" else "`finoob_latest.duckdb`"

        with st.expander(f"{env_upper} Cloud Backup", icon=":material/cloud_upload:", expanded=False):
            raw_reason = str(sync_info.get("reason", "auto"))
            friendly_reasons = {
                "insert_transactions": "New transactions saved",
                "update_transactions": "Transactions updated",
                "rewind_dev_transactions": "Rewound dev transactions",
                "reset_dev_from_prod": "Reset dev from prod",
                "link_reimbursement": "Reimbursement linked",
                "save_dim_accounts": "Accounts updated",
                "link_open_banking": "Open Banking linked",
                "save_dim_categories": "Categories/rules updated",
                "save_dim_loans": "Loans updated",
                "save_dim_property_assets": "Property assets updated",
                "save_mortgage_updates": "Mortgage terms updated",
                "refresh_net_worth": "Net worth refreshed",
                "save_stocks": "Stocks updated",
                "save_pension": "Pension updated",
                "sync_stocks_gsheet": "Stocks synced from GSheet",
                "sync_pension_gsheet": "Pension synced from GSheet",
                "manual_prod": "Manual push",
                "manual_dev": "Manual push",
                "sql_explorer_write": "SQL Explorer write query",
            }
            base_key = raw_reason.split(" (")[0]
            suffix = f" ({raw_reason.split(' (', 1)[1]}" if " (" in raw_reason else ""
            friendly_trigger = f"{friendly_reasons.get(base_key, base_key)}{suffix}"

            if sync_info.get("status") == "ok":
                if base_key == "restored_from_gcs":
                    st.caption(
                        f"✅ **Initialized from GCS:** {sync_info.get('last_backup_utc', 'N/A')}\n\n"
                        f"Direction: **Local {env_upper} DB → {gcs_target_desc} & {bq_target_desc}**"
                    )
                else:
                    st.caption(
                        f"✅ **Last Pushed ({env_upper}):** {sync_info.get('last_backup_utc', 'N/A')}\n\n"
                        f"Target: {gcs_target_desc} + {bq_target_desc}\n\n"
                        f"Event: `{friendly_trigger}`"
                    )
            elif sync_info.get("status") == "error":
                st.caption(f"⚠️ **Last Push Error ({env_upper}):** {sync_info.get('error')}")
            else:
                st.caption(
                    f"Automatically pushes local **{env_upper}** DuckDB changes to {gcs_target_desc} & {bq_target_desc} on every save."
                )

            if st.button(
                f"⬆️ Push {env_upper} DB to GCS & BQ Now",
                use_container_width=True,
                help=f"Uploads local {env_upper} DuckDB file to {gcs_target_desc} in GCS and mirrors all 7 tables to {bq_target_desc} in BigQuery.",
            ):
                with st.spinner(f"Pushing local {env_upper} DB to GCS & BigQuery..."):
                    ok, msg = db_client.backup_prod_db_to_gcs(
                        reason=f"manual_{config.ENV}",
                        background=False,
                        env=config.ENV,
                    )
                if ok:
                    st.toast(f"☁️ {msg}", icon="✅")
                    st.rerun()
                else:
                    st.error(msg)

    # 3. Visual Header
    if header_title:
        render_page_header(header_title, subtitle=subtitle)
    else:
        display_title(config.ENV)

def get_keywords_editor_config():
    """Returns the config for the Keywords Management editor."""
    return {
        "keyword": st.column_config.TextColumn(
            "Keyword in Bank Statement",
            help="Case-insensitive whole-word match by default. Use '*' at start/end for prefix/suffix/substring matching (e.g., 'DELIVERO*' or '*SPAR*').",
            required=True
        ),
        "label": st.column_config.TextColumn(
            "Clean Label",
            help="What it should be renamed to (e.g., 'Netflix Subscription')",
            required=True
        ),
        "min_amount": st.column_config.NumberColumn(
            "Min Amount (€)",
            help="Optional minimum transaction amount. Set equal to Max Amount for an exact amount match.",
            min_value=0.0,
            step=0.01,
            format="euro",
            required=False
        ),
        "max_amount": st.column_config.NumberColumn(
            "Max Amount (€)",
            help="Optional maximum transaction amount. Set equal to Min Amount for an exact amount match.",
            min_value=0.0,
            step=0.01,
            format="euro",
            required=False
        ),
    }

def get_accounts_table_config():
    """
    Returns the column configuration for the accounts table.
    """
    return {
        "account_name": st.column_config.TextColumn("Account Name", width="medium"),
        "owner": st.column_config.TextColumn("Owner", width="small"),
        "bank": st.column_config.TextColumn("Bank", width="small"),
        "account_type": st.column_config.TextColumn("Type", width="small"),
        "balance": st.column_config.NumberColumn(
            "Balance",
            width="small"
        ),
        "last_updated": st.column_config.TextColumn("Latest Tx Date", width="medium"),
        "open_banking_status": st.column_config.TextColumn("Open Banking", width="small"),
        "consent_expiry": st.column_config.TextColumn("Link Refresh Needed", width="medium"),
        "account_id": None  # Hide ID
    }

def render_net_worth(amount):
    """Renders the top-level metric card."""
    col1, _ = st.columns([1, 3])
    col1.metric("Total Net Worth", f"€{amount:,.2f}")
    st.divider()

def render_update_balance_form(accounts_df):
    """
    Renders the form to update a balance.
    Returns (clicked, selected_id, new_balance)
    """
    with st.expander("📝 Quick Update Balance"):
        # Helper: Create dictionary for mapping Name -> ID
        # (We use account ID for logic, but Name for display)
        name_map = dict(zip(accounts_df['account_id'], accounts_df['account_name']))
        
        c1, c2 = st.columns([2, 1])
        
        # Select Account (Returns ID)
        selected_id = c1.selectbox(
            "Select Account", 
            options=accounts_df['account_id'], 
            format_func=lambda x: name_map.get(x, x)
        )
        
        # Get current balance for the selected account to pre-fill input
        current_val = accounts_df.loc[accounts_df['account_id'] == selected_id, 'balance'].values[0]
        
        new_val = c2.number_input("New Balance", value=float(current_val))
        
        if st.button("Update Balance", type="primary"):
            return True, selected_id, new_val
            
    return False, None, None

def format_date_with_days_ago(val):
    """
    Converts a timestamp to 'YYYY-MM-DD (X days ago)'.
    """
    if pd.isna(val) or val == "":
        return ""
    
    # Ensure it's a datetime object (in case it's a string)
    if isinstance(val, str):
        try:
            val = pd.to_datetime(val)
        except:
            return val

    # Calculate days ago
    days_ago = (datetime.now().date() - val.date()).days
    
    # Handle singular/plural and "today"
    if days_ago == 0:
        day_str = "today"
    elif days_ago == 1:
        day_str = "1 day ago"
    else:
        day_str = f"{days_ago} days ago"

    return f"{val.strftime('%Y-%m-%d')} ({day_str})"

def format_accounts_table(df):
    """
    Applies Pandas Styler formatting (e.g., commas for thousands).
    Returns a Styler object.
    """
    # Check if df is empty to prevent errors, though style handles it well usually
    if df.empty:
        return df
        
    df = df.copy()

    df["last_updated"] = df["last_updated"].apply(format_date_with_days_ago)

    # Apply the numeric formatting to the balance column
    return df.style.format({
        "balance": "€{:,.2f}"
    })

def get_mortgage_editor_config():
    """Returns the column configuration for the mortgage editor."""
    return {
        "mortgage_name": st.column_config.TextColumn("Mortgage Name", required=True),
        "start_date": st.column_config.DateColumn("Start Date", required=True),
        "end_date": st.column_config.DateColumn("End Date"),
        "start_balance": st.column_config.NumberColumn("Initial Start Balance", format="euro", step=0.01, required=True),
        "interest_rate_pct": st.column_config.NumberColumn("Initial Interest Rate %", format="%.2f", required=True),
        "monthly_payment": st.column_config.NumberColumn("Initial Monthly Payment", format="euro", step=0.01, required=True),
        "drawdown_date": st.column_config.DateColumn("Drawdown Date", required=True),
        "events": None,
    }

def render_mortgage_schedule(schedule_df):
    """Renders the mortgage amortization schedule chart and data."""
    if schedule_df.empty:
        st.info("No schedule data available. Please ensure mortgage terms are saved.")
        return

    # Ensure month is datetime for proper plotting
    # We work on a copy to avoid mutating the original dataframe if it's used elsewhere
    df = schedule_df.copy()
    df["month"] = pd.to_datetime(df["month"])
    
    tab1, tab2 = st.tabs(["📈 Balance Chart", "📋 Monthly Schedule Data"])
    
    with tab1:
        st.line_chart(df, x="month", y="balance")
        
    with tab2:
        # Format currency columns with commas and Euro sign
        currency_cols = [
            "balance", "monthly_total_paid", "monthly_principal", 
            "monthly_interest", "cumulative_principal", "cumulative_interest"
        ]
        format_dict = {col: "€{:,.2f}" for col in currency_cols if col in df.columns}

        st.dataframe(
            df.style.format(format_dict),
            use_container_width=True,
            hide_index=True,
            column_config={
                "month": st.column_config.DateColumn("Month", format="YYYY-MM")
            }
        )

def get_simulation_events_config():
    """Returns the column configuration for the simulation events editor."""
    return {
        "date": st.column_config.DateColumn("Date", required=True),
        "event_type": st.column_config.SelectboxColumn(
            "Event Type",
            options=["Lump Sum Payment", "New Monthly Payment", "New Interest Rate"],
            required=True,
            width="medium"
        ),
        "value": st.column_config.NumberColumn("Amount / Rate", required=True, format="%.2f")
    }

def render_simulation_metrics(metrics):
    """Renders the summary KPIs for the mortgage simulation."""
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Interest Payable", f"€{metrics['total_interest']:,.2f}")
    k2.metric("Interest Saved vs. Baseline", f"€{metrics['interest_saved']:,.2f}", delta=f"{metrics['interest_saved']:,.2f} €", delta_color="normal")
    k3.metric("Total Duration", f"{metrics['years_duration']:.1f} Years")
    k4.metric("Projected Payoff Date", metrics['payoff_date'].strftime("%Y-%m-%d"))

def render_simulation_snapshot(snapshot):
    """Renders the snapshot metrics for the mortgage simulation."""
    if snapshot:
        st.divider()
        st.caption(f"Snapshot as of {snapshot['date'].date()}")
        m1, m2, m3 = st.columns(3)
        m1.metric("Interest Paid", f"€{snapshot['cumulative_interest']:,.2f}")
        m2.metric("Principal Paid", f"€{snapshot['cumulative_principal']:,.2f}")
        m3.metric("Monthly Overpayment", f"€{snapshot['monthly_overpayment']:,.2f}")

def render_simulation_inputs(defaults, include_extra_payment=False):
    """Renders the input form for the mortgage simulator."""
    if include_extra_payment:
        c1, c2, c3, c4, c5 = st.columns(5)
        sim_balance = c1.number_input("Start Balance (€)", value=defaults["balance"], step=1000.0, format="%.2f", key="sim_input_balance")
        sim_rate = c2.number_input("Interest Rate (%)", value=defaults["rate"], step=0.1, format="%.2f", key="sim_input_rate")
        sim_payment = c3.number_input("Monthly Payment (€)", value=defaults["payment"], step=50.0, format="%.2f", key="sim_input_payment")
        sim_extra = c4.number_input("Recurring Extra / Mo (€)", value=0.0, min_value=0.0, step=50.0, format="%.2f", key="sim_input_extra")
        sim_start_date = c5.date_input("Start Date", value=defaults["start_date"], key="sim_input_start_date")
        return sim_balance, sim_rate, sim_payment, sim_extra, sim_start_date

    c1, c2, c3, c4 = st.columns(4)
    sim_balance = c1.number_input("Start Balance (€)", value=defaults["balance"], step=1000.0, format="%.2f")
    sim_rate = c2.number_input("Interest Rate (%)", value=defaults["rate"], step=0.1, format="%.2f")
    sim_payment = c3.number_input("Monthly Payment (€)", value=defaults["payment"], step=50.0, format="%.2f")
    sim_start_date = c4.date_input("Start Date", value=defaults["start_date"])
    
    return sim_balance, sim_rate, sim_payment, sim_start_date

def render_stock_metrics(metrics):
    """Renders 4 crisp headline KPI cards for the Stocks tab (Vested, Unrealized Gain/XIRR, After-CGT, Unvested/Next Vest)."""
    m1, m2, m3, m4 = st.columns(4)
    net_shares = float(metrics.get("net_shares_held", 0.0) or 0.0)
    unvested_gsus = float(metrics.get("unvested_gsus", 0.0) or 0.0)
    auto_cnt = int(metrics.get("auto_vested_count", 0) or 0)
    cur_val = float(metrics.get("current_vested_val", 0.0) or 0.0)
    cost_basis = float(metrics.get("cost_basis_eur", 0.0) or 0.0)
    avg_cost = float(metrics.get("avg_cost_basis_eur", 0.0) or 0.0)
    unreal_gain = float(metrics.get("unrealized_gain_eur", 0.0) or 0.0)
    unreal_pct = float(metrics.get("unrealized_gain_pct", 0.0) or 0.0)
    xirr = metrics.get("xirr_pct")
    est_cgt = float(metrics.get("est_cgt_eur", 0.0) or 0.0)
    after_cgt = float(metrics.get("after_cgt_value_eur", cur_val) or cur_val)
    future_val = float(metrics.get("future_val", 0.0) or 0.0)
    eff_tax = float(metrics.get("effective_tax_rate_pct", 0.0) or 0.0)
    tot_tax_withheld = float(metrics.get("total_tax_withheld_eur", 0.0) or 0.0)

    vested_help = f"{net_shares:,.3f} net shares held"
    if cost_basis > 0:
        vested_help += f" · Vest cost basis: €{cost_basis:,.0f} (avg €{avg_cost:,.2f}/sh)"
    if auto_cnt > 0:
        vested_help += f" · Includes {auto_cnt} auto-vested row(s) pending broker CSV"

    m1.metric(
        "Net Vested Value",
        f"€{cur_val:,.0f}",
        delta=f"{net_shares:,.2f} shares held" if net_shares > 0 else None,
        delta_color="off",
        help=vested_help,
    )

    xirr_part = f" · XIRR {xirr:.1f}%/yr" if xirr is not None else ""
    m2.metric(
        "Unrealized Gain",
        f"{unreal_gain:+,.0f} €",
        delta=f"{unreal_pct:+.1f}%{xirr_part}" if cost_basis > 0 else None,
        delta_color="normal",
        help=f"Mark-to-Market value minus FIFO vest cost basis (€{cost_basis:,.0f}). Cumulative vest tax withheld: €{tot_tax_withheld:,.0f} ({eff_tax:.1f}% avg rate).",
    )

    m3.metric(
        "After-CGT Value (Est.)",
        f"€{after_cgt:,.0f}",
        delta=f"{config.CGT_RATE_PCT:g}% CGT: -€{est_cgt:,.0f}" if est_cgt > 0 else "No CGT due",
        delta_color="off",
        help=f"Estimated net EUR cash if all vested shares were sold today ({config.CGT_RATE_PCT:g}% CGT rate after €{config.CGT_ANNUAL_EXEMPTION_EUR:,.0f} annual exemption).",
    )

    next_msg = metrics.get("next_vest_msg", "N/A")
    unv_help = (
        f"Remaining: {unvested_gsus:,.1f} unvested units (est. €{future_val:,.0f} after-tax; total potential: €{cur_val + future_val:,.0f}). "
        f"Next vest: {metrics.get('next_vest_help') or next_msg}."
    )
    m4.metric(
        "Unvested Runway",
        f"€{future_val:,.0f}",
        delta=f"Next: {next_msg}",
        delta_color="off",
        help=unv_help,
    )


def render_stock_price_card(stock_info, avg_cost_eur=None):
    """Renders live price metrics alongside a Vega-Lite price history chart overlaid with Avg Cost Basis (€)."""
    price = stock_info.get("price", 0)
    prev_close = stock_info.get("previous_close", 0)
    currency_symbol = "$" if stock_info.get("currency") == "USD" else "€"
    price_eur = stock_info.get("price_eur")
    usd_eur = stock_info.get("usd_eur")
    name = stock_info.get("name", "")
    history_df = stock_info.get("history")

    delta_str = "N/A"
    if price and prev_close and price > 0 and prev_close > 0:
        delta = price - prev_close
        delta_pct = (delta / prev_close) * 100
        delta_str = f"{delta:+.2f} ({delta_pct:+.2f}%)"

    st.markdown(f"#### 📡 Live Market Data — {name}")

    col1, col2 = st.columns([1, 2.2])

    with col1:
        st.metric("Current Price", f"{currency_symbol}{price:,.2f}", delta=delta_str)
        if price_eur is not None and usd_eur is not None:
            st.caption(f"EUR Equivalent: **€{price_eur:,.2f}** (USD/EUR `{usd_eur:.4f}`)")
        if avg_cost_eur and float(avg_cost_eur) > 0 and price_eur:
            cushion = ((float(price_eur) / float(avg_cost_eur)) - 1.0) * 100.0
            st.caption(f"Avg Cost Basis: **€{float(avg_cost_eur):,.2f}** (`{cushion:+.1f}%` vs spot)")
        day_low = stock_info.get("day_low")
        day_high = stock_info.get("day_high")
        if day_low and day_high:
            st.caption(f"Day Range: {currency_symbol}{day_low:,.2f} – {currency_symbol}{day_high:,.2f}")

    with col2:
        if history_df is not None and not history_df.empty:
            min_date = history_df.index.min().date()
            max_date = history_df.index.max().date()
            default_start = max(min_date, max_date - pd.Timedelta(days=365))

            start_date, end_date = st.slider(
                "Zoom Price History",
                min_value=min_date,
                max_value=max_date,
                value=(default_start, max_date),
                format="YYYY-MM-DD",
                key="stock_price_zoom_slider",
            )

            filtered_df = history_df[(history_df.index.date >= start_date) & (history_df.index.date <= end_date)].copy()
            if not filtered_df.empty:
                fx_mult = float(usd_eur) if (usd_eur and float(usd_eur) > 0) else 1.0
                chart_rows = []
                for dt_idx, row in filtered_df.iterrows():
                    close_usd = float(row["Close"])
                    close_eur = round(close_usd * fx_mult, 2)
                    chart_rows.append(
                        {
                            "date": dt_idx.strftime("%Y-%m-%d"),
                            "price_eur": close_eur,
                            "price_usd": round(close_usd, 2),
                        }
                    )
                layers = [
                    {
                        "data": {"values": chart_rows},
                        "mark": {"type": "area", "line": {"color": "#12b5cb", "strokeWidth": 2}, "color": {"gradient": "linear", "stops": [{"offset": 0, "color": "rgba(18, 181, 203, 0.25)"}, {"offset": 1, "color": "rgba(18, 181, 203, 0.02)"}], "x1": 1, "y1": 0, "x2": 1, "y2": 1}},
                        "encoding": {
                            "x": {"field": "date", "type": "temporal", "title": None},
                            "y": {
                                "field": "price_eur",
                                "type": "quantitative",
                                "title": "Price (€)" if usd_eur else "Price",
                                "scale": {"zero": False},
                            },
                            "tooltip": [
                                {"field": "date", "type": "temporal", "title": "Date", "format": "%Y-%m-%d"},
                                {"field": "price_eur", "type": "quantitative", "title": "Close (€)", "format": ",.2f"},
                                {"field": "price_usd", "type": "quantitative", "title": "Close ($)", "format": ",.2f"},
                            ],
                        },
                    }
                ]
                if avg_cost_eur and float(avg_cost_eur) > 0 and usd_eur:
                    layers.append(
                        {
                            "data": {"values": [{"avg_cost": round(float(avg_cost_eur), 2)}]},
                            "mark": {"type": "rule", "color": "#f59e0b", "strokeDash": [5, 4], "strokeWidth": 1.8},
                            "encoding": {
                                "y": {"field": "avg_cost", "type": "quantitative"},
                                "tooltip": [{"field": "avg_cost", "type": "quantitative", "title": "Avg Cost Basis (€)", "format": ",.2f"}],
                            },
                        }
                    )
                render_vega_chart(
                    spec={"height": 220, "view": {"stroke": "transparent"}, "layer": layers},
                    use_container_width=True,
                )
        else:
            st.caption("Historical chart data not available.")


def render_stock_attribution_chart(monthly_attribution_df: pd.DataFrame):
    """
    Renders a stacked bar chart separating Vest Cost Basis (€) and Unrealized Gain (€)
    over time, overlaid with the Mark-to-Market Value (€) line.
    """
    if monthly_attribution_df is None or monthly_attribution_df.empty:
        st.info("No monthly stock valuation history available.")
        return

    work = monthly_attribution_df.copy().sort_values("month_dt", ascending=True).reset_index(drop=True)
    work["month_label"] = pd.to_datetime(work["month_str"] + "-01").dt.strftime("%b %Y")
    work["month_sort"] = work["month_str"].str.replace("-", "").astype(int)

    rows = []
    for _, r in work.iterrows():
        cb = float(r.get("cost_basis_eur", 0.0) or 0.0)
        mv = float(r.get("market_value_eur", 0.0) or 0.0)
        ug = float(r.get("unrealized_gain_eur", 0.0) or 0.0)
        sh = float(r.get("net_shares_held", 0.0) or 0.0)
        gp = float(r.get("goog_eur", 0.0) or 0.0)
        shared = {
            "month_sort": int(r["month_sort"]),
            "month_label": str(r["month_label"]),
            "market_value_eur": round(mv),
            "cost_basis_eur": round(cb),
            "unrealized_gain_eur": round(ug),
            "net_shares_held": round(sh, 2),
            "goog_eur": round(gp, 2),
        }
        rows.append({**shared, "series": "Vest Cost Basis", "stack_order": 1, "amount": round(max(0.0, cb))})
        rows.append({**shared, "series": "Unrealized Gain", "stack_order": 2, "amount": round(max(0.0, ug))})

    domain = ["Market Value", "Vest Cost Basis", "Unrealized Gain"]
    colors = ["#12b5cb", "#3b82f6", "#10b981"]
    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }
    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "market_value_eur", "type": "quantitative", "title": "Market Value (€)", "format": ",.0f"},
        {"field": "cost_basis_eur", "type": "quantitative", "title": "Cost Basis (€)", "format": ",.0f"},
        {"field": "unrealized_gain_eur", "type": "quantitative", "title": "Unrealized Gain (€)", "format": "+,.0f"},
        {"field": "net_shares_held", "type": "quantitative", "title": "Net Shares Held", "format": ",.2f"},
        {"field": "goog_eur", "type": "quantitative", "title": f"{config.STOCK_TICKER} Close (€)", "format": ",.2f"},
    ]

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": rows},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_enc,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 55},
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": rows},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'Market Value'", "as": "mv_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "color": "#12b5cb"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "market_value_eur", "type": "quantitative"},
                    "color": {
                        "field": "mv_series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_stock_runway_by_grant_chart(upcoming_runway_df: pd.DataFrame):
    """Renders a stacked quarterly bar chart of future scheduled after-tax vests color-coded by Grant ID."""
    if upcoming_runway_df is None or upcoming_runway_df.empty:
        st.info("No upcoming unvested units scheduled.")
        return

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "data": {"values": upcoming_runway_df.to_dict("records")},
        "mark": {"type": "bar", "cornerRadiusEnd": 2},
        "encoding": {
            "x": {
                "field": "quarter",
                "type": "nominal",
                "sort": {"field": "quarter_sort", "op": "min", "order": "ascending"},
                "title": None,
                "axis": {"labelAngle": -35, "labelOverlap": "greedy"},
            },
            "y": {
                "field": "est_after_tax_eur",
                "type": "quantitative",
                "stack": "zero",
                "title": "Est. After-Tax (€)",
                "axis": {"format": ",.0f", "minExtent": 55},
            },
            "color": {
                "field": "grant_id",
                "type": "nominal",
                "legend": {"orient": "top", "direction": "horizontal", "title": None},
            },
            "tooltip": [
                {"field": "quarter", "type": "nominal", "title": "Quarter"},
                {"field": "grant_id", "type": "nominal", "title": "Grant"},
                {"field": "gsus", "type": "quantitative", "title": "Units Vesting", "format": ",.2f"},
                {"field": "est_after_tax_eur", "type": "quantitative", "title": "Est. After-Tax (€)", "format": ",.0f"},
            ],
        },
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_stock_grants_and_annual_tables(grants_df: pd.DataFrame, annual_df: pd.DataFrame, schedule_df: pd.DataFrame | None = None):
    """Renders Grant-by-Grant Progress, Annual Equity & Tax Scorecard, and full Schedule tabs."""
    def _pos_neg_css(val):
        try:
            if pd.notna(val):
                fval = float(val)
                if fval > 0:
                    return "color: #22c55e; font-weight: 600"
                if fval < 0:
                    return "color: #ef4444; font-weight: 600"
        except Exception:
            pass
        return ""

    t_grants, t_annual, t_sched = st.tabs([
        "🏆 Grants Progress & Runoff",
        "📆 Annual Equity & Tax Scorecard",
        "📄 Full Vesting Schedule",
    ])

    with t_grants:
        if grants_df is None or grants_df.empty:
            st.info("No grant data available.")
        else:
            st.dataframe(
                grants_df,
                use_container_width=True,
                hide_index=True,
                column_order=[
                    "grant_id",
                    "award_date",
                    "status",
                    "vested_pct",
                    "net_shares_held",
                    "unvested_gsus",
                    "avg_vest_price_eur",
                    "current_value_eur",
                    "unrealized_gain_eur",
                    "gain_pct",
                    "unvested_value_eur",
                    "final_vest_date",
                ],
                column_config={
                    "grant_id": st.column_config.TextColumn("Grant", width="small"),
                    "award_date": st.column_config.TextColumn("Award Date", width="small"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "vested_pct": st.column_config.ProgressColumn("Vested", format="%.0f%%", min_value=0.0, max_value=100.0, width="small"),
                    "net_shares_held": st.column_config.NumberColumn("Held Shares", format="%.2f", width="small"),
                    "unvested_gsus": st.column_config.NumberColumn("Unvested Units", format="%.1f", width="small"),
                    "avg_vest_price_eur": st.column_config.NumberColumn("Avg Cost (€)", format="€%.2f", width="small"),
                    "current_value_eur": st.column_config.NumberColumn("Vested Value", format="euro", step=1, width="small"),
                    "unrealized_gain_eur": st.column_config.NumberColumn("Unrealized Gain", format="%+.0f €", width="small"),
                    "gain_pct": st.column_config.NumberColumn("Gain %", format="%+.1f%%", width="small"),
                    "unvested_value_eur": st.column_config.NumberColumn("Unvested Val", format="euro", step=1, width="small"),
                    "final_vest_date": st.column_config.TextColumn("Final Vest", width="small"),
                },
            )

    with t_annual:
        if annual_df is None or annual_df.empty:
            st.info("No annual vesting data available.")
        else:
            styled_ann = (
                annual_df.style.map(_pos_neg_css, subset=["gain_pct"])
                .format(
                    {
                        "gsus": lambda v: "—" if pd.isna(v) else f"{float(v):,.1f}",
                        "gross_vested_eur": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                        "tax_withheld_eur": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                        "eff_tax_pct": lambda v: "—" if pd.isna(v) else f"{float(v):.1f}%",
                        "net_shares": lambda v: "—" if pd.isna(v) else f"{float(v):,.2f}",
                        "vest_cost_basis_eur": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                        "current_value_eur": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                        "gain_pct": lambda v: "—" if pd.isna(v) else f"{float(v):+.1f}%",
                        "scheduled_after_tax_eur": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                    }
                )
            )
            st.dataframe(
                styled_ann,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "year": st.column_config.TextColumn("Year", width="small"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "gsus": st.column_config.NumberColumn("Total Units", width="small"),
                    "gross_vested_eur": st.column_config.NumberColumn("Gross Vested", width="small"),
                    "tax_withheld_eur": st.column_config.NumberColumn("Tax Withheld", width="small"),
                    "eff_tax_pct": st.column_config.NumberColumn("Eff. Tax %", width="small"),
                    "net_shares": st.column_config.NumberColumn("Net Shares", width="small"),
                    "vest_cost_basis_eur": st.column_config.NumberColumn("Vest Basis", width="small"),
                    "current_value_eur": st.column_config.NumberColumn("Current Value", width="small"),
                    "gain_pct": st.column_config.NumberColumn("Gain vs Vest", width="small"),
                    "scheduled_after_tax_eur": st.column_config.NumberColumn("Upcoming After-Tax", width="small"),
                },
            )

    with t_sched:
        if schedule_df is None or schedule_df.empty:
            st.info("No vesting schedule rows available.")
        else:
            display_cols = [
                c
                for c in [
                    "Date",
                    "Grant",
                    "Status",
                    "GSUs",
                    "Net_Shares",
                    "Total_Net_Shares",
                    "Total_Vested_after_tax",
                    "Vest_FMV_EUR",
                    "Purno",
                ]
                if c in schedule_df.columns
            ]
            view_df = schedule_df[display_cols].sort_values(["Date", "Grant"], ascending=[False, True]).copy()
            if "Date" in view_df.columns:
                view_df["Date"] = pd.to_datetime(view_df["Date"]).dt.date
            st.dataframe(
                view_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "GSUs": st.column_config.NumberColumn("Units", format="%.3f"),
                    "Net_Shares": st.column_config.NumberColumn("Net Shares", format="%.3f"),
                    "Total_Net_Shares": st.column_config.NumberColumn("Cum. Net Shares", format="%.3f"),
                    "Total_Vested_after_tax": st.column_config.NumberColumn("Cum. Net Value (€)", format="€%,.0f"),
                    "Vest_FMV_EUR": st.column_config.NumberColumn("Vest FMV (€)", format="€%,.2f"),
                },
            )


def render_stock_visualizations(df, monthly_history_df=None):
    """Backwards-compatible wrapper for legacy callers."""
    render_stock_grants_and_annual_tables(pd.DataFrame(), pd.DataFrame(), schedule_df=df)


def render_monthly_dashboard_kpis(kpis):
    """Renders top-level summary KPI cards for the selected period on the Dashboard page."""
    if not kpis:
        return

    c1, c2, c3, c4 = st.columns(4)

    nw_delta = None
    if kpis.get("latest_net_worth_mom") is not None:
        mom_val = round(kpis["latest_net_worth_mom"])
        mom_pct = kpis.get("latest_net_worth_mom_pct")
        if mom_pct is not None:
            nw_delta = f"{mom_val:+,.0f} € ({float(mom_pct):+.1f}%)"
        else:
            nw_delta = f"{mom_val:+,.0f} €"

    c1.metric(
        f"Latest Net Worth ({kpis.get('latest_net_worth_month', 'N/A')})",
        f"€{round(kpis.get('latest_net_worth', 0.0)):,.0f}",
        delta=nw_delta,
    )
    c2.metric(
        f"Avg Monthly Income ({kpis.get('months_count', 0)} mo)",
        f"€{round(kpis.get('avg_income', 0.0)):,.0f}",
    )
    c3.metric(
        f"Avg Monthly Expenses ({kpis.get('months_count', 0)} mo)",
        f"€{round(kpis.get('avg_expenses', 0.0)):,.0f}",
    )
    c4.metric(
        "Avg Monthly Profit",
        f"€{round(kpis.get('avg_profit', 0.0)):+,.0f}",
        delta=f"{round(kpis.get('weighted_savings_rate', 0.0)):.0f}% savings rate",
    )


def render_monthly_stats_table(df):
    """
    Renders the Monthly Financial Stats table with currency/percentage formatting
    and green/red color coding for positive/negative metrics.
    """
    if df is None or df.empty:
        st.info("No monthly financial data available for the selected filter.")
        return

    display_cols = [
        "month",
        "income",
        "expenses",
        "capital_outflows",
        "profit",
        "savings_rate",
        "net_worth",
        "net_worth_change_mom",
        "net_worth_growth_mom_pct",
    ]
    view_df = df[[c for c in display_cols if c in df.columns]].copy().reset_index(drop=True)

    if view_df.size > int(pd.options.styler.render.max_elements):
        pd.set_option("styler.render.max_elements", view_df.size + 1000)

    def _pos_neg_css(val):
        try:
            if pd.notna(val):
                fval = float(val)
                if fval > 0:
                    return "color: #22c55e; font-weight: 600"
                if fval < 0:
                    return "color: #ef4444; font-weight: 600"
        except (ValueError, TypeError):
            pass
        return ""

    styled = (
        view_df.style.map(
            _pos_neg_css,
            subset=["profit", "savings_rate", "net_worth_change_mom", "net_worth_growth_mom_pct"],
        )
        .format(
            {
                "income": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "expenses": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "capital_outflows": lambda v: "—" if pd.isna(v) or float(v) == 0 else f"€{round(float(v)):,.0f}",
                "profit": lambda v: "—" if pd.isna(v) else f"{round(float(v)):+,.0f} €",
                "savings_rate": lambda v: "—" if pd.isna(v) else f"{round(float(v)):.0f}%",
                "net_worth": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "net_worth_change_mom": lambda v: "—" if pd.isna(v) else f"{round(float(v)):+,.0f} €",
                "net_worth_growth_mom_pct": lambda v: "—" if pd.isna(v) else f"{float(v):+.1f}%",
            }
        )
    )

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        height=min(700, 38 * (len(view_df) + 1) + 12),
        column_config={
            "month": st.column_config.TextColumn("Month", width="small"),
            "income": st.column_config.NumberColumn("Income", width="small"),
            "expenses": st.column_config.NumberColumn("Spend (Selected Mode)", width="small"),
            "capital_outflows": st.column_config.NumberColumn(
                "Capital & Lending",
                help="Non-operating capital outflows in that month (House purchase/renovation, Loans, Mortgage Overpayments, Car purchase).",
                width="small",
            ),
            "profit": st.column_config.NumberColumn("Profit", width="small"),
            "savings_rate": st.column_config.NumberColumn(
                "Savings Rate",
                help="Profit / Income (%)",
                width="small",
            ),
            "net_worth": st.column_config.NumberColumn("Net Worth", width="small"),
            "net_worth_change_mom": st.column_config.NumberColumn(
                "Net Worth Change MoM",
                width="small",
            ),
            "net_worth_growth_mom_pct": st.column_config.NumberColumn(
                "Net Worth Growth % MoM",
                width="small",
            ),
        },
    )


def render_net_worth_chart(nw_df):
    """
    Renders a stacked bar + total net worth line combo chart:
      - Stacked bars (bottom to top): equity_stocks, pension, receivables_loans, cash_and_savings, home_equity
      - Line overlay: total_net_worth
    Uses st.vega_lite_chart with a single dataset and constant spec so filter changes update
    in-place instantly without Vega-Lite re-initialization or axis clipping.
    """
    if nw_df is None or nw_df.empty:
        st.info("No net worth breakdown data available for the selected filter.")
        return

    work_df = nw_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
    work_df["month_label"] = pd.to_datetime(work_df["month"] + "-01").dt.strftime("%b %Y")

    stack_cols = [
        ("equity_stocks", 1),
        ("pension", 2),
        ("receivables_loans", 3),
        ("cash_and_savings", 4),
        ("home_equity", 5),
    ]

    long_rows = []
    for _, row in work_df.iterrows():
        m_str = str(row["month"])
        m_sort = int(m_str.replace("-", "")) if m_str.replace("-", "").isdigit() else 0
        for comp_name, stack_order in stack_cols:
            long_rows.append(
                {
                    "month": m_str,
                    "month_sort": m_sort,
                    "month_label": str(row["month_label"]),
                    "series": comp_name,
                    "stack_order": int(stack_order),
                    "amount": float(row.get(comp_name, 0.0) or 0.0),
                    "total_net_worth": float(row.get("total_net_worth", 0.0) or 0.0),
                    "equity_stocks": float(row.get("equity_stocks", 0.0) or 0.0),
                    "pension": float(row.get("pension", 0.0) or 0.0),
                    "receivables_loans": float(row.get("receivables_loans", 0.0) or 0.0),
                    "cash_and_savings": float(row.get("cash_and_savings", 0.0) or 0.0),
                    "home_equity": float(row.get("home_equity", 0.0) or 0.0),
                }
            )
    bars_df = pd.DataFrame(long_rows)

    legend_domain = [
        "total_net_worth",
        "equity_stocks",
        "pension",
        "receivables_loans",
        "cash_and_savings",
        "home_equity",
    ]
    legend_range = [
        "#3b78e7",
        "#12b5cb",
        "#e52592",
        "#f06b22",
        "#f9ab00",
        "#7cb342",
    ]

    shared_tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "total_net_worth", "type": "quantitative", "title": "total_net_worth (€)", "format": ",.0f"},
        {"field": "home_equity", "type": "quantitative", "title": "home_equity (€)", "format": ",.0f"},
        {"field": "cash_and_savings", "type": "quantitative", "title": "cash_and_savings (€)", "format": ",.0f"},
        {"field": "receivables_loans", "type": "quantitative", "title": "receivables_loans (€)", "format": ",.0f"},
        {"field": "pension", "type": "quantitative", "title": "pension (€)", "format": ",.0f"},
        {"field": "equity_stocks", "type": "quantitative", "title": "equity_stocks (€)", "format": ",.0f"},
    ]

    x_encoding = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {
            "labelAngle": 0,
            "labelOverlap": "greedy",
            "labelFlush": False,
            "labelPadding": 8,
            "labelLimit": 120,
            "minExtent": 32,
        },
    }

    y_axis_cfg = {
        "format": ",.0f",
        "labelPadding": 8,
        "minExtent": 65,
    }

    records = bars_df.to_dict("records")
    spec = {
        "height": 430,
        "padding": {"top": 12, "bottom": 20, "left": 12, "right": 16},
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": records},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_encoding,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": y_axis_cfg,
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {"domain": legend_domain, "range": legend_range},
                        "legend": {
                            "orient": "top",
                            "direction": "horizontal",
                            "title": None,
                            "symbolType": "square",
                        },
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": shared_tooltips,
                },
            },
            {
                "data": {"values": records},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'total_net_worth'", "as": "line_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "point": True, "color": "#3b78e7"},
                "encoding": {
                    "x": x_encoding,
                    "y": {
                        "field": "total_net_worth",
                        "type": "quantitative",
                        "title": None,
                        "axis": y_axis_cfg,
                    },
                    "color": {
                        "field": "line_series",
                        "type": "nominal",
                        "scale": {"domain": legend_domain, "range": legend_range},
                    },
                    "tooltip": shared_tooltips,
                },
            },
        ],
    }

    render_vega_chart(spec=spec, use_container_width=True)


def get_loans_editor_config():
    """Returns column configuration for editing finoob.assets.dim_loans."""
    return {
        "loan_id": st.column_config.TextColumn(
            "Loan ID",
            help="Unique identifier for the loan (e.g. loan_johann_studies).",
            required=True,
            width="medium",
        ),
        "borrower_name": st.column_config.TextColumn(
            "Borrower Name",
            help="Name of the person or business receiving the loan.",
            required=True,
            width="small",
        ),
        "funding_label": st.column_config.TextColumn(
            "Funding Label (Outflow)",
            help="Exact transaction label used when loan principal was sent out.",
            width="medium",
        ),
        "transaction_label": st.column_config.TextColumn(
            "Repayment Label (Inflow)",
            help="Exact transaction label used when loan repayments are received.",
            width="medium",
        ),
        "start_date": st.column_config.DateColumn(
            "Start Date",
            format="YYYY-MM-DD",
            required=True,
            width="small",
        ),
        "full_funding_date": st.column_config.DateColumn(
            "Full Funding Date",
            format="YYYY-MM-DD",
            width="small",
        ),
        "initial_principal": st.column_config.NumberColumn(
            "Initial Principal (€)",
            format="euro",
            min_value=0.0,
            step=100.0,
            required=True,
            width="small",
        ),
        "status": st.column_config.SelectboxColumn(
            "Status",
            options=["Active", "Paid Off", "Closed"],
            required=True,
            width="small",
        ),
        "notes": st.column_config.TextColumn(
            "Notes",
            width="large",
        ),
    }


def get_property_assets_editor_config():
    """Returns column configuration for editing finoob.assets.dim_property_assets."""
    return {
        "property_name": st.column_config.TextColumn(
            "Property Name",
            help="Name of the property asset (e.g. House).",
            required=True,
            width="medium",
        ),
        "valuation_date": st.column_config.DateColumn(
            "Valuation Date",
            help="Effective date of this valuation (add a new row with a newer date to record a revaluation over time).",
            format="YYYY-MM-DD",
            required=True,
            width="medium",
        ),
        "valuation_amount": st.column_config.NumberColumn(
            "Valuation Amount (€)",
            format="euro",
            min_value=0.0,
            step=1000.0,
            required=True,
            width="medium",
        ),
    }


def get_owners_editor_config():
    """Returns column configuration for editing accounts.dim_owners."""
    return {
        "owner_name": st.column_config.TextColumn(
            "Owner Name",
            help="Canonical owner name selectable in the Accounts table (must be unique).",
            required=True,
            width="medium",
        ),
        "sort_order": st.column_config.NumberColumn(
            "Display Order",
            help="Controls the display order in dropdowns and filter controls (1, 2, 3...).",
            step=1,
            min_value=1,
            width="small",
        ),
        "updated_at": None,
    }


def get_accounts_editor_config(owner_options=None):
    """Returns column configuration for editing finoob.accounts.dim_accounts."""
    allowed_owners = [str(o) for o in (owner_options or ["Joint"]) if str(o).strip()] or ["Joint"]
    return {
        "account_id": st.column_config.TextColumn(
            "Canonical ID (account_id)",
            help="Immutable ID linking to transactions.account_id (e.g. acc_01, acc_11, acc_joint). Do not change for existing accounts.",
            required=True,
            width="small",
        ),
        "account_name": st.column_config.TextColumn(
            "Display Name",
            help="Human-readable account name shown across the UI and Net Worth (can be renamed anytime without touching historical transactions).",
            required=True,
            width="medium",
        ),
        "bank": st.column_config.TextColumn(
            "Bank",
            help="Bank name (auto-filled for Open Banking, or a configured CSV format preset).",
            required=True,
            width="medium",
        ),
        "account_type": st.column_config.SelectboxColumn(
            "Wealth Category",
            help="How this account is classified in Net Worth ('Cash' or 'Savings').",
            options=["Cash", "Savings"],
            required=True,
            width="small",
        ),
        "owner": st.column_config.SelectboxColumn(
            "Owner",
            help="Select from your registered owners (manage allowed owners in 'Manage Account Owners' above).",
            options=allowed_owners,
            required=True,
            width="small",
        ),
        "active": st.column_config.CheckboxColumn(
            "Active",
            help="Uncheck to archive the account (hides it from Import/Backfill dropdowns).",
            default=True,
            width="small",
        ),
        "enable_banking_iban": st.column_config.TextColumn(
            "Open Banking IBAN",
            help="Optional IBAN linked via Enable Banking.",
            width="medium",
        ),
        "enable_banking_uid": st.column_config.TextColumn(
            "Open Banking UID",
            help="Optional Enable Banking account UID (managed automatically when linking on Import page).",
            width="medium",
        ),
        "enable_banking_valid_until": st.column_config.DatetimeColumn(
            "Consent Valid Until",
            format="YYYY-MM-DD HH:mm",
            width="medium",
        ),
        "updated_at": None,
    }


# ==============================================================================
# DASHBOARD 5-PILLAR ANALYTICAL RENDERING HELPERS
# ==============================================================================
def render_executive_pulse_cards(pulse, period_kpis):
    """Renders the 2-row Executive Pulse KPI scorecard on Tab 1."""
    if not pulse:
        return
    from backend import i18n

    r1c1, r1c2, r1c3, r1c4 = st.columns(4)

    nw_delta = None
    if pulse.get("nw_mom") is not None:
        mom_val = round(pulse["nw_mom"])
        mom_pct = pulse.get("nw_mom_pct")
        nw_delta = f"{mom_val:+,.0f} € ({mom_pct:+.1f}% MoM)" if mom_pct is not None else f"{mom_val:+,.0f} € MoM"

    r1c1.metric(
        i18n.t("dash.kpi.total_nw", month=pulse.get("latest_nw_month", "N/A")),
        f"€{round(pulse.get('total_nw', 0.0)):,.0f}",
        delta=nw_delta,
        help="End-of-month total Net Worth across all active accounts and assets.",
    )

    total_nw = pulse.get("total_nw", 0.0) or 1.0
    liq_nw = pulse.get("liquid_nw", 0.0)
    liq_pct = liq_nw / total_nw * 100.0 if total_nw > 0 else 0.0
    r1c2.metric(
        i18n.t("dash.kpi.liquid_nw"),
        f"€{round(liq_nw):,.0f}",
        delta=f"{liq_pct:.1f}%",
        delta_color="off",
        help="Cash + Savings (+ Vested Stocks if enabled).",
    )

    r1c3.metric(
        i18n.t("dash.kpi.cash_runway"),
        i18n.t("dash.kpi.months_unit", val=pulse.get("cash_runway_months", 0.0)),
        delta=f"€{round(pulse.get('cash_and_savings', 0.0)):,.0f}",
        delta_color="off",
        help=f"Based on trailing 6-month average Core Spend of €{round(pulse.get('t6m_avg_core_spend', 0.0)):,.0f}/mo.",
    )

    r1c4.metric(
        i18n.t("dash.kpi.liquid_runway") if config.is_family_mode() else "Total Liquid Runway (incl. Stocks)",
        i18n.t("dash.kpi.months_unit", val=pulse.get("liquid_runway_months", 0.0)),
        delta=f"€{round(pulse.get('t6m_avg_core_spend', 0.0)):,.0f}/mo",
        delta_color="off",
        help="Months of trailing 6M Core Spend covered by liquid assets.",
    )

    r2c1, r2c2, r2c3, r2c4 = st.columns(4)

    last_m = pulse.get("last_closed_month", "N/A")
    last_prof = pulse.get("last_closed_profit", 0.0)
    last_sr = pulse.get("last_closed_savings_rate", 0.0)
    r2c1.metric(
        i18n.t("dash.kpi.last_profit", month=last_m),
        f"€{round(last_prof):+,.0f}",
        delta=i18n.t("dash.kpi.savings_rate", sr=last_sr, avg=pulse.get("t12m_savings_rate", 0.0)),
        delta_color="normal" if last_prof >= 0 else "inverse",
    )

    last_spend = pulse.get("last_closed_core_spend", 0.0)
    t12m_spend = pulse.get("t12m_avg_core_spend", 0.0)
    spend_diff = last_spend - t12m_spend
    r2c2.metric(
        i18n.t("dash.kpi.last_spend", month=last_m),
        f"€{round(last_spend):,.0f}",
        delta=f"{round(spend_diff):+,.0f} € vs 12M (€{round(t12m_spend):,.0f})",
        delta_color="inverse",
    )

    mtd_m = pulse.get("mtd_month", "N/A")
    mtd_d = pulse.get("mtd_day", 1)
    mtd_spend = pulse.get("mtd_spend", 0.0)
    pace_delta = pulse.get("mtd_pace_delta", 0.0)
    r2c3.metric(
        f"Latest Month Pace ({mtd_m}, Day {mtd_d})",
        f"€{round(mtd_spend):,.0f}",
        delta=f"{round(pace_delta):+,.0f} € vs 6M same-day avg",
        delta_color="inverse",
        help=f"Compares Core Spend through Day {mtd_d} of {mtd_m} against the prior 6-month average through Day {mtd_d} (€{round(pulse.get('prior_same_day_avg', 0.0)):,.0f}).",
    )

    if period_kpis:
        r2c4.metric(
            f"Selected Period Avg Profit ({period_kpis.get('months_count', 0)} mo)",
            f"€{round(period_kpis.get('avg_profit', 0.0)):+,.0f}/mo",
            delta=f"{round(period_kpis.get('weighted_savings_rate', 0.0)):.0f}% period savings rate",
        )


def render_hygiene_alerts_banner(pulse):
    """Renders compact, actionable financial hygiene notifications on the Executive Pulse tab."""
    if not pulse:
        return

    alerts = []
    if pulse.get("tbd_recent_count", 0) > 0:
        alerts.append(
            f"🏷️ **{pulse['tbd_recent_count']} uncategorized (`TBD`) transaction(s)** in the last 12 months "
            f"(`€{round(pulse['tbd_recent_amount']):,.0f}` — `{pulse['tbd_all_count']}` all-time). "
            "Use **Rules & Backfill** to categorize them."
        )
    elif pulse.get("tbd_all_count", 0) > 0:
        alerts.append(
            f"🏷️ **{pulse['tbd_all_count']} historical `TBD` transaction(s)** (`€{round(pulse['tbd_all_amount']):,.0f}`) from earlier years."
        )

    if pulse.get("unlinked_reimb_count", 0) > 0:
        alerts.append(
            f"🤝 **{pulse['unlinked_reimb_count']} unlinked `Reimbursement` credit(s)** (`€{pulse['unlinked_reimb_amount']:,.2f}`) waiting to be linked to an expense."
        )

    for exp in pulse.get("expiring_accounts", []):
        days = exp["days_left"]
        if days < 0:
            alerts.append(f"🔗 **{exp['account_name']}**: Open Banking consent expired `{abs(days)}` days ago.")
        else:
            alerts.append(f"🔗 **{exp['account_name']}**: Open Banking consent expires in `{days}` days.")

    if alerts:
        with st.expander(f"🩺 Financial Hygiene & Action Center ({len(alerts)} item{'s' if len(alerts) != 1 else ''})", expanded=False):
            for item in alerts:
                st.markdown(f"- {item}")


def render_monthly_spend_bucket_chart(bucket_df, exclude_capital_lending=True):
    """
    Renders a stacked bar chart of monthly spending by Spend Bucket with a 6-month rolling average line.
    """
    if bucket_df is None or bucket_df.empty:
        st.info("No spending data available for the selected filter.")
        return

    work_df = bucket_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
    work_df["month_label"] = pd.to_datetime(work_df["month"] + "-01").dt.strftime("%b %Y")

    buckets = [
        ("Fixed & Essential", 1),
        ("Discretionary & Lifestyle", 2),
        ("Giving", 3),
    ]
    if not exclude_capital_lending and "Capital & Lending" in work_df.columns:
        buckets.append(("Capital & Lending", 4))

    long_rows = []
    for _, row in work_df.iterrows():
        m_str = str(row["month"])
        m_sort = int(m_str.replace("-", "")) if m_str.replace("-", "").isdigit() else 0
        for b_name, b_order in buckets:
            long_rows.append(
                {
                    "month": m_str,
                    "month_sort": m_sort,
                    "month_label": str(row["month_label"]),
                    "bucket": b_name,
                    "stack_order": int(b_order),
                    "amount": float(row.get(b_name, 0.0) or 0.0),
                    "total_spend": float(row.get("total_spend", 0.0) or 0.0),
                    "rolling_6m_avg": float(row.get("rolling_6m_avg", 0.0) or 0.0),
                    "Fixed & Essential": float(row.get("Fixed & Essential", 0.0) or 0.0),
                    "Discretionary & Lifestyle": float(row.get("Discretionary & Lifestyle", 0.0) or 0.0),
                    "Giving": float(row.get("Giving", 0.0) or 0.0),
                }
            )
    bars_df = pd.DataFrame(long_rows)

    domain = ["6M Rolling Avg", "Fixed & Essential", "Discretionary & Lifestyle", "Giving"]
    colors = ["#ef4444", "#3b82f6", "#f59e0b", "#10b981"]
    if not exclude_capital_lending:
        domain.append("Capital & Lending")
        colors.append("#8b5cf6")

    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "total_spend", "type": "quantitative", "title": "Total Spend (€)", "format": ",.0f"},
        {"field": "rolling_6m_avg", "type": "quantitative", "title": "6M Rolling Avg (€)", "format": ",.0f"},
        {"field": "Fixed & Essential", "type": "quantitative", "title": "Fixed & Essential (€)", "format": ",.0f"},
        {"field": "Discretionary & Lifestyle", "type": "quantitative", "title": "Discretionary (€)", "format": ",.0f"},
        {"field": "Giving", "type": "quantitative", "title": "Giving (€)", "format": ",.0f"},
    ]

    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }

    records = bars_df.to_dict("records")
    spec = {
        "height": 390,
        "padding": {"top": 10, "bottom": 16, "left": 12, "right": 16},
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": records},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_enc,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 60},
                    },
                    "color": {
                        "field": "bucket",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": records},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'6M Rolling Avg'", "as": "avg_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "strokeDash": [5, 3], "point": True, "color": "#ef4444"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "rolling_6m_avg", "type": "quantitative"},
                    "color": {
                        "field": "avg_series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_category_ranking_chart_and_table(cat_df):
    """
    Renders a horizontal bar comparison of Top Categories (Selected Period Monthly Avg vs 12M Avg)
    and a full ranked category table.
    """
    if cat_df is None or cat_df.empty:
        st.info("No category spending data available for the selected filter.")
        return

    top_n = cat_df.head(14).copy()
    chart_rows = []
    for idx, r in top_n.iterrows():
        chart_rows.append(
            {
                "category": str(r["category"]),
                "rank": int(idx),
                "metric": "Selected Period Avg (€/mo)",
                "amount": float(r["monthly_avg"]),
                "net_spend": float(r["net_spend"]),
                "share_pct": float(r["share_pct"]),
            }
        )
        chart_rows.append(
            {
                "category": str(r["category"]),
                "rank": int(idx),
                "metric": "Trailing 12M Avg (€/mo)",
                "amount": float(r["trailing_12m_avg"]),
                "net_spend": float(r["net_spend"]),
                "share_pct": float(r["share_pct"]),
            }
        )
    chart_df = pd.DataFrame(chart_rows)

    records = chart_df.to_dict("records")
    spec = {
        "height": max(320, 26 * len(top_n)),
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": records},
                "mark": {"type": "bar", "cornerRadiusEnd": 3},
                "encoding": {
                    "y": {
                        "field": "category",
                        "type": "nominal",
                        "sort": {"field": "rank", "op": "min", "order": "ascending"},
                        "title": None,
                        "axis": {"labelLimit": 180},
                    },
                    "yOffset": {"field": "metric", "type": "nominal"},
                    "x": {
                        "field": "amount",
                        "type": "quantitative",
                        "title": "Monthly Average (€/mo)",
                        "axis": {"format": ",.0f"},
                    },
                    "color": {
                        "field": "metric",
                        "type": "nominal",
                        "scale": {
                            "domain": ["Selected Period Avg (€/mo)", "Trailing 12M Avg (€/mo)"],
                            "range": ["#3b82f6", "#94a3b8"],
                        },
                        "legend": {"orient": "top", "title": None},
                    },
                    "tooltip": [
                        {"field": "category", "type": "nominal", "title": "Category"},
                        {"field": "metric", "type": "nominal", "title": "Metric"},
                        {"field": "amount", "type": "quantitative", "title": "Monthly Avg (€)", "format": ",.0f"},
                        {"field": "net_spend", "type": "quantitative", "title": "Period Total (€)", "format": ",.0f"},
                        {"field": "share_pct", "type": "quantitative", "title": "Share of Spend (%)", "format": ".1f"},
                    ],
                },
            }
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)

    st.dataframe(
        cat_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "category": st.column_config.TextColumn("Category", width="medium"),
            "spend_bucket": st.column_config.TextColumn("Bucket", width="medium"),
            "net_spend": st.column_config.NumberColumn("Net Spend (€)", format="euro", step=1, width="small"),
            "gross_spend": st.column_config.NumberColumn("Gross Spend (€)", format="euro", step=1, width="small"),
            "reimbursed_offset": st.column_config.NumberColumn("Reimbursed (€)", format="euro", step=1, width="small"),
            "monthly_avg": st.column_config.NumberColumn("Period Avg (€/mo)", format="euro", step=1, width="small"),
            "trailing_12m_avg": st.column_config.NumberColumn("12M Avg (€/mo)", format="euro", step=1, width="small"),
            "vs_12m_pct": st.column_config.NumberColumn(
                "vs 12M Avg",
                format="%+.1f%%",
                help="How the selected period's monthly average compares to the trailing 12 closed months.",
                width="small",
            ),
            "share_pct": st.column_config.ProgressColumn(
                "Share of Spend",
                format="%.1f%%",
                min_value=0.0,
                max_value=100.0,
                width="small",
            ),
            "tx_count": st.column_config.NumberColumn("Tx Count", format="localized", step=1, width="small"),
        },
    )


def render_category_heatmap(heatmap_df, granularity="month"):
    """Renders a color-shaded Category x Period (Month or Year) pivot matrix."""
    if heatmap_df is None or heatmap_df.empty:
        st.info("No data available for category heatmap.")
        return

    period_cols = [c for c in heatmap_df.columns if c not in ("Category", "Total", "Monthly Avg")]
    if heatmap_df.size > int(pd.options.styler.render.max_elements):
        pd.set_option("styler.render.max_elements", heatmap_df.size + 1000)

    def _heat_css(val, max_v):
        try:
            fval = float(val)
            if fval <= 0 or max_v <= 0:
                return "color: #94a3b8"
            ratio = min(1.0, fval / max_v)
            alpha = 0.08 + 0.42 * ratio
            return f"background-color: rgba(59, 130, 246, {alpha:.2f}); font-weight: 500"
        except Exception:
            return ""

    max_cell = float(heatmap_df[period_cols].max().max()) if period_cols else 1.0
    styled = heatmap_df.style.map(lambda v: _heat_css(v, max_cell), subset=period_cols).format(
        {c: (lambda v: "—" if pd.isna(v) or float(v) == 0 else f"€{round(float(v)):,.0f}") for c in period_cols + ["Total", "Monthly Avg"]}
    )

    st.caption(
        f"Showing top categories across **{len(period_cols)} {'year(s)' if granularity == 'year' else 'month(s)'}**. "
        "Darker blue cells highlight higher spending concentrations."
    )
    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        height=min(620, 38 * (len(heatmap_df) + 1) + 12),
    )


def render_income_vs_spend_chart(monthly_df):
    """
    Renders a monthly grouped bar chart of Income vs. Expenses with a Net Profit line overlay.
    """
    if monthly_df is None or monthly_df.empty:
        st.info("No monthly cash flow data available.")
        return

    work = monthly_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
    work["month_label"] = pd.to_datetime(work["month"] + "-01").dt.strftime("%b %Y")

    rows = []
    for _, r in work.iterrows():
        m_str = str(r["month"])
        m_sort = int(m_str.replace("-", "")) if m_str.replace("-", "").isdigit() else 0
        inc = float(r.get("income", 0.0) or 0.0)
        exp = float(r.get("expenses", 0.0) or 0.0)
        prof = float(r.get("profit", 0.0) or 0.0)
        sr = float(r.get("savings_rate", 0.0) or 0.0) if pd.notna(r.get("savings_rate")) else 0.0
        for s_name in ["Income", "Expenses"]:
            rows.append(
                {
                    "month": m_str,
                    "month_sort": m_sort,
                    "month_label": str(r["month_label"]),
                    "series": s_name,
                    "amount": inc if s_name == "Income" else exp,
                    "income": inc,
                    "expenses": exp,
                    "profit": prof,
                    "savings_rate": sr,
                }
            )
    chart_df = pd.DataFrame(rows)

    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }
    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "income", "type": "quantitative", "title": "Income (€)", "format": ",.0f"},
        {"field": "expenses", "type": "quantitative", "title": "Expenses (€)", "format": ",.0f"},
        {"field": "profit", "type": "quantitative", "title": "Net Profit (€)", "format": "+,.0f"},
        {"field": "savings_rate", "type": "quantitative", "title": "Savings Rate (%)", "format": ".0f"},
    ]

    records = chart_df.to_dict("records")
    spec = {
        "height": 390,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": records},
                "mark": {"type": "bar", "opacity": 0.9},
                "encoding": {
                    "x": x_enc,
                    "xOffset": {"field": "series", "type": "nominal"},
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 60},
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {
                            "domain": ["Income", "Expenses", "Net Profit"],
                            "range": ["#10b981", "#f43f5e", "#3b82f6"],
                        },
                        "legend": {"orient": "top", "title": None},
                    },
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": records},
                "transform": [
                    {"filter": "datum.series === 'Income'"},
                    {"calculate": "'Net Profit'", "as": "prof_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "point": True, "color": "#3b82f6"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "profit", "type": "quantitative"},
                    "color": {
                        "field": "prof_series",
                        "type": "nominal",
                        "scale": {
                            "domain": ["Income", "Expenses", "Net Profit"],
                            "range": ["#10b981", "#f43f5e", "#3b82f6"],
                        },
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_yearly_scorecard_table(yearly_df):
    """Renders the Annual Financial Scorecard table (`2013`–`2026`) with green/red styling."""
    if yearly_df is None or yearly_df.empty:
        st.info("No annual financial data available.")
        return

    cols = [
        "year",
        "income",
        "expenses",
        "capital_outflows",
        "profit",
        "savings_rate",
        "avg_monthly_income",
        "avg_monthly_spend",
        "net_worth_eoy",
        "net_worth_yoy_change",
        "net_worth_yoy_pct",
    ]
    view_df = yearly_df[[c for c in cols if c in yearly_df.columns]].copy()

    def _pos_neg_css(val):
        try:
            if pd.notna(val):
                fval = float(val)
                if fval > 0:
                    return "color: #22c55e; font-weight: 600"
                if fval < 0:
                    return "color: #ef4444; font-weight: 600"
        except Exception:
            pass
        return ""

    styled = (
        view_df.style.map(
            _pos_neg_css,
            subset=["profit", "savings_rate", "net_worth_yoy_change", "net_worth_yoy_pct"],
        )
        .format(
            {
                "income": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "expenses": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "capital_outflows": lambda v: "—" if pd.isna(v) or float(v) == 0 else f"€{round(float(v)):,.0f}",
                "profit": lambda v: "—" if pd.isna(v) else f"{round(float(v)):+,.0f} €",
                "savings_rate": lambda v: "—" if pd.isna(v) else f"{float(v):.1f}%",
                "avg_monthly_income": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}/mo",
                "avg_monthly_spend": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}/mo",
                "net_worth_eoy": lambda v: "—" if pd.isna(v) else f"€{round(float(v)):,.0f}",
                "net_worth_yoy_change": lambda v: "—" if pd.isna(v) else f"{round(float(v)):+,.0f} €",
                "net_worth_yoy_pct": lambda v: "—" if pd.isna(v) else f"{float(v):+.1f}%",
            }
        )
    )

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        height=min(620, 38 * (len(view_df) + 1) + 12),
        column_config={
            "year": st.column_config.TextColumn("Year", width="small"),
            "income": st.column_config.NumberColumn("Total Income", width="small"),
            "expenses": st.column_config.NumberColumn("Spend (Selected Mode)", width="small"),
            "capital_outflows": st.column_config.NumberColumn(
                "Capital & Lending",
                help="One-off capital outflows (e.g. House purchase, Loan disbursements).",
                width="small",
            ),
            "profit": st.column_config.NumberColumn("Net Profit", width="small"),
            "savings_rate": st.column_config.NumberColumn("Savings Rate", width="small"),
            "avg_monthly_income": st.column_config.NumberColumn("Avg Income/mo", width="small"),
            "avg_monthly_spend": st.column_config.NumberColumn("Avg Spend/mo", width="small"),
            "net_worth_eoy": st.column_config.NumberColumn("EOY Net Worth", width="small"),
            "net_worth_yoy_change": st.column_config.NumberColumn("NW Change YoY", width="small"),
            "net_worth_yoy_pct": st.column_config.NumberColumn("NW Growth YoY", width="small"),
        },
    )


def render_net_worth_projection_chart(proj_df):
    """Renders the 1-10 Year Projected Stacked Net Worth chart + Liquid vs Mortgage crossover."""
    if proj_df is None or proj_df.empty:
        st.info("No projection data available.")
        return

    # Sample every 3 months if > 48 months for crisp bar rendering, or annual/semi-annual
    step = 3 if len(proj_df) > 48 else 1
    work = proj_df[proj_df["step_month"] % step == 0].copy().reset_index(drop=True)
    work["month_label"] = pd.to_datetime(work["month"] + "-01").dt.strftime("%b %Y")

    stack_cols = [
        ("equity_stocks", 1),
        ("pension", 2),
        ("receivables_loans", 3),
        ("cash_and_savings", 4),
        ("home_equity", 5),
    ]
    long_rows = []
    for _, row in work.iterrows():
        m_str = str(row["month"])
        m_sort = int(m_str.replace("-", "")) if m_str.replace("-", "").isdigit() else 0
        for comp_name, stack_order in stack_cols:
            long_rows.append(
                {
                    "month": m_str,
                    "month_sort": m_sort,
                    "month_label": str(row["month_label"]),
                    "series": comp_name,
                    "stack_order": int(stack_order),
                    "amount": float(row.get(comp_name, 0.0) or 0.0),
                    "total_net_worth": float(row.get("total_net_worth", 0.0) or 0.0),
                    "remaining_mortgage": float(row.get("remaining_mortgage", 0.0) or 0.0),
                    "liquid_and_invested": float(row.get("liquid_and_invested", 0.0) or 0.0),
                    "equity_stocks": float(row.get("equity_stocks", 0.0) or 0.0),
                    "pension": float(row.get("pension", 0.0) or 0.0),
                    "receivables_loans": float(row.get("receivables_loans", 0.0) or 0.0),
                    "cash_and_savings": float(row.get("cash_and_savings", 0.0) or 0.0),
                    "home_equity": float(row.get("home_equity", 0.0) or 0.0),
                }
            )
    bars_df = pd.DataFrame(long_rows)

    legend_domain = [
        "total_net_worth",
        "remaining_mortgage",
        "equity_stocks",
        "pension",
        "receivables_loans",
        "cash_and_savings",
        "home_equity",
    ]
    legend_range = [
        "#3b78e7",
        "#ef4444",
        "#12b5cb",
        "#e52592",
        "#f06b22",
        "#f9ab00",
        "#7cb342",
    ]
    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "total_net_worth", "type": "quantitative", "title": "Projected Net Worth (€)", "format": ",.0f"},
        {"field": "liquid_and_invested", "type": "quantitative", "title": "Liquid + Stocks (€)", "format": ",.0f"},
        {"field": "remaining_mortgage", "type": "quantitative", "title": "Remaining Mortgage (€)", "format": ",.0f"},
        {"field": "home_equity", "type": "quantitative", "title": "Net Home Equity (€)", "format": ",.0f"},
        {"field": "cash_and_savings", "type": "quantitative", "title": "Cash & Savings (€)", "format": ",.0f"},
        {"field": "equity_stocks", "type": "quantitative", "title": "Stocks / Equity (€)", "format": ",.0f"},
        {"field": "pension", "type": "quantitative", "title": "Pension (€)", "format": ",.0f"},
    ]
    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }

    records = bars_df.to_dict("records")
    spec = {
        "height": 420,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": records},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_enc,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 65},
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {"domain": legend_domain, "range": legend_range},
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": records},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'total_net_worth'", "as": "nw_line"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "point": True, "color": "#3b78e7"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "total_net_worth", "type": "quantitative"},
                    "color": {
                        "field": "nw_line",
                        "type": "nominal",
                        "scale": {"domain": legend_domain, "range": legend_range},
                    },
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": records},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'remaining_mortgage'", "as": "mort_line"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.0, "strokeDash": [5, 3], "color": "#ef4444"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "remaining_mortgage", "type": "quantitative"},
                    "color": {
                        "field": "mort_line",
                        "type": "nominal",
                        "scale": {"domain": legend_domain, "range": legend_range},
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_household_split_tab(split_data):
    """Renders the dedicated Household & Owner Contribution Split tab on the Dashboard."""
    if not split_data or split_data.get("owner_summary_df") is None or split_data["owner_summary_df"].empty:
        st.info("No transaction data available for the selected period.")
        return

    summary_df = split_data["owner_summary_df"]
    bucket_df = split_data["bucket_split_df"]
    cat_df = split_data["category_split_df"]
    monthly_owner_df = split_data["monthly_owner_df"]
    months_cnt = split_data.get("months_count", 1)
    owners = split_data.get("owners", summary_df["owner"].astype(str).tolist())
    palette = ["#3b82f6", "#ec4899", "#10b981", "#f59e0b", "#8b5cf6"]
    color_range = [palette[i % len(palette)] for i in range(len(owners))]

    # 1. Per-Owner Headline KPI Cards
    active_rows = [
        r for _, r in summary_df.iterrows()
        if r["total_income"] > 0 or r["total_spend"] > 0 or r["cash_and_savings"] > 0
    ]
    if active_rows:
        cols = st.columns(len(active_rows) * 2)
        for idx, r in enumerate(active_rows):
            owner_name = str(r["owner"])
            c_spend = cols[idx * 2]
            c_fair = cols[idx * 2 + 1]

            c_spend.metric(
                f"{owner_name} Spend Share",
                f"{r['spend_share_pct']:.1f}%",
                delta=f"€{r['monthly_spend']:,.0f}/mo (Income: {r['income_share_pct']:.1f}%)",
                delta_color="off",
                help=f"Spend: €{r['monthly_spend']:,.0f}/mo (€{r['total_spend']:,.0f} total) | Income: €{r['monthly_income']:,.0f}/mo (€{r['total_income']:,.0f} total).",
            )

            prop_diff_mo = float(r["proportional_diff_monthly"])
            c_fair.metric(
                f"{owner_name} vs. Proportional",
                f"{prop_diff_mo:+,.0f} €/mo",
                delta=f"Savings: {r['savings_rate_pct']:.0f}% • Cash: €{r['cash_and_savings']:,.0f}",
                delta_color="off",
                help=(
                    "Difference between actual monthly spend and an income-proportional share of household expenses. "
                    "Positive (+) means paying more than their income share; negative (-) means paying less."
                ),
            )

    st.divider()

    # 2. Visual Comparison Charts
    ch_col1, ch_col2 = st.columns([1.25, 1.0])
    with ch_col1:
        st.subheader("📊 Monthly Spend by Owner")
        if monthly_owner_df is not None and not monthly_owner_df.empty:
            m_work = monthly_owner_df.copy()
            m_work["month_label"] = pd.to_datetime(m_work["month"] + "-01").dt.strftime("%b %Y")
            m_work["month_sort"] = m_work["month"].str.replace("-", "").astype(int)
            render_vega_chart(
                spec={
                    "height": 320,
                    "view": {"stroke": "transparent"},
                    "data": {"values": m_work.to_dict("records")},
                    "mark": {"type": "bar", "cornerRadiusEnd": 2},
                    "encoding": {
                        "x": {
                            "field": "month_label",
                            "type": "nominal",
                            "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
                            "title": None,
                            "axis": {"labelAngle": 0, "labelOverlap": "greedy"},
                        },
                        "xOffset": {"field": "owner", "type": "nominal"},
                        "y": {
                            "field": "spend",
                            "type": "quantitative",
                            "title": "Monthly Spend (€)",
                            "axis": {"format": ",.0f"},
                        },
                        "color": {
                            "field": "owner",
                            "type": "nominal",
                            "scale": {
                                "domain": owners,
                                "range": color_range,
                            },
                            "legend": {"orient": "top", "title": None},
                        },
                        "tooltip": [
                            {"field": "month_label", "type": "nominal", "title": "Month"},
                            {"field": "owner", "type": "nominal", "title": "Owner"},
                            {"field": "spend", "type": "quantitative", "title": "Spend (€)", "format": ",.0f"},
                            {"field": "income", "type": "quantitative", "title": "Income (€)", "format": ",.0f"},
                            {"field": "profit", "type": "quantitative", "title": "Net Surplus (€)", "format": "+,.0f"},
                        ],
                    },
                },
                use_container_width=True,
            )

    with ch_col2:
        st.subheader("⚖️ Share of Income, Spend & Cash (%)")
        share_rows = []
        for _, r in summary_df.iterrows():
            if r["total_income"] == 0 and r["total_spend"] == 0 and r["cash_and_savings"] == 0:
                continue
            for metric_label, col_key, order_idx in [
                ("1. Income Share %", "income_share_pct", 1),
                ("2. Spend Share %", "spend_share_pct", 2),
                ("3. Cash & Savings Share %", "cash_share_pct", 3),
            ]:
                share_rows.append(
                    {
                        "owner": str(r["owner"]),
                        "metric": metric_label,
                        "order": order_idx,
                        "share_pct": float(r[col_key]),
                    }
                )
        if share_rows:
            render_vega_chart(
                spec={
                    "height": 320,
                    "view": {"stroke": "transparent"},
                    "data": {"values": share_rows},
                    "mark": {"type": "bar", "cornerRadiusEnd": 3},
                    "encoding": {
                        "x": {
                            "field": "metric",
                            "type": "nominal",
                            "sort": {"field": "order", "op": "min", "order": "ascending"},
                            "title": None,
                            "axis": {"labelAngle": 0},
                        },
                        "xOffset": {"field": "owner", "type": "nominal"},
                        "y": {
                            "field": "share_pct",
                            "type": "quantitative",
                            "title": "Share of Household (%)",
                            "scale": {"domain": [0, 100]},
                        },
                        "color": {
                            "field": "owner",
                            "type": "nominal",
                            "scale": {
                                "domain": owners,
                                "range": color_range,
                            },
                            "legend": {"orient": "top", "title": None},
                        },
                        "tooltip": [
                            {"field": "owner", "type": "nominal", "title": "Owner"},
                            {"field": "metric", "type": "nominal", "title": "Metric"},
                            {"field": "share_pct", "type": "quantitative", "title": "Share (%)", "format": ".1f"},
                        ],
                    },
                },
                use_container_width=True,
            )

    # 3. Full Owner Contribution & Fairness Scorecard Table
    st.subheader(
        f"📋 Household Contribution & Split Scorecard ({months_cnt} mo selected)",
        help="Compares each person's income, direct expense contribution, personal savings rate, and variance against both an Income-Proportional split and a 50/50 split.",
    )
    st.dataframe(
        summary_df,
        use_container_width=True,
        hide_index=True,
        column_order=[
            "owner",
            "cash_and_savings",
            "cash_share_pct",
            "monthly_income",
            "income_share_pct",
            "monthly_spend",
            "spend_share_pct",
            "share_delta_pct",
            "proportional_diff_monthly",
            "equal_diff_monthly",
            "monthly_profit",
            "savings_rate_pct",
        ],
        column_config={
            "owner": st.column_config.TextColumn("Owner", width="small"),
            "cash_and_savings": st.column_config.NumberColumn("Cash & Savings", format="euro", step=1, width="small"),
            "cash_share_pct": st.column_config.NumberColumn("Cash %", format="%.1f%%", width="small"),
            "monthly_income": st.column_config.NumberColumn("Avg Income/mo", format="euro", step=1, width="small"),
            "income_share_pct": st.column_config.NumberColumn("Income %", format="%.1f%%", width="small"),
            "monthly_spend": st.column_config.NumberColumn("Avg Spend/mo", format="euro", step=1, width="small"),
            "spend_share_pct": st.column_config.NumberColumn("Spend %", format="%.1f%%", width="small"),
            "share_delta_pct": st.column_config.NumberColumn(
                "Spend - Income %",
                format="%+.1f pp",
                help="Percentage points difference between share of household expenses paid and share of household income earned.",
                width="small",
            ),
            "proportional_diff_monthly": st.column_config.NumberColumn(
                "vs Proportional (€/mo)",
                format="%+.0f €",
                help="Actual monthly spend minus income-proportional target spend (+ means over-contributing relative to income share).",
                width="small",
            ),
            "equal_diff_monthly": st.column_config.NumberColumn(
                "vs 50/50 Split (€/mo)",
                format="%+.0f €",
                help="Actual monthly spend minus an equal 50/50 split of household expenses.",
                width="small",
            ),
            "monthly_profit": st.column_config.NumberColumn("Net Surplus/mo", format="euro", step=1, width="small"),
            "savings_rate_pct": st.column_config.NumberColumn("Savings Rate", format="%.1f%%", width="small"),
        },
    )

    st.divider()

    # 4. Spend Bucket & Category Payer Breakdown
    b_col, c_col = st.columns([1.0, 1.35])
    with b_col:
        st.subheader("🪣 Spend Buckets by Owner")
        if bucket_df is not None and not bucket_df.empty:
            b_cols_order = ["spend_bucket"]
            b_col_cfg = {"spend_bucket": st.column_config.TextColumn("Bucket", width="medium")}
            for o in owners:
                sp_col = f"{o}_spend"
                sh_col = f"{o}_share_pct"
                if sp_col in bucket_df.columns and (o != "Joint" or bucket_df[sp_col].sum() > 0):
                    b_cols_order.extend([sp_col, sh_col])
                    b_col_cfg[sp_col] = st.column_config.NumberColumn(f"{o} (€)", format="euro", step=1, width="small")
                    b_col_cfg[sh_col] = st.column_config.NumberColumn(f"{o} %", format="%.1f%%", width="small")
            b_cols_order.extend(["total_spend", "monthly_avg"])
            b_col_cfg["total_spend"] = st.column_config.NumberColumn("Total (€)", format="euro", step=1, width="small")
            b_col_cfg["monthly_avg"] = st.column_config.NumberColumn("Avg/mo", format="euro", step=1, width="small")
            st.dataframe(
                bucket_df[b_cols_order],
                use_container_width=True,
                hide_index=True,
                column_config=b_col_cfg,
            )

    with c_col:
        st.subheader("🏷️ Category Split by Owner")
        if cat_df is not None and not cat_df.empty:
            c_cols_order = ["category", "spend_bucket"]
            c_col_cfg = {
                "category": st.column_config.TextColumn("Category", width="medium"),
                "spend_bucket": st.column_config.TextColumn("Bucket", width="small"),
            }
            active_cat_owners = [
                o for o in owners
                if f"{o}_spend" in cat_df.columns and (o != "Joint" or cat_df[f"{o}_spend"].sum() > 0)
            ]
            for o in active_cat_owners:
                sp_col = f"{o}_spend"
                c_cols_order.append(sp_col)
                c_col_cfg[sp_col] = st.column_config.NumberColumn(f"{o} (€)", format="euro", step=1, width="small")
            c_cols_order.extend(["total_spend", "monthly_avg"])
            c_col_cfg["total_spend"] = st.column_config.NumberColumn("Total (€)", format="euro", step=1, width="small")
            c_col_cfg["monthly_avg"] = st.column_config.NumberColumn("Avg/mo", format="euro", step=1, width="small")
            for o in active_cat_owners:
                sh_col = f"{o}_share_pct"
                c_cols_order.append(sh_col)
                c_col_cfg[sh_col] = st.column_config.ProgressColumn(
                    f"{o} Share", format="%.0f%%", min_value=0.0, max_value=100.0, width="small"
                )
            st.dataframe(
                cat_df[c_cols_order],
                use_container_width=True,
                hide_index=True,
                height=min(520, 38 * (len(cat_df) + 1) + 12),
                column_config=c_col_cfg,
            )


# ==============================================================================
# PENSION OVERVIEW & RETIREMENT SIMULATOR RENDERING HELPERS
# ==============================================================================
def render_pension_metrics(kpis: dict):
    """Renders concise 4-card headline KPIs for the Pension tab."""
    if not kpis:
        return

    cur_bal = float(kpis.get("current_balance", 0.0) or 0.0)
    tot_contrib = float(kpis.get("total_contributions", 0.0) or 0.0)
    emp_c = float(kpis.get("employee_contributions", 0.0) or 0.0)
    empr_c = float(kpis.get("employer_contributions", 0.0) or 0.0)
    gain = float(kpis.get("investment_gain", 0.0) or 0.0)
    gain_pct = float(kpis.get("investment_gain_pct", 0.0) or 0.0)
    xirr = kpis.get("xirr_pct")
    latest_dt = str(kpis.get("latest_date", kpis.get("latest_month", "—")))
    active_fund = str(kpis.get("active_fund", "—"))
    units = float(kpis.get("total_units", 0.0) or 0.0)
    latest_p_eur = float(kpis.get("latest_unit_price_eur", 0.0) or 0.0)
    avg_c_eur = float(kpis.get("avg_unit_cost_eur", 0.0) or 0.0)
    mo_tot = float(kpis.get("current_monthly_contribution", 0.0) or 0.0)
    mo_emp = float(kpis.get("current_monthly_employee", 0.0) or 0.0)
    mo_empr = float(kpis.get("current_monthly_employer", 0.0) or 0.0)

    r1, r2, r3, r4 = st.columns(4)
    r1.metric(
        "Current Pension Value",
        f"€{cur_bal:,.0f}",
        delta=f"As of {latest_dt}",
        delta_color="off",
        help=f"Active Fund: {active_fund} · {units:,.2f} units @ €{latest_p_eur:.3f}/unit (Avg cost: €{avg_c_eur:.3f}).",
    )

    xirr_str = f" · XIRR {xirr:.1f}%/yr" if xirr is not None else ""
    r2.metric(
        "Investment Gain",
        f"{gain:+,.0f} €",
        delta=f"{gain_pct:+.1f}%{xirr_str}",
        delta_color="normal",
        help="Cumulative market gain above total contributions. XIRR is the annualized money-weighted return across all monthly deposits.",
    )

    contrib_delta = (
        f"Emp €{emp_c/1000.0:.1f}k · Match €{empr_c/1000.0:.1f}k"
        if (emp_c > 0 or empr_c > 0)
        else None
    )
    r3.metric(
        "Total Contributions",
        f"€{tot_contrib:,.0f}",
        delta=contrib_delta,
        delta_color="off",
        help=f"Employee: €{emp_c:,.2f} | Employer Match: €{empr_c:,.2f}.",
    )

    mo_delta = f"€{mo_emp:,.0f} + €{mo_empr:,.0f} match" if (mo_emp > 0 or mo_empr > 0) else None
    r4.metric(
        "Monthly Run-Rate",
        f"€{mo_tot:,.0f}/mo",
        delta=mo_delta,
        delta_color="off",
        help=f"Latest monthly inflow (€{mo_tot * 12:,.0f}/yr annualized).",
    )


def render_pension_growth_chart(monthly_df: pd.DataFrame):
    """
    Renders a stacked bar chart of Pension Value Attribution (Employee Contributions,
    Employer Match, Investment Gain) with a total Market Value line overlay.
    """
    if monthly_df is None or monthly_df.empty:
        st.info("No monthly pension history available.")
        return

    work = monthly_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
    work["month_label"] = pd.to_datetime(work["month"] + "-01").dt.strftime("%b %Y")
    work["month_sort"] = work["month"].str.replace("-", "").astype(int)

    rows = []
    for _, r in work.iterrows():
        emp_v = float(r.get("employee_cum", 0.0) or 0.0)
        empr_v = float(r.get("employer_cum", 0.0) or 0.0)
        gain_v = float(r.get("investment_gain", 0.0) or 0.0)
        mkt_v = float(r.get("market_value", 0.0) or 0.0)
        tot_c = float(r.get("total_contributions", 0.0) or 0.0)
        shared = {
            "month": str(r["month"]),
            "month_sort": int(r["month_sort"]),
            "month_label": str(r["month_label"]),
            "market_value": round(mkt_v),
            "total_contributions": round(tot_c),
            "employee_cum": round(emp_v),
            "employer_cum": round(empr_v),
            "investment_gain": round(gain_v),
        }
        for series_name, order_idx, val in [
            ("Employee Contributions", 1, max(0.0, emp_v)),
            ("Employer Match", 2, max(0.0, empr_v)),
            ("Investment Gain", 3, max(0.0, gain_v)),
        ]:
            rows.append({**shared, "series": series_name, "stack_order": order_idx, "amount": round(val)})

    domain = ["Market Value", "Employee Contributions", "Employer Match", "Investment Gain"]
    colors = ["#e52592", "#3b82f6", "#10b981", "#f59e0b"]
    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }
    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "market_value", "type": "quantitative", "title": "Market Value (€)", "format": ",.0f"},
        {"field": "total_contributions", "type": "quantitative", "title": "Total Contributions (€)", "format": ",.0f"},
        {"field": "employee_cum", "type": "quantitative", "title": "Employee (€)", "format": ",.0f"},
        {"field": "employer_cum", "type": "quantitative", "title": "Employer Match (€)", "format": ",.0f"},
        {"field": "investment_gain", "type": "quantitative", "title": "Investment Gain (€)", "format": "+,.0f"},
    ]

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": rows},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_enc,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 55},
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": rows},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'Market Value'", "as": "mv_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "color": "#e52592"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "market_value", "type": "quantitative"},
                    "color": {
                        "field": "mv_series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_pension_nav_chart(monthly_df: pd.DataFrame, fund_switches: list | None = None):
    """
    Renders Fund Unit Price (NAV €/unit) vs. Weighted Avg Purchase Cost (€/unit),
    annotating any fund realignment switch dates.
    """
    if monthly_df is None or monthly_df.empty:
        st.info("No unit price history available.")
        return

    work = monthly_df.copy().sort_values("month", ascending=True).reset_index(drop=True)
    work["month_label"] = pd.to_datetime(work["month"] + "-01").dt.strftime("%b %Y")
    work["month_sort"] = work["month"].str.replace("-", "").astype(int)

    line_rows = []
    for _, r in work.iterrows():
        up = float(r.get("unit_price_eur", 0.0) or 0.0)
        ac = float(r.get("avg_cost_eur", 0.0) or 0.0)
        base = {
            "month": str(r["month"]),
            "month_sort": int(r["month_sort"]),
            "month_label": str(r["month_label"]),
            "active_fund": str(r.get("active_fund", "")),
            "unit_price_eur": round(up, 3),
            "avg_cost_eur": round(ac, 3),
        }
        line_rows.append({**base, "metric": "Unit Price (NAV)", "price_eur": round(up, 3)})
        line_rows.append({**base, "metric": "Avg Cost Basis", "price_eur": round(ac, 3)})

    x_enc = {
        "field": "month_label",
        "type": "nominal",
        "sort": {"field": "month_sort", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy", "labelPadding": 8},
    }
    tooltips = [
        {"field": "month_label", "type": "nominal", "title": "Month"},
        {"field": "active_fund", "type": "nominal", "title": "Fund"},
        {"field": "unit_price_eur", "type": "quantitative", "title": "Unit Price (€)", "format": ".3f"},
        {"field": "avg_cost_eur", "type": "quantitative", "title": "Avg Cost (€)", "format": ".3f"},
    ]

    layers = [
        {
            "data": {"values": line_rows},
            "mark": {"type": "line", "strokeWidth": 2.5},
            "encoding": {
                "x": x_enc,
                "y": {
                    "field": "price_eur",
                    "type": "quantitative",
                    "title": "€ / Unit",
                    "scale": {"zero": False},
                    "axis": {"format": ".2f"},
                },
                "color": {
                    "field": "metric",
                    "type": "nominal",
                    "scale": {
                        "domain": ["Unit Price (NAV)", "Avg Cost Basis"],
                        "range": ["#3b82f6", "#94a3b8"],
                    },
                    "legend": {"orient": "top", "direction": "horizontal", "title": None},
                },
                "strokeDash": {
                    "field": "metric",
                    "type": "nominal",
                    "scale": {
                        "domain": ["Unit Price (NAV)", "Avg Cost Basis"],
                        "range": [[1, 0], [5, 3]],
                    },
                    "legend": None,
                },
                "tooltip": tooltips,
            },
        }
    ]

    if fund_switches:
        sw_rows = []
        for sw in fund_switches:
            m_str = sw.get("month")
            if m_str in set(work["month"].tolist()):
                m_lbl = pd.to_datetime(m_str + "-01").strftime("%b %Y")
                sw_rows.append(
                    {
                        "month_label": m_lbl,
                        "switch_note": f"Switch: {sw.get('from_fund')} → {sw.get('to_fund')} (€{sw.get('amount', 0):,.0f})",
                    }
                )
        if sw_rows:
            layers.append(
                {
                    "data": {"values": sw_rows},
                    "mark": {"type": "rule", "color": "#f59e0b", "strokeDash": [4, 4], "strokeWidth": 1.8},
                    "encoding": {
                        "x": {"field": "month_label", "type": "nominal"},
                        "tooltip": [{"field": "switch_note", "type": "nominal", "title": "Fund Event"}],
                    },
                }
            )

    render_vega_chart(
        spec={"height": 340, "view": {"stroke": "transparent"}, "layer": layers},
        use_container_width=True,
    )


def render_pension_annual_scorecard(annual_df: pd.DataFrame, funds_df: pd.DataFrame | None = None):
    """Renders the Annual Pension Scorecard with green/red gain styling and active/historical fund summary."""
    if annual_df is None or annual_df.empty:
        st.info("No annual pension history available.")
        return

    def _pos_neg_css(val):
        try:
            if pd.notna(val):
                fval = float(val)
                if fval > 0:
                    return "color: #22c55e; font-weight: 600"
                if fval < 0:
                    return "color: #ef4444; font-weight: 600"
        except Exception:
            pass
        return ""

    cols = [
        "year",
        "employee_contrib",
        "employer_contrib",
        "total_contrib",
        "yoy_market_gain",
        "eoy_balance",
        "annual_return_pct",
        "eoy_unit_price_eur",
    ]
    view_df = annual_df[[c for c in cols if c in annual_df.columns]].copy()
    styled = (
        view_df.style.map(_pos_neg_css, subset=["yoy_market_gain", "annual_return_pct"])
        .format(
            {
                "employee_contrib": lambda v: f"€{round(float(v)):,.0f}",
                "employer_contrib": lambda v: f"€{round(float(v)):,.0f}",
                "total_contrib": lambda v: f"€{round(float(v)):,.0f}",
                "yoy_market_gain": lambda v: f"{round(float(v)):+,.0f} €",
                "eoy_balance": lambda v: f"€{round(float(v)):,.0f}",
                "annual_return_pct": lambda v: f"{float(v):+.1f}%",
                "eoy_unit_price_eur": lambda v: f"€{float(v):.3f}",
            }
        )
    )
    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        column_config={
            "year": st.column_config.TextColumn("Year", width="small"),
            "employee_contrib": st.column_config.NumberColumn("Employee", width="small"),
            "employer_contrib": st.column_config.NumberColumn("Employer Match", width="small"),
            "total_contrib": st.column_config.NumberColumn("Total Added", width="small"),
            "yoy_market_gain": st.column_config.NumberColumn("Market Gain / Loss", width="small"),
            "eoy_balance": st.column_config.NumberColumn("EOY Balance", width="small"),
            "annual_return_pct": st.column_config.NumberColumn(
                "Annual Return",
                help="Modified Dietz return: Market Gain / (Start Balance + 0.5 × Annual Contributions).",
                width="small",
            ),
            "eoy_unit_price_eur": st.column_config.NumberColumn("EOY NAV", width="small"),
        },
    )

    if funds_df is not None and not funds_df.empty:
        with st.expander("🏦 Fund Holdings & Switch History", expanded=False):
            st.dataframe(
                funds_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "fund": st.column_config.TextColumn("Fund", width="large"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "units_held": st.column_config.NumberColumn("Units Held", format="%.2f", width="small"),
                    "latest_price_eur": st.column_config.NumberColumn("Latest NAV (€)", format="€%.3f", width="small"),
                    "current_value": st.column_config.NumberColumn("Current Value (€)", format="euro", step=1, width="small"),
                    "direct_contributions": st.column_config.NumberColumn("Direct Contribs (€)", format="euro", step=1, width="small"),
                    "first_date": st.column_config.TextColumn("First Date", width="small"),
                    "last_date": st.column_config.TextColumn("Last Date", width="small"),
                },
            )


def render_pension_projection_chart(proj_df: pd.DataFrame):
    """
    Renders a stacked bar chart of projected pension pot (Starting Balance + Future Contributions
    + Compounding Growth) with an Inflation-Adjusted (Today's €) line overlay.
    """
    if proj_df is None or proj_df.empty:
        st.info("No projection data available.")
        return

    rows = []
    for _, r in proj_df.iterrows():
        yr = int(r["calendar_year"])
        shared = {
            "year": str(yr),
            "year_num": yr,
            "nominal_value": round(float(r["nominal_value"])),
            "real_value": round(float(r["real_value"])),
            "starting_balance": round(float(r["starting_balance"])),
            "future_contributions": round(float(r["future_contributions"])),
            "compounding_growth": round(float(r["compounding_growth"])),
            "monthly_income_real": round(float(r["monthly_income_real"])),
        }
        for s_name, order_idx, amt in [
            ("Starting Balance", 1, shared["starting_balance"]),
            ("Future Contributions", 2, shared["future_contributions"]),
            ("Compounding Growth", 3, shared["compounding_growth"]),
        ]:
            rows.append({**shared, "series": s_name, "stack_order": order_idx, "amount": amt})

    domain = ["Today's € (Real Value)", "Starting Balance", "Future Contributions", "Compounding Growth"]
    colors = ["#e52592", "#3b82f6", "#10b981", "#f59e0b"]
    x_enc = {
        "field": "year",
        "type": "nominal",
        "sort": {"field": "year_num", "op": "min", "order": "ascending"},
        "title": None,
        "axis": {"labelAngle": 0, "labelOverlap": "greedy"},
    }
    tooltips = [
        {"field": "year", "type": "nominal", "title": "Year"},
        {"field": "nominal_value", "type": "quantitative", "title": "Projected Nominal (€)", "format": ",.0f"},
        {"field": "real_value", "type": "quantitative", "title": "Today's € (Real)", "format": ",.0f"},
        {"field": "monthly_income_real", "type": "quantitative", "title": "Est. Monthly Income (Today's €)", "format": ",.0f"},
        {"field": "future_contributions", "type": "quantitative", "title": "Future Contributions (€)", "format": ",.0f"},
        {"field": "compounding_growth", "type": "quantitative", "title": "Compounding Growth (€)", "format": ",.0f"},
    ]

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": rows},
                "mark": {"type": "bar"},
                "encoding": {
                    "x": x_enc,
                    "y": {
                        "field": "amount",
                        "type": "quantitative",
                        "stack": "zero",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 60},
                    },
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": rows},
                "transform": [
                    {"filter": "datum.stack_order === 1"},
                    {"calculate": "'Today\\'s € (Real Value)'", "as": "real_series"},
                ],
                "mark": {"type": "line", "strokeWidth": 2.5, "strokeDash": [5, 3], "point": True, "color": "#e52592"},
                "encoding": {
                    "x": x_enc,
                    "y": {"field": "real_value", "type": "quantitative"},
                    "color": {
                        "field": "real_series",
                        "type": "nominal",
                        "scale": {"domain": domain, "range": colors},
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)



# ==============================================================================
# MORTGAGE & LIABILITIES ENHANCED RENDERING HELPERS
# ==============================================================================
def render_official_mortgage_metrics(kpis: dict):
    """Renders 4 crisp headline KPI cards for the Official Mortgage tab."""
    if not kpis:
        return

    cur_bal = float(kpis.get("current_balance", 0.0) or 0.0)
    start_bal = float(kpis.get("start_balance", 0.0) or 0.0)
    repaid_pct = float(kpis.get("repaid_pct", 0.0) or 0.0)
    ltv = kpis.get("ltv_pct")
    net_eq = kpis.get("net_equity")
    cur_pay = float(kpis.get("current_payment", 0.0) or 0.0)
    cur_rate = float(kpis.get("current_rate", 0.0) or 0.0)
    prin_share = float(kpis.get("current_principal_share_pct", 0.0) or 0.0)
    daily_int = float(kpis.get("daily_interest_eur", 0.0) or 0.0)
    prin_mo = float(kpis.get("current_principal_mo", 0.0) or 0.0)
    int_mo = float(kpis.get("current_interest_mo", 0.0) or 0.0)
    saved_int = float(kpis.get("interest_already_saved", 0.0) or 0.0)
    saved_yrs = float(kpis.get("years_already_saved", 0.0) or 0.0)
    base_payoff = str(kpis.get("baseline_payoff_date", "—"))
    payoff = str(kpis.get("payoff_date", "—"))
    rem_yrs = float(kpis.get("remaining_years", 0.0) or 0.0)
    rem_int = float(kpis.get("remaining_interest", 0.0) or 0.0)
    tot_int = float(kpis.get("total_projected_interest", 0.0) or 0.0)
    pre_cgt_eq = float(kpis.get("pre_cgt_equiv_pct", cur_rate) or cur_rate)
    crossover = str(kpis.get("crossover_month", "—"))

    m1, m2, m3, m4 = st.columns(4)

    bal_delta = (
        f"{ltv:.1f}% LTV · €{net_eq/1000.0:.0f}k equity"
        if (ltv is not None and net_eq is not None)
        else f"-{repaid_pct:.1f}% vs €{start_bal:,.0f}"
    )
    m1.metric(
        "Current Balance",
        f"€{cur_bal:,.0f}",
        delta=bal_delta,
        delta_color="off",
        help=(
            f"As of {kpis.get('as_of_month', '—')} · Repaid €{kpis.get('principal_paid', 0):,.0f} ({repaid_pct:.1f}%) "
            f"of €{start_bal:,.0f} initial principal. Interest paid to date: €{kpis.get('interest_paid', 0):,.0f}."
        ),
    )

    m2.metric(
        "Monthly Payment",
        f"€{cur_pay:,.0f}/mo",
        delta=f"{prin_share:.0f}% principal · €{daily_int:.0f}/day int",
        delta_color="off",
        help=(
            (f"Rate: {cur_rate:.2f}%. " if config.is_family_mode() else f"Rate: {cur_rate:.2f}% (≈ {pre_cgt_eq:.2f}% pre-33%-CGT investment equivalent). ")
            + f"Latest split: €{prin_mo:,.0f} principal / €{int_mo:,.0f} interest. "
            + f"Principal > Interest crossover: {crossover}."
        ),
    )

    m3.metric(
        "Interest Already Saved",
        f"€{saved_int:,.0f}",
        delta=f"-{saved_yrs:.1f} yrs vs {base_payoff}" if saved_yrs > 0 else "On original schedule",
        delta_color="normal" if saved_int > 0 else "off",
        help=(
            f"Savings already locked in by your higher monthly payment (€{cur_pay:,.2f} vs €{kpis.get('initial_payment', 0):,.2f}) "
            f"and lump sums compared to the original baseline contract."
        ),
    )

    m4.metric(
        "Projected Payoff",
        payoff,
        delta=f"{rem_yrs:.1f} yrs · €{rem_int/1000.0:.0f}k int left",
        delta_color="off",
        help=f"Remaining interest: €{rem_int:,.0f} | Total lifetime interest: €{tot_int:,.0f}.",
    )


def render_mortgage_balance_comparison_chart(
    comparison_df: pd.DataFrame,
    label_primary: str = "Official Trajectory",
    label_baseline: str = "Original Contract",
    primary_color: str = "#3b82f6",
):
    """Renders a Vega-Lite area+line comparison of two mortgage balance trajectories."""
    if comparison_df is None or comparison_df.empty:
        st.info("No mortgage schedule data available.")
        return

    work = comparison_df.copy().sort_values("month_str").reset_index(drop=True)
    if len(work) > 100:
        keep_idx = sorted(set(list(range(0, len(work), 3)) + [len(work) - 1]))
        work = work.iloc[keep_idx].reset_index(drop=True)

    rows = []
    for _, r in work.iterrows():
        m_str = str(r["month_str"])
        dt_str = f"{m_str}-01"
        p_val = round(float(r.get("official_balance", 0.0) or 0.0))
        b_val = round(float(r.get("baseline_balance", 0.0) or 0.0))
        shared = {
            "date": dt_str,
            "month": m_str,
            "primary_bal": p_val,
            "baseline_bal": b_val,
            "diff_bal": round(b_val - p_val),
        }
        rows.append({**shared, "series": label_primary, "balance": p_val})
        rows.append({**shared, "series": label_baseline, "balance": b_val})

    tooltips = [
        {"field": "month", "type": "nominal", "title": "Month"},
        {"field": "primary_bal", "type": "quantitative", "title": f"{label_primary} (€)", "format": ",.0f"},
        {"field": "baseline_bal", "type": "quantitative", "title": f"{label_baseline} (€)", "format": ",.0f"},
        {"field": "diff_bal", "type": "quantitative", "title": "Balance Ahead (€)", "format": "+,.0f"},
    ]

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "layer": [
            {
                "data": {"values": [r for r in rows if r["series"] == label_primary]},
                "mark": {
                    "type": "area",
                    "color": {
                        "gradient": "linear",
                        "stops": [
                            {"offset": 0, "color": "rgba(59, 130, 246, 0.22)"},
                            {"offset": 1, "color": "rgba(59, 130, 246, 0.02)"},
                        ],
                        "x1": 1,
                        "y1": 0,
                        "x2": 1,
                        "y2": 1,
                    },
                },
                "encoding": {
                    "x": {"field": "date", "type": "temporal", "title": None},
                    "y": {
                        "field": "balance",
                        "type": "quantitative",
                        "title": None,
                        "axis": {"format": ",.0f", "minExtent": 55},
                    },
                    "tooltip": tooltips,
                },
            },
            {
                "data": {"values": rows},
                "mark": {"type": "line", "strokeWidth": 2.5},
                "encoding": {
                    "x": {"field": "date", "type": "temporal", "title": None},
                    "y": {"field": "balance", "type": "quantitative"},
                    "color": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {
                            "domain": [label_primary, label_baseline],
                            "range": [primary_color, "#94a3b8"],
                        },
                        "legend": {"orient": "top", "direction": "horizontal", "title": None},
                    },
                    "strokeDash": {
                        "field": "series",
                        "type": "nominal",
                        "scale": {
                            "domain": [label_primary, label_baseline],
                            "range": [[1, 0], [5, 4]],
                        },
                        "legend": None,
                    },
                    "tooltip": tooltips,
                },
            },
        ],
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_mortgage_annual_split_chart(annual_df: pd.DataFrame):
    """Renders a stacked bar chart of Annual Principal Paid vs. Annual Interest Paid."""
    if annual_df is None or annual_df.empty:
        st.info("No annual mortgage schedule available.")
        return

    rows = []
    for _, r in annual_df.iterrows():
        yr = str(r["year"])
        prin = round(float(r.get("principal_paid", 0.0) or 0.0))
        intr = round(float(r.get("interest_paid", 0.0) or 0.0))
        tot = round(float(r.get("total_paid", 0.0) or 0.0))
        pshare = float(r.get("principal_share_pct", 0.0) or 0.0)
        shared = {
            "year": yr,
            "year_num": int(yr) if yr.isdigit() else 0,
            "total_paid": tot,
            "principal_paid": prin,
            "interest_paid": intr,
            "principal_share_pct": pshare,
        }
        rows.append({**shared, "component": "Principal (Equity)", "stack_order": 1, "amount": prin})
        rows.append({**shared, "component": "Interest Cost", "stack_order": 2, "amount": intr})

    spec = {
        "height": 340,
        "view": {"stroke": "transparent"},
        "data": {"values": rows},
        "mark": {"type": "bar", "cornerRadiusEnd": 2},
        "encoding": {
            "x": {
                "field": "year",
                "type": "nominal",
                "sort": {"field": "year_num", "op": "min", "order": "ascending"},
                "title": None,
                "axis": {"labelAngle": -45, "labelOverlap": "greedy"},
            },
            "y": {
                "field": "amount",
                "type": "quantitative",
                "stack": "zero",
                "title": None,
                "axis": {"format": ",.0f", "minExtent": 50},
            },
            "color": {
                "field": "component",
                "type": "nominal",
                "scale": {
                    "domain": ["Principal (Equity)", "Interest Cost"],
                    "range": ["#10b981", "#f43f5e"],
                },
                "legend": {"orient": "top", "direction": "horizontal", "title": None},
            },
            "order": {"field": "stack_order", "type": "quantitative", "sort": "ascending"},
            "tooltip": [
                {"field": "year", "type": "nominal", "title": "Year"},
                {"field": "total_paid", "type": "quantitative", "title": "Total Paid (€)", "format": ",.0f"},
                {"field": "principal_paid", "type": "quantitative", "title": "Principal (€)", "format": ",.0f"},
                {"field": "interest_paid", "type": "quantitative", "title": "Interest (€)", "format": ",.0f"},
                {"field": "principal_share_pct", "type": "quantitative", "title": "Principal Share (%)", "format": ".1f"},
            ],
        },
    }
    render_vega_chart(spec=spec, use_container_width=True)


def render_mortgage_milestones_and_schedules(
    milestones_df: pd.DataFrame,
    annual_df: pd.DataFrame,
    schedule_df: pd.DataFrame,
):
    """Renders Equity & LTV Milestones, Annual Amortization Scorecard, and Monthly Schedule tabs."""
    t_mile, t_ann, t_mo = st.tabs([
        "🎯 Equity & LTV Milestones",
        "📆 Annual Amortization Scorecard",
        "📋 Monthly Schedule Data",
    ])

    with t_mile:
        if milestones_df is None or milestones_df.empty:
            st.info("No milestone data available.")
        else:
            st.dataframe(
                milestones_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "milestone": st.column_config.TextColumn("Milestone", width="large"),
                    "target_balance": st.column_config.NumberColumn("Target Balance (€)", format="euro", step=1, width="small"),
                    "remaining_to_reach": st.column_config.NumberColumn("Remaining (€)", format="euro", step=1, width="small"),
                    "projected_date": st.column_config.TextColumn("Projected Month", width="small"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                },
            )

    with t_ann:
        if annual_df is None or annual_df.empty:
            st.info("No annual schedule available.")
        else:
            st.dataframe(
                annual_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "year": st.column_config.TextColumn("Year", width="small"),
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "total_paid": st.column_config.NumberColumn("Total Paid (€)", format="euro", step=1, width="small"),
                    "principal_paid": st.column_config.NumberColumn("Principal (€)", format="euro", step=1, width="small"),
                    "interest_paid": st.column_config.NumberColumn("Interest (€)", format="euro", step=1, width="small"),
                    "principal_share_pct": st.column_config.ProgressColumn(
                        "Principal %", format="%.1f%%", min_value=0.0, max_value=100.0, width="small"
                    ),
                    "eoy_balance": st.column_config.NumberColumn("EOY Balance (€)", format="euro", step=1, width="small"),
                    "eoy_ltv_pct": st.column_config.NumberColumn("EOY LTV %", format="%.1f%%", width="small"),
                },
            )

    with t_mo:
        if schedule_df is None or schedule_df.empty:
            st.info("No monthly schedule available.")
        else:
            df = schedule_df.copy()
            df["month"] = pd.to_datetime(df["month"])
            currency_cols = [
                "balance",
                "monthly_total_paid",
                "monthly_principal",
                "monthly_interest",
                "cumulative_principal",
                "cumulative_interest",
            ]
            format_dict = {col: "€{:,.2f}" for col in currency_cols if col in df.columns}
            st.dataframe(
                df.style.format(format_dict),
                use_container_width=True,
                hide_index=True,
                column_config={"month": st.column_config.DateColumn("Month", format="YYYY-MM")},
            )
