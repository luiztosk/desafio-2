#!/usr/bin/env bash
# Duplication gate: jscpd pinned by version (no lockfile for npx tools).
# ub-mode Dryer threshold: duplication < 0.8%.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
mkdir -p scripts/gates/artifacts

# Plan 72 §5.1: vendored shadcn/ui primitives under components/ui/** are
# excluded from duplication only (threshold/min-tokens unchanged); authored
# wrappers around them stay fully gated.
npx --yes jscpd@4.0.5 apps packages benchmarks \
  --min-tokens 50 --threshold 0.8 --reporters console \
  --ignore "**/node_modules/**" --ignore "**/dist/**" \
  --ignore "**/apps/web/src/components/ui/**"
status=$?
[ "$status" -eq 0 ] && echo "duplication gate: PASS" || echo "duplication gate: FAIL (jscpd exit $status)"
exit "$status"
