from datetime import timedelta
from backend.infrastructure import parsers, db_client, queries, enable_banking_client
from backend.domain import account_logic, categorization_logic, transaction_logic
from backend.services import accounts_service, rules_service
import pandas as pd
import streamlit as st
import config


def _compute_effective_booked_balance(live_bank_balance, pending_summary=None):
    """Extracts the booked live bank balance, adjusting intraday ITAV/ITBD balances for pending holds."""
    if isinstance(live_bank_balance, dict):
        amt = live_bank_balance.get("amount")
        btype = live_bank_balance.get("type")
    elif isinstance(live_bank_balance, (int, float)):
        amt = float(live_bank_balance)
        btype = None
    else:
        return None
    if amt is None:
        return None
    pending_net = round(float((pending_summary or {}).get("net_change") or 0.0), 2)
    pending_count = int((pending_summary or {}).get("count") or 0)
    if btype in ("ITAV", "ITBD") and pending_count > 0:
        return round(float(amt) - pending_net, 2)
    return round(float(amt), 2)


def _deduplicate_and_categorize(
    df,
    table_id,
    account_id,
    category_data,
    live_bank_balance=None,
    pending_summary=None,
):
    """Shared pipeline: compares normalized df against latest DB transaction and categorizes new rows."""
    rows = db_client.run_query(queries.get_latest_transaction_query(table_id, account_id))
    latest_bq_tx = rows[0] if rows else None

    if latest_bq_tx:
        new_transactions, warning, latest_bq_date = transaction_logic.get_new_transactions(
            latest_bq_tx,
            df,
            recent_bq_txs=rows,
        )
    else:
        new_transactions = df.copy()
        has_bal = (
            "balance" in new_transactions.columns
            and not new_transactions.empty
            and new_transactions["balance"].notna().any()
        )
        if not has_bal and not new_transactions.empty:
            net_series = (
                pd.to_numeric(new_transactions["credit"], errors="coerce").fillna(0.0)
                - pd.to_numeric(new_transactions["debit"], errors="coerce").fillna(0.0)
            )
            eff_live = _compute_effective_booked_balance(live_bank_balance, pending_summary)
            opening_bal = round(eff_live - float(net_series.sum()), 2) if eff_live is not None else 0.0
            new_transactions["balance"] = (opening_bal + net_series.cumsum()).round(2)
        # First import for a brand-new account: no prior marker exists, so do not flag a missing-marker warning
        warning = None
        latest_bq_date = None

    if not new_transactions.empty:
        categorization_logic.categorize_transactions(new_transactions, category_data)
        categorization_logic.ensure_rule_columns(new_transactions)

    return new_transactions, warning, latest_bq_date


def process_transaction_upload(account_id, table_id, uploaded_file, category_data):
    """Facade 1: Handles the READ workflow (File -> DB Check -> New Data)."""

    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)

    bank = account_logic.get_bank_from_account(account_data, account_id)

    # 3. Get the strategy class from Registry
    strategy_class = parsers.get_parser_registry().get(str(bank or "").strip().lower())
    
    if not strategy_class:
        raise ValueError(f"No parser configured for bank type: '{bank}'")

    # 4. Instantiate and Execute
    # We instantiate here (strategy_class()) so each parse is fresh
    parser = strategy_class()

    # Load the uploaded file into a DataFrame
    df = parser.parse(uploaded_file)

    print(f"Processed {len(df)} rows for {account_id}")

    return _deduplicate_and_categorize(df, table_id, account_id, category_data)


def process_api_transaction_sync(account_id, table_id, category_data, lookback_days_padding=14):
    """
    Fetches transactions via Enable Banking API for the given account,
    normalizes them, deduplicates against BigQuery, and auto-categorizes new rows.
    Returns (new_transactions, warning, latest_bq_date, raw_normalized_df).
    """
    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)
    account_uid = account_logic.get_enable_banking_uid(account_data, account_id)
    if not account_uid:
        raise ValueError(f"Account '{account_id}' is not linked to an Enable Banking account UID yet.")

    # Check latest transaction in BigQuery to set a sensible date_from window
    rows = db_client.run_query(queries.get_latest_transaction_query(table_id, account_id))
    latest_bq_tx = rows[0] if rows else None

    date_from = None
    if latest_bq_tx and latest_bq_tx.get("date"):
        latest_date = pd.to_datetime(latest_bq_tx["date"]).date()
        date_from = (latest_date - timedelta(days=lookback_days_padding)).strftime("%Y-%m-%d")

    raw_txs = enable_banking_client.fetch_raw_transactions(account_uid, date_from=date_from)
    bank = account_logic.get_bank_from_account(account_data, account_id)
    df = enable_banking_client.normalize_transactions(raw_txs, bank=bank)
    live_bank_balance = enable_banking_client.fetch_booked_balance(account_uid) if latest_bq_tx is None else None
    pending_summary = enable_banking_client.calculate_pending_summary(raw_txs) if latest_bq_tx is None else None

    if df.empty:
        return df, None, (pd.to_datetime(latest_bq_tx["date"]) if latest_bq_tx else None), df

    new_transactions, warning, latest_bq_date = _deduplicate_and_categorize(
        df,
        table_id,
        account_id,
        category_data,
        live_bank_balance=live_bank_balance,
        pending_summary=pending_summary,
    )
    return new_transactions, warning, latest_bq_date, df

