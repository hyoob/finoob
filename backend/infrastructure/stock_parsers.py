"""
Parsers for broker equity (RSU) statement exports:
  1. Realized Stock Statement (vesting releases with Purno / Shares Deposited)
  2. Unvested Vesting Schedule (future scheduled vests by Grant Number)

Supports CSV and Excel (.xlsx/.xls) exports directly, automatically skipping
leading report banners and trailing legal/split footnotes.
"""

from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd


def _clean_currency_value(val: Any) -> float | None:
    """Converts currency-formatted strings like '$1,952.93' or '€283.23' to float."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "n/a"):
        return None
    s = re.sub(r"[$€£,\s]", "", s)
    try:
        return float(s)
    except ValueError:
        return None


def _read_raw_tables_from_upload(file_bytes: bytes, filename: str = "") -> list[tuple[str, list[list[Any]]]]:
    """
    Reads an uploaded CSV or Excel file into a list of `(sheet_name, rows)` pairs
    where each row is a list of raw cell values.
    """
    fname = (filename or "").lower()
    is_excel = fname.endswith((".xlsx", ".xls")) or file_bytes[:2] == b"PK"

    if is_excel:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        tables = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            tables.append((sheet_name, rows))
        return tables

    # CSV fallback (try utf-8-sig then latin-1)
    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Could not decode uploaded CSV file.")

    import csv

    reader = csv.reader(io.StringIO(text))
    rows = [list(r) for r in reader]
    return [(filename or "CSV", rows)]


_VESTED_UNITS_COL_RE = re.compile(r"^(?:[a-z]{3}s|units|shares)\s+vested$")


def _find_header_row(rows: list[list[Any]], required_tokens: set[str], max_scan: int = 15, require_vested_col: bool = False) -> int | None:
    """Finds the 0-based index of the header row containing all `required_tokens` (case-insensitive)."""
    for idx, row in enumerate(rows[:max_scan]):
        norm_cells = {str(c).strip().lower() for c in row if c is not None and str(c).strip()}
        if required_tokens.issubset(norm_cells):
            if not require_vested_col or any(_VESTED_UNITS_COL_RE.match(c) for c in norm_cells):
                return idx
    return None


def parse_broker_vest_statement_rows(rows: list[list[Any]]) -> pd.DataFrame:
    """
    Parses rows from a broker equity realized release statement into
    a normalized DataFrame matching `assets.stock_vests`.
    """
    required = {"purno", "vesting date", "shares deposited", "award number"}
    hdr_idx = _find_header_row(rows, required, require_vested_col=True)
    if hdr_idx is None:
        raise ValueError(
            "Could not find broker Stock Statement headers "
            "(expected: Purno, Vesting Date, Units/Shares Vested, Shares Deposited, Award Number)."
        )

    raw_headers = rows[hdr_idx]
    col_map: dict[str, int] = {}
    vested_units_col: str | None = None
    for i, h in enumerate(raw_headers):
        if h is None:
            continue
        key = str(h).strip().lower()
        if key and key not in col_map:
            col_map[key] = i
            if vested_units_col is None and _VESTED_UNITS_COL_RE.match(key):
                vested_units_col = key

    def _get(row: list[Any], col_name: str) -> Any:
        idx = col_map.get(col_name)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    records = []
    for row in rows[hdr_idx + 1 :]:
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        purno = _get(row, "purno")
        if purno is None:
            continue
        purno_str = str(purno).strip()
        # Skip legal/footnote lines at bottom of statement
        if not purno_str or len(purno_str) > 40 or " " in purno_str:
            continue

        vest_date = pd.to_datetime(_get(row, "vesting date"), errors="coerce")
        if pd.isna(vest_date):
            continue

        award_date = pd.to_datetime(_get(row, "award date"), errors="coerce")
        grant_id = str(_get(row, "award number") or "").strip()
        gsus_vested = _clean_currency_value(_get(row, vested_units_col)) if vested_units_col else None
        shares_deposited = _clean_currency_value(_get(row, "shares deposited"))

        if not grant_id or gsus_vested is None or shares_deposited is None:
            continue

        fmv = _clean_currency_value(_get(row, "fair market value"))
        taxable_amount = _clean_currency_value(_get(row, "amount subject to tax withholding"))
        tax_withheld = _clean_currency_value(_get(row, "total tax withheld at broker"))
        fx_rate = _clean_currency_value(_get(row, "fx rate"))
        currency = str(_get(row, "currency") or "").strip().upper() or None
        # Fallback: currency column immediately after Fair Market Value if Currency is blank
        if not currency and "fair market value" in col_map:
            fmv_cur_idx = col_map["fair market value"] + 1
            if fmv_cur_idx < len(row) and row[fmv_cur_idx]:
                currency = str(row[fmv_cur_idx]).strip().upper()

        release_type = str(_get(row, "release type") or "").strip() or None
        jurisdiction = str(_get(row, "jurisdiction") or "").strip() or None

        records.append(
            {
                "purno": purno_str,
                "vest_date": vest_date.date(),
                "award_date": award_date.date() if pd.notna(award_date) else None,
                "grant_id": grant_id,
                "gsus_vested": float(gsus_vested),
                "shares_deposited": float(shares_deposited),
                "fmv": fmv,
                "currency": currency,
                "fx_rate": fx_rate,
                "taxable_amount": taxable_amount,
                "tax_withheld": tax_withheld,
                "release_type": release_type,
                "jurisdiction": jurisdiction,
            }
        )

    if not records:
        raise ValueError("No valid vesting rows found in the Stock Statement.")

    df = pd.DataFrame(records)
    df = df.drop_duplicates(subset=["purno"], keep="first").sort_values(
        ["vest_date", "grant_id", "purno"]
    ).reset_index(drop=True)
    return df


def parse_unvested_schedule_rows(rows: list[list[Any]]) -> pd.DataFrame:
    """
    Parses rows from a broker Restricted Shares Vesting (Unvested)
    export into a normalized DataFrame matching `assets.stock_unvested`.
    """
    required = {"employee grant number", "vesting date", "total quantity"}
    hdr_idx = _find_header_row(rows, required)
    if hdr_idx is None:
        raise ValueError(
            "Could not find broker Unvested Schedule headers "
            "(expected: Employee Grant Number, Vesting Date, Total Quantity)."
        )

    raw_headers = rows[hdr_idx]
    col_map: dict[str, int] = {}
    for i, h in enumerate(raw_headers):
        if h is None:
            continue
        key = str(h).strip().lower()
        if key and key not in col_map:
            col_map[key] = i

    def _get(row: list[Any], col_name: str) -> Any:
        idx = col_map.get(col_name)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    records = []
    for row in rows[hdr_idx + 1 :]:
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        grant_raw = _get(row, "employee grant number")
        if grant_raw is None:
            continue
        grant_id = str(grant_raw).strip()
        if not grant_id or len(grant_id) > 40 or " " in grant_id:
            continue

        vest_date = pd.to_datetime(_get(row, "vesting date"), errors="coerce")
        if pd.isna(vest_date):
            continue

        total_gsus = _clean_currency_value(_get(row, "total quantity"))
        if total_gsus is None or total_gsus <= 0:
            continue

        orig_gsus = _clean_currency_value(_get(row, "quantity from original grant"))
        deus = _clean_currency_value(_get(row, "deus"))
        grant_date = pd.to_datetime(_get(row, "grant date"), errors="coerce")
        plan_name = str(_get(row, "plan name") or "").strip() or None
        award_name = str(_get(row, "award name") or "").strip() or None

        records.append(
            {
                "vest_date": vest_date.date(),
                "grant_id": grant_id,
                "grant_date": grant_date.date() if pd.notna(grant_date) else None,
                "total_gsus": float(total_gsus),
                "original_gsus": float(orig_gsus) if orig_gsus is not None else float(total_gsus),
                "deus": float(deus) if deus is not None else 0.0,
                "plan_name": plan_name,
                "award_name": award_name,
            }
        )

    if not records:
        raise ValueError("No valid unvested rows found in the Unvested Schedule export.")

    df = pd.DataFrame(records)
    # Aggregate cleanly if a single grant somehow had duplicate lines for the same vest_date
    df = (
        df.groupby(["vest_date", "grant_id"], as_index=False)
        .agg(
            grant_date=("grant_date", "first"),
            total_gsus=("total_gsus", "sum"),
            original_gsus=("original_gsus", "sum"),
            deus=("deus", "sum"),
            plan_name=("plan_name", "first"),
            award_name=("award_name", "first"),
        )
        .sort_values(["vest_date", "grant_id"])
        .reset_index(drop=True)
    )
    return df


def detect_and_parse_stock_upload(file_bytes: bytes, filename: str = "") -> dict[str, Any]:
    """
    Auto-detects and parses broker equity exports from an uploaded CSV or Excel file.
    Supports single-sheet CSV/XLSX files OR multi-sheet Excel workbooks containing both tabs.

    Returns:
        {
            "vests_df": pd.DataFrame | None,
            "vests_sheet": str | None,
            "unvested_df": pd.DataFrame | None,
            "unvested_sheet": str | None,
            "errors": list[str],
        }
    """
    tables = _read_raw_tables_from_upload(file_bytes, filename=filename)
    result: dict[str, Any] = {
        "vests_df": None,
        "vests_sheet": None,
        "unvested_df": None,
        "unvested_sheet": None,
        "errors": [],
    }

    vest_tokens = {"purno", "vesting date", "shares deposited", "award number"}
    unvested_tokens = {"employee grant number", "vesting date", "total quantity"}

    for sheet_name, rows in tables:
        if result["vests_df"] is None and _find_header_row(rows, vest_tokens, require_vested_col=True) is not None:
            try:
                result["vests_df"] = parse_broker_vest_statement_rows(rows)
                result["vests_sheet"] = sheet_name
                continue
            except Exception as e:
                result["errors"].append(f"[{sheet_name}] Stock Statement parse error: {e}")

        if result["unvested_df"] is None and _find_header_row(rows, unvested_tokens) is not None:
            try:
                result["unvested_df"] = parse_unvested_schedule_rows(rows)
                result["unvested_sheet"] = sheet_name
                continue
            except Exception as e:
                result["errors"].append(f"[{sheet_name}] Unvested Schedule parse error: {e}")

    if result["vests_df"] is None and result["unvested_df"] is None and not result["errors"]:
        result["errors"].append(
            "Could not recognize Stock Statement or Unvested Schedule columns in the uploaded file."
        )

    return result
