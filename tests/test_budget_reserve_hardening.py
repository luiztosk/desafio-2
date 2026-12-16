"""Root mirror for the budget reserve guard (mutmut-collected).

Self-contained companion to
``apps/buyer-api/tests/test_budget_reserve_guard.py`` (the mutmut sandbox
collects only root ``tests/``): pins the ordinal boundary arithmetic in
``BudgetGuardCore.reserve_for`` at core level — the FIRST exact in the
stranded-middle band stays allowed (frozen ACC-087), SUBSEQUENT exacts in
the band block+release, equality edges stay allowed, non-guarded tools
are exempt, and ``Decimal(str(...))`` payload arithmetic is pinned at
full float precision (M13 killer).
"""

from decimal import Decimal

import pytest

from buyer_api.hooks import (
    RESERVE_GUARDED_TOOLS,
    SHIPPING_RESERVE_USDC,
    TOOL_PRICES_USDC,
    BudgetGuardCore,
)
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT

TASK_ID = "task-1"
EXACT = "store_applicable_coupons"
AGGREGATOR = "aggregator_coupons"
SHIPPING = "shipping_quotes"

GUIDANCE = (
    "do_not_retry_store_applicable_coupons; compose the best offer from "
    "aggregator_coupons and shipping_quotes results already obtained and "
    "call commit_offer once with the winning store, product_id and coupon_code"
)


def _core_with_cap(cap: float):
    ledger = InMemoryLedger()
    ledger.set_cap(TASK_ID, cap)
    return BudgetGuardCore(ledger), ledger


def _spend(
    core: BudgetGuardCore, tool: str, tool_use_id: str, task_id: str = TASK_ID
) -> None:
    reserved = core.reserve_for(tool, task_id, tool_use_id)
    assert reserved.get("reserved") is True, reserved
    core.settle_for(tool, task_id, tool_use_id, success=True, was_cancelled=False)


def _spend_agg_and_first_exact(core: BudgetGuardCore, task_id: str = TASK_ID) -> None:
    """Agg 0.01 + exact#1 0.03 settled (remaining = cap - 0.04)."""
    _spend(core, AGGREGATOR, "tu-agg", task_id=task_id)
    _spend(core, EXACT, "tu-exact-1", task_id=task_id)


def test_shipping_reserve_single_sourced_from_shipping_price():
    assert SHIPPING_RESERVE_USDC == TOOL_PRICES_USDC["shipping_quotes"]
    assert SHIPPING_RESERVE_USDC == Decimal("0.02")
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }


# ---------------------------------------------------------------------------
# First-exact boundary table: EVERY first exact is allowed, band included
# (frozen ACC-087: cap 0.05 agg->applicable; ACC-006/060: after == 0)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cap", "remaining_after"),
    [
        (0.03, 0.0),  # frozen edge: after == 0
        (0.031, 0.001),  # just inside the stranded-middle band
        (0.04, 0.01),  # classic stranded band
        (0.049, 0.019),  # just below the reserve
        (0.05, 0.02),  # after == reserve
        (0.06, 0.03),  # above the reserve
    ],
)
def test_first_exact_boundary_table_all_allowed(cap, remaining_after):
    core, ledger = _core_with_cap(cap)
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert result["reserved"] is True
    assert result["price"] == 0.03
    assert result["remaining"] == pytest.approx(remaining_after)
    assert ledger.remaining(TASK_ID) == pytest.approx(remaining_after)


# ---------------------------------------------------------------------------
# Subsequent-exact boundary table: agg + exact#1 settled (spend 0.04), then
# exact#2 (different id). Band is cap-0.07 in (0, 0.02) -> cap in (0.07, 0.09).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cap", "remaining_after", "blocked"),
    [
        (0.07, 0.0, False),  # after == 0 stays allowed even subsequently
        (0.071, 0.001, True),  # just inside the band
        (0.08, 0.01, True),  # classic stranded band (seq3 shape)
        (0.089, 0.019, True),  # just below the reserve
        (0.09, 0.02, False),  # after == reserve stays allowed
    ],
)
def test_subsequent_exact_boundary_table(cap, remaining_after, blocked):
    core, ledger = _core_with_cap(cap)
    _spend_agg_and_first_exact(core)
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")
    if blocked:
        assert result["blocked"] == "budget_reserve"
        assert result["tool"] == EXACT
        assert result["required"] == pytest.approx(0.05)
        assert result["remaining"] == pytest.approx(cap - 0.04)
        assert result["remaining_usdc"] == pytest.approx(cap - 0.04)
        assert result["price_usdc"] == 0.03
        assert result["shipping_reserve_usdc"] == 0.02
        assert result["guidance"] == GUIDANCE
        # Released: nothing held, nothing spent by the blocked call.
        assert ledger.remaining(TASK_ID) == pytest.approx(cap - 0.04)
    else:
        assert result["reserved"] is True
        assert result["price"] == 0.03
        assert result["remaining"] == pytest.approx(remaining_after)
        assert ledger.remaining(TASK_ID) == pytest.approx(remaining_after)


