#!/usr/bin/env bash
# Lint gate (Python). TS lint/typecheck entry points are inventoried in
# Plan 12 Phase 1 baseline; they join this gate when node_modules pinning lands.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
# Plan 43 §10: gates are secret-free — never let uv load a (possibly encrypted) root .env.
export UV_NO_ENV_FILE=1

uv run ruff check apps packages benchmarks
status=$?
[ "$status" -eq 0 ] && echo "lint gate: PASS" || echo "lint gate: FAIL (ruff exit $status)"
exit "$status"
