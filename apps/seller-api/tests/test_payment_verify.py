"""ACC-028/063/064: empty headers, forged/mismatched proofs, replay.

Also pins the §2.3 gate order around the dual-read headers
(precedence, body parsed only after gates 1-3, settle after the handler).
"""

import pytest
from conftest import TEST_SELLER, FakeFacilitator, build_client, mismatched_requirements

SHIPPING = "/entregas/cotacoes"
APPLICABLE = "/loja/cupons/aplicaveis"
AGGREGATOR = "/agregador/cupons"
SHIPPING_BODY = {"store": "libre_store", "postal_code": "01310-000", "cart": []}


def _assert_402_without_resource(response):
    assert response.status_code == 402
    body = response.json()
    assert "coupons" not in body
    assert "best_coupon" not in body
    assert "options" not in body


# ---------------------------------------------------------------------------
# ACC-028: empty / whitespace payment headers are unpaid, facilitator untouched
# ---------------------------------------------------------------------------
EMPTY_HEADER_CASES = [
    {"X-PAYMENT": ""},
    {"X-PAYMENT": "   "},
    {"PAYMENT-SIGNATURE": ""},
    {"PAYMENT-SIGNATURE": "   "},
    {"PAYMENT-SIGNATURE": "", "X-PAYMENT": ""},
    {"PAYMENT-SIGNATURE": "  ", "X-PAYMENT": " "},
]


@pytest.mark.parametrize("headers", EMPTY_HEADER_CASES)
def test_empty_or_whitespace_headers_are_unpaid_and_never_call_facilitator(headers):
    client, fake, _store = build_client()

    response = client.post(SHIPPING, json=SHIPPING_BODY, headers=headers)

    _assert_402_without_resource(response)
    assert fake.verify_calls == []
    assert fake.settle_calls == []


def test_get_route_empty_header_is_unpaid_and_never_calls_facilitator():
    client, fake, _store = build_client()

    response = client.get(AGGREGATOR, headers={"X-PAYMENT": ""})

    _assert_402_without_resource(response)
    assert fake.verify_calls == []
    assert fake.settle_calls == []


# ---------------------------------------------------------------------------
# Dual-read precedence (Plan 18 §2.3 step 1 / D5)
# ---------------------------------------------------------------------------
def test_payment_signature_wins_over_x_payment_when_non_empty():
    client, fake, _store = build_client()

    response = client.post(
        SHIPPING,
        json=SHIPPING_BODY,
        headers={"PAYMENT-SIGNATURE": "sig-proof", "X-PAYMENT": "legacy-proof"},
    )

    assert response.status_code == 200
    assert [payload for payload, _req in fake.verify_calls] == ["sig-proof"]
    assert [payload for payload, _req in fake.settle_calls] == ["sig-proof"]


def test_whitespace_payment_signature_falls_back_to_x_payment():
    client, fake, _store = build_client()

    response = client.post(
        SHIPPING,
        json=SHIPPING_BODY,
        headers={"PAYMENT-SIGNATURE": "   ", "X-PAYMENT": "legacy-proof"},
    )

    assert response.status_code == 200
    assert [payload for payload, _req in fake.verify_calls] == ["legacy-proof"]


# ---------------------------------------------------------------------------
# ACC-063: verify-negative / mismatched positive / exception => 402, no settle
# ---------------------------------------------------------------------------
def test_verify_negative_is_402_and_settle_never_called():
    client, fake, _store = build_client(FakeFacilitator(verify_valid=False))

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "forged-proof"}
    )

    _assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "9999"},
        {"asset": "USDT"},
        {"network": "eip155:1"},
        {"pay_to": "0x" + "22" * 20},
        {"scheme": "upto"},
        {"extra": {"name": "USDT", "version": "2"}},
        {"extra": {"name": "USDC", "version": "1"}},
    ],
)
def test_positive_verdict_with_mismatched_requirements_is_rejected(overrides):
    fake = FakeFacilitator(verify_requirements=mismatched_requirements(**overrides))
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "mismatched-proof"}
    )

    _assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


def test_verify_exception_is_402_and_settle_never_called():
    fake = FakeFacilitator(verify_exc=RuntimeError("facilitator unreachable"))
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "any-proof"}
    )

    _assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


