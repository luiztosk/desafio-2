"""ACC-052 run_case legs + runner smoke (Plan 26 D2/D5).

Drives the real ``run.run_case`` offline: a fake agent is monkeypatched
at ``run.build_agent`` (settling known amounts on the real ledger) and
the ``strands_evals`` trajectory extractor is stubbed via ``sys.modules``
with a canned trajectory — no live agent/model, no AWS, no seller.
The ``main()`` pin monkeypatches ``run_case`` and runs in a
``tmp_path`` working directory, so its ``results.json`` write stays
isolated from the repo tree.
"""

import asyncio
import json
import sys
import types

import pytest
import run as bench_run

from buyer_api import PaidTools
from buyer_api.paid import AggregatorCouponsInput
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
FREE_TOOL_NAMES = ["get_checkout_context", "commit_order", "clear_product_lock"]


def _agent_tool_names(tools):
    """Names of tools handed to Agent: wrappers via tool_name/spec, fakes via __name__."""
    names = []
    for tool in tools:
        name = getattr(tool, "tool_name", None) or getattr(tool, "__name__", None)
        if name is None and hasattr(tool, "tool_spec"):
            name = tool.tool_spec["name"]
        names.append(name)
    return names
PAID_TOOL_NAMES = [
    "aggregator_coupons",
    "store_applicable_coupons",
    "shipping_quotes",
]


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
    def factory(ledger, profile, paid_tools=None):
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


# --- Plan 29 live injection: real composition through run_case (ACC-005) ---
#
# The legs below bind the Plan 26 §4 missing leg: real
# ``buyer_api.build_agent`` reached through ``run_case``'s real composition
# (``_paid_tools`` -> ``paid_tools`` kwarg), captured at the ``strands.Agent``
# seam. No leg invokes a real agent/model; the counting Agent is callable
# with ``.messages``/``.state`` (the surface ``run_case`` reads) and settles
# nothing, so spend stays 0.0.


class _SentinelExecutor:
    """Records every execute call; returns a tool-tagged sentinel dict."""

    def __init__(self):
        self.calls = []

    def execute(self, tool_name, task_id, tool_use_id, request):
        self.calls.append((tool_name, task_id, tool_use_id, request))
        return {"sentinel": tool_name}


def _capturing_factory(captured):
    def factory(ledger, profile, paid_tools=None):
        captured["ledger"] = ledger
        captured["profile"] = profile
        captured["paid_tools"] = paid_tools
        return _FakeAgent(ledger, [])

    return factory


def _install_counting_agent(monkeypatch):
    """Patch strands.Agent with a fake recording every construction."""
    import strands

    constructed = []

    class _CountingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)
            self.kwargs = kwargs
            self.messages = []
            self.state = {}

        def __call__(self, prompt, invocation_state=None):
            self.messages.append({"role": "user", "content": prompt})
            return "fake answer"

    monkeypatch.setattr(strands, "Agent", _CountingAgent)
    return constructed


def _capture_inventory(monkeypatch):
    """Wrap the real ``_paid_tools`` factory, recording each inventory built."""
    captured = {}
    real_factory = bench_run._paid_tools

    def spy(ledger, executor=None):
        inventory = real_factory(ledger, executor)
        captured["inventory"] = inventory
        captured["executor"] = executor
        return inventory

    monkeypatch.setattr(bench_run, "_paid_tools", spy)
    return captured


def _stubbed_commit(stub_trajectory, case_name):
    stub_trajectory["trajectory"] = [_commit_entry(case_name)]


def test_paid_tools_default_inventory_unit():
    inventory = bench_run._paid_tools(InMemoryLedger())

    assert [tool.__name__ for tool in inventory] == PAID_TOOL_NAMES
    assert len({id(tool.__self__) for tool in inventory}) == 1
    assert isinstance(inventory[0].__self__, PaidTools)
    assert isinstance(inventory[0].__self__.executor, bench_run._OfflinePaidExecutor)


def test_offline_paid_executor_returns_empty_dict_stateless():
    executor = bench_run._OfflinePaidExecutor()

    assert executor.execute("aggregator_coupons", "task-1", "use-1", object()) == {}
    assert executor.execute("shipping_quotes", "task-2", "use-2", None) == {}
    assert vars(executor) == {}


