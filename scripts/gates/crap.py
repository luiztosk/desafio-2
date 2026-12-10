#!/usr/bin/env python3
"""CRAP gate: standard CRAP = cc^2 * (1 - coverage)^3 + cc, per function.

Complexity comes from radon (`radon cc --json`); per-function coverage is
derived from coverage.py's JSON report (executed vs missing statement lines
inside the function's line range). Ceiling is CRAP < 10 (ADR 0005 item 2).
Requires scripts/gates/artifacts/coverage.json (the test gate produces it).
Exit 1 if any function is at or over the ceiling.
"""

import json
import subprocess
import sys
from pathlib import Path

CEILING = 10
ROOT = Path(__file__).resolve().parents[2]
COVERAGE_JSON = ROOT / "scripts/gates/artifacts/coverage.json"
OUT_JSON = ROOT / "scripts/gates/artifacts/crap.json"
SOURCE_DIRS = [
    "apps/buyer-api/src",
    "apps/seller-api/src",
    "packages/shared-python/src",
    "packages/sim-data/src",
    "benchmarks",
]


def function_coverage(executed: set[int], missing: set[int], lo: int, hi: int) -> float:
    statements = {ln for ln in executed | missing if lo <= ln <= hi}
    if not statements:
        return 0.0
    covered = {ln for ln in executed if lo <= ln <= hi}
    return len(covered & statements) / len(statements)


def main() -> int:
    if not COVERAGE_JSON.exists():
        print(f"ERROR: {COVERAGE_JSON} missing — run the test gate first.", file=sys.stderr)
        return 2

    radon = subprocess.run(
        [sys.executable, "-m", "radon", "cc", "--json", *SOURCE_DIRS],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if radon.returncode != 0:
        print(radon.stderr, file=sys.stderr)
        return 2
    complexity = json.loads(radon.stdout)
    coverage = json.loads(COVERAGE_JSON.read_text())["files"]

    rows = []
    for path, blocks in complexity.items():
        file_cov = coverage.get(path)
        executed = set(file_cov["executed_lines"]) if file_cov else set()
        missing = set(file_cov["missing_lines"]) if file_cov else set()
        for block in blocks:
            cc = block["complexity"]
            cov = function_coverage(executed, missing, block["lineno"], block["endline"])
            crap = cc * cc * (1.0 - cov) ** 3 + cc
            rows.append(
                {
                    "file": path,
                    "function": block["name"],
                    "lineno": block["lineno"],
                    "complexity": cc,
                    "coverage": round(cov, 4),
                    "crap": round(crap, 2),
                }
            )

    rows.sort(key=lambda r: r["crap"], reverse=True)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(rows, indent=2) + "\n")

    failing = [r for r in rows if r["crap"] >= CEILING]
    print(f"{'CRAP':>7} {'cc':>3} {'cov%':>6}  function")
    for r in failing:
        print(f"{r['crap']:>7} {r['complexity']:>3} {r['coverage'] * 100:>6.1f}  {r['file']}:{r['lineno']} {r['function']}")
    print(f"functions checked: {len(rows)}; at/over CRAP {CEILING}: {len(failing)}")
    print(f"full report: {OUT_JSON.relative_to(ROOT)}")
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
