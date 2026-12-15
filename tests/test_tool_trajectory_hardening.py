"""Mutation-hardening pins for the tool trajectory scope (Plan 80 BE-1).

Backend legs of ACC-117 (bounded per-call tool_calls on the TRACE) and
ACC-121 (legacy records). These tests pin survivor-prone semantics not
already asserted in apps/buyer-api/tests/test_tool_trajectory.py:
falsy-but-not-None cancelled/exception/duration values, unusable tool
ids falling back to FIFO-per-name pairing, cart omission branches,
non-ASCII compact serialization, the exact 60000-char fragment
boundary, unserializable trace entries, Dynamo copy/type fidelity,
and the runner snapshot deep-copy against a shared-returning fake.
Fake-only; no strands Agent, AWS, LLM, or network.
"""

import copy
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from buyer_api.main import _finalize_turn
from buyer_api.stores import AccountSettings
from buyer_api.tool_trajectory import ToolTrajectoryCollector, create_tool_trajectory_hook
from buyer_api.traces import (
    TRACE_TOOL_CALLS_MAX_CHARS,
    DynamoTraceStore,
    InMemoryTraceStore,
    _bounded_tool_calls,
)
from buyer_api.turn_runner import StrandsTurnRunner, TurnOutcome, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger

SENTINEL = "SENTINEL-SECRET-VALUE"


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def drive(collector, tool, *, tool_use_id=None, tool_input=None, cancelled=False,
          exception=None, duration=1.0, result=None):
    collector.before_tool_call(
        tool, tool_use_id, tool_input, cancelled=cancelled
    )
    collector.after_tool_call(
        tool, tool_use_id, exception=exception, duration=duration, result=result
    )
    return collector.entries()[-1]


def paid_entry(seq=1):
    return {
        "seq": seq,
        "tool": "aggregator_coupons",
        "kind": "paid",
        "outcome": "done",
        "spend_usdc": 0.01,
        "params": {"product_id": "p1"},
        "result": '{"coupons":[]}',
    }


# ---------------------------------------------------------------------------
# Truthiness semantics: "is not None" / bool(...) boundaries (ACC-117)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "overrides,outcome,spend",
    [
        ({"cancelled": ""}, "done", 0.02),
        ({"cancelled": 0}, "done", 0.02),
        ({"cancelled": None}, "done", 0.02),
        ({"cancelled": []}, "done", 0.02),
        ({"cancelled": 1}, "blocked", 0.0),
        ({"duration": 0}, "done", 0.02),
        ({"duration": ""}, "done", 0.02),
        ({"exception": ""}, "blocked", 0.0),
        ({"exception": 0}, "blocked", 0.0),
        ({"exception": False}, "blocked", 0.0),
    ],
)
def test_falsy_signal_values_keep_is_not_none_semantics(overrides, outcome, spend):
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", result="r", **overrides)
    assert (entry["outcome"], entry["spend_usdc"], entry["result"]) == (
        outcome, spend, "r",
    )


def test_get_checkout_context_blocked_result_still_none_no_leak():
    collector = ToolTrajectoryCollector()
    entry = drive(
        collector, "get_checkout_context",
        exception=RuntimeError("boom"),
        result={"customer_profile": {"name": SENTINEL}},
    )
    assert entry["outcome"] == "blocked"
    assert entry["result"] is None
    assert SENTINEL not in compact(collector.entries())


# ---------------------------------------------------------------------------
# Unusable ids fall back to FIFO-per-name (mutant: truthy-only usable check)
# ---------------------------------------------------------------------------
def test_unusable_id_before_pairs_by_name_fifo_first():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("product_catalog", 123)
    collector.before_tool_call("product_catalog", None)
    collector.after_tool_call("product_catalog", None, duration=1.0, result="first")
    assert [(e["seq"], e["outcome"], e["result"]) for e in collector.entries()] == [
        (1, "done", "first"), (2, "blocked", None),
    ]
    # A later unusable-id after pairs the remaining by-name entry.
    collector.after_tool_call("product_catalog", 999, duration=1.0, result="second")
    assert [(e["seq"], e["outcome"]) for e in collector.entries()] == [
        (1, "done"), (2, "done"),
    ]


def test_empty_string_id_pairs_by_name_on_both_sides():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("aggregator_coupons", "")
    collector.after_tool_call(
        "aggregator_coupons", "", duration=1.0, result="r"
    )
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("done", 0.01)


def test_after_with_unusable_id_and_nothing_pending_is_orphan():
    collector = ToolTrajectoryCollector()
    collector.after_tool_call("product_catalog", 123, duration=1.0, result="x")
    collector.after_tool_call("product_catalog", "", duration=1.0, result="x")
    assert collector.entries() == []


# ---------------------------------------------------------------------------
# Params: cart omission branches, key order, commit exact-fit, unicode
# ---------------------------------------------------------------------------
def test_cart_all_items_oversize_omits_cart_key_entirely():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "cart": [{"product_id": "x" * 300, "qty": 1}],
    })
    assert entry["params"] == {"store": "Loja"}
    assert "cart" not in entry["params"]


def test_cart_junk_only_items_admit_empty_cart():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "cart": ["junk", 42, None],
    })
    assert entry["params"] == {"store": "Loja", "cart": []}


def test_cart_continues_after_oversize_middle_item():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja",
        "cart": [
            {"product_id": "p1", "qty": 1},
            {"product_id": "x" * 300, "qty": 9},
            {"product_id": "p3", "qty": 3},
        ],
    })
    assert entry["params"] == {
        "store": "Loja",
        "cart": [{"product_id": "p1", "qty": 1}, {"product_id": "p3", "qty": 3}],
    }


def test_params_key_order_follows_allowlist_not_source_order():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "store": "Loja", "brand": "Brand", "name": "Phone", "product_id": "p1",
    })
    assert list(entry["params"]) == ["product_id", "name", "brand", "store"]
    entry = drive(collector, "shipping_quotes", tool_input={
        "cart": [{"qty": 2, "product_id": "p1"}],
    })
    assert list(entry["params"]["cart"][0]) == ["product_id", "qty"]


def test_commit_exact_250_admitted_251_and_list_commit_omitted():
    overhead = len(compact({"commit": {"store": ""}}))
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "commit_order", tool_input={
        "commit": {"store": "x" * (250 - overhead)},
    })
    assert entry["params"] == {"commit": {"store": "x" * (250 - overhead)}}
    assert len(compact(entry["params"])) == 250
    entry = drive(collector, "commit_order", tool_input={
        "commit": {"store": "x" * (251 - overhead)},
    })
    assert entry["params"] == {}
    entry = drive(collector, "commit_order", tool_input={"commit": ["junk"]})
    assert entry["params"] == {}


def test_params_unicode_counts_unescaped_exact_250():
    overhead = len(compact({"product_id": ""}))
    exact = "é" * (250 - overhead)
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={"product_id": exact})
    assert entry["params"] == {"product_id": exact}
    assert len(compact(entry["params"])) == 250
    entry = drive(collector, "product_catalog",
                  tool_input={"product_id": exact + "é"})
    assert entry["params"] == {}


