from collections.abc import Mapping
import os
import streamlit as st


def _safe_secret_get(key, default=None):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


# --- Application Mode ---
# `personal`      : Single-user local DuckDB (`data/finoob.duckdb` & `finoob_dev.duckdb`) + GCS/BQ backup
# `family_gdrive` : Multi-user stateless web app with Google OAuth + per-user Google Drive (`Finoob/finoob.duckdb`)
FINOOB_MODE = (
    os.environ.get("FINOOB_MODE")
    or _safe_secret_get("finoob_mode")
    or "personal"
).strip().lower()
if FINOOB_MODE not in ("personal", "family_gdrive"):
    FINOOB_MODE = "personal"


def get_mode() -> str:
    return FINOOB_MODE


def is_family_mode() -> bool:
    return FINOOB_MODE == "family_gdrive"


# --- Environment ---
# Priority:
# 1. In `family_gdrive` mode: always 'prod' (no DEV/PROD switcher exposed)
# 2. Runtime session override (`st.session_state["active_environment"]` from sidebar switcher)
# 3. OS environment variable (`FINOOB_ENV=prod` or `FINOOB_ENV=dev`)
# 4. `.streamlit/secrets.toml` (`environment = "dev"` or `"prod"`)
if is_family_mode():
    DEFAULT_ENV = "prod"
else:
    DEFAULT_ENV = (os.environ.get("FINOOB_ENV") or _safe_secret_get("environment") or "").strip().lower()
    if DEFAULT_ENV not in ["dev", "prod"]:
        st.error(
            f"🚨 CONFIG ERROR: Environment must be 'dev' or 'prod' (via FINOOB_ENV or secrets.toml). Got: '{DEFAULT_ENV}'"
        )
        st.stop()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
BRANDING_DIR = os.path.join(BASE_DIR, "assets", "branding")
APP_ICON_PATH = os.path.join(BRANDING_DIR, "finoob-icon.png")
APP_LOGO_PATH = os.path.join(BRANDING_DIR, "finoob-logo-badge.png")
DUCKDB_PROD_PATH = os.path.join(DATA_DIR, "finoob.duckdb")
DUCKDB_DEV_PATH = os.path.join(DATA_DIR, "finoob_dev.duckdb")
CLOUD_SYNC_STATUS_PATH = os.path.join(DATA_DIR, "cloud_sync_status.json")
SHM_BASE_DIR = "/dev/shm/finoob" if os.path.isdir("/dev/shm") else os.path.join(DATA_DIR, "sessions")

# --- Database & Cloud Backup Configuration ---
_gcp_sa = _safe_secret_get("gcp_service_account", {}) or {}
_bq_cfg = _safe_secret_get("bigquery", {}) or {}
_stocks_cfg = _safe_secret_get("stocks", {}) or {}
_analytics_cfg = _safe_secret_get("analytics", {}) or {}
BQ_PROJECT_ID = _gcp_sa.get("project_id", "finoob") if isinstance(_gcp_sa, Mapping) else "finoob"
GCS_BACKUP_BUCKET = _bq_cfg.get("gcs_backup_bucket", "") if isinstance(_bq_cfg, Mapping) else ""
DEV_DATASET_ID = "dev"

# Production vs. Dev Sandbox Table IDs (all dev sandbox tables live in `finoob.dev.*`)
TRANSACTIONS_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.bank_transactions.transactions"
TRANSACTIONS_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.transactions"

ACCOUNTS_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.accounts.dim_accounts"
ACCOUNTS_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_accounts"

OWNERS_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.accounts.dim_owners"
OWNERS_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_owners"

CATEGORIES_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.categories.dim_categories"
CATEGORIES_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_categories"

LOANS_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.assets.dim_loans"
LOANS_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_loans"

PROPERTY_ASSETS_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.assets.dim_property_assets"
PROPERTY_ASSETS_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_property_assets"

MORTGAGE_PROD_TABLE_ID = f"{BQ_PROJECT_ID}.liabilities.dim_mortgage_terms"
MORTGAGE_DEV_TABLE_ID = f"{BQ_PROJECT_ID}.{DEV_DATASET_ID}.dim_mortgage_terms"

# Shared Reporting & External Views
NET_WORTH_DATASET_ID = "reporting"
NET_WORTH_PROCEDURE = f"{BQ_PROJECT_ID}.{NET_WORTH_DATASET_ID}.sp_refresh_net_worth"
NET_WORTH_TABLE_ID = f"{BQ_PROJECT_ID}.{NET_WORTH_DATASET_ID}.table_net_worth"
MONTHLY_FINANCE_VIEW_ID = f"{BQ_PROJECT_ID}.{NET_WORTH_DATASET_ID}.view_monthly_finance"
YEARLY_FINANCE_VIEW_ID = f"{BQ_PROJECT_ID}.{NET_WORTH_DATASET_ID}.view_yearly_finance"
MORTGAGE_SCHEDULE_VIEW_ID = f"{BQ_PROJECT_ID}.liabilities.view_mortgage_full_schedule"
LOAN_RECEIVABLES_VIEW_ID = f"{BQ_PROJECT_ID}.assets.view_loan_receivables"
PENSION_MONTHLY_VIEW_ID = f"{BQ_PROJECT_ID}.assets.view_pension_monthly"
PENSION_RAW_TABLE_ID = f"{BQ_PROJECT_ID}.assets.raw_pension_gsheet"
STOCKS_TABLE_ID = f"{BQ_PROJECT_ID}.assets.stocks"
SETTINGS_TABLE_ID = f"{BQ_PROJECT_ID}.settings.dim_config"
STOCK_TICKER = (
    os.environ.get("FINOOB_STOCK_TICKER")
    or (_stocks_cfg.get("ticker") if isinstance(_stocks_cfg, Mapping) else None)
    or "STOCK"
).strip().upper()
CGT_RATE_PCT = float(
    os.environ.get("FINOOB_CGT_RATE_PCT")
    or (_stocks_cfg.get("cgt_rate_pct") if isinstance(_stocks_cfg, Mapping) else None)
    or 30.0
)
CGT_ANNUAL_EXEMPTION_EUR = float(
    os.environ.get("FINOOB_CGT_ANNUAL_EXEMPTION_EUR")
    or (_stocks_cfg.get("cgt_annual_exemption_eur") if isinstance(_stocks_cfg, Mapping) else None)
    or 0.0
)
CAPITAL_LENDING_EXTRA_LABELS = tuple(
    str(x).strip()
    for x in (_analytics_cfg.get("capital_expense_labels", []) if isinstance(_analytics_cfg, Mapping) else [])
    if str(x).strip()
)


