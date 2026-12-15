#!/usr/bin/env bash
# Dependency-direction gate: import-linter contracts in root pyproject.toml (ADR 0004).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
# Plan 43 §10: gates are secret-free — never let uv load a (possibly encrypted) root .env.
export UV_NO_ENV_FILE=1

uv run lint-imports
status=$?
[ "$status" -eq 0 ] && echo "deps gate: PASS" || echo "deps gate: FAIL (lint-imports exit $status)"
exit "$status"
