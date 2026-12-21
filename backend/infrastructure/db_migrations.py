"""
Versioned DuckDB schema migration & automatic canonical SQL view refresh engine.

How it works:
  1. Every Finoob DuckDB file stores `schema_version` (integer) and `views_checksum`
     (16-char SHA-256 of canonical SQL macros & views) inside `settings.dim_config`.
  2. Whenever a DB is opened (personal mode) or downloaded on login (family mode),
     `migrate_db(db_path)` runs once per process per DB path:
       - If `schema_version < LATEST_SCHEMA_VERSION`:
           a) Takes a pre-migration safety backup (local `data/backups/` in personal
              mode, or via `pre_upgrade_backup_cb` to the user's Google Drive folder
              in family mode).
           b) Executes all pending numbered migrations in order and stamps each
              completed `schema_version`.
       - If `views_checksum != compute_canonical_views_checksum()`:
           Re-applies all canonical SQL macros & `CREATE OR REPLACE VIEW` definitions
           and refreshes `reporting.table_net_worth` automatically — so SQL view fixes
           propagate to every existing family database on next login with zero manual steps.
  3. Call `clear_migrated_cache(db_path)` whenever a DB file is replaced on disk
     (e.g. Google Drive reload or GCS restore) so the freshly downloaded file is checked.
"""

from __future__ import annotations

import datetime
from datetime import timezone
import hashlib
import os
import shutil
import threading
from typing import Callable

import duckdb

import config
from backend.infrastructure import duckdb_schema, stocks_store, user_context

_MIGRATED_DB_PATHS: set[str] = set()
_MIGRATED_GUARD = threading.Lock()

SCHEMA_VERSION_KEY = "schema_version"
VIEWS_CHECKSUM_KEY = "views_checksum"
SCHEMA_MIGRATED_AT_KEY = "schema_migrated_at"


def compute_canonical_views_checksum() -> str:
    """Returns a stable 16-char SHA-256 digest of all canonical SQL macros & views."""
    h = hashlib.sha256()
    for name, sql in duckdb_schema.get_canonical_view_statements():
        normalized = " ".join(sql.split())
        h.update(f"{name}:{normalized}\n".encode("utf-8"))
    return h.hexdigest()[:16]