def test_paid_tools_injected_executor_is_used_by_bound_tools():
    sentinel = _SentinelExecutor()
    inventory = bench_run._paid_tools(InMemoryLedger(), sentinel)

    assert all(tool.__self__.executor is sentinel for tool in inventory)

    result = inventory[0]("task-1", "use-1", AggregatorCouponsInput())
    assert result == {"sentinel": "aggregator_coupons"}
    assert len(sentinel.calls) == 1
    tool_name, task_id, tool_use_id, request = sentinel.calls[0]
    assert (tool_name, task_id, tool_use_id) == (
        "aggregator_coupons",
        "task-1",
        "use-1",
    )
    assert request.path == "/agregador/cupons"


def test_run_case_capture_all_with_default_inventory(monkeypatch, stub_trajectory):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    captured = {}
    monkeypatch.setattr(bench_run, "build_agent", _capturing_factory(captured))

    ledger = InMemoryLedger()
    result = bench_run.run_case(case, "all", ledger)

    assert captured["ledger"] is ledger
    assert captured["profile"] == "all"
    assert [tool.__name__ for tool in captured["paid_tools"]] == PAID_TOOL_NAMES
    assert len({id(tool.__self__) for tool in captured["paid_tools"]}) == 1
    assert isinstance(result, RunResult)
    assert result.spend_usdc == 0.0
    assert result.commits == [EXPECTED_COMMITS[CHINA_CASE_NAME]]


def test_run_case_real_build_agent_all_constructs_offline(monkeypatch, stub_trajectory):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    captured = _capture_inventory(monkeypatch)

    result = bench_run.run_case(case, "all", InMemoryLedger())

    assert len(constructed) == 1
    inventory = captured["inventory"]
    assert [tool.__name__ for tool in inventory] == PAID_TOOL_NAMES
    tools = constructed[0]["tools"]
    assert _agent_tool_names(tools) == [*FREE_TOOL_NAMES, *PAID_TOOL_NAMES]
    assert all(tool is not expected for tool, expected in zip(tools[3:], inventory))
    assert [t.tool_spec["name"] for t in tools[3:]] == PAID_TOOL_NAMES
    assert not any(isinstance(tool, str) for tool in tools)
    assert result.spend_usdc == 0.0
    assert result.commits == [EXPECTED_COMMITS[CHINA_CASE_NAME]]


