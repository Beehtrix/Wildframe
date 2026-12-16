#!/usr/bin/env python3
"""Open, update or close the single `main-red` issue for the main-health gate.

    main_health_issue.py red   <log> <failed-file>
    main_health_issue.py green

Needs only `issues: write` (plus read of contents/actions for the culprit
list). Talks to GitHub through `gh api`, never pushes anything. Env:
GITHUB_REPOSITORY, GITHUB_SHA, GITHUB_RUN_ID, GITHUB_SERVER_URL, GH (binary,
default "gh"), DRY_RUN=1 to print instead of writing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

LABEL = "main-red"
TITLE = "main is red: main-health gate failed"
MAX_LOG = 40_000  # GitHub body limit is 65536


def gh(*args: str, payload: dict | None = None):
    cmd = [os.environ.get("GH", "gh"), "api", *args]
    if payload is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(
        cmd,
        input=json.dumps(payload) if payload is not None else None,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {out.stderr.strip()}")
    return json.loads(out.stdout) if out.stdout.strip() else None


def culprits(repo: str, sha: str) -> list[str]:
    """Merge commits since the last green run of this workflow (best effort)."""
    base = None
    try:
        runs = gh(
            f"repos/{repo}/actions/workflows/main-health.yml/runs?branch=main&status=success&per_page=1"
        )
        if runs and runs.get("workflow_runs"):
            base = runs["workflow_runs"][0]["head_sha"]
    except RuntimeError:
        pass
    try:
        if base and base != sha:
            commits = gh(f"repos/{repo}/compare/{base}...{sha}")["commits"]
            header = f"since last green run ({base[:8]})"
        else:
            commits = list(reversed(gh(f"repos/{repo}/commits?sha={sha}&per_page=10")))
            header = "last 10 commits (no previous green run found)"
    except RuntimeError as e:
        return [f"(could not list commits: {e})"]
    lines = [f"Commits {header}, oldest first:"]
    for c in commits:
        lines.append(f"- {c['sha'][:8]} {c['commit']['message'].splitlines()[0]}")
    return lines


def open_issue(repo: str):
    issues = gh(f"repos/{repo}/issues?labels={LABEL}&state=open&per_page=1") or []
    return issues[0] if issues else None


def write(method: str, path: str, payload: dict, dry: bool):
    if dry:
        print(f"DRY_RUN {method} {path}\n{json.dumps(payload, indent=1)}")
        return
    gh("-X", method, path, payload=payload)


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    repo, sha = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"]
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{repo}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '0')}"
    dry = os.environ.get("DRY_RUN") == "1"
    existing = open_issue(repo)

    if mode == "green":
        if existing:
            n = existing["number"]
            write(
                "POST",
                f"repos/{repo}/issues/{n}/comments",
                {"body": f"main is green again at {sha[:8]}: {run_url}"},
                dry,
            )
            write(
                "PATCH",
                f"repos/{repo}/issues/{n}",
                {"state": "closed", "state_reason": "completed"},
                dry,
            )
        return 0

    if mode != "red" or len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    log = open(argv[2], errors="replace").read()
    failed = [x for x in open(argv[3]).read().splitlines() if x]
    if len(log) > MAX_LOG:
        log = "... (truncated, full log in the run) ...\n" + log[-MAX_LOG:]
    body = "\n".join(
        [
            f"main is red at {sha[:8]}. Run: {run_url}",
            "",
            "Failed checks: " + (", ".join(f"`{f}`" for f in failed) or "(see log)"),
            "",
            *culprits(repo, sha),
            "",
            "Fix by PR (no direct pushes to main). The next green main-health run closes this issue.",
            "",
            "<details><summary>Output</summary>",
            "",
            "```",
            log.replace("```", "'''"),
            "```",
            "</details>",
        ]
    )
    if existing:
        n = existing["number"]
        write("PATCH", f"repos/{repo}/issues/{n}", {"body": body}, dry)
        write(
            "POST",
            f"repos/{repo}/issues/{n}/comments",
            {"body": f"Still red at {sha[:8]}: {run_url}\nFailed: {', '.join(failed)}"},
            dry,
        )
    else:
        write(
            "POST", f"repos/{repo}/issues", {"title": TITLE, "body": body, "labels": [LABEL]}, dry
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