# ---------------------------------------------------------------------------
# Result shaping: dumps (not str) for non-strings, unescaped unicode
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "result,expected",
    [
        (True, "true"),
        (False, "false"),
        (42, "42"),
        (1.5, "1.5"),
        ([1, 2], "[1,2]"),
    ],
)
def test_result_non_string_scalars_use_compact_dumps(result, expected):
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "aggregator_coupons", result=result)
    assert entry["result"] == expected


def test_result_dict_unicode_not_escaped():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "aggregator_coupons", result={"note": "café"})
    assert entry["result"] == '{"note":"café"}'
    assert "\\u" not in entry["result"]


# ---------------------------------------------------------------------------
# Collector isolation + defensive prices
# ---------------------------------------------------------------------------
def test_entries_deepcopy_isolates_nested_cart_list():
    collector = ToolTrajectoryCollector()
    drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "cart": [{"product_id": "p1", "qty": 1}],
    })
    snapshot = collector.entries()
    snapshot[0]["params"]["cart"][0]["qty"] = 99
    snapshot[0]["params"]["cart"].append({"product_id": "evil", "qty": 7})
    snapshot[0]["outcome"] = "done"
    assert collector.entries() == [{
        "seq": 1, "tool": "shipping_quotes", "kind": "paid",
        "outcome": "done", "spend_usdc": 0.02,
        "params": {"store": "Loja", "cart": [{"product_id": "p1", "qty": 1}]},
        "result": None,
    }]


@pytest.mark.parametrize("bad_prices", [42, [("x_tool", 1.0)], "junk"])
def test_non_mapping_prices_degrade_all_free(bad_prices):
    collector = ToolTrajectoryCollector(prices=bad_prices)
    entry = drive(collector, "aggregator_coupons", result="r")
    assert (entry["kind"], entry["outcome"], entry["spend_usdc"]) == (
        "free", "done", 0.0,
    )


def test_price_keys_stringified_from_int_key():
    collector = ToolTrajectoryCollector(prices={7: "0.05"})
    entry = drive(collector, "7", result="r")
    assert (entry["kind"], entry["spend_usdc"]) == ("paid", 0.05)


# ---------------------------------------------------------------------------
# Adapter: non-dict tool_use (ACC-117 observation never crashes pairing)
# ---------------------------------------------------------------------------
def test_adapter_non_dict_tool_use_never_raises_and_never_pairs():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    registered = {}

    class Registry:
        def add_callback(self, event_type, callback):
            registered[event_type] = callback

    hook.register_hooks(Registry())
    registered[BeforeToolCallEvent](
        SimpleNamespace(tool_use="junk", cancel_tool=False)
    )
    registered[AfterToolCallEvent](SimpleNamespace(
        tool_use=None, exception=None, duration=1.0, result={"x": 1},
    ))
    assert collector.entries() == []

    registered[BeforeToolCallEvent](SimpleNamespace(
        tool_use={"name": "product_catalog", "toolUseId": "tu-1",
                  "input": {"name": "Phone"}},
        cancel_tool=False,
    ))
    registered[AfterToolCallEvent](SimpleNamespace(
        tool_use="junk", exception=None, duration=1.0, result="r",
    ))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["result"]) == ("blocked", None)


# ---------------------------------------------------------------------------
# Runner snapshot: shared-returning fake, degenerate entries() returns
# ---------------------------------------------------------------------------
class _FakeResult:
    def __str__(self):
        return "assistant reply"


class _FakeAgent:
    def __call__(self, *args, **kwargs):
        return _FakeResult()


def _make_request(**overrides):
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


def _make_runner():
    return StrandsTurnRunner(agent_factory=lambda **kwargs: _FakeAgent())


def test_runner_snapshot_deep_copies_shared_collector_list():
    class SharedCollector:
        def __init__(self):
            self.shared = [paid_entry()]

        def entries(self):
            return self.shared

    collector = SharedCollector()
    outcome = _make_runner().run(_make_request(tool_trajectory=collector))
    assert outcome.tool_calls == [paid_entry()]
    outcome.tool_calls[0]["params"]["product_id"] = "MUTATED"
    outcome.tool_calls[0]["result"] = "MUTATED"
    outcome.tool_calls.append({"seq": 99})
    assert collector.shared == [paid_entry()]


@pytest.mark.parametrize("bogus", [42, None])
def test_runner_snapshot_degenerate_entries_returns_empty(bogus):
    class BogusCollector:
        def entries(self):
            return bogus

    outcome = _make_runner().run(_make_request(tool_trajectory=BogusCollector()))
    assert outcome.text == "assistant reply"
    assert outcome.tool_calls == []


def test_runner_snapshot_tuple_entries_become_list():
    class TupleCollector:
        def entries(self):
            return (paid_entry(),)

    outcome = _make_runner().run(_make_request(tool_trajectory=TupleCollector()))
    assert outcome.tool_calls == [paid_entry()]
    assert type(outcome.tool_calls) is list


# ---------------------------------------------------------------------------
# _finalize_turn compute path: explicit None / tuple outcome tool_calls
# ---------------------------------------------------------------------------
def _finalize(ledger, traces, outcome, **kwargs):
    return _finalize_turn(
        ledger, traces, task_id="task-fin", user_id="user-a",
        cap_usdc=0.05, outcome=outcome, **kwargs,
    )


def test_finalize_outcome_tool_calls_none_and_tuple():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    traces = InMemoryTraceStore()
    bare_none = SimpleNamespace(
        status="completed", text="ok", commits=[], blocked=[],
        unsettled=[], tool_calls=None,
    )
    _finalize(ledger, traces, bare_none)
    assert traces.list_traces(user_id="user-a", limit=10)[0]["tool_calls"] == []

    traces2 = InMemoryTraceStore()
    tuple_outcome = TurnOutcome(text="ok", tool_calls=(paid_entry(),))
    _finalize(ledger, traces2, tuple_outcome)
    recorded = traces2.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]


# ---------------------------------------------------------------------------
# Fragment bound: exact 60000, tail-drop copy semantics, unserializable
# ---------------------------------------------------------------------------
def test_bounded_exact_60000_keeps_every_entry():
    overhead = len(compact([{"seq": 1, "result": ""}]))
    entry = {"seq": 1, "result": "x" * (TRACE_TOOL_CALLS_MAX_CHARS - overhead)}
    assert len(compact([entry])) == TRACE_TOOL_CALLS_MAX_CHARS
    assert _bounded_tool_calls([entry]) == [entry]


def test_bounded_60001_drops_only_tail_entry():
    first = {"seq": 1, "result": "a"}
    overhead = len(compact([first, {"seq": 2, "result": ""}]))
    tail = {"seq": 2, "result": "x" * (TRACE_TOOL_CALLS_MAX_CHARS + 1 - overhead)}
    assert len(compact([first, tail])) == TRACE_TOOL_CALLS_MAX_CHARS + 1
    assert _bounded_tool_calls([first, tail]) == [first]
    # The caller's list is never mutated by the bound.
    source = [first, tail]
    _bounded_tool_calls(source)
    assert source == [first, tail]


