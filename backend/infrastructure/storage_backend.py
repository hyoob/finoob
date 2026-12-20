"""
Pluggable storage & sync backend dispatcher for Finoob.

- In `personal` mode (`FINOOB_MODE=personal`): delegates directly to existing
  local DuckDB + GCS/BigQuery backup logic in `db_client.py` (zero behavior change).
- In `family_gdrive` mode (`FINOOB_MODE=family_gdrive`): delegates to the
  Google Drive per-user sync handler registered by `gdrive_client.py` (Phase 4),
  keeping every user's DuckDB strictly in their own Google Drive (`Finoob/finoob.duckdb`)
  and ephemeral `/dev/shm` RAM during active sessions.
"""

from typing import Callable

import config
from backend.infrastructure import user_context

_FAMILY_SYNC_HOOK: Callable[[str, bool], tuple[bool, str]] | None = None
_FAMILY_STATUS_HOOK: Callable[[], dict] | None = None


def register_family_hooks(
    sync_hook: Callable[[str, bool], tuple[bool, str]] | None = None,
    status_hook: Callable[[], dict] | None = None,
) -> None:
    """Registers the Google Drive sync & status hooks used in `family_gdrive` mode."""
    global _FAMILY_SYNC_HOOK, _FAMILY_STATUS_HOOK
    _FAMILY_SYNC_HOOK = sync_hook
    _FAMILY_STATUS_HOOK = status_hook


def sync_after_write(reason: str = "write", background: bool = True, env: str = None) -> tuple[bool, str]:
    """
    Called by `db_client` after every DuckDB mutation.
    Routes to Google Drive in `family_gdrive` mode or GCS+BQ in `personal` mode.
    """
    if config.is_family_mode():
        if _FAMILY_SYNC_HOOK is not None:
            return _FAMILY_SYNC_HOOK(reason, background)
        ctx = user_context.get_current_context()
        return True, f"Family local session updated ({ctx.user_id}:{reason})."

    from backend.infrastructure import db_client

    return db_client._backup_personal_db_to_gcs(reason=reason, background=background, env=env)


def get_sync_status(env: str = None) -> dict:
    """Returns latest cloud sync status metadata for the active mode/session."""
    if config.is_family_mode():
        if _FAMILY_STATUS_HOOK is not None:
            return _FAMILY_STATUS_HOOK()
        return {"status": "idle", "backend": "google_drive"}

    from backend.infrastructure import db_client

    return db_client.get_cloud_sync_status(env=env)
