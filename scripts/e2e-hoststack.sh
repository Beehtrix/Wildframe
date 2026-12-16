#!/usr/bin/env bash
# e2e-hoststack.sh - the Wildframe stack for E2E tests WITHOUT `docker build`.
#
#   infra    Docker Hub containers: postgres, redis, kafka+zookeeper (the real compose
#            definitions: SASL_SSL, ACLs, real kafka-init), elasticsearch, mailpit
#   services poetry venv + uvicorn on the host, env GENERATED from
#            deployments/docker-compose.dev.yml (so it cannot drift from compose)
#   web      optional Next.js dev server (HTTPS) - `up web`
#
# usage: scripts/e2e-hoststack.sh <command> [args]
#   up [svc ... | web | infra]   start (idempotent) and WAIT for health; default = infra + all
#                                services (not web). Exit 1 if anything is unhealthy.
#   stop <svc ...>               stop individual services (infra untouched); `up <svc>` starts them again
#   down                         stop services, remove containers and volumes (clean slate)
#   status                       one line per component; exit 1 if a running component is unhealthy
#   logs <svc> [lines]           tail a service log (follow with HS_LOG_FOLLOW=1)
#   venv [svc ...]               create the poetry venvs (one at a time; honours HS_LOCK_FILE)
#   schemas [svc ...]            create tables via scripts/schema_bootstrap.py (needs infra up)
#   pull                         pull the infra images, sequentially (Docker Hub 429s on parallel pulls)
#   -h | --help                  this text
# exit codes: 0 ok | 1 a component failed or is unhealthy | 2 usage error | 3 prerequisite missing
#
# Ports (host): gateway https://127.0.0.1:8000 (TLS, dev cert), postgres 55432, redis 56379,
#   kafka localhost:9092, elasticsearch 9200, mailpit smtp 1025 / http 8025, web https://localhost:3000.
#   Every other service binds 127.10.0.N:8000 (N = its position in ALL_SERVICES below).
#
# Environment (all optional):
#   HS_STATE_DIR   logs, pids, generated env, JWT key   (default: <repo>/.e2e-stack, gitignored)
#   HS_SERVICES    services started by a bare `up`      (default: all but HS_SKIP_SERVICES)
#   HS_SKIP_SERVICES  default "" ; HS_SCHEMA_TOLERATE  services whose schema failure is only a warning
#   HS_VENV_ROOT   reuse venvs at <root>/<svc>/.venv    (default: <repo>/services/<svc>/.venv)
#   HS_LOCK_FILE   flock file taken around `poetry install` (shared machines)
#   HS_KAFKA=1 HS_ES=1 HS_MAIL=1 HS_S3=0 HS_JAEGER=0   which infra to start
#   HS_E2E_LIMITS=1  raise the rate limits (see below); 0 = shipped limits
#   HS_HEALTH_TIMEOUT=120  seconds to wait per service   HS_KAFKA_INIT_TIMEOUT=900
#   HS_PG_PORT=55432 HS_REDIS_PORT=56379 ES_IMAGE=elasticsearch:8.9.2 PGIMG=postgres:15
#
# Traps this script exists to keep solved (see also tests/e2e/README.md):
#   T2 name resolution: the gateway hard-codes http://<service>:8000 and every container
#      listens on :8000 (AGENTS.md s16). Each service gets its own loopback IP and a resolver
#      shim (scripts/e2e/shim/sitecustomize.py) maps the names; /etc/hosts is not edited.
#      uvloop bypasses socket.getaddrinfo, so uvicorn MUST run with --loop asyncio.
#   T4 JWT keys: auth-service generates an in-memory RSA key per process in development, so
#      every restart would invalidate all tokens. One key is generated once and passed as
#      JWT_PRIVATE_KEY, so restarts keep tokens valid.
#   T5 kafka-init: topics and ACLs exist only after the one-shot kafka-init (one JVM per ACL,
#      several minutes). Run once per Kafka volume (flag file), removed by `down`.
#   T7 rate limits: the shipped limits (gateway auth 5/60s + burst 10/10s per IP, registration 3/h, login
#      5/15min) are below what ONE journey needs. HS_E2E_LIMITS=1 (default) raises them for
#      this local stack only. Use HS_E2E_LIMITS=0 for tests of the shipped limits.
#   T8 Docker Hub 429: images are pulled sequentially with retry (scripts/e2e/pull_images.sh).
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SELF_DIR/.." && pwd)"
E2E_DIR="$SELF_DIR/e2e"
COMPOSE="$REPO/deployments/docker-compose.dev.yml"
STATE="${HS_STATE_DIR:-$REPO/.e2e-stack}"
LOGS="$STATE/logs"; PIDS="$STATE/pids"; ENVD="$STATE/env"
KPROJ="wf-e2e-kafka"        # compose project for zookeeper + kafka + kafka-init
CPFX="wf-e2e"              # prefix of the plain containers
export HS_PG_PORT="${HS_PG_PORT:-55432}" HS_REDIS_PORT="${HS_REDIS_PORT:-56379}"
HS_KAFKA="${HS_KAFKA:-1}" HS_ES="${HS_ES:-1}" HS_MAIL="${HS_MAIL:-1}" HS_S3="${HS_S3:-0}" HS_JAEGER="${HS_JAEGER:-0}"
HS_HEALTH_TIMEOUT="${HS_HEALTH_TIMEOUT:-120}"
HS_KAFKA_INIT_TIMEOUT="${HS_KAFKA_INIT_TIMEOUT:-900}"
HS_SKIP_SERVICES="${HS_SKIP_SERVICES:-}"
# TODO(f1): billing-service cannot bootstrap its schema on main (payout_ledger is declared in two
# metadata sets). Remove this default once that is fixed; until then it is reported, not fatal.
HS_SCHEMA_TOLERATE="${HS_SCHEMA_TOLERATE:-billing-service}"
PGIMG="${PGIMG:-postgres:15}"
ES_IMAGE="${ES_IMAGE:-elasticsearch:8.9.2}"     # docker.elastic.co (compose's image) is blocked on some networks
POETRY_VIRTUALENVS_IN_PROJECT=true; export POETRY_VIRTUALENVS_IN_PROJECT

