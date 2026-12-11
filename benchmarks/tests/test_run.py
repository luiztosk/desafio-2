"""ACC-052 run_case legs + runner smoke (Plan 26 D2/D5).

Drives the real ``run.run_case`` offline: a fake agent is monkeypatched
at ``run.build_agent`` (settling known amounts on the real ledger) and
the ``strands_evals`` trajectory extractor is stubbed via ``sys.modules``
with a canned trajectory — no live agent/model, no AWS, no seller, no
``main()`` and no ``results.json`` write anywhere in this file.
"""

import sys
import types

import pytest
import run as bench_run

from shared_python import (
    CASES,
    EXPECTED_COMMITS,
    PROFILES,
    InMemoryLedger,
    RunResult,
)

CHINA_CASE_NAME = "china-vs-libre-standard-01310"
RUN_RESULT_FIELDS = {
    "output",
    "trajectory",
    "invocation_state",
    "agent_state",
    "commits",
    "spend_usdc",
    "blocked_calls",
}


def _case_by_name(name):
    return next(case for case in CASES if case["name"] == name)


class _FakeAgent:
    """Callable stand-in for a strands Agent at the build_agent seam."""

    def __init__(self, ledger, settle_amounts):
        self._ledger = ledger
        self._settle_amounts = settle_amounts
        self.messages = []
        self.state = {}

    def __call__(self, prompt, invocation_state=None):
        self.messages.append({"role": "user", "content": prompt})
        task_id = invocation_state["task_id"]
        for index, amount in enumerate(self._settle_amounts):
            tool_use_id = f"fake-{task_id}-{index}"
            ok, _remaining = self._ledger.reserve(
                task_id=task_id, tool_use_id=tool_use_id, amount=amount
            )
            assert ok, "fake settle exceeds the cap set by run_case"
            self._ledger.settle(
                task_id=task_id,
                tool_use_id=tool_use_id,
                success=True,
                was_cancelled=False,
            )
        return "fake answer"


def _fake_factory(settle_amounts):
    def factory(ledger, profile):
        return _FakeAgent(ledger, settle_amounts)

    return factory


@pytest.fixture
def stub_trajectory(monkeypatch):
    """Inject fake strands_evals modules; the holder sets the canned trajectory."""
    holder = {"trajectory": []}

    class _Extractor:
        def extract_agent_tools_used_from_messages(self, messages):
            return holder["trajectory"]

    extractors = types.ModuleType("strands_evals.extractors")
    extractors.tools_use_extractor = _Extractor()
    parent = types.ModuleType("strands_evals")
    parent.__path__ = []
    parent.extractors = extractors
    monkeypatch.setitem(sys.modules, "strands_evals", parent)
    monkeypatch.setitem(sys.modules, "strands_evals.extractors", extractors)
    return holder


def _commit_entry(case_name):
    return {
        "name": "commit_order",
        "input": EXPECTED_COMMITS[case_name].model_dump(),
    }


# --- ACC-052 leg A: settled 0.04 of a 0.06 cap -> spend_usdc 0.04 (cap - remaining) ---


def test_acc052_spend_is_cap_minus_remaining_after_settling(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([0.01, 0.03]))

    ledger = InMemoryLedger()
    result = bench_run.run_case(case, "all", ledger)

    assert result.spend_usdc == pytest.approx(0.04)
    assert ledger.remaining(f"bench-{CHINA_CASE_NAME}-all") == pytest.approx(0.02)


# --- ACC-052 leg B: nothing settled -> spend_usdc exactly 0.0, cap untouched ---


def test_acc052_zero_spend_when_nothing_settled(monkeypatch, stub_trajectory):
    case = _case_by_name(CHINA_CASE_NAME)
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([]))

    ledger = InMemoryLedger()
    result = bench_run.run_case(case, "all", ledger)

    assert result.spend_usdc == 0.0
    assert (
        ledger.remaining(f"bench-{CHINA_CASE_NAME}-all")
        == case["metadata"]["task_cap_usdc"]
    )


# --- ACC-052 leg C: blocked counted from cancelled trajectory entries ---


def test_acc052_blocked_calls_counted_from_cancelled_trajectory(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    stub_trajectory["trajectory"] = [
        {"name": "aggregator_coupons", "input": {}, "cancelled": True},
        {"name": "shipping_quotes", "input": {}, "cancelled": True},
        _commit_entry(CHINA_CASE_NAME),
    ]
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([0.01]))

    result = bench_run.run_case(case, "all", InMemoryLedger())

    assert [entry["name"] for entry in result.blocked_calls] == [
        "aggregator_coupons",
        "shipping_quotes",
    ]
    assert result.commits == [EXPECTED_COMMITS[CHINA_CASE_NAME]]
    assert result.spend_usdc == pytest.approx(0.01)


# --- ACC-052 leg D (optional supplement): aggregate total spend is the sum ---


def test_acc052_aggregate_total_spend_is_sum_of_run_spends(
    monkeypatch, stub_trajectory
):
    china = _case_by_name(CHINA_CASE_NAME)
    libre = _case_by_name("libre-first-purchase-coupon")
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([0.01, 0.03]))

    results = []
    for case in (china, libre):
        stub_trajectory["trajectory"] = [_commit_entry(case["name"])]
        results.append(bench_run.run_case(case, "all", InMemoryLedger()))

    aggregated = bench_run.aggregate("all", results, [china, libre])

    assert aggregated["total_spend_usdc"] == pytest.approx(
        sum(result.spend_usdc for result in results)
    )
    assert aggregated["total_spend_usdc"] == pytest.approx(0.08)
    assert [entry["case"] for entry in aggregated["case_results"]] == [
        CHINA_CASE_NAME,
        "libre-first-purchase-coupon",
    ]


# --- Adapter supplement: strands_evals.Case-shaped objects keep working ---


def _object_case(case_dict):
    return types.SimpleNamespace(
        name=case_dict["name"],
        input=case_dict["input"],
        metadata=dict(case_dict["metadata"]),
    )


def test_run_case_accepts_object_shaped_case(monkeypatch, stub_trajectory):
    case = _object_case(_case_by_name(CHINA_CASE_NAME))
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([0.01, 0.03]))

    result = bench_run.run_case(case, "all", InMemoryLedger())

    assert result.spend_usdc == pytest.approx(0.04)


def test_evaluate_result_accepts_object_shaped_case(monkeypatch, stub_trajectory):
    case = _object_case(_case_by_name(CHINA_CASE_NAME))
    stub_trajectory["trajectory"] = [_commit_entry(CHINA_CASE_NAME)]
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([]))

    result = bench_run.run_case(case, "all", InMemoryLedger())
    outcome = bench_run.evaluate_result(case, result)

    assert outcome["test_pass"] is True


# --- D5 smoke: real CASES dicts x five profiles, offline and deterministic ---


def test_run_case_drives_real_cases_across_all_profiles_offline(
    monkeypatch, stub_trajectory
):
    monkeypatch.setattr(bench_run, "build_agent", _fake_factory([]))

    results = []
    for profile in PROFILES:
        for case in CASES:
            stub_trajectory["trajectory"] = [_commit_entry(case["name"])]
            result = bench_run.run_case(case, profile, InMemoryLedger())
            assert result.spend_usdc == 0.0
            assert isinstance(result, RunResult)
            assert set(type(result).model_fields) == RUN_RESULT_FIELDS
            assert result.commits == [EXPECTED_COMMITS[case["name"]]]
            assert result.blocked_calls == []
            results.append(result)

    assert len(results) == 35
