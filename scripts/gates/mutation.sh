#!/usr/bin/env bash
# Mutation gate: mutmut over the foundation packages (scope in root
# pyproject.toml [tool.mutmut]). PASS requires stats collected, zero
# survivors, and zero unchecked mutants. Override runtime with
# MUTATION_TIMEOUT_SECONDS (default 900).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
# Plan 43 §10: gates are secret-free — never let uv load a (possibly encrypted) root .env.
export UV_NO_ENV_FILE=1
mkdir -p scripts/gates/artifacts

run_output=$(timeout "${MUTATION_TIMEOUT_SECONDS:-900}" uv run mutmut run 2>&1)
echo "$run_output" | tail -n 5
uv run mutmut results > scripts/gates/artifacts/mutation.txt 2>&1 || true

survivors=$(grep -c ": survived" scripts/gates/artifacts/mutation.txt || true)
# mutmut 3.10 `results` spells unchecked mutants ": no tests" (not ": not checked").
unchecked=$(grep -c ": no tests" scripts/gates/artifacts/mutation.txt || true)
echo "mutation gate: survived=$survivors unchecked=$unchecked (detail: scripts/gates/artifacts/mutation.txt)"

if echo "$run_output" | grep -q "failed to collect stats"; then
  echo "mutation gate: FAIL (runner could not collect stats — usually no tests)"
  exit 1
fi
if [ "$survivors" -ne 0 ] || [ "$unchecked" -ne 0 ]; then
  echo "mutation gate: FAIL"
  exit 1
fi
echo "mutation gate: PASS"
