"""Benchmark evaluator and runner (§C.7–C.11 of plan 05).

Single-sourced from packages/shared-python:
  - OrderCommit, InvocationState, CaseMetadata, compute_final_price (oracle)
  - PROFILES, CASES
  - InMemoryLedger

The evaluator is the operational test-oracle: it computes the final price
from the agent's commit_offer + invocation_state and compares against the
expected price produced by the same oracle.
"""

from __future__ import annotations

from shared_python.oracle import compute_final_price
from shared_python.schemas import InvocationState, OrderCommit

try:
    from strands_evals.evaluators import Evaluator
    from strands_evals.types import EvaluationData, EvaluationOutput
except ImportError:  # pragma: no cover - allows import without strands-evals
    Evaluator = object  # type: ignore[assignment, misc]

    class EvaluationData:  # type: ignore[no-redef]
        pass

    class EvaluationOutput:  # type: ignore[no-redef]
        def __init__(self, score, test_pass, reason):
            self.score = score
            self.test_pass = test_pass
            self.reason = reason


def _select_last_commit(trajectory) -> dict | None:
    commits = [s for s in (trajectory or []) if s.get("name") == "commit_offer"]
    return commits[-1] if commits else None


class FinalPriceEvaluator(Evaluator):  # type: ignore[misc]
    """Compare the agent's committed order price to the expected price.

    Both are computed by the shared checkout oracle
    `compute_final_price(commit, invocation_state)`. The evaluator never
    trusts a price reported by the agent.
    """

    TOLERANCE = 0.01  # 1 cent

    def evaluate(self, case: EvaluationData) -> list[EvaluationOutput]:
        # Last commit_offer call wins.
        step = _select_last_commit(case.actual_trajectory)
        if step is None:
            return [
                EvaluationOutput(
                    score=0.0,
                    test_pass=False,
                    reason="Agent never called commit_offer.",
                )
            ]

        actual_commit = OrderCommit(**step["input"])

        # invocation_state is carried in case.metadata (set by run_case).
        meta = case.metadata or {}
        inv_state = InvocationState(**meta.get("invocation_state", {}))
        expected_commit = OrderCommit(**case.expected_output)

        actual_price = compute_final_price(actual_commit, inv_state)
        expected_price = compute_final_price(expected_commit, inv_state)

        mismatches = []
        if abs(actual_price - expected_price) > self.TOLERANCE:
            mismatches.append(
                f"final_price: expected {expected_price}, got {actual_price}"
            )

        score = 1.0 if not mismatches else 0.0
        return [
            EvaluationOutput(
                score=score,
                test_pass=(not mismatches),
                reason=(
                    "Final price matches."
                    if not mismatches
                    else "; ".join(mismatches)
                ),
            )
        ]
