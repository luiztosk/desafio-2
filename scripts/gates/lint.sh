#!/usr/bin/env bash
# Lint gate (Python). TS lint/typecheck entry points are inventoried in
# Plan 12 Phase 1 baseline; they join this gate when node_modules pinning lands.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2

uv run ruff check apps packages benchmarks
status=$?
[ "$status" -eq 0 ] && echo "lint gate: PASS" || echo "lint gate: FAIL (ruff exit $status)"
exit "$status"
