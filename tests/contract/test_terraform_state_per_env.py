"""Every Terraform environment has its own remote state (#1274).

The root module used to hard-code ``key = "prod/terraform.tfstate"`` so
``-var environment=staging`` read the production state. The backend is now
partial (``backend "s3" {}``) and ``backends/<environment>.hcl`` supplies the key.
Parsed with python-hcl2; nothing here needs AWS.
"""

from __future__ import annotations

import re
from pathlib import Path

import hcl2

ROOT = Path(__file__).resolve().parents[2]
TF = ROOT / "infrastructure" / "terraform"
ENV = TF / "backends"
RUNBOOK = ROOT / "docs" / "runbooks" / "terraform-state-migration.md"


def _q(v):
    return v[1:-1] if isinstance(v, str) and v[:1] == v[-1:] == '"' else v


def _env_files() -> dict[str, dict]:
    out = {}
    for f in sorted(ENV.glob("*.hcl")):
        with f.open() as fh:
            out[f.stem] = {k: _q(v) for k, v in hcl2.load(fh).items() if not k.startswith("__")}
    return out


def _environments() -> list[str]:
    text = (TF / "variables.tf").read_text()
    block = re.search(r'variable "environment".*?contains\(\[(.*?)\]', text, re.S)
    assert block, "environment validation not found"
    return re.findall(r'"([a-z]+)"', block.group(1))


def test_root_backend_is_partial_with_no_literal_key():
    with (TF / "main.tf").open() as fh:
        doc = hcl2.load(fh)
    backend = doc["terraform"][0]["backend"][0]
    ((name, body),) = backend.items()
    assert _q(name) == "s3"
    for forbidden in ("key", "bucket", "dynamodb_table", "region"):
        assert (
            forbidden not in body
        ), f"backend must not hard-code `{forbidden}`; it belongs in backends/*.hcl"


def test_every_allowed_environment_has_a_backend_file():
    files = _env_files()
    for env in _environments():
        assert env in files, f"backends/{env}.hcl missing"
    assert "production-dr" in files


def test_state_keys_are_distinct_and_named_after_the_environment():
    files = _env_files()
    keys = {name: cfg["key"] for name, cfg in files.items()}
    assert len(set(keys.values())) == len(keys), keys
    for name, key in keys.items():
        assert key == f"{name}/terraform.tfstate", (name, key)
    assert not any(k.startswith("prod/") for k in keys.values()), "prod/ is the legacy key"


def test_every_backend_file_is_encrypted_and_locked_on_the_shared_table():
    for name, cfg in _env_files().items():
        assert cfg["encrypt"] is True, name
        assert cfg["dynamodb_table"] == "terraform-locks", name
        assert cfg["bucket"] == "wildframe-terraform-state", name
        assert cfg["region"], name


def test_bootstrap_resources_match_the_backend_files():
    text = (TF / "main.tf").read_text()
    cfg = next(iter(_env_files().values()))
    assert f'bucket = "{cfg["bucket"]}"' in text
    assert f'name         = "{cfg["dynamodb_table"]}"' in text


def test_runbook_has_the_owner_steps():
    text = RUNBOOK.read_text()
    for needle in (
        "terraform state pull",
        "init -migrate-state -backend-config=backends/production.hcl",
        "-detailed-exitcode",
        "Rollback",
        "terraform state push",
        "prod/terraform.tfstate",
    ):
        assert needle in text, needle
    for env in _env_files():
        assert f"backends/{env}.hcl" in text, env
