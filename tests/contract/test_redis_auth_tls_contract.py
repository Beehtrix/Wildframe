"""Managed Redis needs TLS and an AUTH token, so REDIS_URL must be a secret.

ElastiCache runs with transit encryption (required) and an AUTH token
(infrastructure/terraform/main.tf). The services build their client with
``Redis.from_url(REDIS_URL)``, which understands ``rediss://:<token>@host`` (TLS
+ password) natively. That only holds while nobody builds a connection by hand
(host/port/ssl kwargs) and the chart takes the URL from a Secret in production.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
HELM = REPO / "infrastructure" / "helm"
TF = REPO / "infrastructure" / "terraform"

MANUAL = re.compile(r"\b(?:Redis|StrictRedis|ConnectionPool|SSLConnection|Sentinel)\(")


def test_production_redis_url_comes_from_a_secret_key_ref():
    prod = yaml.safe_load((HELM / "values-production.yaml").read_text())
    key = prod["secrets"]["redisUrlKey"]
    assert key == "REDIS_URL"
    template = (HELM / "wildframe" / "templates" / "deployment.yaml").read_text()
    pattern = (
        r"- name: REDIS_URL\n\s+valueFrom:\n\s+secretKeyRef:\n"
        r"\s+name: \{\{ \$\.Values\.secrets\.existingSecret \}\}\n\s+key: \{\{ \. \}\}"
    )
    m = re.search(pattern, template)
    assert m, "REDIS_URL must be a secretKeyRef on secrets.existingSecret when redisUrlKey is set"
    assert 'with trim (default "" $.Values.secrets.redisUrlKey)' in template
    # No credentials in values: only the key name.
    for name in ("values-production.yaml", "wildframe/values.yaml"):
        live = [
            ln for ln in (HELM / name).read_text().splitlines() if not ln.lstrip().startswith("#")
        ]
        assert not any("rediss://" in ln for ln in live), name


def test_terraform_enforces_tls_and_auth_token_without_exposing_it():
    text = (TF / "main.tf").read_text()
    group = text[text.index('resource "aws_elasticache_replication_group" "redis"') :]
    group = group[: group.index("\n}\n")]
    assert "transit_encryption_enabled = true" in group
    assert '"required"' in group
    assert "auth_token" in group and "random_password.redis_auth.result" in group
    # The token is delivered through Secrets Manager only, never an output.
    for block in re.findall(r'output "[^"]+" \{.*?\n\}', text, re.S):
        assert "random_password" not in block, block
        assert "auth_token" not in block, block
    assert "rediss://" in text  # the secret carries the TLS URL


def test_no_service_builds_a_redis_connection_by_hand():
    offenders = []
    for root in (REPO / "services", REPO / "packages"):
        for path in root.rglob("*.py"):
            rel = path.relative_to(REPO).as_posix()
            if "/tests/" in rel or "/.venv/" in rel or "/node_modules/" in rel:
                continue
            for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                code = line.split("#", 1)[0]
                if MANUAL.search(code) and "from_url" not in code and "class " not in code:
                    offenders.append(f"{rel}:{n}: {line.strip()}")
    # The SDK subscriber's `Redis()` is the no-URL local-dev fallback only.
    allowed = [
        o
        for o in offenders
        if o.startswith("packages/sdk/wildframe_events/subscriber.py") and "else Redis()" in o
    ]
    assert [o for o in offenders if o not in allowed] == []