def _connect(db_path: str, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(db_path, read_only=read_only)
    if config.is_family_mode():
        try:
            con.execute("SET enable_external_access = false;")
        except Exception:
            pass
    return con


def _ensure_settings_table(con: duckdb.DuckDBPyConnection) -> None:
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


def _set_meta(con: duckdb.DuckDBPyConnection, key: str, value: str) -> None:
    _ensure_settings_table(con)
    con.execute(
        """
        INSERT INTO settings.dim_config (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET
            value = EXCLUDED.value,
            updated_at = EXCLUDED.updated_at
        """,
        [key, str(value)],
    )


def _get_meta(con: duckdb.DuckDBPyConnection, key: str, default: str | None = None) -> str | None:
    try:
        row = con.execute("SELECT value FROM settings.dim_config WHERE key = ?", [key]).fetchone()
        if row and row[0] is not None:
            return str(row[0])
    except Exception:
        pass
    return default


def _read_schema_version(con: duckdb.DuckDBPyConnection) -> int:
    raw = _get_meta(con, SCHEMA_VERSION_KEY, "0")
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return 0


def stamp_latest_schema_metadata(con: duckdb.DuckDBPyConnection) -> None:
    """Stamps a freshly initialized DB with `LATEST_SCHEMA_VERSION` and current `views_checksum`."""
    now_iso = datetime.datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _set_meta(con, SCHEMA_VERSION_KEY, str(LATEST_SCHEMA_VERSION))
    _set_meta(con, VIEWS_CHECKSUM_KEY, compute_canonical_views_checksum())
    _set_meta(con, SCHEMA_MIGRATED_AT_KEY, now_iso)


def clear_migrated_cache(db_path: str | None = None) -> None:
    """Clears in-process migration cache for `db_path` (or all paths if None)."""
    with _MIGRATED_GUARD:
        if db_path is None:
            _MIGRATED_DB_PATHS.clear()
        else:
            _MIGRATED_DB_PATHS.discard(os.path.abspath(db_path))


# ==============================================================================
# NUMBERED MIGRATIONS (APPEND-ONLY — NEVER REUSE OR REORDER VERSION NUMBERS)
# ==============================================================================
def _migrate_v1_baseline(con: duckdb.DuckDBPyConnection) -> None:
    """
    v1: Ensures all baseline schemas, `accounts.dim_accounts.owner`, `accounts.dim_owners`,
    stocks tables, and `settings.dim_config` exist without overwriting user data.
    """
    duckdb_schema.create_base_tables(con)

    cols = [r[0] for r in con.execute("DESCRIBE accounts.dim_accounts").fetchall()]
    if "owner" not in cols:
        con.execute("ALTER TABLE accounts.dim_accounts ADD COLUMN owner VARCHAR")
    con.execute(
        """
        UPDATE accounts.dim_accounts
        SET owner = 'Joint'
        WHERE owner IS NULL OR TRIM(owner) = ''
        """
    )

    existing_owners = {
        str(r[0]).strip().lower()
        for r in con.execute("SELECT owner_name FROM accounts.dim_owners WHERE owner_name IS NOT NULL").fetchall()
        if str(r[0]).strip()
    }
    acc_owners = [
        str(r[0]).strip()
        for r in con.execute(
            "SELECT DISTINCT owner FROM accounts.dim_accounts WHERE owner IS NOT NULL AND TRIM(owner) != '' ORDER BY owner"
        ).fetchall()
    ]
    for candidate in acc_owners:
        if candidate and candidate.lower() not in existing_owners:
            next_ord = len(existing_owners) + 1
            con.execute(
                "INSERT INTO accounts.dim_owners (owner_name, sort_order, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
                [candidate, next_ord],
            )
            existing_owners.add(candidate.lower())
    if not existing_owners:
        con.execute(
            "INSERT INTO accounts.dim_owners (owner_name, sort_order, updated_at) VALUES ('Joint', 1, CURRENT_TIMESTAMP)"
        )

    stocks_store.ensure_stocks_schema_in_con(con, upgrade_net_worth_view=False)
    _ensure_settings_table(con)


def _migrate_v2_canonical_views(con: duckdb.DuckDBPyConnection) -> None:
    """
    v2: Upgrades all analytical SQL views & macros to the unified canonical definitions
    (Mark-to-Market equity valuation, empty-DB & property-without-mortgage safety, and
    localized internal-transfer exclusions) and refreshes `reporting.table_net_worth`.
    """
    duckdb_schema.initialize_duckdb_views_and_macros(
        con,
        rebuild_mortgage_table=False,
        refresh_net_worth_table=True,
    )
    _set_meta(con, VIEWS_CHECKSUM_KEY, compute_canonical_views_checksum())


MIGRATIONS: list[tuple[int, str, Callable[[duckdb.DuckDBPyConnection], None]]] = [
    (1, "baseline_tables_and_owners", _migrate_v1_baseline),
    (2, "canonical_views_and_net_worth_mtm", _migrate_v2_canonical_views),
]

LATEST_SCHEMA_VERSION: int = MIGRATIONS[-1][0]


def _default_local_pre_upgrade_backup(db_path: str, from_ver: int, to_ver: int) -> str | None:
    """Creates a timestamped local backup before upgrading a personal DuckDB file (retains latest 5)."""
    if config.is_family_mode():
        return None
    try:
        backup_dir = os.path.join(config.DATA_DIR, "backups")
        os.makedirs(backup_dir, exist_ok=True)
        stem = os.path.splitext(os.path.basename(db_path))[0]
        ts = datetime.datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(backup_dir, f"{stem}_pre_v{to_ver}_{ts}.duckdb")
        shutil.copy2(db_path, dest)

        # Prune older pre-migration backups for this DB stem (keep latest 5)
        prefix = f"{stem}_pre_v"
        existing = sorted(
            (os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.startswith(prefix) and f.endswith(".duckdb")),
            key=os.path.getmtime,
            reverse=True,
        )
        for stale in existing[5:]:
            try:
                os.remove(stale)
            except Exception:
                pass
        return dest
    except Exception as e:
        print(f"[DuckDB Migration] Warning: local pre-upgrade backup failed for {db_path}: {e}")
        return None


def get_db_schema_info(db_path: str) -> dict:
    """Returns current schema version & view checksum status for diagnostics/UI."""
    latest_cs = compute_canonical_views_checksum()
    info = {
        "schema_version": 0,
        "latest_version": LATEST_SCHEMA_VERSION,
        "views_checksum": "",
        "latest_views_checksum": latest_cs,
        "migrated_at": "",
        "up_to_date": False,
    }
    if not db_path or not os.path.exists(db_path):
        return info
    with user_context.get_db_lock(db_path):
        con = _connect(db_path, read_only=True)
        try:
            ver = _read_schema_version(con)
            cs = _get_meta(con, VIEWS_CHECKSUM_KEY, "") or ""
            ts = _get_meta(con, SCHEMA_MIGRATED_AT_KEY, "") or ""
            info.update(
                {
                    "schema_version": ver,
                    "views_checksum": cs,
                    "migrated_at": ts,
                    "up_to_date": (ver >= LATEST_SCHEMA_VERSION and cs == latest_cs),
                }
            )
        finally:
            con.close()
    return info


def migrate_db(
    db_path: str,
    pre_upgrade_backup_cb: Callable[[str, int, int], None] | None = None,
    force: bool = False,
) -> dict:
    """
    Idempotently upgrades `db_path` to `LATEST_SCHEMA_VERSION` and refreshes
    canonical SQL views whenever their checksum changes.

    Returns a summary dict:
        {
            "changed": bool,
            "from_version": int,
            "to_version": int,
            "applied_migrations": list[str],
            "views_refreshed": bool,
            "backup_taken": bool,
        }
    """
    result = {
        "changed": False,
        "from_version": 0,
        "to_version": 0,
        "applied_migrations": [],
        "views_refreshed": False,
        "backup_taken": False,
    }
    if not db_path or not os.path.exists(db_path):
        return result

    norm = os.path.abspath(db_path)
    if not force:
        with _MIGRATED_GUARD:
            if norm in _MIGRATED_DB_PATHS:
                return result

    target_checksum = compute_canonical_views_checksum()

    with user_context.get_db_lock(db_path):
        # Quick read pass to determine whether a pre-upgrade backup is needed before writing
        con_check = _connect(db_path, read_only=True)
        try:
            current_version = _read_schema_version(con_check)
            stored_checksum = _get_meta(con_check, VIEWS_CHECKSUM_KEY, "") or ""
        finally:
            con_check.close()

        result["from_version"] = current_version
        result["to_version"] = current_version

        needs_schema_upgrade = current_version < LATEST_SCHEMA_VERSION
        needs_view_refresh = stored_checksum != target_checksum

        if not needs_schema_upgrade and not needs_view_refresh:
            with _MIGRATED_GUARD:
                _MIGRATED_DB_PATHS.add(norm)
            return result

        # Take pre-migration safety backup BEFORE mutating the DB on schema version upgrades
        if needs_schema_upgrade:
            # Ensure DB is cleanly checkpointed before copying/uploading backup
            con_cp = _connect(db_path, read_only=False)
            try:
                con_cp.execute("CHECKPOINT;")
            finally:
                con_cp.close()

            if pre_upgrade_backup_cb is not None:
                try:
                    pre_upgrade_backup_cb(db_path, current_version, LATEST_SCHEMA_VERSION)
                    result["backup_taken"] = True
                except Exception as b_err:
                    print(f"[DuckDB Migration] Warning: pre-upgrade backup callback failed: {b_err}")
            else:
                if _default_local_pre_upgrade_backup(db_path, current_version, LATEST_SCHEMA_VERSION):
                    result["backup_taken"] = True

        con = _connect(db_path, read_only=False)
        try:
            # 1. Apply pending numbered schema migrations in ascending order
            for ver, name, fn in MIGRATIONS:
                if ver > current_version:
                    fn(con)
                    now_iso = datetime.datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    _set_meta(con, SCHEMA_VERSION_KEY, str(ver))
                    _set_meta(con, SCHEMA_MIGRATED_AT_KEY, now_iso)
                    current_version = ver
                    result["applied_migrations"].append(f"v{ver}:{name}")
                    result["changed"] = True
                    result["to_version"] = current_version

            # 2. Refresh canonical SQL views whenever view definitions changed in code
            stored_after = _get_meta(con, VIEWS_CHECKSUM_KEY, "") or ""
            if stored_after != target_checksum:
                duckdb_schema.initialize_duckdb_views_and_macros(
                    con,
                    rebuild_mortgage_table=False,
                    refresh_net_worth_table=True,
                )
                now_iso = datetime.datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                _set_meta(con, VIEWS_CHECKSUM_KEY, target_checksum)
                _set_meta(con, SCHEMA_MIGRATED_AT_KEY, now_iso)
                result["views_refreshed"] = True
                result["changed"] = True

            if result["changed"]:
                con.execute("CHECKPOINT;")
        finally:
            con.close()

        with _MIGRATED_GUARD:
            _MIGRATED_DB_PATHS.add(norm)

    return result
