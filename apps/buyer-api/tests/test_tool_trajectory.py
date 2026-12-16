"""Tool trajectory / TRACE enrichment tests (Plan 80 BE-1).

Backend legs of ACC-117 (bounded per-call tool_calls on the TRACE,
allowlist exclusions, unchanged chat/poll wire shapes) and ACC-121
(pre-enrichment records without tool_calls list fine). Fake-only:
collector units, fake hook events, fake agent/runner factories, and
the existing chat/worker harnesses. No live strands Agent, AWS, LLM,
or network is involved.
"""

import copy
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from buyer_api.main import (
    _finalize_turn,
    _poll_outcome,
    create_app,
)
from buyer_api.stores import (
    AccountSettings,
    InMemorySessionStore,
    InMemorySettingsStore,
)
from buyer_api.tasks import InMemoryTaskStore
from buyer_api.tool_trajectory import (
    MAX_TOOL_CALLS,
    ToolTrajectoryCollector,
    create_tool_trajectory_hook,
)
from buyer_api.traces import (
    TRACE_TOOL_CALLS_MAX_CHARS,
    DynamoTraceStore,
    InMemoryTraceStore,
)
from buyer_api.turn_runner import (
    StrandsTurnRunner,
    TurnOutcome,
    TurnRequest,
)
from shared_python.in_memory_ledger import InMemoryLedger

SENTINEL = "SENTINEL-SECRET-VALUE"
ENTRY_KEYS = ["seq", "tool", "kind", "outcome", "spend_usdc", "params", "result"]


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
# Classification: paid/free x done/blocked, spends, provisional entries
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tool,cancelled,exception,duration,kind,outcome,spend",
    [
        ("aggregator_coupons", False, None, 1.25, "paid", "done", 0.01),
        ("store_applicable_coupons", False, None, 0.0, "paid", "done", 0.03),
        ("shipping_quotes", False, None, 0.5, "paid", "done", 0.02),
        ("product_catalog", False, None, 1.0, "free", "done", 0.0),
        ("get_checkout_context", False, None, 1.0, "free", "done", 0.0),
        ("commit_offer", False, None, 1.0, "free", "done", 0.0),
        ("aggregator_coupons", True, None, 1.0, "paid", "blocked", 0.0),
        ("aggregator_coupons", "budget-json", None, 1.0, "paid", "blocked", 0.0),
        ("aggregator_coupons", False, RuntimeError("x"), 1.0, "paid", "blocked", 0.0),
        ("aggregator_coupons", False, None, None, "paid", "blocked", 0.0),
        ("product_catalog", False, None, None, "free", "blocked", 0.0),
        ("product_catalog", True, None, 1.0, "free", "blocked", 0.0),
        ("unknown_tool", False, None, 1.0, "free", "done", 0.0),
    ],
)
def test_classification_matrix(tool, cancelled, exception, duration, kind,
                               outcome, spend):
    collector = ToolTrajectoryCollector()
    entry = drive(
        collector, tool, cancelled=cancelled, exception=exception,
        duration=duration, result="r",
    )
    assert list(entry) == ENTRY_KEYS
    expected_result = None if tool == "get_checkout_context" else "r"
    assert entry == {
        "seq": 1, "tool": tool, "kind": kind, "outcome": outcome,
        "spend_usdc": spend, "params": {}, "result": expected_result,
    }
    assert type(entry["spend_usdc"]) is float


def test_provisional_entry_stays_blocked_without_after():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("shipping_quotes", "tu-1", {"store": "s"})
    assert collector.entries() == [{
        "seq": 1, "tool": "shipping_quotes", "kind": "paid",
        "outcome": "blocked", "spend_usdc": 0.0,
        "params": {"store": "s"}, "result": None,
    }]


def test_custom_prices_and_unconvertible_price_is_free():
    collector = ToolTrajectoryCollector(prices={"x_tool": "0.07", "bad": object()})
    assert drive(collector, "x_tool")["spend_usdc"] == 0.07
    bad = drive(collector, "bad")
    assert (bad["kind"], bad["outcome"], bad["spend_usdc"]) == ("free", "done", 0.0)
    # Published defaults are replaced wholesale, not merged.
    assert drive(collector, "aggregator_coupons")["kind"] == "free"


def test_entries_returns_deep_copy():
    collector = ToolTrajectoryCollector()
    drive(collector, "product_catalog", tool_input={"name": "Phone"})
    snapshot = collector.entries()
    snapshot[0]["params"]["name"] = "MUTATED"
    snapshot.append({"seq": 99})
    assert collector.entries()[0]["params"] == {"name": "Phone"}
    assert len(collector.entries()) == 1


