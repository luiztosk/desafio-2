"""BudgetGuardCore buyer legs (ACC-016/019/020/021/022/023/024) — Plan 19 §2.4.

The core is strands-free; the strands adapter is exercised with duck-typed
fake events. A counting ledger wrapper pins the free-tool no-ledger-call
invariant (ACC-023) instead of trusting remaining-balance arithmetic alone.
"""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from conftest import TASK_ID, make_stack

from buyer_api.hooks import TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import (
    AggregatorCouponsInput,
    CartItem,
    ShippingQuoteInput,
    TransportResponse,
)
from shared_python.in_memory_ledger import InMemoryLedger


class CountingLedger:
    """Ledger wrapper counting reserve/settle calls (killing ACC-023)."""

    def __init__(self, cap: float) -> None:
        self._inner = InMemoryLedger()
        self._inner.set_cap(TASK_ID, cap)
        self.reserve_calls = 0
        self.settle_calls = 0

    def set_cap(self, task_id, cap_usdc):
        self._inner.set_cap(task_id, cap_usdc)

    def reserve(self, task_id, tool_use_id, amount):
        self.reserve_calls += 1
        return self._inner.reserve(task_id, tool_use_id, amount)

    def settle(self, task_id, tool_use_id, success, was_cancelled):
        self.settle_calls += 1
        return self._inner.settle(task_id, tool_use_id, success, was_cancelled)

    def remaining(self, task_id):
        return self._inner.remaining(task_id)


@pytest.fixture
def counting():
    return CountingLedger(cap=0.05)


# ---------------------------------------------------------------------------
# ACC-021/020: blocked result carries exactly the frozen fields/values
# ---------------------------------------------------------------------------
def test_acc021_blocked_result_exact_fields():
    core = BudgetGuardCore(CountingLedger(cap=0.00))
    result = core.reserve_for("shipping_quotes", TASK_ID, "tu-021")
    assert result == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": 0.0,
    }


def test_acc020_zero_cap_blocks_every_paid_tool_but_not_free():
    stack = make_stack(cap=0.00)
    for tool in ("aggregator_coupons", "store_applicable_coupons", "shipping_quotes"):
        result = stack.core.reserve_for(tool, TASK_ID, f"tu-{tool}")
        assert result["blocked"] == "budget"
        assert result["tool"] == tool
        assert result["required"] == float(TOOL_PRICES_USDC[tool])
        assert result["remaining"] == 0.0
    free = stack.core.reserve_for("commit_order", TASK_ID, "tu-free")
    assert free["price"] is None
    assert stack.ledger.remaining(TASK_ID) == 0.0


# ---------------------------------------------------------------------------
# ACC-023: free tools never touch the ledger
# ---------------------------------------------------------------------------
def test_acc023_free_tools_no_ledger_call(counting):
    core = BudgetGuardCore(counting)
    for tool in ("get_checkout_context", "commit_order", "clear_product_lock"):
        result = core.reserve_for(tool, TASK_ID, f"tu-{tool}")
        assert result["price"] is None
        core.settle_for(tool, TASK_ID, f"tu-{tool}", success=True, was_cancelled=False)
    assert counting.reserve_calls == 0
    assert counting.settle_calls == 0
    assert counting.remaining(TASK_ID) == 0.05


# ---------------------------------------------------------------------------
# ACC-019 hooks leg: cancelled settle releases; second settle is a no-op
# ---------------------------------------------------------------------------
def test_acc019_cancelled_settle_releases_and_is_idempotent(counting):
    core = BudgetGuardCore(counting)
    reserved = core.reserve_for("shipping_quotes", TASK_ID, "tu-019")
    assert reserved["price"] == 0.02
    assert counting.remaining(TASK_ID) == pytest.approx(0.03)
    core.settle_for(
        "shipping_quotes", TASK_ID, "tu-019", success=False, was_cancelled=True
    )
    assert counting.remaining(TASK_ID) == pytest.approx(0.05)
    core.settle_for(
        "shipping_quotes", TASK_ID, "tu-019", success=False, was_cancelled=True
    )
    assert counting.remaining(TASK_ID) == pytest.approx(0.05)


