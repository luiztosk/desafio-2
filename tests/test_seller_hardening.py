"""Root mirror mutation-hardening tests for seller_api (Plan 18 slice 4.3b).

The mutmut runner collects only root ``tests/``, so this file mirrors the
killing predicates of apps/seller-api/tests over the same public seams:
``create_app`` + ``TestClient`` with a scripted fake facilitator port, and
``HttpFacilitatorAdapter`` with a fake sync facilitator client. A few
predicates unreachable over HTTP (limit type errors, missing-attribute
requirements) are pinned with direct calls. No network is contacted.
"""

import hashlib
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from x402 import (
    PaymentPayload,
    PaymentPayloadV1,
    PaymentRequirements,
    SettleResponse,
    VerifyResponse,
)
from x402.http import (
    DEFAULT_FACILITATOR_URL,
    FacilitatorConfig,
    decode_payment_response_header,
    encode_payment_signature_header,
)

from seller_api import main as main_module
from seller_api.main import (
    HttpFacilitatorAdapter,
    InMemoryReplayStore,
    SettleResult,
    VerifyResult,
    _effective_limit,
    _requirements_match,
    _select_best_coupon,
    amount_smallest_unit,
    create_app,
    payment_requirements_for,
)

TEST_SELLER = "0x" + "11" * 20
AGGREGATOR = "/agregador/cupons"
APPLICABLE = "/loja/cupons/aplicaveis"
SHIPPING = "/entregas/cotacoes"
SHIPPING_BODY = {"store": "libre_store", "postal_code": "01310-000", "cart": []}

_counter = 0


def _proof() -> str:
    global _counter
    _counter += 1
    return f"proof-hardening-{_counter}"


