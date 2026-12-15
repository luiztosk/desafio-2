"""Paid tools vs the real seller app (ACC-034 + happy paths) — Plan 23 §2.3.

Happy paths assert the full boundary: unsigned call, exactly one KMS sign,
one signed retry carrying BOTH proof headers, seller fake verify+settle
once each, and the reservation settled as spend.
"""

from types import SimpleNamespace

import pytest
from conftest import (
    TASK_ID,
    DivergentAmountTransport,
    FakeKmsSigner,
    make_stack,
)
from x402 import PaymentRequired, PaymentRequirements
from x402.http import encode_payment_required_header

from buyer_api.hooks import TOOL_PRICES_USDC
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    CartItem,
    ShippingQuoteInput,
    TransportResponse,
    _normalize_entry,
)


def _assert_dual_header_retry(stack, expected_requests=2):
    requests = stack.transport.requests
    assert len(requests) == expected_requests
    first, second = requests[0], requests[1]
    assert "PAYMENT-SIGNATURE" not in first["headers"]
    assert "X-PAYMENT" not in first["headers"]
    assert second["headers"]["PAYMENT-SIGNATURE"]
    assert second["headers"]["X-PAYMENT"] == second["headers"]["PAYMENT-SIGNATURE"]
    assert len(stack.fake_facilitator.verify_calls) == 1
    assert len(stack.fake_facilitator.settle_calls) == 1
    assert stack.fake_facilitator.verify_calls[0][0] == second["headers"]["X-PAYMENT"]
    return second


# ---------------------------------------------------------------------------
# Happy paths: 402 -> sign once -> retry 200 resource, settle success
# ---------------------------------------------------------------------------
def test_aggregator_happy_path(stack):
    result = stack.tools.aggregator_coupons(
        TASK_ID,
        "tu-agg",
        AggregatorCouponsInput(product_id="fone-xyz"),
    )
    codes = [item["code"] for item in result["coupons"]]
    # Integration (Plan 21 catalog scale-up merged via origin/main): the
    # expected aggregator list derives from sim-data (coupons whose store
    # sells fone-xyz, seller default limit) — size legitimately changed
    # 4 -> 10 coupons; no frozen ACC expectation asserts this exact list.
    from sim_data.catalog import CATALOG
    from sim_data.coupons import COUPON_DB

    expected_codes = [
        code
        for code, coupon in COUPON_DB.items()
        if coupon["store"] in CATALOG["fone-xyz"]["prices_by_store"]
    ]
    assert codes == expected_codes
    retry = _assert_dual_header_retry(stack)
    assert retry["method"] == "GET"
    assert retry["path"] == "/agregador/cupons"
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.99)


def test_applicable_happy_path(stack):
    result = stack.tools.store_applicable_coupons(
        TASK_ID,
        "tu-app",
        ApplicableCouponsInput(
            store="mara_stores",
            cart=[{"product_id": "fone-xyz", "qty": 1}],
            customer_profile={"first_purchase": []},
        ),
    )
    assert result == {
        "best_coupon": "DESCONTO20",
        # Per-store (Plan 60 S2): mara price 216.53, DESCONTO20 15% ->
        # 216.53 - round(216.53 * 0.15, 2) = 216.53 - 32.48 = 184.05
        # (verified against the live seller, not a guessed pin).
        "subtotal_after_discount": 184.05,
        "rules_applied": [],
    }
    retry = _assert_dual_header_retry(stack)
    assert retry["method"] == "POST"
    assert retry["path"] == "/loja/cupons/aplicaveis"
    assert stack.kms.calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.97)


def test_shipping_happy_path(stack):
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-ship",
        ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[CartItem(product_id="fone-xyz", qty=1)],
        ),
    )
    assert result["store"] == "libre_store"
    assert result["postal_code"] == "01310-000"
    assert result["options"] == [
        {"method": "standard", "cost": 15.55, "eta_days": 7},
        {"method": "express", "cost": 15.55, "eta_days": 2},
    ]
    retry = _assert_dual_header_retry(stack)
    assert retry["method"] == "POST"
    assert retry["path"] == "/entregas/cotacoes"
    assert stack.kms.calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.98)


# ---------------------------------------------------------------------------
# ACC-034: divergent live amount -> no sign, no retry, release, recorded once
# ---------------------------------------------------------------------------
def test_acc034_price_mismatch_never_signs_or_retries():
    inner_stack = make_stack(cap=1.00)
    divergent = DivergentAmountTransport(inner_stack.seller_transport, amount="99999")
    stack = make_stack(cap=1.00, transport=divergent, kms=FakeKmsSigner())
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-034",
        ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[{"product_id": "fone-xyz", "qty": 1}],
        ),
    )
    assert result["price_mismatch"] is True
    assert result["tool"] == "shipping_quotes"
    assert "amount" in result["reason"].lower()
    assert stack.kms.calls == 0
    assert len(divergent.requests) == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.recorder.count == 1
    assert stack.recorder.records[0]["tool"] == "shipping_quotes"
    assert stack.recorder.records[0]["tool_use_id"] == "tu-034"
    # The seller was never asked to verify the (never sent) proof.
    assert inner_stack.fake_facilitator.verify_calls == []
    assert inner_stack.fake_facilitator.settle_calls == []


