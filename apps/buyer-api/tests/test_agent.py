"""ACC-001..007 driver invariants + build_agent conformance (Plan 19 §5/§2.6).

Steps are dictated by the frozen scenarios; assertions cover tool
sequencing, spend accounting, blocked adaptation, and commit shape —
never model choice (driver honesty boundary).
"""

from typing import ClassVar

import pytest
from conftest import TASK_ID, make_stack
from driver import (
    Ambiguous,
    NotFound,
    Resolved,
    ScriptedTurnDriver,
    resolve_product,
)

from buyer_api.agent import build_agent, invocation_state_for
from shared_python.profiles import PROFILES
from shared_python.prompts import SYSTEM_PROMPT


def _driver(cap: float):
    stack = make_stack(cap=cap)
    return stack, ScriptedTurnDriver(stack)


def _run_libre_fork_delivery(cap: float):
    """Shared ACC-003/ACC-006 plan: resolve -> applicable -> shipping -> commit."""
    stack, driver = _driver(cap=cap)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            (
                "store_applicable_coupons",
                {"store": "libre_store", "customer_profile": {}},
            ),
            ("shipping_quotes", {"store": "libre_store", "postal_code": "01310-000"}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    return stack, driver, result


def _assert_commit_once_last(result, *, store: str, product_id: str):
    assert len(result.commits) == 1
    commit = result.commits[0]
    assert result.tool_names[-1] == "commit_order"
    assert set(commit.model_dump()) <= {"store", "product_id", "coupon_code"}
    assert commit.store == store
    assert commit.product_id == product_id
    return commit


# ---------------------------------------------------------------------------
# Fuzzy seam pinned examples (Plan 19 §9)
# ---------------------------------------------------------------------------
def test_resolve_unique_query():
    outcome = resolve_product("Fone XYZ")
    assert outcome == Resolved(product_id="fone-xyz")


def test_resolve_ambiguous_query():
    outcome = resolve_product("PlayStation 5")
    assert isinstance(outcome, Ambiguous)
    assert len(outcome.candidate_ids) >= 2
    assert "prod_1001el482" in outcome.candidate_ids


def test_resolve_zero_match_query():
    outcome = resolve_product("zxqw gibberish nonexistent")
    assert isinstance(outcome, NotFound)


# ---------------------------------------------------------------------------
# ACC-001 generic delivery: resolve->aggregator->shipping->applicable->commit
# ---------------------------------------------------------------------------
def test_acc001_generic_delivery_spend_006():
    stack, driver = _driver(cap=0.06)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("aggregator_coupons", {}),
            ("shipping_quotes", {"store": "libre_store", "postal_code": "01310-000"}),
            (
                "store_applicable_coupons",
                {
                    "store": "libre_store",
                    "customer_profile": {"first_purchase": ["libre_store"]},
                },
            ),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.tool_names == [
        "resolve_product",
        "aggregator_coupons",
        "shipping_quotes",
        "store_applicable_coupons",
        "commit_order",
    ]
    commit = _assert_commit_once_last(
        result, store="libre_store", product_id="fone-xyz"
    )
    assert (
        commit.coupon_code == result.results["store_applicable_coupons"]["best_coupon"]
    )
    assert commit.coupon_code is not None
    assert stack.recorder.count == 0
    assert driver.remaining() == pytest.approx(0.00)
    assert driver.spent(0.06) == pytest.approx(0.06)


# ---------------------------------------------------------------------------
# ACC-002 pickup: shipping never called, commit once with confirmed coupon
# ---------------------------------------------------------------------------
def test_acc002_pickup_skips_shipping():
    stack, driver = _driver(cap=0.10)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("aggregator_coupons", {}),
            (
                "store_applicable_coupons",
                {"store": "libre_store", "customer_profile": {}},
            ),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert "shipping_quotes" not in result.tool_names
    assert all(req["path"] != "/entregas/cotacoes" for req in stack.transport.requests)
    commit = _assert_commit_once_last(
        result, store="libre_store", product_id="fone-xyz"
    )
    assert (
        commit.coupon_code == result.results["store_applicable_coupons"]["best_coupon"]
    )
    assert driver.spent(0.10) == pytest.approx(0.04)


# ---------------------------------------------------------------------------
# ACC-003 specific-store fork delivery (libre): no aggregator, spend 0.05
# ---------------------------------------------------------------------------
def test_acc003_fork_delivery_libre_spend_005():
    _stack, driver, result = _run_libre_fork_delivery(cap=0.05)
    assert "aggregator_coupons" not in result.tool_names
    assert "store_applicable_coupons" in result.tool_names
    assert "shipping_quotes" in result.tool_names
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.spent(0.05) == pytest.approx(0.05)
    assert driver.remaining() == pytest.approx(0.00)


# ---------------------------------------------------------------------------
# ACC-004 specific-store fork pickup (mara): applicable only, spend 0.03
# ---------------------------------------------------------------------------
def test_acc004_fork_pickup_mara_spend_003():
    _stack, driver = _driver(cap=0.03)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            (
                "store_applicable_coupons",
                {"store": "mara_stores", "customer_profile": {}},
            ),
            ("commit", {"store": "mara_stores"}),
        ]
    )
    assert result.tool_names == [
        "resolve_product",
        "store_applicable_coupons",
        "commit_order",
    ]
    commit = _assert_commit_once_last(
        result, store="mara_stores", product_id="fone-xyz"
    )
    assert commit.coupon_code == "DESCONTO20"
    assert driver.spent(0.03) == pytest.approx(0.03)


