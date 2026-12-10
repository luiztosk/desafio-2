#!/usr/bin/env bash
# Dependency-direction gate: import-linter contracts in root pyproject.toml (ADR 0004).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2

uv run lint-imports
status=$?
[ "$status" -eq 0 ] && echo "deps gate: PASS" || echo "deps gate: FAIL (lint-imports exit $status)"
exit "$status"