def test_bounded_single_huge_entry_drops_to_empty():
    assert _bounded_tool_calls([{"result": "x" * 70_000}]) == []


@pytest.mark.parametrize("bad", [(1, 2), "junk", {"a": 1}, 42, None])
def test_bounded_non_list_including_tuple_degrades_empty(bad):
    assert _bounded_tool_calls(bad) == []


def test_bounded_unserializable_entries_degrade_empty():
    assert _bounded_tool_calls([{"result": object()}]) == []
    assert _bounded_tool_calls([{"result": {1, 2}}]) == []
    circular = {}
    circular["self"] = circular
    assert _bounded_tool_calls([circular]) == []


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


def test_inmemory_unserializable_tool_calls_degrade_empty():
    store = InMemoryTraceStore()
    store.record(base_trace(tool_calls=[{"seq": 1, "result": object()}]))
    listed = store.list_traces(user_id="user-a", limit=10)
    assert listed[0]["tool_calls"] == []


def oversize_entries(count=200):
    return [
        {
            "seq": index + 1, "tool": "aggregator_coupons", "kind": "paid",
            "outcome": "done", "spend_usdc": 0.01,
            "params": {"product_id": f"p{index}"}, "result": "x" * 500,
        }
        for index in range(count)
    ]


# ---------------------------------------------------------------------------
# Dynamo store: caller list untouched, stored/read-back number types
# ---------------------------------------------------------------------------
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


def test_dynamo_record_never_mutates_caller_tool_calls_list():
    entries = oversize_entries()
    original = copy.deepcopy(entries)
    table = FakeTable()
    DynamoTraceStore(table).record(base_trace(tool_calls=original))
    assert original == entries
    assert len(original) == 200
    stored = table.put_calls[0]["Item"]["tool_calls"]
    assert 0 < len(stored) < 200


def test_dynamo_number_types_round_trip_with_type_pinning():
    entry = {
        "seq": 1, "tool": "store_applicable_coupons", "kind": "paid",
        "outcome": "done", "spend_usdc": 0.03,
        "params": {
            "store": "Loja", "flag": True,
            "cart": [{"product_id": "p1", "qty": 2}],
        },
        "result": "ok",
    }
    table = FakeTable()
    DynamoTraceStore(table).record(base_trace(tool_calls=[copy.deepcopy(entry)]))
    item = table.put_calls[0]["Item"]
    stored = item["tool_calls"][0]
    assert type(stored["seq"]) is Decimal and stored["seq"] == Decimal(1)
    assert type(stored["spend_usdc"]) is Decimal
    assert stored["spend_usdc"] == Decimal("0.03")
    assert type(stored["params"]["cart"][0]["qty"]) is Decimal
    assert stored["params"]["cart"][0]["qty"] == Decimal(2)
    assert stored["params"]["flag"] is True

    read_table = FakeTable(pages=[{"Items": [item]}])
    listed = DynamoTraceStore(read_table).list_traces(user_id="user-a", limit=10)
    read_entry = listed[0]["tool_calls"][0]
    assert type(read_entry["seq"]) is float and read_entry["seq"] == 1.0
    assert type(read_entry["spend_usdc"]) is float
    assert read_entry["spend_usdc"] == 0.03
    assert type(read_entry["params"]["cart"][0]["qty"]) is float
    assert read_entry["params"]["cart"][0]["qty"] == 2.0
    assert type(read_entry["params"]["flag"]) is bool
    assert read_entry["params"]["flag"] is True
    assert read_entry["params"]["store"] == "Loja"
    assert read_entry["result"] == "ok"


# ---------------------------------------------------------------------------
# Loop-back 1 (mutation-survivors): root-suite replication of the apps-level
# collector/adapter/agent/main/runner/worker assertions. The pinned mutmut
# runner collects only root tests/** (its mutants/ copy has no apps/), so
# every kill must live here.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_name", [None, "", 42, 3.5, ["x"], True])
def test_invalid_tool_name_skips_without_consuming_seq(bad_name):
    collector = ToolTrajectoryCollector()
    collector.before_tool_call(bad_name, "tu-1", {"product_id": "p"})
    collector.after_tool_call(bad_name, "tu-1", duration=1.0)
    assert collector.entries() == []
    assert drive(collector, "product_catalog")["seq"] == 1


def test_cap_64_root_exact_prefix_and_orphan_tail():
    collector = ToolTrajectoryCollector()
    for index in range(1, 71):
        collector.before_tool_call("product_catalog", f"tu-{index}")
    entries = collector.entries()
    assert len(entries) == 64
    assert [e["seq"] for e in entries] == list(range(1, 65))
    collector.after_tool_call("product_catalog", "tu-65", duration=1.0, result="x")
    entries = collector.entries()
    assert len(entries) == 64 and entries[-1]["outcome"] == "blocked"
    collector.after_tool_call("product_catalog", "tu-64", duration=1.0, result="last")
    assert collector.entries()[-1]["outcome"] == "done"


def test_usable_id_pairing_interleaved_duplicate_and_entry_tool_spend():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("aggregator_coupons", "tu-1")
    collector.before_tool_call("shipping_quotes", "tu-2")
    collector.after_tool_call("shipping_quotes", "tu-2", duration=1.0, result="ship")
    collector.after_tool_call(
        "aggregator_coupons", "tu-1", exception=RuntimeError("x"), duration=1.0
    )
    assert [(e["seq"], e["outcome"], e["result"]) for e in collector.entries()] == [
        (1, "blocked", None), (2, "done", "ship"),
    ]

    dup = ToolTrajectoryCollector()
    dup.before_tool_call("aggregator_coupons", "tu-dup", {"product_id": "p1"})
    dup.before_tool_call("aggregator_coupons", "tu-dup", {"product_id": "p2"})
    dup.after_tool_call("aggregator_coupons", "tu-dup", duration=1.0, result="one")
    dup.after_tool_call("aggregator_coupons", "tu-dup", duration=1.0, result="two")
    assert [(e["params"], e["result"]) for e in dup.entries()] == [
        ({"product_id": "p1"}, "one"), ({"product_id": "p2"}, "two"),
    ]

    mismatched = ToolTrajectoryCollector()
    mismatched.before_tool_call("aggregator_coupons", "tu-1")
    mismatched.after_tool_call("shipping_quotes", "tu-1", duration=1.0, result="r")
    entry = mismatched.entries()[0]
    assert entry["tool"] == "aggregator_coupons"
    assert entry["spend_usdc"] == 0.01


def test_by_name_fifo_plain_no_ids():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("shipping_quotes")
    collector.before_tool_call("shipping_quotes")
    collector.after_tool_call("shipping_quotes", duration=1.0, result="first")
    collector.after_tool_call("shipping_quotes", duration=None, result="second")
    assert [(e["outcome"], e["result"]) for e in collector.entries()] == [
        ("done", "first"), ("blocked", "second"),
    ]


