"""Root mirror mutation-hardening tests for buyer_api (Plan 23 slice 4.4a).

The mutmut runner collects root ``tests/`` plus the package tests, so this
file mirrors the killing predicates of apps/buyer-api/tests over the same
public seams (``Signer`` + fake KMS, ``BudgetGuardCore``, ``PaidCallExecutor``
over seller ``TestClient``/stub transports, ``PaidTools``, free tools,
``invocation_state_for``/``build_agent``, ``CognitoAuthorizer``) plus
white-box pins unreachable over HTTP (field-precedence diagnostics, header
fallback decode, payload digest canonicalization, adapter kwargs). No
network, KMS, Cognito, or LLM is contacted.
"""

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from x402 import PaymentRequired, PaymentRequirements
from x402.http import decode_payment_signature_header, encode_payment_required_header

from buyer_api import hooks as hooks_module
from buyer_api import signer as signer_module
from buyer_api.agent import invocation_state_for
from buyer_api.hooks import TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    CartItem,
    HttpxSellerTransport,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    ShippingQuoteInput,
    TransportRequest,
    TransportResponse,
    _cart_payload,
    _header_value,
    _normalize_accepts,
    _normalize_entry,
    aggregator_request,
    applicable_request,
    parse_accepts,
    shipping_request,
)
from buyer_api.signer import (
    EXPECTED_ASSET,
    EXPECTED_NETWORK,
    KMS_KEY_ID,
    SELLER_ADDRESS,
    KmsSignerAdapter,
    PriceMismatchError,
    Signer,
    _LegacyKmsClientAdapter,
    _first_mismatch,
    amount_smallest_unit,
)
from buyer_api.tools import PaidTools, clear_product_lock, commit_order, get_checkout_context
from seller_api.main import InMemoryReplayStore, SettleResult, VerifyResult, create_app
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT

TEST_SELLER = "0x" + "11" * 20
TEST_PAYER = "0x" + "22" * 20
OTHER_ADDRESS = "0x" + "99" * 20
TASK_ID = "task-1"


# ---------------------------------------------------------------------------
# Shared fakes (mirror apps/buyer-api/tests/conftest.py patterns)
# ---------------------------------------------------------------------------
@dataclass
class FakeKmsSigner:
    digests: list = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        return hashlib.sha256(b"fake-kms:" + digest).digest()


@dataclass
class FakeFacilitator:
    verify_calls: list = field(default_factory=list)
    settle_calls: list = field(default_factory=list)

    def verify(self, payload, requirements):
        self.verify_calls.append((payload, requirements))
        return VerifyResult(is_valid=True, requirements=requirements)

    def settle(self, payload, requirements):
        self.settle_calls.append((payload, requirements))
        return SettleResult(success=True)


class SellerTestTransport:
    def __init__(self, client):
        self._client = client
        self.requests: list = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.requests.append(
            {
                "method": method,
                "path": path,
                "params": dict(params) if params else {},
                "json_body": json_body,
                "headers": dict(headers) if headers else {},
            }
        )
        response = self._client.request(
            method, path, params=params, json=json_body, headers=headers
        )
        try:
            body = response.json()
        except Exception:  # noqa: BLE001
            body = None
        return TransportResponse(response.status_code, body, dict(response.headers))