def test_live_seq3_shape_second_exact_blocks_and_preserves_shipping():
    core, ledger = _core_with_cap(0.08)
    _spend_agg_and_first_exact(core)
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")
    assert result["blocked"] == "budget_reserve"
    assert result["remaining"] == pytest.approx(0.04)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)
    shipping = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert shipping["reserved"] is True
    assert shipping["remaining"] == pytest.approx(0.02)


def test_acc087_first_exact_in_band_allowed_shipping_budget_blocked():
    core, ledger = _core_with_cap(0.05)
    _spend(core, AGGREGATOR, "tu-agg")
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert result == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.01)}
    core.settle_for(EXACT, TASK_ID, "tu-exact", success=True, was_cancelled=False)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)
    assert core.reserve_for(SHIPPING, TASK_ID, "tu-ship") == {
        "blocked": "budget",
        "tool": SHIPPING,
        "required": 0.02,
        "remaining": 0.01,
    }


def test_insufficient_budget_keeps_frozen_budget_shape():
    core, _ledger = _core_with_cap(0.02)
    assert core.reserve_for(EXACT, TASK_ID, "tu-exact") == {
        "blocked": "budget",
        "tool": EXACT,
        "required": 0.03,
        "remaining": 0.02,
    }


def test_guarded_tool_set_contains_only_exact():
    assert set(RESERVE_GUARDED_TOOLS) == {EXACT}


def test_aggregator_and_shipping_exempt_below_reserve():
    core, _ledger = _core_with_cap(0.02)
    aggregator = core.reserve_for(AGGREGATOR, TASK_ID, "tu-agg")
    assert aggregator["reserved"] is True
    assert aggregator["remaining"] == pytest.approx(0.01)

    core, _ledger = _core_with_cap(0.03)
    shipping = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert shipping["reserved"] is True
    assert shipping["remaining"] == pytest.approx(0.01)


def test_double_reserve_idempotent_allowed_and_blocked():
    core, ledger = _core_with_cap(0.05)
    first = core.reserve_for(EXACT, TASK_ID, "tu-double")
    second = core.reserve_for(EXACT, TASK_ID, "tu-double")
    assert first == second
    assert first["reserved"] is True
    assert ledger.remaining(TASK_ID) == pytest.approx(0.02)

    # Blocked retry in the cap-0.08 shape: each attempt blocks, zero spend.
    core, ledger = _core_with_cap(0.08)
    _spend_agg_and_first_exact(core)
    first = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")
    second = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")
    assert first == second
    assert first["blocked"] == "budget_reserve"
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)


def test_same_id_in_band_not_treated_as_subsequent():
    # ACC-087 shape + hook-then-executor double entry (same id): the ledger
    # idempotent re-reserve returns the in-band after (0.01), but the id is
    # already recorded, so the guard must allow it too.
    core, ledger = _core_with_cap(0.05)
    _spend(core, AGGREGATOR, "tu-agg")
    first = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    second = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert first == second
    assert first["reserved"] is True
    assert first["remaining"] == pytest.approx(0.01)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_per_task_isolation_first_exact_on_other_task_allowed():
    ledger = InMemoryLedger()
    ledger.set_cap("task-a", 0.08)
    ledger.set_cap("task-b", 0.05)
    core = BudgetGuardCore(ledger)
    _spend_agg_and_first_exact(core, task_id="task-a")
    blocked_a = core.reserve_for(EXACT, "task-a", "tu-exact-2")
    assert blocked_a["blocked"] == "budget_reserve"

    _spend(core, AGGREGATOR, "tu-agg-b", task_id="task-b")
    first_b = core.reserve_for(EXACT, "task-b", "tu-exact-b1")
    assert first_b["reserved"] is True
    assert first_b["remaining"] == pytest.approx(0.01)