def _build_row_id_map(df_with_tx_nums):
    """Maps UI '_row_id' to the newly assigned BigQuery (account_id, transaction_number, credit, debit)."""
    row_id_map = {}
    if df_with_tx_nums is not None and "_row_id" in df_with_tx_nums.columns:
        for _, r in df_with_tx_nums.iterrows():
            rid = str(r.get("_row_id") or "").strip()
            if rid:
                row_id_map[rid] = {
                    "account_id": str(r["account_id"]),
                    "transaction_number": int(r["transaction_number"]),
                    "credit": float(r.get("credit") or 0.0),
                    "debit": float(r.get("debit") or 0.0),
                }
    return row_id_map


def _apply_staged_reimbursements_after_insert(table_id, row_id_map, staged_reimb_links):
    """
    Executes staged reimbursement links in BigQuery after newly imported rows have been
    assigned their transaction_number and inserted into table_id.
    Supports linking batch credits (and/or existing BQ credits) to either an existing BQ expense
    or a newly imported batch expense.
    """
    if not staged_reimb_links:
        return 0

    linked_groups = 0
    for link in staged_reimb_links:
        resolved_credits = []
        for c in link.get("credits", []):
            if c.get("source") == "batch":
                rid = str(c.get("_row_id") or "")
                if rid in row_id_map:
                    resolved_credits.append({
                        "account_id": row_id_map[rid]["account_id"],
                        "transaction_number": row_id_map[rid]["transaction_number"],
                        "credit": row_id_map[rid]["credit"],
                    })
            else:
                resolved_credits.append({
                    "account_id": str(c["account_id"]),
                    "transaction_number": int(c["transaction_number"]),
                    "credit": float(c["credit"]),
                })

        exp = link.get("expense") or {}
        resolved_expense = None
        if exp.get("source") == "batch":
            erid = str(exp.get("_row_id") or "")
            if erid in row_id_map:
                resolved_expense = {
                    "account_id": row_id_map[erid]["account_id"],
                    "transaction_number": row_id_map[erid]["transaction_number"],
                }
        elif exp.get("account_id") and exp.get("transaction_number") is not None:
            resolved_expense = {
                "account_id": str(exp["account_id"]),
                "transaction_number": int(exp["transaction_number"]),
            }

        if resolved_credits and resolved_expense:
            ok = db_client.link_reimbursement_struct_array(table_id, resolved_credits, resolved_expense)
            if ok:
                linked_groups += 1

    return linked_groups


def save_transactions_workflow(table_id, account_id, edited_df, staged_reimb_links=None):
    """
    Facade 2: Handles the WRITE workflow.
    Takes the dataframe from the UI, enriches it, saves to BQ, applies any staged reimbursement links,
    and updates net worth.
    """
    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)

    # Auto-save any checked inline categorization rules before stripping UI rule columns
    checked_rules, _ = categorization_logic.extract_checked_rules_from_df(edited_df)
    if checked_rules:
        rules_service.add_rules_batch(checked_rules)
    work_df = edited_df.copy()

    # Ensure date column is datetime.date
    work_df["date"] = pd.to_datetime(work_df["date"]).dt.date
    
    # Add derived fields expected in BQ table
    work_df["account_id"] = account_id
    work_df["account"] = account_logic.get_account_name(account_data, account_id)
    work_df["year"] = pd.to_datetime(work_df["date"]).dt.year
    work_df["month"] = pd.to_datetime(work_df["date"]).dt.to_period("M").astype(str)
    work_df["transaction_type"] = work_df.apply(transaction_logic.classify_transaction, axis=1)

    # Ensure transactions are sorted chronologically while preserving same-day order
    work_df = work_df.sort_values(by="date", ascending=True, kind="stable").reset_index(drop=True)

    # Get current max transaction_number for the account
    start_num = db_client.get_max_transaction_number(table_id, account_id)
    
    # Assign new transaction numbers sequentially
    work_df["transaction_number"] = range(start_num + 1, start_num + 1 + len(work_df))

    # Create a unique transaction_id for each transaction
    work_df["transaction_id"] = (
        work_df["account_id"] + ":" + work_df["transaction_number"].astype(str)
    )

    row_id_map = _build_row_id_map(work_df)
    clean_df = categorization_logic.strip_rule_columns(work_df)

    # Load into BigQuery
    db_client.insert_transactions(table_id, clean_df)

    # Apply any staged reimbursement links now that transaction_numbers exist in BigQuery
    if staged_reimb_links:
        _apply_staged_reimbursements_after_insert(table_id, row_id_map, staged_reimb_links)

    # Update the net worth table (skip in dev mode since sp_refresh_net_worth targets prod tables)
    if config.ENV == "dev":
        update_success, error_msg = True, None
    else:
        update_success, error_msg = db_client.update_net_worth_table()
    accounts_service._fetch_accounts_with_balances_cached.clear()
    st.cache_data.clear()

    return len(clean_df), update_success, error_msg