def test_run_case_real_build_agent_plus_profiles_singleton_identities(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    captured = _capture_inventory(monkeypatch)
    singletons = {
        "plus_aggregator": "aggregator_coupons",
        "plus_applicable": "store_applicable_coupons",
        "plus_shipping": "shipping_quotes",
    }

    for profile, paid_name in singletons.items():
        constructed.clear()
        result = bench_run.run_case(case, profile, InMemoryLedger())

        assert len(constructed) == 1
        inventory = captured["inventory"]
        # The inventory still carries all three; the profile selects one.
        assert [tool.__name__ for tool in inventory] == PAID_TOOL_NAMES
        expected = inventory[PAID_TOOL_NAMES.index(paid_name)]
        tools = constructed[0]["tools"]
        assert _agent_tool_names(tools) == [*FREE_TOOL_NAMES, paid_name]
        assert tools[-1] is not expected
        assert tools[-1].tool_spec["name"] == paid_name
        assert not any(isinstance(tool, str) for tool in tools)
        assert result.spend_usdc == 0.0


def test_run_case_real_build_agent_public_only_trio_only_default(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    captured = _capture_inventory(monkeypatch)

    result = bench_run.run_case(case, "public_only", InMemoryLedger())

    assert len(constructed) == 1
    assert [tool.__name__ for tool in captured["inventory"]] == PAID_TOOL_NAMES
    assert _agent_tool_names(constructed[0]["tools"]) == FREE_TOOL_NAMES
    assert result.spend_usdc == 0.0
    assert result.commits == [EXPECTED_COMMITS[CHINA_CASE_NAME]]


def test_run_case_explicit_empty_inventory_public_only_trio_only(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    captured = _capture_inventory(monkeypatch)

    result = bench_run.run_case(case, "public_only", InMemoryLedger(), paid_tools=[])

    # Explicit [] is honored verbatim: no default inventory is built.
    assert "inventory" not in captured
    assert len(constructed) == 1
    assert _agent_tool_names(constructed[0]["tools"]) == FREE_TOOL_NAMES
    assert result.spend_usdc == 0.0


def test_run_case_explicit_empty_inventory_all_raises_before_construction(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)

    with pytest.raises(ValueError) as excinfo:
        bench_run.run_case(case, "all", InMemoryLedger(), paid_tools=[])

    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'all': "
        "aggregator_coupons, store_applicable_coupons, shipping_quotes"
    )
    assert constructed == []


def test_run_case_explicit_one_tool_inventory_all_lists_other_two(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    one_tool = bench_run._paid_tools(InMemoryLedger())[:1]

    with pytest.raises(ValueError) as excinfo:
        bench_run.run_case(case, "all", InMemoryLedger(), paid_tools=one_tool)

    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'all': "
        "store_applicable_coupons, shipping_quotes"
    )
    assert constructed == []


def test_run_case_injected_executor_reaches_captured_inventory(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    sentinel = _SentinelExecutor()
    captured = {}
    monkeypatch.setattr(bench_run, "build_agent", _capturing_factory(captured))

    result = bench_run.run_case(case, "all", InMemoryLedger(), executor=sentinel)

    assert captured["profile"] == "all"
    assert all(tool.__self__.executor is sentinel for tool in captured["paid_tools"])
    # The capturing fake never invokes tools, so the executor is not called.
    assert sentinel.calls == []
    assert result.spend_usdc == 0.0


def test_run_case_explicit_paid_tools_precedence_in_profile_order(
    monkeypatch, stub_trajectory
):
    case = _case_by_name(CHINA_CASE_NAME)
    _stubbed_commit(stub_trajectory, CHINA_CASE_NAME)
    constructed = _install_counting_agent(monkeypatch)
    captured = _capture_inventory(monkeypatch)
    sentinel = _SentinelExecutor()

    def aggregator_coupons():
        return {}

    def store_applicable_coupons():
        return {}

    def shipping_quotes():
        return {}

    # Reversed inventory order: resolution follows the profile, not input order.
    result = bench_run.run_case(
        case,
        "all",
        InMemoryLedger(),
        paid_tools=[shipping_quotes, store_applicable_coupons, aggregator_coupons],
        executor=sentinel,
    )

    assert "inventory" not in captured
    assert sentinel.calls == []
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _agent_tool_names(tools[:3]) == FREE_TOOL_NAMES
    assert tools[3] is aggregator_coupons
    assert tools[4] is store_applicable_coupons
    assert tools[5] is shipping_quotes
    assert result.spend_usdc == 0.0


def test_run_case_missing_build_agent_raises_before_inventory(monkeypatch):
    case = _case_by_name(CHINA_CASE_NAME)
    monkeypatch.setattr(bench_run, "build_agent", None)
    monkeypatch.setattr(bench_run, "PaidTools", None)

    with pytest.raises(RuntimeError, match="buyer_api.build_agent not importable"):
        bench_run.run_case(case, "all", InMemoryLedger())


# --- Plan 46 behavior pins: aggregate edge branches + main() end-to-end ---
#
# These pin the current, pre-refactor behavior of ``aggregate``'s edge
# branches and of ``main()`` (print formats, ordering, cwd-relative
# ``benchmarks/results.json`` path, JSON shape) so the extraction can
# be verified behavior-preserving. Results are built directly as
# ``RunResult`` values with a valid ``invocation_state`` derived from
# the case metadata, mirroring what ``run_case`` produces.


def _canned_result(
    case,
    *,
    commits,
    trajectory,
    spend_usdc=0.0,
    blocked_calls=None,
    invocation_state=None,
):
    if invocation_state is None:
        metadata = case["metadata"]
        invocation_state = {
            "user_id": f"bench-{case['name']}",
            "task_id": f"bench-{case['name']}-all",
            "user_postal_code": metadata["postal_code"],
            "shipping_method": metadata["shipping_method"],
            "customer_profile": metadata["customer_profile"],
            "usage_limits": {"remaining_credits": 1_000},
        }
    return RunResult(
        output="canned output",
        trajectory=trajectory,
        invocation_state=invocation_state,
        agent_state={},
        commits=commits,
        spend_usdc=spend_usdc,
        blocked_calls=[] if blocked_calls is None else blocked_calls,
    )


class _ExpectedCommitsWithFallback(dict):
    """EXPECTED_COMMITS view for a case name absent from the real mapping.

    ``aggregate`` looks up ``.get(name)`` with no default and must
    receive ``None`` for the absent name (expected price excluded),
    while ``evaluate_result`` looks up ``.get(name, {})`` and calls
    ``model_dump()`` on the result — returning the fallback commit
    for that call shape keeps the real evaluator path working.
    """

    def __init__(self, fallback):
        super().__init__(EXPECTED_COMMITS)
        self._fallback = fallback

    def get(self, key, default=None):
        if key in self:
            return super().get(key)
        return self._fallback if default is not None else None


def test_aggregate_skips_empty_commits_for_prices_but_counts_result():
    # The middle result has commits=[] and a malformed invocation_state
    # ({}): the price loop must skip it without building
    # InvocationState, while evaluate_result still counts it (empty
    # trajectory -> fail) in pass_rate and case_results. Totals still
    # sum spend/blocked over every result, skipped or not.
    china = _case_by_name(CHINA_CASE_NAME)
    libre = _case_by_name("libre-first-purchase-coupon")
    mara = _case_by_name("mara-stores-free-over-150")
    results = [
        _canned_result(
            china,
            commits=[EXPECTED_COMMITS[CHINA_CASE_NAME]],
            trajectory=[_commit_entry(CHINA_CASE_NAME)],
            spend_usdc=0.04,
        ),
        _canned_result(
            libre,
            commits=[],
            trajectory=[],
            spend_usdc=0.02,
            blocked_calls=[
                {"name": "aggregator_coupons", "input": {}, "cancelled": True}
            ],
            invocation_state={},
        ),
        _canned_result(
            mara,
            commits=[EXPECTED_COMMITS["mara-stores-free-over-150"]],
            trajectory=[_commit_entry("mara-stores-free-over-150")],
            spend_usdc=0.01,
        ),
    ]

    aggregated = bench_run.aggregate("all", results, [china, libre, mara])

    assert aggregated == {
        "profile": "all",
        "pass_rate": 0.6666666666666666,
        "avg_final_price": 198.41,
        "avg_expected_price": 198.41,
        "total_spend_usdc": 0.07,
        "blocked_call_count": 1,
        "case_results": [
            {
                "case": CHINA_CASE_NAME,
                "test_pass": True,
                "score": 1.0,
                "reason": "Final price matches.",
            },
            {
                "case": "libre-first-purchase-coupon",
                "test_pass": False,
                "score": 0.0,
                "reason": "Agent never called commit_order.",
            },
            {
                "case": "mara-stores-free-over-150",
                "test_pass": True,
                "score": 1.0,
                "reason": "Final price matches.",
            },
        ],
    }


def test_aggregate_excludes_expected_price_for_absent_case(monkeypatch):
    # The synthetic case is committed (its actual price counts) but
    # absent from EXPECTED_COMMITS, so avg_expected_price averages
    # only over the remaining case.
    china = _case_by_name(CHINA_CASE_NAME)
    libre = _case_by_name("libre-first-purchase-coupon")
    fallback = EXPECTED_COMMITS["libre-first-purchase-coupon"]
    synthetic = {**libre, "name": "synthetic-absent-case"}
    results = [
        _canned_result(
            china,
            commits=[EXPECTED_COMMITS[CHINA_CASE_NAME]],
            trajectory=[_commit_entry(CHINA_CASE_NAME)],
            spend_usdc=0.04,
        ),
        _canned_result(
            synthetic,
            commits=[fallback],
            trajectory=[
                {"name": "commit_order", "input": fallback.model_dump()}
            ],
            spend_usdc=0.01,
            blocked_calls=[
                {"name": "shipping_quotes", "input": {}, "cancelled": True}
            ],
        ),
    ]
    monkeypatch.setattr(
        bench_run,
        "EXPECTED_COMMITS",
        _ExpectedCommitsWithFallback(fallback),
    )

    aggregated = bench_run.aggregate("all", results, [china, synthetic])

    assert aggregated == {
        "profile": "all",
        "pass_rate": 1.0,
        "avg_final_price": 176.175,
        "avg_expected_price": 180.29,
        "total_spend_usdc": 0.05,
        "blocked_call_count": 1,
        "case_results": [
            {
                "case": CHINA_CASE_NAME,
                "test_pass": True,
                "score": 1.0,
                "reason": "Final price matches.",
            },
            {
                "case": "synthetic-absent-case",
                "test_pass": True,
                "score": 1.0,
                "reason": "Final price matches.",
            },
        ],
    }


def test_aggregate_empty_cases_and_results_are_zeroed():
    assert bench_run.aggregate("all", [], []) == {
        "profile": "all",
        "pass_rate": 0.0,
        "avg_final_price": 0.0,
        "avg_expected_price": 0.0,
        "total_spend_usdc": 0,
        "blocked_call_count": 0,
        "case_results": [],
    }


def _main_pin_expected():
    expected_row = {
        "profile": "all",
        "pass_rate": 1.0,
        "avg_final_price": 180.29,
        "avg_expected_price": 180.29,
        "total_spend_usdc": 0.04,
        "blocked_call_count": 1,
        "case_results": [
            {
                "case": CHINA_CASE_NAME,
                "test_pass": True,
                "score": 1.0,
                "reason": "Final price matches.",
            }
        ],
    }
    expected_out = (
        f"{'profile':22s} {'pass_rate':>10s} "
        f"{'avg_final_price':>18s} {'avg_expected':>16s} "
        f"{'spend_usdc':>12s} {'blocked':>8s}\n"
        f"{'all':22s} {1.0:>10.0%} {180.29:>18.2f} "
        f"{180.29:>16.2f} {0.04:>12.3f} {1:>8d}\n"
        "\nWrote benchmarks/results.json\n"
    )
    return expected_row, expected_out


def test_main_end_to_end_pin_in_tmp_path(monkeypatch, tmp_path, capsys):
    case = _case_by_name(CHINA_CASE_NAME)
    canned = _canned_result(
        case,
        commits=[EXPECTED_COMMITS[CHINA_CASE_NAME]],
        trajectory=[_commit_entry(CHINA_CASE_NAME)],
        spend_usdc=0.04,
        blocked_calls=[
            {"name": "shipping_quotes", "input": {}, "cancelled": True}
        ],
    )
    calls = []

    def fake_run_case(case_arg, profile, ledger, *, paid_tools=None, executor=None):
        calls.append((case_arg, profile, ledger, paid_tools, executor))
        return canned

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bench_run, "PROFILES", ["all"])
    monkeypatch.setattr(bench_run, "CASES", [case])
    monkeypatch.setattr(bench_run, "run_case", fake_run_case)

    asyncio.run(bench_run.main())

    assert len(calls) == 1
    called_case, called_profile, called_ledger, called_paid, called_exec = calls[
        0
    ]
    assert (
        called_case,
        called_profile,
        isinstance(called_ledger, InMemoryLedger),
        called_paid is None,
        called_exec is None,
    ) == (case, "all", True, True, True)

    expected_row, expected_out = _main_pin_expected()
    assert capsys.readouterr().out == expected_out

    results_path = tmp_path / "benchmarks" / "results.json"
    raw = results_path.read_text(encoding="utf-8")
    assert (json.loads(raw), raw) == (
        [expected_row],
        json.dumps([expected_row], indent=2),
    )


# --- Plan 46 pin 3: helper-level pins for the extracted main/aggregate helpers ---


def test_write_results_byte_exact_at_tmp_path(tmp_path, monkeypatch):
    rows = [
        {"profile": "all", "pass_rate": 1.0},
        {"profile": "public_only", "pass_rate": 0.5},
    ]
    nested = tmp_path / "nested" / "r.json"
    bench_run._write_results(rows, path=str(nested))
    assert nested.read_text(encoding="utf-8") == json.dumps(rows, indent=2)

    monkeypatch.chdir(tmp_path)
    bench_run._write_results(rows, path="bare.json")
    assert (tmp_path / "bare.json").read_text(encoding="utf-8") == json.dumps(
        rows, indent=2
    )


def test_print_summary_exact_stdout_two_rows(capsys):
    rows = [
        {
            "profile": "public_only",
            "pass_rate": 0.5,
            "avg_final_price": 100.0,
            "avg_expected_price": 110.5,
            "total_spend_usdc": 0.125,
            "blocked_call_count": 2,
        },
        {
            "profile": "all",
            "pass_rate": 0.0,
            "avg_final_price": 0.0,
            "avg_expected_price": 0.0,
            "total_spend_usdc": 0.0,
            "blocked_call_count": 0,
        },
    ]

    bench_run._print_summary(rows)

    assert capsys.readouterr().out == (
        "profile                 pass_rate    avg_final_price"
        "     avg_expected   spend_usdc  blocked\n"
        "public_only                   50%             100.00"
        "           110.50        0.125        2\n"
        "all                            0%               0.00"
        "             0.00        0.000        0\n"
    )


def _seen_snapshot(seen, paid_sentinel, executor_sentinel):
    return (
        [
            (seen[0][0], seen[0][1]),
            (seen[1][0], seen[1][1]),
            (seen[2][0], seen[2][1]),
            (seen[3][0], seen[3][1]),
        ],
        [seen[0][2], seen[1][2], seen[2][2], seen[3][2]],
        [id(seen[0][3]), id(seen[1][3]), id(seen[2][3]), id(seen[3][3])],
        [
            isinstance(seen[0][3], InMemoryLedger),
            isinstance(seen[1][3], InMemoryLedger),
            isinstance(seen[2][3], InMemoryLedger),
            isinstance(seen[3][3], InMemoryLedger),
        ],
        [
            seen[0][3].remaining(seen[0][2]),
            seen[1][3].remaining(seen[1][2]),
            seen[2][3].remaining(seen[2][2]),
            seen[3][3].remaining(seen[3][2]),
        ],
        [
            seen[0][4] is paid_sentinel,
            seen[1][4] is paid_sentinel,
            seen[2][4] is paid_sentinel,
            seen[3][4] is paid_sentinel,
        ],
        [
            seen[0][5] is executor_sentinel,
            seen[1][5] is executor_sentinel,
            seen[2][5] is executor_sentinel,
            seen[3][5] is executor_sentinel,
        ],
    )


def test_collect_rows_fresh_ledger_per_case_and_kwargs_passthrough(monkeypatch):
    china = _case_by_name(CHINA_CASE_NAME)
    libre = _case_by_name("libre-first-purchase-coupon")
    seen = []

    def fake(case, profile, ledger, *, paid_tools=None, executor=None):
        task_id = f"bench-{case['name']}-{profile}"
        ledger.set_cap(task_id, 1.0)
        seen.append((case["name"], profile, task_id, ledger, paid_tools, executor))
        return _canned_result(
            case,
            commits=[EXPECTED_COMMITS[case["name"]]],
            trajectory=[_commit_entry(case["name"])],
        )

    monkeypatch.setattr(bench_run, "PROFILES", ["all", "public_only"])
    monkeypatch.setattr(bench_run, "CASES", [china, libre])
    monkeypatch.setattr(bench_run, "run_case", fake)
    paid_sentinel = object()
    executor_sentinel = object()

    rows = asyncio.run(
        bench_run._collect_rows(
            paid_tools=paid_sentinel, executor=executor_sentinel
        )
    )

    rows_snapshot = (
        (rows[0]["profile"], rows[1]["profile"]),
        (rows[0]["pass_rate"], rows[1]["pass_rate"]),
        [
            rows[0]["case_results"][0]["case"],
            rows[0]["case_results"][1]["case"],
            rows[1]["case_results"][0]["case"],
            rows[1]["case_results"][1]["case"],
        ],
    )
    assert rows_snapshot == (
        ("all", "public_only"),
        (1.0, 1.0),
        [
            CHINA_CASE_NAME,
            "libre-first-purchase-coupon",
            CHINA_CASE_NAME,
            "libre-first-purchase-coupon",
        ],
    )
    snapshot = _seen_snapshot(seen, paid_sentinel, executor_sentinel)
    assert snapshot[:2] == (
        [
            (CHINA_CASE_NAME, "all"),
            ("libre-first-purchase-coupon", "all"),
            (CHINA_CASE_NAME, "public_only"),
            ("libre-first-purchase-coupon", "public_only"),
        ],
        [
            f"bench-{CHINA_CASE_NAME}-all",
            "bench-libre-first-purchase-coupon-all",
            f"bench-{CHINA_CASE_NAME}-public_only",
            "bench-libre-first-purchase-coupon-public_only",
        ],
    )
    assert snapshot[3:] == (
        [True, True, True, True],
        [1.0, 1.0, 1.0, 1.0],
        [True, True, True, True],
        [True, True, True, True],
    )
    assert len(set(snapshot[1])) == 4
    assert len(set(snapshot[2])) == 4