# ---------------------------------------------------------------------------
# Pairing: ids, FIFO, duplicate queues, orphans, invalid names, the cap
# ---------------------------------------------------------------------------
def test_pairing_by_interleaved_ids_not_names():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("aggregator_coupons", "tu-1")
    collector.before_tool_call("shipping_quotes", "tu-2")
    collector.after_tool_call("shipping_quotes", "tu-2", duration=1.0, result="ship")
    collector.after_tool_call(
        "aggregator_coupons", "tu-1", exception=RuntimeError("x"), duration=1.0
    )
    entries = collector.entries()
    assert [(e["seq"], e["outcome"], e["result"]) for e in entries] == [
        (1, "blocked", None), (2, "done", "ship"),
    ]


def test_pairing_by_id_uses_entry_tool_for_spend():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("aggregator_coupons", "tu-1")
    collector.after_tool_call("shipping_quotes", "tu-1", duration=1.0, result="r")
    entry = collector.entries()[0]
    assert entry["tool"] == "aggregator_coupons"
    assert entry["spend_usdc"] == 0.01


def test_pairing_fifo_per_name_without_ids():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("shipping_quotes")
    collector.before_tool_call("shipping_quotes")
    collector.after_tool_call("shipping_quotes", duration=1.0, result="first")
    collector.after_tool_call("shipping_quotes", duration=None, result="second")
    assert [(e["outcome"], e["result"]) for e in collector.entries()] == [
        ("done", "first"), ("blocked", "second"),
    ]


def test_pairing_duplicate_id_fifo_queue():
    collector = ToolTrajectoryCollector()
    collector.before_tool_call("aggregator_coupons", "tu-dup", {"product_id": "p1"})
    collector.before_tool_call("aggregator_coupons", "tu-dup", {"product_id": "p2"})
    collector.after_tool_call("aggregator_coupons", "tu-dup", duration=1.0, result="one")
    collector.after_tool_call("aggregator_coupons", "tu-dup", duration=1.0, result="two")
    assert [(e["params"], e["result"]) for e in collector.entries()] == [
        ({"product_id": "p1"}, "one"), ({"product_id": "p2"}, "two"),
    ]


def test_orphan_after_with_id_ignored_and_name_pending_kept():
    collector = ToolTrajectoryCollector()
    collector.after_tool_call("aggregator_coupons", "tu-ghost", duration=1.0)
    assert collector.entries() == []
    collector.before_tool_call("aggregator_coupons")
    # Usable id with nothing pending under it: ignored, no fallback.
    collector.after_tool_call("aggregator_coupons", "tu-other", duration=1.0)
    assert collector.entries()[0]["outcome"] == "blocked"
    collector.after_tool_call("aggregator_coupons", duration=1.0, result="ok")
    assert collector.entries()[0]["outcome"] == "done"


@pytest.mark.parametrize("bad_name", [None, "", 42, 3.5, ["x"], True])
def test_invalid_tool_name_skips_without_consuming_seq(bad_name):
    collector = ToolTrajectoryCollector()
    collector.before_tool_call(bad_name, "tu-1", {"product_id": "p"})
    collector.after_tool_call(bad_name, "tu-1", duration=1.0)
    assert collector.entries() == []
    entry = drive(collector, "product_catalog")
    assert entry["seq"] == 1


def test_cap_64_retains_prefix_and_dropped_call_is_orphan():
    collector = ToolTrajectoryCollector()
    for index in range(1, 71):
        collector.before_tool_call("product_catalog", f"tu-{index}")
    entries = collector.entries()
    assert len(entries) == MAX_TOOL_CALLS == 64
    assert [e["seq"] for e in entries] == list(range(1, 65))
    # The dropped 65th call was never tracked: its after is an orphan.
    collector.after_tool_call("product_catalog", "tu-65", duration=1.0, result="x")
    entries = collector.entries()
    assert len(entries) == 64
    assert entries[-1]["outcome"] == "blocked"
    # The retained tail still pairs normally.
    collector.after_tool_call("product_catalog", "tu-64", duration=1.0, result="last")
    assert collector.entries()[-1]["outcome"] == "done"


# ---------------------------------------------------------------------------
# Params allowlist (ACC-117: customer_profile etc. never recorded)
# ---------------------------------------------------------------------------
def test_allowlist_product_catalog_and_aggregator():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": "p1", "name": "Phone", "brand": "Brand", "store": "Loja",
        "secret": SENTINEL, "customer_profile": {"tier": SENTINEL},
    })
    assert entry["params"] == {
        "product_id": "p1", "name": "Phone", "brand": "Brand", "store": "Loja",
    }
    assert SENTINEL not in compact(collector.entries())
    entry = drive(collector, "aggregator_coupons", tool_input={
        "product_id": "p1", "limit": 5, "store": SENTINEL,
    })
    assert entry["params"] == {"product_id": "p1", "limit": 5}
    assert SENTINEL not in compact(collector.entries())


