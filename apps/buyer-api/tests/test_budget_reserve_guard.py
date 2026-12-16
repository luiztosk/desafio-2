"""Budget reserve guard (BG-01..BG-07 + prompt pins).

Deterministic backend guard in ``BudgetGuardCore.reserve_for`` keyed on
exact-call ordinal: the FIRST ``store_applicable_coupons`` call in the
stranded-middle band stays allowed (frozen ACC-087: cap 0.05 funds
agg->applicable, spend 0.04, shipping budget-blocked), while a SUBSEQUENT
exact in the band blocks+releases to preserve shipping (live seq3
multi-exact shape). Equality edges (after == 0, after == reserve) allowed.
"""

import pytest
from conftest import TASK_ID, make_stack

from buyer_api.hooks import SHIPPING_RESERVE_USDC, TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    CartItem,
    ShippingQuoteInput,
)
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT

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


def _spend_agg_and_first_exact(core: BudgetGuardCore) -> None:
    """Cap-0.08 shape: agg 0.01 + exact#1 0.03 settled, remaining 0.04."""
    _spend(core, AGGREGATOR, "tu-agg")
    first = core.reserve_for(EXACT, TASK_ID, "tu-exact-1")
    assert first["reserved"] is True, first
    core.settle_for(EXACT, TASK_ID, "tu-exact-1", success=True, was_cancelled=False)


def _blocked_reserve_payload(
    remaining_before: float, price: float = 0.03, reserve: float = 0.02
) -> dict:
    return {
        "blocked": "budget_reserve",
        "tool": EXACT,
        "required": price + reserve,
        "remaining": remaining_before,
        "remaining_usdc": remaining_before,
        "price_usdc": price,
        "shipping_reserve_usdc": reserve,
        "guidance": GUIDANCE,
    }


# ---------------------------------------------------------------------------
# BG-01: ACC-087 shape — FIRST exact in the band stays allowed
# ---------------------------------------------------------------------------
def test_bg01_acc087_first_exact_in_band_allowed_then_shipping_budget_blocked():
    core, ledger = _core_with_cap(0.05)
    _spend(core, AGGREGATOR, "tu-agg")
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)

    # First exact: remaining_before 0.04 -> remaining_after 0.01 (in band)
    # MUST be allowed (frozen ACC-087 funds agg+applicable, spend 0.04).
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert result == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.01)}
    core.settle_for(EXACT, TASK_ID, "tu-exact", success=True, was_cancelled=False)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)

    # Shipping no longer fits: frozen ACC-021 budget shape, unchanged.
    shipping = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert shipping == {
        "blocked": "budget",
        "tool": SHIPPING,
        "required": 0.02,
        "remaining": 0.01,
    }


def test_bg01_second_exact_in_band_blocks_releases_and_preserves_shipping():
    # Live seq3 shape: repeated exacts. Cap 0.08, agg+exact#1 spend 0.04.
    core, ledger = _core_with_cap(0.08)
    _spend_agg_and_first_exact(core)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)

    result = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")

    assert result == _blocked_reserve_payload(remaining_before=0.04)
    # Released: nothing held by the blocked call, zero spend from it.
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)
    shipping = core.reserve_for(SHIPPING, TASK_ID, "tu-ship-after-block")
    assert shipping["reserved"] is True
    assert shipping["remaining"] == pytest.approx(0.02)


def test_bg01_shipping_reserve_is_single_sourced_from_shipping_price():
    assert SHIPPING_RESERVE_USDC == TOOL_PRICES_USDC["shipping_quotes"]
    assert float(SHIPPING_RESERVE_USDC) == 0.02


# ---------------------------------------------------------------------------
# BG-02: equality at the reserve is allowed (exact + shipping = cap)
# ---------------------------------------------------------------------------
def test_bg02_exact_leaving_exactly_the_reserve_is_allowed():
    core, ledger = _core_with_cap(0.05)
    exact = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert exact == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.02)}

    shipping = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert shipping["reserved"] is True
    assert shipping["remaining"] == pytest.approx(0.0)
    assert ledger.remaining(TASK_ID) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# BG-03: frozen edge allowed (remaining_after == 0, cap == price)
# ---------------------------------------------------------------------------
def test_bg03_exact_at_cap_is_allowed():
    core, ledger = _core_with_cap(0.03)
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact-at-cap")
    assert result == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.0)}
    assert ledger.remaining(TASK_ID) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# BG-04: aggregator / shipping tools are exempt from the guard
# ---------------------------------------------------------------------------
def test_bg04_aggregator_leaving_below_reserve_is_allowed():
    core, ledger = _core_with_cap(0.02)
    result = core.reserve_for(AGGREGATOR, TASK_ID, "tu-agg")
    assert result == {"reserved": True, "price": 0.01, "remaining": pytest.approx(0.01)}
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_bg04_shipping_leaving_zero_is_allowed():
    core, _ledger = _core_with_cap(0.02)
    result = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert result == {"reserved": True, "price": 0.02, "remaining": pytest.approx(0.0)}


def test_bg04_shipping_leaving_below_reserve_is_allowed():
    core, _ledger = _core_with_cap(0.03)
    result = core.reserve_for(SHIPPING, TASK_ID, "tu-ship")
    assert result == {"reserved": True, "price": 0.02, "remaining": pytest.approx(0.01)}


def test_bg04_free_tool_stays_noop_under_guard():
    core, ledger = _core_with_cap(0.04)
    result = core.reserve_for("commit_offer", TASK_ID, "tu-free")
    assert result == {"reserved": True, "price": None, "remaining": None}
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)


