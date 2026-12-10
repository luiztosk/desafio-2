#!/usr/bin/env bash
# Aggregate pinned-gates entry point (ADR 0005 item 2 / Plan 12 Phase 1).
# Usage: scripts/gates/check.sh [scope words ignored — gates are repo-wide]
# Runs every gate, prints a PASS/FAIL summary, exits 1 if any gate fails.
# Order matters: test produces coverage.json used by the complexity gate.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2

declare -a NAMES=(test lint complexity deps duplication mutation)
declare -a STATUSES=()

for name in "${NAMES[@]}"; do
  echo "===== gate: $name ====="
  "scripts/gates/$name.sh"
  STATUSES+=("$?")
done

echo "===== gate summary ====="
failed=0
for i in "${!NAMES[@]}"; do
  if [ "${STATUSES[$i]}" -eq 0 ]; then
    echo "PASS ${NAMES[$i]}"
  else
    echo "FAIL ${NAMES[$i]} (exit ${STATUSES[$i]})"
    failed=1
  fi
done
exit "$failed"