def test_after_result_bounded_by_entry_tool_not_after_arg_name():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("get_checkout_context", "tu-1")
    collector.after_tool_call(
        "product_catalog", "tu-1", duration=1.0,
        result={"customer_profile": {"name": SENTINEL}},
    )
    entry = collector.entries()[0]
    assert entry["tool"] == "get_checkout_context"
    assert entry["outcome"] == "done"
    assert entry["result"] is None
    assert SENTINEL not in compact(collector.entries())


def test_orphan_after_usable_id_no_fallback_to_by_name_queue():
    collector = ToolTrajectoryCollector()
    collector.after_tool_call("aggregator_coupons", "tu-ghost", duration=1.0)
    assert collector.entries() == []
    collector.before_tool_call("aggregator_coupons")
    collector.after_tool_call("aggregator_coupons", "tu-other", duration=1.0)
    assert collector.entries()[0]["outcome"] == "blocked"
    collector.after_tool_call("aggregator_coupons", duration=1.0, result="ok")
    assert collector.entries()[0]["outcome"] == "done"


def test_non_scalar_params_dropped_none_and_zero_admitted():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": "p1", "name": {"nested": 1}, "brand": ["x"],
        "store": Decimal("1.5"),
    })
    assert entry["params"] == {"product_id": "p1"}
    entry = drive(collector, "aggregator_coupons", tool_input={
        "product_id": None, "limit": 0,
    })
    assert entry["params"] == {"product_id": None, "limit": 0}
    entry = drive(collector, "aggregator_coupons", tool_input={
        "product_id": "p", "limit": False,
    })
    assert entry["params"] == {"product_id": "p", "limit": False}


def test_scalar_admission_continues_after_oversize_omission():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": "x" * 300, "name": "Phone", "brand": "Brand",
        "store": "Loja",
    })
    assert entry["params"] == {
        "name": "Phone", "brand": "Brand", "store": "Loja",
    }


def test_unknown_tool_params_empty_and_custom_prices_replace_defaults():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "unknown_tool", tool_input={
        "store": "Loja", "product_id": "p1",
    })
    assert entry["params"] == {}
    custom = ToolTrajectoryCollector(prices={"x_tool": "0.07"})
    assert drive(custom, "x_tool")["spend_usdc"] == 0.07
    assert drive(custom, "x_tool")["kind"] == "paid"
    entry = drive(custom, "aggregator_coupons")
    assert (entry["kind"], entry["spend_usdc"]) == ("free", 0.0)


def test_cart_exact_fit_item_and_next_item_omitted():
    collector = ToolTrajectoryCollector()
    # One cart item sized so the whole params serialization is exactly 250.
    probe = {"store": "Loja", "cart": [{"product_id": "", "qty": 1}]}
    fill = 250 - len(compact(probe))
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja",
        "cart": [
            {"product_id": "x" * fill, "qty": 1},
            {"product_id": "p2", "qty": 1},
        ],
    })
    assert entry["params"] == {
        "store": "Loja", "cart": [{"product_id": "x" * fill, "qty": 1}],
    }
    assert len(compact(entry["params"])) == 250


# ---------------------------------------------------------------------------
# Strands adapter (root replication): every extraction point exploded
# ---------------------------------------------------------------------------
class _FakeEvent:
    def __init__(self, tool="product_catalog", *, tool_use_id="tu-9",
                 tool_input=None, cancel_tool=False, exception=None,
                 duration=1.0, result=None, drop=(), exploding_result=False,
                 exploding_tool_use=False, exploding_cancel=False):
        self._tool_use = {
            "name": tool, "toolUseId": tool_use_id,
            "input": tool_input if tool_input is not None else {"name": "Phone"},
        }
        self._cancel_tool = cancel_tool
        self._cancel_dropped = False
        self._exploding_cancel = exploding_cancel
        self.exception = exception
        self.duration = duration
        self._result = result
        self._exploding_result = exploding_result
        self._exploding_tool_use = exploding_tool_use
        for name in drop:
            delattr(self, name)

    @property
    def tool_use(self):
        if self._exploding_tool_use:
            raise RuntimeError(SENTINEL)
        return self._tool_use

    @tool_use.setter
    def tool_use(self, value):
        self._tool_use = value

    @property
    def cancel_tool(self):
        if self._cancel_dropped:
            raise AttributeError("cancel_tool")
        if self._exploding_cancel:
            raise RuntimeError(SENTINEL)
        return self._cancel_tool

    @cancel_tool.setter
    def cancel_tool(self, value):
        self._cancel_tool = value

    @cancel_tool.deleter
    def cancel_tool(self):
        self._cancel_dropped = True

    @property
    def result(self):
        if self._exploding_result:
            raise RuntimeError(SENTINEL)
        return self._result


def _registered_callbacks(hook):
    registered = {}

    class Registry:
        def add_callback(self, event_type, callback):
            registered[event_type] = callback

    hook.register_hooks(Registry())
    return registered


def _drive_before(hook, event):
    from strands.hooks.events import BeforeToolCallEvent

    return _registered_callbacks(hook)[BeforeToolCallEvent](event)


def _drive_after(hook, event):
    from strands.hooks.events import AfterToolCallEvent

    return _registered_callbacks(hook)[AfterToolCallEvent](event)


def test_adapter_registers_exactly_before_and_after_bound_to_hook():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    registered = _registered_callbacks(hook)
    assert set(registered) == {BeforeToolCallEvent, AfterToolCallEvent}
    assert registered[BeforeToolCallEvent].__self__ is hook
    assert registered[AfterToolCallEvent].__self__ is hook
    assert hook.collector is collector


def test_adapter_happy_path_passes_id_input_name_and_result():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent(
        "aggregator_coupons", tool_use_id="tu-77",
        tool_input={"product_id": "p1", "secret": SENTINEL},
    ))
    _drive_after(hook, _FakeEvent(
        "aggregator_coupons", tool_use_id="tu-77",
        result={"coupons": []}, duration=0.25,
    ))
    assert collector.entries() == [{
        "seq": 1, "tool": "aggregator_coupons", "kind": "paid",
        "outcome": "done", "spend_usdc": 0.01,
        "params": {"product_id": "p1"}, "result": '{"coupons":[]}',
    }]
    assert SENTINEL not in compact(collector.entries())


def test_adapter_interleaved_ids_and_mismatched_after_name_pair_by_id():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent("aggregator_coupons", tool_use_id="tu-1"))
    _drive_before(hook, _FakeEvent("shipping_quotes", tool_use_id="tu-2"))
    # After carries the OTHER tool's name but tu-1's id: pairs by id.
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", tool_use_id="tu-1", duration=1.0, result="r1",
    ))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", tool_use_id="tu-2", duration=1.0, result="r2",
    ))
    assert [(e["tool"], e["outcome"], e["spend_usdc"]) for e in collector.entries()] == [
        ("aggregator_coupons", "done", 0.01), ("shipping_quotes", "done", 0.02),
    ]