def get_csv_parser_aliases() -> dict[str, str]:
    """Returns optional private CSV bank-key -> format-key aliases from secrets.toml."""
    cfg = _safe_secret_get("csv_parsers", {}) or {}
    aliases = cfg.get("aliases", {}) if isinstance(cfg, Mapping) else {}
    if not isinstance(aliases, Mapping):
        return {}
    return {str(k).strip().lower(): str(v).strip().lower() for k, v in aliases.items() if str(k).strip() and str(v).strip()}


def get_enable_banking_presets() -> dict[str, dict[str, str]]:
    """Returns optional private Open Banking legacy bank-key presets from secrets.toml."""
    eb = _safe_secret_get("enable_banking", {}) or {}
    presets = eb.get("bank_presets", {}) if isinstance(eb, Mapping) else {}
    if not isinstance(presets, Mapping):
        return {}
    out: dict[str, dict[str, str]] = {}
    for k, v in presets.items():
        if isinstance(v, Mapping) and v.get("name") and v.get("country"):
            out[str(k).strip().lower()] = {
                "name": str(v["name"]).strip(),
                "country": str(v["country"]).strip().upper(),
            }
    return out


def get_value_date_banks() -> tuple[str, ...]:
    """Returns optional lowercase bank keys whose statements should prefer value_date over booking_date."""
    eb = _safe_secret_get("enable_banking", {}) or {}
    raw = eb.get("value_date_banks", []) if isinstance(eb, Mapping) else []
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(x).strip().lower() for x in raw if str(x).strip())


def get_active_env() -> str:
    """Returns active environment ('dev' or 'prod') from session_state (always 'prod' in family mode)."""
    if is_family_mode():
        return "prod"
    try:
        active = st.session_state.get("active_environment")
        if active in ("dev", "prod"):
            return active
    except Exception:
        pass
    return DEFAULT_ENV


def set_environment(env):
    """Updates active environment ('dev' or 'prod') and rebinds all mutable table constants."""
    global ENV, ACCOUNTS_TABLE_ID, OWNERS_TABLE_ID, CATEGORIES_TABLE_ID, LOANS_TABLE_ID, PROPERTY_ASSETS_TABLE_ID, MORTGAGE_TABLE_ID
    if is_family_mode():
        target = "prod"
    else:
        target = str(env or DEFAULT_ENV).strip().lower()
        if target not in ("dev", "prod"):
            target = DEFAULT_ENV
    ENV = target
    try:
        st.session_state["active_environment"] = ENV
    except Exception:
        pass
    ACCOUNTS_TABLE_ID = ACCOUNTS_DEV_TABLE_ID if ENV == "dev" else ACCOUNTS_PROD_TABLE_ID
    OWNERS_TABLE_ID = OWNERS_DEV_TABLE_ID if ENV == "dev" else OWNERS_PROD_TABLE_ID
    CATEGORIES_TABLE_ID = CATEGORIES_DEV_TABLE_ID if ENV == "dev" else CATEGORIES_PROD_TABLE_ID
    LOANS_TABLE_ID = LOANS_DEV_TABLE_ID if ENV == "dev" else LOANS_PROD_TABLE_ID
    PROPERTY_ASSETS_TABLE_ID = PROPERTY_ASSETS_DEV_TABLE_ID if ENV == "dev" else PROPERTY_ASSETS_PROD_TABLE_ID
    MORTGAGE_TABLE_ID = MORTGAGE_DEV_TABLE_ID if ENV == "dev" else MORTGAGE_PROD_TABLE_ID
    return ENV


def sync_environment():
    """Synchronizes module-level environment and table pointers with st.session_state."""
    return set_environment(get_active_env())


def get_table_id():
    return TRANSACTIONS_DEV_TABLE_ID if get_active_env() == "dev" else TRANSACTIONS_PROD_TABLE_ID


def get_duckdb_path():
    from backend.infrastructure import user_context

    return user_context.get_current_context().db_path


def get_active_user_id() -> str:
    from backend.infrastructure import user_context

    return user_context.get_current_context().user_id


def get_cache_scope() -> str:
    from backend.infrastructure import user_context

    return user_context.get_cache_scope()


# Initialize module-level variables on import
sync_environment()
