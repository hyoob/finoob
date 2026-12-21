import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st
from google.auth import crypt, jwt

import config
from backend.domain import transaction_logic

API_BASE_URL = "https://api.enablebanking.com"


def get_aspsp_registry() -> dict[str, dict[str, str]]:
    """Returns optional bank-key presets configured privately in secrets.toml."""
    return config.get_enable_banking_presets()


ASPSP_REGISTRY: dict[str, dict[str, str]] = {}

EU_COUNTRY_OPTIONS = [
    ("FR", "🇫🇷 France"),
    ("IE", "🇮🇪 Ireland"),
    ("BE", "🇧🇪 Belgium"),
    ("DE", "🇩🇪 Germany"),
    ("ES", "🇪🇸 Spain"),
    ("IT", "🇮🇹 Italy"),
    ("NL", "🇳🇱 Netherlands"),
    ("PT", "🇵🇹 Portugal"),
    ("LU", "🇱🇺 Luxembourg"),
    ("AT", "🇦🇹 Austria"),
    ("FI", "🇫🇮 Finland"),
    ("GB", "🇬🇧 United Kingdom"),
]


@st.cache_data(ttl=86400, show_spinner=False)
def list_aspsps(country_code: str = "FR", psu_type: str = "personal") -> list[dict]:
    """
    Fetches all available Open Banking institutions (ASPSPs) for a given ISO country code
    from Enable Banking (`GET /aspsps?country=XX&psu_type=personal`), cached for 24h.
    Returns sorted list of dicts with {'name', 'country', 'bic', 'logo'}.
    """
    cc = str(country_code or "FR").strip().upper()
    resp = _api_request("GET", "/aspsps", params={"country": cc, "psu_type": psu_type})
    raw_list = resp.get("aspsps") or []
    seen = set()
    cleaned = []
    for item in raw_list:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = (name.lower(), cc)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(
            {
                "name": name,
                "country": str(item.get("country") or cc).upper(),
                "bic": str(item.get("bic") or "").strip(),
                "logo": str(item.get("logo") or "").strip(),
            }
        )
    cleaned.sort(key=lambda x: x["name"].lower())
    return cleaned


def _load_private_key_bytes():
    """
    Loads the Enable Banking RSA private key bytes in priority order:
    1. Inline `st.secrets["enable_banking"]["private_key"]`
    2. systemd LoadCredential (`$CREDENTIALS_DIRECTORY/eb_private_key`)
    3. File path `st.secrets["enable_banking"]["private_key_path"]`
    Returns bytes or None if not available.
    """
    eb = st.secrets.get("enable_banking")
    if not eb or "app_id" not in eb:
        return None

    inline_key = str(eb.get("private_key") or "").strip()
    if inline_key:
        return inline_key.replace("\\n", "\n").encode("utf-8")

    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if cred_dir:
        cred_path = os.path.join(cred_dir, "eb_private_key")
        if os.path.exists(cred_path):
            with open(cred_path, "rb") as f:
                return f.read()

    key_path = str(eb.get("private_key_path") or "").strip()
    if key_path:
        if not os.path.isabs(key_path):
            key_path = os.path.join(config.BASE_DIR, key_path)
        if os.path.exists(key_path):
            with open(key_path, "rb") as f:
                return f.read()

    return None


def is_configured():
    """Returns True if [enable_banking] is configured in st.secrets and private key is available."""
    return _load_private_key_bytes() is not None