@dataclass
class FakeFacilitator:
    """Scripted FacilitatorPort double recording every call."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    verify_none_requirements: bool = False
    verify_none_result: bool = False
    verify_exc: Exception | None = None
    settle_success: bool = True
    settle_header: str | None = None
    settle_exc: Exception | None = None
    settle_none_result: bool = False
    invalid_reason: str | None = None
    invalid_message: str | None = None
    error_reason: str | None = None
    error_message: str | None = None
    verify_calls: list = field(default_factory=list)
    settle_calls: list = field(default_factory=list)

    def verify(self, payload, requirements):
        self.verify_calls.append((payload, requirements))
        if self.verify_exc is not None:
            raise self.verify_exc
        if self.verify_none_result:
            return None
        # Explicit scripted reasons win verbatim regardless of the valid
        # flag; unset fields keep the legacy defaults byte-for-byte.
        invalid_reason = self.invalid_reason
        if invalid_reason is None and not self.verify_valid:
            invalid_reason = "forged_proof"
        if self.verify_none_requirements:
            return VerifyResult(
                is_valid=True,
                requirements=None,
                invalid_reason=invalid_reason,
                invalid_message=self.invalid_message,
            )
        returned = (
            self.verify_requirements
            if self.verify_requirements is not None
            else requirements
        )
        return VerifyResult(
            is_valid=self.verify_valid,
            requirements=returned,
            invalid_reason=invalid_reason,
            invalid_message=self.invalid_message,
        )

    def settle(self, payload, requirements):
        self.settle_calls.append((payload, requirements))
        if self.settle_exc is not None:
            raise self.settle_exc
        if self.settle_none_result:
            return None
        error_reason = self.error_reason
        if error_reason is None and not self.settle_success:
            error_reason = "settle_failed"
        return SettleResult(
            success=self.settle_success,
            response_header=self.settle_header if self.settle_success else None,
            error_reason=error_reason,
            error_message=self.error_message,
        )


def mismatched(**overrides):
    base = {
        "scheme": "exact",
        "network": "eip155:84532",
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "amount": "20000",
        "pay_to": TEST_SELLER,
        "max_timeout_seconds": 3600,
        "extra": {"name": "USDC", "version": "2"},
    }
    base.update(overrides)
    return PaymentRequirements(**base)


def build_client(fake=None, **create_kwargs):
    fake = fake if fake is not None else FakeFacilitator()
    store = create_kwargs.pop("replay_store", InMemoryReplayStore())
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=store,
        **create_kwargs,
    )
    return TestClient(app), fake, store


def get_aggregator(client, params=None, proof=None):
    return client.get(
        AGGREGATOR, params=params or {}, headers={"X-PAYMENT": proof or _proof()}
    )


def post_applicable(client, body, proof=None):
    return client.post(APPLICABLE, json=body, headers={"X-PAYMENT": proof or _proof()})


def applicable_body(store, cart, first):
    return {
        "store": store,
        "cart": cart,
        "customer_profile": {"first_purchase": first},
    }


def post_shipping(client, body, proof=None):
    return client.post(SHIPPING, json=body, headers={"X-PAYMENT": proof or _proof()})


def codes(response):
    return [item["code"] for item in response.json()["coupons"]]


def assert_402_without_resource(response):
    assert response.status_code == 402
    body = response.json()
    assert "coupons" not in body
    assert "best_coupon" not in body
    assert "options" not in body


# ---------------------------------------------------------------------------
# Offers, 402 terms, amount conversion (single price source)
# ---------------------------------------------------------------------------
def test_offers_exact_body_and_app_metadata():
    client, fake, _store = build_client()
    assert client.app.title == "desafio-2 seller-api"
    assert client.app.version == "0.1.0"

    response = client.get("/offers")

    assert response.status_code == 200
    assert response.json() == {
        "routes": [
            {
                "route": "/agregador/cupons",
                "price_usdc": 0.01,
                "coverage": "all_stores",
                "refresh": "static",
            },
            {
                "route": "/loja/cupons/aplicaveis",
                "price_usdc": 0.03,
                "coverage": "per_store_cart",
                "refresh": "static",
            },
            {
                "route": "/entregas/cotacoes",
                "price_usdc": 0.02,
                "coverage": "per_store_postal_code",
                "refresh": "static",
            },
        ],
        "currency": "USDC",
        "network": "eip155:84532",
        "seller": TEST_SELLER,
    }
    assert fake.verify_calls == [] and fake.settle_calls == []


@pytest.mark.parametrize(
    ("method", "route", "amount"),
    [
        ("GET", AGGREGATOR, "10000"),
        ("POST", APPLICABLE, "30000"),
        ("POST", SHIPPING, "20000"),
    ],
)
def test_402_terms_exact_for_each_route(method, route, amount):
    client, fake, _store = build_client()
    if method == "GET":
        response = client.get(route)
    else:
        response = client.post(route, json={})

    assert response.status_code == 402
    body = response.json()
    assert body["x402Version"] == 2
    assert body["error"] == "Payment required"
    assert len(body["accepts"]) == 1
    accept = body["accepts"][0]
    assert accept["scheme"] == "exact"
    assert accept["network"] == "eip155:84532"
    assert accept["asset"] == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert accept["amount"] == amount
    assert accept["payTo"] == TEST_SELLER
    assert accept["maxTimeoutSeconds"] == 3600
    assert body["extensions"] == {"seller": TEST_SELLER, "network": "eip155:84532"}

    from x402.http import decode_payment_required_header

    decoded = decode_payment_required_header(response.headers["payment-required"])
    assert decoded.model_dump(mode="json") == body
    assert fake.verify_calls == [] and fake.settle_calls == []


@pytest.mark.parametrize(
    ("usdc", "expected"),
    [
        (Decimal("0.01"), "10000"),
        (Decimal("0.03"), "30000"),
        (Decimal("0.02"), "20000"),
        (Decimal(1), "1000000"),
        (Decimal(0), "0"),
        (Decimal("0.000001"), "1"),
        (Decimal("1.5"), "1500000"),
    ],
)
def test_amount_smallest_unit_values(usdc, expected):
    assert amount_smallest_unit(usdc) == expected


def test_payment_requirements_for_each_route_exact():
    expected_amounts = {
        "aggregator_coupons": "10000",
        "store_applicable_coupons": "30000",
        "shipping_quotes": "20000",
    }
    for route_name, amount in expected_amounts.items():
        req = payment_requirements_for(route_name, TEST_SELLER)
        assert req.scheme == "exact"
        assert req.network == "eip155:84532"
        assert req.asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
        assert req.amount == amount
        assert req.pay_to == TEST_SELLER
        assert req.max_timeout_seconds == 3600


# ---------------------------------------------------------------------------
# Payment gate: headers, verify defects, settle withholding, replay
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [
        {"X-PAYMENT": ""},
        {"X-PAYMENT": "   "},
        {"PAYMENT-SIGNATURE": ""},
        {"PAYMENT-SIGNATURE": "   "},
        {"PAYMENT-SIGNATURE": "", "X-PAYMENT": ""},
        {"PAYMENT-SIGNATURE": "  ", "X-PAYMENT": " "},
        {},
    ],
)
def test_empty_or_whitespace_headers_unpaid_facilitator_untouched(headers):
    client, fake, _store = build_client()

    response = client.post(SHIPPING, json=SHIPPING_BODY, headers=headers)

    assert_402_without_resource(response)
    assert fake.verify_calls == [] and fake.settle_calls == []


def test_dual_header_precedence_and_whitespace_fallback():
    client, fake, _store = build_client()
    both = client.post(
        SHIPPING,
        json=SHIPPING_BODY,
        headers={"PAYMENT-SIGNATURE": "sig-proof", "X-PAYMENT": "legacy-proof"},
    )
    fallback = client.post(
        SHIPPING,
        json=SHIPPING_BODY,
        headers={"PAYMENT-SIGNATURE": "   ", "X-PAYMENT": "legacy-two"},
    )
    sig_only = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"PAYMENT-SIGNATURE": "sig-two"}
    )

    assert both.status_code == 200 and fallback.status_code == 200
    assert sig_only.status_code == 200
    assert [p for p, _r in fake.verify_calls] == [
        "sig-proof",
        "legacy-two",
        "sig-two",
    ]
    assert [p for p, _r in fake.settle_calls] == [
        "sig-proof",
        "legacy-two",
        "sig-two",
    ]


def test_verify_negative_is_402_settle_never_called():
    client, fake, _store = build_client(FakeFacilitator(verify_valid=False))

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "forged"}
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "9999"},
        {"asset": "USDT"},
        {"network": "eip155:1"},
        {"pay_to": "0x" + "22" * 20},
        {"scheme": "upto"},
    ],
)
def test_positive_verdict_with_each_mismatched_field_is_rejected(overrides):
    fake = FakeFacilitator(verify_requirements=mismatched(**overrides))
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "mismatched"}
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_positive_verdict_with_none_requirements_is_rejected():
    fake = FakeFacilitator(verify_none_requirements=True)
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "no-reqs"}
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_verify_returning_none_is_rejected():
    fake = FakeFacilitator(verify_none_result=True)
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "none-result"}
    )

    assert_402_without_resource(response)
    assert fake.settle_calls == []


def test_verify_exception_is_402_settle_never_called():
    fake = FakeFacilitator(verify_exc=RuntimeError("facilitator unreachable"))
    client, fake, _store = build_client(fake)

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "any-proof"}
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_forged_proof_on_post_never_reaches_body_parsing():
    client, fake, _store = build_client(FakeFacilitator(verify_valid=False))

    response = client.post(
        SHIPPING,
        content=b"{not json",
        headers={"X-PAYMENT": "forged", "Content-Type": "application/json"},
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


@pytest.mark.parametrize(
    "fake_kwargs",
    [
        {"settle_success": False},
        {"settle_exc": RuntimeError("settle unreachable")},
        {"settle_none_result": True},
    ],
)
def test_settle_failure_modes_withhold_resource(fake_kwargs):
    client, fake, _store = build_client(FakeFacilitator(**fake_kwargs))

    response = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "valid-proof"}
    )

    assert_402_without_resource(response)
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


def test_payment_response_header_present_only_when_settle_carries_one():
    fake = FakeFacilitator(settle_header="encoded-settle-response")
    client, fake, store = build_client(fake)
    with_header = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-h1"})
    without_client, _f2, _s2 = build_client()
    without_header = without_client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-h2"})

    assert with_header.status_code == 200
    assert with_header.headers["payment-response"] == "encoded-settle-response"
    assert without_header.status_code == 200
    assert "payment-response" not in without_header.headers
    assert store is not None


def test_replayed_proof_is_402_verify_called_once():
    client, fake, _store = build_client()
    first = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "one-time-proof"}
    )
    second = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": "one-time-proof"}
    )
    other_route = client.get(AGGREGATOR, headers={"X-PAYMENT": "one-time-proof"})
    distinct = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-two"})

    assert first.status_code == 200
    assert_402_without_resource(second)
    assert_402_without_resource(other_route)
    assert distinct.status_code == 200
    assert len(fake.verify_calls) == 2 and len(fake.settle_calls) == 2


def test_replay_store_ttl_exact_expiry_boundary():
    assert InMemoryReplayStore()._ttl_seconds == 3600
    now = [1000.0]
    store = InMemoryReplayStore(ttl_seconds=60, clock=lambda: now[0])

    assert store.check_and_record("hash-a", "shipping_quotes") is True
    assert store.check_and_record("hash-a", "shipping_quotes") is False
    assert store.check_and_record("hash-a", "aggregator_coupons") is False
    assert store.check_and_record("hash-b", "shipping_quotes") is True

    now[0] = 1059.0
    assert store.check_and_record("hash-a", "shipping_quotes") is False
    now[0] = 1060.0  # exact expiry instant: entry no longer live
    assert store.check_and_record("hash-a", "shipping_quotes") is True
    assert store.check_and_record("hash-a", "shipping_quotes") is False
    now[0] = 1119.0
    assert store.check_and_record("hash-a", "shipping_quotes") is False
    now[0] = 1120.0
    assert store.check_and_record("hash-a", "shipping_quotes") is True


def test_requirements_match_none_missing_and_equal():
    expected = payment_requirements_for("shipping_quotes", TEST_SELLER)
    assert _requirements_match(None, expected) is False
    assert _requirements_match(expected, expected) is True
    matching = SimpleNamespace(
        scheme="exact",
        amount="20000",
        asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        network="eip155:84532",
        pay_to=TEST_SELLER,
        extra={"name": "USDC", "version": "2"},
    )
    assert _requirements_match(matching, expected) is True
    missing_pay_to = SimpleNamespace(
        scheme="exact", amount="20000", asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e", network="eip155:84532"
    )
    assert _requirements_match(missing_pay_to, expected) is False


# ---------------------------------------------------------------------------
# HttpFacilitatorAdapter with a fake sync client
# ---------------------------------------------------------------------------
REQUIREMENTS = PaymentRequirements(
    scheme="exact",
    network="eip155:84532",
    asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    amount="20000",
    pay_to=TEST_SELLER,
    max_timeout_seconds=3600,
)


def _encoded(accepted=REQUIREMENTS):
    payload = PaymentPayload(
        x402_version=2,
        payload={"signature": "0xabc", "authorization": {}},
        accepted=accepted,
    )
    return encode_payment_signature_header(payload)


class FakeSyncClient:
    def __init__(self, config=None):
        self.config = config
        self.verify_response = VerifyResponse(is_valid=True, payer="0x" + "22" * 20)
        self.verify_exc = None
        self.settle_response = SettleResponse(
            success=True,
            transaction="0xtx123",
            network="eip155:84532",
            payer="0x" + "22" * 20,
            amount="20000",
        )
        self.settle_exc = None
        self.verify_calls = []
        self.settle_calls = []

    def verify(self, payload, requirements):
        self.verify_calls.append((payload, requirements))
        if self.verify_exc is not None:
            raise self.verify_exc
        return self.verify_response

    def settle(self, payload, requirements):
        self.settle_calls.append((payload, requirements))
        if self.settle_exc is not None:
            raise self.settle_exc
        return self.settle_response


def _adapter(monkeypatch):
    def _boom(config):  # injected client must never trigger lazy construction
        raise AssertionError("lazy facilitator client constructed unexpectedly")

    monkeypatch.setattr("x402.http.HTTPFacilitatorClientSync", _boom)
    client = FakeSyncClient()
    return HttpFacilitatorAdapter(client=client), client


def test_adapter_verify_success_accepted_requirements_win(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    other = REQUIREMENTS.model_copy(update={"amount": "30000"})

    result = adapter.verify(_encoded(), other)

    assert result.is_valid is True
    assert result.payer == "0x" + "22" * 20
    assert result.requirements == REQUIREMENTS
    assert len(client.verify_calls) == 1
    decoded, seen = client.verify_calls[0]
    assert isinstance(decoded, PaymentPayload)
    assert seen == other


def test_adapter_verify_payload_without_accepted_uses_argument(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    other = REQUIREMENTS.model_copy(update={"amount": "30000"})
    payload = PaymentPayload(
        x402_version=2,
        payload={"signature": "0xabc", "authorization": {}},
        accepted=REQUIREMENTS,
    )
    payload.accepted = None  # lib requires accepted on encode; clear post-hoc
    monkeypatch.setattr(
        main_module, "decode_payment_signature_header", lambda _s: payload
    )

    result = adapter.verify("anything", other)

    assert result.is_valid is True
    assert result.requirements == other
    assert len(client.verify_calls) == 1


def test_adapter_verify_invalid_fields_pass_through(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    client.verify_response = VerifyResponse(
        is_valid=False,
        invalid_reason="invalid_signature",
        invalid_message="signature recovery failed",
    )

    result = adapter.verify(_encoded(), REQUIREMENTS)

    assert result.is_valid is False
    assert result.invalid_reason == "invalid_signature"
    assert result.invalid_message == "signature recovery failed"
    assert len(client.verify_calls) == 1


def test_adapter_verify_undecodable_and_v1_payloads_fail_closed(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    v1 = PaymentPayloadV1(
        x402_version=1,
        scheme="exact",
        network="eip155:84532",
        payload={"signature": "0xabc", "authorization": {}},
    )
    encoded_v1 = encode_payment_signature_header(v1)

    for bad in ("!!!not-a-payment-payload!!!", encoded_v1):
        result = adapter.verify(bad, REQUIREMENTS)
        assert result.is_valid is False
        assert result.invalid_reason == "undecodable_payload"
        assert result.requirements == REQUIREMENTS
    assert client.verify_calls == []


def test_adapter_verify_client_exception_propagates(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    client.verify_exc = RuntimeError("facilitator unreachable")

    with pytest.raises(RuntimeError, match="facilitator unreachable"):
        adapter.verify(_encoded(), REQUIREMENTS)


def test_adapter_settle_success_carries_decodable_header(monkeypatch):
    adapter, client = _adapter(monkeypatch)

    result = adapter.settle(_encoded(), REQUIREMENTS)

    assert result.success is True
    assert result.response_header is not None
    decoded = decode_payment_response_header(result.response_header)
    assert decoded.success is True
    assert decoded.transaction == "0xtx123"
    assert len(client.settle_calls) == 1
    seen_payload, seen_requirements = client.settle_calls[0]
    assert isinstance(seen_payload, PaymentPayload)
    assert seen_requirements == REQUIREMENTS


def test_adapter_settle_failure_reported_without_header(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    client.settle_response = SettleResponse(
        success=False,
        transaction="",
        network="eip155:84532",
        error_reason="insufficient_funds",
        error_message="payer balance too low",
    )

    result = adapter.settle(_encoded(), REQUIREMENTS)

    assert result.success is False
    assert result.response_header is None
    assert result.error_reason == "insufficient_funds"
    assert result.error_message == "payer balance too low"


def test_adapter_settle_undecodable_fails_without_client_call(monkeypatch):
    adapter, client = _adapter(monkeypatch)

    result = adapter.settle("!!!not-a-payment-payload!!!", REQUIREMENTS)

    assert result.success is False
    assert result.error_reason == "undecodable_payload"
    assert client.settle_calls == []


def test_adapter_settle_client_exception_propagates(monkeypatch):
    adapter, client = _adapter(monkeypatch)
    client.settle_exc = RuntimeError("settle unreachable")

    with pytest.raises(RuntimeError, match="settle unreachable"):
        adapter.settle(_encoded(), REQUIREMENTS)


def test_adapter_settle_header_encoding_failure_still_succeeds(monkeypatch):
    adapter, _client = _adapter(monkeypatch)

    def _raise(_response):
        raise ValueError("unencodable response")

    monkeypatch.setattr(main_module, "encode_payment_response_header", _raise)

    result = adapter.settle(_encoded(), REQUIREMENTS)

    assert result.success is True
    assert result.response_header is None


def test_adapter_url_selection_explicit_env_default(monkeypatch):
    monkeypatch.setenv("FACILITATOR_URL", "http://env-facilitator.example")
    assert (
        HttpFacilitatorAdapter(facilitator_url="http://explicit.example")._url
        == "http://explicit.example"
    )
    assert HttpFacilitatorAdapter()._url == "http://env-facilitator.example"
    monkeypatch.delenv("FACILITATOR_URL")
    assert HttpFacilitatorAdapter()._url == "https://x402.org/facilitator"


def test_adapter_lazy_client_construction_caches_and_uses_url(monkeypatch):
    built = []

    def _factory(config):
        client = FakeSyncClient(config)
        built.append(client)
        return client

    monkeypatch.setattr("x402.http.HTTPFacilitatorClientSync", _factory)
    adapter = HttpFacilitatorAdapter(facilitator_url="http://fac.example")

    first = adapter.verify(_encoded(), REQUIREMENTS)
    second = adapter.verify(_encoded(), REQUIREMENTS)

    assert first.is_valid is True and second.is_valid is True
    assert len(built) == 1
    assert built[0].config.url == "http://fac.example"
    assert len(built[0].verify_calls) == 2


def test_create_app_facilitator_url_wiring_end_to_end(monkeypatch):
    built = []

    def _factory(config):
        client = FakeSyncClient(config)
        built.append(client)
        return client

    monkeypatch.setattr("x402.http.HTTPFacilitatorClientSync", _factory)
    app = create_app(seller_address=TEST_SELLER, facilitator_url="http://wired.example")
    client = TestClient(app)
    accepted = payment_requirements_for("shipping_quotes", TEST_SELLER)
    proof = _encoded(accepted=accepted)

    first = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"PAYMENT-SIGNATURE": proof}
    )
    second = client.post(
        SHIPPING, json=SHIPPING_BODY, headers={"PAYMENT-SIGNATURE": proof}
    )

    assert first.status_code == 200
    assert first.json()["options"]
    assert_402_without_resource(second)  # default replay store is live
    assert len(built) == 1
    assert built[0].config.url == "http://wired.example"
    assert len(built[0].verify_calls) == 1
    assert len(built[0].settle_calls) == 1


def test_create_app_seller_resolution_env_explicit_default(monkeypatch):
    monkeypatch.setenv("SELLER_ADDRESS", "0x" + "33" * 20)
    env_client = TestClient(create_app(facilitator=FakeFacilitator()))
    assert env_client.get("/offers").json()["seller"] == "0x" + "33" * 20

    explicit = TestClient(
        create_app(seller_address=TEST_SELLER, facilitator=FakeFacilitator())
    )
    assert explicit.get("/offers").json()["seller"] == TEST_SELLER

    monkeypatch.delenv("SELLER_ADDRESS")
    default_client = TestClient(create_app(facilitator=FakeFacilitator()))
    assert default_client.get("/offers").json()["seller"] == "0x" + "00" * 20


def test_module_level_app_offers_seller(monkeypatch):
    import os

    response = TestClient(main_module.app).get("/offers")
    expected = os.getenv("SELLER_ADDRESS", "0x" + "00" * 20)
    assert response.status_code == 200
    assert response.json()["seller"] == expected


# ---------------------------------------------------------------------------
# Aggregator resources: filter, limit, cap
# ---------------------------------------------------------------------------
def test_aggregator_exact_items_after_payment_verify_settle_once():
    client, fake, _store = build_client()

    response = get_aggregator(client)

    assert response.status_code == 200
    assert response.json() == {
        "coupons": [
            {
                "store": "libre_store",
                "code": "PRIMEIRA30",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": True,
            },
            {
                "store": "mara_stores",
                "code": "DESCONTO20",
                "discount_pct": 15.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "BLACK20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "ELETRO10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "GAMER10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "SOFT10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "CASA20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "JOGO20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "TECH25",
                "discount_pct": 25.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "SETUP25",
                "discount_pct": 25.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "CELULAR35",
                "discount_pct": 35.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "AUDIO40",
                "discount_pct": 40.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "SMART5",
                "discount_pct": 5.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": True,
            },
        ]
    }
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1
    _payload, seen = fake.verify_calls[0]
    assert seen.amount == "10000"


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"product_id": "prod_1004el730"}, ["PRIMEIRA30", "ELETRO10", "GAMER10", "SOFT10", "CELULAR35"]),
        ({"product_id": "prod_1007el395"}, ["DESCONTO20", "CASA20", "JOGO20", "SMART5"]),
        (
            {"product_id": "fone-xyz"},
            ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"],
        ),
        ({"product_id": "no-such-product"}, []),
        ({"product_id": "prod_1004el730", "limit": 1}, ["PRIMEIRA30"]),
    ],
)
def test_aggregator_product_filter_and_composition(params, expected):
    client, fake, _store = build_client()

    response = get_aggregator(client, params)

    assert response.status_code == 200
    assert codes(response) == expected
    assert len(fake.settle_calls) == 1


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (None, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"]),
        (1, ["PRIMEIRA30"]),
        (2, ["PRIMEIRA30", "DESCONTO20"]),
        (0, []),
        (-1, []),
        (100, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"]),
        ("abc", ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"]),
    ],
)
def test_aggregator_limit_rows(limit, expected):
    client, _fake, _store = build_client()
    params = {} if limit is None else {"limit": limit}

    response = get_aggregator(client, params)

    assert response.status_code == 200
    assert codes(response) == expected


def test_aggregator_cap_twenty_with_many_coupons(monkeypatch):
    for index in range(25):
        monkeypatch.setitem(
            main_module.COUPON_DB,
            f"FAKE{index:02d}",
            {
                "store": "libre_store",
                "discount_pct": 5.0,
                "min_total_brl": 0.0,
                "category": None,
                "first_purchase_only": False,
            },
        )
    client, _fake, _store = build_client()

    default = get_aggregator(client)
    capped = get_aggregator(client, {"limit": 100})
    three = get_aggregator(client, {"limit": 3})

    assert len(codes(default)) == 20
    assert codes(default)[0] == "PRIMEIRA30"
    assert codes(default)[-1] == "FAKE06"
    assert codes(capped) == codes(default)
    assert codes(three) == ["PRIMEIRA30", "DESCONTO20", "BLACK20"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 20),
        ("3", 3),
        (0, 0),
        (-1, 0),
        (100, 20),
        ("abc", 20),
        ([], 20),
        (2.9, 2),
    ],
)
def test_effective_limit_direct_rows(raw, expected):
    assert _effective_limit(raw) == expected


# ---------------------------------------------------------------------------
# Applicable coupons: eligibility matrix, boundaries, profile shapes, 422
# ---------------------------------------------------------------------------
def _applicable(client, store, cart, first):
    return post_applicable(client, applicable_body(store, cart, first))


def test_applicable_acc029_primeira_wins_stable_tie():
    client, fake, _store = build_client()

    response = _applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 163.81,
        "rules_applied": ["first_purchase"],
    }
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1
    assert fake.verify_calls[0][1].amount == "30000"


def test_applicable_delta1_eletro_and_true_null_legs():
    client, _fake, _store = build_client()

    eletro = _applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )
    null_leg = _applicable(
        client, "libre_store", [{"product_id": "prod_2003hw286", "qty": 1}], []
    )

    assert eletro.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }
    assert null_leg.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 806.89,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    ("store", "cart", "first", "expected"),
    [
        # DESCONTO20 at mara: fone-xyz mara 216.53 >= min 200.
        (
            "mara_stores",
            [{"product_id": "fone-xyz", "qty": 1}],
            [],
            {
                "best_coupon": "DESCONTO20",
                "subtotal_after_discount": 184.05,
                "rules_applied": [],
            },
        ),
        # Per-store price below BLACK20 minimum at china (57.73 x 5 =
        # 288.65 < 300): no coupon.
        (
            "china_store",
            [{"product_id": "prod_4006so772", "qty": 5}],
            [],
            {
                "best_coupon": None,
                "subtotal_after_discount": 288.65,
                "rules_applied": [],
            },
        ),
        # Just below threshold.
        (
            "mara_stores",
            [{"product_id": "prod_1005el158", "qty": 1}],
            [],
            {
                "best_coupon": None,
                "subtotal_after_discount": 178.97,
                "rules_applied": [],
            },
        ),
        # Below minimum despite first purchase.
        (
            "libre_store",
            [{"product_id": "prod_4006so772", "qty": 1}],
            ["libre_store"],
            {
                "best_coupon": None,
                "subtotal_after_discount": 51.43,
                "rules_applied": [],
            },
        ),
        # qty multiplies the per-store price (175.14 x 2).
        (
            "china_store",
            [{"product_id": "fone-xyz", "qty": 2}],
            [],
            {
                "best_coupon": "BLACK20",
                "subtotal_after_discount": 280.22,
                "rules_applied": [],
            },
        ),
        # Store mismatch: libre coupons never apply to a mara cart.
        (
            "mara_stores",
            [{"product_id": "fone-xyz", "qty": 1}],
            ["mara_stores"],
            {
                "best_coupon": "DESCONTO20",
                "subtotal_after_discount": 184.05,
                "rules_applied": [],
            },
        ),
        # Empty cart: zero subtotal, no coupon.
        (
            "libre_store",
            [],
            ["libre_store"],
            {"best_coupon": None, "subtotal_after_discount": 0.0, "rules_applied": []},
        ),
    ],
)
def test_applicable_eligibility_rows(store, cart, first, expected):
    client, _fake, _store = build_client()

    response = _applicable(client, store, cart, first)

    assert response.status_code == 200
    assert response.json() == expected


def test_applicable_category_every_item_and_first_purchase_gates():
    client, _fake, _store = build_client()
    mixed = [
        {"product_id": "fone-xyz", "qty": 1},
        {"product_id": "prod_2003hw286", "qty": 1},
    ]

    no_first = _applicable(client, "libre_store", mixed, [])
    first = _applicable(client, "libre_store", mixed, ["libre_store"])
    hardware_first = _applicable(
        client,
        "libre_store",
        [{"product_id": "prod_2003hw286", "qty": 1}],
        ["libre_store"],
    )
    other_store_first = _applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["mara_stores"],
    )

    assert no_first.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 988.90,
        "rules_applied": [],
    }
    assert first.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 890.01,
        "rules_applied": ["first_purchase"],
    }
    assert hardware_first.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 726.20,
        "rules_applied": ["first_purchase"],
    }
    assert other_store_first.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    "body",
    [
        {
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {},
        },
        {
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": None},
        },
        {
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": None,
        },
        {
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": "weird",
        },
        {"store": "libre_store", "cart": [{"product_id": "fone-xyz", "qty": 1}]},
    ],
)
def test_applicable_profile_shapes_without_first_purchase(body):
    client, _fake, _store = build_client()

    response = post_applicable(client, body)

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # Missing cart defaults to [] (zero subtotal; empty-cart store
        # check skipped). Missing store with a cart is 422, pinned by
        # test_applicable_missing_store_is_422_* below.
        (
            {
                "store": "libre_store",
                "customer_profile": {"first_purchase": ["libre_store"]},
            },
            {"best_coupon": None, "subtotal_after_discount": 0.0, "rules_applied": []},
        ),
    ],
)
def test_applicable_missing_store_or_cart_defaults(body, expected):
    client, _fake, _store = build_client()

    response = post_applicable(client, body)

    assert response.status_code == 200
    assert response.json() == expected


def test_applicable_qty_default_and_string_qty():
    client, _fake, _store = build_client()

    no_qty = _applicable(
        client, "libre_store", [{"product_id": "fone-xyz"}], ["libre_store"]
    )
    string_qty = _applicable(
        client, "china_store", [{"product_id": "fone-xyz", "qty": "2"}], []
    )

    assert no_qty.json()["subtotal_after_discount"] == 163.81
    assert string_qty.json() == {
        "best_coupon": "BLACK20",
        "subtotal_after_discount": 280.22,
        "rules_applied": [],
    }


def test_applicable_subtotal_and_discount_rounding(monkeypatch):
    monkeypatch.setitem(
        main_module.CATALOG["fone-xyz"]["prices_by_store"], "libre_store", 33.337
    )
    client, _fake, _store = build_client()
    below_min = _applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )
    assert below_min.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 33.34,
        "rules_applied": [],
    }

    monkeypatch.setitem(
        main_module.CATALOG["fone-xyz"]["prices_by_store"], "libre_store", 199.99
    )
    discounted = _applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )
    assert discounted.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 179.99,
        "rules_applied": ["first_purchase"],
    }


def test_applicable_higher_pct_later_coupon_wins(monkeypatch):
    monkeypatch.setitem(
        main_module.COUPON_DB,
        "TESTHIGH50",
        {
            "store": "libre_store",
            "discount_pct": 50.0,
            "min_total_brl": 0.0,
            "category": None,
            "first_purchase_only": False,
        },
    )
    client, _fake, _store = build_client()

    response = _applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.json() == {
        "best_coupon": "TESTHIGH50",
        "subtotal_after_discount": 91.0,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    ("cart", "detail"),
    [
        (
            [{"product_id": "no-such-product", "qty": 1}],
            "unknown product_id: no-such-product",
        ),
        (
            [
                {"product_id": "fone-xyz", "qty": 1},
                {"product_id": "no-such-product", "qty": 1},
            ],
            "unknown product_id: no-such-product",
        ),
        ("not-a-list", "cart must be a list of items"),
        ([123], "unknown product_id: None"),
        ([{"product_id": 123, "qty": 1}], "unknown product_id: 123"),
        # Unhashable product_id: the str guard must short-circuit the lookup.
        ([{"product_id": ["x"], "qty": 1}], "unknown product_id: ['x']"),
    ],
)
def test_applicable_bad_cart_is_422_without_settlement(cart, detail):
    client, fake, _store = build_client()

    response = _applicable(client, "libre_store", cart, ["libre_store"])

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


# ---------------------------------------------------------------------------
# Shipping quotes: oracle formula rows, mara boundary, 422s
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("store", "postal_code", "cart", "cost", "eta_std", "eta_exp"),
    [
        (
            "libre_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            15.55,
            7,
            2,
        ),
        (
            "libre_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            70.80,
            7,
            2,
        ),
        (
            "china_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            10.35,
            15,
            3,
        ),
        (
            "china_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            48.60,
            15,
            3,
        ),
        # mara at/above threshold: free regardless of distance.
        (
            "mara_stores",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            0.00,
            5,
            2,
        ),
        # mara below threshold at its per-store price (125.04 < 199): flat.
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "fone-abc", "qty": 1}],
            20.00,
            5,
            2,
        ),
        # qty pushes mara over threshold (68.96 x 3 = 206.88).
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4006so772", "qty": 3}],
            0.00,
            5,
            2,
        ),
        # mara below threshold: flat 20.00.
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4005so418", "qty": 1}],
            20.00,
            5,
            2,
        ),
        (
            "mara_stores",
            "20000-000",
            [{"product_id": "prod_4006so772", "qty": 2}],
            20.00,
            5,
            2,
        ),
        (
            "libre_store",
            "30130-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            20.75,
            7,
            2,
        ),
        (
            "china_store",
            "90000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            20.70,
            15,
            3,
        ),
        # Empty cart: libre still prices by distance; mara pays flat.
        ("libre_store", "01310-000", [], 15.55, 7, 2),
        ("mara_stores", "01310-000", [], 20.00, 5, 2),
    ],
)
def test_shipping_formula_rows(store, postal_code, cart, cost, eta_std, eta_exp):
    client, fake, _store = build_client()

    response = post_shipping(
        client, {"store": store, "postal_code": postal_code, "cart": cart}
    )

    assert response.status_code == 200
    assert response.json() == {
        "store": store,
        "postal_code": postal_code,
        "options": [
            {"method": "standard", "cost": cost, "eta_days": eta_std},
            {"method": "express", "cost": cost, "eta_days": eta_exp},
        ],
    }
    assert fake.verify_calls[0][1].amount == "20000"
    assert len(fake.settle_calls) == 1


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (
            {
                "store": "no_such_store",
                "postal_code": "01310-000",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            "unknown store for product: no_such_store not sold fone-xyz",
        ),
        (
            {
                "store": "libre_store",
                "postal_code": "99999-99",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            "CEP inválido: informe 8 dígitos (ex.: 01310-000)",
        ),
        # mara validates the postal code even though its cost is flat.
        (
            {
                "store": "mara_stores",
                "postal_code": "99999-99",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            "CEP inválido: informe 8 dígitos (ex.: 01310-000)",
        ),
        (
            {
                "store": "libre_store",
                "postal_code": "01310-000",
                "cart": [{"product_id": "no-such-product", "qty": 1}],
            },
            "unknown product_id: no-such-product",
        ),
        ({}, "CEP inválido: informe 8 dígitos (ex.: 01310-000)"),
        # Missing store defaults to "" and is reported verbatim.
        (
            {
                "postal_code": "01310-000",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            "unknown store for product:  not sold fone-xyz",
        ),
    ],
)
def test_shipping_unknown_refs_are_422_without_settlement(body, detail):
    client, fake, _store = build_client()

    response = post_shipping(client, body)

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


# ---------------------------------------------------------------------------
# Round-1 survivor killers (mutation run 1: 28 seller_api survivors).
# Where a mutant is masked at HTTP level (lib defaults, downstream guards),
# the test observes the injected port/class seam instead of the wire body.
# ---------------------------------------------------------------------------
def test_effective_limit_none_never_calls_int(monkeypatch):
    real_int = int
    calls = []

    def spy_int(*args, **kwargs):
        calls.append(args)
        return real_int(*args, **kwargs)

    # Shadow int only inside the seller module namespace (function globals).
    monkeypatch.setattr(main_module, "int", spy_int, raising=False)
    assert _effective_limit(None) == 20
    assert calls == []


def test_select_best_coupon_no_eligible_returns_none_code():
    assert _select_best_coupon("libre_store", 0.0, [], []) == (None, None)
    code, coupon = _select_best_coupon(
        "libre_store", 200.0, [{"product_id": "fone-xyz", "qty": 1}], []
    )
    assert code == "ELETRO10"
    assert coupon["store"] == "libre_store"


def _raw_coupon(store):
    return {
        "store": store,
        "discount_pct": 10.0,
        "min_total_brl": 0.0,
        "category": None,
        "first_purchase_only": False,
    }


def test_applicable_missing_store_is_422_even_with_empty_store_coupon(monkeypatch):
    # Plan 60 S2/ACC-085: a missing store has no prices_by_store entry, so
    # the cart is never priced (not even at another store's price), and
    # coupon selection is never reached.
    monkeypatch.setitem(main_module.COUPON_DB, "TESTEMPTY", _raw_coupon(""))
    client, fake, _store = build_client()

    response = post_applicable(
        client,
        {
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": []},
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "unknown store for product:  not sold fone-xyz"
    }
    assert fake.settle_calls == []


def test_applicable_missing_store_does_not_default_to_xxxx(monkeypatch):
    monkeypatch.setitem(main_module.COUPON_DB, "TESTXXXX", _raw_coupon("XXXX"))
    client, _fake, _store = build_client()

    response = post_applicable(
        client,
        {
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": []},
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "unknown store for product:  not sold fone-xyz"
    }


def test_applicable_profile_without_first_purchase_key_defaults_empty_list(
    monkeypatch,
):
    seen = {}
    real_select = main_module._select_best_coupon

    def spy(store, subtotal, cart, first_purchase_stores):
        seen["first"] = first_purchase_stores
        return real_select(store, subtotal, cart, first_purchase_stores)

    monkeypatch.setattr(main_module, "_select_best_coupon", spy)
    client, _fake, _store = build_client()

    response = post_applicable(
        client,
        {
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {},
        },
    )

    assert response.status_code == 200
    assert response.json()["best_coupon"] == "ELETRO10"
    assert seen["first"] == []


def test_shipping_cost_rounds_to_two_decimals(monkeypatch):
    # 8.004 + 0.13 x 5 km = 8.654 -> 8.65 at round(..., 2), 8.654 at round(..., 3).
    monkeypatch.setitem(main_module.SHIPPING_BASE, "libre_store", 8.004)
    client, _fake, _store = build_client()

    response = post_shipping(
        client,
        {
            "store": "libre_store",
            "postal_code": "01310-000",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
        },
    )

    assert response.status_code == 200
    assert response.json()["options"][0]["cost"] == 8.65


def test_adapter_verify_decoded_without_accepted_attribute_uses_argument(
    monkeypatch,
):
    adapter, client = _adapter(monkeypatch)
    other = REQUIREMENTS.model_copy(update={"amount": "30000"})
    payload = PaymentPayload(
        x402_version=2,
        payload={"signature": "0xabc", "authorization": {}},
        accepted=REQUIREMENTS,
    )
    del payload.accepted  # lib requires accepted on encode; delete post-hoc
    monkeypatch.setattr(
        main_module, "decode_payment_signature_header", lambda _s: payload
    )

    result = adapter.verify("anything", other)

    assert result.is_valid is True
    assert result.requirements == other
    assert len(client.verify_calls) == 1


def test_settle_receives_expected_requirements():
    client, fake, _store = build_client()

    response = post_shipping(client, SHIPPING_BODY)

    assert response.status_code == 200
    _payload, seen = fake.settle_calls[0]
    assert seen.scheme == "exact"
    assert seen.amount == "20000"
    assert seen.asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert seen.network == "eip155:84532"
    assert seen.pay_to == TEST_SELLER


def test_x402_response_construction_kwargs_and_dump_mode(monkeypatch):
    real = main_module.PaymentRequired
    seen = {}

    class SpyPaymentRequired(real):
        def __init__(self, **kwargs):
            seen["init"] = kwargs
            super().__init__(**kwargs)

        def model_dump(self, **kwargs):
            seen["mode"] = kwargs.get("mode")
            return super().model_dump(**kwargs)

    monkeypatch.setattr(main_module, "PaymentRequired", SpyPaymentRequired)

    response = main_module._x402_response("shipping_quotes", TEST_SELLER)

    assert response.status_code == 402
    assert seen["init"]["x402_version"] == 2
    assert seen["mode"] == "json"


def test_requirements_match_missing_each_attribute_is_false():
    expected = payment_requirements_for("shipping_quotes", TEST_SELLER)
    full = {
        "scheme": "exact",
        "amount": "20000",
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
    }
    for missing in full:
        candidate = SimpleNamespace(**{k: v for k, v in full.items() if k != missing})
        assert _requirements_match(candidate, expected) is False


def test_check_payment_hashes_proof_with_utf8_encoding():
    from x402.http import PAYMENT_SIGNATURE_HEADER

    recorded = []

    class SpyStr(str):
        def encode(self, encoding="utf-8", errors="strict"):
            recorded.append(encoding)
            return super().encode(encoding, errors)

    fake = FakeFacilitator()
    request = SimpleNamespace(headers={PAYMENT_SIGNATURE_HEADER: SpyStr("proof-utf8")})

    result = main_module._check_payment(
        "shipping_quotes", request, TEST_SELLER, fake, InMemoryReplayStore()
    )

    assert isinstance(result, tuple)
    assert result[0] == "proof-utf8"
    assert recorded == ["utf-8"]


def test_replay_store_receives_proof_hash_and_route_name():
    class RecordingStore:
        def __init__(self):
            self.calls = []

        def check_and_record(self, proof_hash, route):
            self.calls.append((proof_hash, route))
            return True

    store = RecordingStore()
    client, _fake, _store = build_client(replay_store=store)

    response = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-route"})

    assert response.status_code == 200
    expected_hash = hashlib.sha256(b"proof-route").hexdigest()
    assert store.calls == [(expected_hash, "aggregator_coupons")]


def test_create_app_honors_injected_replay_store():
    class BlockingStore:
        def __init__(self):
            self.calls = []

        def check_and_record(self, proof_hash, route):
            self.calls.append((proof_hash, route))
            return False

    store = BlockingStore()
    client, fake, _store = build_client(replay_store=store)

    response = client.get(AGGREGATOR, headers={"X-PAYMENT": "proof-blocked"})

    assert_402_without_resource(response)
    assert len(store.calls) == 1
    assert fake.verify_calls == []


def test_create_app_passes_title_and_version_kwargs(monkeypatch):
    real_fastapi = main_module.FastAPI
    seen = {}

    class SpyFastAPI(real_fastapi):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(main_module, "FastAPI", SpyFastAPI)

    create_app(seller_address=TEST_SELLER, facilitator=FakeFacilitator())

    assert seen.get("title") == "desafio-2 seller-api"
    assert seen.get("version") == "0.1.0"


# ---------------------------------------------------------------------------
# Plan 40 §6 mutation hardening: _requirements_match extra leg (survivor
# seller_api.main.x__requirements_match__mutmut_52 baseline: getattr default
# removal on candidate.extra survived because no root test exercised a
# candidate whose prior legs all match but which lacks `.extra` entirely).
# ---------------------------------------------------------------------------
def test_requirements_match_candidate_without_extra_attribute_is_false():
    expected = payment_requirements_for("shipping_quotes", TEST_SELLER)
    candidate = SimpleNamespace(
        scheme="exact",
        amount="20000",
        asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        network="eip155:84532",
        pay_to=TEST_SELLER,
        # deliberately no `extra` attribute at all
    )
    assert _requirements_match(candidate, expected) is False


@pytest.mark.parametrize(
    "extra",
    [
        None,
        {"name": "USDT", "version": "2"},
        {"name": "USDC", "version": "1"},
        {"name": "USDC", "version": "2", "surprise": "key"},
        {"name": "USDC"},
        {"version": "2"},
        {},
    ],
)
def test_requirements_match_extra_leg_refuses_any_non_exact_extra(extra):
    expected = payment_requirements_for("shipping_quotes", TEST_SELLER)
    assert expected.extra == {"name": "USDC", "version": "2"}
    candidate = SimpleNamespace(
        scheme="exact",
        amount="20000",
        asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        network="eip155:84532",
        pay_to=TEST_SELLER,
        extra=extra,
    )
    assert _requirements_match(candidate, expected) is False
    exact = SimpleNamespace(
        scheme="exact",
        amount="20000",
        asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        network="eip155:84532",
        pay_to=TEST_SELLER,
        extra={"name": "USDC", "version": "2"},
    )
    assert _requirements_match(exact, expected) is True


# ---------------------------------------------------------------------------
# Plan 42 root mirror (M*): CDP selection precedence + partial-env fail
# closed + sentinel absence. Reuses FakeSyncClient above via a recording
# factory harness; no second fake class is introduced. Mutants killed here:
# and->or on both-set, CDP-vs-FACILITATOR_URL flip, explicit-arg flip,
# raise->fallback, dict->url-only config, eager construction, and
# error-message value interpolation.
# ---------------------------------------------------------------------------
_CDP_ID = "sentinel-hardening-id-41ac"
_CDP_SECRET = "sentinel-hardening-secret-41ac"


def _cdp_env(monkeypatch, key_id=None, key_secret=None, facilitator_url=None):
    values = {
        "CDP_API_KEY_ID": key_id,
        "CDP_API_KEY_SECRET": key_secret,
        "FACILITATOR_URL": facilitator_url,
    }
    for name, value in values.items():
        monkeypatch.delenv(name, raising=False)
        if value is not None:
            monkeypatch.setenv(name, value)


def _selection_harness():
    seen = SimpleNamespace(
        config={
            "url": "https://api.cdp.coinbase.com/platform/v2/x402",
            "create_headers": None,
        },
        cdp_calls=[],
        header_calls=[],
        http_seen=[],
        exc=None,
    )

    def _headers(*args, **kwargs):
        seen.header_calls.append((args, kwargs))
        return {}

    def _cdp_factory():
        seen.cdp_calls.append(True)
        if seen.exc is not None:
            raise seen.exc
        return seen.config

    def _http_factory(config):
        client = FakeSyncClient(config)
        seen.http_seen.append((config, client))
        return client

    seen.config["create_headers"] = _headers
    seen.cdp_factory = _cdp_factory
    seen.http_factory = _http_factory
    return seen


def _selection_adapter(seen, **kwargs):
    return HttpFacilitatorAdapter(
        cdp_config_factory=seen.cdp_factory,
        http_client_factory=seen.http_factory,
        **kwargs,
    )


def test_cdp_both_set_dict_identity_lazy_and_cached(monkeypatch):
    _cdp_env(monkeypatch, key_id=_CDP_ID, key_secret=_CDP_SECRET)
    seen = _selection_harness()
    adapter = _selection_adapter(seen)
    assert seen.cdp_calls == [] and seen.http_seen == []

    assert adapter.verify(_encoded(), REQUIREMENTS).is_valid is True
    assert adapter.settle(_encoded(), REQUIREMENTS).success is True

    assert len(seen.cdp_calls) == 1
    assert len(seen.http_seen) == 1
    assert seen.http_seen[0][0] is seen.config
    assert seen.http_seen[0][0]["create_headers"] is seen.config["create_headers"]
    assert seen.header_calls == []
    assert len(seen.http_seen[0][1].verify_calls) == 1
    assert len(seen.http_seen[0][1].settle_calls) == 1


def test_cdp_beats_facilitator_url_env(monkeypatch):
    _cdp_env(
        monkeypatch,
        key_id=_CDP_ID,
        key_secret=_CDP_SECRET,
        facilitator_url="http://env-facilitator.example",
    )
    seen = _selection_harness()
    adapter = _selection_adapter(seen)
    assert adapter._url == "http://env-facilitator.example"

    assert adapter.verify(_encoded(), REQUIREMENTS).is_valid is True

    assert len(seen.cdp_calls) == 1
    assert seen.http_seen[0][0] is seen.config


def test_explicit_url_beats_cdp_env_and_empty_arg_does_not(monkeypatch):
    _cdp_env(monkeypatch, key_id=_CDP_ID, key_secret=_CDP_SECRET)
    seen = _selection_harness()
    explicit = _selection_adapter(
        seen, facilitator_url="http://explicit.example"
    )

    assert explicit.verify(_encoded(), REQUIREMENTS).is_valid is True

    assert seen.cdp_calls == []
    assert isinstance(seen.http_seen[0][0], FacilitatorConfig)
    assert seen.http_seen[0][0].url == "http://explicit.example"

    seen_empty = _selection_harness()
    empty = _selection_adapter(seen_empty, facilitator_url="")

    assert empty.verify(_encoded(), REQUIREMENTS).is_valid is True

    assert len(seen_empty.cdp_calls) == 1
    assert seen_empty.http_seen[0][0] is seen_empty.config


@pytest.mark.parametrize(
    ("facilitator_url", "expected_url"),
    [
        ("http://env-facilitator.example", "http://env-facilitator.example"),
        (None, DEFAULT_FACILITATOR_URL),
    ],
)
def test_cdp_absent_uses_env_url_then_lib_default(
    monkeypatch, facilitator_url, expected_url
):
    _cdp_env(monkeypatch, facilitator_url=facilitator_url)
    seen = _selection_harness()
    adapter = _selection_adapter(seen)
    assert adapter._url == expected_url

    assert adapter.verify(_encoded(), REQUIREMENTS).is_valid is True

    assert seen.cdp_calls == []
    assert isinstance(seen.http_seen[0][0], FacilitatorConfig)
    assert seen.http_seen[0][0].url == expected_url


@pytest.mark.parametrize(
    ("key_id", "key_secret"),
    [("   ", "   "), ("\t", "  "), ("", ""), (None, None)],
)
def test_cdp_whitespace_only_treated_absent(monkeypatch, key_id, key_secret):
    _cdp_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    seen = _selection_harness()
    adapter = _selection_adapter(seen)

    assert adapter.verify(_encoded(), REQUIREMENTS).is_valid is True

    assert seen.cdp_calls == []
    assert seen.http_seen[0][0].url == "http://env-facilitator.example"


@pytest.mark.parametrize(
    ("key_id", "key_secret"),
    [(_CDP_ID, _CDP_SECRET), (_CDP_ID, None), (None, _CDP_SECRET)],
)
def test_injected_client_bypasses_cdp_env_and_factories(
    monkeypatch, key_id, key_secret
):
    _cdp_env(monkeypatch, key_id=key_id, key_secret=key_secret)
    seen = _selection_harness()
    injected = FakeSyncClient()
    adapter = _selection_adapter(seen, client=injected)

    assert adapter.verify(_encoded(), REQUIREMENTS).is_valid is True
    assert adapter.settle(_encoded(), REQUIREMENTS).success is True

    assert seen.cdp_calls == [] and seen.http_seen == []
    assert len(injected.verify_calls) == 1
    assert len(injected.settle_calls) == 1


_PARTIAL_HARDENING_CASES = [
    (_CDP_ID, None),
    (None, _CDP_SECRET),
    (_CDP_ID, "   "),
    ("   ", _CDP_SECRET),
]


@pytest.mark.parametrize(("key_id", "key_secret"), _PARTIAL_HARDENING_CASES)
def test_partial_cdp_env_raises_names_only_no_fallback(
    monkeypatch, caplog, key_id, key_secret
):
    _cdp_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    seen = _selection_harness()
    adapter = _selection_adapter(seen)

    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError) as excinfo:
        adapter.verify(_encoded(), REQUIREMENTS)

    message = str(excinfo.value)
    assert message == (
        "CDP_API_KEY_ID and CDP_API_KEY_SECRET must both be set "
        "(or both unset)"
    )
    assert "CDP_API_KEY_ID" in message
    assert "CDP_API_KEY_SECRET" in message
    assert _CDP_ID not in message
    assert _CDP_SECRET not in message
    assert _CDP_ID not in repr(adapter)
    assert _CDP_SECRET not in repr(adapter)
    assert _CDP_ID not in caplog.text
    assert _CDP_SECRET not in caplog.text
    assert seen.cdp_calls == [] and seen.http_seen == []
    for value in vars(adapter).values():
        assert value != _CDP_ID
        assert value != _CDP_SECRET
        assert value is not seen.config


@pytest.mark.parametrize(("key_id", "key_secret"), _PARTIAL_HARDENING_CASES)
def test_partial_cdp_env_create_app_offers_up_paid_402(
    monkeypatch, key_id, key_secret
):
    _cdp_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    client = TestClient(create_app(seller_address=TEST_SELLER))

    offers = client.get("/offers")
    assert offers.status_code == 200
    assert offers.json()["seller"] == TEST_SELLER

    accepted = payment_requirements_for("aggregator_coupons", TEST_SELLER)
    paid = client.get(
        AGGREGATOR, headers={"X-PAYMENT": _encoded(accepted=accepted)}
    )

    assert_402_without_resource(paid)
    assert paid.json()["accepts"][0]["amount"] == "10000"
    assert _CDP_ID not in paid.text
    assert _CDP_SECRET not in paid.text


def test_cdp_factory_exception_propagates_without_sentinel(monkeypatch, caplog):
    _cdp_env(monkeypatch, key_id=_CDP_ID, key_secret=_CDP_SECRET)
    seen = _selection_harness()
    seen.exc = RuntimeError("cdp factory failed")
    adapter = _selection_adapter(seen)

    with caplog.at_level(logging.DEBUG), pytest.raises(
        RuntimeError, match="cdp factory failed"
    ):
        adapter.verify(_encoded(), REQUIREMENTS)

    assert _CDP_ID not in caplog.text
    assert _CDP_SECRET not in caplog.text
    for value in vars(adapter).values():
        assert value != _CDP_ID
        assert value != _CDP_SECRET
        assert value is not seen.config


# ---------------------------------------------------------------------------
# Plan 47 §5 root mirror (M1-M7 + N2): seller gate logging mutation
# killers over the local extended FakeFacilitator. Each leg asserts
# exactly one WARNING record on seller_api.main with the exact
# gate_event and verbatim reason/exc fields, proof-sentinel absence,
# and the identical bare 402 on the wire.
# ---------------------------------------------------------------------------
_LOG_PROOF = "sentinel-proof-do-not-log-47"
_LOG_PROOF_HASH = hashlib.sha256(_LOG_PROOF.encode("utf-8")).hexdigest()
_LOG_INVALID_REASON = "sentinel_invalid_reason_47"
_LOG_INVALID_MESSAGE = "sentinel-invalid-message-47"
_LOG_ERROR_REASON = "sentinel_error_reason_47"
_LOG_ERROR_MESSAGE = "sentinel-error-message-47"
_LOG_VERIFY_EXC = "sentinel-exc-message-verify-47"
_LOG_SETTLE_EXC = "sentinel-exc-message-settle-47"
_LOG_REASON_FIELDS = (
    "invalid_reason",
    "invalid_message",
    "error_reason",
    "error_message",
)


def _log_records(caplog):
    return [r for r in caplog.records if r.name == "seller_api.main"]


def _single_log_record(caplog):
    records = _log_records(caplog)
    assert len(records) == 1
    record = records[0]
    assert record.name == "seller_api.main"
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    return record


def _assert_log_fields_none(record, *fields):
    for field_name in fields:
        assert hasattr(record, field_name)
        assert getattr(record, field_name) is None


def _assert_log_no_exc_keys(record):
    assert not hasattr(record, "exc_type")
    assert not hasattr(record, "exc_message")


def _assert_log_proof_absent(caplog, records):
    assert _LOG_PROOF not in caplog.text
    assert _LOG_PROOF_HASH not in caplog.text
    for record in records:
        assert _LOG_PROOF not in record.getMessage()
        assert _LOG_PROOF_HASH not in record.getMessage()
        for value in record.__dict__.values():
            assert _LOG_PROOF not in str(value)
            assert _LOG_PROOF_HASH not in str(value)


def _assert_log_wire_402(response, sentinels=()):
    assert_402_without_resource(response)
    body = response.json()
    assert body["error"] == "Payment required"
    assert len(body["accepts"]) == 1
    assert body["accepts"][0]["amount"] == "20000"
    assert body["extensions"] == {"seller": TEST_SELLER, "network": "eip155:84532"}
    for sentinel in (_LOG_PROOF, *sentinels):
        assert sentinel not in response.text
        for header_value in response.headers.values():
            assert sentinel not in header_value


def test_m1_gate_log_verify_exception(caplog):
    fake = FakeFacilitator(verify_exc=RuntimeError(_LOG_VERIFY_EXC))
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response, (_LOG_VERIFY_EXC,))
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate verify exception route_name=shipping_quotes "
        "gate_event=verify_exception exc_type=RuntimeError "
        f"exc_message={_LOG_VERIFY_EXC}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_exception"
    assert record.exc_type == "RuntimeError"
    assert record.exc_message == _LOG_VERIFY_EXC
    _assert_log_fields_none(record, *_LOG_REASON_FIELDS)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_m2_gate_log_verify_no_result(caplog):
    fake = FakeFacilitator(verify_none_result=True)
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response)
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate verify rejected route_name=shipping_quotes "
        "gate_event=verify_no_result invalid_reason=None invalid_message=None"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_no_result"
    _assert_log_fields_none(record, *_LOG_REASON_FIELDS)
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_m3_gate_log_verify_invalid(caplog):
    fake = FakeFacilitator(
        verify_valid=False,
        invalid_reason=_LOG_INVALID_REASON,
        invalid_message=_LOG_INVALID_MESSAGE,
    )
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response, (_LOG_INVALID_REASON, _LOG_INVALID_MESSAGE))
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate verify rejected route_name=shipping_quotes "
        "gate_event=verify_invalid "
        f"invalid_reason={_LOG_INVALID_REASON} "
        f"invalid_message={_LOG_INVALID_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_invalid"
    assert record.invalid_reason == _LOG_INVALID_REASON
    assert record.invalid_message == _LOG_INVALID_MESSAGE
    _assert_log_fields_none(record, "error_reason", "error_message")
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_m4_gate_log_requirements_mismatch_scripted_reasons(caplog):
    fake = FakeFacilitator(
        verify_valid=True,
        verify_requirements=mismatched(amount="9999"),
        invalid_reason=_LOG_INVALID_REASON,
        invalid_message=_LOG_INVALID_MESSAGE,
    )
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response, (_LOG_INVALID_REASON, _LOG_INVALID_MESSAGE))
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate verify rejected route_name=shipping_quotes "
        "gate_event=verify_requirements_mismatch "
        f"invalid_reason={_LOG_INVALID_REASON} "
        f"invalid_message={_LOG_INVALID_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_requirements_mismatch"
    assert record.invalid_reason == _LOG_INVALID_REASON
    assert record.invalid_message == _LOG_INVALID_MESSAGE
    _assert_log_fields_none(record, "error_reason", "error_message")
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_m4_gate_log_none_requirements_mismatch(caplog):
    fake = FakeFacilitator(verify_none_requirements=True)
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response)
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate verify rejected route_name=shipping_quotes "
        "gate_event=verify_requirements_mismatch "
        "invalid_reason=None invalid_message=None"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_requirements_mismatch"
    _assert_log_fields_none(record, *_LOG_REASON_FIELDS)
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and fake.settle_calls == []


def test_m5_gate_log_settle_exception(caplog):
    fake = FakeFacilitator(settle_exc=RuntimeError(_LOG_SETTLE_EXC))
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response, (_LOG_SETTLE_EXC,))
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate settle exception route_name=shipping_quotes "
        "gate_event=settle_exception exc_type=RuntimeError "
        f"exc_message={_LOG_SETTLE_EXC}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "settle_exception"
    assert record.exc_type == "RuntimeError"
    assert record.exc_message == _LOG_SETTLE_EXC
    _assert_log_fields_none(record, *_LOG_REASON_FIELDS)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


def test_m6_gate_log_settle_no_result(caplog):
    fake = FakeFacilitator(settle_none_result=True)
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response)
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate settle rejected route_name=shipping_quotes "
        "gate_event=settle_no_result error_reason=None error_message=None"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "settle_no_result"
    _assert_log_fields_none(record, *_LOG_REASON_FIELDS)
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


def test_m7_gate_log_settle_failed(caplog):
    fake = FakeFacilitator(
        settle_success=False,
        error_reason=_LOG_ERROR_REASON,
        error_message=_LOG_ERROR_MESSAGE,
    )
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    _assert_log_wire_402(response, (_LOG_ERROR_REASON, _LOG_ERROR_MESSAGE))
    record = _single_log_record(caplog)
    assert record.getMessage() == (
        "payment gate settle rejected route_name=shipping_quotes "
        "gate_event=settle_failed "
        f"error_reason={_LOG_ERROR_REASON} error_message={_LOG_ERROR_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "settle_failed"
    assert record.error_reason == _LOG_ERROR_REASON
    assert record.error_message == _LOG_ERROR_MESSAGE
    _assert_log_fields_none(record, "invalid_reason", "invalid_message")
    _assert_log_no_exc_keys(record)
    _assert_log_proof_absent(caplog, [record])
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


def test_n2_gate_log_replay_logs_nothing(caplog):
    client, fake, _store = build_client()

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        first = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)
        second = post_shipping(client, SHIPPING_BODY, proof=_LOG_PROOF)

    assert first.status_code == 200
    _assert_log_wire_402(second)
    assert _log_records(caplog) == []
    assert _LOG_PROOF not in caplog.text
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


# ---------------------------------------------------------------------------
# Plan 60 S2 per-store mutant killers (distinct boundary values)
# ---------------------------------------------------------------------------
def test_catalog_subtotal_unknown_store_raises_unknown_reference():
    cart = [{"product_id": "fone-xyz", "qty": 1}]
    with pytest.raises(
        main_module._UnknownReference, match="no_such_store not sold fone-xyz"
    ):
        main_module._catalog_subtotal(cart, "no_such_store")
    assert main_module._catalog_subtotal(cart, "china_store") == 175.14


def test_mara_shipping_cost_threshold_boundary():
    assert main_module._shipping_cost("mara_stores", "01310-000", 150.00) == 20.00
    assert main_module._shipping_cost("mara_stores", "01310-000", 198.99) == 20.00
    assert main_module._shipping_cost("mara_stores", "01310-000", 199.00) == 0.00


def test_coupon_eligible_min_total_boundary():
    coupon = {
        "store": "mara_stores",
        "discount_pct": 15.0,
        "min_total_brl": 200.0,
        "category": None,
        "first_purchase_only": False,
    }
    assert (
        main_module._coupon_eligible(coupon, "mara_stores", 199.99, [], [], source=None)
        is False
    )
    assert (
        main_module._coupon_eligible(coupon, "mara_stores", 200.00, [], [], source=None)
        is True
    )


def test_shipping_cost_unknown_store_message_exact():
    with pytest.raises(main_module._UnknownReference) as excinfo:
        main_module._shipping_cost("no_such_store", "01310-000", 10.0)
    assert str(excinfo.value) == "unknown store: no_such_store"