# ---------------------------------------------------------------------------
# BG-05: executor level — second exact blocked before transport/KMS
# ---------------------------------------------------------------------------
def test_bg05_executor_second_exact_blocks_before_transport_and_kms():
    stack = make_stack(cap=0.08)
    aggregator = stack.tools.aggregator_coupons(
        TASK_ID, "tu-agg", AggregatorCouponsInput(product_id="fone-xyz")
    )
    assert "blocked" not in aggregator

    applicable_input = ApplicableCouponsInput(
        store="mara_stores",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
        customer_profile={"first_purchase": []},
    )
    first_exact = stack.tools.store_applicable_coupons(
        TASK_ID, "tu-exact-1", applicable_input
    )
    assert "blocked" not in first_exact
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.04)
    requests_before = len(stack.transport.requests)
    kms_before = stack.kms.calls

    result = stack.tools.store_applicable_coupons(
        TASK_ID, "tu-exact-2", applicable_input
    )

    assert result == _blocked_reserve_payload(remaining_before=0.04)
    assert len(stack.transport.requests) == requests_before
    assert stack.kms.calls == kms_before
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.04)

    shipping = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-ship",
        ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[CartItem(product_id="fone-xyz", qty=1)],
        ),
    )
    assert "options" in shipping
    assert "blocked" not in shipping
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.02)


# ---------------------------------------------------------------------------
# BG-06: hook-then-executor double entry is idempotent
# ---------------------------------------------------------------------------
def test_bg06_double_reserve_allowed_is_idempotent():
    core, ledger = _core_with_cap(0.05)
    first = core.reserve_for(EXACT, TASK_ID, "tu-double")
    second = core.reserve_for(EXACT, TASK_ID, "tu-double")
    assert first == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.02)}
    assert second == first
    assert ledger.remaining(TASK_ID) == pytest.approx(0.02)


def test_bg06_double_reserve_blocked_blocks_twice_with_zero_spend():
    core, ledger = _core_with_cap(0.08)
    _spend_agg_and_first_exact(core)

    first = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")
    second = core.reserve_for(EXACT, TASK_ID, "tu-exact-2")

    assert first == _blocked_reserve_payload(remaining_before=0.04)
    assert second == first
    assert ledger.remaining(TASK_ID) == pytest.approx(0.04)


def test_bg06_same_id_in_band_is_not_treated_as_subsequent():
    # ACC-087 shape plus hook-then-executor double entry with the SAME id:
    # ledger idempotent returns the in-band remaining_after (0.01), but the
    # id is already recorded, so the second entry must also be allowed.
    core, ledger = _core_with_cap(0.05)
    _spend(core, AGGREGATOR, "tu-agg")

    first = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    second = core.reserve_for(EXACT, TASK_ID, "tu-exact")

    assert first == {"reserved": True, "price": 0.03, "remaining": pytest.approx(0.01)}
    assert second == first
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_bg06_per_task_isolation_first_exact_on_other_task_allowed():
    ledger = InMemoryLedger()
    ledger.set_cap("task-a", 0.08)
    ledger.set_cap("task-b", 0.05)
    core = BudgetGuardCore(ledger)

    # Task A: agg + exact#1 allowed and recorded for task A only.
    _spend(core, AGGREGATOR, "tu-agg-a", task_id="task-a")
    _spend(core, EXACT, "tu-exact-a1", task_id="task-a")
    # Task A second exact in band would block (sanity: recording exists).
    blocked_a = core.reserve_for(EXACT, "task-a", "tu-exact-a2")
    assert blocked_a == _blocked_reserve_payload(remaining_before=0.04)

    # Task B: first exact in band stays allowed despite task A's recording.
    _spend(core, AGGREGATOR, "tu-agg-b", task_id="task-b")
    first_b = core.reserve_for(EXACT, "task-b", "tu-exact-b1")
    assert first_b == {
        "reserved": True,
        "price": 0.03,
        "remaining": pytest.approx(0.01),
    }


# ---------------------------------------------------------------------------
# BG-07: insufficient budget keeps the frozen ACC-021 blocked shape
# ---------------------------------------------------------------------------
def test_bg07_insufficient_budget_unchanged_shape():
    core, ledger = _core_with_cap(0.02)
    result = core.reserve_for(EXACT, TASK_ID, "tu-exact")
    assert result == {
        "blocked": "budget",
        "tool": EXACT,
        "required": 0.03,
        "remaining": 0.02,
    }
    assert ledger.remaining(TASK_ID) == pytest.approx(0.02)


# ---------------------------------------------------------------------------
# Prompt pins
# ---------------------------------------------------------------------------
def test_prompt_budget_reserve_guidance_pins():
    text = " ".join(SYSTEM_PROMPT.split())
    for needle in [
        "blocked budget_reserve",
        "do not retry it",
        "compose the best offer from the aggregator_coupons and shipping_quotes results",
        "call commit_offer once with that winning store, product_id and coupon_code",
        "never end an offer-seeking turn with a ranking and no commit",
        "honest partial ranking labeled partial",
        "never call aggregator_coupons on that path",
        "Final step on offer-seeking turns: after composing the best offer (including shipping when quoted, or the best partial offer when a paid tool was blocked), call commit_offer exactly once with the winning store, product_id and coupon_code (or null) BEFORE your final answer text",
        "Blocked-but-composed still commits; label the presentation partial",
        "Commit nothing on non-offer-seeking turns, or when the cap is truly exhausted with no composed option (label any ranking partial)",
    ]:
        assert needle in text, needle


def test_prompt_portuguese_bullet_stays_last_nonempty_line():
    assert (
        SYSTEM_PROMPT.count("- Always answer the user in Portuguese, never in English.")
        == 1
    )
    non_empty = [line for line in SYSTEM_PROMPT.splitlines() if line.strip()]
    assert non_empty[-1] == "- Always answer the user in Portuguese, never in English."
