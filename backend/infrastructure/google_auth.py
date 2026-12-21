"""
Google OAuth 2.0 authentication, RAM-only session store (`/dev/shm`), signed
session cookies (`finoob_sid`), and Google Drive sync lifecycle for Finoob
Family Mode (`FINOOB_MODE=family_gdrive`).
"""

from dataclasses import dataclass, field
import datetime
from datetime import timezone
import hashlib
import hmac
import json
import os
import secrets
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import streamlit as st

import config
from backend import i18n
from backend.infrastructure import (
    db_client,
    duckdb_schema,
    gdrive_client,
    storage_backend,
    user_context,
)

STOCKLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
STOCKLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
STOCKLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
STOCKLE_SCOPES = (
    "openid "
    "https://www.googleapis.com/auth/userinfo.email "
    "https://www.googleapis.com/auth/userinfo.profile "
    "https://www.googleapis.com/auth/drive.file"
)

COOKIE_NAME = "finoob_sid"
SESSION_IDLE_TIMEOUT_SEC = 60 * 60  # 60 minutes inactivity -> purge /dev/shm file
COOKIE_MAX_AGE_SEC = 8 * 60 * 60    # 8 hours browser cookie lifetime
OAUTH_STATE_TTL_SEC = 10 * 60       # 10 minutes CSRF state TTL


@dataclass
class FamilySession:
    sid: str
    user_id: str
    email: str
    display_name: str
    access_token: str
    refresh_token: str
    token_expires_at: float
    db_path: str
    drive_folder_id: str = ""
    drive_file_id: str = ""
    drive_revision_id: str = ""
    needs_initial_setup: bool = False
    last_activity_ts: float = field(default_factory=time.time)
    sync_status: dict = field(default_factory=dict)
    conflict_pending: bool = False
    conflict_message: str = ""


_SESSIONS_LOCK = threading.RLock()
_SESSIONS: dict[str, FamilySession] = {}
_OAUTH_STATES: dict[str, float] = {}
_SWEEPER_STARTED = False


def _get_oauth_config() -> dict:
    raw = config._safe_secret_get("google_oauth", {}) or {}
    client_id = str(os.environ.get("FINOOB_STOCKLE_CLIENT_ID") or raw.get("client_id") or "").strip()
    client_secret = str(os.environ.get("FINOOB_STOCKLE_CLIENT_SECRET") or raw.get("client_secret") or "").strip()
    redirect_uri = str(
        os.environ.get("FINOOB_STOCKLE_REDIRECT_URI") or raw.get("redirect_uri") or "http://localhost:8501"
    ).strip()

    env_emails = os.environ.get("FINOOB_ALLOWED_EMAILS")
    if env_emails:
        allowed_list = [e.strip().lower() for e in env_emails.split(",") if e.strip()]
    else:
        raw_allowed = raw.get("allowed_emails") or []
        allowed_list = [str(e).strip().lower() for e in raw_allowed if str(e).strip()]

    cookie_secret = str(raw.get("cookie_secret") or client_secret or "finoob-ephemeral-key").encode("utf-8")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "allowed_emails": set(allowed_list),
        "cookie_secret": cookie_secret,
    }


