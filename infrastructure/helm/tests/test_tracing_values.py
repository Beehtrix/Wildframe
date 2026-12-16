#!/usr/bin/env python3
"""Chart test for #1298: tracing is wired per environment and has a backend.

Tracing is off in local/dev (default values), on in staging and production, and
every service must then carry JAEGER_ENABLED, the OTLP endpoint and a sampler.
The in-chart trace backend must exist whenever tracing is on.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from test_metrics_token_secret import STAGING, render
from test_production_external import PROD

SECRETS = ["secrets.metricsTokenKey=METRICS_TOKEN"]


def docs(stdout: str) -> list[dict]:
    return [d for d in yaml.safe_load_all(stdout) if isinstance(d, dict)]


def service_env(stdout: str) -> dict[str, dict[str, str]]:
    out = {}
    for d in docs(stdout):
        if d.get("kind") != "Deployment" or d["metadata"]["name"] == "jaeger":
            continue
        env = d["spec"]["template"]["spec"]["containers"][0].get("env") or []
        out[d["metadata"]["name"]] = {e["name"]: e.get("value") for e in env if "value" in e}
    return out


def kinds(stdout: str) -> set[tuple[str, str]]:
    return {(d["kind"], d["metadata"]["name"]) for d in docs(stdout)}


def test_dev_defaults_keep_tracing_off_and_deploy_no_backend():
    r = render(None, "wildframe", SECRETS)
    assert r.returncode == 0, r.stderr
    envs = service_env(r.stdout)
    assert envs and all(e["JAEGER_ENABLED"] == "false" for e in envs.values())
    assert not any("OTEL_EXPORTER_OTLP_ENDPOINT" in e for e in envs.values())
    assert ("Deployment", "jaeger") not in kinds(r.stdout)


@pytest.mark.parametrize("values", [STAGING, PROD], ids=["staging", "production"])
def test_staging_and_production_enable_tracing_with_a_backend(values: Path):
    r = render(values, "wildframe-x", SECRETS)
    assert r.returncode == 0, r.stderr
    envs = service_env(r.stdout)
    assert len(envs) >= 15
    for name, env in envs.items():
        assert env["JAEGER_ENABLED"] == "true", name
        assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://jaeger-collector:4317", name
        assert env["OTEL_TRACES_SAMPLER"] == "parentbased_traceidratio", name
        assert "OTEL_TRACES_SAMPLER_ARG" in env, name
    k = kinds(r.stdout)
    assert {
        ("Deployment", "jaeger"),
        ("Service", "jaeger-collector"),
        ("Service", "jaeger-query"),
    } <= k


def test_production_keeps_traces_on_a_pvc_and_samples_a_fraction():
    r = render(PROD, "wildframe-production", SECRETS)
    assert ("PersistentVolumeClaim", "jaeger-data") in kinds(r.stdout)
    assert {e["OTEL_TRACES_SAMPLER_ARG"] for e in service_env(r.stdout).values()} == {"0.1"}


def test_services_may_egress_to_the_collector_only_when_tracing_is_on():
    on = render(STAGING, "wildframe-staging", SECRETS).stdout
    off = render(None, "wildframe", SECRETS).stdout

    def has_otlp_rule(out: str) -> bool:
        return any(
            p.get("port") == 4317
            for d in docs(out)
            if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] != "jaeger-netpol"
            for rule in d["spec"].get("egress", [])
            for p in rule.get("ports", [])
        )

    assert has_otlp_rule(on)
    assert not has_otlp_rule(off)


def test_cluster_grafana_gets_a_jaeger_datasource_with_the_cluster_url():
    out = render(STAGING, "wildframe-staging", SECRETS).stdout
    cm = next(
        d
        for d in docs(out)
        if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "grafana-datasource-jaeger"
    )
    ds = yaml.safe_load(cm["data"]["jaeger-datasource.yaml"])["datasources"][0]
    assert ds["uid"] == "jaeger" and ds["url"] == "http://jaeger-query:16686"
