"""Contract tests for the deploy pipeline (issue #1275, #1276).

Two kinds of test live here:

* structure tests parse .github/workflows/*.yml and assert the ordering the
  owner asked for: images -> scan -> staging -> smoke -> approval -> production
  -> watch -> automatic rollback, plus a manual rollback workflow;
* behaviour tests run scripts/deploy/*.sh against a fake HTTP server, so "the
  watch exits non-zero on a breach" is proved by execution, not by grep.

None of this proves a cluster deploy works; nothing has been deployed yet.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
CI = REPO / ".github" / "workflows" / "ci-cd.yml"
ROLLBACK = REPO / ".github" / "workflows" / "rollback.yml"
SCRIPTS = REPO / "scripts" / "deploy"
RUNBOOK = REPO / "docs" / "runbooks" / "rollback.md"


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def steps(job: dict) -> list[dict]:
    return job["steps"]


def step_index(job: dict, needle: str) -> int:
    for i, s in enumerate(steps(job)):
        if needle in (s.get("name", "") + s.get("run", "") + s.get("uses", "")):
            return i
    raise AssertionError(f"no step containing {needle!r} in {[s.get('name') for s in steps(job)]}")


@pytest.fixture(scope="module")
def ci() -> dict:
    return load(CI)


@pytest.fixture(scope="module")
def jobs(ci) -> dict:
    return ci["jobs"]


# --- structure -------------------------------------------------------------


def test_smoke_script_exists_and_is_real():
    smoke = SCRIPTS / "smoke.sh"
    assert smoke.is_file() and os.access(smoke, os.X_OK)
    text = smoke.read_text()
    for needle in ("/health", "/ready", "/api/v1/genres", "/api/v1/content", "exit 1"):
        assert needle in text, needle
    assert "would run" not in text  # the old placeholder


def test_images_are_tagged_with_the_git_sha_and_scanned(jobs):
    build = yaml.dump(jobs["build-images"])
    assert "type=sha,prefix=sha-,format=long" in build
    scan = jobs["scan-images"]
    assert {"build-images", "build-frontend"} <= set(scan["needs"])
    assert "image" in yaml.dump(scan) and "exit-code" in yaml.dump(scan)
    assert "sha-${GITHUB_SHA}" in yaml.dump(scan)


def test_staging_deploys_before_production_and_after_the_scan(jobs):
    assert "scan-images" in jobs["deploy-staging"]["needs"]
    assert "deploy-staging" in jobs["deploy-production"]["needs"]


def test_staging_does_not_depend_on_a_nonexistent_develop_branch(jobs):
    cond = jobs["deploy-staging"]["if"]
    assert "refs/heads/main" in cond and "develop" not in cond


def test_environments_declared_and_production_needs_approval_environment(jobs):
    assert jobs["deploy-staging"]["environment"] == "staging"
    assert jobs["deploy-production"]["environment"] == "production"


def test_production_only_runs_when_staging_actually_deployed(jobs):
    assert "needs.deploy-staging.outputs.deployed == 'true'" in jobs["deploy-production"]["if"]
    assert jobs["deploy-staging"]["outputs"]["deployed"]


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_helm_deploy_is_atomic_and_waits(jobs, name):
    run = steps(jobs[name])[step_index(jobs[name], "helm upgrade --install")]["run"]
    assert "--atomic" in run and "--wait" in run and "--timeout" in run
    assert 'image.tag="sha-${GITHUB_SHA}"' in run


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_smoke_runs_after_the_rollout_and_before_rollback(jobs, name):
    job = jobs[name]
    assert (
        step_index(job, "helm upgrade --install")
        < step_index(job, "Verify all deployments")
        < step_index(job, "scripts/deploy/smoke.sh")
        < step_index(job, "helm rollback")
    )


def test_production_watches_prometheus_after_smoke_and_before_rollback(jobs):
    job = jobs["deploy-production"]
    assert step_index(job, "scripts/deploy/smoke.sh") < step_index(job, "watch-prometheus.sh")
    assert step_index(job, "watch-prometheus.sh") < step_index(job, "helm rollback")


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_rollback_step_runs_only_on_failure_after_a_successful_helm_upgrade(jobs, name):
    job = jobs[name]
    rb = steps(job)[step_index(job, "helm rollback")]
    assert "failure()" in rb["if"]
    assert "steps.deploy.outcome == 'success'" in rb["if"]
    assert "continue-on-error" not in rb
    assert "--wait" in rb["run"]


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_no_deploy_step_swallows_failures(jobs, name):
    text = yaml.dump(jobs[name])
    assert "continue-on-error" not in text
    assert "|| true" not in text.replace("2>/dev/null || true", "").replace("|| true)", "")


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_deploys_are_serialised_and_never_cancelled(jobs, name):
    conc = jobs[name]["concurrency"]
    assert conc["group"] == name
    assert conc["cancel-in-progress"] is False


def test_a_new_push_cannot_cancel_a_running_deploy(ci):
    flag = str(ci["concurrency"]["cancel-in-progress"])
    assert "pull_request" in flag


@pytest.mark.parametrize("name", ["deploy-staging", "deploy-production"])
def test_migrations_are_a_separate_step_before_the_rollout(jobs, name):
    job = jobs[name]
    mig = step_index(job, "scripts/deploy/migrate.sh")
    assert mig < step_index(job, "helm upgrade --install")
    assert "migration.enabled=false" in steps(job)[step_index(job, "helm upgrade --install")]["run"]


def test_migration_hook_is_a_noop_without_alembic_ini(tmp_path):
    (tmp_path / "services" / "x").mkdir(parents=True)
    r = subprocess.run(
        [str(SCRIPTS / "migrate.sh"), "rel", "ns", "values.yaml", "sha-abc"],
        env={**os.environ, "REPO_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and "SKIPPED" in r.stdout


def test_migration_script_has_a_todo_for_alembic():
    assert "TODO(#1137" in (SCRIPTS / "migrate.sh").read_text()


def test_cluster_credentials_come_from_environment_secrets_not_the_repo(jobs):
    for name in ("deploy-staging", "deploy-production"):
        text = yaml.dump(jobs[name])
        assert "secrets.AWS_DEPLOY_ROLE_ARN" in text
        assert "AWS_SECRET_ACCESS_KEY" not in text and "KUBECONFIG_DATA" not in text


def test_actions_are_pinned_by_sha():
    for wf in (CI, ROLLBACK):
        for m in re.finditer(r"uses:\s*([^\s@]+)@(\S+)", wf.read_text()):
            assert re.fullmatch(r"[0-9a-f]{40}", m.group(2)), f"{wf.name}: {m.group(0)}"


def test_manual_rollback_workflow():
    wf = load(ROLLBACK)
    trigger = wf.get("on", wf.get(True))
    inputs = trigger["workflow_dispatch"]["inputs"]
    assert {"environment", "revision", "reason"} <= set(inputs)
    assert inputs["environment"]["options"] == ["staging", "production"]
    job = wf["jobs"]["rollback"]
    assert job["environment"] == "${{ inputs.environment }}"
    assert job["concurrency"]["group"] == "deploy-${{ inputs.environment }}"
    assert "helm rollback" in yaml.dump(job) and "smoke.sh" in yaml.dump(job)
    # user input must reach the shell via env, never interpolated into `run:`
    for s in job["steps"]:
        assert "inputs." not in s.get("run", ""), s["name"]


def test_runbook_names_match_the_pipeline(jobs):
    text = RUNBOOK.read_text()
    for name, rel, ns in (
        ("deploy-staging", "wildframe-staging", "wildframe-staging"),
        ("deploy-production", "wildframe-prod", "wildframe-production"),
    ):
        env = jobs[name]["env"]
        assert env["RELEASE"] == rel and env["NAMESPACE"] == ns
        assert rel in text and ns in text
    assert "helm rollback wildframe-prod" in text
    assert "-n wildframe-prod " not in text  # the old, wrong namespace (#1276)


# --- behaviour: run the scripts against a fake server ----------------------


class _Server:
    def __init__(self, handler):
        self.httpd = HTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _app(routes: dict[str, tuple[int, str]]):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            code, body = routes.get(self.path.split("?")[0], (404, "{}"))
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    return H


HEALTHY = {
    "/health": (200, "{}"),
    "/ready": (200, "{}"),
    "/api/v1/genres": (200, "[]"),
    "/api/v1/content": (200, "{}"),
    "/api/v1/auth/me": (401, "{}"),
}


def _smoke(routes):
    srv = _Server(_app(routes))
    try:
        return subprocess.run(
            [str(SCRIPTS / "smoke.sh")],
            env={
                **os.environ,
                "SMOKE_BASE_URL": srv.url,
                "SMOKE_RETRIES": "1",
                "SMOKE_RETRY_DELAY": "0",
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        srv.close()


def test_smoke_passes_on_a_healthy_api():
    r = _smoke(HEALTHY)
    assert r.returncode == 0, r.stdout


def test_smoke_fails_when_a_real_route_500s_even_though_health_is_green():
    r = _smoke({**HEALTHY, "/api/v1/genres": (500, "{}")})
    assert r.returncode == 1 and "FAIL content genres" in r.stdout


def test_smoke_fails_when_readiness_is_down():
    r = _smoke({**HEALTHY, "/ready": (503, "{}")})
    assert r.returncode == 1 and "FAIL gateway readiness" in r.stdout


def test_smoke_fails_when_anonymous_requests_are_not_rejected():
    r = _smoke({**HEALTHY, "/api/v1/auth/me": (200, "{}")})
    assert r.returncode == 1


def _prom(rps: str, err: str, p95: str, series: str = "3"):
    def vec(v):
        return json.dumps(
            {"status": "success", "data": {"result": [{"value": [0, v]}] if v else []}}
        )

    class H(BaseHTTPRequestHandler):
        def _answer(self, query: str):
            if query.startswith("count("):
                body = vec(series)
            elif "histogram_quantile" in query:
                body = vec(p95)
            elif "5.." in query:
                body = vec(err)
            else:
                body = vec(rps)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):  # noqa: N802
            from urllib.parse import parse_qs

            n = int(self.headers.get("Content-Length", 0))
            self._answer(parse_qs(self.rfile.read(n).decode())["query"][0])

        def do_GET(self):  # noqa: N802
            from urllib.parse import parse_qs, urlparse

            self._answer(parse_qs(urlparse(self.path).query)["query"][0])

        def log_message(self, *a):
            pass

    return H


def _watch(url: str, **env):
    base = {
        "PROMETHEUS_URL": url,
        "WATCH_MINUTES": "1",
        "WATCH_INTERVAL": "1",
        "BREACH_SAMPLES": "2",
    }
    return subprocess.run(
        [str(SCRIPTS / "watch-prometheus.sh")],
        env={**os.environ, **base, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_watch_passes_on_a_clean_window():
    srv = _Server(_prom("5", "0.001", "0.2"))
    try:
        r = _watch(srv.url, WATCH_MINUTES="0")
    finally:
        srv.close()
    assert r.returncode == 0, r.stdout


def test_watch_fails_on_an_error_rate_breach():
    srv = _Server(_prom("5", "0.20", "0.2"))
    try:
        r = _watch(srv.url)
    finally:
        srv.close()
    assert r.returncode == 1 and "BREACH" in r.stdout


def test_watch_fails_on_a_p95_breach():
    srv = _Server(_prom("5", "0.001", "9.0"))
    try:
        r = _watch(srv.url)
    finally:
        srv.close()
    assert r.returncode == 1 and "p95" in r.stdout


def test_watch_ignores_a_breach_when_there_is_no_traffic():
    srv = _Server(_prom("0.01", "0.9", "9.0"))
    try:
        r = _watch(srv.url, WATCH_MINUTES="0")
    finally:
        srv.close()
    assert r.returncode == 0 and "no signal" in r.stdout


def test_watch_fails_closed_when_prometheus_is_unreachable():
    r = _watch("http://127.0.0.1:9")
    assert r.returncode == 1 and "prometheus query failed" in r.stdout


def test_watch_fails_closed_when_the_selector_matches_no_series():
    # Healthy-looking numbers, but the count query returns an empty vector:
    # the selector matches nothing, so the watch could never see a breach.
    srv = _Server(_prom("5", "0.001", "0.2", series=""))
    try:
        r = _watch(srv.url, WATCH_MINUTES="0", PROM_SELECTOR='namespace="typo"')
    finally:
        srv.close()
    assert r.returncode == 1 and "PREFLIGHT FAILED" in r.stdout


def test_watch_with_matching_series_and_low_traffic_still_passes():
    srv = _Server(_prom("0.01", "0.9", "9.0"))
    try:
        r = _watch(srv.url, WATCH_MINUTES="0")
    finally:
        srv.close()
    assert r.returncode == 0 and "preflight ok" in r.stdout
