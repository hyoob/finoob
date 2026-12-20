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


def translate_default_categories(target_lang: str) -> tuple[bool, str]:
    """
    Translates any of the 16 built-in starter categories between French and English
    across both `categories.dim_categories` (preserving spend_bucket & keyword rules)
    and `bank_transactions.transactions` (leaving custom categories untouched).
    Also translates default owner 'Commun' <-> 'Joint' if present without collision.
    """
    clean_lang = "fr" if str(target_lang or "en").strip().lower() == "fr" else "en"
    src_list = i18n.STARTER_CATEGORIES_EN if clean_lang == "fr" else i18n.STARTER_CATEGORIES_FR
    dst_list = i18n.STARTER_CATEGORIES_FR if clean_lang == "fr" else i18n.STARTER_CATEGORIES_EN
    mapping = {src_name: dst_name for (src_name, _), (dst_name, _) in zip(src_list, dst_list)}

    db_client._ensure_db_files()
    db_path = config.get_duckdb_path()
    cats_renamed = 0
    txs_updated = 0

    try:
        with user_context.get_db_lock(db_path):
            con = db_client._connect_duckdb(db_path)
            try:
                existing_cats = {
                    str(r[0])
                    for r in con.execute("SELECT category FROM categories.dim_categories").fetchall()
                    if r[0]
                }
                for old_name, new_name in mapping.items():
                    if old_name in existing_cats and new_name not in existing_cats:
                        con.execute(
                            "UPDATE categories.dim_categories SET category = ?, updated_at = CURRENT_TIMESTAMP WHERE category = ?",
                            [new_name, old_name],
                        )
                        existing_cats.discard(old_name)
                        existing_cats.add(new_name)
                        cats_renamed += 1

                    # Update any transactions tagged with old_name
                    cnt = con.execute(
                        "SELECT COUNT(*) FROM bank_transactions.transactions WHERE category = ?",
                        [old_name],
                    ).fetchone()[0]
                    if cnt > 0:
                        con.execute(
                            "UPDATE bank_transactions.transactions SET category = ?, last_updated = CURRENT_TIMESTAMP WHERE category = ?",
                            [new_name, old_name],
                        )
                        txs_updated += int(cnt)

                # Translate default owner Commun <-> Joint if present without conflict
                old_owner, new_owner = ("Joint", "Commun") if clean_lang == "fr" else ("Commun", "Joint")
                existing_owners = {
                    str(r[0])
                    for r in con.execute("SELECT owner_name FROM accounts.dim_owners").fetchall()
                    if r[0]
                }
                if old_owner in existing_owners and new_owner not in existing_owners:
                    con.execute(
                        "UPDATE accounts.dim_owners SET owner_name = ?, updated_at = CURRENT_TIMESTAMP WHERE owner_name = ?",
                        [new_owner, old_owner],
                    )
                    con.execute(
                        "UPDATE accounts.dim_accounts SET owner = ?, updated_at = CURRENT_TIMESTAMP WHERE owner = ?",
                        [new_owner, old_owner],
                    )
            finally:
                con.close()

        db_client.update_net_worth_table()
        st.cache_data.clear()
        for k in ("manage_cats", "manage_cat_buckets", "manage_cats_snapshot", "editor_df", "editor_all_df"):
            try:
                st.session_state.pop(k, None)
            except Exception:
                pass
        db_client.backup_prod_db_to_gcs(reason="translate_categories", background=False)
        lang_lbl = "Français" if clean_lang == "fr" else "English"
        return True, i18n.t(
            "settings.translate_cats_done",
            lang=clean_lang,
            cats=cats_renamed,
            txs=txs_updated,
            target=lang_lbl,
        )
    except Exception as e:
        return False, str(e)
