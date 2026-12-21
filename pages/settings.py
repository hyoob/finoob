import datetime
import os
import shutil
import tempfile

import streamlit as st

import config
import ui
from backend import i18n
from backend.infrastructure import db_client, storage_backend, user_context
from backend.services import settings_service

ui.init_page(i18n.t("nav.settings"))
st.title(i18n.t("page.settings.title"))

settings = settings_service.get_household_settings()

# --- 1. Language ---
st.subheader(i18n.t("settings.lang_section"))
lang_options = ["fr", "en"]
lang_labels = {"fr": "🇫🇷 Français", "en": "🇬🇧 English"}
cur_lang = settings.get("language", "en")
if cur_lang not in lang_options:
    cur_lang = "en"

chosen_lang = st.radio(
    i18n.t("settings.lang_section"),
    options=lang_options,
    index=lang_options.index(cur_lang),
    format_func=lambda code: lang_labels[code],
    horizontal=True,
    label_visibility="collapsed",
    help=i18n.t("settings.lang_help"),
)

target_lang_lbl = "Français" if chosen_lang == "fr" else "English"
if st.button(
    i18n.t("settings.translate_cats_btn", target=target_lang_lbl),
    help=i18n.t("settings.translate_cats_help"),
    key="translate_default_cats_btn",
):
    with st.spinner("..."):
        ok_t, msg_t = settings_service.translate_default_categories(chosen_lang)
    if ok_t:
        st.toast(msg_t, icon="✅")
        st.rerun()
    else:
        st.error(msg_t)

st.divider()

# --- 2. Enabled Modules ---
st.subheader(i18n.t("settings.modules_section"))
st.caption(i18n.t("settings.modules_help"))

m_col1, m_col2 = st.columns(2)
with m_col1:
    mod_property = st.checkbox(
        i18n.t("settings.mod_property"),
        value=bool(settings.get("module_property", False)),
    )
    mod_mortgage = st.checkbox(
        i18n.t("settings.mod_mortgage"),
        value=bool(settings.get("module_mortgage", False)),
    )
    mod_loans = st.checkbox(
        i18n.t("settings.mod_loans"),
        value=bool(settings.get("module_loans", False)),
    )
with m_col2:
    mod_pension = st.checkbox(
        i18n.t("settings.mod_pension"),
        value=bool(settings.get("module_pension", False)),
    )
    mod_stocks = st.checkbox(
        i18n.t("settings.mod_stocks"),
        value=bool(settings.get("module_stocks", False)),
    )

if st.button(i18n.t("settings.save_btn"), type="primary"):
    ok, msg = settings_service.save_household_settings(
        {
            "language": chosen_lang,
            "module_property": mod_property,
            "module_mortgage": mod_mortgage,
            "module_loans": mod_loans,
            "module_pension": mod_pension,
            "module_stocks": mod_stocks,
        }
    )
    if ok:
        st.toast(msg, icon="✅")
        st.rerun()
    else:
        st.error(msg)

st.divider()

# --- 3. Data & Backup ---
st.subheader(i18n.t("settings.backup_section"))
if config.is_family_mode():
    st.markdown(i18n.t("settings.backup_desc"))
    sync_info = storage_backend.get_sync_status()
    if sync_info.get("last_sync_utc"):
        st.caption(f"✅ {i18n.t('sidebar.drive_synced')}: `{sync_info['last_sync_utc']}`")

db_path = config.get_duckdb_path()
if db_path and os.path.exists(db_path):
    try:
        # Checkpoint and snapshot safely before handing bytes to download_button
        with user_context.get_db_lock(db_path):
            con = db_client._connect_duckdb(db_path)
            try:
                con.execute("CHECKPOINT;")
            finally:
                con.close()
            tmp_fd, tmp_snap = tempfile.mkstemp(suffix=".duckdb", prefix="finoob_dl_")
            os.close(tmp_fd)
            try:
                shutil.copy2(db_path, tmp_snap)
                with open(tmp_snap, "rb") as f:
                    db_bytes = f.read()
            finally:
                if os.path.exists(tmp_snap):
                    os.remove(tmp_snap)

        today_str = datetime.date.today().strftime("%Y-%m-%d")
        st.download_button(
            label=i18n.t("settings.download_btn"),
            data=db_bytes,
            file_name=f"finoob_export_{today_str}.duckdb",
            mime="application/octet-stream",
            use_container_width=False,
        )
        from backend.infrastructure import db_migrations
        _sch = db_migrations.get_db_schema_info(db_path)
        st.caption(
            f"Database schema: `v{_sch['schema_version']}`"
            + (f" · views `{_sch['views_checksum'][:8]}`" if _sch.get("views_checksum") else "")
        )
    except Exception as e:
        st.error(f"Could not prepare backup snapshot: {e}")