def _get_jwt_token():
    """Signs and returns a short-lived RS256 JWT for Enable Banking API authentication."""
    eb = st.secrets["enable_banking"]
    app_id = eb["app_id"]
    key_bytes = _load_private_key_bytes()
    if not key_bytes:
        raise RuntimeError("Enable Banking private key is not configured.")

    signer = crypt.RSASigner.from_string(key_bytes, key_id=app_id)

    now = int(time.time())
    payload = {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(signer, payload).decode("ascii")


def _api_request(method, path, body=None, params=None):
    """Helper to make authenticated HTTP requests to Enable Banking API."""
    token = _get_jwt_token()
    url = f"{API_BASE_URL}{path}"
    if params:
        query_str = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        if query_str:
            url = f"{url}?{query_str}"

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    data_bytes = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8")
            parsed_err = json.loads(err_body)
            if isinstance(parsed_err, dict) and parsed_err.get("error") == "ASPSP_ERROR":
                detail_msg = (parsed_err.get("detail") or {}).get("message") or parsed_err.get("message") or "ASPSP Error"
                raise RuntimeError(
                    f"Bank's Open Banking server (ASPSP) returned an upstream error ({detail_msg}). "
                    "The bank's API may be undergoing maintenance—please try again later."
                ) from e
        except RuntimeError:
            raise
        except Exception:
            pass
        raise RuntimeError(f"Enable Banking API HTTP {e.code}: {err_body or e.reason}") from e
    except TimeoutError as e:
        raise RuntimeError(
            "Bank's Open Banking server timed out after 30s (upstream bank API may be slow or down)."
        ) from e


def get_redirect_url():
    """Returns the configured OAuth redirect URL from st.secrets."""
    eb = st.secrets.get("enable_banking") or {}
    return str(eb.get("redirect_url", "https://localhost:8501/")).strip()


def start_authorization(bank_key=None, valid_days=179, aspsp_name=None, country_code=None):
    """
    Initiates an AIS authorization flow for either a configured preset key
    or any dynamic EU institution specified by (`aspsp_name`, `country_code`).
    Returns dict with {'url': ..., 'authorization_id': ...}.
    """
    if aspsp_name and country_code:
        aspsp = {"name": str(aspsp_name).strip(), "country": str(country_code).strip().upper()}
    else:
        aspsp = get_aspsp_registry().get(str(bank_key or "").strip().lower())
        if not aspsp:
            raise ValueError(f"Bank '{bank_key}' is not configured in Enable Banking presets.")

    redirect_url = get_redirect_url()
    valid_until = (datetime.now(timezone.utc) + timedelta(days=valid_days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    body = {
        "access": {
            "valid_until": valid_until,
            "balances": True,
            "transactions": True,
        },
        "aspsp": aspsp,
        "state": f"eb:{uuid.uuid4()}",
        "redirect_url": redirect_url,
        "psu_type": "personal",
    }
    return _api_request("POST", "/auth", body=body)


def extract_code_from_input(code_or_url):
    """Extracts the authorization 'code' from either a full redirect URL or raw code string."""
    text = str(code_or_url or "").strip()
    if not text:
        raise ValueError("Please provide the redirect URL or authorization code.")

    if "code=" in text:
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            return qs["code"][0]
        # Fallback if user pasted query string without scheme
        qs_raw = urllib.parse.parse_qs(text.split("?", 1)[-1])
        if "code" in qs_raw and qs_raw["code"]:
            return qs_raw["code"][0]

    return text


def create_session(code_or_url):
    """
    Exchanges an authorization code (or redirect URL containing ?code=...) for a session.
    Returns the session dict containing 'session_id', 'accounts', 'access', etc.
    """
    code = extract_code_from_input(code_or_url)
    return _api_request("POST", "/sessions", body={"code": code})


def fetch_raw_transactions(account_uid, date_from=None, date_to=None):
    """
    Fetches all booked transactions for an account_uid, handling pagination via continuation_key.
    If the bank rejects a date_from older than 90 days (PSD2 unattended SCA window restriction),
    automatically falls back to an 89-day lookback window.
    """
    all_transactions = []
    continuation_key = None
    effective_date_from = date_from

    while True:
        params = {
            "date_from": effective_date_from,
            "date_to": date_to,
            "continuation_key": continuation_key,
        }
        try:
            resp = _api_request("GET", f"/accounts/{account_uid}/transactions", params=params)
        except RuntimeError as e:
            # Some PSD2 banks reject date_from > 90 days ago with HTTP 400 ASPSP_ERROR
            # once the initial 5-minute SCA window has closed.
            fallback_date_from = (datetime.now(timezone.utc).date() - timedelta(days=89)).strftime("%Y-%m-%d")
            if (
                continuation_key is None
                and effective_date_from is not None
                and effective_date_from < fallback_date_from
                and ("HTTP 400" in str(e) or "ASPSP_ERROR" in str(e))
            ):
                effective_date_from = fallback_date_from
                params["date_from"] = effective_date_from
                resp = _api_request("GET", f"/accounts/{account_uid}/transactions", params=params)
            else:
                raise

        tx_list = resp.get("transactions", [])
        all_transactions.extend(tx_list)

        continuation_key = resp.get("continuation_key")
        if not continuation_key:
            break

    return all_transactions


def fetch_account_balances(account_uid):
    """Fetches balances for an account_uid."""
    return _api_request("GET", f"/accounts/{account_uid}/balances")


def fetch_booked_balance(account_uid):
    """
    Fetches the booked/ledger balance for an account_uid from Enable Banking.
    Prioritizes booked ledger balance types ('CLBD', 'INFO', 'XPCD') over
    intraday available balances ('ITBD', 'ITAV') that include pending card holds.
    Returns dict {'booked_balance': float, 'balance_type': str, 'reference_date': str} or None.
    """
    try:
        resp = fetch_account_balances(account_uid)
        balances = resp.get("balances", [])
        if not balances:
            return None

        priority_order = {"CLBD": 0, "INFO": 1, "XPCD": 2, "ITAV": 3, "ITBD": 4}
        parsed = []
        for idx, b in enumerate(balances):
            btype = b.get("balance_type", "")
            amt_obj = b.get("balance_amount") or {}
            try:
                amt = round(float(amt_obj.get("amount")), 2)
            except (ValueError, TypeError):
                continue
            prio = priority_order.get(btype, 10 + idx)
            parsed.append({
                "priority": prio,
                "booked_balance": amt,
                "balance_type": btype,
                "reference_date": b.get("reference_date"),
            })

        if not parsed:
            return None

        parsed.sort(key=lambda x: x["priority"])
        best = parsed[0]
        return {
            "amount": best["booked_balance"],
            "type": best["balance_type"],
            "booked_balance": best["booked_balance"],
            "balance_type": best["balance_type"],
            "reference_date": best["reference_date"],
        }
    except Exception as e:
        print(f"Warning: Could not fetch booked balance for {account_uid}: {e}")
        return None


def calculate_pending_summary(raw_txs):
    """
    Calculates the net impact (credit - debit) and count of pending ('PDNG')
    transactions in a raw Enable Banking transaction list.
    Used to reconcile booked closing balances against intraday ('ITAV'/'ITBD') bank balances.
    """
    pending_net = 0.0
    pending_count = 0
    for tx in raw_txs or []:
        if tx.get("status") == "PDNG":
            amt_obj = tx.get("transaction_amount") or {}
            try:
                amount = round(float(amt_obj.get("amount", 0.0)), 2)
            except (ValueError, TypeError):
                continue
            indicator = tx.get("credit_debit_indicator", "")
            if indicator == "DBIT":
                pending_net -= amount
                pending_count += 1
            elif indicator == "CRDT":
                pending_net += amount
                pending_count += 1
            elif amount < 0:
                pending_net += amount
                pending_count += 1
            elif amount > 0:
                pending_net += amount
                pending_count += 1
    return {"net_change": round(pending_net, 2), "count": pending_count}


def _extract_description(tx):
    """Extracts a clean transaction description from an Enable Banking transaction record."""
    remittance = tx.get("remittance_information")
    parts = []
    if isinstance(remittance, list):
        parts = [str(r).strip() for r in remittance if r and str(r).strip()]
    elif isinstance(remittance, str) and remittance.strip():
        parts = [remittance.strip()]

    if parts:
        return " ".join(parts)

    # Fallback to creditor / debtor name or bank transaction code
    for party_key in ("creditor", "debtor"):
        party = tx.get(party_key)
        if isinstance(party, dict) and party.get("name"):
            return str(party["name"]).strip()

    return str(tx.get("entry_reference") or "Bank Transaction").strip()


def normalize_transactions(raw_transactions, bank=None):
    """
    Normalizes Enable Banking transaction dicts into Finoob's standard DataFrame format:
    columns=['date', 'debit', 'credit', 'description'] (+ 'balance' if provided by bank).
    Sorted chronologically (Oldest -> Newest).
    """
    rows = []
    has_all_balances = True

    for tx in raw_transactions:
        # Only process booked transactions (ignore PDNG / pending)
        status = tx.get("status")
        if status and status != "BOOK":
            continue

        # Some banks' statements use value_date (settlement date); others use booking_date
        if str(bank or "").strip().lower() in config.get_value_date_banks():
            date_str = (
                tx.get("value_date")
                or tx.get("booking_date")
                or tx.get("transaction_date")
            )
        else:
            date_str = (
                tx.get("booking_date")
                or tx.get("value_date")
                or tx.get("transaction_date")
            )
        if not date_str:
            continue

        amt_obj = tx.get("transaction_amount") or {}
        try:
            raw_amt = float(amt_obj.get("amount", 0.0))
        except (ValueError, TypeError):
            raw_amt = 0.0

        indicator = tx.get("credit_debit_indicator")
        if indicator == "DBIT" or (not indicator and raw_amt < 0):
            debit = round(abs(raw_amt), 2)
            credit = 0.0
        else:
            debit = 0.0
            credit = round(abs(raw_amt), 2)

        desc = _extract_description(tx)

        bal_obj = tx.get("balance_after_transaction")
        bal_val = None
        if isinstance(bal_obj, dict):
            # Can be {'amount': '123.45', 'currency': 'EUR'} or {'balance_amount': {'amount': ...}}
            amt_str = bal_obj.get("amount")
            if amt_str is None and isinstance(bal_obj.get("balance_amount"), dict):
                amt_str = bal_obj["balance_amount"].get("amount")
            if amt_str is not None:
                try:
                    bal_val = round(float(amt_str), 2)
                except (ValueError, TypeError):
                    bal_val = None

        if bal_val is None:
            has_all_balances = False

        rows.append({
            "date": pd.to_datetime(date_str, errors="coerce"),
            "debit": debit,
            "credit": credit,
            "description": desc,
            "balance": bal_val,
        })

    if not rows:
        return pd.DataFrame(columns=["date", "debit", "credit", "description", "balance"])

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df["description"] = pd.Series(df["description"], dtype="string").str.strip()

    # Detect whether the API returned rows in reverse chronological order (Newest @ Top)
    non_null_dates = df["date"].dropna()
    is_reverse = False
    if len(non_null_dates) >= 2 and non_null_dates.iloc[0] > non_null_dates.iloc[-1]:
        is_reverse = True

    df = transaction_logic.sort_transactions_chronologically(
        df, source_is_reverse_chronological=is_reverse
    )

    if has_all_balances:
        return df[["date", "debit", "credit", "description", "balance"]]
    return df[["date", "debit", "credit", "description"]]