def test_success_settle_charges_exactly_once(counting):
    core = BudgetGuardCore(counting)
    core.reserve_for("shipping_quotes", TASK_ID, "tu-ok")
    core.settle_for(
        "shipping_quotes", TASK_ID, "tu-ok", success=True, was_cancelled=False
    )
    assert counting.remaining(TASK_ID) == pytest.approx(0.03)
    core.settle_for(
        "shipping_quotes", TASK_ID, "tu-ok", success=True, was_cancelled=False
    )
    assert counting.remaining(TASK_ID) == pytest.approx(0.03)


# ---------------------------------------------------------------------------
# ACC-022: zero quota cancels pre-tools, no reservation created
# ---------------------------------------------------------------------------
def test_acc022_zero_quota_cancels_without_reservation(counting):
    core = BudgetGuardCore(counting)
    reason = core.check_quota({"usage_limits": {"remaining_credits": 0}})
    assert reason == "Monthly usage limit reached. Update limits in User Details."
    assert counting.reserve_calls == 0
    assert counting.remaining(TASK_ID) == 0.05
    assert core.check_quota({"usage_limits": {"remaining_credits": 5}}) is None


# ---------------------------------------------------------------------------
# ACC-024: claimed cap in invocation state is ignored (cap lives in ledger)
# ---------------------------------------------------------------------------
def test_acc024_claimed_larger_cap_is_ignored(counting):
    core = BudgetGuardCore(CountingLedger(cap=0.03))
    claimed = {"task_cap_usdc": 9.99, "usage_limits": {"remaining_credits": 9999}}
    assert core.check_quota(claimed) is None  # quota only; never a cap source
    first = core.reserve_for("shipping_quotes", TASK_ID, "tu-first")
    assert first["price"] == 0.02
    second = core.reserve_for("shipping_quotes", TASK_ID, "tu-second")
    assert second == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": pytest.approx(0.01),
    }


# ---------------------------------------------------------------------------
# ACC-016 buyer leg: spent cap blocks next paid call before tool/KMS/seller
# ---------------------------------------------------------------------------
def test_acc016_spent_cap_blocks_paid_attempt_before_seller():
    stack = make_stack(cap=0.03)
    # Spend the whole 0.03 cap through the real paid path (success settle).
    core = stack.core
    assert (
        core.reserve_for("store_applicable_coupons", TASK_ID, "tu-spend")["price"]
        == 0.03
    )
    core.settle_for(
        "store_applicable_coupons",
        TASK_ID,
        "tu-spend",
        success=True,
        was_cancelled=False,
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-016",
        ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[CartItem(product_id="fone-xyz", qty=1)],
        ),
    )
    assert result == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": 0.0,
    }
    assert stack.kms.calls == 0
    assert stack.transport.requests == []


def test_paid_reserve_result_carries_price(counting):
    core = BudgetGuardCore(counting)
    result = core.reserve_for("aggregator_coupons", TASK_ID, "tu-price")
    assert result["price"] == 0.01
    assert result["remaining"] == pytest.approx(0.04)


# ---------------------------------------------------------------------------
# Strands adapter (lazy): core blocked dict -> cancel_tool JSON string
# ---------------------------------------------------------------------------
def test_strands_adapter_maps_core_results():
    strands = pytest.importorskip("strands")
    assert strands is not None
    from buyer_api.hooks import create_budget_guard

    ledger = CountingLedger(cap=0.00)
    guard = create_budget_guard(ledger)
    event = SimpleNamespace(
        tool_use={"name": "shipping_quotes", "toolUseId": "tu-adapter"},
        invocation_state={"task_id": TASK_ID},
        cancel_tool=None,
        cancel=None,
        duration=1.0,
        exception=None,
    )
    guard.check_and_reserve(event)
    assert json.loads(event.cancel_tool) == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": 0.0,
    }
    quota_event = SimpleNamespace(
        invocation_state={"usage_limits": {"remaining_credits": 0}},
        cancel=None,
    )
    guard.check_quota(quota_event)
    assert quota_event.cancel == (
        "Monthly usage limit reached. Update limits in User Details."
    )


def test_core_modules_import_without_strands_or_boto3():
    code = (
        "import sys, buyer_api, buyer_api.hooks, buyer_api.signer, buyer_api.paid;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


def test_stub_transport_response_shape():
    # TransportResponse is the executor's only view of the seller HTTP layer.
    response = TransportResponse(status_code=200, json_body={"ok": True}, headers={})
    assert response.status_code == 200
    assert response.json_body == {"ok": True}
    assert AggregatorCouponsInput(product_id="fone-xyz").limit == 20
