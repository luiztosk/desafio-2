"""Pytest bootstrap for the benchmark evaluator tests.

Puts the benchmarks/ directory (the parent of this tests/ directory) on
sys.path so ``from evaluator import FinalPriceEvaluator`` resolves under
root pytest, mirroring the sys.path precedent in benchmarks/run.py.
"""

import sys
from pathlib import Path

BENCHMARKS_DIR = Path(__file__).resolve().parent.parent
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))
