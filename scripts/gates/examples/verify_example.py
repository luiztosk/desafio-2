#!/usr/bin/env python3
"""Standalone verification of the CRAP formula against known examples.

Replicates the scripts/gates/crap.py logic (radon cc + coverage.py per-function
coverage + CRAP = cc^2 * (1 - cov)^3 + cc) on scripts/gates/examples/demo.py and
compares against scripts/gates/examples/expected.json.

Exit 0 when every function matches its expected CRAP; exit 1 otherwise.
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO = HERE / "demo.py"
TEST = HERE / "test_demo.py"
EXPECTED = HERE / "expected.json"
COV_JSON = HERE / "coverage.json"
CEILING = 10


def function_coverage(executed, missing, lo, hi):
    statements = {ln for ln in executed | missing if lo <= ln <= hi}
    if not statements:
        return 0.0
    covered = {ln for ln in executed if lo <= ln <= hi}
    return len(covered & statements) / len(statements)


def main() -> int:
    radon = subprocess.run(
        [sys.executable, "-m", "radon", "cc", "--json", DEMO.name],
        cwd=HERE,
        capture_output=True,
        text=True,
        check=False,
    )
    if radon.returncode != 0:
        print(radon.stderr, file=sys.stderr)
        return 2

    subprocess.run(
        [sys.executable, "-m", "coverage", "run", "--source=demo", "-m", "pytest", "-q", str(TEST)],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [sys.executable, "-m", "coverage", "json", "-o", str(COV_JSON)],
        cwd=HERE,
        capture_output=True,
        text=True,
    )

    complexity = json.loads(radon.stdout)
    coverage = json.loads(COV_JSON.read_text())["files"]

    ok = True
    for path, blocks in complexity.items():
        file_cov = coverage.get(path, {})
        executed = set(file_cov.get("executed_lines", []))
        missing = set(file_cov.get("missing_lines", []))
        for block in blocks:
            cc = block["complexity"]
            cov = function_coverage(executed, missing, block["lineno"], block["endline"])
            crap = round(cc * cc * (1.0 - cov) ** 3 + cc, 2)
            name = block["name"]
            expected = None
            for row in json.loads(EXPECTED.read_text()):
                if Path(row["file"]).name == Path(path).name and row["function"] == name:
                    expected = row
                    break
            if expected is None:
                print(f"MISSING expected for {name}")
                ok = False
                continue
            match = abs(crap - expected["crap"]) < 0.001 and cc == expected["complexity"]
            status = "PASS" if match else "FAIL"
            if not match:
                ok = False
            print(
                f"{status}  {name}: cc={cc} cov={cov:.2f} crap={crap} "
                f"(expected cc={expected['complexity']} crap={expected['crap']})"
            )
            if crap >= CEILING:
                print(f"   -> at/over ceiling {CEILING}")

    print("ALL MATCH" if ok else "MISMATCH DETECTED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
