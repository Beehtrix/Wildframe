#!/usr/bin/env bash
# Gated database migration step, run BEFORE the app rollout (issue #1137, #1272).
#
# TODO(#1137, ALM1): Alembic is being adopted per service. Until a
# services/<svc>/alembic.ini exists this script finds nothing to run and exits 0
# without touching the cluster, so the pipeline works today. Once the first
# alembic.ini lands this step starts running real migrations with no workflow
# change. Revisit when #1137 is closed: confirm the Job command in
# infrastructure/helm/wildframe/values.yaml (migration.command) matches.
#
# Usage: scripts/deploy/migrate.sh <release> <namespace> <values-file> <image-tag>
# Requires helm + kubectl pointed at the target cluster (not needed when skipped).
#
# How: renders the chart's <svc>-migrate Jobs with hooks off, applies them one at
# a time in chart order (they are ordered so migrations never overlap) and waits
# for each to complete. A failed or timed-out Job exits 1 and the app rollout
# never starts. Helm rollback does NOT undo a migration: migrations must be
# backward compatible with the previous release (expand, then contract).
set -euo pipefail

RELEASE="${1:?release}"; NS="${2:?namespace}"; VALUES="${3:?values file}"; TAG="${4:?image tag}"
CHART="${CHART:-infrastructure/helm/wildframe}"
TIMEOUT="${MIGRATION_TIMEOUT:-600s}"
ROOT="${REPO_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"

if ! compgen -G "$ROOT/services/*/alembic.ini" >/dev/null; then
  echo "[migrate] SKIPPED: no services/*/alembic.ini found (Alembic not adopted yet, see #1137)."
  echo "[migrate] Schema changes are NOT applied by this pipeline; see docs/DEPLOYMENT_GUIDE.md."
  exit 0
fi

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
helm template "$RELEASE" "$CHART" -f "$VALUES" --namespace "$NS" \
  --set-string image.tag="$TAG" --set migration.enabled=true --set migration.hook="" \
  --show-only templates/migration-job.yaml > "$work/all.yaml"
awk -v d="$work" 'BEGIN{n=0} /^---$/{n++; next} {print > sprintf("%s/job-%03d.yaml", d, n)}' "$work/all.yaml"

shopt -s nullglob
for f in "$work"/job-*.yaml; do
  name="$(awk '/^  name:/{print $2; exit}' "$f")"
  [ -n "$name" ] || continue
  echo "[migrate] $name"
  kubectl -n "$NS" delete job "$name" --ignore-not-found --wait=true
  kubectl -n "$NS" apply -f "$f"
  if ! kubectl -n "$NS" wait --for=condition=complete "job/$name" --timeout="$TIMEOUT"; then
    echo "[migrate] FAILED: $name"; kubectl -n "$NS" logs "job/$name" --tail=100 || true
    exit 1
  fi
done
echo "[migrate] all migrations complete"
