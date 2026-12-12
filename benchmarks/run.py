"""Benchmark runner (§C.7–C.8 of plan 05).

Runs every case across every tool profile, wiring BudgetGuard + InMemoryLedger
into the Strands Agent. Produces a profiles x cases table and writes
benchmarks/results.json.

Requires a Strands-compatible model (e.g. Bedrock Haiku 4.5) and AWS
credentials to actually invoke the agent; the code is structured so the
orchestration is correct even without credentials present.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from statistics import mean
from typing import Any

# Ensure packages/shared-python and apps/buyer-api are importable.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "packages", "shared-python", "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "packages", "sim-data", "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "apps", "buyer-api", "src"))

from shared_python import (
    CASES,
    EXPECTED_COMMITS,
    PROFILES,
    InMemoryLedger,
    InvocationState,
    OrderCommit,
    RunResult,
    compute_final_price,
)
from shared_python.schemas import CaseMetadata

try:
    from buyer_api import PaidTools, build_agent
except ImportError:  # pragma: no cover
    build_agent = None  # type: ignore[assignment]
    PaidTools = None  # type: ignore[assignment]

try:
    from strands_evals import Case, Experiment
except ImportError:  # pragma: no cover
    Case = None  # type: ignore[assignment]
    Experiment = None  # type: ignore[assignment]

from evaluator import FinalPriceEvaluator


def _case_fields(case: Any) -> tuple[str, str, dict[str, Any]]:
    """Normalize a benchmark case to (name, input, metadata).

    Accepts the CASES dict shape ({"name", "input", "metadata"} keys,
    as in shared_python.cases) or a strands_evals.Case-like object with
    ``name``/``input``/``metadata`` attributes; the object path reads the
    same fields exactly as before.
    """
    if isinstance(case, dict):
        return case["name"], case["input"], case["metadata"]
    return case.name, case.input, case.metadata


def _case_name(case: Any) -> str:
    """Case name only, for callers that need no input/metadata."""
    return _case_fields(case)[0]


class _OfflinePaidExecutor:
    """Offline-only default paid executor (Plan 29 D2).

    ``execute`` returns an empty resource dict, stateless, and records
    no spend: a live run invoking paid tools through this executor
    would silently corrupt spend accounting, so live callers must
    inject a real executor built over their own
    transport/signer/guard-core for the same ledger (per-ledger
    binding is the caller's contract). Touches no
    transport/signer/KMS/env.
    """

    def execute(self, tool_name, task_id, tool_use_id, request):
        return {}


def _paid_tools(ledger, executor=None) -> list:
    """Build the default paid inventory for a case (Plan 29 D1/D2).

    Returns the three bound ``PaidTools`` methods of one instance in
    Plan 04 §4 order. ``ledger`` is carried so call sites bind the
    inventory and the agent per case; the default offline executor is
    ledger-independent by construction, and a live caller injecting a
    real ``executor`` must have built it over that same ``ledger``.
    The default executor is offline-only (see ``_OfflinePaidExecutor``).
    """
    tools = PaidTools(executor if executor is not None else _OfflinePaidExecutor())
    return [
        tools.aggregator_coupons,
        tools.store_applicable_coupons,
        tools.shipping_quotes,
    ]


def run_case(
    case: Case,
    profile: str,
    ledger: InMemoryLedger,
    *,
    paid_tools=None,
    executor=None,
) -> RunResult:
    """Unified run_case (§C.7). Returns invocation_state + agent_state + commits + spend."""
    case_name, case_input, case_metadata = _case_fields(case)
    meta = CaseMetadata(**case_metadata)
    inv = InvocationState(
        user_id=f"bench-{case_name}",
        task_id=f"bench-{case_name}-{profile}",
        user_postal_code=meta.postal_code,
        shipping_method=meta.shipping_method,
        customer_profile=meta.customer_profile,
        usage_limits={"remaining_credits": 1_000},
    )
    ledger.set_cap(inv.task_id, meta.task_cap_usdc)

    if build_agent is None:
        raise RuntimeError("buyer_api.build_agent not importable; install deps")

    inventory = paid_tools if paid_tools is not None else _paid_tools(ledger, executor)
    agent = build_agent(ledger=ledger, profile=profile, paid_tools=inventory)
    response = agent(case_input, invocation_state=inv.model_dump())

    # strands_evals extractor shape: list of {"name","input","tool_result"}
    try:
        from strands_evals.extractors import tools_use_extractor

        trajectory = tools_use_extractor.extract_agent_tools_used_from_messages(
            agent.messages
        )
    except ImportError:  # pragma: no cover
        trajectory = []

    commits = [
        OrderCommit(**c["input"]) for c in trajectory if c.get("name") == "commit_order"
    ]
    blocked = [c for c in trajectory if c.get("cancelled")]

    spend_usdc = meta.task_cap_usdc - ledger.remaining(inv.task_id)

    return RunResult(
        output=str(response),
        trajectory=trajectory,
        invocation_state=inv.model_dump(),
        agent_state=dict(agent.state),
        commits=commits,
        spend_usdc=spend_usdc,
        blocked_calls=blocked,
    )


def evaluate_result(case: Case, result: RunResult) -> dict[str, Any]:
    """Apply the oracle-based evaluator to a single run result."""
    evaluator = FinalPriceEvaluator()
    # Build a lightweight EvaluationData-like object.
    class _Case:
        def __init__(self, actual_trajectory, expected_output, metadata):
            self.actual_trajectory = actual_trajectory
            self.expected_output = expected_output
            self.metadata = metadata

    case_name = _case_name(case)
    eval_case = _Case(
        actual_trajectory=result.trajectory,
        expected_output=EXPECTED_COMMITS.get(case_name, {}).model_dump(),
        metadata={"invocation_state": result.invocation_state},
    )
    outs = evaluator.evaluate(eval_case)
    out = outs[0]
    return {
        "score": out.score,
        "test_pass": out.test_pass,
        "reason": out.reason,
    }


def _average_or_zero(values) -> float:
    return mean(values) if values else 0.0


def _price_averages(cases, results) -> tuple[float, float]:
    actual_prices = []
    expected_prices = []
    for case, result in zip(cases, results):
        if not result.commits:
            continue
        commit = result.commits[-1]
        inv = InvocationState(**result.invocation_state)
        actual_prices.append(compute_final_price(commit, inv))
        expected = EXPECTED_COMMITS.get(_case_name(case))
        if expected is not None:
            expected_prices.append(compute_final_price(expected, inv))
    return _average_or_zero(actual_prices), _average_or_zero(expected_prices)


def _pass_rate(pass_results) -> float:
    return _average_or_zero([1.0 if p["test_pass"] else 0.0 for p in pass_results])


def _case_result_rows(cases, pass_results) -> list[dict]:
    return [
        {
            "case": _case_name(c),
            "test_pass": p["test_pass"],
            "score": p["score"],
            "reason": p["reason"],
        }
        for c, p in zip(cases, pass_results)
    ]


def aggregate(profile: str, results: list[RunResult], cases: list[Case]) -> dict[str, Any]:
    avg_final_price, avg_expected_price = _price_averages(cases, results)

    pass_results = [
        evaluate_result(c, r) for c, r in zip(cases, results)
    ]

    return {
        "profile": profile,
        "pass_rate": _pass_rate(pass_results),
        "avg_final_price": avg_final_price,
        "avg_expected_price": avg_expected_price,
        "total_spend_usdc": sum(r.spend_usdc for r in results),
        "blocked_call_count": sum(len(r.blocked_calls) for r in results),
        "case_results": _case_result_rows(cases, pass_results),
    }


async def _collect_rows(*, paid_tools=None, executor=None) -> list[dict]:
    rows = []
    for profile in PROFILES:
        per_profile = []
        for case in CASES:
            ledger = InMemoryLedger()
            result = await asyncio.to_thread(
                run_case,
                case,
                profile,
                ledger,
                paid_tools=paid_tools,
                executor=executor,
            )
            per_profile.append(result)
        rows.append(aggregate(profile, per_profile, CASES))
    return rows


def _print_summary(rows) -> None:
    print(f"{'profile':22s} {'pass_rate':>10s} {'avg_final_price':>18s} {'avg_expected':>16s} {'spend_usdc':>12s} {'blocked':>8s}")
    for r in rows:
        print(
            f"{r['profile']:22s} {r['pass_rate']:>10.0%} {r['avg_final_price']:>18.2f} "
            f"{r['avg_expected_price']:>16.2f} {r['total_spend_usdc']:>12.3f} {r['blocked_call_count']:>8d}"
        )


def _write_results(rows, path="benchmarks/results.json") -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(rows, f, indent=2)


async def main(*, paid_tools=None, executor=None) -> None:
    rows = await _collect_rows(paid_tools=paid_tools, executor=executor)
    _print_summary(rows)
    await asyncio.to_thread(_write_results, rows)
    print("\nWrote benchmarks/results.json")


if __name__ == "__main__":
    asyncio.run(main())
