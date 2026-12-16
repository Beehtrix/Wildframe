"""The Terraform CI gate must exist, be pinned, and every checkov skip justified (#1279)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TF_DIR = ROOT / "infrastructure" / "terraform"


def _job() -> dict:
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci-cd.yml").read_text())
    return wf["jobs"]["terraform-lint"]


def test_terraform_job_runs_all_four_checks():
    runs = "\n".join(str(s.get("run", "")) for s in _job()["steps"])
    for needle in ("terraform fmt -check", "terraform validate", "tflint", "checkov -d ."):
        assert needle in runs, needle
    assert "--soft-fail" not in runs and "|| true" not in runs
    assert "continue-on-error" not in str(_job())


def test_terraform_job_pins_actions_and_tools():
    job = _job()
    for step in job["steps"]:
        uses = step.get("uses")
        if uses:
            assert re.search(r"@[0-9a-f]{40}$", uses), uses
    env = job["env"]
    assert re.fullmatch(r"[0-9a-f]{64}", env["TERRAFORM_SHA256"])
    assert re.fullmatch(r"[0-9a-f]{64}", env["TFLINT_SHA256"])
    assert re.fullmatch(r"\d+\.\d+\.\d+", env["CHECKOV_VERSION"])


def test_terraform_job_gates_image_builds():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci-cd.yml").read_text())
    assert "terraform-lint" in wf["jobs"]["build-images"]["needs"]


def test_every_checkov_skip_has_a_written_justification():
    skips = []
    for path in sorted(TF_DIR.glob("*.tf")):
        for line in path.read_text().splitlines():
            m = re.search(r"checkov:skip=(\S+?):(.*)$", line)
            if "checkov:skip" in line:
                assert m and len(m.group(2).strip()) >= 40, f"{path.name}: {line.strip()}"
                skips.append(m.group(1))
    assert skips  # the list is reviewed in the PR; a silent growth shows up here
    assert len(skips) <= 13, f"{len(skips)} skips: justify and review before raising this cap"