def test_allowlist_drops_non_scalars_and_decimal():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": "p1", "name": {"nested": 1}, "brand": ["x"],
        "store": Decimal("1.5"),
    })
    assert entry["params"] == {"product_id": "p1"}
    entry = drive(collector, "aggregator_coupons", tool_input={
        "product_id": None, "limit": True,
    })
    assert entry["params"] == {"product_id": None, "limit": True}


def test_allowlist_cart_reduction_and_profile_exclusion():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "store_applicable_coupons", tool_input={
        "store": "Loja", "customer_profile": {"secret": SENTINEL},
        "cart": [
            {"product_id": "p1", "qty": 2, "secret": SENTINEL, "price": 9.9},
            {"product_id": {"bad": 1}, "qty": 1},
            "junk-item",
            42,
            {"qty": 3},
        ],
    })
    assert entry["params"] == {
        "store": "Loja",
        "cart": [{"product_id": "p1", "qty": 2}, {"qty": 1}, {"qty": 3}],
    }
    assert list(entry["params"]["cart"][0]) == ["product_id", "qty"]
    serialized = compact(collector.entries())
    assert SENTINEL not in serialized
    assert "customer_profile" not in serialized


def test_allowlist_shipping_cart_rules():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "postal_code": "01310-000", "cart": "not-a-list",
    })
    assert entry["params"] == {"store": "Loja", "postal_code": "01310-000"}
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "postal_code": "01310-000", "cart": [],
    })
    assert entry["params"] == {
        "store": "Loja", "postal_code": "01310-000", "cart": [],
    }
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "cart": [{"product_id": "p", "qty": 1, "x": SENTINEL}],
    })
    assert entry["params"] == {"store": "Loja", "cart": [{"product_id": "p", "qty": 1}]}


def test_allowlist_commit_nesting_atomic():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "commit_offer", tool_input={
        "commit": {
            "store": "Loja", "product_id": "p1", "coupon_code": "CODE",
            "secret": SENTINEL,
        },
        "extra": SENTINEL,
    })
    assert entry["params"] == {
        "commit": {"store": "Loja", "product_id": "p1", "coupon_code": "CODE"},
    }
    assert SENTINEL not in compact(collector.entries())
    entry = drive(collector, "commit_offer", tool_input={"commit": "junk"})
    assert entry["params"] == {}
    entry = drive(collector, "commit_offer", tool_input={})
    assert entry["params"] == {}
    entry = drive(collector, "commit_offer", tool_input={
        "commit": {"store": "Loja", "coupon_code": {"bad": 1}},
    })
    assert entry["params"] == {"commit": {"store": "Loja"}}


@pytest.mark.parametrize(
    "tool", ["get_checkout_context", "clear_product_lock", "unknown_tool"]
)
def test_allowlist_empty_for_context_lock_and_unknown(tool):
    collector = ToolTrajectoryCollector()
    entry = drive(collector, tool, tool_input={
        "product_id": "p1", "store": "Loja", "customer_profile": {"a": SENTINEL},
    })
    assert entry["params"] == {}
    assert SENTINEL not in compact(collector.entries())


@pytest.mark.parametrize("bad_input", [None, "junk", [1, 2], 42])
def test_allowlist_non_dict_input_is_empty(bad_input):
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input=bad_input)
    assert entry["params"] == {}


def test_exploding_tool_input_degrades_params_but_records_entry():
    class ExplodingDict(dict):
        def __contains__(self, key):
            raise RuntimeError(SENTINEL)

    collector = ToolTrajectoryCollector()
    collector.before_tool_call("product_catalog", "tu-1", ExplodingDict())
    collector.after_tool_call("product_catalog", "tu-1", duration=1.0)
    entries = collector.entries()
    assert len(entries) == 1
    assert entries[0]["params"] == {}
    assert entries[0]["outcome"] == "done"


# ---------------------------------------------------------------------------
# Params bound: serialized <= 250, sequential admission
# ---------------------------------------------------------------------------
def test_params_bound_exactly_250_admitted_251_omitted():
    overhead = len(compact({"product_id": ""}))
    exact = "x" * (250 - overhead)
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={"product_id": exact})
    assert entry["params"] == {"product_id": exact}
    assert len(compact(entry["params"])) == 250
    over = "x" * (251 - overhead)
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={"product_id": over})
    assert entry["params"] == {}


