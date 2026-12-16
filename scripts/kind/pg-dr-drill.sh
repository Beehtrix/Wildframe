#!/usr/bin/env bash
# Postgres backup -> destroy -> restore drill on the kind rehearsal cluster.
#
# EMULATED: the numbers describe a single-node kind cluster with a local-path PVC
# and a volume standing in for object storage. They prove the procedure works and
# give a regression baseline; they are NOT the production RPO/RTO (15 min / 4 h).
#
# Per run: write marker rows -> pg_basebackup -> more rows -> force WAL archive
# -> write a tail row -> destroy primary (scale to 0, delete its PVC) -> arm the
# restore flag -> start primary (init container unpacks the base backup, server
# replays the archived WAL) -> verify the rows.
#   RPO (s) = disaster instant - newest recovered marker row (DB clock)
#   RTO (s) = disaster instant -> restored primary accepts queries with rows verified
#
# Usage: pg-dr-drill.sh <runs> <out.json>
# Env:   NS (wildframe)  DRILL_SKIP_RESTORE=1 (red proof: never arm the restore,
#        so the primary re-initialises empty and the verification must fail)
set -uo pipefail
RUNS="${1:?runs}"; OUT="${2:?output json}"
NS="${NS:-wildframe}"
K="kubectl -n $NS"
PRE=100; POST=50
mkdir -p "$(dirname "$OUT")"

psql_p() { $K exec postgres-0 -c postgres -- psql -U wildframe -d drill -v ON_ERROR_STOP=1 -qtAX "$@"; }
now() { date +%s.%N; }
log() { echo "[drill] $*"; }

wait_primary() { # up and out of recovery
  local i
  for i in $(seq 1 180); do
    if [ "$($K exec postgres-0 -c postgres -- psql -U wildframe -d postgres -qtAX -c 'select pg_is_in_recovery()' 2>/dev/null)" = "f" ]; then return 0; fi
    sleep 1
  done
  return 1
}

wait_replica_streaming() {
  local i
  for i in $(seq 1 90); do
    n="$($K exec postgres-0 -c postgres -- psql -U wildframe -d postgres -qtAX -c "select count(*) from pg_stat_replication where state='streaming'" 2>/dev/null || echo 0)"
    [ "${n:-0}" -ge 1 ] && return 0
    sleep 1
  done
  return 1
}

wait_archived() { # block until the last WAL switch is in the archive
  local target i last
  target="$(psql_p -c 'select pg_walfile_name(pg_current_wal_lsn())')"
  psql_p -c 'select pg_switch_wal()' >/dev/null
  for _ in $(seq 1 60); do
    last="$(psql_p -c 'select last_archived_wal from pg_stat_archiver')"
    [ -n "$last" ] && [ ! "$last" \< "$target" ] && return 0
    sleep 1
  done
  return 1
}

log "waiting for streaming replica"
wait_replica_streaming || { log "FAIL: replica never started streaming"; exit 1; }
psql_p -c "create table if not exists marker(id bigserial primary key, run int, phase text, ts timestamptz default clock_timestamp())"