# ---------------------------------------------------------------------------
# Scripted-stub ledger: M13 killer (Decimal(str(f)) vs Decimal(f)) and the
# insufficient-budget-records-nothing pin. The stub returns scripted
# (ok, remaining) pairs verbatim and records settles.
# ---------------------------------------------------------------------------
class _ScriptedLedger:
    def __init__(self, reserves):
        self._reserves = list(reserves)
        self.settles = []

    def set_cap(self, task_id, cap_usdc):
        pass

    def reserve(self, task_id, tool_use_id, amount):
        return self._reserves.pop(0)

    def settle(self, task_id, tool_use_id, success, was_cancelled=False):
        self.settles.append((tool_use_id, success))

    def remaining(self, task_id):
        return 0.0


def test_m13_decimal_str_payload_arithmetic_exact_float():
    # exact#1 scripted after=0.05 (allowed, recorded); exact#2 scripted
    # after=0.01174769657699794 (in band, subsequent) -> blocked. Payload
    # remaining must be float(Decimal(str(after)) + price) exactly:
    # 0.04174769657699794. The Decimal(float) mutant yields
    # 0.041747696576997936 and must fail this exact equality.
    ledger = _ScriptedLedger([(True, 0.05), (True, 0.01174769657699794)])
    core = BudgetGuardCore(ledger)

    first = core.reserve_for(EXACT, TASK_ID, "tu-1")
    assert first == {"reserved": True, "price": 0.03, "remaining": 0.05}

    second = core.reserve_for(EXACT, TASK_ID, "tu-2")
    assert second == {
        "blocked": "budget_reserve",
        "tool": EXACT,
        "required": 0.05,
        "remaining": 0.04174769657699794,
        "remaining_usdc": 0.04174769657699794,
        "price_usdc": 0.03,
        "shipping_reserve_usdc": 0.02,
        "guidance": GUIDANCE,
    }
    # Release settle for the blocked id only.
    assert ledger.settles == [("tu-2", False)]


def test_insufficient_budget_attempt_records_nothing():
    # First exact budget-blocked (records nothing); a later exact in band
    # is still the FIRST allowed exact, so it must not be guard-blocked.
    ledger = _ScriptedLedger([(False, 0.02), (True, 0.01)])
    core = BudgetGuardCore(ledger)
    assert core.reserve_for(EXACT, TASK_ID, "tu-poor") == {
        "blocked": "budget",
        "tool": EXACT,
        "required": 0.03,
        "remaining": 0.02,
    }
    allowed = core.reserve_for(EXACT, TASK_ID, "tu-later")
    assert allowed == {"reserved": True, "price": 0.03, "remaining": 0.01}
    assert ledger.settles == []


# ---------------------------------------------------------------------------
# Prompt pin: the budget_reserve bullet must survive verbatim (mutmut
# collects only root tests/, so the buyer-file pin alone cannot kill
# prompt-string mutants in the pinned mutation gate).
# ---------------------------------------------------------------------------
def test_prompt_budget_reserve_bullet_pinned():
    text = " ".join(SYSTEM_PROMPT.split())
    for needle in [
        "blocked budget_reserve",
        "do not retry it",
        "compose the best offer from the aggregator_coupons and shipping_quotes results",
        "call commit_offer once with that winning store, product_id and coupon_code",
        "never end an offer-seeking turn with a ranking and no commit",
        "honest partial ranking labeled partial",
        "Final step on offer-seeking turns: after composing the best offer (including shipping when quoted, or the best partial offer when a paid tool was blocked), call commit_offer exactly once with the winning store, product_id and coupon_code (or null) BEFORE your final answer text",
        "Blocked-but-composed still commits; label the presentation partial",
        "Commit nothing on non-offer-seeking turns, or when the cap is truly exhausted with no composed option (label any ranking partial)",
    ]:
        assert needle in text, needle
    assert (
        SYSTEM_PROMPT.count("- Always answer the user in Portuguese, never in English.")
        == 1
    )
    non_empty = [line for line in SYSTEM_PROMPT.splitlines() if line.strip()]
    assert non_empty[-1] == "- Always answer the user in Portuguese, never in English."
