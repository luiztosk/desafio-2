#!/usr/bin/env bash
# Behavior + coverage gate: pytest under coverage.py; emits JSON for the CRAP gate.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
# Plan 43 §10: gates are secret-free — never let uv load a (possibly encrypted) root .env.
export UV_NO_ENV_FILE=1
mkdir -p scripts/gates/artifacts

# --ignore=mutants: a prior mutation.sh run leaves mutmut's generated
# mutants/ tree (copied tests/ included); without this, pytest collects
# mutants/tests/test_oracle_hardening.py and fails with "import file
# mismatch". The mutants/ tree itself is preserved (mutation manifest
# state); this gate simply never collects from it.
uv run coverage run -m pytest -q --ignore=mutants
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