def test_adapter_cancelled_truthy_string_blocks_despite_clean_after():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent(
        "aggregator_coupons", cancel_tool='{"blocked":1}',
    ))
    _drive_after(hook, _FakeEvent("aggregator_coupons", duration=1.0, result="r"))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("blocked", 0.0)


def test_adapter_missing_cancel_tool_attr_defaults_not_cancelled():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent("aggregator_coupons", drop=("cancel_tool",)))
    _drive_after(hook, _FakeEvent("aggregator_coupons", duration=1.0))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("done", 0.01)


def test_adapter_cancel_tool_raising_runtime_error_records_nothing():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    assert _drive_before(
        hook, _FakeEvent("aggregator_coupons", exploding_cancel=True)
    ) is None
    assert collector.entries() == []


def test_adapter_exploding_result_still_finalizes_outcome():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent("shipping_quotes"))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", duration=1.0, exploding_result=True,
    ))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"], entry["result"]) == (
        "done", 0.02, None,
    )


def test_adapter_missing_duration_blocked_and_missing_exception_done():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent("shipping_quotes"))
    _drive_after(hook, _FakeEvent("shipping_quotes", drop=("duration",)))
    assert collector.entries()[0]["outcome"] == "blocked"

    collector2 = ToolTrajectoryCollector()
    hook2 = create_tool_trajectory_hook(collector2)
    _drive_before(hook2, _FakeEvent("shipping_quotes"))
    _drive_after(hook2, _FakeEvent(
        "shipping_quotes", drop=("exception",), duration=1.0, result="ok",
    ))
    assert collector2.entries()[0]["outcome"] == "done"


def test_adapter_exception_present_blocks():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent("shipping_quotes"))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", exception=RuntimeError("x"), duration=1.0, result="r",
    ))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("blocked", 0.0)


def test_adapter_exploding_tool_use_before_and_after_never_raise():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    assert _drive_before(hook, _FakeEvent(exploding_tool_use=True)) is None
    assert _drive_after(hook, _FakeEvent(exploding_tool_use=True)) is None
    assert collector.entries() == []

    _drive_before(hook, _FakeEvent("product_catalog"))
    assert _drive_after(hook, _FakeEvent(
        "product_catalog", exploding_tool_use=True,
    )) is None
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["result"]) == ("blocked", None)


def test_adapter_non_dict_input_and_missing_keys():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    _drive_before(hook, _FakeEvent(
        "product_catalog", tool_input="junk",
    ))
    _drive_after(hook, _FakeEvent("product_catalog", duration=1.0, result="ok"))
    assert collector.entries()[0]["params"] == {}

    empty = SimpleNamespace(tool_use={}, cancel_tool=False)
    assert _drive_before(hook, empty) is None
    assert len(collector.entries()) == 1


def test_getattr_lazy_export_identity_and_attribute_error_message():
    import buyer_api.tool_trajectory as tt

    first = tt.ToolTrajectoryHook
    assert first is tt.ToolTrajectoryHook
    hook = create_tool_trajectory_hook(ToolTrajectoryCollector())
    assert isinstance(hook, first)
    with pytest.raises(AttributeError) as excinfo:
        tt.NoSuchAttributeXYZ
    assert str(excinfo.value) == (
        "module 'buyer_api.tool_trajectory' has no attribute "
        "'NoSuchAttributeXYZ'"
    )


# ---------------------------------------------------------------------------
# build_agent wiring (root replication)
# ---------------------------------------------------------------------------
def test_build_agent_trajectory_hook_presence_identity_and_order(monkeypatch):
    import strands

    import buyer_api.agent as agent_module
    from buyer_api.hooks import BudgetGuard as BudgetGuardCls
    from buyer_api.progress import ProgressHook
    from buyer_api.tool_trajectory import ToolTrajectoryHook

    constructed = []
    trajectory_calls = []

    class CountingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    monkeypatch.setattr(strands, "Agent", CountingAgent)
    real_factory = agent_module.create_tool_trajectory_hook

    def counting_factory(collector):
        trajectory_calls.append(collector)
        return real_factory(collector)

    monkeypatch.setattr(
        agent_module, "create_tool_trajectory_hook", counting_factory
    )
    collector = ToolTrajectoryCollector()

    agent_module.build_agent(object(), model=object(), profile="public_only")
    hooks = constructed[-1]["hooks"]
    assert len(hooks) == 1 and isinstance(hooks[0], BudgetGuardCls)
    assert trajectory_calls == []

    agent_module.build_agent(
        object(), model=object(), profile="public_only",
        tool_trajectory=collector,
    )
    hooks = constructed[-1]["hooks"]
    assert len(hooks) == 2
    assert isinstance(hooks[0], BudgetGuardCls)
    assert isinstance(hooks[1], ToolTrajectoryHook)
    assert hooks[1].collector is collector
    assert hooks[1] is not None
    assert trajectory_calls == [collector]

    sink = SimpleNamespace()
    agent_module.build_agent(
        object(), model=object(), profile="public_only",
        progress=sink, tool_trajectory=collector,
    )
    hooks = constructed[-1]["hooks"]
    assert [type(h) for h in hooks] == [
        BudgetGuardCls, ProgressHook, ToolTrajectoryHook,
    ]
    assert hooks[1].emitter is sink
    assert hooks[2].collector is collector


# ---------------------------------------------------------------------------
# Turn runner pass-through identity (root replication)
# ---------------------------------------------------------------------------
def test_runner_passes_exact_collector_object_only_when_set():
    captured = {}

    class CapturingAgent:
        def __call__(self, *args, **kwargs):
            return _FakeResult()

    def factory(**kwargs):
        captured.clear()
        captured.update(kwargs)
        return CapturingAgent()

    runner = StrandsTurnRunner(agent_factory=factory)
    collector = ToolTrajectoryCollector()
    outcome = runner.run(_make_request(tool_trajectory=collector))
    assert captured["tool_trajectory"] is collector
    assert outcome.tool_calls == []

    outcome = runner.run(_make_request())
    assert "tool_trajectory" not in captured
    assert outcome.tool_calls == []


def test_runner_outcome_snapshot_from_collector_fed_during_call():
    collector = ToolTrajectoryCollector()

    class FeedingAgent:
        def __call__(self, *args, **kwargs):
            drive(collector, "aggregator_coupons",
                  tool_input={"product_id": "p1"}, result={"coupons": []})
            return _FakeResult()

    runner = StrandsTurnRunner(agent_factory=lambda **kw: FeedingAgent())
    outcome = runner.run(_make_request(tool_trajectory=collector))
    assert outcome.tool_calls == [paid_entry()]
    outcome.tool_calls[0]["params"]["product_id"] = "MUTATED"
    assert collector.entries() == [paid_entry()]


