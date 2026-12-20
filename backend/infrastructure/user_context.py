"""
Per-session user context and per-database locking for Finoob.

In `personal` mode (`FINOOB_MODE=personal`, the default), every session maps to
the local `data/finoob.duckdb` (prod) or `data/finoob_dev.duckdb` (dev) file.

In `family_gdrive` mode (`FINOOB_MODE=family_gdrive`), each authenticated user
receives an isolated `UserContext` pointing to their ephemeral RAM-only DuckDB
file under `/dev/shm/finoob/`, with a dedicated `threading.RLock` per DB path
so concurrent family sessions never block or interfere with one another.
"""

from dataclasses import dataclass
import os
import threading

import streamlit as st


@dataclass
class UserContext:
    mode: str = "personal"
    user_id: str = "personal"
    email: str = ""
    display_name: str = ""
    db_path: str = ""
    env: str = "prod"
    session_id: str = ""
    drive_folder_id: str = ""
    drive_file_id: str = ""
    drive_revision_id: str = ""


_LOCK_REGISTRY_GUARD = threading.Lock()
_DB_LOCKS: dict[str, threading.RLock] = {}

_SESSION_CTX_KEY = "finoob_user_context"
_THREAD_LOCAL = threading.local()


def get_db_lock(db_path: str) -> threading.RLock:
    """Returns a re-entrant lock dedicated to a specific DuckDB file path."""
    norm = os.path.abspath(str(db_path or "default"))
    with _LOCK_REGISTRY_GUARD:
        lock = _DB_LOCKS.get(norm)
        if lock is None:
            lock = threading.RLock()
            _DB_LOCKS[norm] = lock
        return lock


def set_current_context(ctx: UserContext) -> UserContext:
    """Stores the active UserContext in Streamlit session_state (and thread-local fallback)."""
    _THREAD_LOCAL.ctx = ctx
    try:
        st.session_state[_SESSION_CTX_KEY] = ctx
    except Exception:
        pass
    return ctx


def clear_current_context() -> None:
    """Clears the active UserContext from session_state and thread-local storage."""
    if hasattr(_THREAD_LOCAL, "ctx"):
        delattr(_THREAD_LOCAL, "ctx")
    try:
        st.session_state.pop(_SESSION_CTX_KEY, None)
    except Exception:
        pass


def get_explicit_context() -> UserContext | None:
    """Returns an explicitly set UserContext (from session_state or thread-local), or None."""
    try:
        ctx = st.session_state.get(_SESSION_CTX_KEY)
        if isinstance(ctx, UserContext):
            return ctx
    except Exception:
        pass
    ctx = getattr(_THREAD_LOCAL, "ctx", None)
    return ctx if isinstance(ctx, UserContext) else None


def get_current_context() -> UserContext:
    """
    Returns the active UserContext for the current session/thread.
    Falls back to the personal mode context when no explicit family context is set.
    """
    import config

    explicit = get_explicit_context()
    if explicit is not None:
        return explicit

    mode = config.get_mode()
    if mode == "family_gdrive":
        return UserContext(
            mode="family_gdrive",
            user_id="anonymous",
            db_path="",
            env="prod",
        )

    env = config.get_active_env()
    db_path = config.DUCKDB_DEV_PATH if env == "dev" else config.DUCKDB_PROD_PATH
    return UserContext(
        mode="personal",
        user_id="personal",
        db_path=db_path,
        env=env,
    )


def get_cache_scope() -> str:
    """
    Returns a unique cache key prefix isolating @st.cache_data entries
    across concurrent users and environments.
    """
    ctx = get_current_context()
    return f"{ctx.mode}:{ctx.user_id}:{ctx.env}:{ctx.db_path}"
