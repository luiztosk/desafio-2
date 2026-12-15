"""Ranking-totals verification tests (exact + shipping join).

Covers the comparison payload built by the trajectory collector from
done-only ``store_applicable_coupons`` exact subtotals and standard
``shipping_quotes`` costs, its snapshot through the turn runner, the
``_finalize_turn`` attach semantics, and its trace-store round-trip.
Fake-only, mirroring test_tool_trajectory.py: no strands Agent, AWS,
LLM, or network is involved.
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from buyer_api.main import _finalize_turn
from buyer_api.stores import AccountSettings
from buyer_api.tool_trajectory import ToolTrajectoryCollector, build_comparison
from buyer_api.traces import DynamoTraceStore, InMemoryTraceStore
from buyer_api.turn_runner import StrandsTurnRunner, TurnOutcome, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger

SEQ11_COMPARISON = {
    "stores": [
        {"store": "mara_stores", "total": 145.04},
        {"store": "china_store", "total": 167.55},
        {"store": "libre_store", "total": 173.68},
    ],
    "best_store": "mara_stores",
    "best_total": 145.04,
    "winner_mismatch": True,
}


def drive(collector, tool, *, tool_use_id=None, tool_input=None, cancelled=False,
          exception=None, duration=1.0, result=None):
    collector.before_tool_call(
        tool, tool_use_id, tool_input, cancelled=cancelled
    )
    collector.after_tool_call(
        tool, tool_use_id, exception=exception, duration=duration, result=result
    )
    return collector.entries()[-1]


def drive_exact(collector, store, subtotal, **kwargs):
    return drive(
        collector, "store_applicable_coupons",
        tool_input={"store": store},
        result={"subtotal_after_discount": subtotal}, **kwargs,
    )


def drive_shipping(collector, store, standard, *, express=None, payload_store=True,
                   **kwargs):
    options = []
    if express is not None:
        options.append({"method": "express", "cost": express})
    if standard is not None:
        options.append({"method": "standard", "cost": standard})
    result = {"options": options}
    if payload_store:
        result = {"store": store, **result}
    return drive(
        collector, "shipping_quotes",
        tool_input={"store": store}, result=result, **kwargs,
    )


def drive_seq11(collector, committed="libre_store"):
    drive_exact(collector, "china_store", 157.20)
    drive_shipping(collector, "china_store", 10.35, express=99.99)
    drive_exact(collector, "libre_store", 158.13)
    drive_shipping(collector, "libre_store", 15.55, express=0.01)
    drive_exact(collector, "mara_stores", 125.04)
    drive_shipping(collector, "mara_stores", 20.00, express=1.00)
    return collector.comparison(committed)


# ---------------------------------------------------------------------------
# Collector join: exact + standard shipping -> totals, best, ordering
# ---------------------------------------------------------------------------
def test_collector_joins_exact_and_standard_shipping_totals():
    collector = ToolTrajectoryCollector()
    comparison = drive_seq11(collector)
    assert comparison == SEQ11_COMPARISON
    assert list(comparison) == [
        "stores", "best_store", "best_total", "winner_mismatch",
    ]
    assert [list(entry) for entry in comparison["stores"]] == [
        ["store", "total"],
    ] * 3


def test_collector_shipping_store_falls_back_to_params():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_exact(collector, "libre_store", 100.0)
    drive_shipping(collector, "china_store", 10.0, payload_store=False)
    drive_shipping(collector, "libre_store", 5.0, payload_store=False)
    assert collector.comparison() == {
        "stores": [
            {"store": "libre_store", "total": 105.0},
            {"store": "china_store", "total": 110.0},
        ],
        "best_store": "libre_store",
        "best_total": 105.0,
        "winner_mismatch": False,
    }


def test_collector_shipping_payload_store_wins_over_params():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_exact(collector, "_payload_store", 100.0)
    drive_shipping(collector, "china_store", 10.0, payload_store=False)
    # Params say china_store, payload says _payload_store: captured there.
    drive(
        collector, "shipping_quotes", tool_input={"store": "china_store"},
        result={
            "store": "_payload_store",
            "options": [{"method": "standard", "cost": 5.0}],
        },
    )
    assert collector.comparison() == {
        "stores": [
            {"store": "_payload_store", "total": 105.0},
            {"store": "china_store", "total": 110.0},
        ],
        "best_store": "_payload_store",
        "best_total": 105.0,
        "winner_mismatch": False,
    }


def test_express_only_shipping_is_not_captured():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_exact(collector, "libre_store", 100.0)
    drive_shipping(collector, "china_store", 10.0)
    drive_shipping(collector, "libre_store", None, express=0.01)
    assert collector.comparison() is None


def test_fewer_than_two_joined_stores_is_none():
    collector = ToolTrajectoryCollector()
    assert collector.comparison() is None
    drive_exact(collector, "china_store", 100.0)
    drive_shipping(collector, "china_store", 10.0)
    assert collector.comparison("china_store") is None
    assert build_comparison({}, {}) is None
    assert build_comparison({"a_store": 1.0}, {"a_store": 2.0}) is None
    assert build_comparison(None, {"a_store": 2.0}) is None
    assert build_comparison({"a_store": 1.0}, None) is None


def test_only_exact_or_only_shipping_store_is_excluded():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_exact(collector, "libre_store", 100.0)
    drive_exact(collector, "exact_only", 1.0)
    drive_shipping(collector, "china_store", 10.0)
    drive_shipping(collector, "libre_store", 20.0)
    drive_shipping(collector, "shipping_only", 1.0)
    comparison = collector.comparison()
    assert comparison["stores"] == [
        {"store": "china_store", "total": 110.0},
        {"store": "libre_store", "total": 120.0},
    ]
    assert comparison["best_store"] == "china_store"


def test_equal_totals_order_by_store_name():
    comparison = build_comparison(
        {"b_store": 100.0, "a_store": 100.0},
        {"b_store": 10.0, "a_store": 10.0},
    )
    assert comparison["stores"] == [
        {"store": "a_store", "total": 110.0},
        {"store": "b_store", "total": 110.0},
    ]
    assert comparison["best_store"] == "a_store"
    assert comparison["best_total"] == 110.0


@pytest.mark.parametrize(
    "committed,expected",
    [
        ("mara_stores", False),
        ("libre_store", True),
        ("china_store", True),
        (None, False),
        ("", False),
        (42, False),
        (True, False),
    ],
)
def test_winner_mismatch_committed_variants(committed, expected):
    comparison = build_comparison(
        {"mara_stores": 125.04, "libre_store": 158.13},
        {"mara_stores": 20.0, "libre_store": 15.55},
        committed,
    )
    assert comparison["best_store"] == "mara_stores"
    assert comparison["winner_mismatch"] is expected


def test_collector_comparison_no_commit_is_not_mismatch():
    collector = ToolTrajectoryCollector()
    assert drive_seq11(collector, committed=None)["winner_mismatch"] is False


# ---------------------------------------------------------------------------
# Capture discipline: done-only, strands unwrap, truncation, numeric guard
# ---------------------------------------------------------------------------
def test_blocked_cancelled_and_exception_capture_nothing():
    cases = [
        {"cancelled": True},
        {"exception": RuntimeError("boom")},
        {"duration": None},
    ]
    for bad_kwargs in cases:
        collector = ToolTrajectoryCollector()
        drive_exact(collector, "china_store", 100.0)
        drive_shipping(collector, "china_store", 10.0)
        drive_exact(collector, "libre_store", 100.0, **bad_kwargs)
        drive_shipping(collector, "libre_store", 5.0)
        assert collector.comparison() is None, bad_kwargs

        collector = ToolTrajectoryCollector()
        drive_exact(collector, "china_store", 100.0)
        drive_shipping(collector, "china_store", 10.0)
        drive_exact(collector, "libre_store", 100.0)
        drive_shipping(collector, "libre_store", 5.0, **bad_kwargs)
        assert collector.comparison() is None, bad_kwargs


def test_strands_content_json_unwrap_for_exact_and_shipping():
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "china_store"},
        result={"content": [{"json": {"subtotal_after_discount": 100.0}}]},
    )
    drive(
        collector, "shipping_quotes", tool_input={"store": "china_store"},
        result={"content": [
            {"text": "ignore-me"},
            {"json": {
                "store": "china_store",
                "options": [{"method": "standard", "cost": 10.0}],
            }},
        ]},
    )
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "libre_store"},
        result={"content": [{"json": {"subtotal_after_discount": 100.0}}]},
    )
    drive(
        collector, "shipping_quotes", tool_input={"store": "libre_store"},
        result={"content": [{"json": {
            "store": "libre_store",
            "options": [{"method": "standard", "cost": 20.0}],
        }}]},
    )
    comparison = collector.comparison()
    assert comparison["stores"] == [
        {"store": "china_store", "total": 110.0},
        {"store": "libre_store", "total": 120.0},
    ]


def test_truncation_of_entry_result_does_not_affect_comparison():
    collector = ToolTrajectoryCollector()
    entry = drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "china_store"},
        result={"pad": "x" * 600, "subtotal_after_discount": 90.0},
    )
    assert len(entry["result"]) == 500
    assert "90.0" not in entry["result"]
    drive_shipping(collector, "china_store", 10.0)
    drive_exact(collector, "libre_store", 100.0)
    entry = drive(
        collector, "shipping_quotes", tool_input={"store": "libre_store"},
        result={
            "pad": "y" * 600, "store": "libre_store",
            "options": [{"method": "standard", "cost": 20.0}],
        },
    )
    assert len(entry["result"]) == 500
    assert collector.comparison() == {
        "stores": [
            {"store": "china_store", "total": 100.0},
            {"store": "libre_store", "total": 120.0},
        ],
        "best_store": "china_store",
        "best_total": 100.0,
        "winner_mismatch": False,
    }


@pytest.mark.parametrize("bad_exact", [True, False, "90.0", None, [90.0]])
def test_bool_and_non_numeric_exact_ignored(bad_exact):
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_shipping(collector, "china_store", 10.0)
    drive_exact(collector, "libre_store", bad_exact)
    drive_shipping(collector, "libre_store", 5.0)
    assert collector.comparison() is None


@pytest.mark.parametrize("bad_cost", [True, False, "5.0", None, [5.0]])
def test_bool_and_non_numeric_shipping_cost_ignored(bad_cost):
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "china_store", 100.0)
    drive_shipping(collector, "china_store", 10.0)
    drive_exact(collector, "libre_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "libre_store"},
        result={
            "store": "libre_store",
            "options": [{"method": "standard", "cost": bad_cost}],
        },
    )
    assert collector.comparison() is None


def test_build_comparison_rejects_bool_and_non_numeric_directly():
    assert build_comparison(
        {"a_store": True, "b_store": 100.0},
        {"a_store": 1.0, "b_store": 1.0},
    ) is None
    assert build_comparison(
        {"a_store": 100.0, "b_store": 100.0},
        {"a_store": "10", "b_store": 1.0},
    ) is None


# ---------------------------------------------------------------------------
# Turn runner: outcome.comparison snapshot through a fake collector seam
# ---------------------------------------------------------------------------
class FakeResult:
    def __str__(self):
        return "assistant reply"


class FakeFactoryAgent:
    def __init__(self, on_call=None):
        self.on_call = on_call
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.on_call is not None:
            self.on_call()
        return FakeResult()


def make_turn_request(**overrides):
    fields = {
        "message": "buy a phone",
        "task_id": "task-1",
        "session_id": "session-1",
        "user_id": "user-1",
        "invocation_state": {"user_id": "user-1", "task_id": "task-1"},
        "ledger": InMemoryLedger(),
        "agent_state": {
            "product_id": None, "locked_store": None, "coupon_code": None,
        },
        "settings_snapshot": AccountSettings(
            postal_code=None, shipping_method="standard",
            customer_profile={}, per_turn_spending_usdc=0.05,
        ),
    }
    fields.update(overrides)
    return TurnRequest(**fields)


def make_runner(agent):
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return agent

    return StrandsTurnRunner(agent_factory=factory), calls


class FakeComparisonCollector:
    def __init__(self, result):
        self._result = result
        self.seen = []

    def entries(self):
        return []

    def comparison(self, committed_store=None):
        self.seen.append(committed_store)
        return self._result


def test_runner_outcome_comparison_from_fake_collector_with_commit():
    sentinel = {"stores": [], "best_store": "mara_stores",
                "best_total": 145.04, "winner_mismatch": True}
    collector = FakeComparisonCollector(sentinel)
    runner, calls = make_runner(FakeFactoryAgent())
    outcome = runner.run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": "libre_store",
            "coupon_code": None,
        },
    ))
    assert calls[0]["tool_trajectory"] is collector
    assert collector.seen == ["libre_store"]
    assert outcome.comparison is sentinel


def test_runner_outcome_comparison_no_commit_passes_none():
    collector = FakeComparisonCollector({"best_store": "mara_stores"})
    runner, _calls = make_runner(FakeFactoryAgent())
    outcome = runner.run(make_turn_request(tool_trajectory=collector))
    assert collector.seen == [None]
    assert outcome.comparison == {"best_store": "mara_stores"}


def test_runner_comparison_missing_seam_is_none():
    runner, _calls = make_runner(FakeFactoryAgent())
    outcome = runner.run(make_turn_request(
        tool_trajectory=SimpleNamespace(entries=list),
    ))
    assert outcome.comparison is None
    assert outcome.tool_calls == []

    outcome = runner.run(make_turn_request())
    assert outcome.comparison is None


def test_runner_comparison_raising_or_non_dict_seam_is_none():
    class RaisingCollector:
        def entries(self):
            return []

        def comparison(self, committed_store=None):
            raise RuntimeError("boom")

    runner, _calls = make_runner(FakeFactoryAgent())
    outcome = runner.run(make_turn_request(tool_trajectory=RaisingCollector()))
    assert outcome.comparison is None

    outcome = runner.run(make_turn_request(
        tool_trajectory=FakeComparisonCollector("junk"),
    ))
    assert outcome.comparison is None


def test_runner_real_collector_end_to_end_mismatch():
    collector = ToolTrajectoryCollector()
    holder = {"collector": collector}

    def feed():
        drive_seq11(holder["collector"], committed=None)

    runner, _calls = make_runner(FakeFactoryAgent(on_call=feed))
    outcome = runner.run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": "libre_store",
            "coupon_code": None,
        },
    ))
    assert outcome.comparison == SEQ11_COMPARISON


# ---------------------------------------------------------------------------
# _finalize_turn: explicit wins, outcome fallback, absent when None
# ---------------------------------------------------------------------------
def _finalize(traces, outcome, **kwargs):
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    return _finalize_turn(
        ledger, traces, task_id="task-fin", user_id="user-a",
        cap_usdc=0.05, outcome=outcome, **kwargs,
    )


def test_finalize_explicit_comparison_wins_over_outcome():
    traces = InMemoryTraceStore()
    explicit = {"stores": [{"store": "explicit_store", "total": 1.0}],
                "best_store": "explicit_store", "best_total": 1.0,
                "winner_mismatch": False}
    outcome = TurnOutcome(text="ok", comparison=dict(SEQ11_COMPARISON))
    spend = _finalize(traces, outcome, comparison_payload=explicit)
    assert spend == 0.0
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["comparison"] == explicit


def test_finalize_outcome_comparison_fallback_when_no_explicit():
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(text="ok", comparison=dict(SEQ11_COMPARISON))
    _finalize(traces, outcome)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["comparison"] == SEQ11_COMPARISON
    assert set(recorded[0]) == {
        "task_id", "user_id", "created_at", "status", "cap_usdc",
        "spend_total_usdc", "commits", "blocked", "tool_calls", "comparison",
    }


def test_finalize_no_comparison_key_when_resolved_none():
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(text="ok")
    _finalize(traces, outcome)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert "comparison" not in recorded[0]

    traces2 = InMemoryTraceStore()
    bare = SimpleNamespace(
        status="completed", commits=[], blocked=[], unsettled=[],
    )
    _finalize(traces2, bare)
    recorded2 = traces2.list_traces(user_id="user-a", limit=10)
    assert "comparison" not in recorded2[0]

    traces3 = InMemoryTraceStore()
    _finalize(
        traces3, TurnOutcome(text="ok", comparison=dict(SEQ11_COMPARISON)),
        comparison_payload=None,
    )
    # Explicit None falls back to the outcome dict.
    assert traces3.list_traces(user_id="user-a", limit=10)[0][
        "comparison"
    ] == SEQ11_COMPARISON


# ---------------------------------------------------------------------------
# Trace stores: comparison round-trip (memory + Dynamo fake table)
# ---------------------------------------------------------------------------
def base_trace(task_id="task-1", **overrides):
    trace = {
        "task_id": task_id,
        "user_id": "user-a",
        "created_at": "2026-12-13T10:00:00+00:00",
        "status": "completed",
        "cap_usdc": 0.05,
        "spend_total_usdc": 0.01,
        "commits": [],
        "blocked": [],
    }
    trace.update(overrides)
    return trace


def test_inmemory_comparison_round_trip_and_copy_isolation():
    import copy

    store = InMemoryTraceStore()
    comparison = copy.deepcopy(SEQ11_COMPARISON)
    store.record(base_trace(comparison=comparison))
    comparison["stores"][0]["total"] = 999.99
    comparison["best_store"] = "MUTATED"
    listed = store.list_traces(user_id="user-a", limit=10)
    assert listed[0]["comparison"] == SEQ11_COMPARISON

    store2 = InMemoryTraceStore()
    store2.record(base_trace())
    assert "comparison" not in store2.list_traces(user_id="user-a", limit=10)[0]


class FakeTable:
    def __init__(self, pages=None):
        self.put_calls = []
        self.pages = list(pages or [])

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}

    def scan(self, **kwargs):
        if self.pages:
            return self.pages.pop(0)
        return {"Items": []}


def test_dynamo_comparison_numbers_round_trip():
    table = FakeTable()
    DynamoTraceStore(table).record(base_trace(comparison=SEQ11_COMPARISON))
    item = table.put_calls[0]["Item"]
    assert item["comparison"]["best_store"] == "mara_stores"
    assert item["comparison"]["best_total"] == Decimal("145.04")
    assert item["comparison"]["stores"][0] == {
        "store": "mara_stores", "total": Decimal("145.04"),
    }
    assert item["comparison"]["winner_mismatch"] is True

    read_table = FakeTable(pages=[{"Items": [item]}])
    listed = DynamoTraceStore(read_table).list_traces(user_id="user-a", limit=10)
    assert listed[0]["comparison"] == SEQ11_COMPARISON

    table2 = FakeTable()
    DynamoTraceStore(table2).record(base_trace())
    assert "comparison" not in table2.put_calls[0]["Item"]
    read2 = FakeTable(pages=[{"Items": [table2.put_calls[0]["Item"]]}])
    listed2 = DynamoTraceStore(read2).list_traces(user_id="user-a", limit=10)
    assert "comparison" not in listed2[0]
