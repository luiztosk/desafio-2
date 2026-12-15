"""Mutation-hardening tests for ranking-totals comparison logic.

Pins plausible survivors in the comparison capture/join
(``tool_trajectory``), the turn-runner snapshot
(``turn_runner._comparison_snapshot`` / ``_committed_store``), and the
``_finalize_turn`` attach semantics (``main._comparison_value``) that
``apps/buyer-api/tests/test_ranking_totals_verify.py`` does not reach:
int (non-float) numerics, cent rounding of joined totals, exactly-two
comparability, name-ordered tie sorting against insertion order,
last-observation-wins (and failed-call non-overwrite), top-level vs
content payload precedence in the strands unwrap, empty/non-dict
results capturing nothing, first-standard shipping selection, invalid
store keys, and empty-dict / non-dict comparison carriage through the
runner and the finalizer. Fake-only; no strands Agent, AWS, or network.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from buyer_api.main import _comparison_value, _finalize_turn
from buyer_api.stores import AccountSettings
from buyer_api.tool_trajectory import (
    ToolTrajectoryCollector,
    _entry_store,
    _joined_total,
    _numeric,
    build_comparison,
)
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import (
    StrandsTurnRunner,
    TurnOutcome,
    TurnRequest,
    _committed_store,
    _comparison_snapshot,
)
from buyer_api.worker import ChatTaskWorker
from shared_python.in_memory_ledger import InMemoryLedger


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


def drive_shipping(collector, store, standard, *, payload_store=True, **kwargs):
    result = {"options": [{"method": "standard", "cost": standard}]}
    if payload_store:
        result = {"store": store, **result}
    return drive(
        collector, "shipping_quotes",
        tool_input={"store": store}, result=result, **kwargs,
    )


def complete_store(collector, store, exact, shipping):
    drive_exact(collector, store, exact)
    drive_shipping(collector, store, shipping)


# ---------------------------------------------------------------------------
# Int numerics and cent rounding of joined totals
# ---------------------------------------------------------------------------
def test_int_exact_and_int_shipping_totals_via_collector():
    collector = ToolTrajectoryCollector()
    complete_store(collector, "a_store", 100, 10)
    complete_store(collector, "b_store", 90, 5)
    assert collector.comparison() == {
        "stores": [
            {"store": "b_store", "total": 95.0},
            {"store": "a_store", "total": 110.0},
        ],
        "best_store": "b_store",
        "best_total": 95.0,
        "winner_mismatch": False,
    }


def test_build_comparison_accepts_int_and_mixed_numerics():
    comparison = build_comparison(
        {"a_store": 100, "b_store": 90.5},
        {"a_store": 10.0, "b_store": 5},
    )
    assert comparison["stores"] == [
        {"store": "b_store", "total": 95.5},
        {"store": "a_store", "total": 110.0},
    ]
    assert comparison["best_store"] == "b_store"


def test_joined_totals_rounded_to_cents():
    # 10.005 rounds to 10.01 (unrounded sum would expose 10.005);
    # 0.1 + 0.2 = 0.30000000000000004 unrounded, 0.3 rounded.
    collector = ToolTrajectoryCollector()
    complete_store(collector, "a_store", 10.005, 0)
    complete_store(collector, "b_store", 20, 1)
    comparison = collector.comparison()
    assert comparison["stores"] == [
        {"store": "a_store", "total": 10.01},
        {"store": "b_store", "total": 21.0},
    ]
    direct = build_comparison(
        {"a_store": 0.1, "b_store": 1.0},
        {"a_store": 0.2, "b_store": 1.0},
    )
    assert direct["stores"][0] == {"store": "a_store", "total": 0.3}


def test_exactly_two_joined_stores_are_comparable():
    comparison = build_comparison(
        {"a_store": 50.0, "b_store": 60.0},
        {"a_store": 1.0, "b_store": 1.0},
    )
    assert comparison is not None
    assert [entry["store"] for entry in comparison["stores"]] == [
        "a_store", "b_store",
    ]
    assert comparison["best_store"] == "a_store"
    assert comparison["best_total"] == 51.0


def test_equal_totals_sorted_by_store_name_not_insertion_order():
    # Insertion is reverse-alphabetical; a total-only stable sort would
    # keep c, b, a. The (total, store) key must yield a, b, c.
    comparison = build_comparison(
        {"c_store": 100.0, "b_store": 100.0, "a_store": 100.0},
        {"c_store": 10.0, "b_store": 10.0, "a_store": 10.0},
    )
    assert [entry["store"] for entry in comparison["stores"]] == [
        "a_store", "b_store", "c_store",
    ]
    assert comparison["best_store"] == "a_store"
    assert comparison["best_total"] == 110.0


# ---------------------------------------------------------------------------
# Last observation wins; failed calls must not overwrite good captures
# ---------------------------------------------------------------------------
def test_last_exact_observation_wins_per_store():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", 100.0)
    drive_exact(collector, "a_store", 999.0)
    drive_shipping(collector, "a_store", 10.0)
    complete_store(collector, "b_store", 100.0, 10.0)
    assert collector.comparison()["stores"] == [
        {"store": "b_store", "total": 110.0},
        {"store": "a_store", "total": 1009.0},
    ]


def test_last_shipping_observation_wins_per_store():
    collector = ToolTrajectoryCollector()
    drive_shipping(collector, "a_store", 10.0)
    drive_shipping(collector, "a_store", 99.0)
    drive_exact(collector, "a_store", 100.0)
    complete_store(collector, "b_store", 100.0, 10.0)
    assert collector.comparison()["stores"] == [
        {"store": "b_store", "total": 110.0},
        {"store": "a_store", "total": 199.0},
    ]


def test_failed_later_call_does_not_overwrite_good_capture():
    collector = ToolTrajectoryCollector()
    complete_store(collector, "a_store", 100.0, 10.0)
    drive_exact(collector, "a_store", 999.0, cancelled=True)
    drive_shipping(collector, "a_store", 999.0, exception=RuntimeError("boom"))
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"] == [
        {"store": "a_store", "total": 110.0},
        {"store": "b_store", "total": 210.0},
    ]


# ---------------------------------------------------------------------------
# Strands unwrap precedence and empty/non-dict results
# ---------------------------------------------------------------------------
def test_top_level_payload_wins_over_content_json():
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "a_store"},
        result={
            "subtotal_after_discount": 111.0,
            "content": [{"json": {"subtotal_after_discount": 222.0}}],
        },
    )
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={
            "store": "a_store",
            "options": [{"method": "standard", "cost": 10.0}],
            "content": [{"json": {
                "store": "a_store",
                "options": [{"method": "standard", "cost": 99.0}],
            }}],
        },
    )
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"] == [
        {"store": "a_store", "total": 121.0},
        {"store": "b_store", "total": 210.0},
    ]


def test_content_skips_non_json_items_to_later_json_item():
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "a_store"},
        result={"content": [
            "junk",
            {"json": "not-a-dict"},
            {"json": [1, 2]},
            {"text": "ignore-me"},
            {"json": {"subtotal_after_discount": 100.0}},
        ]},
    )
    drive_shipping(collector, "a_store", 10.0)
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"][0] == {
        "store": "a_store", "total": 110.0,
    }


@pytest.mark.parametrize(
    "content",
    [
        [],
        [{"text": "x"}],
        [{"json": 123}],
        [{"json": None}],
        "junk",
        {"json": {"subtotal_after_discount": 100.0}},
    ],
)
def test_empty_or_jsonless_content_captures_no_exact(content):
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "a_store"},
        result={"content": content},
    )
    drive_shipping(collector, "a_store", 10.0)
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison() is None


@pytest.mark.parametrize("bad_result", [None, "junk", [1, 2], 42, 4.5])
def test_non_dict_result_captures_no_exact(bad_result):
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input={"store": "a_store"},
        result=bad_result,
    )
    drive_shipping(collector, "a_store", 10.0)
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison() is None


# ---------------------------------------------------------------------------
# Store resolution and standard-shipping selection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tool_input", [None, {}, {"store": ""}, {"store": 123}, {"store": None}],
)
def test_exact_without_valid_params_store_captures_nothing(tool_input):
    collector = ToolTrajectoryCollector()
    drive(
        collector, "store_applicable_coupons",
        tool_input=tool_input,
        result={"subtotal_after_discount": 100.0},
    )
    drive_shipping(collector, "a_store", 10.0)
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison() is None


def test_first_standard_option_wins_and_junk_options_skipped():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={
            "store": "a_store",
            "options": [
                "junk",
                {"method": "express", "cost": 1.0},
                {"method": "standard", "cost": 10.0},
                {"method": "standard", "cost": 99.0},
            ],
        },
    )
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"][0] == {
        "store": "a_store", "total": 110.0,
    }


@pytest.mark.parametrize(
    "options", [None, {"method": "standard", "cost": 10.0}, "standard", 10.0],
)
def test_shipping_options_not_a_list_captures_nothing(options):
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={"store": "a_store", "options": options},
    )
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison() is None


def test_shipping_empty_payload_store_falls_back_to_params():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={
            "store": "",
            "options": [{"method": "standard", "cost": 10.0}],
        },
    )
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"][0] == {
        "store": "a_store", "total": 110.0,
    }


def test_shipping_content_json_without_store_falls_back_to_params():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={"content": [{"json": {
            "options": [{"method": "standard", "cost": 10.0}],
        }}]},
    )
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison()["stores"][0] == {
        "store": "a_store", "total": 110.0,
    }


def test_build_comparison_rejects_empty_and_non_str_store_keys():
    assert build_comparison(
        {"": 100.0, "b_store": 100.0},
        {"": 1.0, "b_store": 1.0},
    ) is None
    assert build_comparison(
        {123: 100.0, "b_store": 100.0},
        {123: 1.0, "b_store": 1.0},
    ) is None


# ---------------------------------------------------------------------------
# Turn runner snapshot: empty dict preserved, non-dict rejected,
# committed-store coercion
# ---------------------------------------------------------------------------
class FakeResult:
    def __str__(self):
        return "assistant reply"


class FakeFactoryAgent:
    def __call__(self, *args, **kwargs):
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


def make_runner():
    def factory(**kwargs):
        return FakeFactoryAgent()

    return StrandsTurnRunner(agent_factory=factory)


class FakeComparisonCollector:
    def __init__(self, result):
        self._result = result
        self.seen = []

    def entries(self):
        return []

    def comparison(self, committed_store=None):
        self.seen.append(committed_store)
        return self._result


def test_runner_comparison_empty_dict_is_preserved():
    collector = FakeComparisonCollector({})
    outcome = make_runner().run(make_turn_request(tool_trajectory=collector))
    assert outcome.comparison == {}
    assert outcome.comparison is not None


@pytest.mark.parametrize("bad_result", [[], ["x"], 0, 123, "junk", False])
def test_runner_comparison_non_dict_results_are_none(bad_result):
    collector = FakeComparisonCollector(bad_result)
    outcome = make_runner().run(make_turn_request(tool_trajectory=collector))
    assert outcome.comparison is None


def test_runner_comparison_non_callable_seam_is_none():
    collector = SimpleNamespace(entries=list, comparison=42)
    outcome = make_runner().run(make_turn_request(tool_trajectory=collector))
    assert outcome.comparison is None


@pytest.mark.parametrize("locked_store", [""])
def test_runner_committed_store_empty_passes_none(locked_store):
    collector = FakeComparisonCollector({"best_store": "a_store"})
    outcome = make_runner().run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": locked_store,
            "coupon_code": None,
        },
    ))
    assert collector.seen == [None]
    assert outcome.comparison == {"best_store": "a_store"}


# ---------------------------------------------------------------------------
# _comparison_value and _finalize_turn attach semantics
# ---------------------------------------------------------------------------
def test_comparison_value_explicit_payload_verbatim_even_when_falsy():
    outcome = SimpleNamespace(comparison={"from_outcome": True})
    explicit_empty: dict = {}
    assert _comparison_value(outcome, explicit_empty) is explicit_empty
    explicit_list: list = []
    assert _comparison_value(outcome, explicit_list) is explicit_list
    assert _comparison_value(outcome, 0) == 0


def test_comparison_value_none_falls_back_to_outcome_dict_only():
    outcome_dict: dict = {}
    outcome = SimpleNamespace(comparison=outcome_dict)
    assert _comparison_value(outcome, None) is outcome_dict
    assert _comparison_value(SimpleNamespace(comparison="junk"), None) is None
    assert _comparison_value(SimpleNamespace(comparison=[]), None) is None
    assert _comparison_value(SimpleNamespace(comparison=123), None) is None
    assert _comparison_value(SimpleNamespace(), None) is None


def _finalize(traces, outcome, **kwargs):
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin", 0.05)
    return _finalize_turn(
        ledger, traces, task_id="task-fin", user_id="user-a",
        cap_usdc=0.05, outcome=outcome, **kwargs,
    )


def test_finalize_explicit_empty_dict_payload_attached_verbatim():
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(
        text="ok",
        comparison={"best_store": "outcome_store"},
    )
    _finalize(traces, outcome, comparison_payload={})
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert "comparison" in recorded[0]
    assert recorded[0]["comparison"] == {}


def test_finalize_outcome_empty_dict_attached():
    traces = InMemoryTraceStore()
    _finalize(traces, TurnOutcome(text="ok", comparison={}))
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert "comparison" in recorded[0]
    assert recorded[0]["comparison"] == {}


@pytest.mark.parametrize("bad_comparison", ["junk", ["x"], 123, False])
def test_finalize_outcome_non_dict_comparison_absent(bad_comparison):
    traces = InMemoryTraceStore()
    outcome = SimpleNamespace(
        status="completed", commits=[], blocked=[], unsettled=[],
        comparison=bad_comparison,
    )
    _finalize(traces, outcome)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert "comparison" not in recorded[0]


# ---------------------------------------------------------------------------
# Loop-back 1 (mutation gate): survivor killers for
# tool_trajectory / turn_runner / worker mutants. Several predicates
# were previously pinned only in apps/buyer-api/tests/, which the
# mutmut runner (root tests/ only) does not collect; these tests pin
# them at helper/collector/runner level in the collected tree.
# ---------------------------------------------------------------------------
def test_numeric_helper_rejects_bools_and_non_numbers():
    assert _numeric(True) is None
    assert _numeric(False) is None
    assert _numeric("5") is None
    assert _numeric(None) is None
    assert _numeric([5.0]) is None
    assert _numeric(5) == 5.0
    assert _numeric(2.5) == 2.5


def test_entry_store_helper_non_dict_entry_is_none():
    assert _entry_store(None) is None
    assert _entry_store("junk") is None
    assert _entry_store(42) is None
    assert _entry_store([("params", {})]) is None
    assert _entry_store({"params": {"store": "a_store"}}) == "a_store"
    assert _entry_store({"params": {"store": ""}}) is None
    assert _entry_store({"params": None}) is None
    assert _entry_store({}) is None


def test_joined_total_helper_rejects_each_bad_side():
    assert _joined_total("a_store", "bad", {"a_store": 1.0}) is None
    assert _joined_total("a_store", 100.0, {"a_store": "bad"}) is None
    assert _joined_total("a_store", True, {"a_store": 1.0}) is None
    assert _joined_total("a_store", 100.0, {"a_store": False}) is None
    assert _joined_total("a_store", 100.0, {}) is None
    assert _joined_total("a_store", 100.0, {"a_store": 10.0}) == {
        "store": "a_store", "total": 110.0,
    }


def test_build_comparison_non_dict_inputs_are_none():
    assert build_comparison(None, {"a_store": 1.0}) is None
    assert build_comparison({"a_store": 1.0}, None) is None
    assert build_comparison("junk", {"a_store": 1.0}) is None
    assert build_comparison({"a_store": 1.0}, "junk") is None
    assert build_comparison(None, None) is None


def test_build_comparison_full_dict_and_winner_mismatch_variants():
    exact = {"mara_stores": 125.04, "libre_store": 158.13}
    shipping = {"mara_stores": 20.0, "libre_store": 15.55}
    stores = [
        {"store": "mara_stores", "total": 145.04},
        {"store": "libre_store", "total": 173.68},
    ]
    assert build_comparison(exact, shipping, "libre_store") == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": True,
    }
    assert build_comparison(exact, shipping, "mara_stores") == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": False,
    }
    assert build_comparison(exact, shipping, None) == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": False,
    }
    assert build_comparison(exact, shipping, 123)["winner_mismatch"] is False


def test_capture_exact_bad_value_or_missing_store_captures_nothing():
    # White-box on the capture maps: the `or` -> `and` mutant stores
    # {"a_store": None} (bad value, valid store) or {None: 100.0}
    # (valid value, missing store); production stores neither. The
    # public comparison excludes both shapes identically, so the
    # capture-map state is the observable that separates them.
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "a_store", "bad")
    assert collector._exact_by_store == {}
    drive(
        collector, "store_applicable_coupons", tool_input={},
        result={"subtotal_after_discount": 100.0},
    )
    assert collector._exact_by_store == {}
    drive_exact(collector, "a_store", True)
    assert collector._exact_by_store == {}
    complete_store(collector, "b_store", 200.0, 10.0)
    drive_shipping(collector, "a_store", 10.0)
    assert collector.comparison() is None


def test_capture_shipping_payload_store_wins_over_params():
    collector = ToolTrajectoryCollector()
    drive_exact(collector, "_payload_store", 100.0)
    drive_exact(collector, "china_store", 100.0)
    drive(
        collector, "shipping_quotes", tool_input={"store": "china_store"},
        result={
            "store": "_payload_store",
            "options": [{"method": "standard", "cost": 5.0}],
        },
    )
    drive_shipping(collector, "china_store", 10.0)
    assert collector.comparison() == {
        "stores": [
            {"store": "_payload_store", "total": 105.0},
            {"store": "china_store", "total": 110.0},
        ],
        "best_store": "_payload_store",
        "best_total": 105.0,
        "winner_mismatch": False,
    }


def test_capture_shipping_bad_cost_or_missing_store_captures_nothing():
    # Same white-box rationale as the exact capture guard: the
    # `or` -> `and` mutant stores {"a_store": None} or {None: 10.0}.
    collector = ToolTrajectoryCollector()
    drive(
        collector, "shipping_quotes", tool_input={"store": "a_store"},
        result={
            "store": "a_store",
            "options": [{"method": "standard", "cost": "bad"}],
        },
    )
    assert collector._shipping_by_store == {}
    drive(
        collector, "shipping_quotes", tool_input={},
        result={"options": [{"method": "standard", "cost": 10.0}]},
    )
    assert collector._shipping_by_store == {}
    drive_exact(collector, "a_store", 100.0)
    complete_store(collector, "b_store", 200.0, 10.0)
    assert collector.comparison() is None


def test_collector_comparison_passes_committed_store_through():
    collector = ToolTrajectoryCollector()
    complete_store(collector, "mara_stores", 125.04, 20.0)
    complete_store(collector, "libre_store", 158.13, 15.55)
    stores = [
        {"store": "mara_stores", "total": 145.04},
        {"store": "libre_store", "total": 173.68},
    ]
    assert collector.comparison("libre_store") == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": True,
    }
    assert collector.comparison("mara_stores") == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": False,
    }
    assert collector.comparison()["winner_mismatch"] is False


def test_committed_store_helper_contract_direct():
    # Duck-typed fakes: the runner path cannot reach non-str stores
    # (pydantic OrderCommit rejects them first), so pin the helper
    # contract itself, as allowed for unreachable-via-runner branches.
    assert _committed_store([SimpleNamespace(store="libre_store")]) == "libre_store"
    assert _committed_store([]) is None
    assert _committed_store(None) is None
    assert _committed_store([SimpleNamespace()]) is None
    assert _committed_store([SimpleNamespace(store=None)]) is None
    assert _committed_store([SimpleNamespace(store="")]) is None
    assert _committed_store([SimpleNamespace(store=123)]) is None
    assert _committed_store([SimpleNamespace(store=True)]) is None
    # Only the first commit is consulted.
    assert _committed_store([
        SimpleNamespace(store="first_store"),
        SimpleNamespace(store="second_store"),
    ]) == "first_store"


def test_comparison_snapshot_helper_passes_committed_store():
    sentinel = {"best_store": "mara_stores"}
    collector = FakeComparisonCollector(sentinel)
    assert _comparison_snapshot(collector, "libre_store") is sentinel
    assert collector.seen == ["libre_store"]
    assert _comparison_snapshot(collector, None) is sentinel
    assert collector.seen == ["libre_store", None]


def test_runner_passes_valid_locked_store_to_collector():
    sentinel = {"best_store": "mara_stores", "winner_mismatch": True}
    collector = FakeComparisonCollector(sentinel)
    outcome = make_runner().run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": "libre_store",
            "coupon_code": None,
        },
    ))
    assert collector.seen == ["libre_store"]
    assert outcome.comparison is sentinel


def test_runner_real_collector_committed_mismatch_end_to_end():
    collector = ToolTrajectoryCollector()
    complete_store(collector, "mara_stores", 125.04, 20.0)
    complete_store(collector, "libre_store", 158.13, 15.55)
    stores = [
        {"store": "mara_stores", "total": 145.04},
        {"store": "libre_store", "total": 173.68},
    ]
    runner = make_runner()
    outcome = runner.run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": "libre_store",
            "coupon_code": None,
        },
    ))
    assert outcome.comparison == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": True,
    }
    outcome_best = runner.run(make_turn_request(
        tool_trajectory=collector,
        agent_state={
            "product_id": "fone-abc", "locked_store": "mara_stores",
            "coupon_code": None,
        },
    ))
    assert outcome_best.comparison == {
        "stores": stores,
        "best_store": "mara_stores",
        "best_total": 145.04,
        "winner_mismatch": False,
    }


def test_worker_complete_claimed_passes_comparison_payload_verbatim():
    class CompleteStore:
        def __init__(self):
            self.calls = []

        def complete(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return True

    for sentinel in ({"stores": [], "best_store": "mara_stores"}, {}):
        finalize_calls = []

        def spy_finalize(*args, **kwargs):
            finalize_calls.append((args, kwargs))
            return 0.0

        worker = ChatTaskWorker(
            task_store=CompleteStore(),
            session_store=SimpleNamespace(),
            ledger=SimpleNamespace(),
            trace_store=SimpleNamespace(),
            turn_runner=SimpleNamespace(),
            finalize_turn=spy_finalize,
            now_fn=lambda: datetime.now(UTC),
        )
        outcome = TurnOutcome(text="ok", comparison=sentinel)
        result = worker._complete_claimed(
            task_id="task-1",
            token="token-1",
            cap_usdc=0.05,
            user_id="user-1",
            fresh=None,
            anchor_ok=False,
            agent_state={},
            outcome=outcome,
            message="buy a phone",
        )
        assert result == {"task_id": "task-1", "status": "completed"}
        assert len(finalize_calls) == 1
        assert finalize_calls[0][1]["comparison_payload"] is sentinel


# ---------------------------------------------------------------------------
# Loop-back 2 (mutation): survivor
# buyer_api.turn_runner.x__comparison_snapshot__mutmut_7 drops the
# getattr default (`getattr(collector, "comparison", )`). A collector
# WITHOUT a `comparison` attribute separates it: production returns
# None (default -> not callable -> None); the mutant raises
# AttributeError out of _comparison_snapshot. The non-callable-seam
# pin above (comparison=42) cannot separate it (attribute present).
# ---------------------------------------------------------------------------
class _NoComparisonSeamCollector:
    """Collector-shaped double with entries() but no comparison seam."""

    def entries(self):
        return []


@pytest.mark.parametrize(
    "collector",
    [
        SimpleNamespace(entries=list),
        SimpleNamespace(),
        _NoComparisonSeamCollector(),
        object(),
    ],
)
def test_comparison_snapshot_collector_without_comparison_attr_is_none(collector):
    assert _comparison_snapshot(collector, "libre_store") is None
    assert _comparison_snapshot(collector, None) is None


def test_runner_collector_without_comparison_seam_is_none():
    outcome = make_runner().run(make_turn_request(
        tool_trajectory=SimpleNamespace(entries=list),
    ))
    assert outcome.comparison is None
    assert outcome.tool_calls == []
