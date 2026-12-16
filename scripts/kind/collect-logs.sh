#!/usr/bin/env bash
# Dump cluster state and logs into $ARTIFACT_DIR/cluster (best effort, never fails).
D="${ARTIFACT_DIR:-artifacts}/cluster"; mkdir -p "$D"
kubectl get all,pvc,networkpolicy,events -A -o wide > "$D/all.txt" 2>&1 || true
kubectl -n wildframe describe pods > "$D/describe-pods.txt" 2>&1 || true
for p in $(kubectl -n wildframe get pods -o name 2>/dev/null); do
  n="${p#pod/}"
  kubectl -n wildframe logs "$p" --all-containers --tail=500 > "$D/log-$n.txt" 2>&1 || true
  kubectl -n wildframe logs "$p" --all-containers --previous --tail=200 > "$D/log-$n.previous.txt" 2>&1 || rm -f "$D/log-$n.previous.txt"
done
helm -n wildframe history wildframe > "$D/helm-history.txt" 2>&1 || true
exit 0
