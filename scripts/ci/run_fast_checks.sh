#!/usr/bin/env bash
# Fast "is main still healthy" subset, shared by the main-health workflow and
# scripts/ci/check_mergeable_against_main.sh so both run exactly the same thing.
#
#   black --check .   ruff check .   pytest tests/contract -o addopts=
#   (+ mypy per service when WITH_MYPY=1; needs poetry, slow, CI only)
#
# Every check runs even if an earlier one fails, so one report lists all
# failures. Output is appended to $FAST_CHECKS_LOG (default: fast-checks.log).
# Exit status is 1 when any check failed, 0 otherwise. Failed check names are
# written to "$FAST_CHECKS_LOG.failed", one per line.
set -u
cd "$(git rev-parse --show-toplevel)"
LOG="${FAST_CHECKS_LOG:-fast-checks.log}"
: >"$LOG"
: >"$LOG.failed"
rc=0

run() {
  local name="$1"
  shift
  echo "::group::$name" | tee -a "$LOG"
  echo "+ $*" >>"$LOG"
  if "$@" >>"$LOG" 2>&1; then
    echo "PASS $name" | tee -a "$LOG"
  else
    echo "FAIL $name" | tee -a "$LOG"
    echo "$name" >>"$LOG.failed"
    rc=1
  fi
  echo "::endgroup::" | tee -a "$LOG"
}

run "black --check ." black --check .
run "ruff check ." ruff check .
run "pytest tests/contract" python -m pytest tests/contract -o addopts= -q -p no:cacheprovider

if [ "${WITH_MYPY:-0}" = "1" ]; then
  # Same loop as the Lint job in ci-cd.yml (SERVICES is defined there).
  for svc in ${SERVICES:?SERVICES must be set when WITH_MYPY=1}; do
    run "mypy $svc" bash -c "cd services/$svc && poetry install --no-interaction --with dev && poetry run mypy app --config-file pyproject.toml --warn-unused-configs --no-error-summary"
  done
fi

# Echo the failing output so a local run is useful without opening the log.
if [ "$rc" -ne 0 ]; then
  echo "---- failing checks: $(tr '\n' ',' <"$LOG.failed")" >&2
fi
exit "$rc"