def get_reconciliation_context(account_id, table_id):
    """
    Fetches the latest BigQuery transaction and (if linked to Open Banking) the live
    booked bank balance for pre-save reconciliation.
    """
    rows = db_client.run_query(queries.get_latest_transaction_query(table_id, account_id))
    latest_bq_tx = rows[0] if rows else None

    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)
    account_uid = account_logic.get_enable_banking_uid(account_data, account_id)

    live_bank_balance = None
    if account_uid and enable_banking_client.is_configured():
        live_bank_balance = enable_banking_client.fetch_booked_balance(account_uid)

    return {
        "latest_bq_tx": latest_bq_tx,
        "live_bank_balance": live_bank_balance,
    }


def validate_transactions_before_save(account_id, table_id, edited_df, warning=None, context=None):
    """
    Runs all pre-save safety net validations on edited_df against BigQuery and live bank balance.
    """
    if context is None:
        context = get_reconciliation_context(account_id, table_id)

    return transaction_logic.validate_import_batch(
        edited_df,
        latest_bq_tx=context.get("latest_bq_tx"),
        live_bank_balance=context.get("live_bank_balance"),
        marker_warning=warning,
    )


def process_multi_account_api_sync(
    account_ids,
    table_id,
    category_data,
    lookback_days_padding=14,
    progress_callback=None,
):
    """
    Fetches, normalizes, deduplicates, categorizes, and validates Open Banking transactions
    across multiple accounts in one batch.
    Returns dict {account_id: {...account sync & validation result...}}.
    """
    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)
    results = {}
    total = len(account_ids)

    for idx, acc_id in enumerate(account_ids):
        acc_name = account_logic.get_account_name(account_data, acc_id) or acc_id
        if progress_callback:
            progress_callback(idx, total, acc_name)

        try:
            account_uid = account_logic.get_enable_banking_uid(account_data, acc_id)
            if not account_uid:
                raise ValueError(f"Account '{acc_name}' is not linked to an Enable Banking UID.")

            rows = db_client.run_query(queries.get_latest_transaction_query(table_id, acc_id))
            latest_bq_tx = rows[0] if rows else None

            date_from = None
            if latest_bq_tx and latest_bq_tx.get("date"):
                latest_date = pd.to_datetime(latest_bq_tx["date"]).date()
                date_from = (latest_date - timedelta(days=lookback_days_padding)).strftime("%Y-%m-%d")

            raw_txs = enable_banking_client.fetch_raw_transactions(account_uid, date_from=date_from)
            bank = account_logic.get_bank_from_account(account_data, acc_id)
            raw_df = enable_banking_client.normalize_transactions(raw_txs, bank=bank)
            live_bank_balance = enable_banking_client.fetch_booked_balance(account_uid)
            pending_summary = enable_banking_client.calculate_pending_summary(raw_txs)

            if raw_df.empty:
                new_tx = raw_df.copy()
                warn = None
                latest_dt = pd.to_datetime(latest_bq_tx["date"]) if latest_bq_tx and latest_bq_tx.get("date") else None
            else:
                new_tx, warn, latest_dt = _deduplicate_and_categorize(
                    raw_df,
                    table_id,
                    acc_id,
                    category_data,
                    live_bank_balance=live_bank_balance,
                    pending_summary=pending_summary,
                )

            if not new_tx.empty:
                new_tx = new_tx.copy()
                new_tx.insert(0, "account", acc_name)
                new_tx.insert(0, "account_id", acc_id)

            validation = transaction_logic.validate_import_batch(
                new_tx,
                latest_bq_tx=latest_bq_tx,
                live_bank_balance=live_bank_balance,
                marker_warning=warn,
                pending_summary=pending_summary,
            )

            results[acc_id] = {
                "account_id": acc_id,
                "account_name": acc_name,
                "new_transactions": new_tx,
                "warning": warn,
                "latest_bq_date": latest_dt,
                "latest_bq_tx": latest_bq_tx,
                "live_bank_balance": live_bank_balance,
                "pending_summary": pending_summary,
                "raw_df": raw_df,
                "validation": validation,
                "error": None,
            }
        except Exception as e:
            results[acc_id] = {
                "account_id": acc_id,
                "account_name": acc_name,
                "new_transactions": pd.DataFrame(),
                "warning": None,
                "latest_bq_date": None,
                "latest_bq_tx": None,
                "live_bank_balance": None,
                "raw_df": pd.DataFrame(),
                "validation": None,
                "error": str(e),
            }

    if progress_callback:
        progress_callback(total, total, "Complete")

    return results