def _sign_sid(sid: str, secret_key: bytes) -> str:
    sig = hmac.new(secret_key, sid.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{sid}.{sig}"


def _verify_cookie_token(token: str, secret_key: bytes) -> str | None:
    if not token or "." not in token:
        return None
    sid, sig = token.rsplit(".", 1)
    expected = hmac.new(secret_key, sid.encode("utf-8"), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return sid
    return None


def _inject_cookie_js(value: str | None, max_age: int = COOKIE_MAX_AGE_SEC) -> None:
    """Sets or clears the `finoob_sid` cookie in the parent browser window via a zero-height iframe."""
    if value is None:
        cookie_expr = f'"{COOKIE_NAME}=; Path=/; Max-Age=0; SameSite=Lax"'
    else:
        safe_val = value.replace('"', "")
        cookie_expr = (
            f'"{COOKIE_NAME}={safe_val}; Path=/; Max-Age={int(max_age)}; SameSite=Lax"'
            ' + (window.parent.location.protocol === "https:" ? "; Secure" : "")'
        )
    st.components.v1.html(
        f"""
        <script>
        (function() {{
            try {{
                window.parent.document.cookie = {cookie_expr};
                if (window.frameElement) {{
                    window.frameElement.style.display = "none";
                    window.frameElement.style.height = "0px";
                }}
            }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
    )


def _remove_db_files(db_path: str) -> None:
    """Securely deletes the RAM-only DuckDB file and any WAL/temp sidecars."""
    if not db_path:
        return
    for suffix in ("", ".wal", ".tmp"):
        p = f"{db_path}{suffix}"
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass


def _start_sweeper_if_needed() -> None:
    global _SWEEPER_STARTED
    with _SESSIONS_LOCK:
        if _SWEEPER_STARTED:
            return
        _SWEEPER_STARTED = True

    def _sweep_loop():
        while True:
            time.sleep(300)
            now = time.time()
            expired_sids = []
            with _SESSIONS_LOCK:
                for sid, sess in list(_SESSIONS.items()):
                    if now - sess.last_activity_ts > SESSION_IDLE_TIMEOUT_SEC:
                        expired_sids.append((sid, sess.db_path))
                for sid, _ in expired_sids:
                    _SESSIONS.pop(sid, None)
                # Also prune expired OAuth states
                for st_key, ts in list(_OAUTH_STATES.items()):
                    if now - ts > OAUTH_STATE_TTL_SEC:
                        _OAUTH_STATES.pop(st_key, None)
            for _, db_p in expired_sids:
                _remove_db_files(db_p)

    t = threading.Thread(target=_sweep_loop, daemon=True)
    t.start()


def _create_oauth_state() -> str:
    state = f"gauth:{secrets.token_urlsafe(24)}"
    with _SESSIONS_LOCK:
        _OAUTH_STATES[state] = time.time()
    return state


def _consume_oauth_state(state: str) -> bool:
    if not state or not state.startswith("gauth:"):
        return False
    now = time.time()
    with _SESSIONS_LOCK:
        ts = _OAUTH_STATES.pop(state, None)
    return ts is not None and (now - ts) <= OAUTH_STATE_TTL_SEC


def build_google_login_url() -> str:
    cfg = _get_oauth_config()
    state = _create_oauth_state()
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": STOCKLE_SCOPES,
        "access_type": "offline",
        "prompt": "consent select_account",
        "state": state,
    }
    return f"{STOCKLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _exchange_code_for_tokens(code: str) -> dict:
    cfg = _get_oauth_config()
    payload = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": cfg["redirect_uri"],
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        STOCKLE_TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _refresh_access_token(sess: FamilySession) -> str:
    if not sess.refresh_token:
        raise gdrive_client.DriveAuthExpiredError("No refresh token available; please sign in again.")
    cfg = _get_oauth_config()
    payload = urllib.parse.urlencode(
        {
            "refresh_token": sess.refresh_token,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        STOCKLE_TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            tok = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise gdrive_client.DriveAuthExpiredError(f"Token refresh failed (HTTP {e.code}).") from e
    sess.access_token = str(tok["access_token"])
    sess.token_expires_at = time.time() + int(tok.get("expires_in", 3500))
    return sess.access_token


def _ensure_valid_access_token(sess: FamilySession) -> str:
    if time.time() >= sess.token_expires_at - 120:
        return _refresh_access_token(sess)
    return sess.access_token


def _fetch_userinfo(access_token: str) -> dict:
    req = urllib.request.Request(
        STOCKLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _build_session_db_path(sid: str) -> str:
    os.makedirs(config.SHM_BASE_DIR, mode=0o700, exist_ok=True)
    digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:24]
    return os.path.join(config.SHM_BASE_DIR, f"finoob_{digest}.duckdb")


def sync_session_to_drive(
    sess: FamilySession,
    reason: str = "write",
    background: bool = False,
    force_overwrite: bool = False,
) -> tuple[bool, str]:
    """
    Safely checkpoints the session's RAM-only DuckDB file, copies a consistent
    snapshot, and uploads it to the user's `Finoob/finoob.duckdb` on Google Drive.
    """
    if not sess or not sess.db_path or not os.path.exists(sess.db_path):
        return False, "No active session database to sync."

    def _do_upload() -> tuple[bool, str]:
        os.makedirs(config.SHM_BASE_DIR, mode=0o700, exist_ok=True)
        tmp_fd, tmp_snap = tempfile.mkstemp(suffix=".duckdb", prefix="finoob_up_", dir=config.SHM_BASE_DIR)
        os.close(tmp_fd)
        try:
            os.chmod(tmp_snap, 0o600)
            with user_context.get_db_lock(sess.db_path):
                con = db_client._connect_duckdb(sess.db_path)
                try:
                    con.execute("CHECKPOINT;")
                finally:
                    con.close()
                shutil.copy2(sess.db_path, tmp_snap)

            token = _ensure_valid_access_token(sess)
            if not sess.drive_folder_id:
                sess.drive_folder_id = gdrive_client.find_or_create_folder(token, "Finoob")

            try:
                meta = gdrive_client.upload_db_file(
                    access_token=token,
                    folder_id=sess.drive_folder_id,
                    src_path=tmp_snap,
                    file_id=sess.drive_file_id or None,
                    expected_revision_id=sess.drive_revision_id or None,
                    filename="finoob.duckdb",
                    force_overwrite=force_overwrite,
                )
            except gdrive_client.DriveAuthExpiredError:
                token = _refresh_access_token(sess)
                meta = gdrive_client.upload_db_file(
                    access_token=token,
                    folder_id=sess.drive_folder_id,
                    src_path=tmp_snap,
                    file_id=sess.drive_file_id or None,
                    expected_revision_id=sess.drive_revision_id or None,
                    filename="finoob.duckdb",
                    force_overwrite=force_overwrite,
                )

            sess.drive_file_id = str(meta.get("id") or sess.drive_file_id)
            sess.drive_revision_id = str(meta.get("headRevisionId") or sess.drive_revision_id)
            sess.conflict_pending = False
            sess.conflict_message = ""
            now_utc = datetime.datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            sess.sync_status = {
                "status": "ok",
                "backend": "google_drive",
                "last_sync_utc": now_utc,
                "reason": reason,
            }
            return True, f"Saved to Google Drive ({now_utc})"
        except gdrive_client.DriveConflictError as ce:
            sess.conflict_pending = True
            sess.conflict_message = str(ce)
            sess.sync_status = {"status": "error", "backend": "google_drive", "error": "Conflict detected"}
            return False, str(ce)
        except Exception as e:
            sess.sync_status = {"status": "error", "backend": "google_drive", "error": str(e)}
            return False, str(e)
        finally:
            if os.path.exists(tmp_snap):
                try:
                    os.remove(tmp_snap)
                except Exception:
                    pass

    if background:
        t = threading.Thread(target=_do_upload, daemon=True)
        t.start()
        return True, "Syncing to Google Drive..."
    return _do_upload()


def _run_family_db_migrations(sess: FamilySession) -> dict:
    """
    Runs versioned schema migrations & canonical SQL view refreshes on a newly
    downloaded family DB. Before any schema version bump, uploads a timestamped
    safety backup into the user's `Finoob/` Drive folder; after any upgrade or
    view refresh, syncs the updated DB straight back to Google Drive.
    """
    from backend.infrastructure import db_migrations

    if not sess or not sess.db_path or not os.path.exists(sess.db_path):
        return {"changed": False}

    db_migrations.clear_migrated_cache(sess.db_path)

    def _pre_upgrade_drive_backup(db_path: str, from_ver: int, to_ver: int) -> None:
        token = _ensure_valid_access_token(sess)
        if not sess.drive_folder_id:
            sess.drive_folder_id = gdrive_client.find_or_create_folder(token, "Finoob")
        ts = datetime.datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_name = f"finoob_pre_migration_v{to_ver}_{ts}.duckdb"
        gdrive_client.upload_db_file(
            access_token=token,
            folder_id=sess.drive_folder_id,
            src_path=db_path,
            file_id=None,
            filename=backup_name,
            force_overwrite=True,
        )

    res = db_migrations.migrate_db(sess.db_path, pre_upgrade_backup_cb=_pre_upgrade_drive_backup)
    if res.get("changed"):
        reason = (
            f"schema_migration_v{res.get('to_version', 0)}"
            if res.get("applied_migrations")
            else "views_refreshed"
        )
        sync_session_to_drive(sess, reason=reason, background=False)
    return res


def reload_session_from_drive(sess: FamilySession) -> tuple[bool, str]:
    """Re-downloads the latest `Finoob/finoob.duckdb` from Drive into `/dev/shm`."""
    try:
        token = _ensure_valid_access_token(sess)
        if not sess.drive_folder_id:
            sess.drive_folder_id = gdrive_client.find_or_create_folder(token, "Finoob")
        meta = gdrive_client.find_db_file(token, sess.drive_folder_id, "finoob.duckdb")
        if not meta:
            return False, "No finoob.duckdb found in Google Drive."
        with user_context.get_db_lock(sess.db_path):
            gdrive_client.download_db_file(token, meta["id"], sess.db_path)
        sess.drive_file_id = str(meta["id"])
        sess.drive_revision_id = str(meta.get("headRevisionId") or "")
        sess.conflict_pending = False
        sess.conflict_message = ""
        sess.sync_status = {
            "status": "ok",
            "backend": "google_drive",
            "last_sync_utc": datetime.datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "reason": "reloaded_from_drive",
        }
        _run_family_db_migrations(sess)
        st.cache_data.clear()
        return True, "Reloaded latest version from Google Drive."
    except Exception as e:
        return False, str(e)


def destroy_session(sid: str | None) -> None:
    """Deletes an active family session from RAM and wipes its `/dev/shm` DB file."""
    if not sid:
        return
    with _SESSIONS_LOCK:
        sess = _SESSIONS.pop(sid, None)
    if sess:
        _remove_db_files(sess.db_path)
    user_context.clear_current_context()


def _get_session_by_cookie_or_state() -> FamilySession | None:
    cfg = _get_oauth_config()
    sid = st.session_state.get("finoob_active_sid")
    if not sid:
        try:
            raw_cookie = st.context.cookies.get(COOKIE_NAME)
        except Exception:
            raw_cookie = None
        if raw_cookie:
            sid = _verify_cookie_token(str(raw_cookie), cfg["cookie_secret"])
            if sid:
                st.session_state["finoob_active_sid"] = sid

    if not sid:
        return None
    with _SESSIONS_LOCK:
        sess = _SESSIONS.get(sid)
    if sess is None:
        st.session_state.pop("finoob_active_sid", None)
        return None
    sess.last_activity_ts = time.time()
    return sess


def _bind_session_runtime(sess: FamilySession) -> None:
    """Binds `UserContext` and `storage_backend` hooks for the active family session."""
    ctx = user_context.UserContext(
        mode="family_gdrive",
        user_id=sess.user_id,
        email=sess.email,
        display_name=sess.display_name,
        db_path=sess.db_path,
        env="prod",
        session_id=sess.sid,
        drive_folder_id=sess.drive_folder_id,
        drive_file_id=sess.drive_file_id,
        drive_revision_id=sess.drive_revision_id,
    )
    user_context.set_current_context(ctx)

    def _sync_hook(reason: str, background: bool) -> tuple[bool, str]:
        return sync_session_to_drive(sess, reason=reason, background=False)

    def _status_hook() -> dict:
        return dict(sess.sync_status)

    storage_backend.register_family_hooks(sync_hook=_sync_hook, status_hook=_status_hook)


def _render_login_screen(error_msg: str | None = None) -> None:
    import ui

    st.set_page_config(layout="centered", page_title="Finoob", page_icon=ui.get_page_icon())
    ui.inject_brand_css()

    _, center_col, _ = st.columns([0.5, 3.0, 0.5])
    with center_col:
        with st.container(border=True):
            top_l, top_r = st.columns([3.0, 1.2])
            with top_l:
                ui.render_brand_header(i18n.t("auth.title"))
            with top_r:
                cur = i18n.get_language()
                chosen = st.segmented_control(
                    "Language",
                    options=["fr", "en"],
                    default=cur if cur in ("fr", "en") else "fr",
                    format_func=lambda c: "FR" if c == "fr" else "EN",
                    label_visibility="collapsed",
                    key="login_lang_toggle",
                ) or cur
                if chosen != cur:
                    i18n.set_language(chosen)
                    st.rerun()

            st.caption(i18n.t("auth.subtitle"))
            st.info(i18n.t("auth.privacy_note"), icon=":material/lock:")

            if error_msg:
                st.error(error_msg, icon=":material/error:")

            cfg = _get_oauth_config()
            if not cfg["client_id"] or not cfg["client_secret"]:
                st.error("Google OAuth client credentials are not configured on this server.")
                return

            login_url = build_google_login_url()
            st.link_button(
                i18n.t("auth.sign_in_btn"),
                url=login_url,
                type="primary",
                icon=":material/login:",
                use_container_width=True,
            )


def flush_pending_cookie() -> None:
    """Injects any pending signed `finoob_sid` cookie AFTER `st.set_page_config`."""
    pending_cookie = st.session_state.pop("finoob_set_cookie_token", None)
    if pending_cookie:
        _inject_cookie_js(pending_cookie)


def render_conflict_banner_if_needed() -> None:
    """Renders the Drive revision conflict resolution banner AFTER `st.set_page_config`."""
    sess = _get_session_by_cookie_or_state()
    if not sess or not sess.conflict_pending:
        return
    with st.container(border=True):
        st.warning(f"⚠️ {i18n.t('auth.conflict_warning')}")
        cc1, cc2 = st.columns(2)
        if cc1.button(i18n.t("auth.reload_from_drive"), type="primary", use_container_width=True):
            ok, msg = reload_session_from_drive(sess)
            if ok:
                st.toast(msg, icon="✅")
                st.rerun()
            else:
                st.error(msg)
        if cc2.button(i18n.t("auth.overwrite_drive"), use_container_width=True):
            ok, msg = sync_session_to_drive(sess, reason="force_overwrite", background=False, force_overwrite=True)
            if ok:
                st.toast(msg, icon="✅")
                st.rerun()
            else:
                st.error(msg)


def _render_first_time_setup(sess: FamilySession) -> None:
    import ui

    st.set_page_config(layout="centered", page_title="Finoob", page_icon=ui.get_page_icon())
    ui.inject_brand_css()
    flush_pending_cookie()

    _, center_col, _ = st.columns([0.4, 3.2, 0.4])
    with center_col:
        with st.container(border=True):
            ui.render_brand_header(i18n.t("auth.first_time_title"))
            st.caption(f"{sess.display_name or sess.email}")
            st.markdown(i18n.t("auth.first_time_desc"))

            chosen_lang = st.segmented_control(
                "Language / Langue",
                options=["fr", "en"],
                default=i18n.get_language() if i18n.get_language() in ("fr", "en") else "fr",
                format_func=lambda c: "Français" if c == "fr" else "English",
                key="first_time_lang_choice",
            ) or "fr"
            i18n.set_language(chosen_lang)

            st.write("")
            if st.button(
                i18n.t("auth.create_db_btn"),
                type="primary",
                icon=":material/arrow_forward:",
                use_container_width=True,
            ):
                with st.spinner("Creating your private database in Google Drive..."):
                    duckdb_schema.init_empty_db(sess.db_path, language=chosen_lang)
                    ok, msg = sync_session_to_drive(sess, reason="initial_setup", background=False, force_overwrite=True)
                if ok:
                    sess.needs_initial_setup = False
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.error(f"Could not upload initial database to Google Drive: {msg}")


def ensure_authenticated_family_session() -> bool:
    """
    Gatekeeper called at the top of `app.py` when `FINOOB_MODE=family_gdrive`.
    Returns True when a valid family session + `/dev/shm` DB is bound and ready.
    Returns False (after rendering login / setup screen) otherwise.
    """
    _start_sweeper_if_needed()
    cfg = _get_oauth_config()

    # 1. Handle explicit Sign Out
    if st.session_state.pop("finoob_trigger_logout", False):
        old_sid = st.session_state.pop("finoob_active_sid", None)
        destroy_session(old_sid)
        st.session_state.pop("dashboard_analytics_bundle", None)
        _render_login_screen()
        _inject_cookie_js(None)
        return False

    # 2. Handle incoming Google OAuth callback (?code=...&state=gauth:...)
    qp_code = st.query_params.get("code")
    qp_state = str(st.query_params.get("state") or "")
    if qp_code and qp_state.startswith("gauth:"):
        st.query_params.clear()
        if not _consume_oauth_state(qp_state):
            _render_login_screen("Invalid or expired sign-in state. Please try signing in again.")
            return False
        try:
            tok = _exchange_code_for_tokens(str(qp_code))
            access_token = str(tok["access_token"])
            refresh_token = str(tok.get("refresh_token") or "")
            expires_at = time.time() + int(tok.get("expires_in", 3500))
            info = _fetch_userinfo(access_token)
            email = str(info.get("email") or "").strip().lower()
            user_id = str(info.get("sub") or email)
            display_name = str(info.get("name") or email)

            allowed = cfg["allowed_emails"]
            if allowed and email not in allowed:
                _render_login_screen(i18n.t("auth.not_allowed"))
                return False

            sid = secrets.token_urlsafe(32)
            db_path = _build_session_db_path(sid)
            folder_id = gdrive_client.find_or_create_folder(access_token, "Finoob")
            existing_file = gdrive_client.find_db_file(access_token, folder_id, "finoob.duckdb")

            sess = FamilySession(
                sid=sid,
                user_id=user_id,
                email=email,
                display_name=display_name,
                access_token=access_token,
                refresh_token=refresh_token,
                token_expires_at=expires_at,
                db_path=db_path,
                drive_folder_id=folder_id,
                needs_initial_setup=(existing_file is None),
            )

            if existing_file is not None:
                gdrive_client.download_db_file(access_token, existing_file["id"], db_path)
                sess.drive_file_id = str(existing_file["id"])
                sess.drive_revision_id = str(existing_file.get("headRevisionId") or "")
                sess.sync_status = {
                    "status": "ok",
                    "backend": "google_drive",
                    "last_sync_utc": datetime.datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                    "reason": "loaded_from_drive",
                }
                _run_family_db_migrations(sess)

            with _SESSIONS_LOCK:
                _SESSIONS[sid] = sess

            st.session_state["finoob_active_sid"] = sid
            st.session_state["finoob_set_cookie_token"] = _sign_sid(sid, cfg["cookie_secret"])
            st.session_state.pop("dashboard_analytics_bundle", None)
        except Exception as e:
            _render_login_screen(f"Sign-in failed: {e}")
            return False

    # 3. Restore active session from session_state or signed cookie
    sess = _get_session_by_cookie_or_state()
    if sess is None:
        _render_login_screen()
        return False

    # 4. First-time household language & DB initialization
    if sess.needs_initial_setup or not os.path.exists(sess.db_path):
        if not sess.needs_initial_setup and sess.drive_file_id:
            reload_session_from_drive(sess)
        else:
            _render_first_time_setup(sess)
            return False

    # 5. Bind UserContext + Google Drive hooks (cookie & conflict banner render in ui.init_page after set_page_config)
    _bind_session_runtime(sess)
    return True
