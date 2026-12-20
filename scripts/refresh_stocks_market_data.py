#!/usr/bin/env python3
"""
Headless daily refresh job for Finoob Stocks & Net Worth.

Fetches the latest configured stock & USDEUR=X monthly/spot prices via yfinance,
auto-promotes any unvested GSU rows whose vest_date <= TODAY,
rebuilds `assets.stocks` and `reporting.table_net_worth`, and pushes
an updated backup to GCS + BigQuery.
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

os.environ.setdefault("FINOOB_ENV", "prod")

from backend.infrastructure import db_client


def main() -> int:
    ok, msg, _ = db_client.refresh_stock_prices_and_vesting(
        trigger_backup=True,
        background_backup=False,
        env=os.environ.get("FINOOB_ENV", "prod"),
    )
    if ok:
        print(f"[finoob-stocks-refresh] OK: {msg}")
        return 0
    print(f"[finoob-stocks-refresh] ERROR: {msg}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
