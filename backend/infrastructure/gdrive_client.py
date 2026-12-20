"""
Lightweight Google Drive REST API v3 client for Finoob Family Mode.

Uses strict `drive.file` scope so Finoob can ONLY access the `Finoob/` folder
and `finoob.duckdb` file that it created inside the authenticated user's own
Google Drive. Includes optimistic concurrency checks via `headRevisionId`.
"""

import json
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid

DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"


class DriveAuthExpiredError(RuntimeError):
    """Raised when Google Drive rejects the OAuth access token (HTTP 401)."""


class DriveConflictError(RuntimeError):
    """Raised when the remote Drive file's headRevisionId changed since last sync."""

    def __init__(self, expected_revision_id: str, remote_revision_id: str):
        self.expected_revision_id = expected_revision_id
        self.remote_revision_id = remote_revision_id
        super().__init__(
            f"Google Drive file changed remotely (expected revision {expected_revision_id}, found {remote_revision_id})."
        )


def _drive_request(
    method: str,
    url: str,
    access_token: str,
    body: bytes | None = None,
    content_type: str | None = None,
    timeout: int = 60,
) -> bytes:
    headers = {"Authorization": f"Bearer {access_token}"}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        if e.code == 401:
            raise DriveAuthExpiredError("Google Drive access token expired or revoked.") from e
        raise RuntimeError(f"Google Drive API HTTP {e.code}: {err_body or e.reason}") from e


def find_or_create_folder(access_token: str, folder_name: str = "Finoob") -> str:
    """Finds an existing non-trashed folder by name or creates it in the user's Drive root."""
    safe_name = folder_name.replace("'", "\\'")
    q = f"name = '{safe_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    qs = urllib.parse.urlencode({"q": q, "fields": "files(id,name)", "pageSize": 5})
    raw = _drive_request("GET", f"{DRIVE_API_BASE}/files?{qs}", access_token)
    files = json.loads(raw.decode("utf-8")).get("files") or []
    if files:
        return str(files[0]["id"])

    payload = json.dumps(
        {"name": folder_name, "mimeType": "application/vnd.google-apps.folder"}
    ).encode("utf-8")
    created_raw = _drive_request(
        "POST",
        f"{DRIVE_API_BASE}/files?fields=id",
        access_token,
        body=payload,
        content_type="application/json; charset=UTF-8",
    )
    return str(json.loads(created_raw.decode("utf-8"))["id"])


def find_db_file(access_token: str, folder_id: str, filename: str = "finoob.duckdb") -> dict | None:
    """Looks up `filename` inside `folder_id` and returns its Drive metadata dict or None."""
    safe_name = filename.replace("'", "\\'")
    q = f"name = '{safe_name}' and '{folder_id}' in parents and trashed = false"
    qs = urllib.parse.urlencode(
        {
            "q": q,
            "fields": "files(id,name,headRevisionId,modifiedTime,size)",
            "orderBy": "modifiedTime desc",
            "pageSize": 5,
        }
    )
    raw = _drive_request("GET", f"{DRIVE_API_BASE}/files?{qs}", access_token)
    files = json.loads(raw.decode("utf-8")).get("files") or []
    return files[0] if files else None


def get_file_metadata(access_token: str, file_id: str) -> dict:
    """Fetches current metadata (including `headRevisionId`) for a Drive file."""
    qs = urllib.parse.urlencode({"fields": "id,name,headRevisionId,modifiedTime,size"})
    raw = _drive_request("GET", f"{DRIVE_API_BASE}/files/{file_id}?{qs}", access_token)
    return json.loads(raw.decode("utf-8"))


def download_db_file(access_token: str, file_id: str, dest_path: str) -> int:
    """Downloads a Drive file atomically to `dest_path` (0600 permissions) and returns byte size."""
    parent = os.path.dirname(os.path.abspath(dest_path))
    if parent:
        os.makedirs(parent, mode=0o700, exist_ok=True)
    data = _drive_request("GET", f"{DRIVE_API_BASE}/files/{file_id}?alt=media", access_token, timeout=120)
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".duckdb.tmp", dir=parent or None)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(tmp_fd, "wb") as f:
            f.write(data)
        os.replace(tmp_path, dest_path)
        os.chmod(dest_path, 0o600)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise
    return len(data)


def upload_db_file(
    access_token: str,
    folder_id: str,
    src_path: str,
    file_id: str | None = None,
    expected_revision_id: str | None = None,
    filename: str = "finoob.duckdb",
    force_overwrite: bool = False,
) -> dict:
    """
    Uploads `src_path` to the user's Google Drive (`Finoob/finoob.duckdb`).
    When updating an existing file with `expected_revision_id` and `force_overwrite=False`,
    checks `headRevisionId` first and raises `DriveConflictError` if another tab/device modified it.
    Returns updated Drive metadata dict {'id', 'headRevisionId', 'modifiedTime', 'size'}.
    """
    if file_id and expected_revision_id and not force_overwrite:
        remote_meta = get_file_metadata(access_token, file_id)
        remote_rev = str(remote_meta.get("headRevisionId") or "")
        if remote_rev and remote_rev != str(expected_revision_id):
            raise DriveConflictError(str(expected_revision_id), remote_rev)

    with open(src_path, "rb") as f:
        file_bytes = f.read()

    fields_qs = urllib.parse.urlencode({"fields": "id,name,headRevisionId,modifiedTime,size"})

    if file_id:
        url = f"{DRIVE_UPLOAD_BASE}/files/{file_id}?uploadType=media&{fields_qs}"
        raw = _drive_request(
            "PATCH",
            url,
            access_token,
            body=file_bytes,
            content_type="application/octet-stream",
            timeout=120,
        )
        return json.loads(raw.decode("utf-8"))

    # Create new file inside `folder_id` via multipart/related upload
    boundary = f"finoob_{uuid.uuid4().hex}"
    meta_bytes = json.dumps({"name": filename, "parents": [folder_id]}).encode("utf-8")
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
    ).encode("utf-8") + meta_bytes + (
        f"\r\n--{boundary}\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    url = f"{DRIVE_UPLOAD_BASE}/files?uploadType=multipart&{fields_qs}"
    raw = _drive_request(
        "POST",
        url,
        access_token,
        body=body,
        content_type=f"multipart/related; boundary={boundary}",
        timeout=120,
    )
    return json.loads(raw.decode("utf-8"))