# ---------------------------------------------------------------------------
# ACC-005 free data sufficient (public_only): zero paid calls, commit once
# ---------------------------------------------------------------------------
def test_acc005_public_only_zero_spend():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("get_checkout_context", {}),
            ("commit", {"store": "libre_store", "coupon_code": None}),
        ]
    )
    assert stack.transport.requests == []
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.spent(0.05) == 0.0
    assert driver.remaining() == pytest.approx(0.05)


# ---------------------------------------------------------------------------
# ACC-006 blocked paid call still commits once (KMS unchanged by the block)
# ---------------------------------------------------------------------------
def test_acc006_cap_exhausted_still_commits_once():
    stack, driver, result = _run_libre_fork_delivery(cap=0.03)
    assert result.blocked == [
        {
            "blocked": "budget",
            "tool": "shipping_quotes",
            "required": 0.02,
            "remaining": 0.0,
        }
    ]
    # Exactly one sign total (the successful applicable call); the blocked
    # shipping attempt never reached the signer or the seller.
    assert stack.kms.calls == 1
    assert all(req["path"] != "/entregas/cotacoes" for req in stack.transport.requests)
    assert len(stack.transport.requests) == 2  # unsigned+retry of applicable only
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.remaining() == pytest.approx(0.00)


# ---------------------------------------------------------------------------
# ACC-007 ambiguous resolution: clarification ends turn, no commit; follow-up ok
# ---------------------------------------------------------------------------
def test_acc007_ambiguous_ends_turn_without_commit():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "PlayStation 5"}),
            ("aggregator_coupons", {}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.clarification == "ambiguous"
    assert result.commits == []
    assert "commit_order" not in result.tool_names
    assert stack.transport.requests == []
    assert stack.kms.calls == 0
    # Follow-up turn with an exact product may commit (same driver/state).
    follow = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("commit", {"store": "libre_store", "coupon_code": None}),
        ]
    )
    assert follow.clarification is None
    _assert_commit_once_last(follow, store="libre_store", product_id="fone-xyz")


def test_acc007_not_found_ends_turn_without_commit():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "zxqw gibberish nonexistent"}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.clarification == "not_found"
    assert result.commits == []
    assert stack.kms.calls == 0


# ---------------------------------------------------------------------------
# build_agent construction conformance (strands.Agent seam, no live LLM)
# ---------------------------------------------------------------------------
class _CapturingAgent:
    captured: ClassVar[dict] = {}

    def __init__(self, **kwargs):
        type(self).captured = kwargs
        self.kwargs = kwargs


def test_build_agent_construction(monkeypatch):
    import strands

    from buyer_api.hooks import BudgetGuard as LazyBudgetGuard

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    profiles_before = {k: list(v) for k, v in PROFILES.items()}
    sentinel_paid = object()
    fake_ledger = object()
    agent = build_agent(
        fake_ledger, model="fake-model-x", profile="all", paid_tools=[sentinel_paid]
    )
    assert isinstance(agent, _CapturingAgent)
    kwargs = _CapturingAgent.captured
    assert kwargs["model"] == "fake-model-x"
    assert kwargs["system_prompt"] is SYSTEM_PROMPT
    assert len(kwargs["hooks"]) == 1
    assert isinstance(kwargs["hooks"][0], LazyBudgetGuard)
    tool_names = [getattr(t, "__name__", repr(t)) for t in kwargs["tools"]]
    assert "commit_order" in tool_names
    assert "get_checkout_context" in tool_names
    assert "clear_product_lock" in tool_names
    assert sentinel_paid in kwargs["tools"]
    assert kwargs["state"] == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    # Composition must not mutate the shared PROFILES dict.
    assert {k: list(v) for k, v in PROFILES.items()} == profiles_before


def test_invocation_state_for_has_no_cap_key():
    state = invocation_state_for("u1", TASK_ID, user_postal_code="01310-000")
    assert set(state) == {
        "user_id",
        "task_id",
        "user_postal_code",
        "shipping_method",
        "customer_profile",
        "usage_limits",
    }
    assert not any("cap" in key for key in state)