def test_runner_snapshot_exploding_entries_is_empty():
    class ExplodingCollector:
        def entries(self):
            raise RuntimeError(SENTINEL)

    outcome = _make_runner().run(
        _make_request(tool_trajectory=ExplodingCollector())
    )
    assert outcome.text == "assistant reply"
    assert outcome.tool_calls == []


# ---------------------------------------------------------------------------
# Worker integration (root replication of the apps harness)
# ---------------------------------------------------------------------------
T0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
T0_ISO = T0.isoformat()


class _WorkerRunner:
    def __init__(self, *, error=None, advance_mono=None, mono=None):
        self.error = error
        self.advance_mono = advance_mono
        self.mono = mono
        self.requests = []
        self.calls = 0

    def run(self, request):
        self.calls += 1
        self.requests.append(request)
        assert request.tool_trajectory is not None
        drive(
            request.tool_trajectory, "aggregator_coupons",
            tool_input={"product_id": "p1"}, result={"coupons": []},
        )
        if self.advance_mono is not None and self.mono is not None:
            self.mono[0] += self.advance_mono
        if self.error is not None:
            raise self.error
        return TurnOutcome(
            text="done", tool_calls=request.tool_trajectory.entries(),
        )


def _make_worker_stack(runner, *, mono=None, with_session=True):
    from buyer_api.stores import InMemorySessionStore, InMemorySettingsStore
    from buyer_api.tasks import InMemoryTaskStore
    from buyer_api.worker import ChatTaskWorker

    mono = mono if mono is not None else [1000.0]
    ledger = InMemoryLedger()
    ledger.set_cap("task-w", 0.10)
    sessions = InMemorySessionStore()
    session = sessions.create("user-a") if with_session else None
    tasks = InMemoryTaskStore()
    tasks.create({
        "task_id": "task-w",
        "user_id": "user-a",
        "session_id": session.session_id if session else "missing-session",
        "created_at": T0_ISO,
        "updated_at": T0_ISO,
        "cap_usdc": 0.10,
        "message": "buy",
        "invocation_state": {"user_id": "user-a", "task_id": "task-w"},
        "settings_snapshot": {
            "postal_code": None, "shipping_method": "standard",
            "customer_profile": {}, "per_turn_spending_usdc": 0.10,
        },
        "agent_state": {
            "product_id": None, "locked_store": None, "coupon_code": None,
        },
        "session_version": session.version if session else 0,
    })
    traces = InMemoryTraceStore()
    worker = ChatTaskWorker(
        task_store=tasks, session_store=sessions, ledger=ledger,
        trace_store=traces, turn_runner=runner, finalize_turn=None,
        now_fn=lambda: T0, monotonic_fn=lambda: mono[0],
    )
    return worker, tasks, traces, mono, InMemorySettingsStore


def _worker_event():
    return {"Records": [{"body": json.dumps({"task_id": "task-w"})} ]}


def test_worker_success_trace_tool_calls_from_outcome_nonempty():
    runner = _WorkerRunner()
    worker, tasks, traces, _mono, _s = _make_worker_stack(runner)
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "completed"}]
    assert runner.requests[0].tool_trajectory is not None
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["session_id"] == tasks.get("task-w")["session_id"]
    task = tasks.get("task-w")
    assert set(task["outcome"]) == {
        "text", "clarification", "commits", "blocked", "status",
    }
    assert "tool_calls" not in task["outcome"]


def test_worker_exception_failed_trace_carries_collector_entries():
    runner = _WorkerRunner(error=RuntimeError("secret-boom"))
    worker, _tasks, traces, _mono, _s = _make_worker_stack(runner)
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    recorded = traces.list_traces(user_id=None, limit=10)
    assert len(recorded) == 1
    assert recorded[0]["status"] == "failed"
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["blocked"] == [{"blocked": "execution_failed"}]
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


def test_worker_deadline_failed_trace_carries_collector_entries():
    mono = [1000.0]
    runner = _WorkerRunner(advance_mono=241.0, mono=mono)
    worker, _tasks, traces, _m, _s = _make_worker_stack(runner, mono=mono)
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["blocked"] == [{"blocked": "deadline"}]
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


def test_worker_session_unavailable_failed_trace_empty_tool_calls():
    runner = _WorkerRunner()
    worker, _tasks, traces, _mono, _s = _make_worker_stack(
        runner, with_session=False
    )
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    assert runner.calls == 0
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["tool_calls"] == []
    assert set(recorded[0]) == {
        "task_id", "user_id", "session_id", "created_at", "status", "cap_usdc",
        "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    assert recorded[0]["session_id"] == "missing-session"


def test_worker_reap_failed_trace_empty_tool_calls():
    runner = _WorkerRunner()
    worker, _tasks, traces, _m, _s = _make_worker_stack(runner)
    claim = worker.task_store.claim(
        "task-w", now_iso=T0_ISO,
        stale_before_iso="2026-12-14T11:00:00+00:00",
    )
    assert claim == "claimed"
    worker.now_fn = lambda: T0 + timedelta(seconds=720)
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    assert runner.calls == 0
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["tool_calls"] == []
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


def test_record_failed_trace_explicit_entries_vs_default_empty():
    runner = _WorkerRunner()
    worker, _tasks, traces, _mono, _s = _make_worker_stack(runner)
    worker._record_failed_trace(
        task_id="task-w", user_id="user-a", cap_usdc=0.10,
        spend_total_usdc=0.01, blocked_entry={"blocked": "x"},
        tool_calls=[paid_entry()],
    )
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["status"] == "failed"
    assert recorded[0]["blocked"] == [{"blocked": "x"}]

    worker._record_failed_trace(
        task_id="task-w2", user_id="user-a", cap_usdc=0.10,
        spend_total_usdc=0.0, blocked_entry={"blocked": "y"},
    )
    recorded2 = traces.list_traces(user_id="user-a", limit=10)
    by_task = {t["task_id"]: t for t in recorded2}
    assert by_task["task-w2"]["tool_calls"] == []

    worker._record_failed_trace(
        task_id="task-w3", user_id="user-a", cap_usdc=0.10,
        spend_total_usdc=0.0, blocked_entry={"blocked": "z"},
        tool_calls=[],
    )
    recorded3 = traces.list_traces(user_id="user-a", limit=10)
    by_task3 = {t["task_id"]: t for t in recorded3}
    assert by_task3["task-w3"]["tool_calls"] == []
    # No session_id passed: the key stays absent (legacy shape).
    assert "session_id" not in by_task["task-w"]
    assert "session_id" not in by_task3["task-w3"]

    worker._record_failed_trace(
        task_id="task-w4", user_id="user-a", cap_usdc=0.10,
        spend_total_usdc=0.0, blocked_entry={"blocked": "w"},
        session_id="sess-direct",
    )
    recorded4 = traces.list_traces(user_id="user-a", limit=10)
    by_task4 = {t["task_id"]: t for t in recorded4}
    assert by_task4["task-w4"]["session_id"] == "sess-direct"


# ---------------------------------------------------------------------------
# Loop-back 1 remains: exact-kill pins for the post-rerun survivor classes.
# ---------------------------------------------------------------------------
def test_paid_spend_defaults_zero_when_price_removed_before_after():
    # White-box: kind is frozen at before-time; if the price vanishes by
    # after-time the spend must fall back to exactly 0.0 (not None/1.0)
    # and the result must still be recorded.
    collector = ToolTrajectoryCollector(prices={"paid_tool": 0.05})
    collector.before_tool_call("paid_tool", "tu-1")
    del collector._prices["paid_tool"]
    collector.after_tool_call("paid_tool", "tu-1", duration=1.0, result="r")
    entry = collector.entries()[0]
    assert entry["kind"] == "paid"
    assert entry["outcome"] == "done"
    assert entry["spend_usdc"] == 0.0
    assert type(entry["spend_usdc"]) is float
    assert entry["result"] == "r"


def test_empty_cart_omitted_when_params_already_at_bound():
    overhead = len(compact({"store": ""}))
    fill = "x" * (250 - overhead)
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": fill, "cart": [],
    })
    assert entry["params"] == {"store": fill}
    assert "cart" not in entry["params"]
    assert len(compact(entry["params"])) == 250


