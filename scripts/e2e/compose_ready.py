#!/usr/bin/env python3
"""Readiness verdict for a Compose project (same rules as scripts/compose-smoke.sh).

usage: compose_ready.py <compose-config.json> <compose-ps.json> [comma,separated,services]
exit:  0 every service ready | 1 a service is in a terminal failure state | 2 still pending

Rules (learned the hard way, see compose-smoke.sh): a one-shot (restart "no", no healthcheck;
kafka-init) is READY only when it exited with code exactly 0; a service with no healthcheck only
has to be running; a one-shot that is still running is PENDING; a service with a
healthcheck must be running AND healthy; exited/dead is a terminal failure. An optional service list restricts the verdict (used to test this script on
part of a stack).
"""

import json
import sys

config = json.load(open(sys.argv[1], encoding="utf-8"))
raw = open(sys.argv[2], encoding="utf-8").read().strip()
only = {s for s in (sys.argv[3].split(",") if len(sys.argv) > 3 else []) if s}
if not raw:
    print("PENDING: no containers visible yet")
    sys.exit(2)
try:
    containers = json.loads(raw)
except json.JSONDecodeError:
    containers = [json.loads(line) for line in raw.splitlines() if line.strip()]
if isinstance(containers, dict):
    containers = [containers]
by_service = {c.get("Service"): c for c in containers}
pending, failed = [], []
services = config.get("services", {})
for name, spec in services.items():
    if only and name not in only:
        continue
    item = by_service.get(name)
    if item is None:
        pending.append(f"{name}: container missing")
        continue
    state = str(item.get("State") or "").lower()
    health = str(item.get("Health") or "").lower()
    hc = spec.get("healthcheck")
    hc_disabled = isinstance(hc, dict) and hc.get("disable") is True
    one_shot = str(spec.get("restart", "")).lower() == "no" and not isinstance(hc, dict)
    if state == "exited" and one_shot:
        if str(item.get("ExitCode")) == "0":
            continue
        failed.append(f"{name}: one-shot exited {item.get('ExitCode')}")
        continue
    if one_shot and state != "exited":
        # still running its job (compose-smoke.sh would call this ready; it is not)
        if state in {"dead"}:
            failed.append(f"{name}: one-shot state={state}")
        else:
            pending.append(f"{name}: one-shot still {state or 'starting'}")
        continue
    if state in {"exited", "dead"}:
        failed.append(f"{name}: state={state} health={health}")
        continue
    if hc and not hc_disabled:
        if state != "running" or health != "healthy":
            pending.append(f"{name}: state={state} health={health or 'unknown'}")
    elif state != "running":
        pending.append(f"{name}: state={state}")
if failed:
    print("FAILED:\n" + "\n".join(f"  - {x}" for x in failed))
    sys.exit(1)
if pending:
    print("PENDING:\n" + "\n".join(f"  - {x}" for x in pending))
    sys.exit(2)
print(f"READY: {len([s for s in services if not only or s in only])} services")