def test_blocked_budget_never_calls_seller_or_kms():
    stack = make_stack(cap=0.00)
    result = stack.tools.aggregator_coupons(
        TASK_ID, "tu-blocked", AggregatorCouponsInput(product_id="fone-xyz")
    )
    assert result == {
        "blocked": "budget",
        "tool": "aggregator_coupons",
        "required": 0.01,
        "remaining": 0.0,
    }
    assert stack.transport.requests == []
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0


# ---------------------------------------------------------------------------
# Executor branches: unexpected 200-without-402, retry failure, header parse
# ---------------------------------------------------------------------------
class StubTransport:
    """Scripted transport returning queued responses (branch coverage)."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.requests = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.requests.append(
            {"method": method, "path": path, "headers": dict(headers or {})}
        )
        return self._responses.pop(0)


def _correct_402_body():
    return {
        "accepts": [
            {
                "scheme": "exact",
                "amount": "20000",
                "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                "network": "eip155:84532",
                "pay_to": "0x" + "11" * 20,
                "extra": {"name": "USDC", "version": "2"},
            }
        ]
    }


def test_unexpected_200_without_402_releases_reservation(stack):
    stack.executor.transport = StubTransport(
        [TransportResponse(status_code=200, json_body={"free": True}, headers={})]
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-200",
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )
    assert result["error"] == "unexpected_status_200"
    assert result["status"] == 200
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_retry_failure_releases_reservation(stack):
    stack.executor.transport = StubTransport(
        [
            TransportResponse(
                status_code=402, json_body=_correct_402_body(), headers={}
            ),
            TransportResponse(status_code=422, json_body={"detail": "bad"}, headers={}),
        ]
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-422",
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )
    assert result["error"] == "unexpected_status_422"
    assert stack.kms.calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.recorder.count == 0


def test_402_header_fallback_when_body_absent(stack):
    required = PaymentRequired(
        x402_version=2,
        error="Payment required",
        accepts=[
            PaymentRequirements(
                scheme="exact",
                network="eip155:84532",
                asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                amount="20000",
                pay_to="0x" + "11" * 20,
                max_timeout_seconds=3600,
                extra={"name": "USDC", "version": "2"},
            )
        ],
        extensions={"seller": "0x" + "11" * 20, "network": "eip155:84532"},
    )
    stack.executor.transport = StubTransport(
        [
            TransportResponse(
                status_code=402,
                json_body=None,
                headers={"PAYMENT-REQUIRED": encode_payment_required_header(required)},
            ),
            TransportResponse(status_code=200, json_body={"options": []}, headers={}),
        ]
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-hdr",
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )
    assert result == {"options": []}
    assert stack.kms.calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.98)


def test_402_body_preferred_over_header(stack):
    # Body says correct amount; header says wrong amount. Body-first parse
    # must win, so the call signs and succeeds (no mismatch record).
    wrong_header = PaymentRequired(
        x402_version=2,
        error="Payment required",
        accepts=[
            PaymentRequirements(
                scheme="exact",
                network="eip155:84532",
                asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                amount="99999",
                pay_to="0x" + "11" * 20,
                max_timeout_seconds=3600,
                extra={"name": "USDC", "version": "2"},
            )
        ],
    )
    stack.executor.transport = StubTransport(
        [
            TransportResponse(
                status_code=402,
                json_body=_correct_402_body(),
                headers={
                    "PAYMENT-REQUIRED": encode_payment_required_header(wrong_header)
                },
            ),
            TransportResponse(status_code=200, json_body={"options": [1]}, headers={}),
        ]
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-body-first",
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )
    assert result == {"options": [1]}
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0


def test_unparseable_402_is_mismatch_not_sign(stack):
    stack.executor.transport = StubTransport(
        [TransportResponse(status_code=402, json_body={"nope": 1}, headers={})]
    )
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-bad402",
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )
    assert result["price_mismatch"] is True
    assert stack.kms.calls == 0
    assert stack.recorder.count == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


# ---------------------------------------------------------------------------
# 402 normalization: missing object attributes (Phase 0 mutant retirement)
# ---------------------------------------------------------------------------
def test_normalize_entry_object_missing_asset_attr():
    # The root hardening mirror pins missing scheme/amount/network/pay_to/
    # timeout object attrs, but no collected test fed _normalize_entry an
    # object without ``asset`` — with the shared ``get`` lambda gone, the
    # per-field getattr default for "asset" needs its own killing pin.
    entry = SimpleNamespace(
        scheme="exact",
        amount="20000",
        network="eip155:84532",
        pay_to="0x" + "11" * 20,
    )
    assert _normalize_entry(entry) == {
        "scheme": "exact",
        "amount": "20000",
        "asset": None,
        "network": "eip155:84532",
        "pay_to": "0x" + "11" * 20,
        "extra": None,
    }


# ---------------------------------------------------------------------------
# Published-price mirror (test-only cross-check, Plan 23 §2.5)
# ---------------------------------------------------------------------------
def test_buyer_published_prices_match_seller_offers(stack):
    offers = stack.client.get("/offers").json()
    seller_prices = {route["route"]: route["price_usdc"] for route in offers["routes"]}
    assert (
        float(TOOL_PRICES_USDC["aggregator_coupons"])
        == seller_prices["/agregador/cupons"]
    )
    assert (
        float(TOOL_PRICES_USDC["store_applicable_coupons"])
        == seller_prices["/loja/cupons/aplicaveis"]
    )
    assert (
        float(TOOL_PRICES_USDC["shipping_quotes"])
        == seller_prices["/entregas/cotacoes"]
    )
