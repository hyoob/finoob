"""
Automated verification suite for Finoob Family Mode (`FINOOB_MODE=family_gdrive`).
Run with:
    .venv/bin/python tests/test_family_mode.py
"""

import importlib
import os
import py_compile
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
os.environ["FINOOB_MODE"] = "family_gdrive"

import duckdb
import config

importlib.reload(config)

from backend import i18n
from backend.infrastructure import (
    db_client,
    duckdb_schema,
    gdrive_client,
    google_auth,
    storage_backend,
    user_context,
)
from backend.services import accounts_service, dashboard_service, settings_service


class TestFamilyMode(unittest.TestCase):
    def tearDown(self):
        user_context.clear_current_context()
        storage_backend.register_family_hooks(None, None)

    def test_01_py_compile_all_repo_files(self):
        py_files = []
        for dp, dn, fns in os.walk(ROOT):
            dn[:] = [d for d in dn if d not in (".git", ".venv", "__pycache__", "data")]
            for fn in fns:
                if fn.endswith(".py"):
                    py_files.append(os.path.join(dp, fn))
        for p in py_files:
            py_compile.compile(p, doraise=True)
        self.assertGreater(len(py_files), 40)

    def test_02_empty_db_bootstrap_fr_and_en_and_views(self):
        with tempfile.TemporaryDirectory() as td:
            for lang, expected_owner, expected_cat in [
                ("fr", "Commun", "Courses & Alimentation"),
                ("en", "Joint", "Groceries"),
            ]:
                db_p = os.path.join(td, f"fam_{lang}.duckdb")
                duckdb_schema.init_empty_db(db_p, language=lang)
                user_context.set_current_context(
                    user_context.UserContext(mode="family_gdrive", user_id=f"u_{lang}", db_path=db_p)
                )

                for view_name in (
                    "assets.view_loan_receivables",
                    "assets.view_pension_monthly",
                    "liabilities.view_mortgage_full_schedule",
                    "reporting.view_net_worth",
                    "reporting.table_net_worth",
                    "reporting.view_monthly_finance",
                    "reporting.view_yearly_finance",
                    "reporting.view_yearly_net_worth_accounts",
                ):
                    rows = db_client.run_query(f"SELECT * FROM {view_name}")
                    self.assertIsInstance(rows, list)

                owners = db_client.run_query("SELECT owner_name FROM accounts.dim_owners")
                self.assertEqual(owners[0]["owner_name"], expected_owner)
                cats = {r["category"] for r in db_client.run_query("SELECT category FROM categories.dim_categories")}
                self.assertIn(expected_cat, cats)

                bundle = dashboard_service.load_dashboard_analytics_bundle(
                    monthly_view_id=config.MONTHLY_FINANCE_VIEW_ID,
                    yearly_view_id=config.YEARLY_FINANCE_VIEW_ID,
                    nw_table_id=config.NET_WORTH_TABLE_ID,
                    tx_table_id=config.get_table_id(),
                    accounts_table_id=config.ACCOUNTS_TABLE_ID,
                    stocks_table_id=config.STOCKS_TABLE_ID,
                    mortgage_schedule_view_id=config.MORTGAGE_SCHEDULE_VIEW_ID,
                )
                self.assertTrue(bundle["monthly_df"].empty)

    def test_03_property_without_mortgage_appears_in_net_worth(self):
        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "prop_only.duckdb")
            duckdb_schema.init_empty_db(db_p, language="fr")
            con = duckdb.connect(db_p)
            con.execute("INSERT INTO assets.dim_property_assets VALUES ('Appartement', DATE '2026-01-10', 250000.0)")
            con.close()

            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="u_prop", db_path=db_p)
            )
            ok, err = db_client.update_net_worth_table()
            self.assertTrue(ok, err)
            nw = db_client.run_query("SELECT wealth_source, closing_balance FROM reporting.table_net_worth")
            self.assertTrue(any(r["wealth_source"] == "Appartement" and r["closing_balance"] == 250000.0 for r in nw))

    def test_04_multi_user_isolation_and_duckdb_sandbox(self):
        with tempfile.TemporaryDirectory() as td:
            db_a = os.path.join(td, "a.duckdb")
            db_b = os.path.join(td, "b.duckdb")
            duckdb_schema.init_empty_db(db_a, language="en")
            duckdb_schema.init_empty_db(db_b, language="fr")

            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="user_a", db_path=db_a)
            )
            ok_a, _ = accounts_service.create_and_link_open_banking_account("Account A", "BankA", "uid-a")
            self.assertTrue(ok_a)
            scope_a = config.get_cache_scope()

            # Verify enable_external_access=false blocks host file reads
            with self.assertRaises(Exception):
                db_client.run_query("SELECT * FROM read_csv_auto('/etc/hosts')")

            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="user_b", db_path=db_b)
            )
            scope_b = config.get_cache_scope()
            self.assertNotEqual(scope_a, scope_b)
            accs_b = accounts_service.get_dim_accounts_df(config.ACCOUNTS_TABLE_ID)
            self.assertTrue(accs_b.empty)

    def test_05_cookie_hmac_oauth_state_and_conflict_detection(self):
        secret = b"unit-test-secret-key"
        token = google_auth._sign_sid("sid_abc123", secret)
        self.assertEqual(google_auth._verify_cookie_token(token, secret), "sid_abc123")
        self.assertIsNone(google_auth._verify_cookie_token(token + "tamper", secret))

        st_val = google_auth._create_oauth_state()
        self.assertTrue(st_val.startswith("gauth:"))
        self.assertTrue(google_auth._consume_oauth_state(st_val))
        # Replay must be rejected
        self.assertFalse(google_auth._consume_oauth_state(st_val))

        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "conflict.duckdb")
            duckdb_schema.init_empty_db(db_p, language="fr")
            sess = google_auth.FamilySession(
                sid="sid_conflict",
                user_id="u_c",
                email="test@example.com",
                display_name="Test",
                access_token="tok",
                refresh_token="ref",
                token_expires_at=9999999999.0,
                db_path=db_p,
                drive_folder_id="fld1",
                drive_file_id="file1",
                drive_revision_id="rev_1",
            )
            with mock.patch.object(
                gdrive_client,
                "get_file_metadata",
                return_value={"id": "file1", "headRevisionId": "rev_2"},
            ):
                ok, msg = google_auth.sync_session_to_drive(sess, reason="test", background=False)
                self.assertFalse(ok)
                self.assertTrue(sess.conflict_pending)
                self.assertIn("rev_2", msg)

            # Force overwrite succeeds and clears conflict flag
            with mock.patch.object(
                gdrive_client,
                "upload_db_file",
                return_value={"id": "file1", "headRevisionId": "rev_3"},
            ):
                ok2, _ = google_auth.sync_session_to_drive(
                    sess, reason="force", background=False, force_overwrite=True
                )
                self.assertTrue(ok2)
                self.assertFalse(sess.conflict_pending)
                self.assertEqual(sess.drive_revision_id, "rev_3")

            # Destroy session wipes DB file from disk/RAM
            with google_auth._SESSIONS_LOCK:
                google_auth._SESSIONS[sess.sid] = sess
            google_auth.destroy_session(sess.sid)
            self.assertFalse(os.path.exists(db_p))

    def test_06_settings_persistence_and_i18n(self):
        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "finoob_settings_test.duckdb")
            duckdb_schema.init_empty_db(db_p, language="fr")
            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="u_set", db_path=db_p)
            )
            s0 = settings_service.get_household_settings()
            self.assertEqual(s0["language"], "fr")
            self.assertEqual(i18n.t("nav.dashboard"), "Tableau de bord")

            ok, _ = settings_service.save_household_settings({"language": "en", "module_mortgage": True})
            self.assertTrue(ok)
            s1 = settings_service.get_household_settings()
            self.assertEqual(s1["language"], "en")
            self.assertTrue(s1["module_mortgage"])
            self.assertEqual(i18n.t("nav.dashboard"), "Dashboard")

    def test_07_initial_import_balance_calibration(self):
        import pandas as pd
        from backend.domain import transaction_logic
        from backend.services import ingestion_service

        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "finoob_init_import.duckdb")
            duckdb_schema.init_empty_db(db_p, language="fr")
            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="u_init", db_path=db_p)
            )
            ok_acc, _ = accounts_service.create_and_link_open_banking_account("Checking", "TestBank", "uid-init")
            self.assertTrue(ok_acc)
            acc_id = next(iter(accounts_service.get_linked_open_banking_accounts().keys()))

            raw_df = pd.DataFrame(
                [
                    {"date": pd.Timestamp("2026-11-01"), "debit": 300.0, "credit": 0.0, "description": "Rent"},
                    {"date": pd.Timestamp("2026-11-10"), "debit": 150.0, "credit": 0.0, "description": "Groceries"},
                ]
            )
            live_bal = {"amount": 1000.0, "type": "XPCD"}
            new_tx, warn, _ = ingestion_service._deduplicate_and_categorize(
                raw_df,
                config.get_table_id(),
                acc_id,
                {},
                live_bank_balance=live_bal,
            )
            self.assertIsNone(warn)
            self.assertAlmostEqual(float(new_tx.iloc[0]["balance"]), 1150.0, places=2)
            self.assertAlmostEqual(float(new_tx.iloc[-1]["balance"]), 1000.0, places=2)

            val = transaction_logic.validate_import_batch(
                new_tx,
                latest_bq_tx=None,
                live_bank_balance=live_bal,
                marker_warning=warn,
            )
            self.assertTrue(val["all_passed"], f"Unexpected issues: {val['issues']}")
            self.assertEqual(val["issues"], [])
            self.assertAlmostEqual(val["start_balance"], 1450.0, places=2)

            # Save batch via save_multi_account_transactions_workflow and confirm dashboard immediately populates
            save_df = new_tx.copy()
            save_df["account_id"] = acc_id
            save_df["account"] = "Checking"
            save_df["category"] = "Courses & Alimentation"
            save_df["label"] = "Test"
            n_saved, n_accs, ok_nw, err_nw = ingestion_service.save_multi_account_transactions_workflow(
                config.get_table_id(), save_df
            )
            self.assertEqual(n_saved, 2)
            self.assertEqual(n_accs, 1)
            self.assertTrue(ok_nw, err_nw)

            bundle_after = dashboard_service.load_dashboard_analytics_bundle(
                monthly_view_id=config.MONTHLY_FINANCE_VIEW_ID,
                yearly_view_id=config.YEARLY_FINANCE_VIEW_ID,
                nw_table_id=config.NET_WORTH_TABLE_ID,
                tx_table_id=config.get_table_id(),
                accounts_table_id=config.ACCOUNTS_TABLE_ID,
                stocks_table_id=config.STOCKS_TABLE_ID,
                mortgage_schedule_view_id=config.MORTGAGE_SCHEDULE_VIEW_ID,
            )
            self.assertFalse(bundle_after["monthly_df"].empty, "Dashboard monthly_df must populate after save!")
            bal_col = "net_worth" if "net_worth" in bundle_after["monthly_df"].columns else "EOM_total_balance"
            self.assertAlmostEqual(float(bundle_after["monthly_df"].iloc[0][bal_col]), 1000.0, places=2)

            # Subsequent import with missing marker must STILL fail validation strictly
            val_sub = transaction_logic.validate_import_batch(
                new_tx,
                latest_bq_tx={"balance": 500.0},
                live_bank_balance=live_bal,
                marker_warning="Marker not found.",
            )
            self.assertFalse(val_sub["all_passed"])
            self.assertTrue(any("Handshake Marker Missing" in i for i in val_sub["issues"]))

    def test_08_translate_default_categories_fr_to_en_and_back(self):
        import pandas as pd
        from backend.services import ingestion_service

        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "finoob_tr_cats.duckdb")
            duckdb_schema.init_empty_db(db_p, language="fr")
            user_context.set_current_context(
                user_context.UserContext(mode="family_gdrive", user_id="u_tr", db_path=db_p)
            )
            # Add a custom category + a transaction tagged with a default French category
            con = duckdb.connect(db_p)
            con.execute(
                "INSERT INTO categories.dim_categories VALUES ('Vacances Été', 'Discretionary', [], CURRENT_TIMESTAMP)"
            )
            con.close()
            accounts_service.create_and_link_open_banking_account("Compte", "DemoBank", "uid-tr")
            acc_id = next(iter(accounts_service.get_linked_open_banking_accounts().keys()))
            tx_df = pd.DataFrame(
                [
                    {
                        "date": pd.Timestamp("2026-11-05"),
                        "debit": 85.0,
                        "credit": 0.0,
                        "description": "Super U",
                        "balance": 500.0,
                        "account_id": acc_id,
                        "account": "Compte",
                        "category": "Courses & Alimentation",
                        "label": "Super U",
                    }
                ]
            )
            ingestion_service.save_multi_account_transactions_workflow(config.get_table_id(), tx_df)

            # Translate FR -> EN
            ok, msg = settings_service.translate_default_categories("en")
            self.assertTrue(ok, msg)
            cats_en = {r["category"] for r in db_client.run_query("SELECT category FROM categories.dim_categories")}
            self.assertIn("Groceries", cats_en)
            self.assertNotIn("Courses & Alimentation", cats_en)
            self.assertIn("Vacances Été", cats_en)  # Custom category untouched!

            tx_cats = [r["category"] for r in db_client.run_query("SELECT category FROM bank_transactions.transactions")]
            self.assertEqual(tx_cats, ["Groceries"])
            owners_en = [r["owner_name"] for r in db_client.run_query("SELECT owner_name FROM accounts.dim_owners")]
            self.assertIn("Joint", owners_en)

            # Translate back EN -> FR
            ok2, msg2 = settings_service.translate_default_categories("fr")
            self.assertTrue(ok2, msg2)
            tx_cats_fr = [r["category"] for r in db_client.run_query("SELECT category FROM bank_transactions.transactions")]
            self.assertEqual(tx_cats_fr, ["Courses & Alimentation"])

    def test_09_versioned_migrations_views_refresh_and_drive_backup(self):
        """
        Verifies:
          1. Fresh `init_empty_db` is stamped at `LATEST_SCHEMA_VERSION` + current `views_checksum` (no-op on open).
          2. Legacy DB (`v0`, missing `owner` column, stale view) upgrades via `migrate_db`, invokes pre-upgrade backup once,
             and becomes a fast no-op on subsequent opens.
          3. Changing `views_checksum` refreshes SQL views automatically without bumping `schema_version`.
          4. Family `_run_family_db_migrations` uploads a timestamped backup + syncs upgraded DB back to Drive.
        """
        import time
        from backend.infrastructure import db_migrations

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Fresh DB starts up-to-date
            fresh_db = os.path.join(tmp, "finoob_fresh.duckdb")
            duckdb_schema.init_empty_db(fresh_db, language="fr")
            info = db_migrations.get_db_schema_info(fresh_db)
            self.assertEqual(info["schema_version"], db_migrations.LATEST_SCHEMA_VERSION)
            self.assertTrue(info["up_to_date"])
            db_migrations.clear_migrated_cache(fresh_db)
            noop = db_migrations.migrate_db(fresh_db)
            self.assertFalse(noop["changed"])
            self.assertFalse(noop["backup_taken"])

            # 2. Legacy DB (v0 without owner col, dim_owners, or schema_version)
            legacy_db = os.path.join(tmp, "finoob_legacy.duckdb")
            duckdb_schema.init_empty_db(legacy_db, language="en")
            con = duckdb.connect(legacy_db)
            con.execute("ALTER TABLE accounts.dim_accounts DROP COLUMN owner")
            con.execute("DROP TABLE accounts.dim_owners")
            con.execute("DELETE FROM settings.dim_config WHERE key IN ('schema_version', 'views_checksum')")
            con.execute("CREATE OR REPLACE VIEW reporting.view_monthly_finance AS SELECT 'stale' AS month")
            con.close()

            backup_calls = []

            def _backup_cb(p, from_v, to_v):
                backup_calls.append((p, from_v, to_v))

            db_migrations.clear_migrated_cache(legacy_db)
            res = db_migrations.migrate_db(legacy_db, pre_upgrade_backup_cb=_backup_cb)
            self.assertTrue(res["changed"])
            self.assertEqual(res["from_version"], 0)
            self.assertEqual(res["to_version"], db_migrations.LATEST_SCHEMA_VERSION)
            self.assertTrue(res["backup_taken"])
            self.assertEqual(len(backup_calls), 1)
            self.assertEqual(backup_calls[0][1:], (0, db_migrations.LATEST_SCHEMA_VERSION))

            # Verify owner column restored & stale view replaced
            con = duckdb.connect(legacy_db, read_only=True)
            acc_cols = [r[0] for r in con.execute("DESCRIBE accounts.dim_accounts").fetchall()]
            self.assertIn("owner", acc_cols)
            mf_cols = [r[0] for r in con.execute("DESCRIBE reporting.view_monthly_finance").fetchall()]
            self.assertIn("savings_rate", mf_cols)
            con.close()

            # Second run is a no-op
            res2 = db_migrations.migrate_db(legacy_db, pre_upgrade_backup_cb=_backup_cb)
            self.assertFalse(res2["changed"])
            self.assertEqual(len(backup_calls), 1)

            # 3. Stale views_checksum refreshes views automatically even at LATEST_SCHEMA_VERSION
            con = duckdb.connect(legacy_db)
            con.execute("UPDATE settings.dim_config SET value = 'outdated_hash' WHERE key = 'views_checksum'")
            con.execute("CREATE OR REPLACE VIEW reporting.view_yearly_finance AS SELECT 1999 AS year")
            con.close()
            db_migrations.clear_migrated_cache(legacy_db)
            res3 = db_migrations.migrate_db(legacy_db, pre_upgrade_backup_cb=_backup_cb)
            self.assertTrue(res3["changed"])
            self.assertTrue(res3["views_refreshed"])
            self.assertEqual(res3["applied_migrations"], [])
            self.assertFalse(res3["backup_taken"])
            con = duckdb.connect(legacy_db, read_only=True)
            yf_cols = [r[0] for r in con.execute("DESCRIBE reporting.view_yearly_finance").fetchall()]
            self.assertIn("savings_rate", yf_cols)
            con.close()

            # 4. Family mode _run_family_db_migrations uploads backup & syncs upgraded DB to Drive
            fam_db = os.path.join(tmp, "finoob_fam_legacy.duckdb")
            duckdb_schema.init_empty_db(fam_db, language="fr")
            con = duckdb.connect(fam_db)
            con.execute("DELETE FROM settings.dim_config WHERE key IN ('schema_version', 'views_checksum')")
            con.close()

            sess = google_auth.FamilySession(
                sid="sid_mig_test",
                user_id="uid_mig",
                email="family@example.com",
                display_name="Family Test",
                access_token="tok_mig",
                refresh_token="ref_mig",
                token_expires_at=time.time() + 3600,
                db_path=fam_db,
                drive_folder_id="folder_mig",
                drive_file_id="file_mig",
                drive_revision_id="rev_before",
            )
            uploaded_names = []

            def _mock_upload(access_token, folder_id, src_path, file_id=None, expected_revision_id=None, filename="finoob.duckdb", force_overwrite=False):
                uploaded_names.append((filename, file_id))
                return {"id": file_id or "backup_file_id", "headRevisionId": "rev_after"}

            with mock.patch.object(gdrive_client, "upload_db_file", side_effect=_mock_upload):
                mig_out = google_auth._run_family_db_migrations(sess)
            self.assertTrue(mig_out["changed"])
            self.assertTrue(mig_out["backup_taken"])
            self.assertEqual(len(uploaded_names), 2)
            self.assertTrue(uploaded_names[0][0].startswith("finoob_pre_migration_v"))
            self.assertIsNone(uploaded_names[0][1])
            self.assertEqual(uploaded_names[1], ("finoob.duckdb", "file_mig"))
            self.assertEqual(sess.drive_revision_id, "rev_after")


if __name__ == "__main__":
    unittest.main(verbosity=2)
