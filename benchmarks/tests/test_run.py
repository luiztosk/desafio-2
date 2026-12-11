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

from buyer_api import PaidTools
from buyer_api.paid import AggregatorCouponsInput
from buyer_api.tools import clear_product_lock, commit_order, get_checkout_context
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
FREE_TRIO = [get_checkout_context, commit_order, clear_product_lock]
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
    assert tools == [*FREE_TRIO, *inventory]
    assert all(tool is expected for tool, expected in zip(tools[3:], inventory))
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
        assert tools == [*FREE_TRIO, expected]
        assert tools[-1] is expected
        assert tools[-1].__name__ == paid_name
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
    assert constructed[0]["tools"] == FREE_TRIO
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
    assert constructed[0]["tools"] == FREE_TRIO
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
    assert tools == [
        *FREE_TRIO,
        aggregator_coupons,
        store_applicable_coupons,
        shipping_quotes,
    ]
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