def test_store_applicable_coupons_cart_admitted_via_cart_branch():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "store_applicable_coupons", tool_input={
        "store": "Loja",
        "cart": [{"product_id": "p1", "qty": 2, "secret": SENTINEL}],
    })
    assert entry["params"] == {
        "store": "Loja", "cart": [{"product_id": "p1", "qty": 2}],
    }
    assert SENTINEL not in compact(collector.entries())


def test_unconvertible_price_entry_does_not_block_later_prices():
    collector = ToolTrajectoryCollector(
        prices={"bad": object(), "x_tool": "0.07"}
    )
    entry = drive(collector, "x_tool", result="r")
    assert (entry["kind"], entry["spend_usdc"]) == ("paid", 0.07)
    bad = drive(collector, "bad", result="r")
    assert (bad["kind"], bad["spend_usdc"]) == ("free", 0.0)


def test_exploding_tool_input_params_empty_but_entry_done():
    class ExplodingDict(dict):
        def __contains__(self, key):
            raise RuntimeError(SENTINEL)

    collector = ToolTrajectoryCollector()
    collector.before_tool_call("product_catalog", "tu-1", ExplodingDict())
    collector.after_tool_call("product_catalog", "tu-1", duration=1.0)
    entries = collector.entries()
    assert entries[0]["params"] == {}
    assert type(entries[0]["params"]) is dict
    assert entries[0]["outcome"] == "done"


def test_finalize_outcome_without_tool_calls_attr_records_empty_list():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    traces = InMemoryTraceStore()
    bare = SimpleNamespace(
        status="completed", text="ok", commits=[], blocked=[],
        unsettled=[],
    )
    _finalize(ledger, traces, bare)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert len(recorded) == 1
    assert recorded[0]["tool_calls"] == []


class _BareOutcomeRunner:
    def __init__(self):
        self.calls = 0

    def run(self, request):
        self.calls += 1
        drive(request.tool_trajectory, "aggregator_coupons",
              tool_input={"product_id": "p1"}, result={"coupons": []})
        return SimpleNamespace(
            text="done", clarification=None, commits=[], blocked=[],
            status="completed", unsettled=[],
        )


def test_worker_success_bare_outcome_no_tool_calls_attr_trace_empty():
    runner = _BareOutcomeRunner()
    worker, _tasks, traces, _mono, _s = _make_worker_stack(runner)
    result = worker.handle(_worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "completed"}]
    recorded = traces.list_traces(user_id=None, limit=10)
    assert len(recorded) == 1
    assert recorded[0]["tool_calls"] == []


def test_cart_item_and_commit_non_scalar_values_dropped():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja",
        "cart": [
            {"product_id": {"bad": 1}, "qty": 1},
            {"product_id": "p2", "qty": {"bad": 2}},
        ],
    })
    assert entry["params"]["cart"] == [{"qty": 1}, {"product_id": "p2"}]
    entry = drive(collector, "commit_order", tool_input={
        "commit": {"store": "Loja", "coupon_code": ["BAD"]},
    })
    assert entry["params"] == {"commit": {"store": "Loja"}}


def test_scalar_admission_missing_first_key_still_admits_later_keys():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "name": "Phone", "store": "Loja",
    })
    assert entry["params"] == {"name": "Phone", "store": "Loja"}
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": {"bad": 1}, "name": "Phone",
    })
    assert entry["params"] == {"name": "Phone"}


def test_finalize_payload_beats_outcome_without_tool_calls_attr():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    traces = InMemoryTraceStore()
    bare = SimpleNamespace(
        status="completed", text="ok", commits=[], blocked=[],
        unsettled=[],
    )
    _finalize(ledger, traces, bare, tool_calls_payload=[paid_entry()])
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]


# ---------------------------------------------------------------------------
# Loop-back (mutation-unchecked): direct-import pins for the hoisted
# buyer_api.tool_trajectory_hook module. These import ToolTrajectoryHook
# directly (not via the lazy factory in buyer_api.tool_trajectory) so
# mutmut's coverage->test mapping attributes every hook line to tests.
# ---------------------------------------------------------------------------
def test_direct_hook_init_stores_exact_collector_and_is_provider():
    from strands.hooks import HookProvider

    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    assert hook.collector is collector
    assert isinstance(hook, HookProvider)


def test_direct_tool_use_field_dict_and_non_dict():
    from buyer_api.tool_trajectory_hook import _tool_use_field

    tool_use = {"name": "shipping_quotes", "qty": 0, "flag": False}
    assert _tool_use_field(tool_use, "name") == "shipping_quotes"
    assert _tool_use_field(tool_use, "qty") == 0
    assert _tool_use_field(tool_use, "flag") is False
    assert _tool_use_field(tool_use, "missing") is None
    assert _tool_use_field(tool_use, "") is None
    for non_dict in [None, "junk", 42, 3.5, ["name"], True]:
        assert _tool_use_field(non_dict, "name") is None


def test_direct_register_hooks_exact_event_mapping():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    hook = ToolTrajectoryHook(ToolTrajectoryCollector())
    registered = _registered_callbacks(hook)
    assert set(registered) == {BeforeToolCallEvent, AfterToolCallEvent}
    assert registered[BeforeToolCallEvent].__self__ is hook
    assert registered[AfterToolCallEvent].__self__ is hook
    assert registered[BeforeToolCallEvent] == hook.on_before_tool_call
    assert registered[AfterToolCallEvent] == hook.on_after_tool_call


