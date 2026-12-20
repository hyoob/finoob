"""
Per-household settings stored inside `settings.dim_config` in each user's DuckDB.
Controls UI language (`en` / `fr`) and optional modular tabs (Property, Mortgage,
Loans, Pension, Stocks).
"""

import streamlit as st

import config
from backend import i18n
from backend.infrastructure import db_client, user_context

DEFAULT_PERSONAL_SETTINGS = {
    "language": "en",
    "module_property": True,
    "module_mortgage": True,
    "module_loans": True,
    "module_pension": True,
    "module_stocks": True,
    "onboarding_dismissed": True,
}

DEFAULT_FAMILY_SETTINGS = {
    "language": "en",
    "module_property": False,
    "module_mortgage": False,
    "module_loans": False,
    "module_pension": False,
    "module_stocks": False,
    "onboarding_dismissed": False,
}

BOOL_KEYS = {
    "module_property",
    "module_mortgage",
    "module_loans",
    "module_pension",
    "module_stocks",
    "onboarding_dismissed",
}


def _parse_val(key: str, raw_val: str):
    if key in BOOL_KEYS:
        return str(raw_val).strip().lower() in ("true", "1", "yes", "on")
    return str(raw_val or "").strip()


@st.cache_data(ttl=120, show_spinner=False)
def _load_settings_cached(cache_scope: str = "") -> dict:
    base = dict(DEFAULT_FAMILY_SETTINGS if config.is_family_mode() else DEFAULT_PERSONAL_SETTINGS)
    try:
        rows = db_client.run_query("SELECT key, value FROM settings.dim_config")
        for r in rows:
            k = str(r.get("key") or "").strip()
            if k in base:
                base[k] = _parse_val(k, r.get("value"))
    except Exception:
        pass
    return base


def get_household_settings() -> dict:
    """Returns the household's settings dict and synchronizes the active i18n language."""
    settings = dict(_load_settings_cached(cache_scope=config.get_cache_scope()))
    i18n.set_language(settings.get("language", "en"))
    return settings


def save_household_settings(updates: dict) -> tuple[bool, str]:
    """Upserts one or more settings into `settings.dim_config` and triggers cloud sync."""
    db_client._ensure_db_files()
    db_path = config.get_duckdb_path()
    try:
        with user_context.get_db_lock(db_path):
            con = db_client._connect_duckdb(db_path)
            try:
                con.execute("CREATE SCHEMA IF NOT EXISTS settings;")
                con.execute(
                    """
                    CREATE TABLE IF NOT EXISTS settings.dim_config (
                        key VARCHAR PRIMARY KEY,
                        value VARCHAR,
                        updated_at TIMESTAMP WITH TIME ZONE
                    )
                    """
                )
                for k, v in updates.items():
                    str_v = ("true" if v else "false") if isinstance(v, bool) else str(v)
                    con.execute(
                        """
                        INSERT INTO settings.dim_config (key, value, updated_at)
                        VALUES (?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT (key) DO UPDATE SET
                            value = EXCLUDED.value,
                            updated_at = EXCLUDED.updated_at
                        """,
                        [str(k), str_v],
                    )
            finally:
                con.close()

        if "language" in updates:
            i18n.set_language(updates["language"])

        _load_settings_cached.clear()
        db_client.backup_prod_db_to_gcs(reason="save_settings", background=False)
        return True, i18n.t("settings.saved_ok")
    except Exception as e:
        return False, str(e)