results=()
rc=0
for run in $(seq 1 "$RUNS"); do
  log "run $run/$RUNS"
  psql_p -c "truncate marker"
  psql_p -c "insert into marker(run,phase) select $run,'pre-backup' from generate_series(1,$PRE)"
  t=$(now)
  $K exec postgres-0 -c postgres -- bash -c 'rm -rf /backup/base/* && pg_basebackup -U wildframe -D /backup/base -Ft -z -X none -c fast' || { log "FAIL: basebackup"; exit 1; }
  backup_s=$(python3 -c "print(round($(now)-$t,2))")
  psql_p -c "insert into marker(run,phase) select $run,'post-backup' from generate_series(1,$POST)"
  wait_archived || { log "FAIL: WAL never archived"; exit 1; }
  # Replica must have the same rows before the disaster (streaming replication works).
  rep="$($K exec postgres-replica-0 -c postgres -- psql -U wildframe -d drill -qtAX -c 'select count(*) from marker' 2>/dev/null || echo -1)"
  psql_p -c "insert into marker(run,phase) select $run,'tail' from generate_series(1,5)"
  disaster_ts="$(psql_p -c "select extract(epoch from clock_timestamp())")"
  last_written="$(psql_p -c "select count(*) from marker")"

  log "DISASTER: destroying primary and its data volume"
  t0=$(now)
  $K scale statefulset/postgres --replicas=0 >/dev/null
  $K wait --for=delete pod/postgres-0 --timeout=120s >/dev/null 2>&1 || true
  $K delete pvc data-postgres-0 --wait=true >/dev/null
  if [ "${DRILL_SKIP_RESTORE:-0}" != 1 ]; then
    $K exec deploy/backup-tools -- touch /backup/RESTORE_REQUESTED
  else
    log "DRILL_SKIP_RESTORE=1: restore NOT armed (red proof)"
  fi
  $K scale statefulset/postgres --replicas=1 >/dev/null
  $K wait --for=condition=ready pod/postgres-0 --timeout=300s >/dev/null || { log "FAIL: primary did not come back"; exit 1; }
  wait_primary || { log "FAIL: primary stuck in recovery"; exit 1; }

  # Verify. Tables may not exist at all when the restore was skipped.
  total="$(psql_p -c "select count(*) from marker" 2>/dev/null || echo 0)"
  pre="$(psql_p -c "select count(*) from marker where phase='pre-backup'" 2>/dev/null || echo 0)"
  post="$(psql_p -c "select count(*) from marker where phase='post-backup'" 2>/dev/null || echo 0)"
  last_ts="$(psql_p -c "select coalesce(extract(epoch from max(ts)),0) from marker" 2>/dev/null || echo 0)"
  t1=$(now)
  rto=$(python3 -c "print(round($t1-$t0,2))")
  rpo=$(python3 -c "print(round(max(0.0,$disaster_ts-float('${last_ts:-0}')),2))")
  ok=true
  [ "${pre:-0}" = "$PRE" ] && [ "${post:-0}" = "$POST" ] || ok=false
  log "run $run: pre=$pre/$PRE post=$post/$POST total=$total/$last_written replica_pre_disaster=$rep backup=${backup_s}s RPO=${rpo}s RTO=${rto}s ok=$ok (emulated)"
  results+=("{\"run\":$run,\"pre_backup_rows\":${pre:-0},\"post_backup_rows\":${post:-0},\"rows_written\":$last_written,\"rows_recovered\":${total:-0},\"replica_rows_before_disaster\":$rep,\"backup_seconds\":$backup_s,\"rpo_seconds\":$rpo,\"rto_seconds\":$rto,\"verified\":$ok}")
  [ "$ok" = true ] || rc=1
  # The next run needs its table and a replica that follows the restored timeline.
  if [ "$ok" = true ] && [ "$run" -lt "$RUNS" ]; then
    $K scale statefulset/postgres-replica --replicas=0 >/dev/null
    $K wait --for=delete pod/postgres-replica-0 --timeout=120s >/dev/null 2>&1 || true
    $K delete pvc data-postgres-replica-0 --wait=true >/dev/null 2>&1 || true
    $K scale statefulset/postgres-replica --replicas=1 >/dev/null
    $K wait --for=condition=ready pod/postgres-replica-0 --timeout=300s >/dev/null 2>&1 || true
    wait_replica_streaming || { log "FAIL: replica did not re-sync after restore"; rc=1; }
  fi
  [ "$ok" = true ] || break
done

python3 - "$OUT" "$rc" "${results[@]:-}" <<'PY'
import json, statistics, sys
out, rc, rows = sys.argv[1], int(sys.argv[2]), [json.loads(r) for r in sys.argv[3:] if r.strip()]
def agg(k):
    v = [r[k] for r in rows]
    return {"median": statistics.median(v), "min": min(v), "max": max(v)} if v else None
doc = {"label": "emulated", "note": "kind single node, local-path PVC, volume as backup store; not production RPO/RTO",
       "runs": rows, "rpo_seconds": agg("rpo_seconds"), "rto_seconds": agg("rto_seconds"),
       "backup_seconds": agg("backup_seconds"), "all_verified": rc == 0 and bool(rows)}
json.dump(doc, open(out, "w"), indent=2)
print(json.dumps({k: doc[k] for k in ("label", "rpo_seconds", "rto_seconds", "all_verified")}))
PY
exit "$rc"