def test_direct_hook_happy_path_exact_entry():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent(
        "aggregator_coupons", tool_use_id="tu-77",
        tool_input={"product_id": "p1", "secret": SENTINEL},
    ))
    _drive_after(hook, _FakeEvent(
        "aggregator_coupons", tool_use_id="tu-77",
        result={"coupons": []}, duration=0.25,
    ))
    assert collector.entries() == [{
        "seq": 1, "tool": "aggregator_coupons", "kind": "paid",
        "outcome": "done", "spend_usdc": 0.01,
        "params": {"product_id": "p1"}, "result": '{"coupons":[]}',
    }]


def test_direct_hook_interleaved_ids_pair_by_id_not_name():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent("aggregator_coupons", tool_use_id="tu-1"))
    _drive_before(hook, _FakeEvent("shipping_quotes", tool_use_id="tu-2"))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", tool_use_id="tu-1", duration=1.0, result="r1",
    ))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", tool_use_id="tu-2", duration=1.0, result="r2",
    ))
    assert [(e["tool"], e["outcome"], e["spend_usdc"], e["result"])
            for e in collector.entries()] == [
        ("aggregator_coupons", "done", 0.01, "r1"),
        ("shipping_quotes", "done", 0.02, "r2"),
    ]


def test_direct_hook_cancelled_string_and_missing_and_exploding():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent(
        "aggregator_coupons", cancel_tool='{"blocked":1}',
    ))
    _drive_after(hook, _FakeEvent("aggregator_coupons", duration=1.0, result="r"))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("blocked", 0.0)

    collector2 = ToolTrajectoryCollector()
    hook2 = ToolTrajectoryHook(collector2)
    _drive_before(hook2, _FakeEvent("aggregator_coupons", drop=("cancel_tool",)))
    _drive_after(hook2, _FakeEvent("aggregator_coupons", duration=1.0))
    entry2 = collector2.entries()[0]
    assert (entry2["outcome"], entry2["spend_usdc"]) == ("done", 0.01)

    collector3 = ToolTrajectoryCollector()
    hook3 = ToolTrajectoryHook(collector3)
    assert _drive_before(
        hook3, _FakeEvent("aggregator_coupons", exploding_cancel=True)
    ) is None
    assert collector3.entries() == []


def test_direct_hook_after_extraction_points_each_exploded():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    # Exploding result: outcome/spend stand, result degrades to None.
    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent("shipping_quotes"))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", duration=1.0, exploding_result=True,
    ))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"], entry["result"]) == (
        "done", 0.02, None,
    )

    # Missing duration: blocked. Missing exception: done. Present: blocked.
    collector2 = ToolTrajectoryCollector()
    hook2 = ToolTrajectoryHook(collector2)
    _drive_before(hook2, _FakeEvent("shipping_quotes"))
    _drive_after(hook2, _FakeEvent("shipping_quotes", drop=("duration",)))
    assert collector2.entries()[0]["outcome"] == "blocked"

    collector3 = ToolTrajectoryCollector()
    hook3 = ToolTrajectoryHook(collector3)
    _drive_before(hook3, _FakeEvent("shipping_quotes"))
    _drive_after(hook3, _FakeEvent(
        "shipping_quotes", drop=("exception",), duration=1.0, result="ok",
    ))
    assert collector3.entries()[0]["outcome"] == "done"

    collector4 = ToolTrajectoryCollector()
    hook4 = ToolTrajectoryHook(collector4)
    _drive_before(hook4, _FakeEvent("shipping_quotes"))
    _drive_after(hook4, _FakeEvent(
        "shipping_quotes", exception=RuntimeError("x"), duration=1.0, result="r",
    ))
    entry4 = collector4.entries()[0]
    assert (entry4["outcome"], entry4["spend_usdc"]) == ("blocked", 0.0)


def test_direct_hook_exploding_tool_use_never_raises():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    assert _drive_before(hook, _FakeEvent(exploding_tool_use=True)) is None
    assert _drive_after(hook, _FakeEvent(exploding_tool_use=True)) is None
    assert collector.entries() == []

    _drive_before(hook, _FakeEvent("product_catalog"))
    assert _drive_after(hook, _FakeEvent(
        "product_catalog", exploding_tool_use=True,
    )) is None
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["result"]) == ("blocked", None)


def test_direct_hook_non_dict_input_and_missing_keys():
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent("product_catalog", tool_input="junk"))
    _drive_after(hook, _FakeEvent("product_catalog", duration=1.0, result="ok"))
    assert collector.entries()[0]["params"] == {}

    empty = SimpleNamespace(tool_use={}, cancel_tool=False)
    assert _drive_before(hook, empty) is None
    assert len(collector.entries()) == 1


def test_lazy_export_is_the_direct_hook_class():
    import buyer_api.tool_trajectory as tt
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    assert tt.ToolTrajectoryHook is ToolTrajectoryHook
    hook = ToolTrajectoryHook(ToolTrajectoryCollector())
    assert isinstance(hook, tt.ToolTrajectoryHook)


def test_direct_hook_after_without_usable_id_pairs_by_name():
    # Kills mutants that corrupt the after-call name argument: with no
    # usable id, pairing depends entirely on the name reaching the
    # collector (by-id tests cannot distinguish those mutants).
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    for missing_id in [None, ""]:
        collector = ToolTrajectoryCollector()
        hook = ToolTrajectoryHook(collector)
        _drive_before(hook, _FakeEvent(
            "shipping_quotes", tool_use_id=missing_id,
        ))
        _drive_after(hook, _FakeEvent(
            "shipping_quotes", tool_use_id=missing_id,
            duration=1.0, result="by-name",
        ))
        entry = collector.entries()[0]
        assert (entry["outcome"], entry["spend_usdc"], entry["result"]) == (
            "done", 0.02, "by-name",
        )


def test_direct_hook_missing_duration_still_records_result_blocked():
    # Duration defaulting to None must still reach the collector: the
    # entry stays blocked but its bounded result is recorded.
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    collector = ToolTrajectoryCollector()
    hook = ToolTrajectoryHook(collector)
    _drive_before(hook, _FakeEvent("shipping_quotes"))
    _drive_after(hook, _FakeEvent(
        "shipping_quotes", drop=("duration",), result="kept",
    ))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"], entry["result"]) == (
        "blocked", 0.0, "kept",
    )


def test_direct_hook_cancelled_default_is_exactly_false():
    # Spy collector pins the exact sentinel handed over when the event
    # lacks cancel_tool (False, not None) and exact pass-through otherwise.
    from buyer_api.tool_trajectory_hook import ToolTrajectoryHook

    seen = []

    class SpyCollector:
        def before_tool_call(self, name, tool_use_id=None, tool_input=None,
                             *, cancelled=False):
            seen.append(cancelled)

        def after_tool_call(self, *args, **kwargs):
            pass

    hook = ToolTrajectoryHook(SpyCollector())
    _drive_before(hook, _FakeEvent("product_catalog", drop=("cancel_tool",)))
    _drive_before(hook, _FakeEvent("product_catalog", cancel_tool="reason"))
    _drive_before(hook, _FakeEvent("product_catalog", cancel_tool=False))
    assert seen[0] is False
    assert seen[1] == "reason"
    assert seen[2] is False
