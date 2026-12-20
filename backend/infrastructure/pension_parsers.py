"""
Parser for pension portal transaction history exports (e.g. pension_provider portal).

Supports CSV and Excel (.xlsx/.xls) exports directly, automatically skipping
leading report banners and trailing summary/footnote rows, normalizing column
names to match `assets.raw_pension_gsheet`.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any

import pandas as pd


CANONICAL_PENSION_COLS = [
    "Member_Reference_Number",
    "Member_Name",
    "Effective_Date",
    "Processing_Date",
    "Transaction_Type",
    "Contribution_Type",
    "Fund",
    "Units",
    "Unit_Type",
    "Amount",
    "Price",
]

# Maps normalized (lowercase alphanumeric) header aliases -> canonical column name
HEADER_ALIAS_MAP = {
    "memberreferencenumber": "Member_Reference_Number",
    "memberreference": "Member_Reference_Number",
    "memberref": "Member_Reference_Number",
    "memberno": "Member_Reference_Number",
    "membernumber": "Member_Reference_Number",
    "policynumber": "Member_Reference_Number",
    "membername": "Member_Name",
    "name": "Member_Name",
    "effectivedate": "Effective_Date",
    "transactiondate": "Effective_Date",
    "date": "Effective_Date",
    "valuedate": "Effective_Date",
    "processingdate": "Processing_Date",
    "processdate": "Processing_Date",
    "settlementdate": "Processing_Date",
    "transactiontype": "Transaction_Type",
    "transtype": "Transaction_Type",
    "type": "Transaction_Type",
    "contributiontype": "Contribution_Type",
    "contribtype": "Contribution_Type",
    "source": "Contribution_Type",
    "fund": "Fund",
    "fundname": "Fund",
    "units": "Units",
    "noofunits": "Units",
    "numberofunits": "Units",
    "unittype": "Unit_Type",
    "amount": "Amount",
    "value": "Amount",
    "euroamount": "Amount",
    "amounteur": "Amount",
    "price": "Price",
    "unitprice": "Price",
    "pricecents": "Price",
}


def _norm_header(cell: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(cell or "").strip().lower())


def _clean_number(val: Any) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "n/a"):
        return None
    # Handle accounting negatives like (123.45)
    is_neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    s = re.sub(r"[€$£,\s]", "", s)
    try:
        num = float(s)
        return -num if is_neg else num
    except ValueError:
        return None


def _parse_date(val: Any):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if hasattr(val, "date") and callable(val.date):
        try:
            return val.date()
        except Exception:
            pass
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-"):
        return None
    # Prefer ISO YYYY-MM-DD when unambiguous, otherwise dayfirst (Irish/EU DD/MM/YYYY)
    dayfirst = not bool(re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", s))
    dt = pd.to_datetime(s, errors="coerce", dayfirst=dayfirst)
    return dt.date() if pd.notna(dt) else None


def _read_raw_tables(file_bytes: bytes, filename: str = "") -> list[tuple[str, list[list[Any]]]]:
    fname = (filename or "").lower()
    is_xlsx = fname.endswith(".xlsx") or file_bytes[:2] == b"PK"
    is_xls = fname.endswith(".xls") and not is_xlsx

    if is_xlsx:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        tables = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            tables.append((sheet_name, rows))
        return tables

    if is_xls:
        excel_dict = pd.read_excel(io.BytesIO(file_bytes), sheet_name=None, header=None)
        tables = []
        for sheet_name, df in excel_dict.items():
            tables.append((str(sheet_name), df.values.tolist()))
        return tables

    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Could not decode uploaded CSV file.")

    # Auto-detect delimiter (comma, semicolon, or tab)
    sample = "\n".join(text.splitlines()[:10])
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except Exception:
        if sample.count(";") > sample.count(","):
            delimiter = ";"

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [(filename or "CSV", [list(r) for r in reader])]


def _find_header_and_map(rows: list[list[Any]], max_scan: int = 25) -> tuple[int | None, dict[str, int]]:
    required_canonical = {"Effective_Date", "Fund", "Units", "Amount"}
    for idx, row in enumerate(rows[:max_scan]):
        col_map: dict[str, int] = {}
        for col_idx, cell in enumerate(row):
            norm = _norm_header(cell)
            canonical = HEADER_ALIAS_MAP.get(norm)
            if canonical and canonical not in col_map:
                col_map[canonical] = col_idx
        if required_canonical.issubset(col_map.keys()):
            return idx, col_map
    return None, {}


def parse_pension_upload(file_bytes: bytes, filename: str = "") -> dict[str, Any]:
    """
    Parses an uploaded pension transaction history CSV/Excel file into a normalized
    DataFrame matching `assets.raw_pension_gsheet`.
    Returns `{"df": DataFrame | None, "errors": list[str], "sheet": str | None}`.
    """
    errors: list[str] = []
    try:
        tables = _read_raw_tables(file_bytes, filename=filename)
    except Exception as e:
        return {"df": None, "errors": [f"Could not read `{filename}`: {e}"], "sheet": None}

    for sheet_name, rows in tables:
        hdr_idx, col_map = _find_header_and_map(rows)
        if hdr_idx is None:
            continue

        parsed_rows = []
        for raw_row in rows[hdr_idx + 1 :]:
            if not raw_row or all(c is None or str(c).strip() == "" for c in raw_row):
                continue

            def _get(canon_col: str):
                c_idx = col_map.get(canon_col)
                if c_idx is None or c_idx >= len(raw_row):
                    return None
                return raw_row[c_idx]

            eff_dt = _parse_date(_get("Effective_Date"))
            if eff_dt is None:
                continue

            fund = str(_get("Fund") or "").strip()
            if not fund or fund.lower() in ("total", "totals", "summary"):
                continue

            units = _clean_number(_get("Units"))
            amount = _clean_number(_get("Amount"))
            price = _clean_number(_get("Price"))
            if units is None and amount is None:
                continue

            units_val = float(units or 0.0)
            amount_val = float(amount or 0.0)
            if price is None:
                # Derive price in cents if omitted
                price_val = round(abs(amount_val / units_val) * 100.0, 4) if abs(units_val) > 1e-6 else 0.0
            else:
                price_val = float(price)

            proc_dt = _parse_date(_get("Processing_Date")) or eff_dt
            mem_ref_raw = _clean_number(_get("Member_Reference_Number"))
            mem_ref = int(mem_ref_raw) if mem_ref_raw is not None else None
            mem_name = str(_get("Member_Name") or "").strip() or None
            tx_type = str(_get("Transaction_Type") or "Regular Premium").strip() or "Regular Premium"
            contrib_type = str(_get("Contribution_Type") or "").strip()
            unit_type = str(_get("Unit_Type") or "Accumulation").strip() or "Accumulation"

            parsed_rows.append(
                {
                    "Member_Reference_Number": mem_ref,
                    "Member_Name": mem_name,
                    "Effective_Date": eff_dt,
                    "Processing_Date": proc_dt,
                    "Transaction_Type": tx_type,
                    "Contribution_Type": contrib_type,
                    "Fund": fund,
                    "Units": round(units_val, 4),
                    "Unit_Type": unit_type,
                    "Amount": round(amount_val, 2),
                    "Price": round(price_val, 4),
                }
            )

        if parsed_rows:
            df = pd.DataFrame(parsed_rows)[CANONICAL_PENSION_COLS]
            df = df.sort_values(["Effective_Date", "Fund", "Contribution_Type"], ascending=True).reset_index(drop=True)
            return {"df": df, "errors": errors, "sheet": sheet_name}

    errors.append(
        f"Could not find pension transaction columns in `{filename}` "
        "(expected headers including Effective Date, Fund, Units, and Amount)."
    )
    return {"df": None, "errors": errors, "sheet": None}
