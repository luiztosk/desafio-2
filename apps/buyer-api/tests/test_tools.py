"""Free-tool legs (ACC-009/010/011/014 + supplement-008) — Plan 23 §5.

Fake tool contexts carry an invocation_state dict and a dict-backed
agent.state, mirroring the strands surfaces the free tools touch.
"""

import copy
from types import SimpleNamespace

from driver import FakeAgentState

from buyer_api.tools import clear_product_lock, commit_order, get_checkout_context
from shared_python.schemas import OrderCommit


def _context(invocation_state: dict, state: FakeAgentState) -> SimpleNamespace:
    return SimpleNamespace(
        invocation_state=invocation_state,
        agent=SimpleNamespace(state=state),
    )


def _invocation(**overrides):
    base = {
        "user_id": "user-1",
        "task_id": "task-1",
        "user_postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "usage_limits": {"remaining_credits": 1000},
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# ACC-009: missing postal -> exact frozen error, read-only (state untouched)
# ---------------------------------------------------------------------------
def test_acc009_missing_postal_exact_error_state_untouched():
    state = FakeAgentState({"product_id": "keep-me"})
    ctx = _context(_invocation(user_postal_code=None), state)
    result = get_checkout_context(ctx)
    assert result["postal_code"] is None
    assert result["error"] == "User has not configured a postal code yet."
    assert state.as_dict() == {"product_id": "keep-me"}


# ---------------------------------------------------------------------------
# ACC-010: commit locks fields; second commit overwrites; persists same state
# ---------------------------------------------------------------------------
def test_acc010_commit_locks_and_overwrites_across_turns():
    state = FakeAgentState()
    ctx = _context(_invocation(), state)
    commit_order(
        ctx,
        OrderCommit(
            store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
        ),
    )
    assert state.get("locked_store") == "libre_store"
    assert state.get("product_id") == "fone-xyz"
    assert state.get("coupon_code") == "PRIMEIRA30"
    # Second turn over the same state object overwrites the lock.
    commit_order(
        ctx, OrderCommit(store="mara_stores", product_id="fone-abc", coupon_code=None)
    )
    assert state.get("locked_store") == "mara_stores"
    assert state.get("product_id") == "fone-abc"
    assert state.get("coupon_code") is None


# ---------------------------------------------------------------------------
# ACC-011: clear lock keeps history + config (invocation untouched)
# ---------------------------------------------------------------------------
def test_acc011_clear_keeps_history_and_config():
    state = FakeAgentState({"history": ["turn-1-sentinel"]})
    invocation = _invocation()
    invocation_before = copy.deepcopy(invocation)
    ctx = _context(invocation, state)
    commit_order(
        ctx, OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code="X")
    )
    clear_product_lock(ctx)
    assert state.get("product_id") is None
    assert state.get("locked_store") is None
    assert state.get("coupon_code") is None
    assert state.get("history") == ["turn-1-sentinel"]
    assert invocation == invocation_before


# ---------------------------------------------------------------------------
# ACC-014: first-purchase profile read from invocation state, never written
# ---------------------------------------------------------------------------
def test_acc014_profile_returned_verbatim_state_clean():
    state = FakeAgentState()
    profile = {"first_purchase": ["libre_store"]}
    ctx = _context(_invocation(customer_profile=profile), state)
    result = get_checkout_context(ctx)
    assert result["customer_profile"] == {"first_purchase": ["libre_store"]}
    assert result["postal_code"] == "01310-000"
    assert state.as_dict() == {}
    assert "customer_profile" not in state.as_dict()
    assert "user_postal_code" not in state.as_dict()


# ---------------------------------------------------------------------------
# Supplement-008: fresh re-read per call; postal/profile never enter state
# ---------------------------------------------------------------------------
def test_supplement008_fresh_postal_per_call_state_never_gains_config():
    state = FakeAgentState()
    first = get_checkout_context(
        _context(_invocation(user_postal_code="01310-000"), state)
    )
    second = get_checkout_context(
        _context(_invocation(user_postal_code="20000-000"), state)
    )
    assert first["postal_code"] == "01310-000"
    assert second["postal_code"] == "20000-000"
    assert first["postal_code"] != second["postal_code"]
    assert "user_postal_code" not in state.as_dict()
    assert "postal_code" not in state.as_dict()
    assert "customer_profile" not in state.as_dict()