def test_params_bound_continues_after_omission():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "product_catalog", tool_input={
        "product_id": "x" * 300, "name": "Phone", "brand": "Brand",
        "store": "Loja",
    })
    assert entry["params"] == {"name": "Phone", "brand": "Brand", "store": "Loja"}
    assert len(compact(entry["params"])) <= 250


def test_params_bound_cart_item_by_item():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "shipping_quotes", tool_input={
        "store": "Loja", "postal_code": "01310-000",
        "cart": [
            {"product_id": "x" * 300, "qty": 1},
            {"product_id": "p2", "qty": 1},
        ],
    })
    assert entry["params"] == {
        "store": "Loja", "postal_code": "01310-000",
        "cart": [{"product_id": "p2", "qty": 1}],
    }
    assert len(compact(entry["params"])) <= 250


def test_params_bound_commit_oversize_omits_whole_key():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "commit_offer", tool_input={
        "commit": {"store": "x" * 300, "product_id": "p1"},
    })
    assert entry["params"] == {}


# ---------------------------------------------------------------------------
# Result bound (ACC-117: get_checkout_context result never recorded)
# ---------------------------------------------------------------------------
def test_result_dict_compact_prefix_500():
    collector = ToolTrajectoryCollector()
    result = {"coupons": [{"code": "C" * 600}], "total": 3}
    entry = drive(collector, "aggregator_coupons", result=result)
    assert entry["result"] == compact(result)[:500]
    assert len(entry["result"]) == 500
    assert '", "' not in entry["result"][:50]


def test_result_str_raw_prefix_and_exact_boundary():
    collector = ToolTrajectoryCollector()
    entry = drive(collector, "clear_product_lock", result="y" * 600)
    assert entry["result"] == "y" * 500
    entry = drive(collector, "clear_product_lock", result="z" * 500)
    assert entry["result"] == "z" * 500
    entry = drive(collector, "commit_offer", result="Committed: p1")
    assert entry["result"] == "Committed: p1"


def test_result_unserializable_and_none_become_none():
    collector = ToolTrajectoryCollector()
    assert drive(collector, "aggregator_coupons", result=object())["result"] is None
    assert drive(collector, "aggregator_coupons", result={1, 2})["result"] is None
    circular = {}
    circular["self"] = circular
    assert drive(collector, "aggregator_coupons", result=circular)["result"] is None
    assert drive(collector, "aggregator_coupons", result=None)["result"] is None


def test_result_get_checkout_context_always_none_no_leak():
    collector = ToolTrajectoryCollector()
    profile = {"customer_profile": {"name": SENTINEL}, "postal_code": SENTINEL}
    entry = drive(
        collector, "get_checkout_context",
        tool_input={"customer_profile": profile}, result={
            "postal_code": SENTINEL, "customer_profile": {"name": SENTINEL},
        },
    )
    assert entry["result"] is None
    assert entry["params"] == {}
    assert SENTINEL not in compact(collector.entries())


# ---------------------------------------------------------------------------
# Strands adapter fake events
# ---------------------------------------------------------------------------
class FakeEvent:
    def __init__(self, tool="product_catalog", *, tool_use_id="tu-9",
                 tool_input=None, cancel_tool=False, exception=None,
                 duration=1.0, result=None, drop=(), exploding_result=False,
                 exploding_tool_use=False):
        self._tool_use = {
            "name": tool, "toolUseId": tool_use_id,
            "input": tool_input if tool_input is not None else {"name": "Phone"},
        }
        self.cancel_tool = cancel_tool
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
    def result(self):
        if self._exploding_result:
            raise RuntimeError(SENTINEL)
        return self._result


def registry_callbacks(hook):
    registered = {}

    class Registry:
        def add_callback(self, event_type, callback):
            registered[event_type] = callback

    hook.register_hooks(Registry())
    return registered


def drive_before(hook, event):
    from strands.hooks.events import BeforeToolCallEvent

    return registry_callbacks(hook)[BeforeToolCallEvent](event)


def drive_after(hook, event):
    from strands.hooks.events import AfterToolCallEvent

    return registry_callbacks(hook)[AfterToolCallEvent](event)


def test_adapter_registers_before_and_after_only():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    hook = create_tool_trajectory_hook(ToolTrajectoryCollector())
    registered = registry_callbacks(hook)
    assert set(registered) == {BeforeToolCallEvent, AfterToolCallEvent}
    assert registered[BeforeToolCallEvent].__self__ is hook
    assert registered[AfterToolCallEvent].__self__ is hook
    assert isinstance(hook.collector, ToolTrajectoryCollector)


