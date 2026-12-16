#!/usr/bin/env python3
"""Contract: every environment the chart renders must satisfy each service's Settings.

For each values file (default, staging, production) this renders the chart with
`helm template`, takes every Deployment's container env, resolves it the way the
kubelet would (secretKeyRef -> a dummy value, `$(VAR)` expansion), and loads the
service's real `app.core.settings.Settings` in a clean subprocess with exactly
that env. A pod that would crash-loop on its own production validator (missing
JWT_PRIVATE_KEY, PLAYBACK_URL_SIGNING_SECRET, ...) fails here instead of at
rollout. It also asserts that every service whose Settings has an
EVENT_PUBLISHER field gets EVENT_PUBLISHER=kafka, and that the rendered
ENVIRONMENT matches the values file.

Needs: helm, PyYAML, pydantic, pydantic-settings and the wildframe_compliance
package (CI installs them in the helm-lint job).

Usage:
    python -m pytest infrastructure/helm/tests/test_helm_settings_contract.py --no-cov -q
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from test_production_external import CHART, helm_template

HELM_DIR = CHART.parent
REPO = HELM_DIR.parent.parent
SERVICES = REPO / "services"

VALUES_FILES = {
    "default": (None, "wildframe", "development"),
    "staging": (HELM_DIR / "values-staging.yaml", "wildframe-staging", "staging"),
    "production": (HELM_DIR / "values-production.yaml", "wildframe-production", "production"),
}

PEM = "-----BEGIN PRIVATE KEY-----\n" + "A" * 64 + "\n-----END PRIVATE KEY-----"


def dummy_secret(key: str) -> str:
    """A value that passes every service's 'not a placeholder' check."""
    if "PRIVATE_KEY" in key:
        return PEM
    if key == "STRIPE_API_KEY":
        return "sk_live_" + "a1b2c3d4" * 4
    if key == "STRIPE_WEBHOOK_SECRET":
        return "whsec_" + "a1b2c3d4" * 4
    if key == "POSTGRES_PASSWORD":
        return "pg-contract-test-Zk3p9"
    return "contract-test-" + key.lower().replace("_", "-") + "-" + "x9Qm2" * 8


def render(values_file, namespace) -> list[dict]:
    res = helm_template(namespace, values_file, [])
    assert res.returncode == 0, f"helm template failed: {res.stderr}"
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def container_env(deployment: dict) -> dict[str, str]:
    env: dict[str, str] = {}
    for item in deployment["spec"]["template"]["spec"]["containers"][0]["env"]:
        if "value" in item:
            env[item["name"]] = str(item["value"])
        else:
            ref = item["valueFrom"]["secretKeyRef"]
            assert ref.get("key"), f"{item['name']}: secretKeyRef has an empty key"
            env[item["name"]] = dummy_secret(ref["key"])
    # Kubernetes expands $(VAR) against earlier entries of the same env list.
    for name, value in list(env.items()):
        env[name] = re.sub(
            r"\$\(([A-Za-z0-9_]+)\)", lambda m: env.get(m.group(1), m.group(0)), value
        )
    return env


LOAD = """
import json, sys
sys.path.insert(0, sys.argv[1])
from app.core.settings import Settings
s = Settings()
print(json.dumps({"EVENT_PUBLISHER": getattr(s, "EVENT_PUBLISHER", None)}))
"""


def load_settings(service: str, env: dict[str, str], tmp_path: Path) -> subprocess.CompletedProcess:
    # Only the rendered env (plus PATH): nothing leaks in from the CI runner.
    # cwd is empty so no stray .env file is picked up.
    return subprocess.run(
        [sys.executable, "-c", LOAD, str(SERVICES / service)],
        env={"PATH": "/usr/bin:/bin", **env},
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def publishes_events(service: str) -> bool:
    text = (SERVICES / service / "app" / "core" / "settings.py").read_text()
    return re.search(r"^\s+EVENT_PUBLISHER\s*:", text, re.M) is not None


@pytest.mark.parametrize("name", list(VALUES_FILES))
def test_rendered_env_satisfies_every_service_settings(name, tmp_path):
    values_file, namespace, expected_env = VALUES_FILES[name]
    deployments = [
        d
        for d in render(values_file, namespace)
        if d["kind"] == "Deployment"
        # Infrastructure (the in-chart Jaeger backend) has no service Settings (#1298).
        and d["metadata"].get("labels", {}).get("app.kubernetes.io/component") != "tracing-backend"
    ]
    assert deployments, "chart rendered no Deployments"
    failures = []
    for dep in deployments:
        service = dep["metadata"]["name"]
        env = container_env(dep)
        if env.get("ENVIRONMENT") != expected_env:
            failures.append(
                f"{service}: ENVIRONMENT={env.get('ENVIRONMENT')!r}, want {expected_env!r}"
            )
        res = load_settings(service, env, tmp_path)
        if res.returncode != 0:
            lines = [ln.strip() for ln in res.stderr.splitlines() if ln.strip()]
            last = next((ln for ln in lines if "Value error" in ln), lines[-1] if lines else "?")
            failures.append(f"{service}: Settings() failed: {last}")
            continue
        loaded = json.loads(res.stdout)
        if publishes_events(service) and env.get("EVENT_PUBLISHER") != "kafka":
            failures.append(
                f"{service}: EVENT_PUBLISHER={env.get('EVENT_PUBLISHER')!r} (Settings default "
                f"{loaded['EVENT_PUBLISHER']!r}); events never reach Kafka"
            )
    assert not failures, f"[{name}] chart env does not satisfy Settings:\n  " + "\n  ".join(
        failures
    )


@pytest.mark.parametrize("key", ["jwtPrivateKeyKey", "playbackUrlSigningSecretKey"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_production_render_fails_when_secret_key_name_is_empty(key, blank, tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text(yaml.safe_dump({"secrets": {key: blank}}))
    prod = VALUES_FILES["production"][0]
    res = subprocess.run(
        [
            "helm",
            "template",
            "wildframe",
            str(CHART),
            "--namespace",
            "wildframe-production",
            "-f",
            str(prod),
            "-f",
            str(override),
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0, f"production render must fail when secrets.{key} is {blank!r}"
    assert key in res.stderr


def test_every_service_with_a_publisher_field_is_covered():
    """Guard the guard: the Settings scan finds the eight known publishers."""
    found = {
        p.parent.parent.parent.name
        for p in SERVICES.glob("*/app/core/settings.py")
        if publishes_events(p.parent.parent.parent.name)
    }
    assert len(found) >= 8, found


@pytest.mark.parametrize("name", list(VALUES_FILES))
def test_migration_jobs_run_on_install_and_upgrade(name):
    values_file, namespace, _ = VALUES_FILES[name]
    jobs = [d for d in render(values_file, namespace) if d["kind"] == "Job"]
    assert jobs, "chart rendered no migration Jobs"
    for job in jobs:
        ann = job["metadata"]["annotations"]
        assert set(ann["helm.sh/hook"].split(",")) == {"pre-install", "pre-upgrade"}, job[
            "metadata"
        ]["name"]
        assert "before-hook-creation" in ann["helm.sh/hook-delete-policy"]
        env = {
            e["name"]: e.get("value")
            for e in job["spec"]["template"]["spec"]["containers"][0]["env"]
        }
        assert env["ENVIRONMENT"] == VALUES_FILES[name][2], job["metadata"]["name"]