# name:loopback-octet (api-gateway is the exception: it binds 127.0.0.1 with TLS)
ALL_SERVICES="api-gateway:1 auth-service:2 user-service:3 content-service:4 streaming-service:5 search-service:6 admin-service:7 recommendation-service:8 billing-service:9 analytics-service:10 notification-service:11 media-pipeline:12 creators-service:13 moderation-service:14 uploads-service:15"

if [ "${HS_E2E_LIMITS:-1}" = 1 ]; then
  # the gateway ALSO has burst ceilings (RATE_LIMIT_BURST_AUTH = 10 per 10 s) that bind first
  export HSX_RATE_LIMIT_AUTH=100000 HSX_RATE_LIMIT_DEFAULT=100000 HSX_RATE_LIMIT_SEARCH=100000 \
         HSX_RATE_LIMIT_BURST_AUTH=100000 HSX_RATE_LIMIT_BURST_DEFAULT=100000 HSX_RATE_LIMIT_BURST_SEARCH=100000 \
         HSX_REGISTRATION_RATE_LIMIT_ATTEMPTS=100000 HSX_LOGIN_RATE_LIMIT_ATTEMPTS=100000 \
         HSX_EMAIL_VERIFY_RATE_LIMIT_ATTEMPTS=100000 HSX_MFA_VERIFY_RATE_LIMIT_ATTEMPTS=100000 \
         HSX_MFA_LOGIN_VERIFY_RATE_LIMIT_ATTEMPTS=100000 HSX_MFA_SETUP_RATE_LIMIT_ATTEMPTS=100000 HSX_MFA_DISABLE_RATE_LIMIT_ATTEMPTS=100000 HSX_STEP_UP_RATE_LIMIT_ATTEMPTS=100000
