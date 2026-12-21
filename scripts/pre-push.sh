#!/usr/bin/env bash
# Git pre-commit / pre-push safety hook:
# Verifies no database files, keys, secrets, private infrastructure patterns, or
# personal/institution strings are tracked or staged before committing/pushing.
# Bypass only when explicitly intended with: git commit/push --no-verify

set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"

echo "🔍 Running privacy & safety check..."

# 1. Block forbidden file types/names (tracked OR staged)
ALL_FILES="$( { git -C "${REPO_ROOT}" ls-files; git -C "${REPO_ROOT}" diff --cached --name-only --diff-filter=ACMR; } | sort -u )"
FORBIDDEN=$(printf '%s\n' "${ALL_FILES}" | grep -E '\.(duckdb|pem|key)$|secrets\.toml$|google_oauth_client\.json$' || true)
if [ -n "${FORBIDDEN}" ]; then
    echo "🚨 Blocked: Sensitive or database files are tracked/staged in Git:"
    echo "${FORBIDDEN}"
    exit 1
fi

# 2. Built-in generic regex checks + private local blocklist (.git/privacy-blocklist.txt)
BLOCKLIST="${REPO_ROOT}/.git/privacy-blocklist.txt"
python3 - "${REPO_ROOT}" "${BLOCKLIST}" <<'PY'
import os
import re
import subprocess
import sys

root, bl_path = sys.argv[1], sys.argv[2]

tracked = set(subprocess.check_output(["git", "-C", root, "ls-files"], text=True).splitlines())
staged = set(
    subprocess.check_output(
        ["git", "-C", root, "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        text=True,
    ).splitlines()
)
files = sorted(tracked | staged)

# Generic privacy patterns (safe to keep in public repo)
GENERIC_PATTERNS = [
    ("Tailscale / private .ts.net host", re.compile(r"[a-z0-9-]+\.ts\.net", re.IGNORECASE)),
    ("Tailscale CGNAT IP (100.64-127.x.x)", re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b")),
    ("Real Google Sheets URL", re.compile(r"https://docs\.google\.com/spreadsheets/d/(?!YOUR_SHEET_ID)[A-Za-z0-9_-]{15,}")),
    ("Personal email address", re.compile(r"\b[A-Za-z0-9._%+-]+@(?:gmail|yahoo|outlook|hotmail|icloud|proton|protonmail)\.[A-Za-z]{2,}\b", re.IGNORECASE)),
    ("IBAN-like account number", re.compile(r"\b(?:FR|IE|DE|ES|IT|BE|NL|PT|LU|AT|GB)\d{2}[A-Z0-9]{12,26}\b")),
]

# Files allowed to mention generic regexes/docs (this hook script itself)
SKIP_GENERIC_FILES = {"scripts/pre-push.sh"}

blocklist_terms = []
if os.path.isfile(bl_path):
    with open(bl_path, encoding="utf-8") as f:
        blocklist_terms = [
            line.strip()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]
else:
    print(f"⚠️  Warning: Local privacy blocklist not found at {bl_path} (running generic checks only).")

hits = []
for rel in files:
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        continue
    with open(p, encoding="utf-8", errors="ignore") as f:
        txt = f.read()

    if rel not in SKIP_GENERIC_FILES:
        for label, rx in GENERIC_PATTERNS:
            m = rx.search(txt)
            if m:
                # Allow obviously synthetic example emails in docs/tests
                val = m.group(0)
                if label == "Personal email address" and val.lower().startswith(("alice@", "bob@", "user@", "you@", "family@", "example@")):
                    continue
                hits.append((rel, f"{label}: '{val}'"))

    low = txt.lower()
    for term in blocklist_terms:
        if term.lower() in low:
            hits.append((rel, f"blocklist term '{term}'"))

if hits:
    print("🚨 Blocked: Personal, institution, or sensitive content found in tracked/staged files:")
    for rel, reason in hits:
        print(f"   - {rel} -> {reason}")
    sys.exit(1)
PY

echo "✅ Privacy & safety check passed."