def test_adapter_before_after_happy_path_uses_input_and_result():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    drive_before(hook, FakeEvent(
        "product_catalog", tool_input={"name": "Phone", "secret": SENTINEL},
    ))
    drive_after(hook, FakeEvent(
        "product_catalog", result={"items": [1, 2]}, duration=0.25,
    ))
    assert collector.entries() == [{
        "seq": 1, "tool": "product_catalog", "kind": "free", "outcome": "done",
        "spend_usdc": 0.0, "params": {"name": "Phone"}, "result": '{"items":[1,2]}',
    }]


def test_adapter_missing_cancel_tool_attr_defaults_not_cancelled():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    drive_before(hook, FakeEvent("aggregator_coupons", drop=("cancel_tool",)))
    drive_after(hook, FakeEvent("aggregator_coupons", duration=1.0))
    entry = collector.entries()[0]
    assert entry["outcome"] == "done"
    assert entry["spend_usdc"] == 0.01


def test_adapter_cancelled_truthy_stays_blocked_after_clean_after():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    drive_before(hook, FakeEvent("aggregator_coupons", cancel_tool='{"blocked":1}'))
    drive_after(hook, FakeEvent("aggregator_coupons", duration=1.0, result="r"))
    entry = collector.entries()[0]
    assert (entry["outcome"], entry["spend_usdc"]) == ("blocked", 0.0)


def test_adapter_exploding_result_still_finalizes_outcome():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    drive_before(hook, FakeEvent("shipping_quotes"))
    drive_after(hook, FakeEvent(
        "shipping_quotes", duration=1.0, exploding_result=True,
    ))
    entry = collector.entries()[0]
    assert entry["outcome"] == "done"
    assert entry["spend_usdc"] == 0.02
    assert entry["result"] is None


def test_adapter_missing_duration_attr_is_blocked():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    drive_before(hook, FakeEvent("shipping_quotes"))
    drive_after(hook, FakeEvent("shipping_quotes", drop=("duration",)))
    assert collector.entries()[0]["outcome"] == "blocked"


def test_adapter_exploding_event_never_raises():
    collector = ToolTrajectoryCollector()
    hook = create_tool_trajectory_hook(collector)
    assert drive_before(hook, FakeEvent(exploding_tool_use=True)) is None
    assert drive_after(hook, FakeEvent(exploding_tool_use=True)) is None
    assert collector.entries() == []


