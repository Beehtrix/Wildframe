"""Contract for the main-health gate and the pre-merge check.

Main went red twice from merge-wave interactions (#1234 black, #1310
ENV_REFERENCE): each PR was green alone, the combination was not. The gate
re-runs the fast checks on every push to main and files one `main-red` issue.
These tests pin the properties that make it a gate and not decoration.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WF = REPO / ".github" / "workflows" / "main-health.yml"
CI = REPO / ".github" / "workflows" / "ci-cd.yml"
RUN_ALL = REPO / "scripts" / "ci" / "run_fast_checks.sh"
MERGEABLE = REPO / "scripts" / "ci" / "check_mergeable_against_main.sh"
ISSUE = REPO / "scripts" / "ci" / "main_health_issue.py"


def _wf() -> dict:
    data = yaml.safe_load(WF.read_text(encoding="utf-8"))
    data["on"] = data.pop(True, data.get("on"))  # PyYAML parses bare `on` as True
    return data


def test_workflow_exists_and_triggers_only_on_push_to_main() -> None:
    assert WF.is_file(), "main-health.yml is the post-merge gate; it must exist"
    on = _wf()["on"]
    assert set(on) == {"push"}, f"must trigger on push only, got {set(on)}"
    assert on["push"]["branches"] == ["main"]


def test_token_scope_is_minimal() -> None:
    wf = _wf()
    assert wf["permissions"] == {"contents": "read"}
    perms = wf["jobs"]["main-health"]["permissions"]
    assert perms == {"contents": "read", "actions": "read", "issues": "write"}


def test_runs_the_fast_checks_and_never_pushes() -> None:
    text = WF.read_text(encoding="utf-8")
    assert "run_fast_checks.sh" in text
    assert re.search(r'WITH_MYPY:\s*"1"', text)
    assert "git push" not in text and "contents: write" not in text
    assert "continue-on-error" not in text
    runner = RUN_ALL.read_text(encoding="utf-8")
    for needle in ("black --check .", "ruff check .", "pytest tests/contract", "-o addopts="):
        assert needle in runner, needle


def test_mypy_services_match_ci() -> None:
    def services(path: Path) -> list[str]:
        m = re.search(r"SERVICES: >-\n((?:    .+\n)+)", path.read_text(encoding="utf-8"))
        assert m, path
        return m.group(1).split()

    assert services(WF) == services(CI)


def test_issue_step_is_conditional_and_labelled() -> None:
    steps = _wf()["jobs"]["main-health"]["steps"]
    red = [s for s in steps if "main_health_issue.py red" in s.get("run", "")]
    green = [s for s in steps if "main_health_issue.py green" in s.get("run", "")]
    assert len(red) == 1 and "failure()" in red[0]["if"]
    assert len(green) == 1 and "success" in green[0]["if"]
    assert "main-red" in ISSUE.read_text(encoding="utf-8")


def test_scripts_are_executable_and_pass_bash_syntax() -> None:
    for s in (RUN_ALL, MERGEABLE):
        assert os.stat(s).st_mode & stat.S_IXUSR, f"{s.name} must be executable"
        subprocess.run(["bash", "-n", str(s)], check=True)


def _fake_gh(tmp: Path, existing: list[dict]) -> Path:
    """A `gh` that records writes and answers the reads the script makes."""
    calls = tmp / "calls.jsonl"
    gh = tmp / "gh"
    gh.write_text(textwrap.dedent(f"""\
            #!/usr/bin/env python3
            import json, sys
            a = sys.argv[2:]  # drop the `api` subcommand
            body = sys.stdin.read() if "--input" in a else None
            open({str(calls)!r}, "a").write(json.dumps({{"args": a, "body": body}}) + "\\n")
            path = [x for x in a if x.startswith("repos/")][0]
            if "issues?labels=main-red" in path:
                print(json.dumps({existing!r}))
            elif "/runs?" in path:
                print(json.dumps({{"workflow_runs": []}}))
            elif "/commits?" in path:
                print(json.dumps([{{"sha": "a" * 40, "commit": {{"message": "feat: x (#1)\\n\\nbody"}}}}]))
            else:
                print("{{}}")
            """))
    gh.chmod(0o755)
    return calls


def _run_issue(tmp: Path, mode: list[str], existing: list[dict]) -> list[dict]:
    calls = _fake_gh(tmp, existing)
    log = tmp / "log"
    log.write_text("--- a/x.py\n+++ b/x.py\nwould reformat x.py\n")
    failed = tmp / "failed"
    failed.write_text("black --check .\n")
    env = {
        **os.environ,
        "GH": str(tmp / "gh"),
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": "b" * 40,
        "GITHUB_RUN_ID": "7",
    }
    args = [str(ISSUE), *mode] + ([str(log), str(failed)] if mode == ["red"] else [])
    subprocess.run(["python3", *args], check=True, env=env)
    return [json.loads(x) for x in calls.read_text().splitlines()]


def _writes(calls: list[dict]) -> list[dict]:
    return [c for c in calls if "-X" in c["args"]]


def test_red_opens_exactly_one_labelled_issue(tmp_path: Path) -> None:
    w = _writes(_run_issue(tmp_path, ["red"], existing=[]))
    assert len(w) == 1 and w[0]["args"][:2] == ["-X", "POST"]
    payload = json.loads(w[0]["body"])
    assert payload["labels"] == ["main-red"]
    assert "would reformat x.py" in payload["body"] and "feat: x (#1)" in payload["body"]


def test_red_updates_the_existing_issue_instead_of_opening_another(tmp_path: Path) -> None:
    w = _writes(_run_issue(tmp_path, ["red"], existing=[{"number": 42}]))
    paths = [x["args"][2] for x in w]
    assert paths == ["repos/o/r/issues/42", "repos/o/r/issues/42/comments"]
    assert not any(p.endswith("/issues") for p in paths)


def test_green_closes_the_open_issue_and_is_silent_otherwise(tmp_path: Path) -> None:
    w = _writes(_run_issue(tmp_path, ["green"], existing=[{"number": 42}]))
    assert json.loads(w[-1]["body"])["state"] == "closed"
    other = tmp_path / "none"
    other.mkdir()
    assert _writes(_run_issue(other, ["green"], existing=[])) == []


@pytest.mark.skipif(not shutil.which("black"), reason="black not installed")
def test_fast_check_runner_goes_red_on_unformatted_file_and_green_after(tmp_path: Path) -> None:
    """Behavioural red/green of the runner on a scratch repo (no network)."""
    repo = tmp_path / "r"
    (repo / "scripts" / "ci").mkdir(parents=True)
    (repo / "tests" / "contract").mkdir(parents=True)
    shutil.copy(RUN_ALL, repo / "scripts" / "ci" / "run_fast_checks.sh")
    (repo / "pyproject.toml").write_text(
        "[tool.black]\nline-length = 100\n[tool.ruff]\nline-length = 120\n"
    )
    (repo / "tests" / "contract" / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    mod = repo / "m.py"
    mod.write_text("x = 1\n")

    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)

    git("init", "-q")
    env = {**os.environ, "FAST_CHECKS_LOG": str(tmp_path / "log")}

    def run() -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "scripts/ci/run_fast_checks.sh"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
        )

    assert run().returncode == 0
    mod.write_text("x   =   1\n")  # deliberately unformatted
    red = run()
    assert red.returncode == 1
    assert (tmp_path / "log.failed").read_text().splitlines() == ["black --check ."]
    mod.write_text("x = 1\n")
    assert run().returncode == 0
