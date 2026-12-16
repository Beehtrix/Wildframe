"""Contract for the kind production rehearsal (.github/workflows/kind-rehearsal.yml).

The rehearsal itself only runs on a CI runner. These tests pin the parts that
make it a real check, so nobody can quietly turn it into a smoke-less install:
it must use the real chart + the DEP1 scripts, keep its assertions, and leave
every production values file alone.
"""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WF = REPO / ".github" / "workflows" / "kind-rehearsal.yml"
HELM = REPO / "infrastructure" / "helm"


@pytest.fixture(scope="module")
def text() -> str:
    return WF.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def job() -> dict:
    return yaml.safe_load(WF.read_text(encoding="utf-8"))["jobs"]["rehearsal"]


def order(job: dict, needle: str) -> int:
    for i, s in enumerate(job["steps"]):
        if needle in (s.get("name", "") + s.get("run", "")):
            return i
    raise AssertionError(f"no step containing {needle!r}")


def test_pipeline_order(job):
    chain = [
        "scripts/deploy/migrate.sh",
        "helm upgrade --install",
        "scripts/deploy/smoke.sh",
        "scripts/deploy/watch-prometheus.sh",
        "helm rollback",
        "Assert health is restored",
        "pg-dr-drill.sh",
    ]
    idx = [order(job, c) for c in chain]
    assert idx == sorted(idx), dict(zip(chain, idx))


def test_assertions_survive(text):
    # The bad release must be required to trip the watch, and health required after rollback.
    assert "did NOT trip" in text
    assert "still on $img" in text
    # Failure injection may only skip an ACTION, never an assertion.
    assert "RED_PROOF" in text and "no-rollback" in text and "no-restore" in text


def test_real_chart_and_overlay(text):
    assert "infrastructure/helm/wildframe" in text
    assert "values-kind.yaml" in text
    kind = yaml.safe_load((HELM / "values-kind.yaml").read_text())
    assert kind["environment"] == "development"


def test_production_values_not_relaxed_for_kind():
    prod = yaml.safe_load((HELM / "values-production.yaml").read_text())
    assert prod.get("environment") == "production"
    assert prod.get("image", {}).get("pullPolicy") != "Never"
    assert "services" not in prod or all(v is not None for v in prod["services"].values())


def test_restore_is_the_only_thing_that_brings_rows_back():
    drill = (REPO / "scripts" / "kind" / "pg-dr-drill.sh").read_text()
    assert "DRILL_SKIP_RESTORE" in drill
    assert "emulated" in drill.lower()
    assert "delete pvc data-postgres-0" in drill  # the data really is destroyed


def test_broken_service_is_ready_but_serves_5xx():
    port = 18931
    proc = subprocess.Popen(
        [sys.executable, str(REPO / "infrastructure/kind/broken-service/server.py")],
        env={"SERVER_PORT": str(port), "PATH": ""},
    )
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        assert urllib.request.urlopen(f"http://127.0.0.1:{port}/ready", timeout=2).status == 200
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/genres", timeout=2)
        assert exc.value.code == 500
    finally:
        proc.terminate()
