#!/bin/bash
# Lighthouse on the production build, with the mock API standing in for the backend.
# Usage: apps/web/scripts/lighthouse.sh [path ...]   (default: / /framework-lab /contact)
# Needs a Chrome or Chromium: CHROME_PATH, or the one Playwright installed (npx playwright install chromium).
set -euo pipefail
cd "$(dirname "$0")/.."
CHROME="${CHROME_PATH:-$(find "$HOME/Library/Caches/ms-playwright" "$HOME/.cache/ms-playwright" -name 'chrome-headless-shell' -type f 2>/dev/null | head -1 || true)}"
[ -n "$CHROME" ] || { echo "no Chrome found: set CHROME_PATH" >&2; exit 1; }
npm run build >/dev/null
node scripts/mock-api.mjs >/dev/null & MOCK=$!
VITE_API_PROXY=http://localhost:8099 npm run preview >/dev/null 2>&1 & PREVIEW=$!
trap 'kill $MOCK $PREVIEW 2>/dev/null' EXIT
sleep 3
for path in "${@:-/ /framework-lab /contact}"; do
  for p in $path; do
    out="$(mktemp -t lighthouse).json"
    npx -y lighthouse "http://localhost:4173$p" --chrome-path="$CHROME" --chrome-flags="--headless --no-sandbox" \
      --only-categories=performance,accessibility,best-practices,seo --output=json --output-path="$out" --quiet >/dev/null 2>&1
    python3 - "$p" "$out" <<'PY'
import json, sys
d = json.load(open(sys.argv[2]))
scores = {k: round(v["score"] * 100) for k, v in d["categories"].items()}
print(f"{sys.argv[1]:45s} {scores}")
sys.exit(0 if all(v >= 90 for v in scores.values()) else 1)
PY
  done
done
