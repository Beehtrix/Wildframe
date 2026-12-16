#!/usr/bin/env bash
# Pre-merge check: would this PR keep main green once merged?
#
#   scripts/ci/check_mergeable_against_main.sh <pr-number | branch | sha>
#
# Merges the PR head with the *current* origin/main in a throwaway worktree
# (nothing in your checkout, branch or index is touched, nothing is pushed),
# then runs black, ruff and tests/contract there. Exit 0 = safe to merge,
# 1 = a check failed on the merged result, 2 = could not merge or bad usage.
# Target: under 3 minutes. Each PR was green alone in the incidents that
# motivated this (#1234 black, #1310 ENV_REFERENCE); the merge result was not.
#
# Env: BASE_REF (default origin/main), KEEP_WORKTREE=1 to keep the merge tree.
set -euo pipefail
target="${1:?usage: $0 <pr-number|branch|sha>}"
base="${BASE_REF:-origin/main}"
repo="$(git rev-parse --show-toplevel)"
cd "$repo"

git fetch -q origin main
if [[ "$target" =~ ^[0-9]+$ ]]; then
  git fetch -q origin "pull/$target/head"
  head_sha="$(git rev-parse FETCH_HEAD)"
else
  git fetch -q origin "$target" 2>/dev/null || true
  head_sha="$(git rev-parse --verify -q "origin/$target" || git rev-parse --verify "$target")"
fi

wt="$(mktemp -d "${TMPDIR:-/tmp}/mergeable.XXXXXX")"
cleanup() {
  [ "${KEEP_WORKTREE:-0}" = "1" ] || { git -C "$repo" worktree remove --force "$wt" 2>/dev/null || rm -rf "$wt"; }
}
trap cleanup EXIT

git worktree add -q --detach "$wt" "$base"
cd "$wt"
git config user.email gate@example.invalid
git config user.name merge-gate
echo "Merging $head_sha into $(git rev-parse --short "$base") ..."
if ! git merge -q --no-edit --no-ff "$head_sha" >/dev/null 2>&1; then
  echo "MERGE CONFLICT: $target does not merge cleanly into $base" >&2
  exit 2
fi

rc=0
FAST_CHECKS_LOG="$wt/fast-checks.log" bash scripts/ci/run_fast_checks.sh || rc=$?
if [ "$rc" -ne 0 ]; then
  echo "NOT MERGEABLE: failed on the merged result: $(tr '\n' ' ' <"$wt/fast-checks.log.failed")" >&2
  tail -n 60 "$wt/fast-checks.log" >&2
  exit 1
fi
echo "MERGEABLE: black, ruff and contract tests green on $target + $base"
