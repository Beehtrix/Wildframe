#!/usr/bin/env python3
"""Chart + compose tests for #1118: container logs must reach Loki."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from test_metrics_token_secret import STAGING, render
from test_production_external import PROD

REPO = Path(__file__).resolve().parents[3]
SECRETS = ["secrets.metricsTokenKey=METRICS_TOKEN"]


def kinds(out: str) -> set[tuple[str, str]]:
    return {
        (d["kind"], d["metadata"]["name"]) for d in yaml.safe_load_all(out) if isinstance(d, dict)
    }


def test_dev_defaults_render_no_shipper():
    r = render(None, "wildframe", SECRETS)
    assert r.returncode == 0, r.stderr
    assert ("DaemonSet", "promtail") not in kinds(r.stdout)


@pytest.mark.parametrize("values", [STAGING, PROD], ids=["staging", "production"])
def test_staging_and_production_ship_logs_to_loki(values: Path):
    r = render(values, "wildframe-x", SECRETS)
    assert r.returncode == 0, r.stderr
    docs = [d for d in yaml.safe_load_all(r.stdout) if isinstance(d, dict)]
    assert ("DaemonSet", "promtail") in kinds(r.stdout)
    cfg = next(
        d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "promtail-config"
    )
    conf = yaml.safe_load(cfg["data"]["config.yml"])
    assert conf["clients"][0]["url"].endswith("/loki/api/v1/push")
    assert conf["scrape_configs"][0]["kubernetes_sd_configs"][0]["namespaces"]["names"]
    ds = next(d for d in docs if d["kind"] == "DaemonSet")
    sc = ds["spec"]["template"]["spec"]["containers"][0]["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False and sc["readOnlyRootFilesystem"] is True


def test_compose_runs_promtail_against_the_checked_in_config():
    compose = yaml.safe_load((REPO / "deployments/docker-compose.dev.yml").read_text())
    svc = compose["services"]["promtail"]
    assert ":latest" not in svc["image"]
    assert any("promtail-config.yml" in v for v in svc["volumes"])
    cfg = yaml.safe_load((REPO / "infrastructure/promtail/promtail-config.yml").read_text())
    assert cfg["clients"][0]["url"] == "http://loki:3100/loki/api/v1/push"
    labels = {r["target_label"] for r in cfg["scrape_configs"][0]["relabel_configs"]}
    assert "service" in labels  # LogQL queries are `{service="..."}`