def test_forged_proof_on_post_never_reaches_body_parsing():
    client, fake, _store = build_client(FakeFacilitator(verify_valid=False))

    response = client.post(
        SHIPPING,
        content=b"{not json",
        headers={"X-PAYMENT": "forged-proof", "Content-Type": "application/json"},
    )

    _assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


# ---------------------------------------------------------------------------
# Settle gate (§2.3 step 4): failure or exception withholds the resource
# ---------------------------------------------------------------------------
def test_settle_failure_withholds_resource_with_402():
    client, fake, _store = build_client(FakeFacilitator(settle_success=False))

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "valid-proof"}
    )

    _assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_settle_exception_withholds_resource_with_402():
    fake = FakeFacilitator(settle_exc=RuntimeError("settle unreachable"))
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "valid-proof"}
    )

    _assert_402_without_resource(response)
    assert len(fake.settle_calls) == 1


def test_successful_payment_returns_resource_and_payment_response_header():
    fake = FakeFacilitator(settle_header="encoded-settle-response")
    client, fake, _store = build_client(fake)

    response = client.get(AGGREGATOR, headers={"X-PAYMENT": "valid-proof"})

    assert response.status_code == 200
    assert response.json()["coupons"]
    assert response.headers["payment-response"] == "encoded-settle-response"
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_paid_post_routes_return_resources_after_valid_payment():
    client, fake, _store = build_client()

    applicable = client.post(
        APPLICABLE,
        json={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": ["libre_store"]},
        },
        headers={"X-PAYMENT": "proof-applicable"},
    )
    shipping = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "proof-shipping"}
    )

    assert applicable.status_code == 200
    assert set(applicable.json()) == {
        "best_coupon",
        "subtotal_after_discount",
        "rules_applied",
    }
    assert shipping.status_code == 200
    assert shipping.json()["options"]
    assert len(fake.settle_calls) == 2


# ---------------------------------------------------------------------------
# ACC-064: replayed proof rejected; facilitator verify called exactly once
# ---------------------------------------------------------------------------
def test_replayed_proof_is_402_and_verify_called_once():
    client, fake, _store = build_client()

    first = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "one-time-proof"}
    )
    second = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "one-time-proof"}
    )

    assert first.status_code == 200
    _assert_402_without_resource(second)
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_distinct_proofs_each_pass_the_replay_gate():
    client, fake, _store = build_client()

    first = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-one"})
    second = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-two"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(fake.verify_calls) == 2


def test_replay_store_expires_after_ttl():
    from seller_api.main import InMemoryReplayStore

    now = [1000.0]
    store = InMemoryReplayStore(ttl_seconds=60, clock=lambda: now[0])

    assert store.check_and_record("hash-a", "shipping_quotes") is True
    assert store.check_and_record("hash-a", "shipping_quotes") is False
    assert store.check_and_record("hash-b", "shipping_quotes") is True

    now[0] += 61.0
    assert store.check_and_record("hash-a", "shipping_quotes") is True
    assert store.check_and_record("hash-a", "shipping_quotes") is False


def test_requirements_match_extra_leg_direct():
    # Lib PaymentRequirements cannot represent extra=None/missing-version, so
    # the missing/wrong-extra legs are pinned directly on the matcher (S2).
    from types import SimpleNamespace

    from seller_api.main import _requirements_match, payment_requirements_for

    expected = payment_requirements_for("shipping_quotes", TEST_SELLER)
    base = {
        "scheme": "exact",
        "amount": "20000",
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
    }
    assert _requirements_match(
        SimpleNamespace(**base, extra={"name": "USDC", "version": "2"}), expected
    ) is True
    assert _requirements_match(SimpleNamespace(**base), expected) is False
    assert _requirements_match(SimpleNamespace(**base, extra=None), expected) is False
    assert _requirements_match(
        SimpleNamespace(**base, extra={"name": "USDC", "version": "1"}), expected
    ) is False
    assert _requirements_match(
        SimpleNamespace(**base, extra={"name": "USDC", "version": "2", "x": 1}),
        expected,
    ) is False
