"""HttpFacilitatorAdapter unit tests (Plan 18 §2.3 production adapter).

The adapter is exercised with a fake sync facilitator client injected via
its ``client=`` seam — no network and no real facilitator URL is contacted.
Client exceptions propagate out of the adapter by design; the app gate maps
them to 402 (covered in test_payment_verify.py). Only decoding is absorbed
adapter-side, fail-closed.
"""

import pytest
from x402 import (
    PaymentPayload,
    PaymentPayloadV1,
    PaymentRequirements,
    SettleResponse,
    VerifyResponse,
)
from x402.http import (
    decode_payment_response_header,
    encode_payment_signature_header,
)

import seller_api.main as main_module
from seller_api.main import HttpFacilitatorAdapter

SELLER = "0x" + "11" * 20
REQUIREMENTS = PaymentRequirements(
    scheme="exact",
    network="eip155:84532",
    asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    amount="20000",
    pay_to=SELLER,
    max_timeout_seconds=3600,
)


def _encoded_payload(accepted: PaymentRequirements = REQUIREMENTS) -> str:
    payload = PaymentPayload(
        x402_version=2,
        payload={"signature": "0xabc", "authorization": {}},
        accepted=accepted,
    )
    return encode_payment_signature_header(payload)


class FakeSyncFacilitatorClient:
    """Scripted stand-in for HTTPFacilitatorClientSync recording calls."""

    def __init__(self):
        self.verify_response: VerifyResponse = VerifyResponse(
            is_valid=True, payer="0x" + "22" * 20
        )
        self.verify_exc: Exception | None = None
        self.settle_response: SettleResponse = SettleResponse(
            success=True,
            transaction="0xtx123",
            network="eip155:84532",
            payer="0x" + "22" * 20,
            amount="20000",
        )
        self.settle_exc: Exception | None = None
        self.verify_calls: list[tuple[object, PaymentRequirements]] = []
        self.settle_calls: list[tuple[object, PaymentRequirements]] = []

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


def _adapter():
    client = FakeSyncFacilitatorClient()
    return HttpFacilitatorAdapter(client=client), client


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
def test_adapter_verify_success_returns_valid_and_accepted_requirements():
    adapter, client = _adapter()
    other_requirements = REQUIREMENTS.model_copy(update={"amount": "30000"})

    result = adapter.verify(_encoded_payload(), other_requirements)

    assert result.is_valid is True
    assert result.payer == "0x" + "22" * 20
    # Passthrough: the payload's accepted requirements win over the argument.
    assert result.requirements == REQUIREMENTS
    assert len(client.verify_calls) == 1
    decoded, seen_requirements = client.verify_calls[0]
    assert isinstance(decoded, PaymentPayload)
    assert seen_requirements == other_requirements


def test_adapter_verify_invalid_reason_is_reported_invalid():
    adapter, client = _adapter()
    client.verify_response = VerifyResponse(
        is_valid=False,
        invalid_reason="invalid_signature",
        invalid_message="signature recovery failed",
    )

    result = adapter.verify(_encoded_payload(), REQUIREMENTS)

    assert result.is_valid is False
    assert result.invalid_reason == "invalid_signature"
    assert result.invalid_message == "signature recovery failed"
    assert len(client.verify_calls) == 1


def test_adapter_verify_client_exception_propagates_to_gate():
    adapter, client = _adapter()
    client.verify_exc = RuntimeError("facilitator unreachable")

    with pytest.raises(RuntimeError, match="facilitator unreachable"):
        adapter.verify(_encoded_payload(), REQUIREMENTS)


def test_adapter_verify_undecodable_payload_is_invalid_without_client_call():
    adapter, client = _adapter()

    result = adapter.verify("!!!not-a-payment-payload!!!", REQUIREMENTS)

    assert result.is_valid is False
    assert result.invalid_reason == "undecodable_payload"
    assert result.requirements == REQUIREMENTS
    assert client.verify_calls == []


def test_adapter_verify_v1_payload_is_invalid_without_client_call():
    adapter, client = _adapter()
    v1_payload = PaymentPayloadV1(
        x402_version=1,
        scheme="exact",
        network="eip155:84532",
        payload={"signature": "0xabc", "authorization": {}},
    )
    encoded_v1 = encode_payment_signature_header(v1_payload)

    result = adapter.verify(encoded_v1, REQUIREMENTS)

    assert result.is_valid is False
    assert result.invalid_reason == "undecodable_payload"
    assert client.verify_calls == []


# ---------------------------------------------------------------------------
# settle
# ---------------------------------------------------------------------------
def test_adapter_settle_success_carries_payment_response_header():
    adapter, client = _adapter()

    result = adapter.settle(_encoded_payload(), REQUIREMENTS)

    assert result.success is True
    assert result.response_header is not None
    decoded = decode_payment_response_header(result.response_header)
    assert decoded.success is True
    assert decoded.transaction == "0xtx123"
    assert len(client.settle_calls) == 1


def test_adapter_settle_failure_is_reported_without_header():
    adapter, client = _adapter()
    client.settle_response = SettleResponse(
        success=False,
        transaction="",
        network="eip155:84532",
        error_reason="insufficient_funds",
        error_message="payer balance too low",
    )

    result = adapter.settle(_encoded_payload(), REQUIREMENTS)

    assert result.success is False
    assert result.response_header is None
    assert result.error_reason == "insufficient_funds"
    assert result.error_message == "payer balance too low"


def test_adapter_settle_undecodable_payload_fails_without_client_call():
    adapter, client = _adapter()

    result = adapter.settle("!!!not-a-payment-payload!!!", REQUIREMENTS)

    assert result.success is False
    assert result.error_reason == "undecodable_payload"
    assert client.settle_calls == []


def test_adapter_settle_client_exception_propagates_to_gate():
    adapter, client = _adapter()
    client.settle_exc = RuntimeError("settle unreachable")

    with pytest.raises(RuntimeError, match="settle unreachable"):
        adapter.settle(_encoded_payload(), REQUIREMENTS)


def test_adapter_settle_header_encoding_failure_still_succeeds(monkeypatch):
    adapter, _client = _adapter()

    def _raise(_response):
        raise ValueError("unencodable response")

    monkeypatch.setattr(main_module, "encode_payment_response_header", _raise)

    result = adapter.settle(_encoded_payload(), REQUIREMENTS)

    assert result.success is True
    assert result.response_header is None
