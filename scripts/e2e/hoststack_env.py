#!/usr/bin/env python3
"""Emit `export K='V'` lines for one service, derived from deployments/docker-compose.dev.yml.

Keeps the host-mode stack in lock-step with the compose file: every env var the
compose service declares is carried over, ${VAR:-default} is expanded, and only
infra hostnames are rewritten to the host-published ports.
usage: hoststack_env.py <compose.yml> <service>
"""

import os
import re
import shlex
import sys
import yaml

compose, svc = sys.argv[1], sys.argv[2]
PG = os.environ.get("HS_PG_PORT", "55432")
RD = os.environ.get("HS_REDIS_PORT", "56379")
KAFKA = os.environ.get("HS_KAFKA_BOOTSTRAP", "localhost:9092")
ES = os.environ.get("HS_ES_URL", "http://127.0.0.1:9200")
OTLP = os.environ.get("HS_OTLP", "http://127.0.0.1:4317")

d = yaml.safe_load(open(compose))
env = d["services"][svc].get("environment", {})
if isinstance(env, list):
    env = dict(e.split("=", 1) for e in env)


def expand(v):
    v = str(v)

    def sub(m):
        name, default = m.group(1), m.group(3) or ""
        return os.environ.get(name, default)

    return re.sub(r"\$\{([A-Za-z_0-9]+)(:-([^}]*))?\}", sub, v)


out = {}
for k, v in env.items():
    v = expand(v)
    v = v.replace("@postgres:5432", f"@127.0.0.1:{PG}")
    v = v.replace("redis://redis:6379", f"redis://127.0.0.1:{RD}")
    v = v.replace("kafka:29092", KAFKA)
    v = v.replace("http://elasticsearch:9200", ES)
    v = v.replace("http://jaeger:4317", OTLP)
    out[k] = v

# Optional overrides injected by hoststack.sh (e.g. EVENT_PUBLISHER=memory when no Kafka)
for k, v in os.environ.items():
    if k.startswith("HSX_"):
        out[k[4:]] = v

for k, v in sorted(out.items()):
    print(f"export {k}={shlex.quote(v)}")
