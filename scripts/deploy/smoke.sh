#!/usr/bin/env bash
# Post-deploy smoke test (issue #1275). Replaces the old scripts/smoke-tests.sh
# placeholder, which printed a stub message and exited 0.
#
# Every check is a real HTTP request and every failure is fatal: the script
# exits 1 after running ALL checks, so one run reports every broken route.
#
# Environment:
#   SMOKE_BASE_URL      required. Public base URL, e.g. https://staging.wildframe.com
#                       The ingress exposes only /api, so this covers API journeys.
#   SMOKE_INTERNAL_URL  optional. A URL that reaches the api-gateway directly
#                       (the pipeline port-forwards the Service) for /health and
#                       /ready, which the ingress does not expose. When unset,
#                       /health and /ready are requested on SMOKE_BASE_URL.
#   SMOKE_RETRIES       attempts per check (default 6), SMOKE_RETRY_DELAY seconds (default 10).
#                       Covers ingress/DNS settling right after a rollout.
#
# Journeys (read-only; no accounts or data are created):
#   gateway /health, gateway /ready
#   GET  /api/v1/genres                       -> 200, JSON array/object
#   GET  /api/v1/content?page=1&page_size=1   -> 200, JSON
#   GET  /api/v1/auth/me (no token)           -> 401/403, never 5xx
#
# These are the routes scripts/compose-smoke.sh already probes on the dev stack
# (AGENTS.md section 26: a healthy service can still 500 on every real route).
set -uo pipefail

BASE="${SMOKE_BASE_URL:-}"
INTERNAL="${SMOKE_INTERNAL_URL:-$BASE}"
RETRIES="${SMOKE_RETRIES:-6}"
DELAY="${SMOKE_RETRY_DELAY:-10}"

if [ -z "$BASE" ]; then
  echo "[smoke] SMOKE_BASE_URL is required" >&2
  exit 2
fi
BASE="${BASE%/}"
INTERNAL="${INTERNAL%/}"

failures=0
body_file="$(mktemp)"
trap 'rm -f "$body_file"' EXIT

# check NAME URL "ALLOWED_CODES (space separated)" [json]
check() {
  local name="$1" url="$2" allowed="$3" want_json="${4:-}" attempt=1 code ok
  while :; do
    code="$(curl -sS -o "$body_file" -w '%{http_code}' --max-time 20 "$url" 2>/dev/null || true)"
    code="${code:-000}"
    ok=0
    for a in $allowed; do [ "$code" = "$a" ] && ok=1; done
    if [ "$ok" = 1 ] && [ "$want_json" = json ]; then
      python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$body_file" 2>/dev/null || ok=0
    fi
    if [ "$ok" = 1 ]; then
      echo "[smoke] PASS $name -> $code"
      return 0
    fi
    if [ "$attempt" -ge "$RETRIES" ]; then
      echo "[smoke] FAIL $name -> $code (wanted: $allowed${want_json:+, valid JSON}) $url"
      head -c 300 "$body_file" 2>/dev/null | sed 's/^/[smoke]   body: /'
      echo
      failures=$((failures + 1))
      return 1
    fi
    attempt=$((attempt + 1))
    sleep "$DELAY"
  done
}

check "gateway health"      "$INTERNAL/health" "200"
check "gateway readiness"   "$INTERNAL/ready"  "200"
check "content genres"      "$BASE/api/v1/genres" "200" json
check "content catalog"     "$BASE/api/v1/content?page=1&page_size=1" "200" json
check "auth rejects anonymous" "$BASE/api/v1/auth/me" "401 403"

if [ "$failures" -gt 0 ]; then
  echo "[smoke] $failures check(s) failed"
  exit 1
fi
echo "[smoke] all checks passed"