fi

usage() { sed -n '2,/^set -uo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }
die() { echo "e2e-hoststack: $*" >&2; exit "${2:-1}"; }
names_of() { for e in $ALL_SERVICES; do echo "${e%%:*}"; done; }
ip_of() { for e in $ALL_SERVICES; do [ "${e%%:*}" = "$1" ] && { echo "127.10.0.${e##*:}"; return; }; done; }
is_service() { local e; for e in $ALL_SERVICES; do [ "${e%%:*}" = "$1" ] && return 0; done; return 1; }
venv_dir() { echo "${HS_VENV_ROOT:-$REPO/services}/$1/.venv"; }
venv_ok() { [ -x "$(venv_dir "$1")/bin/uvicorn" ]; }
pid_alive() { [ -f "$PIDS/$1.pid" ] && kill -0 "$(cat "$PIDS/$1.pid")" 2>/dev/null; }
in_list() { local x="$1"; shift; for i in "$@"; do [ "$i" = "$x" ] && return 0; done; return 1; }

hostmap() { local out="" e; for e in $ALL_SERVICES; do out+="${e%%:*}=127.10.0.${e##*:},"; done; echo "${out%,}"; }

prereqs() {
  command -v docker >/dev/null || die "docker not found" 3
  docker info >/dev/null 2>&1 || die "docker daemon is not running (start it, e.g. dockerd &)" 3
  docker compose version >/dev/null 2>&1 || die "docker compose plugin not found" 3
  command -v curl >/dev/null || die "curl not found" 3
  command -v openssl >/dev/null || die "openssl not found" 3
  python3 -c 'import yaml' 2>/dev/null || die "python3 with PyYAML is required (hoststack_env.py reads the compose file)" 3
  mkdir -p "$LOGS" "$PIDS" "$ENVD"
}

jwt_key() {
  [ -f "$STATE/jwt_private.pem" ] || { openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$STATE/jwt_private.pem" 2>/dev/null && chmod 600 "$STATE/jwt_private.pem"; } \
    || die "could not generate the JWT signing key"
}
certs() { [ -f "$REPO/apps/web/certificates/localhost.pem" ] || bash "$REPO/scripts/generate-dev-certs.sh" >/dev/null || die "generate-dev-certs.sh failed"; }
compose_k() { ( cd "$REPO" && docker compose -p "$KPROJ" -f "$COMPOSE" "$@" ); }
curl_code() { curl -sk -m "${2:-3}" -o /dev/null -w '%{http_code}' "$1" 2>/dev/null; }

# ---------------------------------------------------------------- infra
pull_images() {
  local imgs=("$PGIMG" redis:7-alpine)
  [ "$HS_KAFKA" = 1 ] && imgs+=($(python3 - "$COMPOSE" <<'PY'
import sys, yaml
d = yaml.safe_load(open(sys.argv[1]))["services"]
print(" ".join(d[s]["image"] for s in ("zookeeper", "kafka")))
PY
))
  [ "$HS_ES" = 1 ] && imgs+=("$ES_IMAGE")
  [ "$HS_MAIL" = 1 ] && imgs+=(axllent/mailpit:latest)
  [ "$HS_S3" = 1 ] && imgs+=(bitnamilegacy/minio:latest)
  [ "$HS_JAEGER" = 1 ] && imgs+=(jaegertracing/all-in-one:latest)
  bash "$E2E_DIR/pull_images.sh" "${imgs[@]}"
}

run_container() { # name, then docker run args; created once, started every time
  local n="$CPFX-$1"; shift
  docker inspect "$n" >/dev/null 2>&1 || docker run -d --name "$n" "$@" >/dev/null || return 1
  docker start "$n" >/dev/null
}

wait_for() { # desc, timeout, command...   (fails loudly)
  local desc="$1" t="$2"; shift 2
  local i; for i in $(seq 1 "$t"); do "$@" >/dev/null 2>&1 && { echo "  ready    $desc"; return 0; }; sleep 1; done
  echo "  NOT READY $desc after ${t}s" >&2; return 1
}

infra_up() {
  echo "infra:"
  certs
  pull_images || die "image pull failed (see above)"
  run_container pg -p "127.0.0.1:$HS_PG_PORT:5432" -e POSTGRES_DB=wildframe_db -e POSTGRES_USER=wildframe \
      -e POSTGRES_PASSWORD=wildframe_dev_password \
      -v "$REPO/infrastructure/database/init-databases.sql:/docker-entrypoint-initdb.d/01-init.sql:ro" "$PGIMG" || die "postgres failed to start"
  run_container redis -p "127.0.0.1:$HS_REDIS_PORT:6379" redis:7-alpine redis-server --appendonly yes || die "redis failed to start"
  [ "$HS_JAEGER" = 1 ] && { run_container jaeger -p 127.0.0.1:4317:4317 -p 127.0.0.1:16686:16686 -e COLLECTOR_OTLP_ENABLED=true jaegertracing/all-in-one:latest || die "jaeger failed"; }
  [ "$HS_ES" = 1 ] && { run_container es -p 127.0.0.1:9200:9200 -e discovery.type=single-node -e xpack.security.enabled=false -e ES_JAVA_OPTS="-Xms512m -Xmx512m" "$ES_IMAGE" || die "elasticsearch failed to start"; }
  [ "$HS_MAIL" = 1 ] && { run_container mailpit -p 127.0.0.1:1025:1025 -p 127.0.0.1:8025:8025 axllent/mailpit:latest || die "mailpit failed to start"; }
  [ "$HS_S3" = 1 ] && { run_container minio -p 127.0.0.1:9000:9000 -e MINIO_ROOT_USER=wfminio -e MINIO_ROOT_PASSWORD=wfminio-dev-secret bitnamilegacy/minio:latest || die "minio failed to start"; }
  if [ "$HS_KAFKA" = 1 ]; then
    compose_k up -d --wait --wait-timeout 240 zookeeper kafka >"$LOGS/kafka-up.log" 2>&1 \
      || { tail -15 "$LOGS/kafka-up.log" >&2; die "kafka did not become healthy (see $LOGS/kafka-up.log)"; }
    echo "  ready    kafka"
    if [ ! -f "$STATE/kafka-init.done" ]; then
      echo "  kafka-init (once per volume; up to several minutes) ..."
      if timeout "$HS_KAFKA_INIT_TIMEOUT" docker compose -p "$KPROJ" -f "$COMPOSE" up --exit-code-from kafka-init --no-deps kafka-init >"$LOGS/kafka-init.log" 2>&1; then
        touch "$STATE/kafka-init.done"; echo "  ready    kafka-init"
      else
        tail -15 "$LOGS/kafka-init.log" >&2; die "kafka-init failed or timed out (Kafka producers would fail with TOPIC_AUTHORIZATION_FAILED); log: $LOGS/kafka-init.log"
      fi
    else echo "  ready    kafka-init (already done for this volume)"; fi
  fi
  wait_for postgres 90 docker exec "$CPFX-pg" psql -U wildframe -d auth_db -tc 'select 1' || die "postgres not ready"
  wait_for redis 30 docker exec "$CPFX-redis" redis-cli ping || die "redis not ready"
  [ "$HS_ES" = 1 ] && { wait_for elasticsearch 150 curl -sf -m 3 http://127.0.0.1:9200/_cluster/health || die "elasticsearch not ready"; }
  [ "$HS_MAIL" = 1 ] && { wait_for mailpit 30 curl -sf -m 3 http://127.0.0.1:8025/api/v1/info || die "mailpit not ready"; }
  return 0
}

# ---------------------------------------------------------------- services
service_env_file() { python3 "$E2E_DIR/hoststack_env.py" "$COMPOSE" "$1" > "$ENVD/$1.env" || die "could not derive env for $1 from $COMPOSE"; }

infra_env_overrides() { # HSX_* overrides for optional infra (only when it is running)
  if [ "$HS_MAIL" = 1 ]; then export HSX_SMTP_HOST=127.0.0.1 HSX_SMTP_PORT=1025 HSX_SMTP_STARTTLS=false; fi
  if [ "$HS_S3" = 1 ]; then export HSX_STORAGE_BACKEND=s3 HSX_S3_ENDPOINT_URL=http://127.0.0.1:9000 HSX_S3_ACCESS_KEY_ID=wfminio HSX_S3_SECRET_ACCESS_KEY=wfminio-dev-secret; fi
}

schemas() {
  local rc=0 s
  for s in "$@"; do
    venv_ok "$s" || { echo "  schema FAIL $s: no venv (run: e2e-hoststack.sh venv $s)"; rc=1; continue; }
    service_env_file "$s"
    ( cd "$REPO/services/$s"; set -a; . "$ENVD/$s.env"; set +a
      [ -z "${DATABASE_URL:-}" ] && { echo "  schema --   $s (stateless)"; exit 0; }
      PYTHONPATH=. "$(venv_dir "$s")/bin/python" -c "$(cat "$REPO/scripts/schema_bootstrap.py")" "$DATABASE_URL" '[]' >"$LOGS/$s.schema.log" 2>&1 ) \
      && echo "  schema ok   $s" || {
        if in_list "$s" $HS_SCHEMA_TOLERATE; then echo "  schema WARN $s (tolerated via HS_SCHEMA_TOLERATE; see $LOGS/$s.schema.log)"
        else echo "  schema FAIL $s (see $LOGS/$s.schema.log)"; tail -3 "$LOGS/$s.schema.log"; rc=1; fi; }
  done
  return $rc
}

health_url() { if [ "$1" = api-gateway ]; then echo "https://127.0.0.1:8000/health"; else echo "http://$(ip_of "$1"):8000/health"; fi; }

svc_up() {
  local s="$1" ip; ip=$(ip_of "$s")
  venv_ok "$s" || { echo "  ! $s: no venv (run: e2e-hoststack.sh venv $s)" >&2; return 1; }
  pid_alive "$s" && { echo "  running  $s (already)"; return 0; }
  service_env_file "$s"
  local ssl=()
  if [ "$s" = api-gateway ]; then certs; ip=127.0.0.1; ssl=(--ssl-keyfile "$REPO/apps/web/certificates/localhost-key.pem" --ssl-certfile "$REPO/apps/web/certificates/localhost.pem"); fi
  ( cd "$REPO/services/$s" || exit 1
    set -a; . "$ENVD/$s.env"
    # TEMPORARY per-service overrides (billing, until PR #1226 merges); see scripts/e2e/overrides/
    [ -f "$E2E_DIR/overrides/$s.env" ] && . "$E2E_DIR/overrides/$s.env"
    set +a
    [ "$s" = auth-service ] && export JWT_PRIVATE_KEY="$(cat "$STATE/jwt_private.pem")"
    export PYTHONPATH="$E2E_DIR/shim" HS_HOSTMAP="$(hostmap)"
    setsid nohup "$(venv_dir "$s")/bin/uvicorn" app.main:app --loop asyncio --host "$ip" --port 8000 "${ssl[@]}" >"$LOGS/$s.log" 2>&1 &
    echo $! > "$PIDS/$s.pid" )
  echo "  started  $s on $ip:8000 (pid $(cat "$PIDS/$s.pid"))"
}

wait_health() { # name; 0 healthy, 1 not
  local s="$1" i url; url=$(health_url "$s")
  for i in $(seq 1 "$HS_HEALTH_TIMEOUT"); do
    pid_alive "$s" || { echo "  DIED     $s (tail of $LOGS/$s.log):" >&2; tail -8 "$LOGS/$s.log" | cut -c1-220 >&2; return 1; }
    [ "$(curl_code "$url" 2)" = 200 ] && { echo "  healthy  $s"; return 0; }; sleep 1
  done
  echo "  UNHEALTHY $s after ${HS_HEALTH_TIMEOUT}s (tail of $LOGS/$s.log):" >&2; tail -8 "$LOGS/$s.log" | cut -c1-220 >&2; return 1
}

# /health is a bare SELECT 1 and passes on an EMPTY database (AGENTS.md 19.2), so also probe real routes.
probe() { # desc url expected
  local c; c=$(curl_code "$2" 10)
  [ "$c" = "$3" ] && { echo "  probe ok   $1 ($c)"; return 0; }
  echo "  PROBE FAIL $1: expected $3 got $c ($2)" >&2; return 1
}
probes() {
  local rc=0 s; for s in "$@"; do
    case "$s" in
      auth-service) probe "auth JWKS" "http://$(ip_of auth-service):8000/.well-known/jwks.json" 200 || rc=1;;
      content-service) probe "content genres" "http://$(ip_of content-service):8000/api/v1/genres" 200 || rc=1;;
      api-gateway) probe "gateway /gateway/health" "https://127.0.0.1:8000/gateway/health" 200 || rc=1;;
    esac
  done; return $rc
}

web_up() {
  certs
  [ -d "$REPO/apps/web/node_modules/next" ] || [ -d "$REPO/node_modules/next" ] || { echo "  ! web: run 'npm ci' in apps/web first" >&2; return 1; }
  pid_alive web && { echo "  running  web (already)"; return 0; }
  ( cd "$REPO/apps/web" || exit 1
    export NODE_TLS_REJECT_UNAUTHORIZED=0 NODE_ENV=development NEXT_TELEMETRY_DISABLED=1   # dev self-signed cert, local only
    export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-https://localhost:8000}" AUTH_SERVICE_URL="http://$(ip_of auth-service):8000"
    setsid nohup npm run dev >"$LOGS/web.log" 2>&1 &
    echo $! > "$PIDS/web.pid" )
  local i; for i in $(seq 1 180); do [ "$(curl_code https://localhost:3000/login 3)" = 200 ] && { echo "  healthy  web (https://localhost:3000)"; return 0; }; sleep 1; done
  echo "  UNHEALTHY web" >&2; tail -8 "$LOGS/web.log" | cut -c1-200 >&2; return 1
}

stop_pidfile() { # SIGTERM the process group, escalate to SIGKILL after 10 s (a stuck graceful shutdown keeps the port)
  local n="$1" p i; [ -f "$PIDS/$n.pid" ] || return 0; p=$(cat "$PIDS/$n.pid")
  kill -- "-$p" 2>/dev/null || kill "$p" 2>/dev/null
  for i in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$p" 2>/dev/null; then kill -9 -- "-$p" 2>/dev/null || kill -9 "$p" 2>/dev/null; fi
  rm -f "$PIDS/$n.pid"
}

down() {
  command -v docker >/dev/null || die "docker not found" 3
  local f; for f in "$PIDS"/*.pid; do [ -f "$f" ] || continue; stop_pidfile "$(basename "$f" .pid)"; done
  if docker info >/dev/null 2>&1; then
    ( cd "$REPO" && docker compose -p "$KPROJ" -f "$COMPOSE" down -v --remove-orphans >/dev/null 2>&1 )
    docker rm -f -v "$CPFX-pg" "$CPFX-redis" "$CPFX-jaeger" "$CPFX-es" "$CPFX-mailpit" "$CPFX-minio" 2>/dev/null | sed 's/^/  removed /'
  fi
  rm -f "$STATE/kafka-init.done"; echo "stopped (containers, volumes and pid files removed; venvs and JWT key kept)."
}

status() {
  local rc=0 s code rss
  echo "infra:"; docker ps -a --filter "name=$CPFX" --format '  {{.Names}}\t{{.Status}}\t{{.Ports}}' 2>/dev/null
  echo "services:"
  for s in $(names_of); do
    if pid_alive "$s"; then
      code=$(curl_code "$(health_url "$s")"); rss=$(ps -o rss= -p "$(cat "$PIDS/$s.pid")" 2>/dev/null | awk '{printf "%d MB", $1/1024}')
      echo "  $s  health=$code  $rss"; [ "$code" = 200 ] || rc=1
    else echo "  $s  not running$(venv_ok "$s" || echo ' (no venv)')"; fi
  done
  if pid_alive web; then code=$(curl_code https://localhost:3000/login); echo "  web  /login=$code"; [ "$code" = 200 ] || rc=1; else echo "  web  not running"; fi
  return $rc
}

venv() {
  [ -z "${HS_VENV_ROOT:-}" ] || die "venv: HS_VENV_ROOT is set, so venvs live outside this repo; create them there" 2
  command -v poetry >/dev/null || die "poetry not found" 3
  local s rc=0; for s in "$@"; do
    echo "== venv $s"
    ( cd "$REPO/services/$s" && ${HS_LOCK_FILE:+flock "$HS_LOCK_FILE"} poetry install --no-interaction --only main 2>&1 | tail -2; exit "${PIPESTATUS[0]}" ) || { echo "  venv FAIL $s" >&2; rc=1; }
  done; return $rc
}

up() {
  prereqs
  local targets=("$@") svcs=() want_web=0 want_infra=1 t
  if [ ${#targets[@]} -eq 0 ]; then
    for t in ${HS_SERVICES:-$(names_of)}; do in_list "$t" $HS_SKIP_SERVICES || svcs+=("$t"); done
  else
    for t in "${targets[@]}"; do
      case "$t" in web) want_web=1;; infra) ;; *) is_service "$t" || die "unknown service '$t' (known: $(names_of | tr '\n' ' '))" 2; svcs+=("$t");; esac
    done
  fi
  infra_env_overrides; jwt_key; mkdir -p "$STATE"
  infra_up || return 1
  local rc=0
  if [ ${#svcs[@]} -gt 0 ]; then
    echo "schemas:"; schemas "${svcs[@]}" || rc=1
    [ $rc -eq 0 ] || die "schema bootstrap failed; not starting services (fix the above or tolerate via HS_SCHEMA_TOLERATE)"
    echo "services:"; for t in "${svcs[@]}"; do svc_up "$t" || rc=1; done
    for t in "${svcs[@]}"; do pid_alive "$t" && { wait_health "$t" || rc=1; }; done
    echo "probes:"; probes "${svcs[@]}" || rc=1
  fi
  if [ $want_web = 1 ]; then echo "web:"; web_up || rc=1; fi
  if [ $rc -ne 0 ]; then echo "e2e-hoststack: UP FAILED (see messages above; logs in $LOGS)" >&2; return 1; fi
  echo "e2e-hoststack: UP OK  gateway=https://127.0.0.1:8000  (state: $STATE)"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  up) up "$@";;
  stop) [ $# -gt 0 ] || die "usage: e2e-hoststack.sh stop <service ...>" 2
        for s in "$@"; do is_service "$s" || [ "$s" = web ] || die "unknown service '$s'" 2; stop_pidfile "$s"; echo "  stopped  $s"; done;;
  down) down;;
  status) prereqs; status;;
  schemas) prereqs; [ $# -gt 0 ] || set -- $(names_of); schemas "$@";;
  venv) [ $# -gt 0 ] || set -- $(names_of); mkdir -p "$STATE"; venv "$@";;
  pull) prereqs; pull_images;;
  logs) [ -n "${1:-}" ] || die "usage: e2e-hoststack.sh logs <service> [lines]" 2
        [ -f "$LOGS/$1.log" ] || die "no log for '$1' in $LOGS" 1
        if [ "${HS_LOG_FOLLOW:-0}" = 1 ]; then tail -n "${2:-80}" -f "$LOGS/$1.log"; else tail -n "${2:-80}" "$LOGS/$1.log"; fi;;
  -h|--help|help) usage;;
  "") usage >&2; exit 2;;
  *) echo "e2e-hoststack: unknown command '$cmd'" >&2; usage >&2; exit 2;;
esac
