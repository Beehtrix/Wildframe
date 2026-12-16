#!/usr/bin/env bash
# Post-deploy watch (issue #1275): poll Prometheus for WATCH_MINUTES and exit 1
# if the 5xx ratio or p95 latency stays above its threshold. The deploy job
# runs `helm rollback` when this script fails.
#
# Environment:
#   PROMETHEUS_URL        required, e.g. https://prometheus.example.com
#   PROMETHEUS_TOKEN      optional bearer token (environment secret)
#   PROM_SELECTOR         optional label matchers added to every metric selector,
#                         e.g. namespace="wildframe-production"
#   WATCH_MINUTES         default 10
#   WATCH_INTERVAL        seconds between samples, default 30
#   MAX_ERROR_RATE        default 0.02   (2% of requests are 5xx)
#   MAX_P95_SECONDS       default 1.5
#   MIN_RPS               default 0.2    (below this the sample is "no signal", not a breach)
#   BREACH_SAMPLES        consecutive bad samples that trip the rollback, default 3
#
# Before the window starts, PROM_SELECTOR must match at least one series
# (count(http_requests_total{...}) > 0), else the script exits 1.
# A sample is bad when traffic >= MIN_RPS and (error ratio > MAX_ERROR_RATE or
# p95 > MAX_P95_SECONDS), OR when Prometheus cannot be queried. An unobservable
# production release is treated as a failed one: the job rolls back rather than
# leaving a release nobody can see.
# Metric names match infrastructure/prometheus/rules/wildframe-alerts.yml.
set -uo pipefail

URL="${PROMETHEUS_URL:-}"
if [ -z "$URL" ]; then
  echo "[watch] PROMETHEUS_URL is required" >&2
  exit 2
fi
URL="${URL%/}"
MINUTES="${WATCH_MINUTES:-10}"
INTERVAL="${WATCH_INTERVAL:-30}"
MAX_ERR="${MAX_ERROR_RATE:-0.02}"
MAX_P95="${MAX_P95_SECONDS:-1.5}"
MIN_RPS="${MIN_RPS:-0.2}"
NEED="${BREACH_SAMPLES:-3}"
SEL="${PROM_SELECTOR:-}"
SEL5="status_code=~\"5..\""
[ -n "$SEL" ] && SEL5="$SEL,$SEL5"

Q_RPS="sum(rate(http_requests_total{${SEL}}[2m]))"
Q_ERR="sum(rate(http_requests_total{${SEL5}}[2m])) / sum(rate(http_requests_total{${SEL}}[2m]))"
Q_P95="histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{${SEL}}[2m])))"

auth=()
[ -n "${PROMETHEUS_TOKEN:-}" ] && auth=(-H "Authorization: Bearer ${PROMETHEUS_TOKEN}")

# query PROMQL -> prints the scalar, "NODATA" for an empty/NaN result, or "ERROR"
query() {
  local out
  out="$(curl -sS --max-time 20 "${auth[@]}" "$URL/api/v1/query" --data-urlencode "query=$1" 2>/dev/null)" || { echo ERROR; return; }
  python3 - "$out" <<'PY'
import json, math, sys
try:
    d = json.loads(sys.argv[1])
    assert d["status"] == "success"
    r = d["data"]["result"]
    if not r:
        print("NODATA")
    else:
        v = float(r[0]["value"][1])
        print("NODATA" if math.isnan(v) else v)
except Exception:
    print("ERROR")
PY
}

gt() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)' "$1" "$2"; }
ge() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) >= float(sys.argv[2]) else 1)' "$1" "$2"; }

# Preflight: the selector must match real series, otherwise every sample below
# would read "no signal" and the watch would pass vacuously. Fail closed (the
# deploy job rolls back), same as Prometheus being unreachable.
series="$(query "count(http_requests_total{${SEL}})")"
if [ "$series" = ERROR ]; then
  echo "[watch] PREFLIGHT FAILED: prometheus query failed. Cannot observe this release. Roll back."
  exit 1
fi
if [ "$series" = ERROR ] || [ "$series" = NODATA ] || ! gt "$series" 0; then
  echo "[watch] PREFLIGHT FAILED: PROM_SELECTOR='${SEL}' matches no http_requests_total series (got: $series). Cannot observe this release. Roll back."
  exit 1
fi
echo "[watch] preflight ok: $series series match"

end=$(( $(date +%s) + MINUTES * 60 ))
streak=0
samples=0
echo "[watch] ${MINUTES} min, every ${INTERVAL}s; trip: error>${MAX_ERR} or p95>${MAX_P95}s at >=${MIN_RPS} rps for ${NEED} samples in a row"
while :; do
  samples=$((samples + 1))
  rps="$(query "$Q_RPS")"; err="$(query "$Q_ERR")"; p95="$(query "$Q_P95")"
  bad=0; why=""
  if [ "$rps" = ERROR ] || [ "$err" = ERROR ] || [ "$p95" = ERROR ]; then
    bad=1; why="prometheus query failed"
  elif [ "$rps" = NODATA ] || ! ge "$rps" "$MIN_RPS"; then
    why="no signal (rps=$rps)"
  else
    if [ "$err" != NODATA ] && gt "$err" "$MAX_ERR"; then bad=1; why="error ratio $err > $MAX_ERR"; fi
    if [ "$p95" != NODATA ] && gt "$p95" "$MAX_P95"; then bad=1; why="${why:+$why; }p95 ${p95}s > ${MAX_P95}s"; fi
    [ "$bad" = 0 ] && why="ok"
  fi
  if [ "$bad" = 1 ]; then streak=$((streak + 1)); else streak=0; fi
  echo "[watch] sample $samples rps=$rps err=$err p95=$p95 -> ${why} (bad streak $streak/$NEED)"
  if [ "$streak" -ge "$NEED" ]; then
    echo "[watch] BREACH: $NEED consecutive bad samples. Roll back."
    exit 1
  fi
  [ "$(date +%s)" -ge "$end" ] && break
  sleep "$INTERVAL"
done
echo "[watch] window clean after $samples samples"
