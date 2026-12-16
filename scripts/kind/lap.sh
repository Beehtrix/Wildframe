#!/usr/bin/env bash
# Append "<name> <epoch seconds>" to the timings log; kind-timings.py turns the
# differences into per-phase durations. Usage: lap.sh <name>
set -euo pipefail
mkdir -p "${ARTIFACT_DIR:-artifacts}"
printf '%s\t%s\n' "$1" "$(date +%s.%N)" >> "${ARTIFACT_DIR:-artifacts}/timings.tsv"
