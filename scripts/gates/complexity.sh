#!/usr/bin/env bash
# Complexity/CRAP gate: radon complexity x coverage.py (see crap.py). Ceiling CRAP < 10.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
# Plan 43 §10: gates are secret-free — never let uv load a (possibly encrypted) root .env.
export UV_NO_ENV_FILE=1

uv run python scripts/gates/crap.py
status=$?
[ "$status" -eq 0 ] && echo "complexity gate: PASS" || echo "complexity gate: FAIL (exit $status)"
exit "$status"