def save_multi_account_transactions_workflow(table_id, combined_edited_df, staged_reimb_links=None):
    """
    Saves a unified multi-account DataFrame of new transactions in a single BigQuery batch load,
    assigning sequential transaction_numbers per account, applying any staged reimbursement links,
    updating each account's local balance, and running the net worth refresh stored procedure once.
    Returns (total_rows_saved, num_accounts_saved, update_success, error_msg).
    """
    if combined_edited_df is None or combined_edited_df.empty:
        return 0, 0, True, None

    # Auto-save any checked inline categorization rules before stripping UI rule columns
    checked_rules, _ = categorization_logic.extract_checked_rules_from_df(combined_edited_df)
    if checked_rules:
        rules_service.add_rules_batch(checked_rules)
    work_df = combined_edited_df.copy()

    account_data = accounts_service.get_accounts_dict(tx_table_id=table_id)
    enriched_batches = []

    for acc_id, group_df in work_df.groupby("account_id", sort=False):
        if group_df.empty:
            continue

        acc_df = group_df.copy()
        acc_df["date"] = pd.to_datetime(acc_df["date"]).dt.date
        acc_df["account_id"] = acc_id
        acc_df["account"] = account_logic.get_account_name(account_data, acc_id)
        acc_df["year"] = pd.to_datetime(acc_df["date"]).dt.year
        acc_df["month"] = pd.to_datetime(acc_df["date"]).dt.to_period("M").astype(str)
        acc_df["transaction_type"] = acc_df.apply(transaction_logic.classify_transaction, axis=1)

        # Preserve same-day transaction ordering within each account
        acc_df = acc_df.sort_values(by="date", ascending=True, kind="stable").reset_index(drop=True)

        start_num = db_client.get_max_transaction_number(table_id, acc_id)
        acc_df["transaction_number"] = range(start_num + 1, start_num + 1 + len(acc_df))
        acc_df["transaction_id"] = acc_df["account_id"] + ":" + acc_df["transaction_number"].astype(str)

        enriched_batches.append(acc_df)

    if not enriched_batches:
        return 0, 0, True, None

    final_df_with_ids = pd.concat(enriched_batches, ignore_index=True)
    row_id_map = _build_row_id_map(final_df_with_ids)
    final_df = categorization_logic.strip_rule_columns(final_df_with_ids)

    # Insert all accounts' new transactions in a single BigQuery load job
    db_client.insert_transactions(table_id, final_df)

    # Apply any staged reimbursement links now that transaction_numbers exist in BigQuery
    if staged_reimb_links:
        _apply_staged_reimbursements_after_insert(table_id, row_id_map, staged_reimb_links)

    # Refresh the net worth table once (skip in dev mode since sp_refresh_net_worth targets prod tables)
    if config.ENV == "dev":
        update_success, error_msg = True, None
    else:
        update_success, error_msg = db_client.update_net_worth_table()
    accounts_service._fetch_accounts_with_balances_cached.clear()
    st.cache_data.clear()

    return len(final_df), len(enriched_batches), update_success, error_msg


def reset_dev_sandbox_from_prod():
    """
    Copies `data/finoob.duckdb` into `data/finoob_dev.duckdb`.
    Only permitted when config.ENV == 'dev'.
    """
    if config.ENV != "dev":
        raise RuntimeError("reset_dev_sandbox_from_prod can only be run in DEV mode.")

    ok, msg = db_client.sync_dev_sandbox_from_prod()
    if not ok:
        raise RuntimeError(msg)

    accounts_service._fetch_accounts_with_balances_cached.clear()
    rules_service.clear_categories_cache()
    return True


def rewind_dev_sandbox_transactions(count=100):
    """
    Removes the most recent `count` transactions (by date DESC, transaction_number DESC)
    from `data/finoob_dev.duckdb` and unlinks any expenses whose reimbursements were
    among the removed rows.
    Only permitted when config.ENV == 'dev'.
    """
    return db_client.rewind_dev_sandbox_transactions(count=count)



