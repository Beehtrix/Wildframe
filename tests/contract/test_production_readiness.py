"""Production readiness matrix gate (Delusional Phase 2).

Fails when docs/PRODUCTION_READINESS.md / docs/production_readiness.json are stale
(regenerate: ``python scripts/readiness/matrix.py``) and when the number of empty
cells goes up. The goal is 0 empty cells; the count must never rise.

Ratchet baseline: the committed json is the ceiling (a change that adds a route or
removes a test without regenerating is stale AND raises the count). The baseline is
also read from ``origin/main`` (or ``READINESS_BASE_JSON``) so a PR cannot lift its
own ceiling by regenerating a worse matrix.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "readiness_matrix", REPO / "scripts/readiness/matrix.py"
)
matrix = importlib.util.module_from_spec(_spec)
sys.modules["readiness_matrix"] = matrix
_spec.loader.exec_module(matrix)  # type: ignore[union-attr]


@pytest.fixture(scope="module")
def regenerated() -> dict:
    return matrix.generate(frozen=True)


def _worse(new: dict, base: dict) -> list[str]:
    out = []
    for col, v in new["summary"].items():
        old = base["summary"].get(col)
        if old is None:
            old = {
                "filled": v["total"],
                "total": v["total"],
            }  # a new column must start with 0 empties
        if v["total"] - v["filled"] > old["total"] - old["filled"]:
            out.append(f"{col}: empty {old['total'] - old['filled']} -> {v['total'] - v['filled']}")
    return out


def test_matrix_files_are_fresh(regenerated: dict) -> None:
    js = json.dumps(regenerated, indent=1, ensure_ascii=False) + "\n"
    assert (
        matrix.JSON_PATH.read_text() == js
    ), "docs/production_readiness.json is stale: run python scripts/readiness/matrix.py"
    assert matrix.MD_PATH.read_text() == matrix.render_md(
        regenerated
    ), "docs/PRODUCTION_READINESS.md is stale: run python scripts/readiness/matrix.py"


def test_empty_cells_never_increase_vs_committed(regenerated: dict) -> None:
    worse = _worse(regenerated, json.loads(matrix.JSON_PATH.read_text()))
    assert not worse, f"empty cells increased vs committed matrix (goal 0, never up): {worse}"


def test_empty_cells_never_increase_vs_main(regenerated: dict) -> None:
    base = os.environ.get("READINESS_BASE_JSON")
    if base:
        text = Path(base).read_text()
    else:

        def git(*a: str) -> subprocess.CompletedProcess:
            return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True)

        if git("rev-parse", "--verify", "-q", "origin/main").returncode != 0:
            if os.environ.get("CI"):
                pytest.fail(
                    "origin/main not fetched in CI: set fetch-depth: 0 on checkout (ratchet baseline missing)"
                )
            pytest.skip("origin/main not fetched locally; ratchet vs main not checked")
        proc = git("show", "origin/main:docs/production_readiness.json")
        if proc.returncode != 0:
            pytest.skip("bootstrap: origin/main has no matrix yet (the PR that introduces it)")
        text = proc.stdout
    worse = _worse(regenerated, json.loads(text))
    assert not worse, f"empty cells increased vs origin/main (goal is 0, never up): {worse}"
