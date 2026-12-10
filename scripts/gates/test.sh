#!/usr/bin/env bash
# Behavior + coverage gate: pytest under coverage.py; emits JSON for the CRAP gate.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
mkdir -p scripts/gates/artifacts

uv run coverage run -m pytest -q
pytest_status=$?

uv run coverage report --show-missing | tee scripts/gates/artifacts/coverage.txt
report_status=${PIPESTATUS[0]}

uv run coverage json
json_status=$?

if [ "$pytest_status" -ne 0 ]; then
  echo "test gate: FAIL (pytest exit $pytest_status)"
  exit "$pytest_status"
fi
if [ "$report_status" -ne 0 ] || [ "$json_status" -ne 0 ]; then
  echo "test gate: FAIL (coverage toolchain)"
  exit 1
fi
echo "test gate: PASS"