def test_tool_trajectory_import_light_fresh_interpreter():
    repo_root = Path(__file__).resolve().parents[3]
    code = (
        "import sys, buyer_api.tool_trajectory;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=str(repo_root),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr


# ---------------------------------------------------------------------------
# build_agent wiring (mirror test_progress CountingAgent pattern)
# ---------------------------------------------------------------------------
def _build_with_hooks(monkeypatch, **build_kwargs):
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
    agent_module.build_agent(
        object(), model=object(), profile="public_only", **build_kwargs
    )
    assert len(constructed) == 1
    return constructed[0]["hooks"], trajectory_calls, (
        BudgetGuardCls, ProgressHook, ToolTrajectoryHook,
    )


def test_build_agent_trajectory_hook_present_iff_collector(monkeypatch):
    collector = ToolTrajectoryCollector()
    sink = SimpleNamespace()
    hooks, calls, classes = _build_with_hooks(monkeypatch)
    assert len(hooks) == 1 and isinstance(hooks[0], classes[0])
    assert calls == []

    hooks, calls, classes = _build_with_hooks(
        monkeypatch, tool_trajectory=collector
    )
    assert len(hooks) == 2
    assert isinstance(hooks[0], classes[0])
    assert isinstance(hooks[1], classes[2])
    assert hooks[1].collector is collector
    assert calls == [collector]

    hooks, calls, classes = _build_with_hooks(
        monkeypatch, progress=sink, tool_trajectory=collector
    )
    assert len(hooks) == 3
    assert isinstance(hooks[0], classes[0])
    assert isinstance(hooks[1], classes[1])
    assert isinstance(hooks[2], classes[2])  # trajectory after budget+progress
    assert hooks[1].emitter is sink
    assert hooks[2].collector is collector
    assert calls == [collector]


# ---------------------------------------------------------------------------
# StrandsTurnRunner pass-through + outcome snapshot
# ---------------------------------------------------------------------------
class FakeResult:
    def __init__(self, text="assistant reply"):
        self._text = text

    def __str__(self):
        return self._text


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


def test_runner_passes_trajectory_only_when_set():
    runner, calls = make_runner(FakeFactoryAgent())
    outcome = runner.run(make_turn_request())
    assert "tool_trajectory" not in calls[0]
    assert set(calls[0]) == {"ledger", "profile", "state", "paid_tools"}
    assert outcome.tool_calls == []

    calls.clear()
    duck = SimpleNamespace(
        message="m", invocation_state={"user_id": "u"},
        ledger=object(), agent_state={},
    )
    outcome = runner.run(duck)
    assert "tool_trajectory" not in calls[0]
    assert outcome.tool_calls == []


def test_runner_outcome_snapshot_is_deep_copy_of_collector():
    collector = ToolTrajectoryCollector()
    holder = {}

    def feed():
        drive(
            holder["collector"], "aggregator_coupons",
            tool_input={"product_id": "p1"}, result={"coupons": []},
        )

    holder["collector"] = collector
    runner, calls = make_runner(FakeFactoryAgent(on_call=feed))
    outcome = runner.run(make_turn_request(tool_trajectory=collector))
    assert calls[0]["tool_trajectory"] is collector
    assert outcome.tool_calls == collector.entries()
    assert outcome.tool_calls == [paid_entry() | {"result": '{"coupons":[]}'}]
    # Deep copy: later collector/outcome mutations do not cross over.
    outcome.tool_calls[0]["params"]["product_id"] = "MUTATED"
    drive(collector, "product_catalog")
    assert collector.entries()[0]["params"] == {"product_id": "p1"}
    assert len(outcome.tool_calls) == 1


def test_runner_snapshot_exploding_or_missing_entries_is_empty():
    runner, calls = make_runner(FakeFactoryAgent())

    class ExplodingCollector:
        def entries(self):
            raise RuntimeError(SENTINEL)

    outcome = runner.run(make_turn_request(tool_trajectory=ExplodingCollector()))
    assert calls[-1]["tool_trajectory"] is not None
    assert outcome.tool_calls == []

    outcome = runner.run(make_turn_request(tool_trajectory=object()))
    assert outcome.tool_calls == []


# ---------------------------------------------------------------------------
# _finalize_turn payload semantics
# ---------------------------------------------------------------------------
def _finalize(ledger, traces, outcome, **kwargs):
    return _finalize_turn(
        ledger, traces, task_id="task-fin", user_id="user-a",
        cap_usdc=0.05, outcome=outcome, **kwargs,
    )


def test_finalize_payload_verbatim_beats_outcome():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    traces = InMemoryTraceStore()
    payload = [{"seq": 99, "tool": "payload_tool"}]
    outcome = TurnOutcome(text="ok", tool_calls=[paid_entry()])
    spend = _finalize(ledger, traces, outcome, tool_calls_payload=payload)
    assert spend == 0.0
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["tool_calls"] == payload
    # Empty list is verbatim too (distinct from None).
    traces2 = InMemoryTraceStore()
    _finalize(ledger, traces2, outcome, tool_calls_payload=[])
    assert traces2.list_traces(user_id="user-a", limit=10)[0]["tool_calls"] == []


def test_finalize_none_computes_from_outcome_and_missing_attr_empty():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(text="ok", tool_calls=[paid_entry()])
    _finalize(ledger, traces, outcome)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert set(recorded[0]) == {
        "task_id", "user_id", "created_at", "status", "cap_usdc",
        "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    # _finalize_turn without session_id: key stays absent (legacy shape).
    assert "session_id" not in recorded[0]

    traces2 = InMemoryTraceStore()
    bare = SimpleNamespace(
        status="completed", commits=[], blocked=[], unsettled=[],
    )
    _finalize(ledger, traces2, bare)
    recorded2 = traces2.list_traces(user_id="user-a", limit=10)
    assert recorded2[0]["tool_calls"] == []


# ---------------------------------------------------------------------------
# Sync /chat end-to-end (ACC-117: chat response unchanged)
# ---------------------------------------------------------------------------
TOKENS = {"token-a": {"sub": "user-a", "token_use": "id"}}
AUTH_A = {"Authorization": "Bearer token-a"}


def fake_verify(token):
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class FeedingRunner:
    """Feeds the request collector, then returns its snapshot as outcome."""

    def __init__(self):
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        drive(
            request.tool_trajectory, "product_catalog",
            tool_input={"name": "Phone"}, result={"items": []},
        )
        drive(
            request.tool_trajectory, "aggregator_coupons",
            tool_input={"product_id": "p1"}, result={"coupons": []},
        )
        return TurnOutcome(
            text="ok", tool_calls=request.tool_trajectory.entries(),
        )


def test_sync_chat_trace_carries_tool_calls_response_unchanged():
    traces = InMemoryTraceStore()
    sessions = InMemorySessionStore()
    runner = FeedingRunner()
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        session_store=sessions,
        ledger=InMemoryLedger(),
        turn_runner=runner,
        trace_store=traces,
    )
    client = TestClient(app)
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"task_id", "session_id", "status", "outcome"}
    assert set(body["outcome"]) == {"text", "clarification", "commits", "blocked"}
    assert runner.requests[0].tool_trajectory is not None

    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert len(recorded) == 1
    assert [e["tool"] for e in recorded[0]["tool_calls"]] == [
        "product_catalog", "aggregator_coupons",
    ]
    assert recorded[0]["tool_calls"][1]["spend_usdc"] == 0.01

    session = sessions.get(body["session_id"])
    assistant = session.history[-1]
    assert set(assistant) == {
        "role", "content", "status", "clarification",
        "task_id", "commits", "blocked",
    }
    # Poll outcome stays exactly four keys even with tool_calls stored.
    poll = _poll_outcome({
        "text": "ok", "clarification": None, "commits": [], "blocked": [],
        "tool_calls": recorded[0]["tool_calls"],
    })
    assert poll == {
        "text": "ok", "clarification": None, "commits": [], "blocked": [],
    }


