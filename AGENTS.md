# Finoob Agent & Privacy Guidelines

This repository is **public on GitHub**. Every change MUST follow these strict privacy and configuration rules.

## Never Hardcode Personal or Institution-Specific Values

Do NOT commit any of the following into tracked source code, UI text, tooltips, comments, docs, or tests:

1. **Personal Identity & Accounts**: Real names, family member names, email addresses, account numbers, IBANs, or custom account IDs referencing real banks/people.
2. **Financial Institutions**: Specific bank names, equity broker names, pension portal/provider names, or mortgage lender names in UI strings, parser error messages, comments, or test fixtures.
   - Use generic labels in the UI and code (e.g. `"Broker"`, `"Pension Portal"`, `"Bank"`, `"Main Checking"`, `"DemoBank"`).
   - Keep bank-key CSV parser aliases, Open Banking bank presets, and bank-specific date quirks in git-ignored `.streamlit/secrets.toml` and load them via `config.py`.
3. **Employer & Equity Specifics**: Employer names, stock tickers, or employer-specific equity unit acronyms in UI copy.
   - Read the ticker via `config.STOCK_TICKER` (generic default `"STOCK"`).
   - Use generic terminology (`"Units"`, `"Shares"`, `"RSUs"`) in user-facing text.
4. **Personal Numbers & Jurisdiction Defaults**: Property valuations, default pension contributions, historical net-deposit ratios, car models, personal category examples, or jurisdiction-specific tax rates/exemptions hardcoded in UI copy.
   - Read personal tax/analytics settings (`CGT_RATE_PCT`, `CGT_ANNUAL_EXEMPTION_EUR`, `CAPITAL_LENDING_EXTRA_LABELS`, etc.) from `.streamlit/secrets.toml` via `config.py` with neutral defaults.
5. **Private Infrastructure & Credentials**: Private domains, Tailscale hostnames/IPs, Proxmox/server IPs, GCS bucket names, real Google Sheet URLs, OAuth client JSONs, `.pem` keys, or `.duckdb` files.

## Required Verification Before Committing or Pushing

- Run `scripts/pre-push.sh` (also installed as `.git/hooks/pre-commit` and `.git/hooks/pre-push`) before every commit and push.
- Whenever introducing a new configurable personal setting, add a getter/default in `config.py` and document the private key structure rather than placing the personal value in Git.
- Update `.git/privacy-blocklist.txt` (local-only, never committed) whenever new personal institutions or identifiers are introduced in `.streamlit/secrets.toml`.

## Database Schema Evolution & Release Workflow

- **Additive Migrations Only**: Prefer adding new columns (with safe defaults) or new tables over renaming/dropping existing columns so older household DuckDB files upgrade seamlessly.
- **Versioned Migrations**: Register every schema change as a new sequential entry in `backend/infrastructure/db_migrations.py` (`MIGRATIONS` / `LATEST_SCHEMA_VERSION`). Pre-migration backups and post-migration Google Drive sync happen automatically on login.
- **Canonical SQL Views**: Keep analytical views in `duckdb_schema.get_canonical_view_statements()` / `stocks_store.py`; editing any view automatically updates `views_checksum` and refreshes existing household DBs on next open.
- **Staged Releases (`master` → `family`)**: Develop and verify changes on `master` (personal staging) before fast-forwarding the `family` branch used by the shared family deployment.
- **DuckDB Version Discipline**: Test `duckdb` package upgrades on a copy of a real `.duckdb` file before deploying, and never downgrade `duckdb` after newer versions have written to household Drive files.