class StubTransport:
    """Queued-response transport recording positional call tuples."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append((method, path, params, json_body, dict(headers or {})))
        return self._responses.pop(0)


class CountingLedger:
    def __init__(self, cap: float) -> None:
        self._inner = InMemoryLedger()
        self._inner.set_cap(TASK_ID, cap)
        self.reserve_calls = 0
        self.settle_calls = 0
        self.amounts: list = []

    def reserve(self, task_id, tool_use_id, amount):
        self.reserve_calls += 1
        self.amounts.append(amount)
        return self._inner.reserve(task_id, tool_use_id, amount)

    def settle(self, task_id, tool_use_id, success, was_cancelled):
        self.settle_calls += 1
        return self._inner.settle(task_id, tool_use_id, success, was_cancelled)

    def remaining(self, task_id):
        return self._inner.remaining(task_id)


class RecordingLedger:
    """Ledger stub recording settle kwargs (delegation pin)."""

    def __init__(self, reserve_result=(True, 0.5)):
        self._reserve_result = reserve_result
        self.reserve_calls: list = []
        self.settle_calls: list = []

    def reserve(self, task_id, tool_use_id, amount):
        self.reserve_calls.append(
            {"task_id": task_id, "tool_use_id": tool_use_id, "amount": amount}
        )
        return self._reserve_result

    def settle(self, **kwargs):
        self.settle_calls.append(kwargs)


def make_signer():
    kms = FakeKmsSigner()
    return Signer(kms_signer=kms, seller_address=TEST_SELLER), kms


def accepts(**overrides):
    entry = {
        "scheme": "exact",
        "amount": "20000",
        "asset": "USDC",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
    }
    entry.update(overrides)
    return [entry]


def make_stack(cap: float = 1.00, transport=None, kms=None):
    ledger = CountingLedger(cap)
    kms = kms if kms is not None else FakeKmsSigner()
    signer = Signer(kms_signer=kms, seller_address=TEST_SELLER)
    recorder = InMemoryMismatchRecorder()
    core = BudgetGuardCore(ledger)
    fake = FakeFacilitator()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
    )
    seller_transport = SellerTestTransport(TestClient(app))
    executor = PaidCallExecutor(
        guard_core=core,
        signer=signer,
        transport=transport if transport is not None else seller_transport,
        recorder=recorder,
        payer=TEST_PAYER,
    )
    return SimpleNamespace(
        ledger=ledger,
        kms=kms,
        signer=signer,
        recorder=recorder,
        core=core,
        transport=executor.transport,
        seller_transport=seller_transport,
        fake=fake,
        executor=executor,
        tools=PaidTools(executor),
    )


def shipping_input():
    return ShippingQuoteInput(
        store="libre_store",
        postal_code="01310-000",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )


def correct_402_body(**overrides):
    entry = {
        "scheme": "exact",
        "amount": "20000",
        "asset": "USDC",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
    }
    entry.update(overrides)
    return {"accepts": [entry]}


# ---------------------------------------------------------------------------
# Signer: amount conversion
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("0.01"), "10000"),
        (Decimal("0.03"), "30000"),
        (Decimal("0.02"), "20000"),
        (Decimal(1), "1000000"),
        (Decimal(0), "0"),
        (Decimal("0.000001"), "1"),
        (Decimal("1.5"), "1500000"),
        (Decimal("2.5"), "2500000"),
        (Decimal("0.29"), "290000"),
        (0.29, "290000"),  # float via str(): Decimal(0.29) direct would truncate
        (0.02, "20000"),
        ("0.02", "20000"),
    ],
)
def test_amount_smallest_unit_values(value, expected):
    assert amount_smallest_unit(value) == expected


def test_published_prices_and_constants_exact():
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }
    assert EXPECTED_NETWORK == "eip155:84532"
    assert EXPECTED_ASSET == "USDC"
    assert signer_module.USDC_DECIMALS == 6


# ---------------------------------------------------------------------------
# Signer: verify precedence (unknown > reserved > no-exact > search)
# ---------------------------------------------------------------------------
def test_unknown_tool_refuses_before_reserved_and_search():
    signer, kms = make_signer()
    # Reserved also wrong and accepts empty: unknown must win (precedence).
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("no_such_tool", Decimal("9.99"), [])
    assert str(excinfo.value) == "Unknown tool no_such_tool"
    assert kms.calls == 0


def test_reserved_mismatch_precedes_no_exact():
    signer, kms = make_signer()
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.03"), [])
    assert "reserved" in str(excinfo.value).lower()
    assert kms.calls == 0


@pytest.mark.parametrize("reserved", [Decimal("0.03"), Decimal("0.01"), Decimal("0"), "0.03", 0.03])
def test_reserved_divergence_always_refuses_even_with_matching_accepts(reserved):
    signer, kms = make_signer()
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("shipping_quotes", reserved, accepts())
    assert kms.calls == 0


@pytest.mark.parametrize("reserved", [Decimal("0.02"), 0.02, "0.02"])
def test_reserved_equal_published_passes_search(reserved):
    signer, kms = make_signer()
    matched = signer.verify_accepts("shipping_quotes", reserved, accepts())
    assert matched["amount"] == "20000"
    assert kms.calls == 0  # verify alone never signs


def test_no_exact_entry_refuses():
    signer, kms = make_signer()
    for entries in (
        [],
        accepts(scheme="upto"),
        [{"scheme": "exacto", "amount": "20000", "asset": "USDC",
          "network": "eip155:84532", "pay_to": TEST_SELLER}],
        [{"amount": "20000", "asset": "USDC", "network": "eip155:84532",
          "pay_to": TEST_SELLER}],  # scheme key missing entirely
    ):
        with pytest.raises(PriceMismatchError) as excinfo:
            signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
        assert "exact" in str(excinfo.value).lower()
    assert kms.calls == 0


def test_search_returns_first_full_match_identity():
    signer, _kms = make_signer()
    entries = accepts(amount="99999") + accepts(asset="DAI") + accepts()
    matched = signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert matched is entries[2]


def test_non_exact_entries_skipped_not_fatal():
    signer, _kms = make_signer()
    entries = accepts(scheme="upto", amount="1") + accepts()
    matched = signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert matched is entries[1]
    assert matched["scheme"] == "exact"


# ---------------------------------------------------------------------------
# Signer: diagnostic field precedence (amount > asset > network > pay_to)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("overrides", "expected_message", "absent"),
    [
        ({"amount": "99999", "asset": "DAI", "network": "eip155:1",
          "pay_to": OTHER_ADDRESS},
         "Amount mismatch: expected 20000, got 99999", "DAI"),
        ({"asset": "DAI", "network": "eip155:1", "pay_to": OTHER_ADDRESS},
         "Unexpected asset: DAI", "eip155:1"),
        ({"network": "eip155:1", "pay_to": OTHER_ADDRESS},
         "Unexpected network: eip155:1", OTHER_ADDRESS),
        ({"pay_to": OTHER_ADDRESS},
         f"Unexpected pay_to: expected {TEST_SELLER}, got {OTHER_ADDRESS}", "amount"),
    ],
)
def test_diagnostic_names_first_mismatching_field_only(overrides, expected_message, absent):
    signer, kms = make_signer()
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), accepts(**overrides))
    assert str(excinfo.value) == expected_message
    assert absent not in str(excinfo.value)
    assert kms.calls == 0


def test_diagnostic_comes_from_first_exact_entry_not_last():
    signer, _kms = make_signer()
    entries = accepts(amount="99999") + accepts(asset="DAI")
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert str(excinfo.value).startswith("Amount mismatch")
    # Reversed: first entry asset-wrong, second amount-wrong -> asset wins.
    entries = accepts(asset="DAI") + accepts(amount="99999")
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert str(excinfo.value) == "Unexpected asset: DAI"


def test_first_mismatch_direct_field_order():
    assert _first_mismatch(accepts()[0], "20000", TEST_SELLER) is None
    assert _first_mismatch(accepts(amount="1", asset="X")[0], "20000", TEST_SELLER) == "amount"
    assert _first_mismatch(accepts(asset="X", network="y")[0], "20000", TEST_SELLER) == "asset"
    assert _first_mismatch(accepts(network="y", pay_to="z")[0], "20000", TEST_SELLER) == "network"
    assert _first_mismatch(accepts(pay_to="z")[0], "20000", TEST_SELLER) == "pay_to"
    assert _first_mismatch({}, "20000", TEST_SELLER) == "amount"


def test_signer_core_is_strict_pay_to_only():
    signer, kms = make_signer()
    entry = accepts()[0]
    entry["payTo"] = entry.pop("pay_to")
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), [entry])
    assert kms.calls == 0


def test_each_tool_amount_matches_published():
    signer, kms = make_signer()
    for tool, price, amount in (
        ("aggregator_coupons", Decimal("0.01"), "10000"),
        ("store_applicable_coupons", Decimal("0.03"), "30000"),
        ("shipping_quotes", Decimal("0.02"), "20000"),
    ):
        entries = [{"scheme": "exact", "amount": amount, "asset": "USDC",
                    "network": "eip155:84532", "pay_to": TEST_SELLER}]
        matched = signer.verify_accepts(tool, price, entries)
        assert matched["amount"] == amount
        # Wrong tool/price pairing refuses (published is per-tool).
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("aggregator_coupons", Decimal("0.02"), accepts())
    assert kms.calls == 0


# ---------------------------------------------------------------------------
# Signer: defaults, header build, payload digest
# ---------------------------------------------------------------------------
def test_signer_defaults_and_falsy_fallbacks():
    kms = FakeKmsSigner()
    default = Signer(kms_signer=kms)
    assert default.seller_address == SELLER_ADDRESS
    assert default.key_id == KMS_KEY_ID
    assert Signer(kms_signer=kms, seller_address="").seller_address == SELLER_ADDRESS
    assert Signer(kms_signer=kms, key_id="").key_id == KMS_KEY_ID
    assert Signer(kms_signer=kms, key_id="key-9").key_id == "key-9"
    # Default seller rejects the test seller address (env default is 0x00..20).
    if SELLER_ADDRESS != TEST_SELLER:
        with pytest.raises(PriceMismatchError):
            default.verify_accepts("shipping_quotes", Decimal("0.02"), accepts())


def test_build_header_decodes_with_exact_accepted_fields():
    signer, kms = make_signer()
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.calls == 1
    decoded = decode_payment_signature_header(proof)
    assert decoded.x402_version == 2
    assert decoded.accepted.scheme == "exact"
    assert decoded.accepted.network == "eip155:84532"
    assert decoded.accepted.asset == "USDC"
    assert decoded.accepted.amount == "20000"
    assert decoded.accepted.pay_to == TEST_SELLER
    assert decoded.accepted.max_timeout_seconds == 3600
    assert len(decoded.payload["signature"]) == 64


@pytest.mark.parametrize(
    ("extra", "expected_timeout"),
    [({"max_timeout_seconds": 60}, 60), ({"max_timeout_seconds": 0}, 3600), ({}, 3600)],
)
def test_build_header_timeout_from_matched_entry(extra, expected_timeout):
    signer, kms = make_signer()
    entries = accepts(**extra)
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), entries, payer=TEST_PAYER
    )
    decoded = decode_payment_signature_header(proof)
    assert decoded.accepted.max_timeout_seconds == expected_timeout
    assert kms.calls == 1


def test_build_header_refusal_never_signs():
    signer, kms = make_signer()
    with pytest.raises(PriceMismatchError):
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(amount="1"), payer=TEST_PAYER
        )
    assert kms.calls == 0


def test_sign_payment_payload_canonical_digest_and_hex():
    signer, kms = make_signer()
    payload = {"b": 1, "a": [1, 2], "payer": TEST_PAYER}
    result = signer.sign_payment_payload(payload)
    expected_digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).digest()
    assert kms.digests == [expected_digest]
    assert result == hashlib.sha256(b"fake-kms:" + expected_digest).hexdigest()
    assert len(result) == 64


def test_signer_port_wins_over_legacy_client():
    port = FakeKmsSigner()
    legacy_calls = []

    class Legacy:
        def sign(self, **kwargs):
            legacy_calls.append(kwargs)
            return {"Signature": b"\x00" * 32}

    signer = Signer(kms_signer=port, kms_client=Legacy(), seller_address=TEST_SELLER)
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert proof
    assert port.calls == 1
    assert legacy_calls == []


def test_signer_legacy_client_path_signs_once():
    calls = []

    class Legacy:
        def sign(self, **kwargs):
            calls.append(kwargs)
            return {"Signature": b"\x01\x02\x03"}

    signer = Signer(kms_client=Legacy(), key_id="key-legacy", seller_address=TEST_SELLER)
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert proof
    assert calls == [
        {"KeyId": "key-legacy", "Message": calls[0]["Message"],
         "MessageType": "DIGEST", "SigningAlgorithm": "ECDSA_SHA_256"}
    ]
    assert calls[0]["MessageType"] == "DIGEST"


def test_signer_without_port_or_client_uses_adapter():
    signer = Signer(seller_address=TEST_SELLER)
    assert isinstance(signer.kms_signer, KmsSignerAdapter)


class FakeBotoKms:
    def __init__(self, signature=b"\x07" * 32, exc=None):
        self._signature = signature
        self._exc = exc
        self.calls: list = []

    def sign(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc is not None:
            raise self._exc
        return {"Signature": self._signature}


def test_legacy_adapter_kwargs_and_bytes_conversion():
    client = FakeBotoKms(signature=bytearray(b"\x0a\x0b"))
    adapter = _LegacyKmsClientAdapter(client, "key-1")
    result = adapter.sign(b"\x00" * 32)
    assert result == b"\x0a\x0b"
    assert isinstance(result, bytes)
    assert client.calls == [
        {"KeyId": "key-1", "Message": b"\x00" * 32,
         "MessageType": "DIGEST", "SigningAlgorithm": "ECDSA_SHA_256"}
    ]


def test_kms_adapter_injected_client_and_lazy_kms():
    client = FakeBotoKms(signature=b"\x09" * 32)
    adapter = KmsSignerAdapter(key_id="key-2", kms_client=client)
    assert adapter._kms() is client
    assert adapter.sign(b"d" * 32) == b"\x09" * 32
    assert client.calls[0]["KeyId"] == "key-2"
    assert client.calls[0]["MessageType"] == "DIGEST"
    assert client.calls[0]["SigningAlgorithm"] == "ECDSA_SHA_256"


def test_kms_adapter_key_id_none_fallback_only():
    assert KmsSignerAdapter().key_id == KMS_KEY_ID
    assert KmsSignerAdapter(key_id="").key_id == ""  # is-not-None, not falsy-or
    assert KmsSignerAdapter(key_id="k").key_id == "k"


def test_kms_adapter_sign_failure_wrapped():
    client = FakeBotoKms(exc=RuntimeError("boom"))
    adapter = KmsSignerAdapter(key_id="k", kms_client=client)
    with pytest.raises(RuntimeError) as excinfo:
        adapter.sign(b"d" * 32)
    assert str(excinfo.value) == "KMS sign failed: boom"


# ---------------------------------------------------------------------------
# Guard core: quota
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "invocation",
    [
        None,
        {},
        {"usage_limits": {}},
        {"usage_limits": None},
        {"usage_limits": {"remaining_credits": 0}},
        {"usage_limits": {"remaining_credits": -3}},
        {"usage_limits": {"remaining_credits": 0.5}},
        {"usage_limits": {"remaining_credits": "x"}},
        {"usage_limits": {"remaining_credits": None}},
    ],
)
def test_check_quota_cancels_on_exhausted_or_missing(invocation):
    core = BudgetGuardCore(CountingLedger(0.05))
    assert core.check_quota(invocation) == hooks_module.QUOTA_CANCEL_REASON


@pytest.mark.parametrize(
    "invocation",
    [
        {"usage_limits": {"remaining_credits": 1}},
        {"usage_limits": {"remaining_credits": 5}},
        {"usage_limits": {"remaining_credits": "5"}},
        {"usage_limits": {"remaining_credits": 2.9}},
    ],
)
def test_check_quota_allows_positive_credits(invocation):
    core = BudgetGuardCore(CountingLedger(0.05))
    assert core.check_quota(invocation) is None


def test_quota_reason_exact_string():
    assert hooks_module.QUOTA_CANCEL_REASON == (
        "Monthly usage limit reached. Update limits in User Details."
    )


# ---------------------------------------------------------------------------
# Guard core: reserve / settle
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tool", "price"),
    [
        ("aggregator_coupons", 0.01),
        ("store_applicable_coupons", 0.03),
        ("shipping_quotes", 0.02),
    ],
)
def test_reserve_paid_ok_exact_dict_and_ledger_amount(tool, price):
    ledger = CountingLedger(1.00)
    core = BudgetGuardCore(ledger)
    result = core.reserve_for(tool, TASK_ID, "tu-x")
    assert result == {"reserved": True, "price": price, "remaining": pytest.approx(1.00 - price)}
    assert ledger.reserve_calls == 1
    assert ledger.amounts == [price]


@pytest.mark.parametrize(
    ("tool", "price"),
    [
        ("aggregator_coupons", 0.01),
        ("store_applicable_coupons", 0.03),
        ("shipping_quotes", 0.02),
    ],
)
def test_reserve_paid_blocked_at_zero_cap_exact_dict(tool, price):
    ledger = CountingLedger(0.00)
    core = BudgetGuardCore(ledger)
    assert core.reserve_for(tool, TASK_ID, "tu-x") == {
        "blocked": "budget", "tool": tool, "required": price, "remaining": 0.0,
    }


def test_reserve_blocked_remaining_reflects_partial_cap():
    ledger = CountingLedger(0.03)
    core = BudgetGuardCore(ledger)
    first = core.reserve_for("shipping_quotes", TASK_ID, "tu-1")
    assert first["price"] == 0.02
    assert first["remaining"] == pytest.approx(0.01)
    second = core.reserve_for("shipping_quotes", TASK_ID, "tu-2")
    assert second == {
        "blocked": "budget", "tool": "shipping_quotes",
        "required": 0.02, "remaining": pytest.approx(0.01),
    }


@pytest.mark.parametrize(
    "tool",
    ["commit_order", "get_checkout_context", "clear_product_lock", "no_such_tool"],
)
def test_reserve_free_and_unknown_never_touch_ledger(tool):
    ledger = CountingLedger(0.05)
    core = BudgetGuardCore(ledger)
    assert core.reserve_for(tool, TASK_ID, "tu-free") == {
        "reserved": True, "price": None, "remaining": None,
    }
    core.settle_for(tool, TASK_ID, "tu-free", success=True, was_cancelled=False)
    assert ledger.reserve_calls == 0
    assert ledger.settle_calls == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.05)


@pytest.mark.parametrize(
    ("success", "cancelled", "expected_remaining"),
    [(True, False, 0.03), (False, False, 0.05), (False, True, 0.05), (True, True, 0.03)],
)
def test_settle_paid_outcomes_and_idempotence(success, cancelled, expected_remaining):
    # Ledger itself decides charge vs release on `success`; core delegates verbatim.
    ledger = CountingLedger(0.05)
    core = BudgetGuardCore(ledger)
    core.reserve_for("shipping_quotes", TASK_ID, "tu-s")
    assert ledger.remaining(TASK_ID) == pytest.approx(0.03)
    core.settle_for("shipping_quotes", TASK_ID, "tu-s", success=success, was_cancelled=cancelled)
    assert ledger.remaining(TASK_ID) == pytest.approx(expected_remaining)
    core.settle_for("shipping_quotes", TASK_ID, "tu-s", success=success, was_cancelled=cancelled)
    assert ledger.remaining(TASK_ID) == pytest.approx(expected_remaining)


def test_settle_for_delegates_exact_kwargs():
    ledger = RecordingLedger()
    core = BudgetGuardCore(ledger)
    core.settle_for("shipping_quotes", TASK_ID, "tu-k", success=True, was_cancelled=True)
    assert ledger.settle_calls == [
        {"task_id": TASK_ID, "tool_use_id": "tu-k", "success": True, "was_cancelled": True}
    ]
    core.settle_for("commit_order", TASK_ID, "tu-k", success=True, was_cancelled=False)
    assert len(ledger.settle_calls) == 1  # free tool: no delegation


# ---------------------------------------------------------------------------
# Guard strands adapter (lazy)
# ---------------------------------------------------------------------------
def _adapter_event(**overrides):
    event = SimpleNamespace(
        tool_use={"name": "shipping_quotes", "toolUseId": "tu-ad"},
        invocation_state={"task_id": TASK_ID},
        cancel_tool=None,
        cancel=None,
        duration=1.0,
        exception=None,
    )
    for key, value in overrides.items():
        setattr(event, key, value)
    return event


def test_adapter_blocked_maps_to_cancel_tool_json():
    import json as _json

    ledger = CountingLedger(0.00)
    guard = hooks_module.create_budget_guard(ledger)
    event = _adapter_event()
    guard.check_and_reserve(event)
    assert _json.loads(event.cancel_tool) == {
        "blocked": "budget", "tool": "shipping_quotes",
        "required": 0.02, "remaining": 0.0,
    }


def test_adapter_allowed_leaves_cancel_tool_untouched():
    ledger = CountingLedger(1.00)
    guard = hooks_module.create_budget_guard(ledger)
    event = _adapter_event()
    guard.check_and_reserve(event)
    assert event.cancel_tool is None
    assert ledger.remaining(TASK_ID) == pytest.approx(0.98)


def test_adapter_quota_sets_and_leaves_cancel():
    ledger = CountingLedger(1.00)
    guard = hooks_module.create_budget_guard(ledger)
    zero = SimpleNamespace(invocation_state={"usage_limits": {"remaining_credits": 0}}, cancel=None)
    guard.check_quota(zero)
    assert zero.cancel == hooks_module.QUOTA_CANCEL_REASON
    ok = SimpleNamespace(invocation_state={"usage_limits": {"remaining_credits": 3}}, cancel=None)
    guard.check_quota(ok)
    assert ok.cancel is None


@pytest.mark.parametrize(
    ("duration", "exception", "expected_remaining"),
    [(1.0, None, 0.03), (None, None, 0.05), (1.0, RuntimeError("x"), 0.05)],
)
def test_adapter_settle_branches(duration, exception, expected_remaining):
    ledger = CountingLedger(0.05)
    guard = hooks_module.create_budget_guard(ledger)
    guard.check_and_reserve(_adapter_event())
    assert ledger.remaining(TASK_ID) == pytest.approx(0.03)
    guard.settle_or_release(_adapter_event(duration=duration, exception=exception))
    assert ledger.remaining(TASK_ID) == pytest.approx(expected_remaining)


def test_adapter_class_cached_and_getattr_contract():
    first = hooks_module.create_budget_guard(CountingLedger(0.0))
    second = hooks_module.create_budget_guard(CountingLedger(0.0))
    assert type(first) is type(second)
    assert hooks_module.BudgetGuard is type(first)
    with pytest.raises(AttributeError) as excinfo:
        hooks_module.no_such_attribute
    assert "has no attribute 'no_such_attribute'" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Paid: transport types, cart payload, request builders
# ---------------------------------------------------------------------------
def test_transport_response_defaults_are_independent():
    one = TransportResponse(status_code=200)
    two = TransportResponse(status_code=404)
    assert one.json_body is None and one.headers == {}
    one.headers["x"] = "1"
    assert two.headers == {}
    request = TransportRequest(method="GET", path="/x")
    assert request.params is None and request.json_body is None


def test_cart_payload_variants():
    assert _cart_payload(None) == []
    assert _cart_payload([]) == []
    assert _cart_payload([{"product_id": "a"}]) == [{"product_id": "a", "qty": 1}]
    assert _cart_payload([{"product_id": "a", "qty": "2"}]) == [{"product_id": "a", "qty": 2}]
    assert _cart_payload([{"product_id": "a", "qty": 2.9}]) == [{"product_id": "a", "qty": 2}]
    assert _cart_payload([CartItem(product_id="b", qty=3)]) == [{"product_id": "b", "qty": 3}]
    assert _cart_payload([CartItem(product_id="b")]) == [{"product_id": "b", "qty": 1}]
    assert _cart_payload([SimpleNamespace(product_id="c", qty=4)]) == [
        {"product_id": "c", "qty": 4}
    ]


def test_request_builders_exact():
    assert aggregator_request(AggregatorCouponsInput()) == TransportRequest(
        method="GET", path="/agregador/cupons", params={"limit": 20}
    )
    assert aggregator_request(
        AggregatorCouponsInput(product_id="fone-xyz", limit=5)
    ) == TransportRequest(
        method="GET",
        path="/agregador/cupons",
        params={"limit": 5, "product_id": "fone-xyz"},
    )
    assert applicable_request(
        ApplicableCouponsInput(store="libre_store", cart=[CartItem("fone-xyz")])
    ) == TransportRequest(
        method="POST",
        path="/loja/cupons/aplicaveis",
        json_body={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {},
        },
    )
    assert applicable_request(
        ApplicableCouponsInput(
            store="mara_stores",
            cart=[{"product_id": "fone-xyz", "qty": 2}],
            customer_profile={"first_purchase": ["mara_stores"]},
        )
    ).json_body["customer_profile"] == {"first_purchase": ["mara_stores"]}
    assert shipping_request(
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[])
    ) == TransportRequest(
        method="POST",
        path="/entregas/cotacoes",
        json_body={"store": "libre_store", "postal_code": "01310-000", "cart": []},
    )


# ---------------------------------------------------------------------------
# Paid: accepts normalization + header fallback parse
# ---------------------------------------------------------------------------
def test_normalize_entry_dict_spellings():
    base = {"scheme": "exact", "amount": 20000, "asset": "USDC",
            "network": "eip155:84532", "pay_to": TEST_SELLER, "max_timeout_seconds": 60}
    normalized = _normalize_entry(base)
    assert normalized == {
        "scheme": "exact", "amount": "20000", "asset": "USDC",
        "network": "eip155:84532", "pay_to": TEST_SELLER, "max_timeout_seconds": 60,
    }
    wire = {"scheme": "exact", "amount": "20000", "asset": "USDC",
            "network": "eip155:84532", "payTo": TEST_SELLER, "maxTimeoutSeconds": 120}
    normalized = _normalize_entry(wire)
    assert normalized["pay_to"] == TEST_SELLER
    assert normalized["max_timeout_seconds"] == 120
    both = dict(wire, pay_to=OTHER_ADDRESS)
    assert _normalize_entry(both)["pay_to"] == OTHER_ADDRESS  # pay_to wins
    empty = dict(wire, pay_to="")
    assert _normalize_entry(empty)["pay_to"] == TEST_SELLER  # falsy falls back
    minimal = _normalize_entry({"scheme": "exact"})
    assert minimal["amount"] is None and "max_timeout_seconds" not in minimal


def test_normalize_entry_object_spelling():
    entry = SimpleNamespace(
        scheme="exact", amount=20000, asset="USDC", network="eip155:84532",
        pay_to=TEST_SELLER, max_timeout_seconds=7200,
    )
    normalized = _normalize_entry(entry)
    assert normalized["amount"] == "20000"
    assert normalized["pay_to"] == TEST_SELLER
    assert normalized["max_timeout_seconds"] == 7200
    bare = SimpleNamespace(scheme="exact", amount="1", asset="USDC",
                           network="eip155:84532", pay_to=TEST_SELLER)
    assert "max_timeout_seconds" not in _normalize_entry(bare)


def test_normalize_accepts_non_list_is_empty():
    assert _normalize_accepts(None) == []
    assert _normalize_accepts("nope") == []
    assert _normalize_accepts({"scheme": "exact"}) == []
    assert len(_normalize_accepts([{"scheme": "exact"}, {"scheme": "upto"}])) == 2


def test_header_value_case_insensitive_and_first_wins():
    assert _header_value({"payment-required": "v"}, "PAYMENT-REQUIRED") == "v"
    assert _header_value({"PAYMENT-REQUIRED": "v"}, "payment-required") == "v"
    assert _header_value({}, "PAYMENT-REQUIRED") is None
    assert _header_value(None, "PAYMENT-REQUIRED") is None
    headers = {"PAYMENT-REQUIRED": "first", "payment-required": "second"}
    assert _header_value(headers, "PAYMENT-REQUIRED") == "first"


def _encoded_required(amount="20000"):
    required = PaymentRequired(
        x402_version=2,
        error="Payment required",
        accepts=[
            PaymentRequirements(
                scheme="exact", network="eip155:84532", asset="USDC",
                amount=amount, pay_to=TEST_SELLER, max_timeout_seconds=3600,
            )
        ],
    )
    return encode_payment_required_header(required)


def test_parse_accepts_body_first():
    response = TransportResponse(
        402, correct_402_body(), {"PAYMENT-REQUIRED": _encoded_required(amount="99999")}
    )
    parsed = parse_accepts(response)
    assert len(parsed) == 1 and parsed[0]["amount"] == "20000"


@pytest.mark.parametrize(
    "body",
    [None, {}, {"accepts": []}, {"accepts": "nope"}, {"other": 1}],
)
def test_parse_accepts_header_fallback(body):
    response = TransportResponse(402, body, {"PAYMENT-REQUIRED": _encoded_required()})
    parsed = parse_accepts(response)
    assert len(parsed) == 1
    assert parsed[0]["amount"] == "20000"
    assert parsed[0]["pay_to"] == TEST_SELLER
    assert parsed[0]["max_timeout_seconds"] == 3600


def test_parse_accepts_header_name_case_insensitive():
    response = TransportResponse(402, None, {"payment-required": _encoded_required()})
    assert parse_accepts(response)[0]["amount"] == "20000"


def test_parse_accepts_unparseable_or_missing_is_empty():
    garbage = TransportResponse(402, None, {"PAYMENT-REQUIRED": "!!!not-a-header!!!"})
    assert parse_accepts(garbage) == []
    assert parse_accepts(TransportResponse(402, None, {})) == []
    assert parse_accepts(TransportResponse(402, {"nope": 1}, {})) == []


# ---------------------------------------------------------------------------
# Paid: recorder, httpx transport
# ---------------------------------------------------------------------------
def test_recorder_exact_records_and_instance_isolation():
    recorder = InMemoryMismatchRecorder()
    assert recorder.count == 0 and recorder.records == []
    recorder.record("shipping_quotes", "tu-1", "Amount mismatch")
    recorder.record("aggregator_coupons", "tu-2", "no exact")
    assert recorder.count == 2
    assert recorder.records == [
        {"tool": "shipping_quotes", "tool_use_id": "tu-1", "reason": "Amount mismatch"},
        {"tool": "aggregator_coupons", "tool_use_id": "tu-2", "reason": "no exact"},
    ]
    assert InMemoryMismatchRecorder().count == 0


class FakeHttpResponse:
    def __init__(self, status_code=200, body=None, headers=None, json_exc=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self._json_exc = json_exc

    def json(self):
        if self._json_exc is not None:
            raise self._json_exc
        return self._body


class FakeHttpClient:
    def __init__(self, response):
        self._response = response
        self.calls: list = []

    def request(self, method, path, params=None, json=None, headers=None):
        self.calls.append((method, path, params, json, headers))
        return self._response


def test_httpx_transport_injected_client_dict_body():
    client = FakeHttpClient(
        FakeHttpResponse(200, {"ok": True}, {"h": "v"})
    )
    transport = HttpxSellerTransport("http://seller.example", client=client)
    response = transport.request("POST", "/x", {"a": 1}, {"b": 2}, {"X": "y"})
    assert response.status_code == 200
    assert response.json_body == {"ok": True}
    assert response.headers == {"h": "v"}
    assert client.calls == [("POST", "/x", {"a": 1}, {"b": 2}, {"X": "y"})]
    assert transport._http_client() is client


@pytest.mark.parametrize(
    "http_response",
    [
        FakeHttpResponse(200, ["a", "list"]),
        FakeHttpResponse(500, None, json_exc=ValueError("not json")),
    ],
)
def test_httpx_transport_non_dict_or_broken_json_becomes_none(http_response):
    client = FakeHttpClient(http_response)
    transport = HttpxSellerTransport("http://seller.example", client=client)
    response = transport.request("GET", "/y")
    assert response.json_body is None
    assert response.status_code == http_response.status_code


def test_httpx_transport_lazy_client_cached_with_base_url(monkeypatch):
    built = []
    fake_client = FakeHttpClient(FakeHttpResponse(200, {}))

    def factory(base_url=None):
        built.append(base_url)
        return fake_client

    monkeypatch.setattr("httpx.Client", factory)
    transport = HttpxSellerTransport("http://seller.example")
    assert transport._http_client() is fake_client
    assert transport._http_client() is fake_client
    assert built == ["http://seller.example"]


# ---------------------------------------------------------------------------
# Executor branches (stub transport)
# ---------------------------------------------------------------------------
def _executor_with(transport, cap=1.00):
    ledger = CountingLedger(cap)
    kms = FakeKmsSigner()
    signer = Signer(kms_signer=kms, seller_address=TEST_SELLER)
    recorder = InMemoryMismatchRecorder()
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(ledger),
        signer=signer,
        transport=transport,
        recorder=recorder,
        payer=TEST_PAYER,
    )
    return SimpleNamespace(
        ledger=ledger, kms=kms, signer=signer, recorder=recorder,
        executor=executor, tools=PaidTools(executor),
    )


def test_executor_blocked_never_calls_seller_or_kms():
    stub = StubTransport([])
    stack = _executor_with(stub, cap=0.00)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-b", shipping_input())
    assert result == {
        "blocked": "budget", "tool": "shipping_quotes",
        "required": 0.02, "remaining": 0.0,
    }
    assert stub.calls == [] and stack.kms.calls == 0 and stack.recorder.count == 0


def test_executor_unknown_tool_never_reaches_seller():
    stub = StubTransport([])
    stack = _executor_with(stub)
    result = stack.executor.execute(
        "commit_order", TASK_ID, "tu-u", shipping_request(shipping_input())
    )
    assert result == {"error": "unknown_tool", "tool": "commit_order"}
    assert stub.calls == [] and stack.kms.calls == 0 and stack.recorder.count == 0
    assert stack.ledger.reserve_calls == 0 and stack.ledger.settle_calls == 0


@pytest.mark.parametrize("status", [200, 500])
def test_executor_unexpected_non402_releases(status):
    stub = StubTransport([TransportResponse(status, {"free": True}, {})])
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-n", shipping_input())
    assert result == {
        "error": f"unexpected_status_{status}", "tool": "shipping_quotes",
        "status": status, "body": {"free": True},
    }
    assert len(stub.calls) == 1 and stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_executor_mismatch_records_once_and_releases():
    stub = StubTransport([TransportResponse(402, correct_402_body(amount="99999"), {})])
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-m", shipping_input())
    assert result["price_mismatch"] is True
    assert result["tool"] == "shipping_quotes"
    assert "amount" in result["reason"].lower()
    assert set(result) == {"price_mismatch", "tool", "reason"}
    assert stack.kms.calls == 0 and len(stub.calls) == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.recorder.count == 1
    assert stack.recorder.records[0]["tool"] == "shipping_quotes"
    assert stack.recorder.records[0]["tool_use_id"] == "tu-m"
    assert stack.recorder.records[0]["reason"] == result["reason"]


@pytest.mark.parametrize(
    "body",
    [
        correct_402_body(scheme="upto"),
        {"nope": 1},
        correct_402_body(pay_to=OTHER_ADDRESS),
        correct_402_body(network="eip155:1"),
        correct_402_body(asset="USDT"),
    ],
)
def test_executor_each_drift_is_mismatch_not_sign(body):
    stub = StubTransport([TransportResponse(402, body, {})])
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-d", shipping_input())
    assert result["price_mismatch"] is True
    assert stack.kms.calls == 0 and len(stub.calls) == 1
    assert stack.recorder.count == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_executor_match_signs_once_retries_dual_header_and_settles():
    stub = StubTransport(
        [
            TransportResponse(402, correct_402_body(), {}),
            TransportResponse(200, {"options": [{"method": "standard"}]}, {}),
        ]
    )
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-ok", shipping_input())
    assert result == {"options": [{"method": "standard"}]}
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.98)
    first, second = stub.calls
    assert first[4] == {}  # unsigned call carries no proof headers
    # Retry reuses method/path/params/json verbatim; only headers differ.
    assert first[:4] == second[:4]
    assert set(second[4]) == {"PAYMENT-SIGNATURE", "X-PAYMENT"}
    assert second[4]["PAYMENT-SIGNATURE"] == second[4]["X-PAYMENT"] != ""


def test_executor_wire_payto_spelling_normalized_at_boundary():
    body = {"accepts": [{
        "scheme": "exact", "amount": "20000", "asset": "USDC",
        "network": "eip155:84532", "payTo": TEST_SELLER, "maxTimeoutSeconds": 3600,
    }]}
    stub = StubTransport(
        [TransportResponse(402, body, {}), TransportResponse(200, {"ok": 1}, {})]
    )
    stack = _executor_with(stub)
    assert stack.tools.shipping_quotes(TASK_ID, "tu-w", shipping_input()) == {"ok": 1}
    assert stack.kms.calls == 1


def test_executor_retry_failure_releases_after_single_sign():
    stub = StubTransport(
        [
            TransportResponse(402, correct_402_body(), {}),
            TransportResponse(422, {"detail": "bad cart"}, {}),
        ]
    )
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-422", shipping_input())
    assert result == {
        "error": "unexpected_status_422", "tool": "shipping_quotes",
        "status": 422, "body": {"detail": "bad cart"},
    }
    assert stack.kms.calls == 1
    assert len(stub.calls) == 2
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_executor_retry_200_without_body_returns_empty_dict():
    stub = StubTransport(
        [TransportResponse(402, correct_402_body(), {}), TransportResponse(200, None, {})]
    )
    stack = _executor_with(stub)
    assert stack.tools.shipping_quotes(TASK_ID, "tu-e", shipping_input()) == {}
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.98)


def test_executor_header_fallback_and_body_preference():
    stack = _executor_with(
        StubTransport(
            [
                TransportResponse(402, None, {"PAYMENT-REQUIRED": _encoded_required()}),
                TransportResponse(200, {"via": "header"}, {}),
            ]
        )
    )
    assert stack.tools.shipping_quotes(
        TASK_ID, "tu-h", shipping_input()
    ) == {"via": "header"}
    assert stack.kms.calls == 1

    stack = _executor_with(
        StubTransport(
            [
                TransportResponse(
                    402, correct_402_body(),
                    {"PAYMENT-REQUIRED": _encoded_required(amount="99999")},
                ),
                TransportResponse(200, {"via": "body"}, {}),
            ]
        )
    )
    assert stack.tools.shipping_quotes(
        TASK_ID, "tu-bp", shipping_input()
    ) == {"via": "body"}
    assert stack.recorder.count == 0


def test_executor_garbage_402_header_is_mismatch():
    stub = StubTransport(
        [TransportResponse(402, None, {"PAYMENT-REQUIRED": "!!!garbage!!!"})]
    )
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-g", shipping_input())
    assert result["price_mismatch"] is True
    assert stack.kms.calls == 0 and stack.recorder.count == 1


def test_executor_default_payer():
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(CountingLedger(1.0)),
        signer=make_signer()[0],
        transport=StubTransport([]),
        recorder=InMemoryMismatchRecorder(),
    )
    assert executor.payer == "0x" + "00" * 20


# ---------------------------------------------------------------------------
# Executor happy paths vs the real seller app (ACC-034 mirror + interop)
# ---------------------------------------------------------------------------
def test_seller_happy_paths_dual_header_once_each():
    stack = make_stack(cap=1.00)
    agg = stack.tools.aggregator_coupons(
        TASK_ID, "tu-agg", AggregatorCouponsInput(product_id="fone-xyz")
    )
    # Integration (Plan 21 catalog scale-up): aggregator expectation derives
    # from sim-data (store-filtered coupons for fone-xyz), not a hardcoded
    # list — catalog grew 4 -> 10 coupons; no frozen ACC pins this list.
    from sim_data.catalog import CATALOG
    from sim_data.coupons import COUPON_DB

    assert [c["code"] for c in agg["coupons"]] == [
        code
        for code, coupon in COUPON_DB.items()
        if coupon["store"] in CATALOG["fone-xyz"]["stores"]
    ]
    app_result = stack.tools.store_applicable_coupons(
        TASK_ID,
        "tu-app",
        ApplicableCouponsInput(
            store="mara_stores",
            cart=[{"product_id": "fone-xyz", "qty": 1}],
            customer_profile={"first_purchase": []},
        ),
    )
    assert app_result["best_coupon"] == "DESCONTO20"
    ship = stack.tools.shipping_quotes(TASK_ID, "tu-ship", shipping_input())
    assert ship["options"][0] == {"method": "standard", "cost": 8.25, "eta_days": 7}
    assert len(stack.seller_transport.requests) == 6
    for retry in stack.seller_transport.requests[1::2]:
        assert retry["headers"]["PAYMENT-SIGNATURE"]
        assert retry["headers"]["X-PAYMENT"] == retry["headers"]["PAYMENT-SIGNATURE"]
    for unsigned in stack.seller_transport.requests[0::2]:
        assert "X-PAYMENT" not in unsigned["headers"]
        assert "PAYMENT-SIGNATURE" not in unsigned["headers"]
    assert len(stack.fake.verify_calls) == 3
    assert len(stack.fake.settle_calls) == 3
    assert stack.kms.calls == 3
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00 - 0.06)


def test_acc034_divergent_live_amount_never_signs_or_retries():
    inner = make_stack(cap=1.00)

    class Divergent:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        @property
        def requests(self):
            return self._wrapped.requests

        def request(self, method, path, params=None, json_body=None, headers=None):
            response = self._wrapped.request(method, path, params, json_body, headers)
            if response.status_code != 402 or not isinstance(response.json_body, dict):
                return response
            body = dict(response.json_body)
            accepts = [dict(e) for e in body.get("accepts", [])]
            for entry in accepts:
                entry["amount"] = "99999"
            body["accepts"] = accepts
            return TransportResponse(402, body, response.headers)

    stack = make_stack(cap=1.00, transport=Divergent(inner.seller_transport))
    result = stack.tools.shipping_quotes(TASK_ID, "tu-034", shipping_input())
    assert result["price_mismatch"] is True
    assert stack.kms.calls == 0
    assert len(stack.transport.requests) == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.recorder.count == 1
    assert inner.fake.verify_calls == [] and inner.fake.settle_calls == []


# ---------------------------------------------------------------------------
# PaidTools delegation
# ---------------------------------------------------------------------------
class RecordingExecutor:
    def __init__(self):
        self.calls: list = []
        self.sentinel = {"sentinel": True}

    def execute(self, tool_name, task_id, tool_use_id, request):
        self.calls.append((tool_name, task_id, tool_use_id, request))
        return self.sentinel


def test_paid_tools_delegate_exact_names_and_requests():
    executor = RecordingExecutor()
    tools = PaidTools(executor)
    agg_in = AggregatorCouponsInput(product_id="fone-xyz")
    app_in = ApplicableCouponsInput(store="libre_store", cart=[])
    ship_in = shipping_input()
    assert tools.aggregator_coupons(TASK_ID, "t1", agg_in) is executor.sentinel
    assert tools.store_applicable_coupons(TASK_ID, "t2", app_in) is executor.sentinel
    assert tools.shipping_quotes(TASK_ID, "t3", ship_in) is executor.sentinel
    assert executor.calls == [
        ("aggregator_coupons", TASK_ID, "t1", aggregator_request(agg_in)),
        ("store_applicable_coupons", TASK_ID, "t2", applicable_request(app_in)),
        ("shipping_quotes", TASK_ID, "t3", shipping_request(ship_in)),
    ]
    assert tools.executor is executor


# ---------------------------------------------------------------------------
# Free tools
# ---------------------------------------------------------------------------
class RecordingState:
    def __init__(self, initial=None):
        self.data = dict(initial or {})
        self.set_calls: list = []

    def set(self, key, value):
        self.set_calls.append((key, value))
        self.data[key] = value


def _tool_context(state=None, invocation=None):
    return SimpleNamespace(
        agent=SimpleNamespace(state=state if state is not None else RecordingState()),
        invocation_state=invocation or {},
    )


def test_get_checkout_context_with_postal():
    ctx = _tool_context(
        invocation={
            "user_postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
        }
    )
    assert get_checkout_context(ctx) == {
        "postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
    }


@pytest.mark.parametrize("invocation", [
    {"user_postal_code": None, "shipping_method": "standard"},
    {"user_postal_code": "", "shipping_method": "standard"},
    {"shipping_method": "pickup"},
    {},
])
def test_get_checkout_context_missing_postal_exact_error(invocation):
    result = get_checkout_context(_tool_context(invocation=invocation))
    assert result == {
        "postal_code": None,
        "shipping_method": invocation.get("shipping_method"),
        "error": "User has not configured a postal code yet.",
    }


def test_get_checkout_context_profile_defaults_empty():
    ctx = _tool_context(invocation={"user_postal_code": "01310-000"})
    result = get_checkout_context(ctx)
    assert result["customer_profile"] == {}
    assert result["shipping_method"] is None


def test_commit_order_with_and_without_coupon():
    from shared_python.schemas import OrderCommit

    state = RecordingState()
    ctx = _tool_context(state=state)
    message = commit_order(ctx, OrderCommit(store="libre_store", product_id="fone-xyz"))
    assert message == "Committed order: fone-xyz from libre_store"
    assert state.set_calls == [
        ("product_id", "fone-xyz"), ("locked_store", "libre_store"), ("coupon_code", None),
    ]
    state2 = RecordingState()
    message2 = commit_order(
        _tool_context(state=state2),
        OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"),
    )
    assert message2 == "Committed order: fone-xyz from libre_store with coupon PRIMEIRA30"
    assert state2.set_calls[-1] == ("coupon_code", "PRIMEIRA30")


def test_clear_product_lock_clears_only_lock_fields():
    state = RecordingState(
        {"product_id": "fone-xyz", "locked_store": "libre_store",
         "coupon_code": "X", "history": ["keep-me"]}
    )
    assert clear_product_lock(_tool_context(state=state)) == "Product lock cleared."
    assert state.set_calls == [
        ("product_id", None), ("locked_store", None), ("coupon_code", None),
    ]
    assert state.data["history"] == ["keep-me"]


# ---------------------------------------------------------------------------
# Agent factory / invocation state (fake strands Agent seam)
# ---------------------------------------------------------------------------
def test_invocation_state_for_exact_shape_and_defaults():
    assert invocation_state_for("u1", "t1") == {
        "user_id": "u1",
        "task_id": "t1",
        "user_postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "usage_limits": {"remaining_credits": 1000},
    }
    full = invocation_state_for(
        "u2", "t2", user_postal_code="01310-000", shipping_method="pickup",
        customer_profile={"first_purchase": ["libre_store"]}, remaining_credits=0,
    )
    assert full == {
        "user_id": "u2",
        "task_id": "t2",
        "user_postal_code": "01310-000",
        "shipping_method": "pickup",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "usage_limits": {"remaining_credits": 0},
    }
    assert "cap" not in full and set(full) == {
        "user_id", "task_id", "user_postal_code", "shipping_method",
        "customer_profile", "usage_limits",
    }


class FakeAgent:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakeAgent.instances.append(self)


def test_build_agent_wiring_via_fake_agent(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    ledger = CountingLedger(0.06)
    sentinel_profile_tool = object()
    sentinel_paid_a, sentinel_paid_b = object(), object()
    monkeypatch.setitem(
        __import__("buyer_api.agent", fromlist=["PROFILES"]).PROFILES,
        "custom_profile",
        [sentinel_profile_tool],
    )
    agent_module = __import__("buyer_api.agent", fromlist=["build_agent"])
    agent = agent_module.build_agent(
        ledger, profile="custom_profile",
        paid_tools=[sentinel_paid_a, sentinel_paid_b],
    )
    kwargs = FakeAgent.instances[-1].kwargs
    assert agent is FakeAgent.instances[-1]
    assert kwargs["model"] == "anthropic.claude-haiku-4-5"
    assert kwargs["system_prompt"] == SYSTEM_PROMPT
    assert kwargs["tools"] == [
        get_checkout_context, commit_order, clear_product_lock,
        sentinel_profile_tool, sentinel_paid_a, sentinel_paid_b,
    ]
    assert kwargs["state"] == {
        "product_id": None, "locked_store": None, "coupon_code": None,
    }
    assert len(kwargs["hooks"]) == 1
    assert kwargs["hooks"][0].ledger is ledger
    assert kwargs["hooks"][0].core.ledger is ledger


def test_build_agent_model_state_and_paid_defaults(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    agent_module = __import__("buyer_api.agent", fromlist=["build_agent"])
    ledger = CountingLedger(0.06)
    agent_module.build_agent(ledger, model="custom-model", state={"k": "v"})
    kwargs = FakeAgent.instances[-1].kwargs
    assert kwargs["model"] == "custom-model"
    assert kwargs["state"] == {"k": "v"}
    # paid_tools=None appends nothing beyond the profile's name strings;
    # empty state dict is falsy -> default state.
    agent_module.build_agent(ledger, state={})
    kwargs = FakeAgent.instances[-1].kwargs
    assert kwargs["tools"] == [
        get_checkout_context, commit_order, clear_product_lock,
        "aggregator_coupons", "store_applicable_coupons", "shipping_quotes",
    ]
    assert kwargs["state"] == {
        "product_id": None, "locked_store": None, "coupon_code": None,
    }


# ---------------------------------------------------------------------------
# Package lazy exports + import hygiene
# ---------------------------------------------------------------------------
def test_package_lazy_exports_identity_and_unknown():
    import buyer_api
    from buyer_api import agent as agent_module
    from buyer_api import hooks as buyer_hooks
    from buyer_api import tools as buyer_tools

    assert buyer_api.TOOL_PRICES_USDC is TOOL_PRICES_USDC
    assert buyer_api.commit_order is buyer_tools.commit_order
    assert buyer_api.get_checkout_context is buyer_tools.get_checkout_context
    assert buyer_api.clear_product_lock is buyer_tools.clear_product_lock
    assert buyer_api.BudgetGuard is buyer_hooks.BudgetGuard
    assert buyer_api.build_agent is agent_module.build_agent
    assert buyer_api.invocation_state_for is agent_module.invocation_state_for
    assert isinstance(buyer_api.PaidTools, type)
    with pytest.raises(AttributeError):
        buyer_api.no_such_export
    directory = buyer_api.__dir__()
    assert directory == sorted(directory)
    for name in ("build_agent", "BudgetGuard", "invocation_state_for", "PaidTools"):
        assert name in directory


def test_core_modules_import_without_strands_boto3_or_auth():
    code = (
        "import sys, buyer_api, buyer_api.hooks, buyer_api.signer, buyer_api.paid;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked';"
        "assert 'buyer_api.auth' not in sys.modules, 'auth leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert completed.returncode == 0, completed.stderr


# ---------------------------------------------------------------------------
# Auth (CognitoAuthorizer + build_invocation_state)
# ---------------------------------------------------------------------------
def _credentials(token):
    return SimpleNamespace(credentials=token)


def test_authorizer_success_returns_claims_and_passes_token():
    from buyer_api.auth import CognitoAuthorizer

    seen = []

    def verify(token):
        seen.append(token)
        return {"sub": "user-1", "email": "a@example.com"}

    authorizer = CognitoAuthorizer("pool-1", "eu-west-1", "client-1", verify_fn=verify)
    assert authorizer.user_pool_id == "pool-1"
    assert authorizer.region == "eu-west-1"
    assert authorizer.app_client_id == "client-1"
    claims = authorizer(credentials=_credentials("tok-123"))
    assert claims == {"sub": "user-1", "email": "a@example.com"}
    assert seen == ["tok-123"]


def test_authorizer_missing_credentials_is_401_bearer():
    from buyer_api.auth import CognitoAuthorizer

    authorizer = CognitoAuthorizer("p", "r", "c", verify_fn=lambda token: {})
    with pytest.raises(HTTPException) as excinfo:
        authorizer(credentials=None)
    assert excinfo.value.status_code == 401
    assert excinfo.value.detail == "Missing bearer token"
    assert excinfo.value.headers == {"WWW-Authenticate": "Bearer"}


def test_authorizer_verify_failure_is_401_with_reason():
    from buyer_api.auth import CognitoAuthorizer

    def deny(token):
        raise ValueError("bad signature")

    authorizer = CognitoAuthorizer("p", "r", "c", verify_fn=deny)
    with pytest.raises(HTTPException) as excinfo:
        authorizer(credentials=_credentials("tok"))
    assert excinfo.value.status_code == 401
    assert excinfo.value.detail == "Invalid token: bad signature"
    assert excinfo.value.headers == {"WWW-Authenticate": "Bearer"}


def test_authorizer_default_verify_not_implemented():
    from buyer_api.auth import CognitoAuthorizer

    authorizer = CognitoAuthorizer("p", "r", "c")
    with pytest.raises(NotImplementedError) as excinfo:
        authorizer._default_verify("tok")
    assert "Wire a real Cognito JWKS verifier" in str(excinfo.value)
    # Through __call__ the same failure surfaces as a 401 (fail closed).
    with pytest.raises(HTTPException) as excinfo2:
        authorizer(credentials=_credentials("tok"))
    assert excinfo2.value.status_code == 401
    assert "Invalid token:" in excinfo2.value.detail


def test_bearer_scheme_and_require_auth():
    from buyer_api.auth import bearer_scheme, require_auth

    assert bearer_scheme.auto_error is False
    claims = {"sub": "user-9"}
    assert require_auth(claims) is claims


def test_build_invocation_state_claims_mapping():
    from buyer_api.auth import build_invocation_state

    state = build_invocation_state(
        {"sub": "user-7", "email": "x@example.com"},
        "task-9", "01310-000", "standard", {"first_purchase": []}, 42,
    )
    assert state.user_id == "user-7"
    assert state.task_id == "task-9"
    assert state.user_postal_code == "01310-000"
    assert state.shipping_method == "standard"
    assert state.customer_profile == {"first_purchase": []}
    assert state.usage_limits == {"remaining_credits": 42}

    anonymous = build_invocation_state({}, "task-10", None, None, None, 0)
    assert anonymous.user_id == "anonymous"
    assert anonymous.customer_profile == {}
    assert anonymous.usage_limits == {"remaining_credits": 0}


# ---------------------------------------------------------------------------
# Round-2 kills (mutation round 1 survivors): cache reset, exact digests,
# exact messages, spy-recorded delegation kwargs, adapter registration.
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _fresh_budget_guard_class():
    """Reset the lazy adapter-class cache so each test rebuilds it fresh.

    Under fork-isolated mutation runs the parent process may already have
    built/cached ``_budget_guard_class``; without this reset the factory
    trampoline (and therefore its mutants) would never re-execute.
    """
    hooks_module._budget_guard_class = None
    yield
    hooks_module._budget_guard_class = None


def test_adapter_identity_and_register_hooks_wiring():
    pytest.importorskip("strands")
    from strands.hooks import (
        AfterToolCallEvent,
        BeforeInvocationEvent,
        BeforeToolCallEvent,
    )

    ledger = CountingLedger(1.00)
    guard = hooks_module.create_budget_guard(ledger)
    assert guard.ledger is ledger
    assert isinstance(guard.core, BudgetGuardCore)
    assert guard.core.ledger is ledger

    calls = []

    class Registry:
        def add_callback(self, event_cls, fn):
            calls.append((event_cls, fn))

    guard.register_hooks(Registry())
    assert calls == [
        (BeforeInvocationEvent, guard.check_quota),
        (BeforeToolCallEvent, guard.check_and_reserve),
        (AfterToolCallEvent, guard.settle_or_release),
    ]


def test_package_unknown_attribute_exact_message():
    import buyer_api

    with pytest.raises(AttributeError) as excinfo:
        buyer_api.definitely_not_an_export
    assert str(excinfo.value) == (
        "module 'buyer_api' has no attribute 'definitely_not_an_export'"
    )


def test_default_verify_exact_message():
    from buyer_api.auth import CognitoAuthorizer

    authorizer = CognitoAuthorizer("p", "r", "c")
    with pytest.raises(NotImplementedError) as excinfo:
        authorizer._default_verify("tok")
    assert str(excinfo.value) == "Wire a real Cognito JWKS verifier for production."


class RecordingLimits(dict):
    def __init__(self, *args):
        super().__init__(*args)
        self.get_calls: list = []

    def __bool__(self):
        # check_quota does ``... or {}``; an empty limits dict must stay the
        # recording instance so its .get default remains observable.
        return True

    def get(self, key, default=None):
        self.get_calls.append((key, default))
        return super().get(key, default)


def test_check_quota_limits_default_is_zero_via_recording_dict():
    core = BudgetGuardCore(CountingLedger(0.05))
    present = RecordingLimits({"remaining_credits": 3})
    assert core.check_quota({"usage_limits": present}) is None
    assert present.get_calls == [("remaining_credits", 0)]
    absent = RecordingLimits({})
    assert core.check_quota({"usage_limits": absent}) == hooks_module.QUOTA_CANCEL_REASON
    assert absent.get_calls == [("remaining_credits", 0)]


def test_settle_for_default_was_cancelled_is_false():
    ledger = RecordingLedger()
    core = BudgetGuardCore(ledger)
    core.settle_for("shipping_quotes", TASK_ID, "tu-dflt", success=True)
    assert ledger.settle_calls == [
        {"task_id": TASK_ID, "tool_use_id": "tu-dflt",
         "success": True, "was_cancelled": False}
    ]
    assert ledger.settle_calls[0]["was_cancelled"] is False


def test_no_exact_requirement_exact_message():
    signer, kms = make_signer()
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), accepts(scheme="upto"))
    assert str(excinfo.value) == "No matching exact requirement in accepts"
    assert kms.calls == 0


def test_diagnostic_seller_argument_spy(monkeypatch):
    signer, _kms = make_signer()
    recorded = []
    real = signer_module._first_mismatch

    def spy(entry, expected_amount, seller):
        recorded.append((entry, expected_amount, seller))
        return real(entry, expected_amount, seller)

    monkeypatch.setattr(signer_module, "_first_mismatch", spy)
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), accepts(amount="99999"))
    assert recorded, "diagnostic path never consulted _first_mismatch"
    assert all(seller == TEST_SELLER for _e, _a, seller in recorded)
    assert recorded[-1][2] == TEST_SELLER


def test_diagnostic_fallback_field_is_amount(monkeypatch):
    signer, _kms = make_signer()
    calls = {"n": 0}

    def stub(entry, expected_amount, seller):
        calls["n"] += 1
        return "asset" if calls["n"] == 1 else None

    monkeypatch.setattr(signer_module, "_first_mismatch", stub)
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), accepts())
    assert str(excinfo.value) == "Amount mismatch: expected 20000, got 20000"


def _expected_build_digest(payer=TEST_PAYER):
    payload = {
        "x402_version": 2,
        "scheme": "exact",
        "network": "eip155:84532",
        "asset": "USDC",
        "amount": "20000",
        "pay_to": TEST_SELLER,
        "payer": payer,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).digest()


def test_build_header_exact_kms_digest():
    signer, kms = make_signer()
    signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.digests == [_expected_build_digest()]


def test_build_header_payment_payload_kwargs_spy(monkeypatch):
    signer, kms = make_signer()
    real_cls = signer_module.PaymentPayload
    seen: dict = {}

    class SpyPayload(real_cls):
        def __init__(self, **kwargs):
            seen.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(signer_module, "PaymentPayload", SpyPayload)
    signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert seen["x402_version"] == 2
    assert seen["accepted"].amount == "20000"
    assert seen["accepted"].scheme == "exact"
    expected_hex = hashlib.sha256(
        b"fake-kms:" + _expected_build_digest()
    ).hexdigest()
    assert seen["payload"] == {"signature": expected_hex}
    assert kms.calls == 1


def test_signer_init_stores_client_and_default_adapter_key():
    legacy = object()
    signer = Signer(kms_client=legacy, seller_address=TEST_SELLER)
    assert signer.kms_client is legacy
    keyed = Signer(key_id="key-9", seller_address=TEST_SELLER)
    assert isinstance(keyed.kms_signer, KmsSignerAdapter)
    assert keyed.kms_signer.key_id == "key-9"


def test_kms_adapter_message_exact_and_lazy_boto3_client(monkeypatch):
    client = FakeBotoKms(signature=b"\x09" * 32)
    adapter = KmsSignerAdapter(key_id="key-2", kms_client=client)
    digest = b"d" * 32
    assert adapter.sign(digest) == b"\x09" * 32
    assert client.calls == [
        {"KeyId": "key-2", "Message": digest,
         "MessageType": "DIGEST", "SigningAlgorithm": "ECDSA_SHA_256"}
    ]
    assert client.calls[0]["Message"] is digest

    built: list = []
    sentinel_client = object()

    def factory(*args, **kwargs):
        built.append((args, kwargs))
        return sentinel_client

    monkeypatch.setattr("boto3.client", factory)
    lazy = KmsSignerAdapter(key_id="k")
    assert lazy._client is None
    assert lazy._kms() is sentinel_client
    assert lazy._kms() is sentinel_client
    assert built == [(("kms",), {})]


def test_kms_signature_bytes_identity_and_bytearray_conversion():
    class MyBytes(bytes):
        pass

    sig = MyBytes(b"\x05" * 32)
    legacy_client = FakeBotoKms(signature=sig)
    legacy = _LegacyKmsClientAdapter(legacy_client, "key-1")
    assert legacy.sign(b"\x00" * 32) is sig

    adapter = KmsSignerAdapter(key_id="k", kms_client=FakeBotoKms(signature=sig))
    assert adapter.sign(b"\x00" * 32) is sig

    converted = KmsSignerAdapter(
        key_id="k", kms_client=FakeBotoKms(signature=bytearray(b"\x06" * 4))
    ).sign(b"\x00" * 32)
    assert type(converted) is bytes
    assert converted == b"\x06" * 4

    legacy_converted = _LegacyKmsClientAdapter(
        FakeBotoKms(signature=bytearray(b"\x07" * 4)), "k"
    ).sign(b"\x00" * 32)
    assert type(legacy_converted) is bytes
    assert legacy_converted == b"\x07" * 4


def test_shipping_request_includes_cart_payload():
    assert shipping_request(shipping_input()) == TransportRequest(
        method="POST",
        path="/entregas/cotacoes",
        json_body={
            "store": "libre_store",
            "postal_code": "01310-000",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
        },
    )


def test_normalize_entry_bare_object_missing_attrs():
    bare = SimpleNamespace(
        scheme="exact", amount="20000", asset="USDC", network="eip155:84532"
    )
    normalized = _normalize_entry(bare)
    assert normalized["pay_to"] is None
    assert normalized["amount"] == "20000"
    assert "max_timeout_seconds" not in normalized


def test_parse_accepts_decoded_default_arg_spy(monkeypatch):
    from buyer_api import paid as paid_module

    double = SimpleNamespace(accepts=[{
        "scheme": "exact", "amount": "20000", "asset": "USDC",
        "network": "eip155:84532", "pay_to": TEST_SELLER,
    }])
    monkeypatch.setattr(
        "x402.http.decode_payment_required_header", lambda header: double
    )
    real_getattr = getattr
    recorded: list = []

    def spy_getattr(obj, name, *args):
        if obj is double:
            recorded.append((name, args))
        return real_getattr(obj, name, *args)

    monkeypatch.setattr(paid_module, "getattr", spy_getattr, raising=False)
    response = TransportResponse(402, None, {"PAYMENT-REQUIRED": "whatever"})
    parsed = parse_accepts(response)
    assert parsed and parsed[0]["amount"] == "20000"
    assert ("accepts", ([],)) in recorded


class FakeCore:
    def __init__(self):
        self.reserve_calls: list = []
        self.settle_calls: list = []

    def reserve_for(self, *args, **kwargs):
        self.reserve_calls.append((args, kwargs))
        return {"reserved": True, "price": 0.02, "remaining": 0.98}

    def settle_for(self, *args, **kwargs):
        self.settle_calls.append((args, kwargs))


def _fake_core_executor(transport):
    core = FakeCore()
    kms = FakeKmsSigner()
    executor = PaidCallExecutor(
        guard_core=core,
        signer=Signer(kms_signer=kms, seller_address=TEST_SELLER),
        transport=transport,
        recorder=InMemoryMismatchRecorder(),
        payer=TEST_PAYER,
    )
    return core, kms, executor


def test_send_forwards_params_verbatim():
    stub = StubTransport([TransportResponse(200, {}, {})])
    _core, _kms, executor = _fake_core_executor(stub)
    executor._send(
        TransportRequest(
            method="PUT", path="/p", params={"q": "1"}, json_body={"a": 1}
        ),
        headers={"H": "v"},
    )
    assert stub.calls == [("PUT", "/p", {"q": "1"}, {"a": 1}, {"H": "v"})]


def test_settle_delegation_kwargs_exact():
    core, _kms, executor = _fake_core_executor(StubTransport([]))
    executor._settle("shipping_quotes", TASK_ID, "tu-x", success=True)
    assert core.settle_calls == [
        (("shipping_quotes", TASK_ID, "tu-x"),
         {"success": True, "was_cancelled": False})
    ]
    assert core.settle_calls[0][1]["was_cancelled"] is False
    executor._settle("shipping_quotes", TASK_ID, "tu-y", success=False)
    assert core.settle_calls[-1][1] == {"success": False, "was_cancelled": False}


def test_error_result_settles_success_false(monkeypatch):
    core, _kms, executor = _fake_core_executor(StubTransport([]))
    seen: list = []
    real_settle = executor._settle

    def spy_settle(*args, **kwargs):
        seen.append((args, kwargs))
        return real_settle(*args, **kwargs)

    monkeypatch.setattr(executor, "_settle", spy_settle)
    result = executor._error_result(
        "shipping_quotes", TASK_ID, "tu-e", TransportResponse(500, {"e": 1}, {})
    )
    assert result["error"] == "unexpected_status_500"
    assert seen == [(("shipping_quotes", TASK_ID, "tu-e"), {"success": False})]
    assert seen[0][1]["success"] is False


def test_execute_success_settle_args_and_payer_digest(monkeypatch):
    stub = StubTransport([
        TransportResponse(402, correct_402_body(), {}),
        TransportResponse(200, {"ok": True}, {}),
    ])
    core, kms, executor = _fake_core_executor(stub)
    result = executor.execute(
        "shipping_quotes", TASK_ID, "tu-ok", shipping_request(shipping_input())
    )
    assert result == {"ok": True}
    assert kms.digests == [_expected_build_digest()]
    assert core.settle_calls == [
        (("shipping_quotes", TASK_ID, "tu-ok"),
         {"success": True, "was_cancelled": False})
    ]


def test_execute_mismatch_settles_success_false(monkeypatch):
    stub = StubTransport([TransportResponse(402, correct_402_body(amount="99999"), {})])
    _core, kms, executor = _fake_core_executor(stub)
    seen: list = []

    def spy_settle(*args, **kwargs):
        seen.append((args, kwargs))

    monkeypatch.setattr(executor, "_settle", spy_settle)
    result = executor.execute(
        "shipping_quotes", TASK_ID, "tu-mm", shipping_request(shipping_input())
    )
    assert result["price_mismatch"] is True
    assert kms.calls == 0
    assert seen == [(("shipping_quotes", TASK_ID, "tu-mm"), {"success": False})]
    assert seen[0][1]["success"] is False


# ---------------------------------------------------------------------------
# Round-3 kills: adapter was_cancelled delegation (hooks mutmut_50/55) and
# normalize_entry lambda missing-attr path (paid mutmut_45).
# ---------------------------------------------------------------------------
def test_adapter_settle_delegation_was_cancelled_true():
    pytest.importorskip("strands")
    ledger = RecordingLedger()
    guard = hooks_module.create_budget_guard(ledger)
    guard.check_and_reserve(_adapter_event())
    assert ledger.reserve_calls == [
        {"task_id": TASK_ID, "tool_use_id": "tu-ad", "amount": 0.02}
    ]
    guard.settle_or_release(_adapter_event(duration=None, exception=None))
    assert ledger.settle_calls == [
        {"task_id": TASK_ID, "tool_use_id": "tu-ad",
         "success": False, "was_cancelled": True}
    ]
    assert ledger.settle_calls[0]["was_cancelled"] is True
    assert ledger.settle_calls[0]["success"] is False


@pytest.mark.parametrize(
    ("duration", "exception", "expected_success"),
    [(1.0, None, True), (1.0, RuntimeError("boom"), False)],
)
def test_adapter_settle_delegation_not_cancelled_branches(
    duration, exception, expected_success
):
    pytest.importorskip("strands")
    ledger = RecordingLedger()
    guard = hooks_module.create_budget_guard(ledger)
    guard.check_and_reserve(_adapter_event())
    guard.settle_or_release(_adapter_event(duration=duration, exception=exception))
    assert ledger.settle_calls == [
        {"task_id": TASK_ID, "tool_use_id": "tu-ad",
         "success": expected_success, "was_cancelled": False}
    ]
    assert ledger.settle_calls[0]["was_cancelled"] is False
    assert ledger.settle_calls[0]["success"] is expected_success


def test_normalize_entry_object_missing_lambda_attrs():
    # scheme/amount/asset/network are fetched through the local ``get``
    # lambda (default None); a lib object missing one must normalize to
    # None for that field, not raise AttributeError.
    missing_network = SimpleNamespace(
        scheme="exact", amount="20000", asset="USDC", pay_to=TEST_SELLER
    )
    assert _normalize_entry(missing_network) == {
        "scheme": "exact", "amount": "20000", "asset": "USDC",
        "network": None, "pay_to": TEST_SELLER,
    }
    missing_amount_scheme = SimpleNamespace(
        asset="USDC", network="eip155:84532", pay_to=TEST_SELLER
    )
    normalized = _normalize_entry(missing_amount_scheme)
    assert normalized["scheme"] is None
    assert normalized["amount"] is None
    assert normalized["asset"] == "USDC"
    assert normalized["network"] == "eip155:84532"
