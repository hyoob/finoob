#!/usr/bin/env bash
# Git pre-push safety hook: verifies no database files, keys, secrets, or personal strings are tracked before pushing.
# Bypass when needed with: git push --no-verify

set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"

echo "🔍 Running pre-push safety check..."
FORBIDDEN=$(git -C "${REPO_ROOT}" ls-files | grep -E '\.(duckdb|pem)$|secrets\.toml$|google_oauth_client\.json$' || true)
if [ -n "${FORBIDDEN}" ]; then
    echo "🚨 Push blocked: Sensitive or database files are tracked in Git:"
    echo "${FORBIDDEN}"
    exit 1
fi

BLOCKLIST="${REPO_ROOT}/.git/privacy-blocklist.txt"
if [ -f "${BLOCKLIST}" ]; then
    python3 - "${REPO_ROOT}" "${BLOCKLIST}" <<'PY'
import os, subprocess, sys
root, bl_path = sys.argv[1], sys.argv[2]
terms = [l.strip() for l in open(bl_path, encoding="utf-8") if l.strip() and not l.strip().startswith("#")]
files = subprocess.check_output(["git", "-C", root, "ls-files"], text=True).splitlines()
hits = []
for rel in files:
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        continue
    txt = open(p, encoding="utf-8", errors="ignore").read()
    low = txt.lower()
    for t in terms:
        if t.lower() in low:
            hits.append((rel, t))
if hits:
    print("🚨 Push blocked: Personal/sensitive terms found in tracked files:")
    for rel, t in hits:
        print(f"   - {rel} matched '{t}'")
    sys.exit(1)
PY
fi

echo "✅ Pre-push check passed."