# ---------------------------------------------------------------------------
# Worker pass-through (success, exception, deadline, unavailable, reap)
# ---------------------------------------------------------------------------
T0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
T0_ISO = T0.isoformat()


class WorkerRunner:
    def __init__(self, *, error=None, advance_mono=None, mono=None):
        self.error = error
        self.advance_mono = advance_mono
        self.mono = mono
        self.requests = []
        self.calls = 0

    def run(self, request):
        self.calls += 1
        self.requests.append(request)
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


def make_worker_stack(runner, *, mono=None, with_session=True):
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
    return worker, tasks, traces, mono


def worker_event():
    return {"Records": [{"body": json.dumps({"task_id": "task-w"})} ]}


def test_worker_success_trace_carries_outcome_tool_calls():
    runner = WorkerRunner()
    worker, tasks, traces, _mono = make_worker_stack(runner)
    result = worker.handle(worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "completed"}]
    request = runner.requests[0]
    assert request.tool_trajectory is not None
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["tool_calls"] == [paid_entry()]
    task = tasks.get("task-w")
    assert set(task["outcome"]) == {
        "text", "clarification", "commits", "blocked", "status",
    }


def test_worker_runner_exception_failed_trace_carries_collector():
    runner = WorkerRunner(error=RuntimeError("secret-boom"))
    worker, _tasks, traces, _mono = make_worker_stack(runner)
    result = worker.handle(worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    recorded = traces.list_traces(user_id=None, limit=10)
    assert len(recorded) == 1
    assert recorded[0]["status"] == "failed"
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


def test_worker_deadline_failed_trace_carries_collector():
    mono = [1000.0]
    runner = WorkerRunner(advance_mono=241.0, mono=mono)
    worker, _tasks, traces, _m = make_worker_stack(runner, mono=mono)
    result = worker.handle(worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    recorded = traces.list_traces(user_id=None, limit=10)
    assert recorded[0]["blocked"] == [{"blocked": "deadline"}]
    assert recorded[0]["tool_calls"] == [paid_entry()]
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


def test_worker_session_unavailable_failed_trace_empty_tool_calls():
    runner = WorkerRunner()
    worker, _tasks, traces, _mono = make_worker_stack(
        runner, with_session=False
    )
    result = worker.handle(worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    assert runner.calls == 0
    recorded = traces.list_traces(user_id=None, limit=10)
    assert len(recorded) == 1
    assert recorded[0]["tool_calls"] == []
    assert set(recorded[0]) == {
        "task_id", "user_id", "session_id", "created_at", "status", "cap_usdc",
        "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    assert recorded[0]["session_id"] == "missing-session"


def test_worker_reap_failed_trace_empty_tool_calls():
    runner = WorkerRunner()
    stale_worker, _tasks, traces2, _m = make_worker_stack(runner)
    claim = stale_worker.task_store.claim(
        "task-w", now_iso=T0_ISO,
        stale_before_iso="2026-12-14T11:00:00+00:00",
    )
    assert claim == "claimed"
    stale_worker.now_fn = lambda: T0 + timedelta(seconds=720)
    result = stale_worker.handle(worker_event(), None)
    assert result["results"] == [{"task_id": "task-w", "status": "failed"}]
    assert runner.calls == 0
    recorded = traces2.list_traces(user_id=None, limit=10)
    assert len(recorded) == 1
    assert recorded[0]["tool_calls"] == []
    assert recorded[0]["session_id"] == _tasks.get("task-w")["session_id"]


# ---------------------------------------------------------------------------
# Trace stores: round-trip, legacy tolerance (ACC-121), fragment bound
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


def test_inmemory_tool_calls_round_trip_and_copy_isolation():
    store = InMemoryTraceStore()
    trace = base_trace(tool_calls=[paid_entry()])
    store.record(trace)
    trace["tool_calls"][0]["params"]["product_id"] = "MUTATED"
    listed = store.list_traces(user_id="user-a", limit=10)
    assert listed[0]["tool_calls"] == [paid_entry()]


def test_inmemory_legacy_record_without_tool_calls_lists_fine():
    store = InMemoryTraceStore()
    store.record(base_trace())
    listed = store.list_traces(user_id="user-a", limit=10)
    assert "tool_calls" not in listed[0]
    assert set(listed[0]) == {
        "task_id", "user_id", "created_at", "status", "cap_usdc",
        "spend_total_usdc", "commits", "blocked",
    }


@pytest.mark.parametrize("bad", ["junk", {"a": 1}, 42, None])
def test_inmemory_non_list_tool_calls_degrades_empty(bad):
    store = InMemoryTraceStore()
    store.record(base_trace(tool_calls=bad))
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


def test_inmemory_oversize_fragment_tail_dropped_prefix_kept():
    entries = oversize_entries()
    assert len(compact(entries)) > TRACE_TOOL_CALLS_MAX_CHARS
    store = InMemoryTraceStore()
    store.record(base_trace(tool_calls=copy.deepcopy(entries)))
    listed = store.list_traces(user_id="user-a", limit=10)
    kept = listed[0]["tool_calls"]
    assert 0 < len(kept) < len(entries)
    assert len(compact(kept)) <= TRACE_TOOL_CALLS_MAX_CHARS
    assert kept == entries[: len(kept)]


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


def test_dynamo_tool_calls_numbers_round_trip():
    table = FakeTable()
    store = DynamoTraceStore(table)
    entry = paid_entry() | {"params": {"product_id": "p1", "limit": 3,
                                       "flag": True}}
    store.record(base_trace(tool_calls=[entry]))
    item = table.put_calls[0]["Item"]
    stored_entry = item["tool_calls"][0]
    assert stored_entry["seq"] == Decimal(1)
    assert stored_entry["spend_usdc"] == Decimal("0.01")
    assert stored_entry["params"]["limit"] == Decimal(3)
    assert stored_entry["params"]["flag"] is True

    # Read back through a scan page carrying the stored item.
    read_table = FakeTable(pages=[{"Items": [item]}])
    listed = DynamoTraceStore(read_table).list_traces(user_id="user-a", limit=10)
    assert listed[0]["tool_calls"] == [{
        "seq": 1.0, "tool": "aggregator_coupons", "kind": "paid",
        "outcome": "done", "spend_usdc": 0.01,
        "params": {"product_id": "p1", "limit": 3.0, "flag": True},
        "result": '{"coupons":[]}',
    }]


def test_dynamo_legacy_and_non_list_tool_calls():
    table = FakeTable()
    DynamoTraceStore(table).record(base_trace())
    assert "tool_calls" not in table.put_calls[0]["Item"]

    table2 = FakeTable()
    DynamoTraceStore(table2).record(base_trace(tool_calls="junk"))
    assert table2.put_calls[0]["Item"]["tool_calls"] == []


def test_dynamo_oversize_fragment_tail_dropped_prefix_kept():
    entries = oversize_entries()
    table = FakeTable()
    DynamoTraceStore(table).record(
        base_trace(tool_calls=copy.deepcopy(entries))
    )
    stored = table.put_calls[0]["Item"]["tool_calls"]
    # Numbers are Decimals in the stored item; compare via _from shape.
    def as_float(value):
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, dict):
            return {k: as_float(v) for k, v in value.items()}
        if isinstance(value, list):
            return [as_float(v) for v in value]
        return value

    kept = as_float(stored)
    assert 0 < len(kept) < len(entries)
    assert kept == entries[: len(kept)]
    # The bound applies to the pre-conversion serialization (seq ints);
    # the float read-back shapes serialize slightly longer.
    assert len(compact(entries[: len(kept)])) <= TRACE_TOOL_CALLS_MAX_CHARS
    assert len(compact(entries[: len(kept) + 1])) > TRACE_TOOL_CALLS_MAX_CHARS
