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

import copy
import hashlib
import json
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import ClassVar

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from x402 import PaymentRequired, PaymentRequirements
from x402.http import decode_payment_signature_header, encode_payment_required_header

from buyer_api import hooks as hooks_module
from buyer_api import signer as signer_module
from buyer_api.agent import invocation_state_for
from buyer_api.hooks import TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.invites import (
    ADMIN_GROUP,
    InviteInvalidParameter,
    email_fingerprint,
    is_valid_invite_email,
    log_invite_attempt,
)
from buyer_api.main import (
    ChatRequest,
    InviteRequest,
    SettingsRequest,
    _catalog_ordered_disabled,
    _chat_response,
    _commit_payload,
    _invite_response,
    _is_admin_claims,
    _merged_settings,
    _present_or,
    _release_unsettled,
    _require_sub,
    _resolve_session,
    _run_invite,
    _settings_payload,
    _settings_snapshot,
    _unknown_disabled_labels,
    _unsettled_parts,
)
from buyer_api.main import (
    create_app as buyer_create_app,
)
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    CartItem,
    HttpxSellerTransport,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    SellerTimeoutError,
    ShippingQuoteInput,
    TransportRequest,
    TransportResponse,
    _cart_payload,
    _dict_json_body,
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
    _first_mismatch,
    _LegacyKmsClientAdapter,
    amount_smallest_unit,
)
from buyer_api.stores import (
    AccountSettings,
    InMemorySessionStore,
    InMemorySettingsStore,
    SessionRecord,
)
from buyer_api.tools import (
    PaidTools,
    clear_product_lock,
    commit_offer,
    get_checkout_context,
)
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import TurnOutcome, TurnRequest, UnsettledReservation
from seller_api.main import InMemoryReplayStore, SettleResult, VerifyResult, create_app
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import OrderCommit

TEST_SELLER = "0x" + "11" * 20
TEST_PRIVATE_SCALAR = int("11" * 32, 16)
TEST_PAYER = "0x19E7E376E7C213B7E7e7e46cc70A5dD086DAff2A"
OTHER_ADDRESS = "0x" + "99" * 20
TASK_ID = "task-1"


# ---------------------------------------------------------------------------
# Shared fakes (mirror apps/buyer-api/tests/conftest.py patterns)
# ---------------------------------------------------------------------------
def _der_sign_digest(digest: bytes, scalar: int = TEST_PRIVATE_SCALAR) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

    priv = ec.derive_private_key(scalar, ec.SECP256K1())
    return priv.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))


@dataclass
class FakeKmsSigner:
    digests: list = field(default_factory=list)
    scripted_ders: list = field(default_factory=list)
    scalar: int = TEST_PRIVATE_SCALAR

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        if self.scripted_ders:
            return self.scripted_ders.pop(0)
        return _der_sign_digest(digest, self.scalar)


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
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
        "extra": {"name": "USDC", "version": "2"},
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
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
        "extra": {"name": "USDC", "version": "2"},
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
    assert EXPECTED_ASSET == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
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


@pytest.mark.parametrize("reserved", [Decimal("0.03"), Decimal("0.01"), Decimal(0), "0.03", 0.03])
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
        [{"scheme": "exacto", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
          "network": "eip155:84532", "pay_to": TEST_SELLER}],
        [{"amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "network": "eip155:84532",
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
        entries = [{"scheme": "exact", "amount": amount, "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                    "network": "eip155:84532", "pay_to": TEST_SELLER,
                    "extra": {"name": "USDC", "version": "2"}}]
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
    assert decoded.accepted.asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert decoded.accepted.amount == "20000"
    assert decoded.accepted.pay_to == TEST_SELLER
    assert decoded.accepted.max_timeout_seconds == 3600
    assert set(decoded.payload) == {"authorization", "signature"}
    assert len(decoded.payload["signature"]) == 132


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


def _digest_from_wire_authorization(wire: dict) -> bytes:
    from x402.mechanisms.evm.eip712 import hash_eip3009_authorization
    from x402.mechanisms.evm.types import ExactEIP3009Authorization

    auth = ExactEIP3009Authorization(
        from_address=wire["from"],
        to=wire["to"],
        value=wire["value"],
        valid_after=wire["validAfter"],
        valid_before=wire["validBefore"],
        nonce=wire["nonce"],
    )
    return hash_eip3009_authorization(auth, 84532, EXPECTED_ASSET, "USDC", "2")


def test_sha256_payload_path_deleted_and_eip712_digest_recorded():
    signer, kms = make_signer()
    assert not hasattr(Signer, "sign_payment_payload")
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    decoded = decode_payment_signature_header(proof)
    assert kms.digests == [
        _digest_from_wire_authorization(decoded.payload["authorization"])
    ]
    assert set(decoded.payload) == {"authorization", "signature"}
    assert len(decoded.payload["signature"]) == 132


# ---------------------------------------------------------------------------
# DER -> raw signature conversion pins (mutation hardening, Signer path):
# exact fail-loud messages, r/s inclusive bounds, low-s threshold, recid/v
# recovery. The mutmut runner maps only root tests/ to signer mutants, so
# these pins live here alongside their apps/buyer-api mirrors.
# ---------------------------------------------------------------------------
_SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_OUT_OF_RANGE_MSG = "KMS signature r/s out of range [1, secp256k1 n)"
_PAYER_MISMATCH_MSG = (
    "KMS signature does not recover to payer address: "
    "refusing to emit payment header"
)


def _scripted_signer(*ders, scalar=TEST_PRIVATE_SCALAR):
    kms = FakeKmsSigner(scripted_ders=list(ders), scalar=scalar)
    return Signer(kms_signer=kms, seller_address=TEST_SELLER), kms


def test_signature_garbage_der_error_message_and_no_header():
    signer, kms = _scripted_signer(b"garbage-not-der")
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value).startswith("invalid KMS signature DER:")
    assert len(str(excinfo.value)) > len("invalid KMS signature DER:")
    assert kms.calls == 1


@pytest.mark.parametrize(
    "r_s", [(0, 1), (1, 0), (_SECP256K1_N, 1), (1, _SECP256K1_N)]
)
def test_signature_rs_single_bound_out_of_range_exact_message(r_s):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        encode_dss_signature,
    )

    signer, kms = _scripted_signer(encode_dss_signature(*r_s))
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == _OUT_OF_RANGE_MSG
    assert kms.calls == 1


@pytest.mark.parametrize(
    "r_s",
    [(1, 1), (1, _SECP256K1_N - 1), (_SECP256K1_N - 1, 1)],
)
def test_signature_rs_inclusive_bounds_pass_range_then_payer_mismatch(r_s):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        encode_dss_signature,
    )

    # r=1 / s=1 / r,s=n-1 are inside [1, n): rejection must come from the
    # payer-recovery check, never the range check.
    signer, kms = _scripted_signer(encode_dss_signature(*r_s))
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == _PAYER_MISMATCH_MSG
    assert kms.calls == 1


def test_signature_wrong_key_exact_payer_message_and_no_header():
    signer, kms = _scripted_signer(scalar=int("22" * 32, 16))
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == _PAYER_MISMATCH_MSG
    assert kms.calls == 1


def _rsv_of(signature):
    raw = bytes.fromhex(signature.removeprefix("0x"))
    assert len(raw) == 65
    return (
        int.from_bytes(raw[:32], "big"),
        int.from_bytes(raw[32:64], "big"),
        raw[64],
    )


def test_signature_recovers_to_payer_every_build_low_s_both_v():
    from eth_keys import keys

    signer, kms = make_signer()
    seen_v = set()
    for _ in range(60):
        proof = signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
        payload = decode_payment_signature_header(proof).payload
        _r, s, v = _rsv_of(payload["signature"])
        assert v in (27, 28)
        assert 1 <= s <= _SECP256K1_N // 2
        seen_v.add(v)
        recovered = (
            keys.Signature(vrs=(v - 27, _r, s))
            .recover_public_key_from_msg_hash(
                _digest_from_wire_authorization(payload["authorization"])
            )
            .to_address()
        )
        assert recovered.lower() == TEST_PAYER.lower()
    assert seen_v == {27, 28}
    assert kms.calls == 60


def test_signature_payer_compare_is_case_insensitive():
    signer, _kms = make_signer()
    for payer in (TEST_PAYER.lower(), "0x" + TEST_PAYER[2:].upper()):
        proof = signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=payer
        )
        decoded = decode_payment_signature_header(proof)
        assert decoded.payload["authorization"]["from"] == payer


def _genuine_der_and_digest_for_s(s_target, k=12345):
    """Algebraically genuine (DER, digest) for TEST_PRIVATE_SCALAR with s=s_target.

    Choose nonce k, r=(kG).x mod n, then digest z = s*k - r*d (mod n) makes
    (r, s_target) a valid signature by the payer key over z. This reaches
    s values (exactly n//2, the float-division gap) that random KMS signing
    essentially never produces through build_x402_header.
    """
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import (
        encode_dss_signature,
    )

    r = (
        ec.derive_private_key(k, ec.SECP256K1())
        .public_key()
        .public_numbers()
        .x
        % _SECP256K1_N
    )
    z = (s_target * k - r * TEST_PRIVATE_SCALAR) % _SECP256K1_N
    return encode_dss_signature(r, s_target), z.to_bytes(32, "big"), r


@pytest.mark.parametrize(
    "s_target,expected_s",
    [
        # s == n//2 is low-s (kept); s == n//2 + 1 flips to n - s. The latter
        # sits below the float threshold n/2 == 2**255, so a `/` mutant
        # (instead of `//`) would wrongly keep it.
        (_SECP256K1_N // 2, _SECP256K1_N // 2),
        (_SECP256K1_N // 2 + 1, _SECP256K1_N - (_SECP256K1_N // 2 + 1)),
    ],
)
def test_signature_low_s_threshold_at_half_n(s_target, expected_s):
    der, digest, r = _genuine_der_and_digest_for_s(s_target)
    out = signer_module._signature_from_der(der, digest, TEST_PAYER)
    out_r, out_s, out_v = _rsv_of(out)
    assert out_r == r
    assert out_s == expected_s
    assert out_v in (27, 28)


def test_recover_payer_candidate_genuine_wrong_recid_and_invalid_point():
    # Genuine signature at s == n//2 has recid 1 (v=28): helper returns payer.
    _der, digest, r = _genuine_der_and_digest_for_s(_SECP256K1_N // 2)
    addr = signer_module._recover_payer_candidate(
        digest, r, _SECP256K1_N // 2, 1
    )
    assert addr is not None and addr.lower() == TEST_PAYER.lower()
    # Wrong recid still recovers (to a different address), never None here.
    other = signer_module._recover_payer_candidate(
        digest, r, _SECP256K1_N // 2, 0
    )
    assert other is not None and other.lower() != TEST_PAYER.lower()
    # Invalid curve point x=5: recovery exception is swallowed as None.
    assert (
        signer_module._recover_payer_candidate(b"\x00" * 32, 5, 1, 0) is None
    )


def test_signer_port_wins_over_legacy_client():
    port = FakeKmsSigner()
    legacy_calls = []

    class Legacy:
        def sign(self, **kwargs):
            legacy_calls.append(kwargs)
            return {"Signature": _der_sign_digest(kwargs["Message"])}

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
            return {"Signature": _der_sign_digest(kwargs["Message"])}

    signer = Signer(kms_client=Legacy(), key_id="key-legacy", seller_address=TEST_SELLER)
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert proof
    decoded = decode_payment_signature_header(proof)
    expected_message = _digest_from_wire_authorization(
        decoded.payload["authorization"]
    )
    assert calls == [
        {"KeyId": "key-legacy", "Message": expected_message,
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
    ["commit_offer", "get_checkout_context", "clear_product_lock", "no_such_tool"],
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
    core.settle_for("commit_offer", TASK_ID, "tu-k", success=True, was_cancelled=False)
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


def test_adapter_settle_commit_reminder_append_and_guards():
    guard = hooks_module.create_budget_guard(CountingLedger(1.00))
    assert guard.core._commit_reminder_sent is False
    failed = _adapter_event(
        exception=RuntimeError("x"), result={"content": [{"text": "r"}]}
    )
    guard.settle_or_release(failed)
    assert failed.result["content"] == [{"text": "r"}]
    assert guard.core._commit_reminder_sent is False
    ok = _adapter_event(result={"content": [{"text": "r"}]})
    guard.check_and_reserve(ok)
    guard.settle_or_release(ok)
    assert ok.result["content"] == [
        {"text": "r"},
        {"text": hooks_module.COMMIT_REMINDER},
    ]
    assert guard.core._commit_reminder_sent is True
    guard.reset_commit_reminder(SimpleNamespace())
    assert guard.core._commit_reminder_sent is False


def test_adapter_class_cached_and_getattr_contract():
    first = hooks_module.create_budget_guard(CountingLedger(0.0))
    second = hooks_module.create_budget_guard(CountingLedger(0.0))
    assert type(first) is type(second)
    assert hooks_module.BudgetGuard is type(first)
    with pytest.raises(AttributeError) as excinfo:
        _ = hooks_module.no_such_attribute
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
    base = {"scheme": "exact", "amount": 20000, "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
            "network": "eip155:84532", "pay_to": TEST_SELLER, "max_timeout_seconds": 60,
            "extra": {"name": "USDC", "version": "2"}}
    normalized = _normalize_entry(base)
    assert normalized == {
        "scheme": "exact", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532", "pay_to": TEST_SELLER, "max_timeout_seconds": 60,
        "extra": {"name": "USDC", "version": "2"},
    }
    wire = {"scheme": "exact", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
            "network": "eip155:84532", "payTo": TEST_SELLER, "maxTimeoutSeconds": 120,
            "extra": {"name": "USDC", "version": "2"}}
    normalized = _normalize_entry(wire)
    assert normalized["pay_to"] == TEST_SELLER
    assert normalized["max_timeout_seconds"] == 120
    assert normalized["extra"] == {"name": "USDC", "version": "2"}
    both = dict(wire, pay_to=OTHER_ADDRESS)
    assert _normalize_entry(both)["pay_to"] == OTHER_ADDRESS  # pay_to wins
    empty = dict(wire, pay_to="")
    assert _normalize_entry(empty)["pay_to"] == TEST_SELLER  # falsy falls back
    minimal = _normalize_entry({"scheme": "exact"})
    assert minimal["amount"] is None and "max_timeout_seconds" not in minimal


def test_normalize_entry_object_spelling():
    entry = SimpleNamespace(
        scheme="exact", amount=20000, asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e", network="eip155:84532",
        pay_to=TEST_SELLER, max_timeout_seconds=7200,
        extra={"name": "USDC", "version": "2"},
    )
    normalized = _normalize_entry(entry)
    assert normalized["amount"] == "20000"
    assert normalized["pay_to"] == TEST_SELLER
    assert normalized["max_timeout_seconds"] == 7200
    assert normalized["extra"] == {"name": "USDC", "version": "2"}
    bare = SimpleNamespace(scheme="exact", amount="1", asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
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
                scheme="exact", network="eip155:84532", asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                amount=amount, pay_to=TEST_SELLER, max_timeout_seconds=3600,
                extra={"name": "USDC", "version": "2"},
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

    def factory(base_url=None, timeout=None):
        built.append((base_url, timeout))
        return fake_client

    monkeypatch.setattr("httpx.Client", factory)
    transport = HttpxSellerTransport("http://seller.example")
    assert transport._http_client() is fake_client
    assert transport._http_client() is fake_client
    assert len(built) == 1
    base_url, timeout = built[0]
    assert base_url == "http://seller.example"
    # TMO-01 frozen budget: connect/read/write/pool == 5/25/10/5.
    assert timeout.connect == 5.0
    assert timeout.read == 25.0
    assert timeout.write == 10.0
    assert timeout.pool == 5.0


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
        "commit_offer", TASK_ID, "tu-u", shipping_request(shipping_input())
    )
    assert result == {"error": "unknown_tool", "tool": "commit_offer"}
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
        "scheme": "exact", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": "eip155:84532", "payTo": TEST_SELLER, "maxTimeoutSeconds": 3600,
        "extra": {"name": "USDC", "version": "2"},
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
        if coupon["store"] in CATALOG["fone-xyz"]["prices_by_store"]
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
    # Per-store subtotal (Plan 60 S3 hardening): mara fone-xyz 216.53,
    # DESCONTO20 15% -> 216.53 - 32.48 = 184.05 (live seller verified).
    assert app_result["subtotal_after_discount"] == 184.05
    ship = stack.tools.shipping_quotes(TASK_ID, "tu-ship", shipping_input())
    assert ship["options"][0] == {"method": "standard", "cost": 15.55, "eta_days": 7}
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


def test_commit_offer_with_and_without_coupon():
    from shared_python.schemas import OrderCommit

    state = RecordingState()
    ctx = _tool_context(state=state)
    message = commit_offer(ctx, OrderCommit(store="libre_store", product_id="fone-xyz"))
    assert message == "Best offer registered: fone-xyz from libre_store"
    assert state.set_calls == [
        ("product_id", "fone-xyz"), ("locked_store", "libre_store"), ("coupon_code", None),
        ("draft_product_id", None), ("draft_store", None), ("draft_product_name", None),
    ]
    state2 = RecordingState(
        {"draft_product_id": "old-id", "draft_store": "old_store",
         "draft_product_name": "Old Name"}
    )
    message2 = commit_offer(
        _tool_context(state=state2),
        OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"),
    )
    assert message2 == "Best offer registered: fone-xyz from libre_store with coupon PRIMEIRA30"
    assert state2.set_calls == [
        ("product_id", "fone-xyz"), ("locked_store", "libre_store"),
        ("coupon_code", "PRIMEIRA30"),
        ("draft_product_id", None), ("draft_store", None), ("draft_product_name", None),
    ]
    assert state2.data["draft_product_id"] is None
    assert state2.data["draft_store"] is None
    assert state2.data["draft_product_name"] is None


def test_clear_product_lock_clears_only_lock_fields():
    state = RecordingState(
        {"product_id": "fone-xyz", "locked_store": "libre_store",
         "coupon_code": "X", "history": ["keep-me"],
         "draft_product_id": "old-id", "draft_store": "old_store",
         "draft_product_name": "Old Name"}
    )
    assert clear_product_lock(_tool_context(state=state)) == "Product lock cleared."
    assert state.set_calls == [
        ("product_id", None), ("locked_store", None), ("coupon_code", None),
        ("draft_product_id", None), ("draft_store", None), ("draft_product_name", None),
    ]
    assert state.data["history"] == ["keep-me"]
    assert state.data["draft_product_id"] is None
    assert state.data["draft_store"] is None
    assert state.data["draft_product_name"] is None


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
    instances: ClassVar[list] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakeAgent.instances.append(self)


def _tool_names(tools):
    """Names of tools handed to the fake Agent: wrappers via tool_name, fakes via __name__."""
    return [
        getattr(t, "tool_name", None) or getattr(t, "__name__", None)
        for t in tools
    ]


def test_build_agent_wiring_via_fake_agent(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    ledger = CountingLedger(0.06)
    sentinel_profile_tool = object()
    sentinel_paid_a, sentinel_paid_b = object(), object()

    def shipping_quotes():
        return {}

    fake_shipping = shipping_quotes
    monkeypatch.setitem(
        __import__("buyer_api.agent", fromlist=["PROFILES"]).PROFILES,
        "custom_profile",
        [sentinel_profile_tool, "shipping_quotes"],
    )
    agent_module = __import__("buyer_api.agent", fromlist=["build_agent"])
    agent = agent_module.build_agent(
        ledger, profile="custom_profile",
        paid_tools=[fake_shipping, sentinel_paid_a, sentinel_paid_b],
    )
    kwargs = FakeAgent.instances[-1].kwargs
    assert agent is FakeAgent.instances[-1]
    from strands.models.bedrock import BedrockModel

    assert isinstance(kwargs["model"], BedrockModel)
    assert kwargs["model"].get_config()["model_id"] == (
        "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    )
    assert kwargs["model"].get_config()["temperature"] == 0
    assert kwargs["system_prompt"] == SYSTEM_PROMPT
    assert _tool_names(kwargs["tools"][:3]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]
    assert kwargs["tools"][3] is sentinel_profile_tool
    assert kwargs["tools"][4] is fake_shipping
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
    agent_module.build_agent(
        ledger, model="custom-model", profile="public_only", state={"k": "v"}
    )
    kwargs = FakeAgent.instances[-1].kwargs
    from strands.models.bedrock import BedrockModel

    assert isinstance(kwargs["model"], BedrockModel)
    assert kwargs["model"].get_config()["model_id"] == "custom-model"
    assert kwargs["model"].get_config()["temperature"] == 0
    assert kwargs["state"] == {"k": "v"}
    # Profile "all" names resolve from the paid_tools inventory by __name__;
    # empty state dict is falsy -> default state.
    def aggregator_coupons():
        return {}

    def store_applicable_coupons():
        return {}

    def shipping_quotes():
        return {}

    monkeypatch.setitem(
        __import__("buyer_api.agent", fromlist=["PROFILES"]).PROFILES,
        "all",
        ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"],
    )
    agent_module.build_agent(
        ledger,
        state={},
        paid_tools=[aggregator_coupons, store_applicable_coupons, shipping_quotes],
    )
    kwargs = FakeAgent.instances[-1].kwargs
    assert _tool_names(kwargs["tools"][:3]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]
    assert kwargs["tools"][3] is aggregator_coupons
    assert kwargs["tools"][4] is store_applicable_coupons
    assert kwargs["tools"][5] is shipping_quotes
    assert not any(isinstance(tool, str) for tool in kwargs["tools"])
    assert kwargs["state"] == {
        "product_id": None, "locked_store": None, "coupon_code": None,
    }
    agent_module.build_agent(ledger, profile="public_only", paid_tools=None)
    kwargs = FakeAgent.instances[-1].kwargs
    assert _tool_names(kwargs["tools"]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]


# ---------------------------------------------------------------------------
# Package lazy exports + import hygiene
# ---------------------------------------------------------------------------
def test_package_lazy_exports_identity_and_unknown():
    import buyer_api
    from buyer_api import agent as agent_module
    from buyer_api import hooks as buyer_hooks
    from buyer_api import tools as buyer_tools

    assert buyer_api.TOOL_PRICES_USDC is TOOL_PRICES_USDC
    assert buyer_api.commit_offer is buyer_tools.commit_offer
    assert buyer_api.get_checkout_context is buyer_tools.get_checkout_context
    assert buyer_api.clear_product_lock is buyer_tools.clear_product_lock
    assert buyer_api.BudgetGuard is buyer_hooks.BudgetGuard
    assert buyer_api.build_agent is agent_module.build_agent
    assert buyer_api.invocation_state_for is agent_module.invocation_state_for
    assert isinstance(buyer_api.PaidTools, type)
    with pytest.raises(AttributeError):
        _ = buyer_api.no_such_export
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
        [sys.executable, "-c", code], capture_output=True, check=False, text=True, timeout=60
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
        return {"sub": "user-1", "email": "a@example.com", "token_use": "id"}

    authorizer = CognitoAuthorizer("pool-1", "eu-west-1", "client-1", verify_fn=verify)
    assert authorizer.user_pool_id == "pool-1"
    assert authorizer.region == "eu-west-1"
    assert authorizer.app_client_id == "client-1"
    claims = authorizer(credentials=_credentials("tok-123"))
    assert claims == {"sub": "user-1", "email": "a@example.com", "token_use": "id"}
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
        (BeforeInvocationEvent, guard.reset_commit_reminder),
        (BeforeToolCallEvent, guard.check_and_reserve),
        (AfterToolCallEvent, guard.settle_or_release),
    ]


def test_package_unknown_attribute_exact_message():
    import buyer_api

    with pytest.raises(AttributeError) as excinfo:
        _ = buyer_api.definitely_not_an_export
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


_HARDENING_FIXED_NOW = 1700000000
_HARDENING_FIXED_NONCE = "0x" + "00" * 31 + "01"


def _pin_fixed_signing(monkeypatch):
    monkeypatch.setattr("time.time", lambda: _HARDENING_FIXED_NOW)
    monkeypatch.setattr(
        "x402.mechanisms.evm.utils.create_nonce",
        lambda: _HARDENING_FIXED_NONCE,
    )


def _expected_build_digest(payer=TEST_PAYER):
    from x402.mechanisms.evm.eip712 import hash_eip3009_authorization
    from x402.mechanisms.evm.types import ExactEIP3009Authorization

    auth = ExactEIP3009Authorization(
        from_address=payer,
        to=TEST_SELLER,
        value="20000",
        valid_after="0",
        valid_before=str(_HARDENING_FIXED_NOW + 3600),
        nonce=_HARDENING_FIXED_NONCE,
    )
    return hash_eip3009_authorization(auth, 84532, EXPECTED_ASSET, "USDC", "2")


def test_build_header_exact_kms_digest(monkeypatch):
    _pin_fixed_signing(monkeypatch)
    signer, kms = make_signer()
    signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.digests == [_expected_build_digest()]


def test_build_header_payment_payload_kwargs_spy(monkeypatch):
    _pin_fixed_signing(monkeypatch)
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
    assert set(seen["payload"]) == {"authorization", "signature"}
    assert seen["payload"]["authorization"] == {
        "from": TEST_PAYER,
        "to": TEST_SELLER,
        "value": "20000",
        "validAfter": "0",
        "validBefore": str(_HARDENING_FIXED_NOW + 3600),
        "nonce": _HARDENING_FIXED_NONCE,
    }
    assert seen["payload"]["signature"].startswith("0x")
    assert len(seen["payload"]["signature"]) == 132
    assert kms.digests == [_expected_build_digest()]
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
        scheme="exact", amount="20000", asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e", network="eip155:84532"
    )
    normalized = _normalize_entry(bare)
    assert normalized["pay_to"] is None
    assert normalized["amount"] == "20000"
    assert "max_timeout_seconds" not in normalized


def test_parse_accepts_decoded_default_arg_spy(monkeypatch):
    from buyer_api import paid as paid_module

    double = SimpleNamespace(accepts=[{
        "scheme": "exact", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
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
    _core, _kms, executor = _fake_core_executor(StubTransport([]))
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
    _pin_fixed_signing(monkeypatch)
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
        scheme="exact", amount="20000", asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e", pay_to=TEST_SELLER
    )
    assert _normalize_entry(missing_network) == {
        "scheme": "exact", "amount": "20000", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "network": None, "pay_to": TEST_SELLER, "extra": None,
    }
    missing_amount_scheme = SimpleNamespace(
        asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e", network="eip155:84532", pay_to=TEST_SELLER
    )
    normalized = _normalize_entry(missing_amount_scheme)
    assert normalized["scheme"] is None
    assert normalized["amount"] is None
    assert normalized["asset"] == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert normalized["network"] == "eip155:84532"


# ---------------------------------------------------------------------------
# Round-4 kills (Plan 23 §13 Phase 0): paid.py refactor — _dict_json_body
# extraction (retires request__mutmut_13) and _normalize_entry per-field
# getattr/get (retires __normalize_entry__mutmut_42). The lambda-era pins
# above cover missing scheme/amount/network/pay_to/timeout object attrs;
# the per-field shape needs missing-asset and dict-missing pins of its own,
# plus direct helper pins (incl. the falsy empty-dict body).
# ---------------------------------------------------------------------------
def test_normalize_entry_object_missing_asset_attr():
    entry = SimpleNamespace(
        scheme="exact", amount="20000", network="eip155:84532",
        pay_to=TEST_SELLER,
    )
    assert _normalize_entry(entry) == {
        "scheme": "exact", "amount": "20000", "asset": None,
        "network": "eip155:84532", "pay_to": TEST_SELLER, "extra": None,
    }


def test_normalize_entry_dict_missing_fields_all_none():
    assert _normalize_entry({"scheme": "exact"}) == {
        "scheme": "exact", "amount": None, "asset": None,
        "network": None, "pay_to": None, "extra": None,
    }
    assert _normalize_entry({}) == {
        "scheme": None, "amount": None, "asset": None,
        "network": None, "pay_to": None, "extra": None,
    }


@pytest.mark.parametrize(
    "body",
    [{"ok": True}, {}, ["a", "list"], "text", 42, None],
)
def test_dict_json_body_passthrough_only_for_dicts(body):
    response = FakeHttpResponse(200, body)
    result = _dict_json_body(response)
    if isinstance(body, dict):
        assert result == body
    else:
        assert result is None


def test_dict_json_body_broken_json_is_none():
    response = FakeHttpResponse(500, None, json_exc=ValueError("not json"))
    assert _dict_json_body(response) is None


# ---------------------------------------------------------------------------
# Root mirror: buyer chat front door (Plan 24 slice 4.4c-a)
#
# The mutmut runner copies only root ``tests/`` (plus ``src/``), so the
# killing predicates for ``buyer_api.main`` / ``buyer_api.stores`` /
# ``buyer_api.turn_runner`` live here over the same public seams as
# ``apps/buyer-api/tests/test_chat.py`` (fake ``verify_fn``, spy runner
# recording real ``TurnRequest`` objects, counting ledger), plus
# white-box pins on the private merge/snapshot/payload helpers. No
# strands, network, KMS, or LLM is contacted.
# ---------------------------------------------------------------------------

CHAT_MIRROR_TOKENS = {
    "chatmirror-token-a": {"sub": "user-a", "token_use": "id"},
    "chatmirror-token-b": {"sub": "user-b", "token_use": "id"},
    "chatmirror-token-admin": {
        "sub": "admin-sub",
        "token_use": "id",
        "cognito:groups": ["Admins"],
    },
    "chatmirror-token-nosub": {"email": "a@example.com", "token_use": "id"},
    "chatmirror-token-empty-sub": {"sub": "", "token_use": "id"},
}
CHAT_MIRROR_AUTH_A = {"Authorization": "Bearer chatmirror-token-a"}
CHAT_MIRROR_AUTH_B = {"Authorization": "Bearer chatmirror-token-b"}
CHAT_MIRROR_AUTH_ADMIN = {"Authorization": "Bearer chatmirror-token-admin"}
CHAT_MIRROR_COMMIT = OrderCommit(
    store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
)
CHAT_MIRROR_BLOCKED = {
    "blocked": "budget",
    "tool": "shipping_quotes",
    "required": 0.02,
    "remaining": 0.0,
}


def chatmirror_verify(token):
    if token not in CHAT_MIRROR_TOKENS:
        raise ValueError("invalid token")
    return dict(CHAT_MIRROR_TOKENS[token])


class ChatMirrorLedger(InMemoryLedger):
    def __init__(self):
        super().__init__()
        self.set_cap_calls = []

    def set_cap(self, task_id, cap_usdc):
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class ChatMirrorSessionStore(InMemorySessionStore):
    def __init__(self):
        super().__init__()
        self.create_calls = 0

    def create(self, owner_sub):
        self.create_calls += 1
        return super().create(owner_sub)


class ChatMirrorTraceStore(InMemoryTraceStore):
    """Real trace store counting reads/writes (Plan 59 mirror probe)."""

    def __init__(self):
        super().__init__()
        self.list_calls = 0
        self.record_calls = 0
        self.recorded = []

    def record(self, trace):
        self.record_calls += 1
        self.recorded.append(trace)
        super().record(trace)

    def list_traces(self, *, user_id, limit, session_id=None):
        self.list_calls += 1
        return super().list_traces(user_id=user_id, limit=limit, session_id=session_id)


class ChatMirrorExplodingRecordStore:
    def __init__(self):
        self.record_calls = 0

    def record(self, trace):
        self.record_calls += 1
        raise RuntimeError("mirror-record-boom-secret")

    def list_traces(self, *, user_id, limit, session_id=None):
        return []


class ChatMirrorRunner:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome or TurnOutcome(
            text="ok",
            commits=[CHAT_MIRROR_COMMIT],
            blocked=[dict(CHAT_MIRROR_BLOCKED)],
        )
        self.error = error
        self.requests = []
        self.remaining_at_entry = []
        self.during_turn = None

    def run(self, request):
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        if self.during_turn is not None:
            self.during_turn(request)
        if self.error is not None:
            raise self.error
        return self.outcome


class ChatMirrorReservingRunner:
    def __init__(self, unsettled_item, amount):
        self.unsettled_item = unsettled_item
        self.amount = amount
        self.requests = []
        self.remaining_at_entry = []

    def run(self, request):
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        tool_use_id = (
            self.unsettled_item["tool_use_id"]
            if isinstance(self.unsettled_item, dict)
            else self.unsettled_item.tool_use_id
        )
        ok, _remaining = request.ledger.reserve(
            request.task_id, tool_use_id, self.amount
        )
        assert ok
        return TurnOutcome(
            status="clarification",
            clarification="Which one?",
            unsettled=[self.unsettled_item],
        )


def chatmirror_stack(runner=None, remaining_credits=1000, trace_store=None):
    ledger = ChatMirrorLedger()
    settings_store = InMemorySettingsStore()
    session_store = ChatMirrorSessionStore()
    runner = runner if runner is not None else ChatMirrorRunner()
    trace_store = trace_store if trace_store is not None else ChatMirrorTraceStore()
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        settings_store=settings_store,
        session_store=session_store,
        ledger=ledger,
        turn_runner=runner,
        remaining_credits=remaining_credits,
        trace_store=trace_store,
    )
    return SimpleNamespace(
        app=app,
        client=TestClient(app),
        runner=runner,
        ledger=ledger,
        settings_store=settings_store,
        session_store=session_store,
        trace_store=trace_store,
    )


def chatmirror_put(client, headers, payload):
    response = client.put("/settings", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def chatmirror_seed_full(client, headers=CHAT_MIRROR_AUTH_A):
    return chatmirror_put(
        client,
        headers,
        {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "per_turn_spending_usdc": 0.05,
            "disabled_tools": [],
        },
    )


# --- stores: defaults, independence, identity -------------------------------


def test_chatmirror_account_settings_defaults_and_profile_independence():
    first = AccountSettings()
    second = AccountSettings()
    assert first.postal_code is None
    assert first.shipping_method is None
    assert first.customer_profile == {}
    assert first.per_turn_spending_usdc == 0.05
    assert isinstance(first.per_turn_spending_usdc, float)
    first.customer_profile["tier"] = "gold"
    assert second.customer_profile == {}
    assert first.customer_profile is not second.customer_profile
    explicit = AccountSettings(
        postal_code="20040-020",
        shipping_method="express",
        customer_profile={"tier": "b"},
        per_turn_spending_usdc=0.07,
    )
    assert explicit.postal_code == "20040-020"
    assert explicit.shipping_method == "express"
    assert explicit.customer_profile == {"tier": "b"}
    assert explicit.per_turn_spending_usdc == 0.07


def test_chatmirror_session_record_defaults_and_independence():
    first = SessionRecord(owner_sub="user-a")
    second = SessionRecord(owner_sub="user-b")
    assert first.owner_sub == "user-a"
    assert second.owner_sub == "user-b"
    assert str(uuid.UUID(first.session_id)) == first.session_id
    assert first.session_id != second.session_id
    assert first.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    assert first.history == []
    first.agent_state["product_id"] = "fone-xyz"
    first.history.append({"role": "user", "content": "x"})
    assert second.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    assert second.history == []
    assert first.agent_state is not second.agent_state
    assert first.history is not second.history
    assert first.lock is not second.lock
    assert first.lock.acquire(blocking=False) is True
    first.lock.release()
    explicit = SessionRecord(
        owner_sub="user-a", session_id="fixed-id", agent_state={"k": 1},
        history=[{"role": "user", "content": "y"}],
    )
    assert explicit.session_id == "fixed-id"
    assert explicit.agent_state == {"k": 1}
    assert explicit.history == [{"role": "user", "content": "y"}]


def test_chatmirror_settings_store_get_save_identity_and_isolation():
    store = InMemorySettingsStore()
    assert store.get("user-a") is None
    saved_a = AccountSettings(postal_code="01310-000", per_turn_spending_usdc=0.05)
    returned = store.save("user-a", saved_a)
    assert returned is saved_a
    assert store.get("user-a") is saved_a
    assert store.get("user-b") is None
    replacement = AccountSettings(postal_code="20040-020")
    assert store.save("user-a", replacement) is replacement
    assert store.get("user-a") is replacement
    assert store.get("user-a").postal_code == "20040-020"
    saved_b = AccountSettings(postal_code="30140-071")
    store.save("user-b", saved_b)
    assert store.get("user-a") is replacement
    assert store.get("user-b") is saved_b


def test_chatmirror_session_store_create_get_identity_and_missing():
    store = InMemorySessionStore()
    assert store.get("00000000-0000-4000-8000-000000000000") is None
    record_a = store.create("user-a")
    record_b = store.create("user-b")
    assert record_a.owner_sub == "user-a"
    assert record_a.session_id != record_b.session_id
    fetched_a = store.get(record_a.session_id)
    assert fetched_a is not record_a
    assert fetched_a.session_id == record_a.session_id
    assert fetched_a.owner_sub == "user-a"
    assert fetched_a.agent_state == record_a.agent_state
    assert fetched_a.history == []
    assert fetched_a.version == 0
    fetched_b = store.get(record_b.session_id)
    assert fetched_b is not record_b
    assert fetched_b.owner_sub == "user-b"
    assert fetched_b.session_id == record_b.session_id
    assert store.get("still-missing") is None


def test_chatmirror_turn_outcome_and_unsettled_defaults():
    first = TurnOutcome()
    second = TurnOutcome()
    assert first.status == "completed"
    assert first.text is None
    assert first.clarification is None
    assert first.commits == []
    assert first.blocked == []
    assert first.unsettled == []
    first.commits.append(CHAT_MIRROR_COMMIT)
    first.blocked.append(dict(CHAT_MIRROR_BLOCKED))
    assert second.commits == []
    assert second.blocked == []
    item = UnsettledReservation(tool="shipping_quotes", tool_use_id="tu-9")
    assert item.tool == "shipping_quotes"
    assert item.tool_use_id == "tu-9"
    positional = UnsettledReservation("aggregator_coupons", "tu-8")
    assert positional.tool == "aggregator_coupons"
    assert positional.tool_use_id == "tu-8"


# --- private helpers: sub, session resolution, snapshot, merge --------------


@pytest.mark.parametrize(
    "claims",
    [{}, {"sub": ""}, {"sub": None}, {"sub": 123}, {"sub": ["user-a"]}],
)
def test_chatmirror_require_sub_rejects_missing_empty_nonstring(claims):
    with pytest.raises(HTTPException) as excinfo:
        _require_sub(claims)
    assert excinfo.value.status_code == 401
    assert excinfo.value.detail == "Missing subject claim"


def test_chatmirror_require_sub_returns_valid_sub():
    assert _require_sub({"sub": "user-a", "email": "a@example.com"}) == "user-a"
    assert _require_sub({"sub": "x"}) == "x"


def test_chatmirror_resolve_session_create_continue_foreign_unknown():
    store = InMemorySessionStore()
    created = _resolve_session(store, None, "user-a")
    assert created.owner_sub == "user-a"
    fetched = store.get(created.session_id)
    assert fetched is not created
    assert fetched.session_id == created.session_id
    assert fetched.owner_sub == created.owner_sub
    assert fetched.agent_state == created.agent_state
    assert fetched.history == created.history
    assert fetched.lock is created.lock
    continued = _resolve_session(store, created.session_id, "user-a")
    assert continued is not created
    assert continued.session_id == created.session_id
    assert continued.owner_sub == "user-a"
    assert continued.lock is created.lock
    with pytest.raises(HTTPException) as foreign:
        _resolve_session(store, created.session_id, "user-b")
    assert foreign.value.status_code == 403
    assert foreign.value.detail == "Session not accessible"
    with pytest.raises(HTTPException) as unknown:
        _resolve_session(store, "00000000-0000-4000-8000-000000000000", "user-a")
    assert unknown.value.status_code == 404
    assert unknown.value.detail == "Session not found"


def test_chatmirror_settings_snapshot_defaults_and_copy_isolation():
    store = InMemorySettingsStore()
    unset = _settings_snapshot(store, "user-a")
    assert unset == AccountSettings()
    assert unset.postal_code is None
    assert unset.shipping_method is None
    assert unset.customer_profile == {}
    assert unset.per_turn_spending_usdc == 0.05
    stored_disabled = [
        "shipping_quotes",
        "commit_offer",
        "shipping_quotes",
        "bogus_tool",
        7,
        ["commit_offer"],
        "aggregator_coupons",
    ]
    stored = AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=5,
        disabled_tools=stored_disabled,
    )
    store.save("user-a", stored)
    snapshot = _settings_snapshot(store, "user-a")
    assert snapshot == AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=5.0,
        disabled_tools=["commit_offer", "aggregator_coupons", "shipping_quotes"],
    )
    assert isinstance(snapshot.per_turn_spending_usdc, float)
    assert snapshot is not stored
    assert snapshot.customer_profile is not stored.customer_profile
    assert snapshot.disabled_tools is not stored.disabled_tools
    snapshot.customer_profile["injected"] = True
    snapshot.postal_code = "99999-000"
    snapshot.disabled_tools.append("get_checkout_context")
    assert stored.customer_profile == {"first_purchase": ["libre_store"]}
    assert stored.postal_code == "01310-000"
    assert stored.disabled_tools == stored_disabled


def test_chatmirror_present_or_present_falsy_vs_absent():
    sentinel = object()
    fields = {"postal_code", "customer_profile", "per_turn_spending_usdc"}
    assert _present_or(fields, "postal_code", None, "fallback") is None
    assert _present_or(fields, "customer_profile", {}, sentinel) == {}
    assert _present_or(fields, "per_turn_spending_usdc", 0.0, 9.9) == 0.0
    assert _present_or(fields, "shipping_method", "express", sentinel) is sentinel
    assert _present_or(set(), "postal_code", "x", sentinel) is sentinel


def test_chatmirror_merged_settings_first_save_defaults_and_present_fields():
    payload = SettingsRequest(
        postal_code="01310-000",
        shipping_method="express",
        customer_profile={"tier": "gold"},
        per_turn_spending_usdc=0.05,
        disabled_tools=["shipping_quotes", "commit_offer", "shipping_quotes", "bogus_tool"],
    )
    merged = _merged_settings(None, payload)
    assert merged == AccountSettings(
        postal_code="01310-000",
        shipping_method="express",
        customer_profile={"tier": "gold"},
        per_turn_spending_usdc=0.05,
        disabled_tools=["commit_offer", "shipping_quotes"],
    )
    only_spending = _merged_settings(
        None, SettingsRequest(per_turn_spending_usdc=0.03)
    )
    assert only_spending == AccountSettings(per_turn_spending_usdc=0.03)
    int_spending = _merged_settings(
        None, SettingsRequest(per_turn_spending_usdc=5)
    )
    assert int_spending.per_turn_spending_usdc == 5.0
    assert isinstance(int_spending.per_turn_spending_usdc, float)


def test_chatmirror_merged_settings_absent_keeps_and_falsy_present_replaces():
    stored = AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=0.05,
        disabled_tools=["commit_offer", "shipping_quotes"],
    )
    kept = _merged_settings(stored, SettingsRequest())
    assert kept == stored
    cleared = _merged_settings(
        stored,
        SettingsRequest(postal_code=None, shipping_method=None),
    )
    assert cleared.postal_code is None
    assert cleared.shipping_method is None
    assert cleared.customer_profile == {"first_purchase": ["libre_store"]}
    assert cleared.per_turn_spending_usdc == 0.05
    emptied = _merged_settings(
        stored,
        SettingsRequest(customer_profile={}, per_turn_spending_usdc=0.0),
    )
    assert emptied.customer_profile == {}
    assert emptied.per_turn_spending_usdc == 0.0
    assert emptied.postal_code == "01310-000"
    assert emptied.shipping_method == "standard"


def test_chatmirror_merged_settings_profile_copy_isolation():
    payload_profile = {"tier": "gold"}
    payload = SettingsRequest(customer_profile=payload_profile)
    merged = _merged_settings(None, payload)
    payload_profile["injected"] = True
    assert merged.customer_profile == {"tier": "gold"}
    merged.customer_profile["other"] = True
    assert payload.customer_profile == {"tier": "gold"}
    stored = AccountSettings(customer_profile={"tier": "stored"})
    kept = _merged_settings(stored, SettingsRequest())
    kept.customer_profile["injected"] = True
    assert stored.customer_profile == {"tier": "stored"}


def test_chatmirror_settings_payload_exact_shape_and_profile_copy():
    settings = AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=5,
        disabled_tools=["shipping_quotes", "commit_offer", "commit_offer", "bogus_tool"],
    )
    payload = _settings_payload(settings)
    assert payload == {
        "postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 5.0,
        "disabled_tools": ["commit_offer", "shipping_quotes"],
    }
    assert set(payload) == {
        "postal_code",
        "shipping_method",
        "customer_profile",
        "per_turn_spending_usdc",
        "disabled_tools",
    }
    assert isinstance(payload["per_turn_spending_usdc"], float)
    payload["customer_profile"]["injected"] = True
    payload["disabled_tools"].append("aggregator_coupons")
    assert settings.customer_profile == {"first_purchase": ["libre_store"]}
    assert settings.disabled_tools == [
        "shipping_quotes",
        "commit_offer",
        "commit_offer",
        "bogus_tool",
    ]
    empty = _settings_payload(AccountSettings())
    assert empty == {
        "postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }


@pytest.mark.parametrize(
    "values,expected",
    [
        (None, []),
        ([], []),
        (["commit_offer"], ["commit_offer"]),
        (
            ["shipping_quotes", "commit_offer", "shipping_quotes", "bogus_tool", 7, ["x"]],
            ["commit_offer", "shipping_quotes"],
        ),
        (
            ["shipping_quotes", "store_applicable_coupons", "aggregator_coupons"],
            ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"],
        ),
    ],
)
def test_chatmirror_catalog_ordered_disabled_exact(values, expected):
    assert _catalog_ordered_disabled(values) == expected


@pytest.mark.parametrize(
    "values,expected",
    [
        (None, []),
        ([], []),
        (["commit_offer", "shipping_quotes"], []),
        (["bogus_tool"], ["bogus_tool"]),
        (["commit_offer", "bogus_tool", 7], ["bogus_tool", "7"]),
        ([7, None, ["x"]], ["7", "None", "['x']"]),
    ],
)
def test_chatmirror_unknown_disabled_labels_exact(values, expected):
    assert _unknown_disabled_labels(values) == expected


def test_chatmirror_request_model_defaults_and_profile_independence():
    first = SettingsRequest()
    second = SettingsRequest()
    assert first.postal_code is None
    assert first.shipping_method is None
    assert first.customer_profile == {}
    assert first.per_turn_spending_usdc == 0.0
    assert isinstance(first.per_turn_spending_usdc, float)
    assert first.model_fields_set == set()
    first.customer_profile["tier"] = "gold"
    assert second.customer_profile == {}
    chat = ChatRequest(message="hello")
    assert chat.session_id is None
    assert chat.message == "hello"
    chat_null = ChatRequest(session_id=None, message="hello")
    assert chat_null.session_id is None
    chat_named = ChatRequest(session_id="sess-1", message="hello")
    assert chat_named.session_id == "sess-1"


def test_chatmirror_unsettled_parts_dict_and_object_shapes():
    assert _unsettled_parts({"tool": "shipping_quotes", "tool_use_id": "tu-1"}) == (
        "shipping_quotes",
        "tu-1",
    )
    item = UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-2")
    assert _unsettled_parts(item) == ("aggregator_coupons", "tu-2")


def test_chatmirror_release_unsettled_both_shapes_restores_balance():
    ledger = InMemoryLedger()
    ledger.set_cap("task-rel", 0.05)
    ok1, _ = ledger.reserve("task-rel", "tu-dict", 0.01)
    ok2, _ = ledger.reserve("task-rel", "tu-obj", 0.02)
    assert ok1 and ok2
    assert ledger.remaining("task-rel") == pytest.approx(0.02)
    _release_unsettled(
        ledger,
        "task-rel",
        [
            {"tool": "aggregator_coupons", "tool_use_id": "tu-dict"},
            UnsettledReservation(tool="shipping_quotes", tool_use_id="tu-obj"),
        ],
    )
    assert ledger.remaining("task-rel") == pytest.approx(0.05)
    ok3, _ = ledger.reserve("task-rel", "tu-held", 0.01)
    assert ok3
    _release_unsettled(ledger, "task-rel", [])
    assert ledger.remaining("task-rel") == pytest.approx(0.04)


def test_chatmirror_commit_payload_dict_copy_and_object_dump():
    source = {"store": "mara_stores", "product_id": "fone-xyz", "coupon_code": None}
    copied = _commit_payload(source)
    assert copied == source
    assert copied is not source
    copied["store"] = "changed"
    assert source["store"] == "mara_stores"
    dumped = _commit_payload(CHAT_MIRROR_COMMIT)
    assert dumped == {
        "store": "libre_store",
        "product_id": "fone-xyz",
        "coupon_code": "PRIMEIRA30",
    }
    assert set(dumped) == {"store", "product_id", "coupon_code"}


def test_chatmirror_chat_response_exact_shapes_and_blocked_copy():
    outcome = TurnOutcome(
        text="done",
        commits=[CHAT_MIRROR_COMMIT, {"store": "mara_stores", "product_id": "p2", "coupon_code": None}],
        blocked=[dict(CHAT_MIRROR_BLOCKED)],
    )
    body = _chat_response("task-abc", "sess-xyz", outcome)
    assert body == {
        "task_id": "task-abc",
        "session_id": "sess-xyz",
        "status": "completed",
        "outcome": {
            "text": "done",
            "clarification": None,
            "commits": [
                {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"},
                {"store": "mara_stores", "product_id": "p2", "coupon_code": None},
            ],
            "blocked": [CHAT_MIRROR_BLOCKED],
        },
    }
    body["outcome"]["blocked"].append({"extra": True})
    assert outcome.blocked == [CHAT_MIRROR_BLOCKED]
    clarification = _chat_response(
        "task-c", "sess-c",
        TurnOutcome(status="clarification", clarification="Which one?"),
    )
    assert clarification["status"] == "clarification"
    assert clarification["outcome"]["text"] is None
    assert clarification["outcome"]["clarification"] == "Which one?"
    assert clarification["outcome"]["commits"] == []
    assert clarification["outcome"]["blocked"] == []
    cancelled = _chat_response(
        "task-x", "sess-x", TurnOutcome(status="cancelled")
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["outcome"] == {
        "text": None, "clarification": None, "commits": [], "blocked": [],
    }


# --- HTTP surface mirrors (ACC-053..057/066/061 sketches) --------------------


def test_chatmirror_no_token_401_zero_side_effects():
    stack = chatmirror_stack()
    response = stack.client.post("/chat", json={"message": "buy a phone"})
    assert response.status_code == 401
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0
    assert stack.settings_store.get("user-a") is None


def test_chatmirror_invalid_token_401_zero_side_effects():
    stack = chatmirror_stack()
    response = stack.client.post(
        "/chat",
        json={"message": "buy a phone"},
        headers={"Authorization": "Bearer nope"},
    )
    assert response.status_code == 401
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0
    assert stack.settings_store.get("user-a") is None


def test_chatmirror_default_verify_fn_fails_closed_401():
    runner = ChatMirrorRunner()
    app = buyer_create_app(turn_runner=runner)
    client = TestClient(app)
    chat = client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert chat.status_code == 401
    put = client.put(
        "/settings", json={"per_turn_spending_usdc": 0.05},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert put.status_code == 401
    assert runner.requests == []


@pytest.mark.parametrize(
    "token", ["chatmirror-token-nosub", "chatmirror-token-empty-sub"]
)
def test_chatmirror_missing_or_empty_sub_http_401(token):
    stack = chatmirror_stack()
    response = stack.client.post(
        "/chat",
        json={"message": "buy a phone"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Missing subject claim"}
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    put = stack.client.put(
        "/settings",
        json={"per_turn_spending_usdc": 0.05},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert put.status_code == 401
    assert put.json() == {"detail": "Missing subject claim"}


def test_chatmirror_authed_turn_exact_response_request_and_history():
    stack = chatmirror_stack()
    seeded = chatmirror_put(
        stack.client, CHAT_MIRROR_AUTH_A, {"per_turn_spending_usdc": 0.05}
    )
    assert seeded == {
        "postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    response = stack.client.post(
        "/chat", json={"message": "buy a phone"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"task_id", "session_id", "status", "outcome"}
    assert str(uuid.UUID(body["task_id"])) == body["task_id"]
    assert str(uuid.UUID(body["session_id"])) == body["session_id"]
    assert body["task_id"] != body["session_id"]
    assert body["status"] == "completed"
    assert body["outcome"] == {
        "text": "ok",
        "clarification": None,
        "commits": [
            {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}
        ],
        "blocked": [CHAT_MIRROR_BLOCKED],
    }
    assert set(body["outcome"]["commits"][0]) == {"store", "product_id", "coupon_code"}
    assert len(stack.runner.requests) == 1
    request = stack.runner.requests[0]
    assert request.message == "buy a phone"
    assert request.task_id == body["task_id"]
    assert request.session_id == body["session_id"]
    assert request.user_id == "user-a"
    assert request.ledger is stack.ledger
    record = stack.session_store.get(body["session_id"])
    assert record.owner_sub == "user-a"
    assert request.agent_state == record.agent_state
    assert request.settings_snapshot == AccountSettings(per_turn_spending_usdc=0.05)
    assert stack.runner.remaining_at_entry == [0.05]
    assert stack.ledger.set_cap_calls == [(body["task_id"], 0.05)]
    assert record.history == [
        {"role": "user", "content": "buy a phone"},
        {
            "role": "assistant",
            "content": "ok",
            "status": "completed",
            "clarification": None,
            "task_id": body["task_id"],
            "commits": [
                {
                    "store": "libre_store",
                    "product_id": "fone-xyz",
                    "coupon_code": "PRIMEIRA30",
                }
            ],
            "blocked": [CHAT_MIRROR_BLOCKED],
        },
    ]


def test_chatmirror_explicit_null_session_id_creates_new_session():
    stack = chatmirror_stack()
    first = stack.client.post(
        "/chat", json={"session_id": None, "message": "one"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    second = stack.client.post(
        "/chat", json={"message": "two"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["session_id"] != second.json()["session_id"]
    assert stack.session_store.create_calls == 2
    assert stack.runner.requests[0].session_id == first.json()["session_id"]
    assert stack.runner.requests[1].session_id == second.json()["session_id"]


def test_chatmirror_unset_settings_turn_defaults_and_cap_005():
    stack = chatmirror_stack()
    response = stack.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    request = stack.runner.requests[0]
    assert request.settings_snapshot == AccountSettings()
    assert request.invocation_state["user_postal_code"] is None
    assert request.invocation_state["shipping_method"] is None
    assert request.invocation_state["customer_profile"] == {}
    assert stack.runner.remaining_at_entry == [0.05]
    assert stack.ledger.set_cap_calls == [(request.task_id, 0.05)]


def test_chatmirror_traces_non_admin_403_store_not_read():
    stack = chatmirror_stack()
    response = stack.client.get("/admin/traces", headers=CHAT_MIRROR_AUTH_A)
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert stack.trace_store.list_calls == 0


def test_chatmirror_traces_admin_200_and_exploding_record_chat_200():
    stack = chatmirror_stack()
    chat = stack.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert chat.status_code == 200, chat.text
    assert stack.trace_store.record_calls == 1
    listed = stack.client.get(
        "/admin/traces", headers=CHAT_MIRROR_AUTH_ADMIN
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["count"] == 1
    assert listed.json()["traces"][0]["task_id"] == chat.json()["task_id"]
    exploding = chatmirror_stack(trace_store=ChatMirrorExplodingRecordStore())
    response = exploding.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"]["text"] == "ok"
    assert exploding.trace_store.record_calls == 1


def test_chatmirror_remaining_credits_default_and_custom():
    default_stack = chatmirror_stack()
    default_stack.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert default_stack.runner.requests[0].invocation_state["usage_limits"] == {
        "remaining_credits": 1000
    }
    custom_stack = chatmirror_stack(remaining_credits=7)
    custom_stack.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert custom_stack.runner.requests[0].invocation_state["usage_limits"] == {
        "remaining_credits": 7
    }


def test_chatmirror_invocation_fresh_and_guard_probe():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    first = stack.client.post(
        "/chat", json={"message": "first"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    request1 = stack.runner.requests[0]
    assert request1.user_id == "user-a"
    assert request1.settings_snapshot == AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=0.05,
    )
    assert request1.invocation_state == {
        "user_id": "user-a",
        "task_id": first.json()["task_id"],
        "user_postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "usage_limits": {"remaining_credits": 1000},
    }
    assert not any(
        "cap" in key or "spend" in key for key in request1.invocation_state
    )
    chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_A,
        {"postal_code": "20040-020", "per_turn_spending_usdc": 0.03},
    )
    second = stack.client.post(
        "/chat",
        json={"session_id": first.json()["session_id"], "message": "second"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert second.status_code == 200, second.text
    request2 = stack.runner.requests[1]
    assert request2.task_id == second.json()["task_id"]
    assert request2.task_id != request1.task_id
    assert request2.invocation_state["user_postal_code"] == "20040-020"
    assert request2.invocation_state["shipping_method"] == "standard"
    assert stack.runner.remaining_at_entry == [0.05, 0.03]
    probe = BudgetGuardCore(request2.ledger).reserve_for(
        "aggregator_coupons", request2.task_id, "tu-probe"
    )
    assert probe == {"reserved": True, "price": 0.01, "remaining": 0.02}


def test_chatmirror_invocation_profile_mutation_never_reaches_snapshot():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)

    def during_turn(request):
        request.invocation_state["customer_profile"]["injected"] = True
        request.settings_snapshot.customer_profile["snapshot-injected"] = True

    stack.runner.during_turn = during_turn
    response = stack.client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    captured = stack.runner.requests[0]
    assert captured.invocation_state["customer_profile"]["injected"] is True
    assert captured.settings_snapshot.customer_profile["snapshot-injected"] is True
    stored = stack.settings_store.get("user-a")
    assert stored.customer_profile == {"first_purchase": ["libre_store"]}
    assert "injected" not in stored.customer_profile
    assert stack.runner.remaining_at_entry == [0.05]


def test_chatmirror_continuation_agent_state_identity_and_history():
    stack = chatmirror_stack()
    stack.runner.during_turn = lambda request: request.agent_state.update(
        {"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    first = stack.client.post(
        "/chat", json={"message": "first"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    session_id = first.json()["session_id"]
    record = stack.session_store.get(session_id)
    assert stack.runner.requests[0].agent_state == record.agent_state
    stack.runner.outcome = TurnOutcome(
        text="second",
        commits=[
            {"store": "mara_stores", "product_id": "fone-xyz", "coupon_code": None}
        ],
    )
    second = stack.client.post(
        "/chat", json={"session_id": session_id, "message": "second"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert second.status_code == 200, second.text
    assert second.json()["outcome"]["commits"] == [
        {"store": "mara_stores", "product_id": "fone-xyz", "coupon_code": None}
    ]
    assert second.json()["outcome"]["text"] == "second"
    request2 = stack.runner.requests[1]
    record = stack.session_store.get(session_id)
    assert request2.agent_state == record.agent_state
    assert request2.agent_state["product_id"] == "fone-xyz"
    assert request2.agent_state["locked_store"] == "libre_store"
    assert [entry["role"] for entry in record.history] == [
        "user", "assistant", "user", "assistant",
    ]
    assert record.history[0] == {"role": "user", "content": "first"}
    assert record.history[2] == {"role": "user", "content": "second"}


def test_chatmirror_settings_put_auth_and_per_account_isolation():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_B,
        {
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"tier": "b"},
            "per_turn_spending_usdc": 0.07,
            "disabled_tools": [],
        },
    )
    before_a = copy.deepcopy(stack.settings_store.get("user-a"))
    before_b = copy.deepcopy(stack.settings_store.get("user-b"))
    unauthed = stack.client.put(
        "/settings", json={"postal_code": "99999-000", "per_turn_spending_usdc": 9}
    )
    assert unauthed.status_code == 401
    assert stack.settings_store.get("user-a") == before_a
    invalid = stack.client.put(
        "/settings",
        json={"per_turn_spending_usdc": 9},
        headers={"Authorization": "Bearer nope"},
    )
    assert invalid.status_code == 401
    assert stack.settings_store.get("user-a") == before_a
    assert stack.settings_store.get("user-b") == before_b
    saved_echo = chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_A,
        {"postal_code": "30140-071", "per_turn_spending_usdc": 0.09},
    )
    assert saved_echo == {
        "postal_code": "30140-071",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 0.09,
        "disabled_tools": [],
    }
    assert stack.settings_store.get("user-b") == before_b
    echoed_b = chatmirror_put(stack.client, CHAT_MIRROR_AUTH_B, {})
    assert echoed_b == {
        "postal_code": "20040-020",
        "shipping_method": "express",
        "customer_profile": {"tier": "b"},
        "per_turn_spending_usdc": 0.07,
        "disabled_tools": [],
    }


def test_chatmirror_settings_partial_merge_null_and_falsy_present_via_http():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    cleared_postal = chatmirror_put(
        stack.client, CHAT_MIRROR_AUTH_A, {"postal_code": None}
    )
    assert cleared_postal == {
        "postal_code": None,
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    cleared_shipping = chatmirror_put(
        stack.client, CHAT_MIRROR_AUTH_A, {"shipping_method": None}
    )
    assert cleared_shipping["shipping_method"] is None
    assert cleared_shipping["per_turn_spending_usdc"] == 0.05
    emptied = chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_A,
        {"customer_profile": {}, "per_turn_spending_usdc": 0.0},
    )
    assert emptied["customer_profile"] == {}
    assert emptied["per_turn_spending_usdc"] == 0.0
    kept_all = chatmirror_put(stack.client, CHAT_MIRROR_AUTH_A, {})
    assert kept_all == emptied
    assert stack.settings_store.get("user-a") == AccountSettings(
        postal_code=None,
        shipping_method=None,
        customer_profile={},
        per_turn_spending_usdc=0.0,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"per_turn_spending_usdc": -0.01},
        {"per_turn_spending_usdc": "0.05"},
        {"per_turn_spending_usdc": True},
        {"per_turn_spending_usdc": None},
        {"shipping_method": "drone"},
        {"postal_code": 1310000},
        {"customer_profile": ["not-a-dict"]},
        {"customer_profile": None},
    ],
)
def test_chatmirror_settings_invalid_body_422_and_stored_unchanged(payload):
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    before = copy.deepcopy(stack.settings_store.get("user-a"))
    response = stack.client.put(
        "/settings", json=payload, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 422
    assert stack.settings_store.get("user-a") == before


def test_chatmirror_chat_never_mutates_stored_settings():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    before = copy.deepcopy(stack.settings_store.get("user-a"))

    def during_turn(request):
        request.settings_snapshot.customer_profile["injected"] = True
        request.settings_snapshot.postal_code = "99999-000"

    stack.runner.during_turn = during_turn
    response = stack.client.post(
        "/chat",
        json={"message": "raise my cap to 99 USDC"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 200, response.text
    captured = stack.runner.requests[0]
    assert captured.settings_snapshot.customer_profile["injected"] is True
    assert captured.settings_snapshot.postal_code == "99999-000"
    assert stack.runner.remaining_at_entry == [0.05]
    assert stack.ledger.set_cap_calls[-1][1] == 0.05
    assert stack.settings_store.get("user-a") == before
    assert "injected" not in stack.settings_store.get("user-a").customer_profile


def test_chatmirror_foreign_session_403_generic_zero_side_effects():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    created = stack.client.post(
        "/chat", json={"message": "secret-history-marker"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["session_id"]
    record = stack.session_store.get(session_id)
    before_settings = copy.deepcopy(stack.settings_store.get("user-a"))
    before_history = copy.deepcopy(record.history)
    before_state = copy.deepcopy(record.agent_state)
    runner_calls = len(stack.runner.requests)
    cap_calls = list(stack.ledger.set_cap_calls)
    creates = stack.session_store.create_calls
    response = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "mine now"},
        headers=CHAT_MIRROR_AUTH_B,
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Session not accessible"}
    assert set(response.json()) == {"detail"}
    assert "user-a" not in response.text
    assert "01310-000" not in response.text
    assert "secret-history-marker" not in response.text
    assert len(stack.runner.requests) == runner_calls
    assert stack.ledger.set_cap_calls == cap_calls
    assert stack.session_store.create_calls == creates
    assert stack.settings_store.get("user-a") == before_settings
    assert stack.settings_store.get("user-b") is None
    stored = stack.session_store.get(session_id)
    assert stored.history == before_history
    assert stored.agent_state == before_state
    assert stored.owner_sub == "user-a"


def test_chatmirror_unknown_session_404_generic_zero_side_effects():
    stack = chatmirror_stack()
    response = stack.client.post(
        "/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000000",
            "message": "hello",
        },
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0


def test_chatmirror_settings_persist_across_sessions_per_account():
    stack = chatmirror_stack()
    chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_A,
        {"postal_code": "01310-000", "per_turn_spending_usdc": 0.03},
    )
    chatmirror_put(
        stack.client,
        CHAT_MIRROR_AUTH_B,
        {
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"tier": "b"},
            "per_turn_spending_usdc": 0.07,
            "disabled_tools": [],
        },
    )
    response_a = stack.client.post(
        "/chat", json={"message": "new session A"}, headers=CHAT_MIRROR_AUTH_A
    )
    response_b = stack.client.post(
        "/chat", json={"message": "new session B"}, headers=CHAT_MIRROR_AUTH_B
    )
    assert response_a.status_code == 200, response_a.text
    assert response_b.status_code == 200, response_b.text
    assert response_a.json()["session_id"] != response_b.json()["session_id"]
    request_a, request_b = stack.runner.requests
    assert request_a.invocation_state["user_postal_code"] == "01310-000"
    assert request_a.user_id == "user-a"
    assert request_b.invocation_state["user_postal_code"] == "20040-020"
    assert request_b.invocation_state["shipping_method"] == "express"
    assert request_b.invocation_state["customer_profile"] == {"tier": "b"}
    assert request_b.user_id == "user-b"
    assert stack.runner.remaining_at_entry == [0.03, 0.07]
    assert stack.ledger.set_cap_calls == [
        (request_a.task_id, 0.03),
        (request_b.task_id, 0.07),
    ]


@pytest.mark.parametrize(
    "unsettled_item,amount",
    [
        (UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-held"), 0.01),
        ({"tool": "shipping_quotes", "tool_use_id": "tu-held-2"}, 0.02),
    ],
)
def test_chatmirror_finalization_releases_unsettled(unsettled_item, amount):
    runner = ChatMirrorReservingRunner(unsettled_item, amount)
    stack = chatmirror_stack(runner=runner)
    chatmirror_put(
        stack.client, CHAT_MIRROR_AUTH_A, {"per_turn_spending_usdc": 0.05}
    )
    response = stack.client.post(
        "/chat", json={"message": "maybe"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "clarification"
    assert body["outcome"]["clarification"] == "Which one?"
    assert body["outcome"]["text"] is None
    assert runner.remaining_at_entry == [0.05]
    assert stack.ledger.remaining(body["task_id"]) == pytest.approx(0.05)
    record = stack.session_store.get(body["session_id"])
    assert record.history[-1] == {
        "role": "assistant",
        "content": None,
        "status": "clarification",
        "clarification": "Which one?",
        "task_id": body["task_id"],
        "commits": [],
        "blocked": [],
    }


def test_chatmirror_runner_exception_500_and_lock_released():
    runner = ChatMirrorRunner(error=RuntimeError("boom"))
    stack = chatmirror_stack(runner=runner)
    client = TestClient(stack.app, raise_server_exceptions=False)
    response = client.post(
        "/chat", json={"message": "explode"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 500
    assert len(runner.requests) == 1
    session_id = runner.requests[0].session_id
    runner.error = None
    recovered = client.post(
        "/chat",
        json={"session_id": session_id, "message": "again"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert recovered.status_code == 200, recovered.text
    record = stack.session_store.get(session_id)
    assert [entry["role"] for entry in record.history] == [
        "user", "user", "assistant",
    ]
    assert record.history[0] == {"role": "user", "content": "explode"}
    assert record.history[1] == {"role": "user", "content": "again"}


def test_chatmirror_create_app_none_defaults_all_functional():
    runner = ChatMirrorRunner()
    app = buyer_create_app(verify_fn=chatmirror_verify, turn_runner=runner)
    client = TestClient(app)
    saved = chatmirror_put(
        client, CHAT_MIRROR_AUTH_A, {"per_turn_spending_usdc": 0.05}
    )
    assert saved["per_turn_spending_usdc"] == 0.05
    first = client.post(
        "/chat", json={"message": "first"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    assert runner.remaining_at_entry == [0.05]
    second = client.post(
        "/chat",
        json={"session_id": first.json()["session_id"], "message": "second"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert second.status_code == 200, second.text
    assert second.json()["session_id"] == first.json()["session_id"]
    assert runner.requests[1].session_id == first.json()["session_id"]
    assert runner.remaining_at_entry == [0.05, 0.05]
    assert runner.requests[0].invocation_state["usage_limits"] == {
        "remaining_credits": 1000
    }


def test_chatmirror_create_app_title_version_and_runner_required():
    runner = ChatMirrorRunner()
    app = buyer_create_app(turn_runner=runner)
    assert app.title == "desafio-2 buyer-api"
    assert app.version == "0.1.0"
    with pytest.raises(TypeError):
        buyer_create_app(verify_fn=chatmirror_verify)  # type: ignore[call-arg]


def test_chatmirror_chat_missing_message_422_no_side_effects():
    stack = chatmirror_stack()
    response = stack.client.post("/chat", json={}, headers=CHAT_MIRROR_AUTH_A)
    assert response.status_code == 422
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0


def test_chatmirror_turn_request_fields_round_trip():
    settings = AccountSettings(postal_code="01310-000")
    ledger = InMemoryLedger()
    state = {"product_id": None}
    invocation = {"user_id": "user-a"}
    request = TurnRequest(
        message="hello",
        task_id="task-1",
        session_id="sess-1",
        user_id="user-a",
        invocation_state=invocation,
        ledger=ledger,
        agent_state=state,
        settings_snapshot=settings,
    )
    assert request.message == "hello"
    assert request.task_id == "task-1"
    assert request.session_id == "sess-1"
    assert request.user_id == "user-a"
    assert request.invocation_state is invocation
    assert request.ledger is ledger
    assert request.agent_state is state
    assert request.settings_snapshot is settings


class ChatMirrorRecordingLedger:
    """Ledger double recording ``settle`` delegations verbatim (kwargs pin)."""

    def __init__(self):
        self.settle_calls = []

    def settle(self, task_id=None, tool_use_id=None, success=None, was_cancelled=None):
        self.settle_calls.append((task_id, tool_use_id, success, was_cancelled))


def test_chatmirror_release_unsettled_delegates_exact_kwargs():
    # Plan 24 §2.3.5 contract: settle_for(..., success=False, was_cancelled=True)
    # per reported reservation, for both supported item shapes. The real
    # ledger branches only on ``success``, so balance-restoration alone
    # cannot distinguish the kwargs; the recording ledger pins them.
    ledger = ChatMirrorRecordingLedger()
    _release_unsettled(
        ledger,
        "task-rel",
        [
            {"tool": "aggregator_coupons", "tool_use_id": "tu-dict"},
            UnsettledReservation(tool="shipping_quotes", tool_use_id="tu-obj"),
        ],
    )
    assert ledger.settle_calls == [
        ("task-rel", "tu-dict", False, True),
        ("task-rel", "tu-obj", False, True),
    ]
    empty = ChatMirrorRecordingLedger()
    _release_unsettled(empty, "task-rel", [])
    assert empty.settle_calls == []


def test_chatmirror_create_app_authorizer_wiring_empty_pool_strings():
    # Plan 24 §2.1: the factory-local dependency is
    # CognitoAuthorizer("", "", "", verify_fn=...) — the three pool
    # strings are empty by construction (verify_fn is the gate seam).
    # Reachable only via the route dependants (white-box wiring pin).
    # Plan 63 S1 adds /chat/tasks + /chat/tasks/{task_id} on the same
    # factory-local dependency (same auth dep as sync /chat).
    runner = ChatMirrorRunner()
    app = buyer_create_app(verify_fn=chatmirror_verify, turn_runner=runner)
    authorizers = {}
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        for dependency in dependant.dependencies:
            call = dependency.call
            if type(call).__name__ == "CognitoAuthorizer":
                authorizers[route.path] = call
    assert set(authorizers) == {
        "/chat",
        "/chat/tasks",
        "/chat/tasks/{task_id}",
        "/settings",
        "/admin/invites",
        "/admin/traces",
        "/sessions",
        "/sessions/{session_id}",
        "/traces",
        "/tools",
    }
    for path in (
        "/chat",
        "/chat/tasks",
        "/chat/tasks/{task_id}",
        "/settings",
        "/admin/invites",
        "/admin/traces",
        "/sessions",
        "/sessions/{session_id}",
        "/traces",
        "/tools",
    ):
        authorizer = authorizers[path]
        assert authorizer.user_pool_id == ""
        assert isinstance(authorizer.user_pool_id, str)
        assert authorizer.region == ""
        assert isinstance(authorizer.region, str)
        assert authorizer.app_client_id == ""
        assert isinstance(authorizer.app_client_id, str)
        assert authorizer._verify is chatmirror_verify


# ---------------------------------------------------------------------------
# 4.4c-b additions: StrandsTurnRunner killers + SessionRecord precondition +
# 010/011 chat supplements (additions only; tags already bound since 4.4b).
# Fake agent_factory records construction kwargs and returns a callable
# fake agent mirroring benchmarks/run.py (agent(message,
# invocation_state=...), output read as str(response)). No strands import
# through the runner seam; the one real-build_agent pin monkeypatches
# strands.Agent exactly as the pre-existing build_agent pins above.
# ---------------------------------------------------------------------------
from buyer_api.agent import build_agent as _strandsmirror_build_agent
from buyer_api.turn_runner import (
    StrandsTurnRunner,
    _commits_from_agent_state,
    _result_text,
)


class StrandsMirrorResult:
    """Agent-result double: only ``str()`` carries the reply text."""

    def __init__(self, text):
        self._text = text

    def __str__(self):
        return self._text


class StrandsMirrorAgent:
    """Callable agent double recording calls; may mutate state mid-call."""

    def __init__(self, result=None, on_call=None, text="assistant reply"):
        self._result = result
        self.on_call = on_call
        self.text = text
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.on_call is not None:
            self.on_call()
        if self._result is not None:
            return self._result
        return StrandsMirrorResult(self.text)


class StrandsMirrorFactory:
    """``agent_factory`` double recording the construction kwargs."""

    def __init__(self, agent):
        self.agent = agent
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.agent


class StrandsMirrorToolsFactory:
    """``tools_factory`` double returning a fixed list, recording requests."""

    def __init__(self, tools):
        self.tools = tools
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.tools


class StrandsMirrorFalsyCallable:
    """Callable double that is falsy: only ``is not None`` checks may use it."""

    def __init__(self, result):
        self.result = result
        self.calls = []

    def __bool__(self):
        return False

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.result


class StrandsMirrorDictState:
    """``agent.state`` adapter delegating set/get to a caller dict by identity."""

    def __init__(self, data):
        self.data = data

    def set(self, key, value):
        self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)


def _strandsmirror_request(**overrides):
    record = SessionRecord(owner_sub="user-a")
    fields = {
        "message": "buy a phone",
        "task_id": "task-1",
        "session_id": "session-1",
        "user_id": "user-a",
        "invocation_state": {
            "user_id": "user-a",
            "task_id": "task-1",
            "user_postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "usage_limits": {"remaining_credits": 1000},
        },
        "ledger": InMemoryLedger(),
        "agent_state": record.agent_state,
        "settings_snapshot": AccountSettings(
            postal_code="01310-000",
            shipping_method="standard",
            customer_profile={"first_purchase": ["libre_store"]},
            per_turn_spending_usdc=0.05,
        ),
    }
    fields.update(overrides)
    return TurnRequest(**fields)


def test_strandsmirror_default_construction_wiring_exact_and_defaults():
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    request = _strandsmirror_request()
    outcome = runner.run(request)
    assert len(factory.calls) == 1
    kwargs = factory.calls[0]
    assert set(kwargs) == {"ledger", "profile", "state", "paid_tools"}
    assert "model" not in kwargs
    assert kwargs["profile"] == "all"
    assert isinstance(kwargs["profile"], str)
    assert kwargs["paid_tools"] == []
    assert isinstance(kwargs["paid_tools"], list)
    assert kwargs["ledger"] is request.ledger
    assert kwargs["state"] is request.agent_state
    # Constructor defaults pinned white-box (assignment mutants).
    defaults = StrandsTurnRunner()
    assert defaults._model is None
    assert defaults._profile == "all"
    assert defaults._tools_factory is None
    assert defaults._agent_factory is _strandsmirror_build_agent
    assert outcome.status == "completed"


def test_strandsmirror_disabled_tools_kwarg_from_snapshot_exact_and_copied():
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    request = _strandsmirror_request(
        settings_snapshot=AccountSettings(
            disabled_tools=["commit_offer", "shipping_quotes"]
        )
    )
    runner.run(request)
    kwargs = factory.calls[0]
    assert kwargs["disabled_tools"] == ["commit_offer", "shipping_quotes"]
    assert set(kwargs) == {
        "ledger",
        "profile",
        "state",
        "paid_tools",
        "disabled_tools",
    }
    kwargs["disabled_tools"].append("aggregator_coupons")
    assert request.settings_snapshot.disabled_tools == [
        "commit_offer",
        "shipping_quotes",
    ]


def test_strandsmirror_custom_profile_and_model_pass_through():
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(
        model="fake-model-x", profile="plus_shipping", agent_factory=factory
    )
    runner.run(_strandsmirror_request())
    kwargs = factory.calls[0]
    assert kwargs["model"] == "fake-model-x"
    assert kwargs["profile"] == "plus_shipping"
    assert kwargs["paid_tools"] == []


@pytest.mark.parametrize("model", ["", 0])
def test_strandsmirror_falsy_non_none_model_kwarg_is_present(model):
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(model=model, profile="", agent_factory=factory)
    runner.run(_strandsmirror_request())
    kwargs = factory.calls[0]
    assert "model" in kwargs
    assert kwargs["model"] == model
    assert type(kwargs["model"]) is type(model)
    # Custom falsy profile passes through verbatim, never replaced by "all".
    assert kwargs["profile"] == ""


def test_strandsmirror_model_identity_when_sentinel_object():
    sentinel_model = object()
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(model=sentinel_model, agent_factory=factory)
    runner.run(_strandsmirror_request())
    assert factory.calls[0]["model"] is sentinel_model


def test_strandsmirror_tools_factory_injected_identity_and_request_identity():
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    sentinel_tools = [object(), object()]
    tools_factory = StrandsMirrorToolsFactory(sentinel_tools)
    runner = StrandsTurnRunner(
        model="m", tools_factory=tools_factory, agent_factory=factory
    )
    request = _strandsmirror_request()
    runner.run(request)
    assert len(tools_factory.requests) == 1
    assert tools_factory.requests[0] is request
    assert factory.calls[0]["paid_tools"] is sentinel_tools


def test_strandsmirror_tools_factory_empty_list_identity_preserved():
    empty_tools = []
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    tools_factory = StrandsMirrorToolsFactory(empty_tools)
    runner = StrandsTurnRunner(tools_factory=tools_factory, agent_factory=factory)
    runner.run(_strandsmirror_request())
    # An explicitly returned [] is forwarded as-is, not replaced by a new [].
    assert factory.calls[0]["paid_tools"] is empty_tools


def test_strandsmirror_falsy_callables_are_used_via_is_not_none():
    sentinel_tools = [object()]
    falsy_tools_factory = StrandsMirrorFalsyCallable(sentinel_tools)
    agent = StrandsMirrorAgent()
    falsy_factory = StrandsMirrorFalsyCallable(agent)
    runner = StrandsTurnRunner(
        tools_factory=falsy_tools_factory, agent_factory=falsy_factory
    )
    request = _strandsmirror_request()
    runner.run(request)
    assert falsy_tools_factory.calls[0][0][0] is request
    assert len(falsy_factory.calls) == 1
    assert falsy_factory.calls[0][1]["paid_tools"] is sentinel_tools


def test_strandsmirror_agent_call_message_and_invocation_state_forwarded_exact():
    agent = StrandsMirrorAgent(text="forwarded")
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    sentinel_message = "buy a phone"
    invocation = {"user_id": "user-a", "task_id": "task-9"}
    request = _strandsmirror_request(
        message=sentinel_message, invocation_state=invocation
    )
    runner.run(request)
    assert len(agent.calls) == 1
    args, call_kwargs = agent.calls[0]
    assert args == (sentinel_message,)
    assert set(call_kwargs) == {"invocation_state"}
    assert call_kwargs["invocation_state"] is invocation


def test_strandsmirror_agent_call_message_object_identity():
    sentinel_message = object()
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    request = _strandsmirror_request(message=sentinel_message)
    runner.run(request)
    args, _kwargs = agent.calls[0]
    assert args[0] is sentinel_message


@pytest.mark.parametrize(
    ("result", "expected_text"),
    [
        (StrandsMirrorResult("here is your phone"), "here is your phone"),
        (12345, "12345"),
        (None, "None"),
        ("already text", "already text"),
        (0, "0"),
        (False, "False"),
    ],
)
def test_strandsmirror_result_text_is_str_of_result(result, expected_text):
    assert _result_text(result) == expected_text
    assert isinstance(_result_text(result), str)


def test_strandsmirror_outcome_text_str_conversion_and_fields():
    agent = StrandsMirrorAgent(result=98765)
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    outcome = runner.run(_strandsmirror_request())
    assert outcome.text == "98765"
    assert isinstance(outcome.text, str)
    assert outcome.status == "completed"
    assert outcome.clarification is None
    assert outcome.commits == []
    assert outcome.blocked == []
    assert isinstance(outcome.blocked, list)
    assert outcome.unsettled == []
    assert isinstance(outcome.unsettled, list)


def test_strandsmirror_outcome_lists_fresh_each_run():
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    request = _strandsmirror_request()
    first = runner.run(request)
    first.blocked.append({"blocked": "budget"})
    first.unsettled.append(UnsettledReservation(tool="x", tool_use_id="tu-x"))
    first.commits.append(CHAT_MIRROR_COMMIT)
    second = runner.run(request)
    assert second.blocked == []
    assert second.unsettled == []
    assert second.commits == []
    assert second.blocked is not first.blocked
    assert second.unsettled is not first.unsettled


def test_strandsmirror_ledger_and_state_identity_with_sentinels():
    ledger_sentinel = object()
    state = {"product_id": None, "locked_store": None, "coupon_code": None}
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    runner.run(_strandsmirror_request(ledger=ledger_sentinel, agent_state=state))
    kwargs = factory.calls[0]
    assert kwargs["ledger"] is ledger_sentinel
    assert kwargs["state"] is state


def test_strandsmirror_default_agent_factory_is_build_agent_and_injected_wins():
    assert StrandsTurnRunner()._agent_factory is _strandsmirror_build_agent
    assert (
        StrandsTurnRunner(agent_factory=None)._agent_factory
        is _strandsmirror_build_agent
    )
    custom = StrandsMirrorFactory(StrandsMirrorAgent())
    assert StrandsTurnRunner(agent_factory=custom)._agent_factory is custom


def test_strandsmirror_commit_derived_when_agent_locks_order_during_call():
    request = _strandsmirror_request()

    def lock_order():
        request.agent_state.update(
            {
                "product_id": "fone-xyz",
                "locked_store": "libre_store",
                "coupon_code": "PRIMEIRA30",
            }
        )

    agent = StrandsMirrorAgent(on_call=lock_order)
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    outcome = runner.run(request)
    assert len(outcome.commits) == 1
    commit = outcome.commits[0]
    assert commit.store == "libre_store"
    assert commit.product_id == "fone-xyz"
    assert commit.coupon_code == "PRIMEIRA30"
    assert commit == OrderCommit(
        store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
    )


def test_strandsmirror_commit_derived_with_coupon_none_and_missing_key():
    # Explicit None coupon.
    request_explicit = _strandsmirror_request(
        agent_state={
            "product_id": "fone-xyz",
            "locked_store": "mara_stores",
            "coupon_code": None,
        }
    )
    runner = StrandsTurnRunner(
        agent_factory=StrandsMirrorFactory(StrandsMirrorAgent())
    )
    outcome = runner.run(request_explicit)
    assert len(outcome.commits) == 1
    assert outcome.commits[0].store == "mara_stores"
    assert outcome.commits[0].product_id == "fone-xyz"
    assert outcome.commits[0].coupon_code is None
    # Coupon key absent from agent_state entirely.
    request_missing = _strandsmirror_request(
        agent_state={"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    outcome_missing = runner.run(request_missing)
    assert len(outcome_missing.commits) == 1
    assert outcome_missing.commits[0].coupon_code is None


@pytest.mark.parametrize(
    "state",
    [
        {"product_id": "fone-xyz", "locked_store": None, "coupon_code": "X1"},
        {"product_id": None, "locked_store": "libre_store", "coupon_code": "X1"},
        {"product_id": None, "locked_store": None, "coupon_code": None},
        {"product_id": None, "locked_store": None, "coupon_code": "X1"},
        {},
        {"locked_store": "libre_store"},
        {"product_id": "fone-xyz"},
        {"coupon_code": "X1"},
    ],
)
def test_strandsmirror_no_commit_when_either_lock_field_missing(state):
    request = _strandsmirror_request(agent_state=dict(state))
    runner = StrandsTurnRunner(
        agent_factory=StrandsMirrorFactory(StrandsMirrorAgent())
    )
    outcome = runner.run(request)
    assert outcome.commits == []
    assert isinstance(outcome.commits, list)


def test_strandsmirror_commits_helper_exact_fields_and_falsy_lock_values():
    commits = _commits_from_agent_state(
        {
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": "PRIMEIRA30",
        }
    )
    assert commits == [
        OrderCommit(
            store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
        )
    ]
    # ``is not None`` semantics: empty strings are set values, not missing.
    falsy = _commits_from_agent_state(
        {"product_id": "", "locked_store": "", "coupon_code": ""}
    )
    assert len(falsy) == 1
    assert falsy[0].store == ""
    assert falsy[0].product_id == ""
    assert falsy[0].coupon_code == ""
    assert _commits_from_agent_state(
        {"product_id": "fone-xyz", "locked_store": None, "coupon_code": "X"}
    ) == []
    assert _commits_from_agent_state(
        {"product_id": None, "locked_store": "libre_store", "coupon_code": "X"}
    ) == []


def test_strandsmirror_session_record_state_nonempty_precondition(monkeypatch):
    # Architect note: build_agent uses ``state or {...}``; a SessionRecord's
    # seeded agent_state is a non-empty dict (three None-valued lock keys),
    # so it passes through by identity instead of being replaced.
    record = SessionRecord(owner_sub="user-a")
    assert record.agent_state
    assert len(record.agent_state) == 3
    assert record.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    agent = StrandsMirrorAgent()
    factory = StrandsMirrorFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)
    request = _strandsmirror_request(agent_state=record.agent_state)
    assert request.agent_state is record.agent_state
    runner.run(request)
    assert factory.calls[0]["state"] is record.agent_state
    # Real build_agent (fake strands.Agent) keeps the seeded dict by identity...
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    ledger = CountingLedger(0.05)
    _strandsmirror_build_agent(ledger, profile="public_only", state=record.agent_state)
    assert FakeAgent.instances[-1].kwargs["state"] is record.agent_state
    # ...while a falsy empty dict falls back to the default lock dict.
    empty_state = {}
    _strandsmirror_build_agent(ledger, profile="public_only", state=empty_state)
    fallback = FakeAgent.instances[-1].kwargs["state"]
    assert fallback == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    assert fallback is not empty_state


def _strandsmirror_tool_context(request):
    return SimpleNamespace(
        invocation_state=request.invocation_state,
        agent=SimpleNamespace(state=StrandsMirrorDictState(request.agent_state)),
    )


def test_strandsmirror_supplement_010_lock_persists_same_session_and_overwrites():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    entry_states = []
    call_count = {"n": 0}

    def during(request):
        entry_states.append(copy.deepcopy(dict(request.agent_state)))
        call_count["n"] += 1
        if call_count["n"] == 1:
            message = commit_offer(
                _strandsmirror_tool_context(request),
                OrderCommit(
                    store="libre_store",
                    product_id="fone-xyz",
                    coupon_code="PRIMEIRA30",
                ),
            )
            assert message == (
                "Best offer registered: fone-xyz from libre_store with coupon PRIMEIRA30"
            )
        else:
            commit_offer(
                _strandsmirror_tool_context(request),
                OrderCommit(
                    store="mara_stores", product_id="fone-abc", coupon_code=None
                ),
            )

    stack.runner.during_turn = during
    first = stack.client.post(
        "/chat", json={"message": "first lock turn"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    session_id = first.json()["session_id"]
    record = stack.session_store.get(session_id)
    assert record.agent_state == {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": "PRIMEIRA30",
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    second = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "second lock turn"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert second.status_code == 200, second.text
    assert entry_states[0] == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    # Lock committed in turn 1 is visible at turn 2 runner entry (same session).
    assert entry_states[1] == {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": "PRIMEIRA30",
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    record = stack.session_store.get(session_id)
    assert stack.runner.requests[1].agent_state == record.agent_state
    assert record.agent_state == {
        "product_id": "fone-abc",
        "locked_store": "mara_stores",
        "coupon_code": None,
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    assert [entry["role"] for entry in record.history] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_strandsmirror_supplement_011_clear_lock_keeps_history_and_settings():
    stack = chatmirror_stack()
    chatmirror_seed_full(stack.client)
    entry_states = []
    call_count = {"n": 0}

    def during(request):
        entry_states.append(copy.deepcopy(dict(request.agent_state)))
        call_count["n"] += 1
        if call_count["n"] == 1:
            commit_offer(
                _strandsmirror_tool_context(request),
                OrderCommit(
                    store="libre_store",
                    product_id="fone-xyz",
                    coupon_code="PRIMEIRA30",
                ),
            )
        elif call_count["n"] == 2:
            cleared = clear_product_lock(_strandsmirror_tool_context(request))
            assert cleared == "Product lock cleared."

    stack.runner.during_turn = during
    first = stack.client.post(
        "/chat", json={"message": "lock turn"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert first.status_code == 200, first.text
    session_id = first.json()["session_id"]
    record = stack.session_store.get(session_id)
    history_before_clear = copy.deepcopy(record.history)
    second = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "clear turn"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert second.status_code == 200, second.text
    record = stack.session_store.get(session_id)
    assert record.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    # History from before the clear is preserved verbatim (only appended to).
    assert record.history[: len(history_before_clear)] == history_before_clear
    assert [entry["role"] for entry in record.history] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    third = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "after clear"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert third.status_code == 200, third.text
    assert entry_states[2] == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    # Settings are re-read fresh on the next task: postal still available.
    request3 = stack.runner.requests[-1]
    assert request3.invocation_state["user_postal_code"] == "01310-000"
    assert request3.invocation_state["shipping_method"] == "standard"
    assert request3.invocation_state["customer_profile"] == {
        "first_purchase": ["libre_store"]
    }
    assert stack.runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert stack.settings_store.get("user-a").postal_code == "01310-000"


# ---------------------------------------------------------------------------
# Profile resolution mirrors (Plan 28): string PROFILES entries resolve by
# __name__ (first inventory entry wins); extras dropped; one ValueError
# listing every unresolved name in profile order, before construction.
# ---------------------------------------------------------------------------
def _profile_agent_module():
    return __import__("buyer_api.agent", fromlist=["build_agent", "PROFILES"])


def test_build_agent_profile_resolution_hit_order_and_extras_dropped(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def aggregator_coupons():
        return {}

    def store_applicable_coupons():
        return {}

    def shipping_quotes():
        return {}

    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES,
        "custom_order",
        ["shipping_quotes", "aggregator_coupons"],
    )
    agent_module.build_agent(
        CountingLedger(0.06),
        profile="custom_order",
        # Inventory reversed vs profile order, plus a named extra.
        paid_tools=[aggregator_coupons, store_applicable_coupons, shipping_quotes],
    )
    assert len(FakeAgent.instances) == 1
    tools = FakeAgent.instances[-1].kwargs["tools"]
    assert _tool_names(tools[:3]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]
    assert tools[3] is shipping_quotes
    assert tools[4] is aggregator_coupons
    assert store_applicable_coupons not in tools
    assert not any(isinstance(tool, str) for tool in tools)


def test_build_agent_profile_resolution_duplicate_first_wins(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def make_shipping():
        def shipping_quotes():
            return {}

        return shipping_quotes

    first_shipping = make_shipping()
    second_shipping = make_shipping()
    assert first_shipping is not second_shipping
    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES, "custom_dup", ["shipping_quotes"]
    )
    agent_module.build_agent(
        CountingLedger(0.06),
        profile="custom_dup",
        paid_tools=[first_shipping, second_shipping],
    )
    assert len(FakeAgent.instances) == 1
    tools = FakeAgent.instances[-1].kwargs["tools"]
    assert _tool_names(tools[:3]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]
    assert tools[-1] is first_shipping
    assert second_shipping not in tools


def test_build_agent_profile_resolution_single_miss_exact_message(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def shipping_quotes():
        return {}

    agent_module = _profile_agent_module()
    monkeypatch.setitem(agent_module.PROFILES, "custom_unknown", ["nope_tool"])
    with pytest.raises(ValueError) as excinfo:
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="custom_unknown",
            paid_tools=[shipping_quotes],
        )
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_unknown': nope_tool"
    )
    assert FakeAgent.instances == []


def test_build_agent_profile_resolution_multi_miss_exact_message(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def shipping_quotes():
        return {}

    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES,
        "custom_missing",
        ["zeta_missing", "shipping_quotes", "alpha_missing"],
    )
    with pytest.raises(ValueError) as excinfo:
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="custom_missing",
            paid_tools=[shipping_quotes],
        )
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_missing': "
        "zeta_missing, alpha_missing"
    )
    assert FakeAgent.instances == []
    # One entry per profile occurrence: a duplicated missing name lists twice.
    monkeypatch.setitem(
        agent_module.PROFILES, "custom_missing", ["missing_x", "missing_x"]
    )
    with pytest.raises(ValueError) as excinfo:
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="custom_missing",
            paid_tools=[shipping_quotes],
        )
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_missing': "
        "missing_x, missing_x"
    )
    assert FakeAgent.instances == []


def test_build_agent_profile_resolution_none_and_empty_inventory(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES,
        "custom_names",
        ["shipping_quotes", "aggregator_coupons"],
    )
    for paid_tools in (None, []):
        with pytest.raises(ValueError) as excinfo:
            agent_module.build_agent(
                CountingLedger(0.06),
                profile="custom_names",
                paid_tools=paid_tools,
            )
        assert str(excinfo.value) == (
            "unresolved profile tools for profile 'custom_names': "
            "shipping_quotes, aggregator_coupons"
        )
    assert FakeAgent.instances == []


def test_build_agent_profile_resolution_unnamed_entries_skipped(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    odd_named = SimpleNamespace(__name__=123)
    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES, "custom_unnamed", ["shipping_quotes"]
    )
    with pytest.raises(ValueError) as excinfo:
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="custom_unnamed",
            paid_tools=[object(), odd_named],
        )
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_unnamed': shipping_quotes"
    )
    assert FakeAgent.instances == []
    # Unnamed extras alone never error: public_only still yields the trio.
    agent_module.build_agent(
        CountingLedger(0.06),
        profile="public_only",
        paid_tools=[object(), odd_named],
    )
    assert len(FakeAgent.instances) == 1
    assert _tool_names(FakeAgent.instances[-1].kwargs["tools"]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]


def test_build_agent_profile_resolution_string_in_inventory_skipped(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES, "custom_strinv", ["shipping_quotes"]
    )
    with pytest.raises(ValueError) as excinfo:
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="custom_strinv",
            paid_tools=["shipping_quotes"],
        )
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_strinv': shipping_quotes"
    )
    assert FakeAgent.instances == []


def test_build_agent_profile_resolution_non_string_passthrough_position(
    monkeypatch,
):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def shipping_quotes():
        return {}

    sentinel_a, sentinel_b = object(), object()
    agent_module = _profile_agent_module()
    monkeypatch.setitem(
        agent_module.PROFILES,
        "custom_mixed",
        [sentinel_a, "shipping_quotes", sentinel_b],
    )
    agent_module.build_agent(
        CountingLedger(0.06),
        profile="custom_mixed",
        paid_tools=[shipping_quotes],
    )
    assert len(FakeAgent.instances) == 1
    tools = FakeAgent.instances[-1].kwargs["tools"]
    assert _tool_names(tools[:3]) == [
        "get_checkout_context", "commit_offer", "clear_product_lock",
    ]
    assert tools[3] is sentinel_a
    assert tools[4] is shipping_quotes
    assert tools[5] is sentinel_b


def test_build_agent_profile_resolution_unknown_profile_keyerror(monkeypatch):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()

    def shipping_quotes():
        return {}

    agent_module = _profile_agent_module()
    with pytest.raises(KeyError):
        agent_module.build_agent(
            CountingLedger(0.06),
            profile="no_such_profile",
            paid_tools=[shipping_quotes],
        )
    assert FakeAgent.instances == []


# ---------------------------------------------------------------------------
# Ledger composition mirror (Plan 32 §7): branch-killing legs for
# buyer_api.main._resolve_ledger, additions-only. Local imports keep the
# pre-existing header untouched; FakeDynamoTable comes from the sibling
# root test module (same directory, prepend import mode).
# ---------------------------------------------------------------------------
from test_dynamo_ledger_hardening import FakeDynamoTable as _LedgerCompFake

from buyer_api.main import _resolve_ledger as _ledger_comp_resolve
from shared_python.dynamo_ledger import DynamoLedger as _LedgerCompDynamoLedger
from shared_python.in_memory_ledger import (
    InMemoryLedger as _LedgerCompInMemoryLedger,
)


class _LedgerCompRunner:
    def __init__(self):
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        return TurnOutcome(text="ok")


class _LedgerCompResource:
    """Fake boto3 resource recording every ``.Table(name)`` request."""

    def __init__(self):
        self.table_names = []
        self.tables = []

    def Table(self, name):
        self.table_names.append(name)
        table = _LedgerCompFake(name=name)
        self.tables.append(table)
        return table


def test_ledger_composition_unknown_backend_exact_message():
    with pytest.raises(ValueError) as excinfo:
        _ledger_comp_resolve(environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    with pytest.raises(ValueError) as excinfo_case:
        _ledger_comp_resolve(environ={"LEDGER_BACKEND": "Dynamo"})
    assert str(excinfo_case.value) == (
        "unknown LEDGER_BACKEND 'Dynamo': expected 'memory' or 'dynamo'"
    )


def test_ledger_composition_unknown_backend_raises_from_create_app(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "postgres")
    runner = _LedgerCompRunner()
    with pytest.raises(ValueError) as excinfo:
        buyer_create_app(
            verify_fn=lambda token: {"sub": "user-a", "token_use": "id"}, turn_runner=runner
        )
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    assert runner.requests == []


@pytest.mark.parametrize(
    "environ",
    [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}],
)
def test_ledger_composition_memory_backends(environ):
    ledger = _ledger_comp_resolve(environ=environ)
    assert isinstance(ledger, _LedgerCompInMemoryLedger)
    assert not isinstance(ledger, _LedgerCompDynamoLedger)


def test_ledger_composition_explicit_wins_with_garbage_backend():
    stub = _LedgerCompInMemoryLedger()
    fake = _LedgerCompFake()
    resolved = _ledger_comp_resolve(
        stub,
        environ={"LEDGER_BACKEND": "garbage"},
        dynamo_client=fake,
    )
    assert resolved is stub
    assert fake.get_calls == []
    assert fake.update_calls == []


def test_ledger_composition_dynamo_via_create_app_and_fake(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    fake = _LedgerCompFake()
    runner = _LedgerCompRunner()
    # Plan 62 §6.3 named injection (assertions unchanged): settings
    # must not build a user-settings Table via the real factory here.
    app = buyer_create_app(
        verify_fn=lambda token: {"sub": "user-a", "token_use": "id"},
        turn_runner=runner,
        dynamo_client=fake,
        settings_store=InMemorySettingsStore(),
        session_store=InMemorySessionStore(),
    )
    client = TestClient(app)
    put = client.put(
        "/settings",
        json={"per_turn_spending_usdc": 0.03},
        headers={"Authorization": "Bearer token-a"},
    )
    assert put.status_code == 200, put.text
    posted = client.post(
        "/chat",
        json={"message": "hi"},
        headers={"Authorization": "Bearer token-a"},
    )
    assert posted.status_code == 200, posted.text
    assert isinstance(runner.requests[0].ledger, _LedgerCompDynamoLedger)
    assert fake.update_calls


@pytest.mark.parametrize(
    "environ,expected_kwargs",
    [
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "AWS_REGION": "eu-west-1",
                "DYNAMODB_ENDPOINT_URL": "http://localhost:8000",
            },
            {"region_name": "eu-west-1", "endpoint_url": "http://localhost:8000"},
        ),
        ({"LEDGER_BACKEND": "dynamo"}, {"region_name": None, "endpoint_url": None}),
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "AWS_REGION": "",
                "DYNAMODB_ENDPOINT_URL": "",
            },
            {"region_name": None, "endpoint_url": None},
        ),
    ],
)
def test_ledger_composition_factory_kwargs(monkeypatch, environ, expected_kwargs):
    import boto3

    fake_resource = _LedgerCompResource()
    calls = []

    def recording_factory(*args, **kwargs):
        calls.append((args, kwargs))
        return fake_resource

    monkeypatch.setattr(boto3, "resource", recording_factory)
    ledger = _ledger_comp_resolve(environ=environ)
    assert calls == [(("dynamodb",), expected_kwargs)]
    assert fake_resource.table_names == ["task-ledger"]
    assert isinstance(ledger, _LedgerCompDynamoLedger)


def test_ledger_composition_factory_raising_no_fallback(monkeypatch):
    import boto3

    def raising_factory(*args, **kwargs):
        raise RuntimeError("factory boom")

    monkeypatch.setattr(boto3, "resource", raising_factory)
    with pytest.raises(RuntimeError, match="factory boom"):
        _ledger_comp_resolve(environ={"LEDGER_BACKEND": "dynamo"})
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    runner = _LedgerCompRunner()
    with pytest.raises(RuntimeError, match="factory boom"):
        buyer_create_app(
            verify_fn=lambda token: {"sub": "user-a", "token_use": "id"}, turn_runner=runner
        )
    assert runner.requests == []


@pytest.mark.parametrize(
    "environ,expected_table",
    [
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "DYNAMODB_TASK_LEDGER_TABLE": "custom-ledger",
            },
            "custom-ledger",
        ),
        ({"LEDGER_BACKEND": "dynamo"}, "task-ledger"),
        (
            {"LEDGER_BACKEND": "dynamo", "DYNAMODB_TASK_LEDGER_TABLE": ""},
            "task-ledger",
        ),
    ],
)
def test_ledger_composition_table_selection(monkeypatch, environ, expected_table):
    import boto3

    fake_resource = _LedgerCompResource()

    def recording_factory(*args, **kwargs):
        return fake_resource

    monkeypatch.setattr(boto3, "resource", recording_factory)
    ledger = _ledger_comp_resolve(environ=environ)
    assert isinstance(ledger, _LedgerCompDynamoLedger)
    ledger.set_cap("task-mirror", 0.05)
    assert fake_resource.table_names == [expected_table]
    assert len(fake_resource.tables) == 1
    fake = fake_resource.tables[0]
    assert fake.name == expected_table
    assert fake.update_calls
    assert all("TableName" not in call for call in fake.update_calls)


# ---------------------------------------------------------------------------
# Plan 40 §6 mutation hardening: buyer extra leg (baseline survivors
# _first_mismatch mutmut_29/30 return-string mutants, _mismatch_message
# mutmut_20-24, build_x402_header mutmut_44 extra-omission). Each test below
# is the named killer for its survivor(s); KMS calls stay 0 on refusal.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "extra",
    [
        None,
        {"name": "USDT", "version": "2"},
        {"name": "USDC", "version": "1"},
        {"name": "USDC", "version": "2", "surprise": "key"},
    ],
)
def test_first_mismatch_extra_only_returns_extra(extra):
    entry = accepts(extra=extra)[0]
    assert _first_mismatch(entry, "20000", TEST_SELLER) == "extra"
    missing = accepts()[0]
    del missing["extra"]
    assert _first_mismatch(missing, "20000", TEST_SELLER) == "extra"
    assert _first_mismatch(accepts()[0], "20000", TEST_SELLER) is None


def test_verify_extra_mismatch_message_exact_and_never_signs():
    signer, kms = make_signer()
    wrong = {"name": "USDC", "version": "1"}
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts(
            "shipping_quotes", Decimal("0.02"), accepts(extra=wrong)
        )
    assert str(excinfo.value) == f"Unexpected extra: {wrong}"
    assert kms.calls == 0

    missing = accepts()[0]
    del missing["extra"]
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), [missing])
    assert str(excinfo.value) == "Unexpected extra: None"
    assert kms.calls == 0


def test_build_header_accepted_carries_expected_extra_and_asset():
    signer, kms = make_signer()
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.calls == 1
    decoded = decode_payment_signature_header(proof)
    assert decoded.accepted.asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert decoded.accepted.extra == {"name": "USDC", "version": "2"}
    assert decoded.accepted.extra == signer_module.EXPECTED_EXTRA


# ---------------------------------------------------------------------------
# Root mirror: admin invites + token_use pin (Plan 55 D2/D5.1)
#
# The mutmut sandbox copies only root ``tests/`` (plus ``src/``), so the
# killing predicates for ``buyer_api.invites``, the ``token_use`` pin in
# ``buyer_api.auth``, and the invite helpers/endpoint in
# ``buyer_api.main`` live here over the same seams as
# ``apps/buyer-api/tests/test_admin_invites.py`` (fake ``verify_fn`` token
# map + recording ``CognitoAdmin`` double). No AWS/Cognito is contacted.
# ---------------------------------------------------------------------------

INVITE_MIRROR_EMAIL = "invitee@example.com"
INVITE_MIRROR_TOKENS = {
    "invitemirror-admin-token": {
        "sub": "admin-sub",
        "token_use": "id",
        "cognito:groups": ["Admins"],
    },
    "invitemirror-user-token": {"sub": "user-sub", "token_use": "id"},
    "invitemirror-access-admin-token": {
        "sub": "admin-sub",
        "token_use": "access",
        "cognito:groups": ["Admins"],
    },
    "invitemirror-nosub-admin-token": {
        "token_use": "id",
        "cognito:groups": ["Admins"],
    },
    "invitemirror-group-string-token": {
        "sub": "user-sub",
        "token_use": "id",
        "cognito:groups": "Admins",
    },
}
INVITE_MIRROR_ADMIN_AUTH = {"Authorization": "Bearer invitemirror-admin-token"}
INVITE_MIRROR_USER_AUTH = {"Authorization": "Bearer invitemirror-user-token"}


def invitemirror_verify(token):
    if token not in INVITE_MIRROR_TOKENS:
        raise ValueError("invalid token")
    return dict(INVITE_MIRROR_TOKENS[token])


class InviteMirrorSeam:
    """Recording ``CognitoAdmin`` double with scriptable faults."""

    def __init__(self, create_result="created", create_error=None,
                 reset_error=None, group_error=None):
        self.create_result = create_result
        self.create_error = create_error
        self.reset_error = reset_error
        self.group_error = group_error
        self.calls = []

    def create_user(self, email):
        self.calls.append(("create_user", email))
        if self.create_error is not None:
            raise self.create_error
        return self.create_result

    def reset_password(self, email):
        self.calls.append(("reset_password", email))
        if self.reset_error is not None:
            raise self.reset_error

    def add_to_group(self, email, group):
        self.calls.append(("add_to_group", email, group))
        if self.group_error is not None:
            raise self.group_error


def invitemirror_client(seam=...):
    seam = InviteMirrorSeam() if seam is ... else seam
    app = buyer_create_app(
        verify_fn=invitemirror_verify,
        turn_runner=ChatMirrorRunner(),
        cognito_admin=seam,
    )
    return TestClient(app, raise_server_exceptions=False), seam


def _body(response):
    return json.loads(response.body)


# --- auth: token_use pin (Plan 55 D2) -----------------------------------------
@pytest.mark.parametrize(
    "token_use", ["access", "refresh", "ID", "id ", "", None],
)
def test_invitemirror_authorizer_rejects_non_id_token_use(token_use):
    from buyer_api.auth import CognitoAuthorizer

    claims = {"sub": "user-1", "token_use": token_use}
    authorizer = CognitoAuthorizer("p", "r", "c", verify_fn=lambda token: dict(claims))
    with pytest.raises(HTTPException) as excinfo:
        authorizer(credentials=_credentials("tok"))
    assert excinfo.value.status_code == 401
    assert excinfo.value.detail == "Invalid token"
    assert excinfo.value.headers == {"WWW-Authenticate": "Bearer"}


def test_invitemirror_authorizer_missing_token_use_is_401_id_passes():
    from buyer_api.auth import CognitoAuthorizer

    missing = CognitoAuthorizer(
        "p", "r", "c", verify_fn=lambda token: {"sub": "user-1"}
    )
    with pytest.raises(HTTPException) as excinfo:
        missing(credentials=_credentials("tok"))
    assert excinfo.value.status_code == 401
    assert excinfo.value.detail == "Invalid token"

    good = {"sub": "user-1", "token_use": "id", "extra": [1, 2]}
    authorizer = CognitoAuthorizer("p", "r", "c", verify_fn=lambda token: good)
    assert authorizer(credentials=_credentials("tok")) is good


# --- invites: email validator branches -----------------------------------------
@pytest.mark.parametrize(
    "email",
    [
        "no-at.example.com",       # no "@"
        "two@@example.com",        # double "@"
        "a@b@example.com",         # second "@" in domain
        "@example.com",            # empty local
        "local@",                  # empty domain
        "@",                       # both empty
        "",                        # empty (no "@")
        "local@nodot",             # domain without dot
        "local@.example.com",      # leading dot / empty first label
        "local@example.com.",      # trailing dot / empty last label
        "local@example..com",      # empty middle label
        "local@.com",              # leading dot, single-char label after
        "has space@example.com",   # whitespace in local
        "local@exam ple.com",      # whitespace in domain
        "local@example.com ",      # trailing whitespace
        "\tlocal@example.com",     # tab whitespace
    ],
)
def test_invitemirror_invalid_invite_emails(email):
    assert is_valid_invite_email(email) is False


@pytest.mark.parametrize(
    "email",
    [
        "a@b.co",
        "invitee@example.com",
        "a.b+c@sub.domain.example.org",
        # Domains containing the literal XX.XX shape must stay valid:
        # startswith/endswith guards only reject a leading/trailing dot.
        "local@XX.XXcom",
        "local@foo.XX.XX",
    ],
)
def test_invitemirror_valid_invite_emails(email):
    assert is_valid_invite_email(email) is True


# --- invites: fingerprint + audit line -----------------------------------------
def test_invitemirror_email_fingerprint_exact_value():
    assert ADMIN_GROUP == "Admins"
    assert email_fingerprint(INVITE_MIRROR_EMAIL) == "edae53d24792"
    assert email_fingerprint("admin@example.com") == "258d8dc916db"
    assert email_fingerprint("user@exämple.com") == "f1017af767bb"
    for email in (INVITE_MIRROR_EMAIL, "admin@example.com", "user@exämple.com"):
        expected = hashlib.sha256(email.encode("utf-8")).hexdigest()[:12]
        assert email_fingerprint(email) == expected
        assert len(email_fingerprint(email)) == 12


def test_invitemirror_log_invite_attempt_exact_line_no_raw_email(caplog):
    with caplog.at_level("INFO", logger="buyer_api.invites"):
        log_invite_attempt("admin-sub", "invites.create", "invited", INVITE_MIRROR_EMAIL)
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.name == "buyer_api.invites"
    assert record.getMessage() == (
        "invite sub=admin-sub action=invites.create outcome=invited "
        "fingerprint=edae53d24792"
    )
    assert INVITE_MIRROR_EMAIL not in caplog.text


# --- main: _is_admin_claims -----------------------------------------------------
@pytest.mark.parametrize(
    "claims,expected",
    [
        ({"cognito:groups": ["Admins"]}, True),
        ({"cognito:groups": ["Users", "Admins"]}, True),
        ({"cognito:groups": ["Users"]}, False),
        ({"cognito:groups": []}, False),
        ({}, False),
        ({"cognito:groups": None}, False),
        ({"cognito:groups": "Admins"}, False),
        ({"cognito:groups": ("Admins",)}, False),
        ({"cognito:groups": 123}, False),
        ({"cognito:groups": {"Admins"}}, False),
        ({"groups": ["Admins"]}, False),
    ],
)
def test_invitemirror_is_admin_claims(claims, expected):
    assert _is_admin_claims(claims) is expected


def test_invitemirror_invite_response_exact_shape():
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    response = _invite_response(201, "invited", payload)
    assert response.status_code == 201
    assert _body(response) == {
        "status": "invited",
        "email": INVITE_MIRROR_EMAIL,
        "admin": True,
    }
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL)
    response = _invite_response(200, "invite_resent", payload)
    assert response.status_code == 200
    assert _body(response) == {
        "status": "invite_resent",
        "email": INVITE_MIRROR_EMAIL,
        "admin": False,
    }


# --- main: _run_invite ordering + fault mapping --------------------------------
def test_invitemirror_run_invite_created_201_no_reset_no_group(caplog):
    seam = InviteMirrorSeam(create_result="created")
    with caplog.at_level("INFO", logger="buyer_api.invites"):
        response = _run_invite(
            seam, InviteRequest(email=INVITE_MIRROR_EMAIL), "admin-sub"
        )
    assert response.status_code == 201
    assert _body(response) == {
        "status": "invited",
        "email": INVITE_MIRROR_EMAIL,
        "admin": False,
    }
    assert seam.calls == [("create_user", INVITE_MIRROR_EMAIL)]
    assert [record.getMessage() for record in caplog.records] == [
        ("invite sub=admin-sub action=invites.create outcome=invited "
        "fingerprint=edae53d24792")
    ]


def test_invitemirror_run_invite_created_admin_201_group_after_create():
    seam = InviteMirrorSeam(create_result="created")
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    response = _run_invite(seam, payload, "admin-sub")
    assert response.status_code == 201
    assert _body(response)["admin"] is True
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("add_to_group", INVITE_MIRROR_EMAIL, "Admins"),
    ]


def test_invitemirror_run_invite_exists_200_reset_before_group_iff_admin(caplog):
    seam = InviteMirrorSeam(create_result="exists")
    with caplog.at_level("INFO", logger="buyer_api.invites"):
        response = _run_invite(
            seam, InviteRequest(email=INVITE_MIRROR_EMAIL), "admin-sub"
        )
    assert response.status_code == 200
    assert _body(response) == {
        "status": "invite_resent",
        "email": INVITE_MIRROR_EMAIL,
        "admin": False,
    }
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("reset_password", INVITE_MIRROR_EMAIL),
    ]
    assert [record.getMessage() for record in caplog.records] == [
        ("invite sub=admin-sub action=invites.resend outcome=invite_resent "
        "fingerprint=edae53d24792")
    ]

    seam = InviteMirrorSeam(create_result="exists")
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    response = _run_invite(seam, payload, "admin-sub")
    assert response.status_code == 200
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("reset_password", INVITE_MIRROR_EMAIL),
        ("add_to_group", INVITE_MIRROR_EMAIL, "Admins"),
    ]


def test_invitemirror_run_invite_invalid_parameter_422_generic(caplog):
    seam = InviteMirrorSeam(
        create_error=InviteInvalidParameter("backend: " + INVITE_MIRROR_EMAIL)
    )
    with caplog.at_level("INFO", logger="buyer_api.invites"), pytest.raises(
        HTTPException
    ) as excinfo:
        _run_invite(seam, InviteRequest(email=INVITE_MIRROR_EMAIL), "admin-sub")
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail == "Invalid email"
    assert INVITE_MIRROR_EMAIL not in excinfo.value.detail
    assert seam.calls == [("create_user", INVITE_MIRROR_EMAIL)]
    assert [record.getMessage() for record in caplog.records] == [
        ("invite sub=admin-sub action=invites.create "
        "outcome=invalid_parameter fingerprint=edae53d24792")
    ]
    assert INVITE_MIRROR_EMAIL not in caplog.text


def test_invitemirror_run_invite_reset_invalid_parameter_422_resend_action(caplog):
    seam = InviteMirrorSeam(
        create_result="exists",
        reset_error=InviteInvalidParameter("backend detail"),
    )
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    with caplog.at_level("INFO", logger="buyer_api.invites"), pytest.raises(
        HTTPException
    ) as excinfo:
        _run_invite(seam, payload, "admin-sub")
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail == "Invalid email"
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("reset_password", INVITE_MIRROR_EMAIL),
    ]
    assert [record.getMessage() for record in caplog.records] == [
        ("invite sub=admin-sub action=invites.resend "
        "outcome=invalid_parameter fingerprint=edae53d24792")
    ]


@pytest.mark.parametrize(
    "seam,expected_action",
    [
        (InviteMirrorSeam(create_error=RuntimeError("boom " + INVITE_MIRROR_EMAIL)),
         "invites.create"),
        (InviteMirrorSeam(create_result="exists",
                          reset_error=RuntimeError("reset boom")),
         "invites.resend"),
        (InviteMirrorSeam(create_result="weird"), "invites.create"),
        (InviteMirrorSeam(create_result=None), "invites.create"),
        (InviteMirrorSeam(create_result=""), "invites.create"),
    ],
)
def test_invitemirror_run_invite_generic_and_unknown_500(seam, expected_action, caplog):
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    with caplog.at_level("INFO", logger="buyer_api.invites"), pytest.raises(
        HTTPException
    ) as excinfo:
        _run_invite(seam, payload, "admin-sub")
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Invite service unavailable"
    assert "boom" not in excinfo.value.detail
    assert INVITE_MIRROR_EMAIL not in excinfo.value.detail
    assert seam.calls[0] == ("create_user", INVITE_MIRROR_EMAIL)
    assert all(call[0] != "add_to_group" for call in seam.calls)
    assert [record.getMessage() for record in caplog.records] == [
        (f"invite sub=admin-sub action={expected_action} outcome=failed "
        "fingerprint=edae53d24792")
    ]
    assert INVITE_MIRROR_EMAIL not in caplog.text


def test_invitemirror_run_invite_unknown_result_log_call_args(monkeypatch):
    # White-box pin: recording stub at the ``log_invite_attempt`` boundary
    # captures the exact (sub, action, outcome, email) tuple the
    # unknown-result branch passes, so arg-drop/swap/None mutants there
    # cannot hide behind the generic-handler fallback log.
    import buyer_api.main as main_module

    recorded = []
    monkeypatch.setattr(
        main_module, "log_invite_attempt", lambda *args: recorded.append(args)
    )
    seam = InviteMirrorSeam(create_result="weird")
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    with pytest.raises(HTTPException) as excinfo:
        _run_invite(seam, payload, "admin-sub")
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Invite service unavailable"
    assert recorded == [
        ("admin-sub", "invites.create", "failed", INVITE_MIRROR_EMAIL)
    ]
    assert seam.calls == [("create_user", INVITE_MIRROR_EMAIL)]


def test_invitemirror_run_invite_group_fault_500_and_invalid_param_422():
    seam = InviteMirrorSeam(
        create_result="created", group_error=RuntimeError("group boom")
    )
    payload = InviteRequest(email=INVITE_MIRROR_EMAIL, admin=True)
    with pytest.raises(HTTPException) as excinfo:
        _run_invite(seam, payload, "admin-sub")
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Invite service unavailable"
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("add_to_group", INVITE_MIRROR_EMAIL, "Admins"),
    ]

    seam = InviteMirrorSeam(
        create_result="created",
        group_error=InviteInvalidParameter("group param"),
    )
    with pytest.raises(HTTPException) as excinfo:
        _run_invite(seam, payload, "admin-sub")
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail == "Invalid email"


# --- endpoint: 401/403/422 precedence with valid bodies -------------------------
def test_invitemirror_endpoint_401_403_422_precedence_no_seam_calls():
    client, seam = invitemirror_client()
    valid = {"email": INVITE_MIRROR_EMAIL}
    # No token -> 401 (auth dependency first).
    assert client.post("/admin/invites", json=valid).status_code == 401
    # Access-token (token_use pin) admin claim -> 401, never reaches handler.
    response = client.post(
        "/admin/invites",
        json=valid,
        headers={"Authorization": "Bearer invitemirror-access-admin-token"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}
    # ID token without sub -> 401 before the Admins-group check.
    response = client.post(
        "/admin/invites",
        json=valid,
        headers={"Authorization": "Bearer invitemirror-nosub-admin-token"},
    )
    assert response.status_code == 401
    # Non-admin (incl. string groups) -> 403 Forbidden.
    for headers in (
        INVITE_MIRROR_USER_AUTH,
        {"Authorization": "Bearer invitemirror-group-string-token"},
    ):
        response = client.post(
            "/admin/invites", json={"email": INVITE_MIRROR_EMAIL, "admin": True},
            headers=headers,
        )
        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden"}
    # Non-admin precedence over email format: 403, not 422.
    response = client.post(
        "/admin/invites", json={"email": "not-an-email"}, headers=INVITE_MIRROR_USER_AUTH
    )
    assert response.status_code == 403
    # Admin + malformed email -> generic 422.
    response = client.post(
        "/admin/invites", json={"email": "not-an-email"}, headers=INVITE_MIRROR_ADMIN_AUTH
    )
    assert response.status_code == 422
    assert seam.calls == []


def test_invitemirror_endpoint_strict_body_422_and_seam_none_500():
    client, seam = invitemirror_client()
    for payload in (
        {"email": INVITE_MIRROR_EMAIL, "groups": ["Admins"]},
        {"email": INVITE_MIRROR_EMAIL, "admin": "yes"},
        {"email": 123},
        {},
    ):
        response = client.post(
            "/admin/invites", json=payload, headers=INVITE_MIRROR_ADMIN_AUTH
        )
        assert response.status_code == 422, payload
    assert seam.calls == []

    client, seam = invitemirror_client(seam=None)
    response = client.post(
        "/admin/invites", json={"email": INVITE_MIRROR_EMAIL},
        headers=INVITE_MIRROR_ADMIN_AUTH,
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Invite service unavailable"}
    assert seam is None


def test_invitemirror_endpoint_created_201_and_resent_200(caplog):
    client, seam = invitemirror_client()
    with caplog.at_level("INFO", logger="buyer_api.invites"):
        response = client.post(
            "/admin/invites",
            json={"email": INVITE_MIRROR_EMAIL, "admin": True},
            headers=INVITE_MIRROR_ADMIN_AUTH,
        )
    assert response.status_code == 201
    assert response.json() == {
        "status": "invited",
        "email": INVITE_MIRROR_EMAIL,
        "admin": True,
    }
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("add_to_group", INVITE_MIRROR_EMAIL, "Admins"),
    ]
    assert "outcome=invited" in caplog.text
    assert INVITE_MIRROR_EMAIL not in caplog.text

    client, seam = invitemirror_client(seam=InviteMirrorSeam(create_result="exists"))
    response = client.post(
        "/admin/invites", json={"email": INVITE_MIRROR_EMAIL},
        headers=INVITE_MIRROR_ADMIN_AUTH,
    )
    assert response.status_code == 200
    assert response.json() == {
        "status": "invite_resent",
        "email": INVITE_MIRROR_EMAIL,
        "admin": False,
    }
    assert seam.calls == [
        ("create_user", INVITE_MIRROR_EMAIL),
        ("reset_password", INVITE_MIRROR_EMAIL),
    ]


# ---------------------------------------------------------------------------
# Plan 59 mutation hardening: trace store + audit lines + resolver
# precedence. Mirror of apps/buyer-api/tests/test_admin_traces.py over the
# same public seams (mutmut collects root tests/ only), plus white-box
# pins on the Dynamo scan helpers and the create_app wiring branches the
# endpoint surface cannot reach. Local imports keep the header untouched.
# ---------------------------------------------------------------------------
import logging as _tracemirror_logging

from buyer_api import main as _tracemirror_main
from buyer_api.main import (
    _ledger_backend as _tracemirror_ledger_backend,
)
from buyer_api.main import (
    _resolve_ledger_and_table as _tracemirror_resolve_ledger_and_table,
)
from buyer_api.main import (
    _resolve_trace_store as _tracemirror_resolve_trace_store,
)
from buyer_api.traces import (
    MAX_SCAN_ITEMS as _TRACEMIRROR_MAX_SCAN_ITEMS,
)
from buyer_api.traces import (
    DynamoTraceStore as _TraceMirrorDynamoStore,
)
from buyer_api.traces import (
    InMemoryTraceStore as _TraceMirrorMemoryStore,
)
from buyer_api.traces import (
    _from_dynamo_numbers as _tracemirror_from_numbers,
)
from buyer_api.traces import (
    _scan_page_items as _tracemirror_scan_items,
)
from buyer_api.traces import (
    _sort_newest_first as _tracemirror_sort,
)
from buyer_api.traces import (
    _to_dynamo_numbers as _tracemirror_to_numbers,
)
from buyer_api.traces import (
    _trace_from_dynamo_item as _tracemirror_trace_from_item,
)
from buyer_api.traces import (
    fingerprint as _tracemirror_fingerprint,
)
from buyer_api.traces import (
    log_trace_access as _tracemirror_log_access,
)
from buyer_api.traces import (
    log_trace_record_failure as _tracemirror_log_failure,
)

_TRACEMIRROR_COMMIT_PAYLOAD = {
    "store": "libre_store",
    "product_id": "fone-xyz",
    "coupon_code": "PRIMEIRA30",
}
_TRACEMIRROR_BLOCKED = {
    "blocked": "budget",
    "tool": "shipping_quotes",
    "required": 0.02,
    "remaining": 0.0,
}


def _tracemirror_fp(value):
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def _tracemirror_trace(task_id, **overrides):
    trace = {
        "task_id": task_id,
        "user_id": "user-a",
        "created_at": "2026-12-13T10:00:00+00:00",
        "status": "completed",
        "cap_usdc": 0.05,
        "spend_total_usdc": 0.0,
        "commits": [dict(_TRACEMIRROR_COMMIT_PAYLOAD)],
        "blocked": [dict(_TRACEMIRROR_BLOCKED)],
    }
    trace.update(overrides)
    return trace


def _tracemirror_item(task_id, **overrides):
    item = {
        "pk": f"TASK#{task_id}",
        "sk": "TRACE",
        "task_id": task_id,
        "user_id": "user-a",
        "created_at": "2026-12-13T10:00:00+00:00",
        "status": "completed",
        "cap_usdc": Decimal("0.05"),
        "spend_total_usdc": Decimal("0.02"),
        "commits": [dict(_TRACEMIRROR_COMMIT_PAYLOAD)],
        "blocked": [
            {
                "blocked": "budget",
                "tool": "shipping_quotes",
                "required": Decimal("0.02"),
                "remaining": Decimal(0),
            }
        ],
    }
    item.update(overrides)
    return item


class _TraceMirrorTable:
    """Scripted scan pages; records put_item/scan calls."""

    def __init__(self, pages=None):
        self.put_calls = []
        self.scan_calls = []
        self.pages = list(pages or [])

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}

    def scan(self, **kwargs):
        self.scan_calls.append(kwargs)
        if self.pages:
            return self.pages.pop(0)
        return {"Items": []}


class _TraceMirrorLedgerTable(_LedgerCompFake):
    """Ledger fake plus trace put/scan surface on the same object."""

    def __init__(self):
        super().__init__()
        self.put_calls = []
        self.scan_calls = []

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}

    def scan(self, **kwargs):
        self.scan_calls.append(kwargs)
        return {"Items": []}


class _TraceMirrorExplodingListStore:
    def __init__(self):
        self.list_calls = 0

    def record(self, trace):
        pass

    def list_traces(self, *, user_id, limit, session_id=None):
        self.list_calls += 1
        raise RuntimeError("mirror-trace-list-boom-secret")


class _TraceMirrorSettlingRunner:
    """Reserves then settles one 0.02 shipping call (spend = cap - rest)."""

    def __init__(self):
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        core = BudgetGuardCore(request.ledger)
        reserved = core.reserve_for("shipping_quotes", request.task_id, "tu-ship")
        assert reserved.get("reserved") is True
        core.settle_for(
            "shipping_quotes", request.task_id, "tu-ship", success=True
        )
        return TurnOutcome(
            text="ok",
            commits=[CHAT_MIRROR_COMMIT],
            blocked=[dict(CHAT_MIRROR_BLOCKED)],
        )


def test_tracemirror_fingerprint_exact_twelve_hex():
    for value in ("admin-sub", "user-a", "", "x" * 100):
        expected = hashlib.sha256(value.encode()).hexdigest()[:12]
        assert _tracemirror_fingerprint(value) == expected
        assert len(_tracemirror_fingerprint(value)) == 12


def test_tracemirror_log_trace_access_exact_lines(caplog):
    with caplog.at_level(
        _tracemirror_logging.INFO, logger="buyer_api.traces"
    ):
        _tracemirror_log_access("admin-sub", "user-a", "ok", 3)
        _tracemirror_log_access("admin-sub", None, "forbidden", 0)
        _tracemirror_log_access("user-b", "user-c", "failed", 0)
        _tracemirror_log_access("user-b", "  ", "invalid", 0)
    records = [r for r in caplog.records if r.name == "buyer_api.traces"]
    assert [r.getMessage() for r in records] == [
        (
            f"trace access actor={_tracemirror_fp('admin-sub')} "
            f"filter={_tracemirror_fp('user-a')} outcome=ok count=3"
        ),
        (
            f"trace access actor={_tracemirror_fp('admin-sub')} "
            "filter=none outcome=forbidden count=0"
        ),
        (
            f"trace access actor={_tracemirror_fp('user-b')} "
            f"filter={_tracemirror_fp('user-c')} outcome=failed count=0"
        ),
        (
            f"trace access actor={_tracemirror_fp('user-b')} "
            f"filter={_tracemirror_fp('  ')} outcome=invalid count=0"
        ),
    ]
    assert all(r.levelno == _tracemirror_logging.INFO for r in records)


def test_tracemirror_log_trace_record_failure_exact_line(caplog):
    with caplog.at_level(
        _tracemirror_logging.WARNING, logger="buyer_api.traces"
    ):
        _tracemirror_log_failure()
    records = [r for r in caplog.records if r.name == "buyer_api.traces"]
    assert [r.getMessage() for r in records] == ["trace record failed"]
    assert records[0].levelno == _tracemirror_logging.WARNING


def test_tracemirror_sort_newest_first_desc_tiebreak_and_defaults():
    newest = {"task_id": "task-c", "created_at": "2026-12-13T12:00:00+00:00"}
    tie_b = {"task_id": "task-b", "created_at": "2026-12-13T11:00:00+00:00"}
    tie_a = {"task_id": "task-a", "created_at": "2026-12-13T11:00:00+00:00"}
    zero = {"task_id": "0-task", "created_at": "2026-12-13T11:00:00+00:00"}
    missing_task = {"created_at": "2026-12-13T11:00:00+00:00"}
    missing_created = {"task_id": "task-z"}
    shuffled = [missing_created, tie_a, missing_task, newest, zero, tie_b]
    assert _tracemirror_sort(shuffled) == [
        newest,
        tie_b,
        tie_a,
        zero,
        missing_task,
        missing_created,
    ]
    assert _tracemirror_sort([]) == []


def test_tracemirror_to_dynamo_numbers_exact_conversions():
    assert _tracemirror_to_numbers(True) is True
    assert _tracemirror_to_numbers(False) is False
    one = _tracemirror_to_numbers(1)
    assert one == Decimal(1) and isinstance(one, Decimal)
    assert _tracemirror_to_numbers(0.05) == Decimal("0.05")
    assert _tracemirror_to_numbers(Decimal("1.5")) == Decimal("1.5")
    assert _tracemirror_to_numbers("text") == "text"
    assert _tracemirror_to_numbers(None) is None
    assert _tracemirror_to_numbers(
        {"a": [1, True, {"b": 0.5}], "c": "s"}
    ) == {"a": [Decimal(1), True, {"b": Decimal("0.5")}], "c": "s"}


def test_tracemirror_from_dynamo_numbers_float_readback():
    got = _tracemirror_from_numbers(Decimal("0.05"))
    assert got == 0.05 and type(got) is float
    assert _tracemirror_from_numbers(
        {"a": Decimal(1), "b": [Decimal(2), "s", True, 7]}
    ) == {"a": 1.0, "b": [2.0, "s", True, 7]}
    assert type(_tracemirror_from_numbers(7)) is int
    assert _tracemirror_from_numbers("x") == "x"
    assert _tracemirror_from_numbers(None) is None


def test_tracemirror_scan_page_items_dict_and_non_dict():
    items = [{"sk": "TRACE"}]
    assert _tracemirror_scan_items({"Items": items}) is items
    assert _tracemirror_scan_items({}) == []
    assert _tracemirror_scan_items({"Items": []}) == []
    assert _tracemirror_scan_items(None) == []
    assert _tracemirror_scan_items(items) == []
    assert _tracemirror_scan_items("Items") == []
    assert _tracemirror_scan_items(0) == []


def test_tracemirror_trace_from_item_filters_and_fields():
    item = _tracemirror_item("task-1", extra_attr="must-be-stripped")
    got = _tracemirror_trace_from_item(item, None)
    assert got == {
        "task_id": "task-1",
        "user_id": "user-a",
        "created_at": "2026-12-13T10:00:00+00:00",
        "status": "completed",
        "cap_usdc": 0.05,
        "spend_total_usdc": 0.02,
        "commits": [_TRACEMIRROR_COMMIT_PAYLOAD],
        "blocked": [
            {
                "blocked": "budget",
                "tool": "shipping_quotes",
                "required": 0.02,
                "remaining": 0.0,
            }
        ],
    }
    assert type(got["cap_usdc"]) is float
    assert type(got["blocked"][0]["required"]) is float
    assert _tracemirror_trace_from_item({**item, "sk": "LEDGER"}, None) is None
    no_sk = {k: v for k, v in item.items() if k != "sk"}
    assert _tracemirror_trace_from_item(no_sk, None) is None
    assert _tracemirror_trace_from_item(item, "user-b") is None
    assert _tracemirror_trace_from_item(item, "user-a") == got
    sparse = {"sk": "TRACE", "task_id": "task-9"}
    assert _tracemirror_trace_from_item(sparse, None) == {"task_id": "task-9"}


def test_tracemirror_dynamo_record_exact_put_item():
    table = _TraceMirrorTable()
    store = _TraceMirrorDynamoStore(table)
    store.record(_tracemirror_trace("task-1", spend_total_usdc=0.02))
    assert table.put_calls == [
        {
            "Item": {
                "pk": "TASK#task-1",
                "sk": "TRACE",
                "task_id": "task-1",
                "user_id": "user-a",
                "created_at": "2026-12-13T10:00:00+00:00",
                "status": "completed",
                "cap_usdc": Decimal("0.05"),
                "spend_total_usdc": Decimal("0.02"),
                "commits": [_TRACEMIRROR_COMMIT_PAYLOAD],
                "blocked": [
                    {
                        "blocked": "budget",
                        "tool": "shipping_quotes",
                        "required": Decimal("0.02"),
                        "remaining": Decimal("0.0"),
                    }
                ],
            }
        }
    ]


def test_tracemirror_dynamo_record_field_selection_and_bool():
    table = _TraceMirrorTable()
    store = _TraceMirrorDynamoStore(table)
    store.record(
        {
            "task_id": "task-2",
            "status": "ok",
            "surprise": 5,
            "blocked": [{"flag": True, "off": False, "n": 1}],
        }
    )
    item = table.put_calls[0]["Item"]
    assert item == {
        "pk": "TASK#task-2",
        "sk": "TRACE",
        "task_id": "task-2",
        "status": "ok",
        "blocked": [{"flag": True, "off": False, "n": Decimal(1)}],
    }
    assert item["blocked"][0]["flag"] is True
    assert item["blocked"][0]["off"] is False
    assert isinstance(item["blocked"][0]["n"], Decimal)


def test_tracemirror_dynamo_list_pagination_filter_sort_float_readback():
    page1 = {
        "Items": [
            _tracemirror_item(
                "task-old", created_at="2026-12-13T09:00:00+00:00"
            ),
            {"pk": "TASK#task-ledger", "sk": "LEDGER", "cap_usdc": Decimal(1)},
            _tracemirror_item(
                "task-other-user",
                user_id="user-b",
                created_at="2026-12-13T13:00:00+00:00",
            ),
        ],
        "LastEvaluatedKey": {"pk": "TASK#task-old", "sk": "TRACE"},
    }
    page2 = {
        "Items": [
            _tracemirror_item(
                "task-new",
                created_at="2026-12-13T11:00:00+00:00",
                extra_attr="must-be-stripped",
            )
        ]
    }
    table = _TraceMirrorTable(pages=[page1, page2])
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id="user-a", limit=10
    )
    assert [t["task_id"] for t in traces] == ["task-new", "task-old"]
    assert table.scan_calls[0] == {}
    assert table.scan_calls[1] == {
        "ExclusiveStartKey": {"pk": "TASK#task-old", "sk": "TRACE"}
    }
    newest = traces[0]
    assert set(newest) == {
        "task_id",
        "user_id",
        "created_at",
        "status",
        "cap_usdc",
        "spend_total_usdc",
        "commits",
        "blocked",
    }
    assert newest["cap_usdc"] == 0.05 and type(newest["cap_usdc"]) is float
    assert newest["blocked"][0]["required"] == 0.02
    assert type(newest["blocked"][0]["required"]) is float
    assert newest["blocked"][0]["remaining"] == 0.0


def test_tracemirror_dynamo_list_truncates_to_limit_after_sort():
    table = _TraceMirrorTable(
        pages=[
            {
                "Items": [
                    _tracemirror_item(
                        "task-1", created_at="2026-12-13T09:00:00+00:00"
                    ),
                    _tracemirror_item(
                        "task-2", created_at="2026-12-13T11:00:00+00:00"
                    ),
                    _tracemirror_item(
                        "task-3", created_at="2026-12-13T10:00:00+00:00"
                    ),
                ]
            }
        ]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=2
    )
    assert [t["task_id"] for t in traces] == ["task-2", "task-3"]


def test_tracemirror_dynamo_list_non_dict_and_itemless_responses_stop():
    for payload in (None, [{"sk": "TRACE"}], "junk", 0, {}):
        table = _TraceMirrorTable(pages=[payload])
        traces = _TraceMirrorDynamoStore(table).list_traces(
            user_id=None, limit=10
        )
        assert traces == []
        assert len(table.scan_calls) == 1
    # A falsy LastEvaluatedKey stops pagination after the first page.
    table = _TraceMirrorTable(
        pages=[
            {
                "Items": [_tracemirror_item("task-1")],
                "LastEvaluatedKey": {},
            },
            {"Items": [_tracemirror_item("task-2")]},
        ]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=10
    )
    assert [t["task_id"] for t in traces] == ["task-1"]
    assert len(table.scan_calls) == 1


def test_tracemirror_dynamo_budget_mid_page_stop(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 3)
    items = [
        _tracemirror_item(
            f"task-{i}", created_at=f"2026-12-13T1{i}:00:00+00:00"
        )
        for i in range(5)
    ]
    table = _TraceMirrorTable(
        pages=[
            {
                "Items": items,
                "LastEvaluatedKey": {"pk": "TASK#task-0", "sk": "TRACE"},
            },
            {"Items": [_tracemirror_item("task-later")]},
        ]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=10
    )
    assert len(table.scan_calls) == 1
    assert {t["task_id"] for t in traces} == {"task-0", "task-1", "task-2"}


def test_tracemirror_dynamo_budget_counts_non_trace_items(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 3)
    table = _TraceMirrorTable(
        pages=[
            {
                "Items": [
                    {"pk": "TASK#ledger", "sk": "LEDGER"},
                    _tracemirror_item("task-1"),
                    _tracemirror_item("task-2"),
                    _tracemirror_item("task-3"),
                ]
            }
        ]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=10
    )
    assert {t["task_id"] for t in traces} == {"task-1", "task-2"}


def test_tracemirror_dynamo_budget_spans_pages(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 4)
    lek = {"pk": "TASK#task-1", "sk": "TRACE"}
    table = _TraceMirrorTable(
        pages=[
            {
                "Items": [
                    _tracemirror_item("task-1"),
                    _tracemirror_item("task-2"),
                ],
                "LastEvaluatedKey": lek,
            },
            {
                "Items": [
                    _tracemirror_item("task-3"),
                    _tracemirror_item("task-4"),
                    _tracemirror_item("task-5"),
                ],
                "LastEvaluatedKey": lek,
            },
            {"Items": [_tracemirror_item("task-6")]},
        ]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=10
    )
    assert len(table.scan_calls) == 2
    assert {t["task_id"] for t in traces} == {
        "task-1",
        "task-2",
        "task-3",
        "task-4",
    }


def test_tracemirror_dynamo_budget_constant_is_10000():
    assert _TRACEMIRROR_MAX_SCAN_ITEMS == 10_000


def test_tracemirror_dynamo_list_missing_fields_sort_defaults():
    when = "2026-12-13T10:00:00+00:00"
    with_task = _tracemirror_item("0-task", created_at=when)
    without_task = {
        k: v for k, v in _tracemirror_item("task-x").items() if k != "task_id"
    }
    without_task["created_at"] = when
    without_created = {
        k: v
        for k, v in _tracemirror_item("task-c").items()
        if k != "created_at"
    }
    table = _TraceMirrorTable(
        pages=[{"Items": [without_created, without_task, with_task]}]
    )
    traces = _TraceMirrorDynamoStore(table).list_traces(
        user_id=None, limit=10
    )
    assert [t.get("task_id") for t in traces] == ["0-task", None, "task-c"]


def test_tracemirror_inmemory_ordering_filter_truncate_copy_isolation():
    store = _TraceMirrorMemoryStore()
    store.record(
        _tracemirror_trace("task-b", created_at="2026-12-13T10:00:00+00:00")
    )
    store.record(
        _tracemirror_trace("task-a", created_at="2026-12-13T10:00:00+00:00")
    )
    store.record(
        _tracemirror_trace(
            "task-c",
            user_id="user-b",
            created_at="2026-12-13T12:00:00+00:00",
        )
    )
    store.record(
        _tracemirror_trace("task-d", created_at="2026-12-13T11:00:00+00:00")
    )
    all_traces = store.list_traces(user_id=None, limit=10)
    assert [t["task_id"] for t in all_traces] == [
        "task-c",
        "task-d",
        "task-b",
        "task-a",
    ]
    filtered = store.list_traces(user_id="user-a", limit=10)
    assert [t["task_id"] for t in filtered] == ["task-d", "task-b", "task-a"]
    assert store.list_traces(user_id="user-a2", limit=10) == []
    assert store.list_traces(user_id="user-", limit=10) == []
    truncated = store.list_traces(user_id=None, limit=2)
    assert [t["task_id"] for t in truncated] == ["task-c", "task-d"]
    assert store.list_traces(user_id="nobody", limit=10) == []
    # Overwrite on the same task_id replaces the stored record.
    store.record(_tracemirror_trace("task-a", status="clarification"))
    traces = store.list_traces(user_id="user-a", limit=10)
    assert [t["task_id"] for t in traces].count("task-a") == 1
    assert next(t for t in traces if t["task_id"] == "task-a")[
        "status"
    ] == "clarification"
    # Deep-copy isolation on record: later mutation of the caller's dict
    # (top level and nested) never leaks into the store.
    original = _tracemirror_trace("task-copy", user_id="copy-user")
    store.record(original)
    original["status"] = "mutated-after-record"
    original["commits"].append({"store": "evil"})
    listed = store.list_traces(user_id="copy-user", limit=10)
    assert len(listed) == 1
    assert listed[0]["status"] == "completed"
    assert listed[0]["commits"] == [_TRACEMIRROR_COMMIT_PAYLOAD]
    # Deep-copy isolation on list: mutating a returned trace never leaks.
    listed[0]["status"] = "mutated-after-list"
    listed[0]["commits"].append({"store": "evil-2"})
    relisted = store.list_traces(user_id="copy-user", limit=10)
    assert relisted[0]["status"] == "completed"
    assert relisted[0]["commits"] == [_TRACEMIRROR_COMMIT_PAYLOAD]


def test_tracemirror_chat_recorded_trace_spend_and_no_text():
    stack = chatmirror_stack(runner=_TraceMirrorSettlingRunner())
    response = stack.client.post(
        "/chat",
        json={"message": "secret user message"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 200, response.text
    assert stack.trace_store.record_calls == 1
    trace = stack.trace_store.recorded[0]
    assert set(trace) == {
        "task_id",
        "user_id",
        "session_id",
        "created_at",
        "status",
        "cap_usdc",
        "spend_total_usdc",
        "commits",
        "blocked",
        "tool_calls",
    }
    assert trace["tool_calls"] == []
    assert trace["task_id"] == response.json()["task_id"]
    assert trace["user_id"] == "user-a"
    assert trace["session_id"] == response.json()["session_id"]
    assert trace["status"] == "completed"
    assert trace["cap_usdc"] == 0.05
    assert trace["spend_total_usdc"] == pytest.approx(0.02)
    assert trace["commits"] == [_TRACEMIRROR_COMMIT_PAYLOAD]
    assert trace["blocked"] == [CHAT_MIRROR_BLOCKED]
    assert "message" not in trace and "text" not in trace
    assert "secret user message" not in repr(trace)
    assert trace["created_at"]


def test_tracemirror_chat_exploding_record_exact_warning(caplog):
    stack = chatmirror_stack(
        trace_store=ChatMirrorExplodingRecordStore()
    )
    with caplog.at_level(
        _tracemirror_logging.WARNING, logger="buyer_api.traces"
    ):
        response = stack.client.post(
            "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
        )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"]["text"] == "ok"
    records = [r for r in caplog.records if r.name == "buyer_api.traces"]
    assert [r.getMessage() for r in records] == ["trace record failed"]
    assert "mirror-record-boom-secret" not in caplog.text
    assert "user-a" not in caplog.text


def test_tracemirror_endpoint_limit_bounds_blank_and_ordering():
    stack = chatmirror_stack()
    for task_id in ("task-1", "task-2", "task-3"):
        stack.trace_store.record(_tracemirror_trace(task_id))
    one = stack.client.get(
        "/admin/traces", params={"limit": 1}, headers=CHAT_MIRROR_AUTH_ADMIN
    )
    assert one.status_code == 200, one.text
    assert one.json()["count"] == 1 and one.json()["limit"] == 1
    hundred = stack.client.get(
        "/admin/traces",
        params={"limit": 100},
        headers=CHAT_MIRROR_AUTH_ADMIN,
    )
    assert hundred.status_code == 200, hundred.text
    assert hundred.json()["count"] == 3 and hundred.json()["limit"] == 100
    reads_before = stack.trace_store.list_calls
    for bad in ("0", "101", "abc"):
        rejected = stack.client.get(
            "/admin/traces",
            params={"limit": bad},
            headers=CHAT_MIRROR_AUTH_ADMIN,
        )
        assert rejected.status_code == 422, bad
    for blank in ("", "   ", "\t"):
        rejected = stack.client.get(
            "/admin/traces",
            params={"user_id": blank},
            headers=CHAT_MIRROR_AUTH_ADMIN,
        )
        assert rejected.status_code == 422, repr(blank)
    # The handler-side 403 still precedes the blank-user_id 422.
    forbidden = stack.client.get(
        "/admin/traces",
        params={"user_id": "  "},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert forbidden.status_code == 403
    assert stack.trace_store.list_calls == reads_before


def test_tracemirror_endpoint_exploding_list_500_exact_audit(caplog):
    stack = chatmirror_stack(trace_store=_TraceMirrorExplodingListStore())
    with caplog.at_level(
        _tracemirror_logging.INFO, logger="buyer_api.traces"
    ):
        response = stack.client.get(
            "/admin/traces", headers=CHAT_MIRROR_AUTH_ADMIN
        )
    assert response.status_code == 500
    assert response.json() == {"detail": "Trace service unavailable"}
    assert "mirror-trace-list-boom-secret" not in response.text
    records = [r for r in caplog.records if r.name == "buyer_api.traces"]
    assert [r.getMessage() for r in records] == [
        (f"trace access actor={_tracemirror_fp('admin-sub')} "
        "filter=none outcome=failed count=0")
    ]
    assert "admin-sub" not in caplog.text


def test_tracemirror_endpoint_audit_exact_lines(caplog):
    stack = chatmirror_stack()
    stack.trace_store.record(_tracemirror_trace("task-1"))
    with caplog.at_level(
        _tracemirror_logging.INFO, logger="buyer_api.traces"
    ):
        forbidden = stack.client.get(
            "/admin/traces", headers=CHAT_MIRROR_AUTH_A
        )
        invalid = stack.client.get(
            "/admin/traces",
            params={"user_id": "  "},
            headers=CHAT_MIRROR_AUTH_ADMIN,
        )
        ok = stack.client.get(
            "/admin/traces",
            params={"user_id": "user-a"},
            headers=CHAT_MIRROR_AUTH_ADMIN,
        )
    assert forbidden.status_code == 403
    assert invalid.status_code == 422
    assert ok.status_code == 200, ok.text
    records = [r for r in caplog.records if r.name == "buyer_api.traces"]
    assert [r.getMessage() for r in records] == [
        (f"trace access actor={_tracemirror_fp('user-a')} "
        "filter=none outcome=forbidden count=0"),
        (f"trace access actor={_tracemirror_fp('admin-sub')} "
        f"filter={_tracemirror_fp('  ')} outcome=invalid count=0"),
        (f"trace access actor={_tracemirror_fp('admin-sub')} "
        f"filter={_tracemirror_fp('user-a')} outcome=ok count=1"),
    ]
    assert "admin-sub" not in caplog.text
    assert "user-a" not in caplog.text.replace(
        _tracemirror_fp("user-a"), ""
    )


def test_tracemirror_resolve_ledger_dynamo_client_passthrough():
    fake = _LedgerCompFake()
    resolved = _ledger_comp_resolve(
        dynamo_client=fake, environ={"LEDGER_BACKEND": "dynamo"}
    )
    assert isinstance(resolved, _LedgerCompDynamoLedger)
    assert resolved._table is fake


def test_tracemirror_ledger_backend_resolution_and_errors():
    env = {"LEDGER_BACKEND": "dynamo"}
    got_env, backend = _tracemirror_ledger_backend(env)
    assert got_env is env
    assert backend == "dynamo"
    assert _tracemirror_ledger_backend({})[1] == "memory"
    assert _tracemirror_ledger_backend({"LEDGER_BACKEND": ""})[1] == "memory"
    assert _tracemirror_ledger_backend({"LEDGER_BACKEND": "memory"})[1] == (
        "memory"
    )
    with pytest.raises(ValueError) as excinfo:
        _tracemirror_ledger_backend({"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )


def test_tracemirror_resolve_ledger_and_table_shapes():
    stub = ChatMirrorLedger()
    resolved, table = _tracemirror_resolve_ledger_and_table(stub)
    assert resolved is stub and table is None
    resolved, table = _tracemirror_resolve_ledger_and_table(
        environ={"LEDGER_BACKEND": "memory"}
    )
    assert isinstance(resolved, _LedgerCompInMemoryLedger)
    assert table is None
    fake = _LedgerCompFake()
    resolved, table = _tracemirror_resolve_ledger_and_table(
        dynamo_client=fake, environ={"LEDGER_BACKEND": "dynamo"}
    )
    assert isinstance(resolved, _LedgerCompDynamoLedger)
    assert table is fake and resolved._table is fake


def test_tracemirror_resolve_trace_store_precedence(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    sentinel = object()
    assert (
        _tracemirror_resolve_trace_store(
            sentinel, environ={"LEDGER_BACKEND": "dynamo"}
        )
        is sentinel
    )
    # An injected ledger keeps traces in-memory even under a dynamo env.
    memory_store = _tracemirror_resolve_trace_store(
        ledger=object(),
        environ={"LEDGER_BACKEND": "dynamo"},
        dynamo_client=_TraceMirrorTable(),
    )
    assert isinstance(memory_store, _TraceMirrorMemoryStore)
    # The passed environ is honoured (os.environ stays unset here).
    table = _TraceMirrorTable()
    dynamo_store = _tracemirror_resolve_trace_store(
        environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(dynamo_store, _TraceMirrorDynamoStore)
    assert dynamo_store._table is table
    with pytest.raises(ValueError) as excinfo:
        _tracemirror_resolve_trace_store(
            environ={"LEDGER_BACKEND": "postgres"}
        )
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    # The memory backend precedes the shared-table branch.
    assert isinstance(
        _tracemirror_resolve_trace_store(
            environ={"LEDGER_BACKEND": "memory"}, table=table
        ),
        _TraceMirrorMemoryStore,
    )
    # A given table wins over the dynamo client factory branch.
    other = _TraceMirrorTable()
    shared = _tracemirror_resolve_trace_store(
        environ={"LEDGER_BACKEND": "dynamo"},
        table=table,
        dynamo_client=other,
    )
    assert shared._table is table
    # Without a table, the injected dynamo client becomes the store table.
    fallback = _tracemirror_resolve_trace_store(
        environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=other
    )
    assert isinstance(fallback, _TraceMirrorDynamoStore)
    assert fallback._table is other
    # Defaults: no injection and no env means in-memory.
    assert isinstance(
        _tracemirror_resolve_trace_store(), _TraceMirrorMemoryStore
    )


def test_tracemirror_create_app_injected_ledger_keeps_traces_in_memory(
    monkeypatch,
):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    table = _TraceMirrorTable()
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        ledger=ChatMirrorLedger(),
        dynamo_client=table,
        turn_runner=ChatMirrorRunner(),
    )
    client = TestClient(app, raise_server_exceptions=False)
    posted = client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert posted.status_code == 200, posted.text
    # Traces stay in-memory: nothing is written to the dynamo table.
    assert table.put_calls == []
    listed = client.get(
        "/admin/traces", headers=CHAT_MIRROR_AUTH_ADMIN
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["count"] == 1
    assert listed.json()["traces"][0]["task_id"] == posted.json()["task_id"]


def test_tracemirror_create_app_dynamo_single_table_factory_call(
    monkeypatch,
):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    table = _TraceMirrorLedgerTable()
    calls = []

    def counting_table(env, dynamo_client):
        get = getattr(env, "get", None)
        calls.append(get("LEDGER_BACKEND") if get is not None else None)
        return table

    monkeypatch.setattr(
        _tracemirror_main, "_task_ledger_table", counting_table
    )
    # Plan 62 §6.3 named injection (assertions unchanged): the
    # single-factory-call pin covers the ledger/trace Table only.
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        turn_runner=ChatMirrorRunner(),
        settings_store=InMemorySettingsStore(),
        session_store=InMemorySessionStore(),
    )
    client = TestClient(app, raise_server_exceptions=False)
    posted = client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert posted.status_code == 200, posted.text
    # The ledger's already-resolved Table is reused for traces: exactly
    # one factory call at build time (Plan 59 single-factory invariant).
    assert calls == ["dynamo"]
    assert [call["Item"]["sk"] for call in table.put_calls] == ["TRACE"]
    assert table.put_calls[0]["Item"]["pk"].startswith("TASK#")


# ---------------------------------------------------------------------------
# Timeout mirror (TMO-01..14): transport translation/forwarding, executor
# timeout dicts, warm_seller shape/swallow, runner warm-once wiring.
# Local timeout-accepting fakes (the file's FakeHttpClient/StubTransport
# predate the timeout kwarg); helpers reused: FakeHttpResponse,
# _executor_with, correct_402_body, shipping_input, StrandsMirrorAgent,
# _strandsmirror_request.
# ---------------------------------------------------------------------------
import httpx as _timeoutmirror_httpx


class TimeoutMirrorHttpClient:
    """httpx.Client double recording kwargs; optional scripted error."""

    def __init__(self, error=None):
        self._error = error
        self.kwargs_calls: list = []

    def request(self, method, path, params=None, json=None, headers=None, **kw):
        self.kwargs_calls.append(kw)
        if self._error is not None:
            raise self._error
        return FakeHttpResponse(200, {"ok": True}, {})


class TimeoutMirrorTransport:
    """SellerTransport double: queued outcomes, records full call tuples."""

    def __init__(self, script, events=None):
        self._script = list(script)
        self.calls: list = []
        self._events = events

    def request(
        self, method, path, params=None, json_body=None, headers=None, timeout=None
    ):
        self.calls.append((method, path, params, json_body, headers, timeout))
        if self._events is not None:
            self._events.append("warm")
        outcome = self._script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class TimeoutMirrorAgentFactory:
    """agent_factory double appending an event before returning the agent."""

    def __init__(self, events):
        self._events = events
        self.agent = StrandsMirrorAgent()
        self.calls: list = []

    def __call__(self, **kwargs):
        self._events.append("agent_factory")
        self.calls.append(kwargs)
        return self.agent


def test_timeoutmirror_transport_timeout_kwarg_omitted_then_forwarded():
    client = TimeoutMirrorHttpClient()
    transport = HttpxSellerTransport("http://seller.example", client=client)
    transport.request("GET", "/x")
    transport.request("GET", "/offers", timeout=2.0)
    assert client.kwargs_calls == [{}, {"timeout": 2.0}]


def _timeoutmirror_request():
    return _timeoutmirror_httpx.Request("GET", "http://seller.example/offers")


@pytest.mark.parametrize(
    "error",
    [
        _timeoutmirror_httpx.ConnectTimeout("c", request=_timeoutmirror_request()),
        _timeoutmirror_httpx.ReadTimeout("r", request=_timeoutmirror_request()),
        _timeoutmirror_httpx.WriteTimeout("w", request=_timeoutmirror_request()),
        _timeoutmirror_httpx.PoolTimeout("p", request=_timeoutmirror_request()),
    ],
)
def test_timeoutmirror_each_httpx_timeout_becomes_seller_timeout(error):
    client = TimeoutMirrorHttpClient(error=error)
    transport = HttpxSellerTransport("http://seller.example", client=client)
    with pytest.raises(SellerTimeoutError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value.__cause__ is error
    assert str(excinfo.value) == str(error)


def test_timeoutmirror_bare_read_timeout_translates_without_request_attr():
    # Bare ReadTimeout raises RuntimeError on `.request` access; the
    # translation must rely on str(exc) only.
    error = _timeoutmirror_httpx.ReadTimeout("slow")
    client = TimeoutMirrorHttpClient(error=error)
    transport = HttpxSellerTransport("http://seller.example", client=client)
    with pytest.raises(SellerTimeoutError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value.__cause__ is error
    assert str(excinfo.value) == "slow"


def test_timeoutmirror_connect_error_propagates_unchanged():
    error = _timeoutmirror_httpx.ConnectError(
        "refused", request=_timeoutmirror_request()
    )
    client = TimeoutMirrorHttpClient(error=error)
    transport = HttpxSellerTransport("http://seller.example", client=client)
    with pytest.raises(_timeoutmirror_httpx.ConnectError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value is error


def test_timeoutmirror_executor_unsigned_timeout_exact_dict_and_release():
    stub = TimeoutMirrorTransport([SellerTimeoutError("slow")])
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-tmu", shipping_input())
    assert result == {"blocked": "timeout", "tool": "shipping_quotes"}
    assert set(result) == {"blocked", "tool"}
    assert stack.kms.calls == 0 and stack.recorder.count == 0
    assert [(c[0], c[1], c[5]) for c in stub.calls] == [
        ("POST", "/entregas/cotacoes", None)
    ]
    assert stack.ledger.settle_calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_timeoutmirror_executor_retry_timeout_exact_dict_after_one_sign():
    stub = TimeoutMirrorTransport(
        [TransportResponse(402, correct_402_body(), {}), SellerTimeoutError("slow")]
    )
    stack = _executor_with(stub)
    result = stack.tools.shipping_quotes(TASK_ID, "tu-tmr", shipping_input())
    assert result == {"blocked": "timeout", "tool": "shipping_quotes"}
    assert set(result) == {"blocked", "tool"}
    assert stack.kms.calls == 1 and stack.recorder.count == 0
    assert len(stub.calls) == 2
    assert [call[1] for call in stub.calls] == [
        "/entregas/cotacoes",
        "/entregas/cotacoes",
    ]
    assert "/offers" not in [call[1] for call in stub.calls]
    assert stack.ledger.settle_calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_timeoutmirror_warm_seller_shape_and_no_spend():
    stub = TimeoutMirrorTransport([TransportResponse(200, {"routes": []}, {})])
    stack = _executor_with(stub)
    assert stack.executor.warm_seller() is None
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert stack.ledger.reserve_calls == 0 and stack.ledger.settle_calls == 0
    assert stack.kms.calls == 0 and stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


@pytest.mark.parametrize(
    "outcome", [SellerTimeoutError("slow"), RuntimeError("boom")]
)
def test_timeoutmirror_warm_seller_swallows_transport_failures(outcome):
    stub = TimeoutMirrorTransport([outcome])
    stack = _executor_with(stub)
    assert stack.executor.warm_seller() is None
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert stack.ledger.reserve_calls == 0 and stack.ledger.settle_calls == 0


def _timeoutmirror_paid_tools(stack):
    return [
        stack.tools.aggregator_coupons,
        stack.tools.store_applicable_coupons,
        stack.tools.shipping_quotes,
    ]


def test_timeoutmirror_runner_warms_once_before_agent_factory():
    events: list = []
    stub = TimeoutMirrorTransport(
        [TransportResponse(200, {}, {})], events=events
    )
    stack = _executor_with(stub)
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: _timeoutmirror_paid_tools(stack),
        agent_factory=factory,
    )
    outcome = runner.run(_strandsmirror_request())
    assert events == ["warm", "agent_factory"]
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert outcome.status == "completed"
    assert outcome.text == "assistant reply"
    assert outcome.blocked == []
    assert len(factory.agent.calls) == 1


def test_timeoutmirror_runner_swallows_exploding_transport_warmup():
    events: list = []
    stub = TimeoutMirrorTransport([RuntimeError("boom")], events=events)
    stack = _executor_with(stub)
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: _timeoutmirror_paid_tools(stack),
        agent_factory=factory,
    )
    outcome = runner.run(_strandsmirror_request())
    assert events == ["warm", "agent_factory"]
    assert outcome.status == "completed" and outcome.blocked == []
    assert len(factory.agent.calls) == 1


def test_timeoutmirror_runner_swallows_raising_warm_seller():
    events: list = []
    stub = TimeoutMirrorTransport([])
    stack = _executor_with(stub)
    tools = PaidTools(stack.executor)
    warm_calls = []

    def exploding_warm():
        warm_calls.append(1)
        events.append("warm")
        raise RuntimeError("warm boom")

    tools.executor = SimpleNamespace(warm_seller=exploding_warm)
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: [tools.aggregator_coupons],
        agent_factory=factory,
    )
    outcome = runner.run(_strandsmirror_request())
    assert warm_calls == [1]
    assert events == ["warm", "agent_factory"]
    assert outcome.status == "completed" and outcome.blocked == []
    assert stub.calls == []


def test_timeoutmirror_runner_no_paid_tools_makes_no_transport_call():
    stub = TimeoutMirrorTransport([])
    _executor_with(stub)
    events: list = []
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: [], agent_factory=factory
    )
    outcome = runner.run(_strandsmirror_request())
    assert stub.calls == []
    assert events == ["agent_factory"]
    assert outcome.status == "completed" and outcome.blocked == []


# Hardening mirror pins (survivor closures): zero-timeout forwarding,
# per-tool timeout dicts, non-timeout propagation, status-ignored warm,
# BaseException scope, two-owner/missing/sentinel/public_only/None runner
# wiring. Apps-side originals: tests/test_paid_timeout.py hardening pins.
def test_timeoutmirror_seller_timeout_error_direct_exception_subclass():
    assert SellerTimeoutError.__bases__ == (Exception,)


def test_timeoutmirror_transport_zero_timeout_forwarded():
    client = TimeoutMirrorHttpClient()
    transport = HttpxSellerTransport("http://seller.example", client=client)
    transport.request(
        "POST", "/x", {"a": 1}, {"b": 2}, {"X": "y"}, timeout=0.0
    )
    assert client.kwargs_calls == [{"timeout": 0.0}]


def test_timeoutmirror_executor_unsigned_timeout_uses_actual_tool_name():
    stub = TimeoutMirrorTransport([SellerTimeoutError("slow")])
    stack = _executor_with(stub)
    result = stack.tools.aggregator_coupons(
        TASK_ID, "tu-tma", AggregatorCouponsInput(product_id="fone-xyz")
    )
    assert result == {"blocked": "timeout", "tool": "aggregator_coupons"}
    assert stack.kms.calls == 0 and stack.recorder.count == 0
    assert [(c[1], c[5]) for c in stub.calls] == [("/agregador/cupons", None)]
    assert stack.ledger.settle_calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_timeoutmirror_executor_retry_timeout_uses_actual_tool_name():
    stub = TimeoutMirrorTransport(
        [
            TransportResponse(402, correct_402_body(amount="10000"), {}),
            SellerTimeoutError("slow"),
        ]
    )
    stack = _executor_with(stub)
    result = stack.tools.aggregator_coupons(
        TASK_ID, "tu-tms", AggregatorCouponsInput(product_id="fone-xyz")
    )
    assert result == {"blocked": "timeout", "tool": "aggregator_coupons"}
    assert stack.kms.calls == 1 and stack.recorder.count == 0
    assert [(c[1], c[5]) for c in stub.calls] == [
        ("/agregador/cupons", None),
        ("/agregador/cupons", None),
    ]
    assert stack.ledger.settle_calls == 1
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


@pytest.mark.parametrize(
    "script,kms_calls,call_count",
    [
        ([RuntimeError("unsigned boom")], 0, 1),
        (
            [TransportResponse(402, correct_402_body(), {}), RuntimeError("retry boom")],
            1,
            2,
        ),
    ],
)
def test_timeoutmirror_executor_non_timeout_errors_propagate(
    script, kms_calls, call_count
):
    stub = TimeoutMirrorTransport(script)
    stack = _executor_with(stub)
    with pytest.raises(RuntimeError) as excinfo:
        stack.tools.shipping_quotes(TASK_ID, "tu-tmp", shipping_input())
    assert excinfo.value is script[-1]
    assert stack.kms.calls == kms_calls and stack.recorder.count == 0
    assert len(stub.calls) == call_count
    assert stack.ledger.settle_calls == 0


@pytest.mark.parametrize(
    "outcome",
    [TransportResponse(500, {"detail": "broken"}, {}), TypeError("bad type")],
)
def test_timeoutmirror_warm_seller_ignores_status_and_swallows_typeerror(outcome):
    stub = TimeoutMirrorTransport([outcome])
    stack = _executor_with(stub)
    assert stack.executor.warm_seller() is None
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert stack.ledger.reserve_calls == 0 and stack.ledger.settle_calls == 0


def test_timeoutmirror_warm_seller_base_exception_propagates():
    stub = TimeoutMirrorTransport([KeyboardInterrupt()])
    stack = _executor_with(stub)
    with pytest.raises(KeyboardInterrupt):
        stack.executor.warm_seller()
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]


def test_timeoutmirror_runner_two_distinct_owners_warm_once_each():
    events: list = []
    stub_a = TimeoutMirrorTransport([TransportResponse(200, {}, {})], events=events)
    stub_b = TimeoutMirrorTransport([TransportResponse(200, {}, {})], events=events)
    stack_a = _executor_with(stub_a)
    stack_b = _executor_with(stub_b)
    tools = [
        stack_a.tools.aggregator_coupons,
        stack_b.tools.shipping_quotes,
        stack_a.tools.store_applicable_coupons,
    ]
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: tools, agent_factory=factory
    )
    outcome = runner.run(_strandsmirror_request())
    assert events == ["warm", "warm", "agent_factory"]
    assert stub_a.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert stub_b.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert outcome.status == "completed" and outcome.blocked == []


def test_timeoutmirror_runner_missing_warm_seller_never_fails_turn():
    stub = TimeoutMirrorTransport([])
    stack = _executor_with(stub)
    tools = PaidTools(stack.executor)
    tools.executor = SimpleNamespace()
    events: list = []
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: [tools.aggregator_coupons],
        agent_factory=factory,
    )
    outcome = runner.run(_strandsmirror_request())
    assert stub.calls == []
    assert events == ["agent_factory"]
    assert outcome.status == "completed" and outcome.blocked == []
    assert len(factory.agent.calls) == 1


def test_timeoutmirror_runner_sentinel_tools_make_no_warm_call():
    stub = TimeoutMirrorTransport([])
    _executor_with(stub)
    events: list = []
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: [object()], agent_factory=factory
    )
    outcome = runner.run(_strandsmirror_request())
    assert stub.calls == []
    assert events == ["agent_factory"]
    assert outcome.status == "completed" and outcome.blocked == []


def test_timeoutmirror_runner_public_only_profile_still_warms():
    events: list = []
    stub = TimeoutMirrorTransport(
        [TransportResponse(200, {}, {})], events=events
    )
    stack = _executor_with(stub)
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        profile="public_only",
        tools_factory=lambda request: _timeoutmirror_paid_tools(stack),
        agent_factory=factory,
    )
    outcome = runner.run(_strandsmirror_request())
    assert events == ["warm", "agent_factory"]
    assert stub.calls == [("GET", "/offers", None, None, None, 2.0)]
    assert factory.calls[0]["profile"] == "public_only"
    assert outcome.status == "completed" and outcome.blocked == []


def test_timeoutmirror_runner_none_tools_inventory_never_warms():
    stub = TimeoutMirrorTransport([])
    _executor_with(stub)
    events: list = []
    factory = TimeoutMirrorAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: None, agent_factory=factory
    )
    outcome = runner.run(_strandsmirror_request())
    assert stub.calls == []
    assert events == ["agent_factory"]
    assert factory.calls[0]["paid_tools"] is None
    assert outcome.status == "completed" and outcome.blocked == []


# ---------------------------------------------------------------------------
# Plan 60 S3 loop-1 mutation killers (raw-args / exact-identity pins)
# ---------------------------------------------------------------------------
class _Loop1RawTransport:
    """Records raw ``*args``/``**kwargs`` (arity-visible, unlike defaults)."""

    def __init__(self, response=None, exc=None):
        self.calls: list = []
        self._response = response
        self._exc = exc

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self._exc is not None:
            raise self._exc
        return self._response


class _Loop1CountingPaidTools(PaidTools):
    """PaidTools counting ``model_tools()`` builds per owner instance."""

    def __init__(self, executor, calls):
        super().__init__(executor)
        self._calls = calls

    def model_tools(self):
        self._calls.append(id(self))
        return super().model_tools()


class _Loop1GuardCore:
    """Guard stub recording exact settle kwargs (identity-checkable)."""

    def __init__(self):
        self.settles: list = []

    def reserve_for(self, tool_name, task_id, tool_use_id):
        return {"price": "0.02"}

    def settle_for(
        self, tool_name, task_id, tool_use_id, success=False, was_cancelled=False
    ):
        self.settles.append(
            {
                "tool_name": tool_name,
                "task_id": task_id,
                "tool_use_id": tool_use_id,
                "success": success,
                "was_cancelled": was_cancelled,
            }
        )


def _loop1_tool_context():
    return SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-loop1"},
    )


def test_loop1_commit_offer_dict_coerced_exact_state():
    state = RecordingState()
    message = commit_offer(
        _tool_context(state=state),
        {"store": "mara_stores", "product_id": "fone-abc", "coupon_code": "DESCONTO20"},
    )
    assert (
        message == "Best offer registered: fone-abc from mara_stores with coupon DESCONTO20"
    )
    assert state.set_calls == [
        ("product_id", "fone-abc"),
        ("locked_store", "mara_stores"),
        ("coupon_code", "DESCONTO20"),
        ("draft_product_id", None),
        ("draft_store", None),
        ("draft_product_name", None),
    ]
    state2 = RecordingState()
    message2 = commit_offer(
        _tool_context(state=state2),
        {"store": "china_store", "product_id": "fone-xyz"},
    )
    assert message2 == "Best offer registered: fone-xyz from china_store"
    assert state2.set_calls == [
        ("product_id", "fone-xyz"),
        ("locked_store", "china_store"),
        ("coupon_code", None),
        ("draft_product_id", None),
        ("draft_store", None),
        ("draft_product_name", None),
    ]


def test_loop1_catalog_product_requests_five_positional_args():
    body = {"product_id": "fone-xyz", "name": "Fone XYZ"}
    raw = _Loop1RawTransport(response=SimpleNamespace(status_code=200, json_body=body))
    tools = PaidTools(SimpleNamespace(transport=raw))
    assert tools.catalog_product("fone-xyz") == body
    assert raw.calls == [(("GET", "/catalog/products/fone-xyz", None, None, None), {})]


def test_loop1_paid_model_tools_wrappers_delegate_to_paid_owner():
    executor = RecordingExecutor()
    paid = PaidTools(executor)
    wrappers = paid.model_tools()
    assert set(wrappers) == {
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
        "product_catalog",
    }
    assert wrappers["product_catalog"].tool_spec["name"] == "product_catalog"
    result = wrappers["shipping_quotes"](
        tool_context=_loop1_tool_context(),
        store="libre_store",
        postal_code="01310-000",
    )
    assert result is executor.sentinel
    assert executor.calls == [
        (
            "shipping_quotes",
            TASK_ID,
            "tu-loop1",
            shipping_request(
                ShippingQuoteInput(
                    store="libre_store", postal_code="01310-000", cart=[]
                )
            ),
        )
    ]


def test_loop1_free_model_tools_context_true_no_tool_context_leak():
    from buyer_api.tools import free_model_tools

    tools = free_model_tools()
    assert [t.tool_spec["name"] for t in tools] == [
        "get_checkout_context",
        "commit_offer",
        "clear_product_lock",
    ]
    for tool in tools:
        assert "tool_context" not in json.dumps(tool.tool_spec)


def test_loop1_model_tools_for_resolved_cache_per_owner():
    from buyer_api.agent import _model_tools_for_resolved

    calls: list = []
    executor_a = RecordingExecutor()
    executor_b = RecordingExecutor()
    paid_a = _Loop1CountingPaidTools(executor_a, calls)
    paid_b = _Loop1CountingPaidTools(executor_b, calls)

    def plain_fake():
        return {}

    sentinel = object()
    odd_name = SimpleNamespace(__self__=paid_a, __name__=123)
    foreign_owner = SimpleNamespace(__self__=object(), __name__="shipping_quotes")

    resolved = _model_tools_for_resolved(
        [
            odd_name,
            paid_a.aggregator_coupons,
            paid_a.shipping_quotes,
            paid_b.shipping_quotes,
            plain_fake,
            sentinel,
            foreign_owner,
        ]
    )
    # One wrapper dict per owner, built on first encounter of that owner.
    assert calls == [id(paid_a), id(paid_b)]
    assert resolved[0] is odd_name
    assert resolved[4] is plain_fake
    assert resolved[5] is sentinel
    assert resolved[6] is foreign_owner
    assert [t.tool_spec["name"] for t in resolved[1:4]] == [
        "aggregator_coupons",
        "shipping_quotes",
        "shipping_quotes",
    ]
    assert resolved[1](tool_context=_loop1_tool_context()) is executor_a.sentinel
    assert executor_a.calls[-1][:3] == ("aggregator_coupons", TASK_ID, "tu-loop1")
    # The second owner's wrapper delegates to the second owner (cache keyed
    # per owner, never shared across owners).
    assert (
        resolved[3](
            tool_context=_loop1_tool_context(),
            store="libre_store",
            postal_code="01310-000",
        )
        is executor_b.sentinel
    )
    assert len(executor_b.calls) == 1
    assert executor_b.calls[-1][0] == "shipping_quotes"


def test_loop1_timeout_result_settles_success_false_exactly():
    guard = _Loop1GuardCore()
    raw = _Loop1RawTransport(exc=SellerTimeoutError("slow"))
    executor = PaidCallExecutor(
        guard_core=guard,
        signer=SimpleNamespace(),
        transport=raw,
        recorder=SimpleNamespace(record=lambda *args: None),
    )
    result = executor.execute(
        "shipping_quotes", TASK_ID, "tu-loop1", shipping_request(shipping_input())
    )
    assert result == {"blocked": "timeout", "tool": "shipping_quotes"}
    assert guard.settles == [
        {
            "tool_name": "shipping_quotes",
            "task_id": TASK_ID,
            "tool_use_id": "tu-loop1",
            "success": False,
            "was_cancelled": False,
        }
    ]
    assert guard.settles[0]["success"] is False


def test_loop1_warm_seller_raw_five_positional_args_and_timeout():
    raw = _Loop1RawTransport(response=TransportResponse(200, {"routes": []}, {}))
    executor = PaidCallExecutor(
        guard_core=SimpleNamespace(),
        signer=SimpleNamespace(),
        transport=raw,
        recorder=SimpleNamespace(),
    )
    assert executor.warm_seller() is None
    assert raw.calls == [(("GET", "/offers", None, None, None), {"timeout": 2.0})]


def test_loop1_warm_sellers_skips_nonpaid_and_seen_then_continues():
    from buyer_api.turn_runner import _warm_sellers

    warmed: list = []
    paid_a = PaidTools(SimpleNamespace(warm_seller=lambda: warmed.append("a")))
    paid_b = PaidTools(SimpleNamespace(warm_seller=lambda: warmed.append("b")))

    def plain_tool():
        return {}

    _warm_sellers(
        [
            plain_tool,
            paid_a.aggregator_coupons,
            paid_a.shipping_quotes,
            paid_b.shipping_quotes,
            object(),
        ]
    )
    assert warmed == ["a", "b"]


def test_loop1_warm_sellers_missing_warm_continues_to_next_owner():
    from buyer_api.turn_runner import _warm_sellers

    warmed: list = []
    paid_no_warm = PaidTools(SimpleNamespace(warm_seller=None))
    paid_b = PaidTools(SimpleNamespace(warm_seller=lambda: warmed.append("b")))
    _warm_sellers([paid_no_warm.aggregator_coupons, paid_b.shipping_quotes])
    assert warmed == ["b"]


# ---------------------------------------------------------------------------
# Settings-load mirror (Plan 62 §6, issue #73): GET /settings legs plus
# DynamoSettingsStore parity. Mirrors apps/buyer-api/tests/
# test_settings_load.py over the same public seams (buyer_create_app +
# fake verify_fn, spy settings store, dict-backed fake settings table).
# ---------------------------------------------------------------------------
from buyer_api.stores import DynamoSettingsStore as _SettingsLoadDynamoStore

_SETTINGSLOAD_TOKENS = {
    "token-a": {"sub": "user-a", "token_use": "id"},
    "token-b": {"sub": "user-b", "token_use": "id"},
    "token-access": {"sub": "user-a", "token_use": "access"},
}
_SETTINGSLOAD_AUTH_A = {"Authorization": "Bearer token-a"}
_SETTINGSLOAD_AUTH_B = {"Authorization": "Bearer token-b"}
_SETTINGSLOAD_DEFAULTS = {
    "postal_code": None,
    "shipping_method": None,
    "customer_profile": {},
    "per_turn_spending_usdc": 0.05,
    "disabled_tools": [],
}
_SETTINGSLOAD_STORED = AccountSettings(
    postal_code="01310-000",
    shipping_method="express",
    customer_profile={"first_purchase": ["libre_store", "mara_stores"]},
    per_turn_spending_usdc=0.03,
)
_SETTINGSLOAD_STORED_PAYLOAD = {
    "postal_code": "01310-000",
    "shipping_method": "express",
    "customer_profile": {"first_purchase": ["libre_store", "mara_stores"]},
    "per_turn_spending_usdc": 0.03,
    "disabled_tools": [],
}


def _settingsload_verify(token):
    if token not in _SETTINGSLOAD_TOKENS:
        raise ValueError("invalid token")
    return dict(_SETTINGSLOAD_TOKENS[token])


class _SettingsLoadRunner:
    def run(self, request):
        return TurnOutcome(text="ok")


class _SettingsLoadSpyStore(InMemorySettingsStore):
    """Real in-memory store counting reads (no-store-read probe)."""

    def __init__(self):
        super().__init__()
        self.get_calls = []

    def get(self, sub):
        self.get_calls.append(sub)
        return super().get(sub)


class _SettingsLoadFakeTable:
    """Dict-backed user-settings Table fake recording every call."""

    def __init__(self):
        self._items = {}
        self.get_calls = []
        self.put_calls = []

    def seed(self, item):
        self._items[item["user_id"]] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        self.get_calls.append(copy.deepcopy(kwargs))
        assert set(kwargs["Key"]) == {"user_id"}, kwargs
        item = self._items.get(kwargs["Key"]["user_id"])
        if item is None:
            return {}
        return {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        self.put_calls.append(copy.deepcopy(kwargs))
        item = kwargs["Item"]
        self._items[item["user_id"]] = copy.deepcopy(item)
        return {}


def _settingsload_client(store=None):
    store = _SettingsLoadSpyStore() if store is None else store
    app = buyer_create_app(
        verify_fn=_settingsload_verify,
        settings_store=store,
        turn_runner=_SettingsLoadRunner(),
    )
    return TestClient(app), store


def test_settingsload_get_returns_own_stored_values():
    client, store = _settingsload_client()
    store.save("user-a", _SETTINGSLOAD_STORED)
    store.get_calls.clear()
    response = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == _SETTINGSLOAD_STORED_PAYLOAD
    assert store.get_calls == ["user-a"]


def test_settingsload_get_unset_account_returns_defaults():
    client, _store = _settingsload_client()
    response = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == _SETTINGSLOAD_DEFAULTS


def test_settingsload_get_no_token_401_and_no_store_read():
    client, store = _settingsload_client()
    store.save("user-a", _SETTINGSLOAD_STORED)
    store.get_calls.clear()
    response = client.get("/settings")
    assert response.status_code == 401
    assert store.get_calls == []


def test_settingsload_get_access_token_use_401_and_no_store_read():
    client, store = _settingsload_client()
    response = client.get(
        "/settings", headers={"Authorization": "Bearer token-access"}
    )
    assert response.status_code == 401
    assert store.get_calls == []


def test_settingsload_get_cross_account_never_returns_other_settings():
    client, store = _settingsload_client()
    store.save("user-a", _SETTINGSLOAD_STORED)
    response_b = client.get("/settings", headers=_SETTINGSLOAD_AUTH_B)
    assert response_b.status_code == 200, response_b.text
    assert response_b.json() == _SETTINGSLOAD_DEFAULTS
    response_a = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response_a.json() == _SETTINGSLOAD_STORED_PAYLOAD


def test_settingsload_zero_cap_round_trips_as_zero():
    client, _store = _settingsload_client()
    put = client.put(
        "/settings", json={"per_turn_spending_usdc": 0.0}, headers=_SETTINGSLOAD_AUTH_A
    )
    assert put.status_code == 200, put.text
    response = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        **_SETTINGSLOAD_DEFAULTS,
        "per_turn_spending_usdc": 0.0,
        "disabled_tools": [],
    }


def test_settingsload_put_then_get_partial_merge_consistency():
    client, _store = _settingsload_client()
    first = client.put(
        "/settings", json={"postal_code": "01310-000"}, headers=_SETTINGSLOAD_AUTH_A
    )
    assert first.status_code == 200, first.text
    second = client.put(
        "/settings",
        json={"per_turn_spending_usdc": 0.03},
        headers=_SETTINGSLOAD_AUTH_A,
    )
    assert second.status_code == 200, second.text
    response = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response.json() == {
        "postal_code": "01310-000",
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.03,
        "disabled_tools": [],
    }


def test_settingsload_dynamo_store_parity_missing_and_round_trip():
    table = _SettingsLoadFakeTable()
    store = _SettingsLoadDynamoStore(table)
    assert store.get("user-nobody") is None
    assert table.get_calls == [
        {"Key": {"user_id": "user-nobody"}, "ConsistentRead": True}
    ]
    settings = AccountSettings(
        postal_code=None,
        shipping_method=None,
        customer_profile={
            "first_purchase": ["libre_store"],
            "score": 1.5,
            "premium": True,
        },
        per_turn_spending_usdc=0.0,
    )
    assert store.save("user-a", settings) == settings
    item = table.put_calls[-1]["Item"]
    assert item["user_id"] == "user-a"
    assert item["postal_code"] is None
    assert isinstance(item["per_turn_spending_usdc"], Decimal)
    assert item["per_turn_spending_usdc"] == Decimal("0.0")
    assert item["customer_profile"]["score"] == Decimal("1.5")
    assert item["customer_profile"]["premium"] is True
    loaded = store.get("user-a")
    assert loaded == settings
    assert loaded.per_turn_spending_usdc == 0.0
    assert store.get("user-b") is None


def test_settingsload_dynamo_store_partial_item_and_overwrite():
    table = _SettingsLoadFakeTable()
    store = _SettingsLoadDynamoStore(table)
    table.seed({"user_id": "user-a", "postal_code": "01310-000"})
    assert store.get("user-a") == AccountSettings(postal_code="01310-000")
    store.save("user-a", _SETTINGSLOAD_STORED)
    replacement = AccountSettings(postal_code="99999-000")
    store.save("user-a", replacement)
    assert store.get("user-a") == replacement
    assert table.put_calls[-1]["Item"]["postal_code"] == "99999-000"


# ---------------------------------------------------------------------------
# Settings-load mutation-hardening mirror: exact env-name/factory seam,
# resolver precedence, field-by-field item mapping, exact written item
# shape, and deepcopy isolation. Mirrors the hardening section of
# apps/buyer-api/tests/test_settings_load.py.
# ---------------------------------------------------------------------------
from buyer_api.main import _resolve_settings_store as _settingsload_resolve
from buyer_api.main import _user_settings_table as _settingsload_table_fn
from buyer_api.stores import _cap_from_item as _settingsload_cap
from buyer_api.stores import _disabled_tools_from_item as _settingsload_disabled
from buyer_api.stores import _profile_from_item as _settingsload_profile
from buyer_api.stores import _settings_from_item as _settingsload_from_item

_SETTINGSLOAD_FULL_ITEM = {
    "user_id": "user-a",
    "postal_code": "01310-000",
    "shipping_method": "express",
    "customer_profile": {
        "score": Decimal("1.5"),
        "count": Decimal(3),
        "premium": True,
        "tags": ["libre_store"],
        "nested": {"ratio": Decimal("0.25"), "flag": False},
    },
    "per_turn_spending_usdc": Decimal("0.07"),
    "disabled_tools": [],
}
_SETTINGSLOAD_FULL_SETTINGS = AccountSettings(
    postal_code="01310-000",
    shipping_method="express",
    customer_profile={
        "score": 1.5,
        "count": 3.0,
        "premium": True,
        "tags": ["libre_store"],
        "nested": {"ratio": 0.25, "flag": False},
    },
    per_turn_spending_usdc=0.07,
)


class _SettingsLoadRecordingTable:
    """By-reference Table fake: records the exact objects handed over."""

    def __init__(self, response=None):
        self.response = {} if response is None else response
        self.get_calls = []
        self.put_calls = []

    def get_item(self, **kwargs):
        self.get_calls.append(kwargs)
        return self.response

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}


def _settingsload_capture_factory(monkeypatch):
    calls = []
    sentinel = object()

    def fake_factory(env, dynamo_client, table_name):
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    return calls, sentinel


@pytest.mark.parametrize(
    "env,expected_name",
    [
        ({"DYNAMODB_USER_SETTINGS_TABLE": "custom-settings"}, "custom-settings"),
        ({"DYNAMODB_USER_SETTINGS_TABLE": ""}, "user-settings"),
        ({}, "user-settings"),
    ],
)
def test_settingsload_user_settings_table_env_name_branches(
    monkeypatch, env, expected_name
):
    calls, sentinel = _settingsload_capture_factory(monkeypatch)
    assert _settingsload_table_fn(env) is sentinel
    assert calls == [(env, None, expected_name)]


def test_settingsload_resolver_injected_store_wins_and_short_circuits(monkeypatch):
    calls, _sentinel = _settingsload_capture_factory(monkeypatch)
    store = _SettingsLoadSpyStore()
    table = _SettingsLoadFakeTable()
    resolved = _settingsload_resolve(
        store,
        ledger=object(),
        settings_table=table,
        environ={"LEDGER_BACKEND": "bogus"},
    )
    assert resolved is store
    assert calls == []
    assert table.get_calls == [] and table.put_calls == []


def test_settingsload_resolver_injected_table_wins_over_ledger_and_env(monkeypatch):
    calls, _sentinel = _settingsload_capture_factory(monkeypatch)
    table = _SettingsLoadFakeTable()
    resolved = _settingsload_resolve(
        None,
        ledger=object(),
        settings_table=table,
        environ={"LEDGER_BACKEND": "dynamo"},
    )
    assert isinstance(resolved, _SettingsLoadDynamoStore)
    assert resolved._table is table
    assert calls == []


def test_settingsload_resolver_injected_ledger_keeps_memory(monkeypatch):
    calls, _sentinel = _settingsload_capture_factory(monkeypatch)
    resolved = _settingsload_resolve(
        None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}
    )
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


@pytest.mark.parametrize(
    "environ",
    [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}],
)
def test_settingsload_resolver_memory_backends(monkeypatch, environ):
    calls, _sentinel = _settingsload_capture_factory(monkeypatch)
    resolved = _settingsload_resolve(None, environ=environ)
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


@pytest.mark.parametrize(
    "settings_env,expected_name",
    [
        ({"DYNAMODB_USER_SETTINGS_TABLE": "custom-settings"}, "custom-settings"),
        ({"DYNAMODB_USER_SETTINGS_TABLE": ""}, "user-settings"),
        ({}, "user-settings"),
    ],
)
def test_settingsload_resolver_dynamo_branch_own_table(
    monkeypatch, settings_env, expected_name
):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    calls, sentinel = _settingsload_capture_factory(monkeypatch)
    environ = {"LEDGER_BACKEND": "dynamo", **settings_env}
    resolved = _settingsload_resolve(None, environ=environ)
    assert isinstance(resolved, _SettingsLoadDynamoStore)
    assert resolved._table is sentinel
    assert calls == [(environ, None, expected_name)]


def test_settingsload_resolver_environ_wins_over_process_env(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    calls, _sentinel = _settingsload_capture_factory(monkeypatch)
    resolved = _settingsload_resolve(None, environ={"LEDGER_BACKEND": "memory"})
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


def test_settingsload_resolver_unknown_backend_pinned_value_error():
    with pytest.raises(ValueError, match="unknown LEDGER_BACKEND 'bogus'"):
        _settingsload_resolve(None, environ={"LEDGER_BACKEND": "bogus"})


@pytest.mark.parametrize(
    "item,expected",
    [
        (_SETTINGSLOAD_FULL_ITEM, _SETTINGSLOAD_FULL_SETTINGS),
        ({"user_id": "user-a"}, AccountSettings()),
        (
            {
                "postal_code": None,
                "shipping_method": None,
                "customer_profile": None,
                "per_turn_spending_usdc": Decimal("0.0"),
                "disabled_tools": [],
            },
            AccountSettings(per_turn_spending_usdc=0.0),
        ),
        (
            {
                "postal_code": "20040-020",
                "customer_profile": {"first_purchase": ["china_store"]},
            },
            AccountSettings(
                postal_code="20040-020",
                customer_profile={"first_purchase": ["china_store"]},
            ),
        ),
        (
            {"disabled_tools": ["commit_offer", 7, None, "shipping_quotes"]},
            AccountSettings(disabled_tools=["commit_offer", "shipping_quotes"]),
        ),
    ],
)
def test_settingsload_settings_from_item_field_by_field(item, expected):
    loaded = _settingsload_from_item(item)
    assert loaded == expected
    assert loaded.postal_code == expected.postal_code
    assert loaded.shipping_method == expected.shipping_method
    assert loaded.customer_profile == expected.customer_profile
    assert loaded.per_turn_spending_usdc == expected.per_turn_spending_usdc
    assert isinstance(loaded.per_turn_spending_usdc, float)


def test_settingsload_settings_from_item_full_item_types():
    loaded = _settingsload_from_item(_SETTINGSLOAD_FULL_ITEM)
    assert loaded.shipping_method == "express"
    assert isinstance(loaded.customer_profile["score"], float)
    assert isinstance(loaded.customer_profile["count"], float)
    assert loaded.customer_profile["premium"] is True
    assert loaded.customer_profile["nested"] == {"ratio": 0.25, "flag": False}


@pytest.mark.parametrize("profile", [None, "text", 42, 1.5, True, ["x"]])
def test_settingsload_profile_from_item_non_dict_is_empty(profile):
    assert _settingsload_profile({"customer_profile": profile}) == {}
    assert _settingsload_profile({}) == {}


def test_settingsload_profile_from_item_non_dict_conversion_fallback(monkeypatch):
    monkeypatch.setattr(
        "buyer_api.stores._from_dynamo_numbers", lambda value: ["not-a-dict"]
    )
    assert _settingsload_profile({"customer_profile": {"a": 1}}) == {}


@pytest.mark.parametrize(
    "item,expected",
    [
        ({}, 0.05),
        ({"per_turn_spending_usdc": Decimal("0.0")}, 0.0),
        ({"per_turn_spending_usdc": Decimal("1.25")}, 1.25),
        ({"per_turn_spending_usdc": 2}, 2.0),
        ({"per_turn_spending_usdc": 0.07}, 0.07),
    ],
)
def test_settingsload_cap_from_item_values(item, expected):
    loaded = _settingsload_cap(item)
    assert loaded == expected
    assert isinstance(loaded, float)


@pytest.mark.parametrize(
    "item,expected",
    [
        ({}, []),
        ({"disabled_tools": None}, []),
        ({"disabled_tools": "commit_offer"}, []),
        (
            {"disabled_tools": ["commit_offer", 7, None, "shipping_quotes"]},
            ["commit_offer", "shipping_quotes"],
        ),
    ],
)
def test_settingsload_disabled_tools_from_item_exact(item, expected):
    assert _settingsload_disabled(item) == expected


@pytest.mark.parametrize(
    "response", [None, [], "raw", 7, {"Item": None}, {"Other": 1}]
)
def test_settingsload_dynamo_get_non_item_responses_return_none(response):
    table = _SettingsLoadRecordingTable(response=response)
    assert _SettingsLoadDynamoStore(table).get("user-a") is None
    assert table.get_calls == [
        {"Key": {"user_id": "user-a"}, "ConsistentRead": True}
    ]


def test_settingsload_dynamo_get_full_item_field_by_field():
    table = _SettingsLoadRecordingTable(
        response={"Item": dict(_SETTINGSLOAD_FULL_ITEM)}
    )
    loaded = _SettingsLoadDynamoStore(table).get("user-a")
    assert loaded == _SETTINGSLOAD_FULL_SETTINGS
    assert loaded.shipping_method == "express"
    assert table.get_calls == [
        {"Key": {"user_id": "user-a"}, "ConsistentRead": True}
    ]


def test_settingsload_dynamo_save_exact_item_shape():
    table = _SettingsLoadRecordingTable()
    settings = AccountSettings(
        postal_code="01310-000",
        shipping_method="express",
        customer_profile={
            "score": 1.5,
            "count": 3,
            "premium": True,
            "nested": {"ratio": 0.25},
            "tags": ["libre_store"],
        },
        per_turn_spending_usdc=0.07,
        disabled_tools=["commit_offer"],
    )
    store = _SettingsLoadDynamoStore(table)
    assert store.save("user-a", settings) is settings
    assert table.put_calls == [
        {
            "Item": {
                "user_id": "user-a",
                "postal_code": "01310-000",
                "shipping_method": "express",
                "customer_profile": {
                    "score": Decimal("1.5"),
                    "count": Decimal(3),
                    "premium": True,
                    "nested": {"ratio": Decimal("0.25")},
                    "tags": ["libre_store"],
                },
                "per_turn_spending_usdc": Decimal("0.07"),
                "disabled_tools": ["commit_offer"],
            }
        }
    ]
    written = table.put_calls[0]["Item"]
    assert isinstance(written["per_turn_spending_usdc"], Decimal)
    assert isinstance(written["customer_profile"]["score"], Decimal)
    assert written["customer_profile"]["premium"] is True


def test_settingsload_dynamo_save_null_fields_present_with_default_cap():
    table = _SettingsLoadRecordingTable()
    _SettingsLoadDynamoStore(table).save("user-a", AccountSettings())
    assert table.put_calls == [
        {
            "Item": {
                "user_id": "user-a",
                "postal_code": None,
                "shipping_method": None,
                "customer_profile": {},
                "per_turn_spending_usdc": Decimal("0.05"),
                "disabled_tools": [],
            }
        }
    ]


@pytest.mark.parametrize(
    "cap,expected",
    [
        (0.0, Decimal("0.0")),
        (0.07, Decimal("0.07")),
        (1.25, Decimal("1.25")),
        (2, Decimal("2.0")),
    ],
)
def test_settingsload_dynamo_save_cap_decimal_str_exact(cap, expected):
    table = _SettingsLoadRecordingTable()
    _SettingsLoadDynamoStore(table).save(
        "user-a", AccountSettings(per_turn_spending_usdc=cap)
    )
    written = table.put_calls[0]["Item"]["per_turn_spending_usdc"]
    assert isinstance(written, Decimal)
    assert written == expected
    assert str(written) == str(expected)


def test_settingsload_dynamo_save_deep_copies_profile_mutable_leaves():
    # A set leaf passes through the number conversion by reference, so
    # only the store's deepcopy isolates the written item from later
    # mutation of the caller's profile structures.
    table = _SettingsLoadRecordingTable()
    profile = {
        "labels": {"libre_store"},
        "nested": {"n": 1},
        "tags": ["mara_stores"],
    }
    _SettingsLoadDynamoStore(table).save(
        "user-a", AccountSettings(customer_profile=profile)
    )
    profile["labels"].add("china_store")
    profile["nested"]["n"] = 99
    profile["tags"].append("china_store")
    written = table.put_calls[0]["Item"]["customer_profile"]
    assert written["labels"] == {"libre_store"}
    assert written["labels"] is not profile["labels"]
    assert written["nested"] == {"n": 1}
    assert written["tags"] == ["mara_stores"]


def test_settingsload_create_app_settings_table_beats_injected_ledger(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    table = _SettingsLoadFakeTable()
    app = buyer_create_app(
        verify_fn=_settingsload_verify,
        settings_table=table,
        ledger=InMemoryLedger(),
        turn_runner=_SettingsLoadRunner(),
    )
    client = TestClient(app)
    put = client.put(
        "/settings",
        json={
            "postal_code": "01310-000",
            "shipping_method": "express",
            "per_turn_spending_usdc": 0.04,
            "disabled_tools": [],
        },
        headers=_SETTINGSLOAD_AUTH_A,
    )
    assert put.status_code == 200, put.text
    written = table.put_calls[-1]["Item"]
    assert written["user_id"] == "user-a"
    assert written["shipping_method"] == "express"
    assert written["per_turn_spending_usdc"] == Decimal("0.04")
    response = client.get("/settings", headers=_SETTINGSLOAD_AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "postal_code": "01310-000",
        "shipping_method": "express",
        "customer_profile": {},
        "per_turn_spending_usdc": 0.04,
        "disabled_tools": [],
    }


def test_settingsload_create_app_unknown_backend_before_settings(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "bogus")
    table = _SettingsLoadFakeTable()
    with pytest.raises(ValueError, match="unknown LEDGER_BACKEND 'bogus'"):
        buyer_create_app(
            verify_fn=_settingsload_verify,
            settings_table=table,
            turn_runner=_SettingsLoadRunner(),
        )
    assert table.get_calls == []
    assert table.put_calls == []


# ---------------------------------------------------------------------------
# KMS payer composition (Plan 45 §4.4 deferral): the production entrypoint
# infra/runtime/buyer-api/app.py wires payer=derive_payer_address(...) into
# PaidCallExecutor. Subprocess-behavioral (precedent above): the real module
# is loaded with production-like env; only derive_payer_address is patched.
# mangum is absent from the uv env (Dockerfile-only pin), so the runner
# stubs sys.modules["mangum"] with a dummy class before exec — principal
# adjudication 2026-12-14 (Lambda ASGI adapter, irrelevant to factory
# wiring; everything else stays real). Additions only.
# ---------------------------------------------------------------------------
_KMS_COMPOSITION_SCRIPT = "\n".join(
    [
        "import importlib.util, os, sys, types",
        "from types import SimpleNamespace",
        "_stub = types.ModuleType('mangum')",
        "class _DummyMangum:",
        "    def __init__(self, app=None, **kwargs):",
        "        self.app = app",
        "_stub.Mangum = _DummyMangum",
        "sys.modules['mangum'] = _stub",
        "root = os.getcwd()",
        "for _p in (os.path.join(root, 'apps/buyer-api/src'), os.path.join(root, 'packages/shared-python/src')):",
        "    sys.path.insert(0, _p)",
        "spec = importlib.util.spec_from_file_location('buyer_prod_app', os.path.join(root, 'infra/runtime/buyer-api/app.py'))",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)",
        "mode = os.environ.get('KMS_COMPOSITION_MODE', 'ok')",
        "recorded = {}",
        "def fake_derive(key_id=None):",
        "    recorded['key_id'] = key_id",
        "    return '0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf' if mode == 'ok' else '0x' + '00' * 20",
        "mod.derive_payer_address = fake_derive",
        "try:",
        "    tools = mod._tools_factory(SimpleNamespace(ledger=object()))",
        "except ValueError:",
        "    print('RAISED')",
        "    raise SystemExit(0)",
        "executor = tools[0].__self__.executor",
        "assert executor.payer == '0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf', executor.payer",
        "assert executor.signer.key_id == 'composition-test-key', executor.signer.key_id",
        "assert recorded.get('key_id') == 'composition-test-key', recorded",
        "print('OK')",
    ]
)


def _kms_composition_run(mode):
    import os as _os
    from pathlib import Path as _Path

    # Root resolution must survive the mutmut copy (tests/ mirrored under
    # mutants/, where infra/ and apps/ do not exist): walk up from this
    # file (then cwd) to the directory holding the production entrypoint.
    root = _Path(__file__).resolve().parents[1]
    for _candidate in (
        *_Path(__file__).resolve().parents,
        *_Path(_os.getcwd()).resolve().parents,
        _Path(_os.getcwd()).resolve(),
    ):
        if (_candidate / "infra" / "runtime" / "buyer-api" / "app.py").is_file():
            root = _candidate
            break
    env = dict(_os.environ)
    env.update(
        {
            "SELLER_ADDRESS": "0x" + "11" * 20,
            "X402_KMS_KEY_ID": "composition-test-key",
            "AWS_REGION": "us-east-1",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "COGNITO_USER_POOL_ID": "dummy",
            "COGNITO_USER_POOL_CLIENT_ID": "dummy",
            "SELLER_API_URL": "http://seller.invalid",
            "KMS_COMPOSITION_MODE": mode,
        }
    )
    env.pop("LEDGER_BACKEND", None)
    return subprocess.run(
        [sys.executable, "-c", _KMS_COMPOSITION_SCRIPT],
        cwd=str(root),
        env=env,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
    )


def test_kms_payer_composition_factory_derives_payer():
    completed = _kms_composition_run("ok")
    assert completed.returncode == 0, completed.stderr
    assert "OK" in completed.stdout, completed.stdout


def test_kms_payer_composition_factory_zero_payer_raises():
    completed = _kms_composition_run("zero")
    assert completed.returncode == 0, completed.stderr
    assert "RAISED" in completed.stdout, completed.stdout


# ---------------------------------------------------------------------------
# KMS payer derivation hardening (Plan 45 §4.4 deferral, mutation slice):
# root mirrors of the apps/buyer-api derivation seam so the mutmut runner
# (which maps only root tests/ onto mutants/src) covers the pure-Python
# Keccak, DER->address derivation, derive_payer_address cache seams, and
# the PaidCallExecutor KMS payer guard. Keccak digests are hard-coded
# principal-probed vectors (independent pycryptodome oracle); no Crypto
# import here. White-box pins on _keccak256: the public seam only ever
# hashes 64-byte points and 40-char hex, so padding-edge (135 bytes) and
# multi-block (>136 bytes) mutants survive public tests alone.
# ---------------------------------------------------------------------------
from buyer_api.signer import (
    address_from_public_key_der as _kmsp_address_from_der,
)
from buyer_api.signer import (
    derive_payer_address as _kmsp_derive_payer,
)

_KMSP_PRIV1_ADDRESS = "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf"
_KMSP_PRIV2_ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
_KMSP_ZERO = "0x" + "00" * 20
_KMSP_GUARD_MESSAGE = (
    "KMS-backed signer requires an explicit non-zero payer "
    "address derived from the KMS public key"
)


def _kmsp_spki_der(private_key):
    from cryptography.hazmat.primitives import serialization

    return private_key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _kmsp_secp256k1_der(priv_int):
    from cryptography.hazmat.primitives.asymmetric import ec

    return _kmsp_spki_der(ec.derive_private_key(priv_int, ec.SECP256K1()))


_KMSP_PRIV1_DER = _kmsp_secp256k1_der(1)
_KMSP_PRIV2_DER = _kmsp_secp256k1_der(
    int(
        "ac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80",
        16,
    )
)


@pytest.mark.parametrize(
    "data,expected_hex",
    [
        (b"", "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"),
        (b"abc", "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"),
        (
            bytes(135),
            "29e3704feeca7fb9ba229f0fa04d9b36449cf3ad6e1d85d9cfff3a10df9abc3e",
        ),
        (
            bytes(136),
            "3a5912a7c5faa06ee4fe906253e339467a9ce87d533c65be3c15cb231cdb25f9",
        ),
        (
            b"a" * 200,
            "96ea54061def936c4be90b518992fdc6f12f535068a256229aca54267b4d084d",
        ),
        (
            bytes(range(256)),
            "dc924469b334aed2a19fac7252e9961aea41f8d91996366029dbe0884229bf36",
        ),
        (
            bytes(64),
            "ad3228b676f7d3cd4284a5443f17f1962b36e491b30a40b2405849e597ba5fb5",
        ),
    ],
    ids=["empty", "abc", "pad135", "block136", "a200", "range256", "zeros64"],
)
def test_kmsp_keccak256_vectors(data, expected_hex):
    assert signer_module._keccak256(data).hex() == expected_hex


def test_kmsp_address_from_der_vectors_and_bytearray():
    assert _kmsp_address_from_der(_KMSP_PRIV1_DER) == _KMSP_PRIV1_ADDRESS
    assert _kmsp_address_from_der(_KMSP_PRIV2_DER) == _KMSP_PRIV2_ADDRESS
    assert _kmsp_address_from_der(bytearray(_KMSP_PRIV1_DER)) == _KMSP_PRIV1_ADDRESS


@pytest.mark.parametrize(
    "der",
    [b"", b"garbage", _KMSP_PRIV1_DER[:-8]],
    ids=["empty", "garbage", "truncated"],
)
def test_kmsp_address_from_der_malformed_refused(der):
    with pytest.raises(ValueError) as excinfo:
        _kmsp_address_from_der(der)
    # Exact prefix pin: the wrapped parser error follows the colon.
    assert str(excinfo.value).startswith("invalid public key DER: ")


def test_kmsp_address_from_der_wrong_key_types_refused():
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    rsa_der = _kmsp_spki_der(
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    with pytest.raises(ValueError) as excinfo:
        _kmsp_address_from_der(rsa_der)
    assert str(excinfo.value) == "invalid public key: expected an EC public key"
    for curve in (ec.SECP256R1(), ec.SECP384R1()):
        der = _kmsp_spki_der(ec.generate_private_key(curve))
        with pytest.raises(ValueError) as excinfo:
            _kmsp_address_from_der(der)
        assert str(excinfo.value) == (
            "invalid public key: expected secp256k1 curve, "
            f"got {curve.name}"
        )


class _KmspFakeKms:
    def __init__(self, response=None, exc=None):
        self.response = {"PublicKey": _KMSP_PRIV1_DER} if response is None else response
        self.exc = exc
        self.calls = []

    def get_public_key(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.response


def test_kmsp_derive_injected_client_records_key_id():
    fake = _KmspFakeKms()
    assert _kmsp_derive_payer(key_id="kmsp-key-1", kms_client=fake) == _KMSP_PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "kmsp-key-1"}]


@pytest.mark.parametrize(
    "response",
    [{}, {"PublicKey": None}, object()],
    ids=["missing", "none", "non-dict"],
)
def test_kmsp_derive_missing_public_key_value_error(response):
    fake = _KmspFakeKms(response=response)
    with pytest.raises(ValueError) as excinfo:
        _kmsp_derive_payer(key_id="kmsp-key-1", kms_client=fake)
    assert (
        str(excinfo.value)
        == "KMS get_public_key response has no PublicKey for payer derivation"
    )
    assert fake.calls == [{"KeyId": "kmsp-key-1"}]


def test_kmsp_derive_client_exception_propagates():
    fake = _KmspFakeKms(exc=RuntimeError("kmsp kms boom"))
    with pytest.raises(RuntimeError, match="kmsp kms boom"):
        _kmsp_derive_payer(key_id="kmsp-key-1", kms_client=fake)


def test_kmsp_derive_bytearray_public_key_accepted():
    fake = _KmspFakeKms(response={"PublicKey": bytearray(_KMSP_PRIV1_DER)})
    assert _kmsp_derive_payer(key_id="kmsp-key-1", kms_client=fake) == _KMSP_PRIV1_ADDRESS


def test_kmsp_derive_no_key_refuses_before_any_client(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "")
    fake = _KmspFakeKms()
    with pytest.raises(ValueError) as excinfo:
        _kmsp_derive_payer(key_id="", kms_client=fake)
    assert str(excinfo.value) == (
        "X402_KMS_KEY_ID is not set: cannot derive payer address "
        "from a KMS public key"
    )
    assert fake.calls == []

    def _exploding_client(*args, **kwargs):  # pragma: no cover - tripwire
        raise AssertionError("boto3.client constructed on the no-key path")

    _stub = sys.modules.get("boto3")
    import types as _types

    _fake_boto3 = _types.ModuleType("boto3")
    _fake_boto3.client = _exploding_client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", _fake_boto3)
    try:
        with pytest.raises(ValueError) as excinfo:
            _kmsp_derive_payer(key_id=None, kms_client=None)
        assert str(excinfo.value) == (
            "X402_KMS_KEY_ID is not set: cannot derive payer address "
            "from a KMS public key"
        )
    finally:
        if _stub is not None:
            monkeypatch.setitem(sys.modules, "boto3", _stub)


@pytest.mark.parametrize("key_id", [None, ""])
def test_kmsp_derive_falls_back_to_module_key_id(monkeypatch, key_id):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "kmsp-module-key")
    fake = _KmspFakeKms()
    assert _kmsp_derive_payer(key_id=key_id, kms_client=fake) == _KMSP_PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "kmsp-module-key"}]


class _KmspCountingBoto3:
    """Fake boto3 module: per-KeyId DERs, construction/call counters."""

    def __init__(self, der_by_key):
        self.der_by_key = der_by_key
        self.client_constructions = 0
        self.get_public_key_calls = []
        self.requested_services = []

    def client(self, service, **kwargs):
        self.client_constructions += 1
        self.requested_services.append(service)
        outer = self

        class _Client:
            def get_public_key(self, **kw):
                outer.get_public_key_calls.append(kw)
                return {"PublicKey": outer.der_by_key[kw["KeyId"]]}

        return _Client()


@pytest.fixture
def _kmsp_fake_boto3(monkeypatch):
    signer_module._PAYER_ADDRESS_CACHE.clear()
    module = _KmspCountingBoto3(
        {"kmsp-key-a": _KMSP_PRIV1_DER, "kmsp-key-b": _KMSP_PRIV2_DER}
    )
    import types as _types

    fake_module = _types.ModuleType("boto3")
    fake_module.client = module.client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake_module)
    yield module
    signer_module._PAYER_ADDRESS_CACHE.clear()


def test_kmsp_derive_default_path_cached_per_key(_kmsp_fake_boto3):
    fake_boto3 = _kmsp_fake_boto3
    first = _kmsp_derive_payer(key_id="kmsp-key-a")
    assert first == _KMSP_PRIV1_ADDRESS
    assert signer_module._PAYER_ADDRESS_CACHE == {"kmsp-key-a": _KMSP_PRIV1_ADDRESS}

    def _exploding_client(*args, **kwargs):  # pragma: no cover - tripwire
        raise AssertionError("boto3.client constructed on a cache hit")

    import types as _types

    _boom = _types.ModuleType("boto3")
    _boom.client = _exploding_client  # type: ignore[attr-defined]
    original = sys.modules["boto3"]
    sys.modules["boto3"] = _boom
    try:
        second = _kmsp_derive_payer(key_id="kmsp-key-a")
    finally:
        sys.modules["boto3"] = original
    assert second == _KMSP_PRIV1_ADDRESS
    assert fake_boto3.client_constructions == 1
    assert fake_boto3.requested_services == ["kms"]
    assert fake_boto3.get_public_key_calls == [{"KeyId": "kmsp-key-a"}]


def test_kmsp_derive_default_path_second_key_different_address(_kmsp_fake_boto3):
    fake_boto3 = _kmsp_fake_boto3
    assert _kmsp_derive_payer(key_id="kmsp-key-a") == _KMSP_PRIV1_ADDRESS
    assert _kmsp_derive_payer(key_id="kmsp-key-b") == _KMSP_PRIV2_ADDRESS
    assert fake_boto3.client_constructions == 2
    assert fake_boto3.get_public_key_calls == [
        {"KeyId": "kmsp-key-a"},
        {"KeyId": "kmsp-key-b"},
    ]
    assert signer_module._PAYER_ADDRESS_CACHE == {
        "kmsp-key-a": _KMSP_PRIV1_ADDRESS,
        "kmsp-key-b": _KMSP_PRIV2_ADDRESS,
    }


def test_kmsp_derive_injected_client_never_cached_then_default_calls(
    _kmsp_fake_boto3,
):
    fake_boto3 = _kmsp_fake_boto3
    fake = _KmspFakeKms()
    assert _kmsp_derive_payer(key_id="kmsp-key-a", kms_client=fake) == _KMSP_PRIV1_ADDRESS
    assert _kmsp_derive_payer(key_id="kmsp-key-a", kms_client=fake) == _KMSP_PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "kmsp-key-a"}, {"KeyId": "kmsp-key-a"}]
    assert signer_module._PAYER_ADDRESS_CACHE == {}
    # The injected calls must not populate the cache: the default path
    # for the same key still constructs a boto3 client and calls KMS.
    assert _kmsp_derive_payer(key_id="kmsp-key-a") == _KMSP_PRIV1_ADDRESS
    assert fake_boto3.client_constructions == 1
    assert fake_boto3.get_public_key_calls == [{"KeyId": "kmsp-key-a"}]
    assert signer_module._PAYER_ADDRESS_CACHE == {"kmsp-key-a": _KMSP_PRIV1_ADDRESS}


class _KmspStubTransport:
    def __init__(self):
        self.calls = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append((method, path, params, json_body, headers))
        return TransportResponse(200)


def _kmsp_executor(signer, payer_marker="omitted"):
    kwargs = {}
    if payer_marker != "omitted":
        kwargs["payer"] = payer_marker
    return PaidCallExecutor(
        guard_core=BudgetGuardCore(InMemoryLedger()),
        signer=signer,
        transport=_KmspStubTransport(),
        recorder=InMemoryMismatchRecorder(),
        **kwargs,
    )


def _kmsp_kms_signer():
    return Signer(key_id="kmsp-prod-key", seller_address=TEST_SELLER)


@pytest.mark.parametrize(
    "payer",
    [
        "omitted",
        _KMSP_ZERO,
        "0X" + "00" * 20,
        "  " + _KMSP_ZERO + "  ",
        "",
        None,
        "   ",
    ],
    ids=["default", "zero", "zero-upper-x", "zero-padded", "empty", "none", "spaces"],
)
def test_kmsp_guard_kms_backed_bad_payer_refused_exact_message(payer):
    with pytest.raises(ValueError) as excinfo:
        _kmsp_executor(_kmsp_kms_signer(), payer)
    assert str(excinfo.value) == _KMSP_GUARD_MESSAGE


def test_kmsp_guard_kms_backed_explicit_payer_allowed():
    payer = TEST_PAYER
    executor = _kmsp_executor(_kmsp_kms_signer(), payer)
    assert executor.payer == payer


def test_kmsp_guard_kms_backed_short_zero_allowed():
    # Frozen normalization: exact equality against "" / the zero literal,
    # so a short zero string is NOT the zero address and passes the guard.
    payer = "0x" + "00" * 19
    executor = _kmsp_executor(_kmsp_kms_signer(), payer)
    assert executor.payer == payer


def test_kmsp_guard_whitespace_key_id_is_kms_backed():
    signer = SimpleNamespace(key_id=" ")
    with pytest.raises(ValueError) as excinfo:
        _kmsp_executor(signer, _KMSP_ZERO)
    assert str(excinfo.value) == _KMSP_GUARD_MESSAGE


def test_kmsp_guard_fake_port_signer_zero_allowed(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "")
    signer = Signer(kms_signer=FakeKmsSigner(), seller_address=TEST_SELLER)
    assert signer.key_id == ""
    assert _kmsp_executor(signer, "omitted").payer == _KMSP_ZERO
    assert _kmsp_executor(signer, _KMSP_ZERO).payer == _KMSP_ZERO


@pytest.mark.parametrize(
    "signer",
    [SimpleNamespace(), SimpleNamespace(key_id=None), SimpleNamespace(key_id="")],
    ids=["no-attr", "none", "empty"],
)
def test_kmsp_guard_duck_signers_zero_allowed(signer):
    assert _kmsp_executor(signer, "omitted").payer == _KMSP_ZERO
    assert _kmsp_executor(signer, _KMSP_ZERO).payer == _KMSP_ZERO


# ---------------------------------------------------------------------------
# S0a session-store root mirror (Plan 68): DynamoSessionStore wire/CAS/size
# pins over a fake SESSION table, InMemory snapshot/CAS pins, _session_copy,
# item-helper defaults, _resolve_session_store branches, _persist_session
# retry semantics (direct + HTTP), and the create_app shared-table wiring.
# Mirrors apps/buyer-api/tests/test_session_store.py killers over the same
# seams (chatmirror_verify/ChatMirrorRunner); mutmut collects root tests/.
# ---------------------------------------------------------------------------
import logging as _sessmirror_logging
import threading as _sessmirror_threading
from datetime import datetime as _sessmirror_datetime
from datetime import timedelta as _sessmirror_timedelta

from botocore.exceptions import ClientError as _SessMirrorClientError

from buyer_api.main import (
    _log_session_unavailable as _sessmirror_log_unavailable,
)
from buyer_api.main import (
    _persist_session as _sessmirror_persist,
)
from buyer_api.main import (
    _resolve_session_store as _sessmirror_resolve_store,
)
from buyer_api.main import (
    _session_unavailable as _sessmirror_unavailable,
)
from buyer_api.stores import (
    SESSION_ITEM_SIZE_GUARD_CHARS as _SESSMIRROR_GUARD,
)
from buyer_api.stores import DynamoSessionStore as _SessMirrorDynamoStore
from buyer_api.stores import SessionItemTooLarge as _SessMirrorTooLarge
from buyer_api.stores import (
    SessionVersionConflict as _SessMirrorConflict,
)
from buyer_api.stores import _agent_state_from_item as _sessmirror_state_from
from buyer_api.stores import _history_from_item as _sessmirror_history_from
from buyer_api.stores import _now_iso as _sessmirror_now_iso
from buyer_api.stores import _session_copy as _sessmirror_copy
from buyer_api.stores import _session_from_item as _sessmirror_from_item
from buyer_api.stores import _version_from_item as _sessmirror_version_from

_SESSMIRROR_TRIO = {"product_id": None, "locked_store": None, "coupon_code": None}
_SESSMIRROR_UPDATE = (
    "SET agent_state = :as, history = :hist, title = :title, starred = :starred, "
    "version = :newv, updated_at = :ts"
)


def _sessmirror_conditional(op="UpdateItem"):
    return _SessMirrorClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "nope"}},
        op,
    )


def _sessmirror_error(code, op="UpdateItem"):
    return _SessMirrorClientError(
        {"Error": {"Code": code, "Message": "fake failure"}}, op
    )


def _sessmirror_serialized_len(agent_state, history):
    return len(
        json.dumps([agent_state, history], default=str)
    )


class _SessMirrorTable:
    """Fake SESSION table: ConsistentRead gets, conditional put/update."""

    def __init__(self):
        self.items = {}
        self.lock = _sessmirror_threading.Lock()
        self.get_calls = []
        self.put_calls = []
        self.update_calls = []
        self.scan_calls = []
        self.page_size = None
        self._put_errors = []
        self._update_errors = []
        self.get_responses = []

    def fail_put_with(self, error):
        self._put_errors.append(error)

    def fail_update_with(self, error):
        self._update_errors.append(error)

    def seed(self, item):
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        with self.lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConsistentRead") is True
            if self.get_responses:
                return self.get_responses.pop(0)
            item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
            return {} if item is None else {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        with self.lock:
            self.put_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConditionExpression") == "attribute_not_exists(pk)"
            if self._put_errors:
                raise self._put_errors.pop(0)
            item = kwargs["Item"]
            key = (item["pk"], item["sk"])
            if key in self.items:
                raise _sessmirror_conditional("PutItem")
            self.items[key] = copy.deepcopy(item)
            return {}

    def update_item(self, **kwargs):
        with self.lock:
            self.update_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("UpdateExpression") == _SESSMIRROR_UPDATE
            assert kwargs.get("ConditionExpression") == "version = :oldv"
            if self._update_errors:
                raise self._update_errors.pop(0)
            values = kwargs["ExpressionAttributeValues"]
            item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
            if item is None or item.get("version") != values[":oldv"]:
                raise _sessmirror_conditional()
            item["agent_state"] = copy.deepcopy(values[":as"])
            item["history"] = copy.deepcopy(values[":hist"])
            item["title"] = copy.deepcopy(values[":title"])
            item["starred"] = copy.deepcopy(values[":starred"])
            item["version"] = values[":newv"]
            item["updated_at"] = values[":ts"]
            return {"Attributes": copy.deepcopy(item)}

    def scan(self, **kwargs):
        with self.lock:
            self.scan_calls.append(copy.deepcopy(kwargs))
            items = list(self.items.values())
            start = kwargs.get("ExclusiveStartKey")
            if start is not None:
                index = next(
                    (
                        i
                        for i, item in enumerate(items)
                        if (item["pk"], item["sk"])
                        == (start["pk"], start["sk"])
                    ),
                    None,
                )
                items = items[index + 1 :] if index is not None else []
            if self.page_size is None or len(items) <= self.page_size:
                return {"Items": copy.deepcopy(items)}
            page = items[: self.page_size]
            return {
                "Items": copy.deepcopy(page),
                "LastEvaluatedKey": {"pk": page[-1]["pk"], "sk": page[-1]["sk"]},
            }


class _SessMirrorByRefTable:
    """By-reference recording table (deepcopy-aliasing observable)."""

    def __init__(self):
        self.get_calls = []
        self.put_calls = []
        self.update_calls = []

    def get_item(self, **kwargs):
        self.get_calls.append(kwargs)
        return {}

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}

    def update_item(self, **kwargs):
        self.update_calls.append(kwargs)
        return {"Attributes": {}}


class _SessMirrorScriptedStore:
    """Delegating store with scripted save errors / missing-fresh get."""

    def __init__(self, inner, errors=(), fresh_missing=False):
        self.inner = inner
        self.errors = list(errors)
        self.save_calls = 0
        self.get_args = []
        self.fresh_missing = fresh_missing

    def create(self, owner_sub):
        return self.inner.create(owner_sub)

    def get(self, session_id):
        self.get_args.append(session_id)
        if self.fresh_missing and self.save_calls >= 1:
            return None
        return self.inner.get(session_id)

    def save(self, record):
        self.save_calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.inner.save(record)


class _SessMirrorDirectStore:
    """Capturing store for direct _persist_session pins (by-reference)."""

    def __init__(self, fresh=None, save_errors=(), get_error=None):
        self.fresh = fresh
        self.save_errors = list(save_errors)
        self.get_error = get_error
        self.save_args = []
        self.get_args = []

    def save(self, record):
        self.save_args.append(record)
        if self.save_errors:
            error = self.save_errors.pop(0)
            if error is not None:
                raise error
        return record

    def get(self, session_id):
        self.get_args.append(session_id)
        if self.get_error is not None:
            raise self.get_error
        return self.fresh


def _sessmirror_http_client(session_store, runner):
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        settings_store=InMemorySettingsStore(),
        session_store=session_store,
        ledger=InMemoryLedger(),
        turn_runner=runner,
    )
    return TestClient(app, raise_server_exceptions=False)


def test_sessmirror_now_iso_tz_aware_shape():
    value = _sessmirror_now_iso()
    assert isinstance(value, str)
    assert "T" in value
    assert value.endswith("+00:00")
    parsed = _sessmirror_datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() == _sessmirror_timedelta(0)


def test_sessmirror_session_copy_fields_deep_and_overrides():
    sentinel_lock = _sessmirror_threading.Lock()
    source = SessionRecord(
        owner_sub="owner-sentinel",
        session_id="sid-sentinel",
        agent_state={
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": "PRIMEIRA30",
            "nested": {"n": [1, 2]},
        },
        history=[{"role": "user", "content": "hi", "meta": {"tags": ["a"]}}],
        lock=_sessmirror_threading.Lock(),
        version=5,
        created_at="CREATED-SENTINEL",
        updated_at="UPDATED-SENTINEL",
    )
    copied = _sessmirror_copy(source, sentinel_lock)
    assert copied.owner_sub == "owner-sentinel"
    assert copied.session_id == "sid-sentinel"
    assert copied.agent_state == source.agent_state
    assert copied.history == source.history
    assert copied.lock is sentinel_lock
    assert copied.lock is not source.lock
    assert copied.version == 5 and type(copied.version) is int
    assert copied.created_at == "CREATED-SENTINEL"
    assert copied.updated_at == "UPDATED-SENTINEL"
    assert copied.agent_state is not source.agent_state
    assert copied.agent_state["nested"] is not source.agent_state["nested"]
    assert copied.history is not source.history
    assert copied.history[0] is not source.history[0]
    copied.agent_state["product_id"] = "changed"
    copied.agent_state["nested"]["n"].append(99)
    copied.history[0]["meta"]["tags"].append("evil")
    copied.history.append({"role": "user", "content": "ghost"})
    assert source.agent_state == {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": "PRIMEIRA30",
        "nested": {"n": [1, 2]},
    }
    assert source.history == [
        {"role": "user", "content": "hi", "meta": {"tags": ["a"]}}
    ]
    # Overrides win verbatim, including falsy 0 / "" (is-not-None semantics).
    assert _sessmirror_copy(source, sentinel_lock, version=7).version == 7
    assert _sessmirror_copy(source, sentinel_lock, version=0).version == 0
    overridden = _sessmirror_copy(
        source, sentinel_lock, version=9, updated_at="NEW-UPDATED"
    )
    assert overridden.version == 9
    assert overridden.updated_at == "NEW-UPDATED"
    assert overridden.created_at == "CREATED-SENTINEL"
    assert _sessmirror_copy(source, sentinel_lock, updated_at="").updated_at == ""
    # Mutating the source after copying leaves the copy intact.
    snapshot = _sessmirror_copy(source, sentinel_lock)
    source.agent_state["nested"]["n"].append(77)
    source.history[0]["meta"]["tags"].append("late")
    assert snapshot.agent_state["nested"]["n"] == [1, 2]
    assert snapshot.history[0]["meta"]["tags"] == ["a"]


def test_sessmirror_inmemory_create_defaults_timestamps_lock_snapshot():
    store = InMemorySessionStore()
    record = store.create("user-a")
    assert record.owner_sub == "user-a"
    assert record.agent_state == _SESSMIRROR_TRIO
    assert record.history == []
    assert record.version == 0 and type(record.version) is int
    assert str(uuid.UUID(record.session_id)) == record.session_id
    assert isinstance(record.created_at, str) and record.created_at
    assert record.created_at.endswith("+00:00")
    assert record.created_at == record.updated_at
    fetched = store.get(record.session_id)
    assert fetched is not record
    assert fetched.owner_sub == "user-a"
    assert fetched.agent_state == _SESSMIRROR_TRIO
    assert fetched.agent_state is not record.agent_state
    assert fetched.history == [] and fetched.history is not record.history
    assert fetched.version == 0
    assert fetched.created_at == record.created_at
    assert fetched.updated_at == record.updated_at
    assert fetched.lock is record.lock
    assert store.get(record.session_id).lock is record.lock
    assert store.get("00000000-0000-4000-8000-000000000000") is None
    record.agent_state["product_id"] = "mutated-before-save"
    record.history.append({"role": "user", "content": "ghost"})
    still = store.get(record.session_id)
    assert still.agent_state == _SESSMIRROR_TRIO
    assert still.history == []


def test_sessmirror_inmemory_save_exact_increment_conflicts_and_no_guard():
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.created_at = "CREATED-SENTINEL"
    record.updated_at = "STALE-SENTINEL"
    record.agent_state["product_id"] = "fone-xyz"
    record.agent_state["extra"] = {"n": 1}
    record.history.append({"role": "user", "content": "first"})
    saved = store.save(record)
    assert saved.version == 1 and type(saved.version) is int
    assert saved.created_at == "CREATED-SENTINEL"
    assert saved.updated_at != "STALE-SENTINEL"
    assert saved.updated_at.endswith("+00:00")
    assert saved.lock is record.lock
    fetched = store.get(record.session_id)
    assert fetched.version == 1
    assert fetched.updated_at == saved.updated_at
    assert fetched.lock is record.lock
    saved.agent_state["extra"]["n"] = 99
    saved.history.append({"role": "user", "content": "ghost"})
    assert store.get(record.session_id).agent_state["extra"] == {"n": 1}
    assert store.get(record.session_id).history == [
        {"role": "user", "content": "first"}
    ]
    second = store.save(store.get(record.session_id))
    assert second.version == 2
    copy_a = store.get(record.session_id)
    copy_b = store.get(record.session_id)
    copy_a.agent_state["product_id"] = "writer-a"
    assert store.save(copy_a).version == 3
    copy_b.agent_state["product_id"] = "writer-b"
    with pytest.raises(_SessMirrorConflict) as excinfo:
        store.save(copy_b)
    assert str(excinfo.value) == "stale session version"
    assert store.get(record.session_id).agent_state["product_id"] == "writer-a"
    missing = SessionRecord(owner_sub="user-a", session_id="missing-sess-id")
    with pytest.raises(_SessMirrorConflict) as missing_info:
        store.save(missing)
    assert str(missing_info.value) == "stale session version"
    huge = store.get(record.session_id)
    huge.history.append({"role": "user", "content": "x" * 400_000})
    assert store.save(huge).version == 4


def test_sessmirror_dynamo_key_init_and_conditional_classification():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    assert store._table is table
    assert _SessMirrorDynamoStore._key("abc-123") == {
        "pk": "SESSION#abc-123",
        "sk": "SESSION",
    }
    assert _SessMirrorDynamoStore._key("") == {"pk": "SESSION#", "sk": "SESSION"}
    assert _SessMirrorDynamoStore._is_conditional_failure(
        _sessmirror_conditional()
    ) is True
    assert _SessMirrorDynamoStore._is_conditional_failure(
        _sessmirror_conditional("PutItem")
    ) is True
    for response in (
        {"Error": {"Code": "ValidationException", "Message": "bad"}},
        {"Error": {"Code": "conditionalcheckfailedexception"}},
        {"Error": {"Code": "ConditionalCheckFailedException "}},
        {"Error": {}},
        {"Error": {"Message": "no code"}},
        {"Error": {"Code": None}},
        {},
        {"Other": {"Code": "ConditionalCheckFailedException"}},
    ):
        error = _SessMirrorClientError(response, "UpdateItem")
        assert _SessMirrorDynamoStore._is_conditional_failure(error) is False


def test_sessmirror_dynamo_create_exact_wire_and_get_defaults():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    assert record.owner_sub == "user-a"
    assert record.agent_state == _SESSMIRROR_TRIO
    assert record.history == []
    assert record.version == 0 and type(record.version) is int
    assert record.created_at and record.created_at.endswith("+00:00")
    assert record.created_at == record.updated_at
    assert record.lock is not None
    assert len(table.put_calls) == 1
    put = table.put_calls[0]
    assert put["ConditionExpression"] == "attribute_not_exists(pk)"
    item = put["Item"]
    assert set(item) == {
        "pk", "sk", "schema_version", "session_id", "owner_sub",
        "agent_state", "history", "title", "starred", "version",
        "created_at", "updated_at",
    }
    assert item["title"] is None
    assert item["starred"] is False
    assert item["pk"] == f"SESSION#{record.session_id}"
    assert item["sk"] == "SESSION"
    assert item["schema_version"] == Decimal(1)
    assert isinstance(item["schema_version"], Decimal)
    assert item["session_id"] == record.session_id
    assert item["owner_sub"] == "user-a"
    assert item["agent_state"] == _SESSMIRROR_TRIO
    assert item["history"] == []
    assert item["version"] == Decimal(0)
    assert isinstance(item["version"], Decimal)
    assert item["created_at"] == record.created_at
    assert item["updated_at"] == record.updated_at
    fetched = store.get(record.session_id)
    assert fetched.owner_sub == "user-a"
    assert fetched.agent_state == _SESSMIRROR_TRIO
    assert fetched.history == []
    assert fetched.version == 0 and type(fetched.version) is int
    assert fetched.session_id == record.session_id
    assert fetched.created_at == record.created_at
    assert fetched.updated_at == record.updated_at
    assert fetched.lock is not None and fetched.lock is not record.lock
    assert table.get_calls == [
        {
            "Key": {"pk": f"SESSION#{record.session_id}", "sk": "SESSION"},
            "ConsistentRead": True,
        }
    ]
    assert table.get_calls[0]["ConsistentRead"] is True
    assert store.get("00000000-0000-4000-8000-000000000000") is None
    record.agent_state["product_id"] = "mutated-before-save"
    record.history.append({"role": "user", "content": "ghost"})
    assert store.get(record.session_id).agent_state == _SESSMIRROR_TRIO
    assert store.get(record.session_id).history == []


@pytest.mark.parametrize(
    "code",
    ["ValidationException", "conditionalcheckfailedexception"],
)
def test_sessmirror_dynamo_create_nonconditional_propagates_once(code):
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    other = _sessmirror_error(code, "PutItem")
    table.fail_put_with(other)
    with pytest.raises(_SessMirrorClientError) as excinfo:
        store.create("user-a")
    assert excinfo.value is other
    assert len(table.put_calls) == 1


def test_sessmirror_dynamo_create_retry_then_contention_exact_counts():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    table.fail_put_with(_sessmirror_conditional("PutItem"))
    table.fail_put_with(_sessmirror_conditional("PutItem"))
    record = store.create("user-a")
    assert record.version == 0
    assert len(table.put_calls) == 3
    pks = [call["Item"]["pk"] for call in table.put_calls]
    assert len(set(pks)) == 3
    assert record.session_id == pks[-1].removeprefix("SESSION#")
    for call in table.put_calls:
        assert call["ConditionExpression"] == "attribute_not_exists(pk)"
        assert call["Item"]["schema_version"] == Decimal(1)
        assert call["Item"]["version"] == Decimal(0)
        assert call["Item"]["created_at"].endswith("+00:00")
        assert call["Item"]["created_at"] == call["Item"]["updated_at"]
    fresh_table = _SessMirrorTable()
    fresh_store = _SessMirrorDynamoStore(fresh_table)
    for _ in range(3):
        fresh_table.fail_put_with(_sessmirror_conditional("PutItem"))
    with pytest.raises(RuntimeError) as excinfo:
        fresh_store.create("user-a")
    assert str(excinfo.value) == "session create contention"
    assert len(fresh_table.put_calls) == 3


def test_sessmirror_dynamo_save_exact_wire_increment_and_cas():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    created_at = record.created_at
    record.agent_state.update(
        {
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": "PRIMEIRA30",
            "score": 1,
            "ratio": 1.5,
            "flag": True,
            "nested": {"n": 2},
        }
    )
    record.history.append({"role": "user", "content": "hi", "n": 3})
    record.updated_at = "STALE-SENTINEL"
    saved = store.save(record)
    assert saved.version == 1 and type(saved.version) is int
    assert saved.created_at == created_at
    assert saved.updated_at != "STALE-SENTINEL"
    assert saved.updated_at.endswith("+00:00")
    assert saved.lock is not record.lock
    assert saved.lock is not None
    assert saved.lock.acquire(blocking=False) is True
    saved.lock.release()
    assert saved.agent_state["score"] == 1
    assert len(table.update_calls) == 1
    update = table.update_calls[0]
    assert update["Key"] == {
        "pk": f"SESSION#{record.session_id}",
        "sk": "SESSION",
    }
    assert update["UpdateExpression"] == _SESSMIRROR_UPDATE
    assert update["ConditionExpression"] == "version = :oldv"
    values = update["ExpressionAttributeValues"]
    assert set(values) == {":as", ":hist", ":title", ":starred", ":newv", ":oldv", ":ts"}
    assert values[":newv"] == Decimal(1) and isinstance(values[":newv"], Decimal)
    assert values[":oldv"] == Decimal(0) and isinstance(values[":oldv"], Decimal)
    assert values[":ts"] == saved.updated_at
    assert values[":as"]["score"] == Decimal(1)
    assert isinstance(values[":as"]["score"], Decimal)
    assert values[":as"]["ratio"] == Decimal("1.5")
    assert values[":as"]["flag"] is True
    assert values[":as"]["nested"] == {"n": Decimal(2)}
    assert values[":hist"] == [
        {"role": "user", "content": "hi", "n": Decimal(3)}
    ]
    fetched = store.get(record.session_id)
    assert fetched.version == 1 and type(fetched.version) is int
    assert fetched.agent_state["score"] == 1.0
    assert type(fetched.agent_state["score"]) is float
    assert fetched.agent_state["flag"] is True
    assert fetched.agent_state["nested"] == {"n": 2.0}
    assert fetched.updated_at == saved.updated_at
    assert store.save(fetched).version == 2
    copy_a = store.get(record.session_id)
    copy_b = store.get(record.session_id)
    copy_a.agent_state["product_id"] = "writer-a"
    assert store.save(copy_a).version == 3
    copy_b.agent_state["product_id"] = "writer-b"
    with pytest.raises(_SessMirrorConflict) as excinfo:
        store.save(copy_b)
    assert str(excinfo.value) == "stale session version"
    stored = store.get(record.session_id)
    assert stored.agent_state["product_id"] == "writer-a"
    assert stored.version == 3


@pytest.mark.parametrize(
    "code", ["ValidationException", "conditionalcheckfailedexception"]
)
def test_sessmirror_dynamo_save_nonconditional_propagates_client_error(code):
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    other = _sessmirror_error(code)
    table.fail_update_with(other)
    with pytest.raises(_SessMirrorClientError) as excinfo:
        store.save(record)
    assert excinfo.value is other


def test_sessmirror_dynamo_save_conditional_maps_to_conflict_exact():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    table.fail_update_with(_sessmirror_conditional())
    with pytest.raises(_SessMirrorConflict) as excinfo:
        store.save(record)
    assert str(excinfo.value) == "stale session version"


def test_sessmirror_dynamo_save_deepcopies_mutable_leaves_byref():
    table = _SessMirrorByRefTable()
    store = _SessMirrorDynamoStore(table)
    record = SessionRecord(
        owner_sub="user-a",
        session_id="byref-sess",
        agent_state={
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": None,
            "labels": {"srv"},
            "nested": {"n": [1]},
        },
        history=[
            {
                "role": "user",
                "content": "hi",
                "meta": {"tags": ["t"]},
                "labels": {"srv-h"},
            }
        ],
        version=0,
        created_at="CREATED",
        updated_at="UPDATED",
    )
    store.save(record)
    record.agent_state["labels"].add("evil")
    record.agent_state["nested"]["n"].append(99)
    record.history[0]["meta"]["tags"].append("evil")
    record.history[0]["labels"].add("evil")
    values = table.update_calls[0]["ExpressionAttributeValues"]
    assert values[":as"]["labels"] == {"srv"}
    assert values[":as"]["nested"] == {"n": [Decimal(1)]}
    assert values[":hist"][0]["meta"]["tags"] == ["t"]
    assert values[":hist"][0]["labels"] == {"srv-h"}


def test_sessmirror_dynamo_partial_items_defaults_and_schema_gate():
    table = _SessMirrorTable()
    table.seed(
        {
            "pk": "SESSION#s1", "sk": "SESSION",
            "session_id": "s1", "owner_sub": "user-a",
        }
    )
    table.seed(
        {
            "pk": "SESSION#s2", "sk": "SESSION",
            "session_id": "s2", "owner_sub": "user-a",
            "agent_state": "not-a-dict", "history": "not-a-list",
            "version": Decimal(0),
        }
    )
    table.seed(
        {
            "pk": "SESSION#s3", "sk": "SESSION",
            "session_id": "s3", "owner_sub": "user-a",
            "agent_state": {
                "product_id": "fone-xyz",
                "score": Decimal("1.5"),
                "extra": Decimal(2),
                "flag": True,
                "nested": {"d": Decimal("0.25")},
            },
            "history": [{"role": "user", "content": "hi", "n": Decimal(3)}],
            "version": Decimal(4),
            "created_at": "2026-12-14T00:00:00+00:00",
            "updated_at": "2026-12-14T00:01:00+00:00",
        }
    )
    table.seed(
        {
            "pk": "SESSION#arg-id", "sk": "SESSION",
            "session_id": "stored-id",
        }
    )
    table.seed({"pk": "SESSION#s5", "sk": "SESSION", "owner_sub": "user-a"})
    table.seed(
        {
            "pk": "SESSION#s6", "sk": "SESSION",
            "schema_version": Decimal(1),
            "session_id": "s6", "owner_sub": "user-a",
        }
    )
    table.seed(
        {
            "pk": "SESSION#s7", "sk": "SESSION",
            "schema_version": Decimal(2),
            "session_id": "s7", "owner_sub": "user-a",
        }
    )
    store = _SessMirrorDynamoStore(table)
    first = store.get("s1")
    assert first.agent_state == _SESSMIRROR_TRIO
    assert first.history == []
    assert first.version == 0 and type(first.version) is int
    assert first.created_at == "" and first.updated_at == ""
    assert table.get_calls[0] == {
        "Key": {"pk": "SESSION#s1", "sk": "SESSION"},
        "ConsistentRead": True,
    }
    second = store.get("s2")
    assert second.agent_state == _SESSMIRROR_TRIO
    assert second.history == []
    assert second.version == 0
    third = store.get("s3")
    assert third.agent_state == {
        "product_id": "fone-xyz",
        "locked_store": None,
        "coupon_code": None,
        "score": 1.5,
        "extra": 2.0,
        "flag": True,
        "nested": {"d": 0.25},
    }
    assert type(third.agent_state["score"]) is float
    assert third.agent_state["flag"] is True
    assert third.history == [{"role": "user", "content": "hi", "n": 3.0}]
    assert third.version == 4 and type(third.version) is int
    assert third.created_at == "2026-12-14T00:00:00+00:00"
    assert third.updated_at == "2026-12-14T00:01:00+00:00"
    mismatched = store.get("arg-id")
    assert mismatched.session_id == "stored-id"
    assert mismatched.owner_sub == ""
    assert store.get("s5").session_id == "s5"
    assert store.get("s6").session_id == "s6"
    with pytest.raises(ValueError) as excinfo:
        store.get("s7")
    assert str(excinfo.value) == "unsupported session schema_version"


@pytest.mark.parametrize("response", [None, [], "raw", 7, {}, {"Item": None}])
def test_sessmirror_dynamo_get_non_item_responses_are_none(response):
    table = _SessMirrorTable()
    table.get_responses.append(response)
    store = _SessMirrorDynamoStore(table)
    assert store.get("some-sess") is None
    assert table.get_calls == [
        {
            "Key": {"pk": "SESSION#some-sess", "sk": "SESSION"},
            "ConsistentRead": True,
        }
    ]


def test_sessmirror_item_helpers_direct_defaults_and_conversions():
    assert _sessmirror_state_from({}) == _SESSMIRROR_TRIO
    for raw in (None, "text", 42, 1.5, True, ["x"]):
        assert _sessmirror_state_from({"agent_state": raw}) == _SESSMIRROR_TRIO
    partial = _sessmirror_state_from(
        {"agent_state": {"product_id": "fone-xyz"}}
    )
    assert partial == {
        "product_id": "fone-xyz",
        "locked_store": None,
        "coupon_code": None,
    }
    rich = _sessmirror_state_from(
        {
            "agent_state": {
                "product_id": "p",
                "score": Decimal("1.5"),
                "count": Decimal(3),
                "flag": False,
                "nested": {"d": Decimal("0.25"), "keep": "yes"},
            }
        }
    )
    assert rich == {
        "product_id": "p",
        "locked_store": None,
        "coupon_code": None,
        "score": 1.5,
        "count": 3.0,
        "flag": False,
        "nested": {"d": 0.25, "keep": "yes"},
    }
    assert type(rich["count"]) is float
    assert rich["flag"] is False
    assert _sessmirror_history_from({}) == []
    for raw in (None, "text", 42, {}, True):
        assert _sessmirror_history_from({"history": raw}) == []
    assert _sessmirror_history_from({"history": []}) == []
    converted = _sessmirror_history_from(
        {
            "history": [
                {"role": "user", "n": Decimal(3), "ok": True,
                 "nested": [Decimal("0.5")]}
            ]
        }
    )
    assert converted == [
        {"role": "user", "n": 3.0, "ok": True, "nested": [0.5]}
    ]
    assert type(converted[0]["n"]) is float
    assert _sessmirror_version_from({}) == 0
    assert _sessmirror_version_from({"version": None}) == 0
    assert _sessmirror_version_from({"version": Decimal(0)}) == 0
    versioned = _sessmirror_version_from({"version": Decimal(4)})
    assert versioned == 4 and type(versioned) is int
    assert _sessmirror_version_from({"version": 7}) == 7


def test_sessmirror_session_from_item_full_sentinels_and_fallbacks():
    item = {
        "schema_version": Decimal(1),
        "owner_sub": "OWNER-SENTINEL",
        "session_id": "STORED-SID",
        "agent_state": {"product_id": "fone-xyz", "extra": Decimal(2)},
        "history": [{"role": "user", "content": "hi"}],
        "version": Decimal(9),
        "created_at": "CREATED-SENTINEL",
        "updated_at": "UPDATED-SENTINEL",
    }
    record = _sessmirror_from_item(item, "arg-sid")
    assert record.owner_sub == "OWNER-SENTINEL"
    assert record.session_id == "STORED-SID"
    assert record.agent_state == {
        "product_id": "fone-xyz",
        "locked_store": None,
        "coupon_code": None,
        "extra": 2.0,
    }
    assert record.history == [{"role": "user", "content": "hi"}]
    assert record.version == 9 and type(record.version) is int
    assert record.created_at == "CREATED-SENTINEL"
    assert record.updated_at == "UPDATED-SENTINEL"
    assert record.lock is not None
    assert record.lock.acquire(blocking=False) is True
    record.lock.release()
    again = _sessmirror_from_item(item, "arg-sid")
    assert again.lock is not record.lock
    minimal = _sessmirror_from_item({}, "arg-only")
    assert minimal.owner_sub == ""
    assert minimal.session_id == "arg-only"
    assert minimal.agent_state == _SESSMIRROR_TRIO
    assert minimal.history == []
    assert minimal.version == 0
    assert minimal.created_at == "" and minimal.updated_at == ""
    falsy = _sessmirror_from_item(
        {"owner_sub": None, "session_id": "", "created_at": None,
         "updated_at": ""},
        "fallback-sid",
    )
    assert falsy.owner_sub == ""
    assert falsy.session_id == "fallback-sid"
    assert falsy.created_at == "" and falsy.updated_at == ""
    with pytest.raises(ValueError) as excinfo:
        _sessmirror_from_item({"schema_version": Decimal(2)}, "s2")
    assert str(excinfo.value) == "unsupported session schema_version"


def test_sessmirror_dynamo_size_guard_exact_boundary_zero_writes():
    assert _SESSMIRROR_GUARD == 350_000
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    base = _sessmirror_serialized_len(
        record.agent_state, [{"role": "user", "content": ""}]
    )
    record.history = [{"role": "user", "content": "x" * (350_000 - base)}]
    assert _sessmirror_serialized_len(
        record.agent_state, record.history
    ) == 350_000
    assert store.save(record).version == 1
    over = store.get(record.session_id)
    over.history[0]["content"] += "x"
    assert _sessmirror_serialized_len(
        over.agent_state, over.history
    ) == 350_001
    writes_before = len(table.put_calls) + len(table.update_calls)
    with pytest.raises(_SessMirrorTooLarge) as excinfo:
        store.save(over)
    assert str(excinfo.value) == "session item too large"
    assert len(table.put_calls) + len(table.update_calls) == writes_before
    stored = store.get(record.session_id)
    assert _sessmirror_serialized_len(
        stored.agent_state, stored.history
    ) == 350_000


def test_sessmirror_dynamo_unicode_clarification_and_snapshot_isolation():
    table = _SessMirrorTable()
    store = _SessMirrorDynamoStore(table)
    record = store.create("user-a")
    record.agent_state["coupon_code"] = None
    record.history = [
        {
            "role": "user",
            "content": "olá, quero comprar um fone — ação",
            "meta": {"tags": ["br"]},
        },
        {
            "role": "assistant",
            "content": "ok",
            "status": "clarification",
            "clarification": None,
        },
    ]
    saved = store.save(record)
    fetched = store.get(record.session_id)
    assert fetched.history[0]["content"] == "olá, quero comprar um fone — ação"
    assert fetched.history[1]["status"] == "clarification"
    assert fetched.history[1]["clarification"] is None
    assert fetched.version == 1 and type(fetched.version) is int
    saved.history[0]["meta"]["tags"].append("evil")
    saved.agent_state["product_id"] = "evil"
    again = store.get(record.session_id)
    assert again.history[0]["meta"]["tags"] == ["br"]
    assert again.agent_state["product_id"] is None
    fetched.history[0]["content"] = "mutated"
    assert store.get(record.session_id).history[0]["content"] == (
        "olá, quero comprar um fone — ação"
    )


def test_sessmirror_resolve_via_injected_client_identity():
    client_table = object()
    resolved = _sessmirror_resolve_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=client_table
    )
    assert isinstance(resolved, _SessMirrorDynamoStore)
    assert resolved._table is client_table


def test_sessmirror_resolve_precedence_fallbacks_and_unknown(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    calls = []
    sentinel = object()

    def fake_factory(env, dynamo_client, table_name):
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    injected = object()
    assert (
        _sessmirror_resolve_store(
            injected, ledger=object(), environ={"LEDGER_BACKEND": "bogus"}
        )
        is injected
    )
    assert calls == []
    memory_under_dynamo = _sessmirror_resolve_store(
        None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}
    )
    assert isinstance(memory_under_dynamo, InMemorySessionStore)
    assert calls == []
    for environ in ({}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}):
        assert isinstance(
            _sessmirror_resolve_store(None, environ=environ),
            InMemorySessionStore,
        )
    assert calls == []
    table = object()
    shared = _sessmirror_resolve_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(shared, _SessMirrorDynamoStore)
    assert shared._table is table
    assert calls == []
    custom_env = {
        "LEDGER_BACKEND": "dynamo",
        "DYNAMODB_TASK_LEDGER_TABLE": "custom-ledger",
    }
    fallback = _sessmirror_resolve_store(None, environ=custom_env)
    assert isinstance(fallback, _SessMirrorDynamoStore)
    assert fallback._table is sentinel
    assert calls == [(custom_env, None, "custom-ledger")]
    assert calls[0][0] is custom_env
    calls.clear()
    default_env = {"LEDGER_BACKEND": "dynamo"}
    defaulted = _sessmirror_resolve_store(None, environ=default_env)
    assert defaulted._table is sentinel
    assert calls == [(default_env, None, "task-ledger")]
    calls.clear()
    client_sentinel = object()
    via_client = _sessmirror_resolve_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=client_sentinel
    )
    assert isinstance(via_client, _SessMirrorDynamoStore)
    assert via_client._table is sentinel
    assert calls == [(default_env, client_sentinel, "task-ledger")]
    assert calls[0][1] is client_sentinel
    calls.clear()
    with pytest.raises(ValueError) as excinfo:
        _sessmirror_resolve_store(None, environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    assert calls == []


def test_sessmirror_resolve_environ_wins_over_process_env(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    assert isinstance(
        _sessmirror_resolve_store(None, environ={"LEDGER_BACKEND": "memory"}),
        InMemorySessionStore,
    )
    monkeypatch.setenv("LEDGER_BACKEND", "memory")
    client_table = object()
    resolved = _sessmirror_resolve_store(
        None,
        environ={"LEDGER_BACKEND": "dynamo"},
        dynamo_client=client_table,
    )
    assert isinstance(resolved, _SessMirrorDynamoStore)
    assert resolved._table is client_table
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    assert isinstance(_sessmirror_resolve_store(None), InMemorySessionStore)


def test_sessmirror_session_unavailable_and_log_exact(caplog):
    caplog.clear()
    with caplog.at_level(_sessmirror_logging.WARNING, logger="buyer_api.main"):
        assert _sessmirror_log_unavailable() is None
    records = [r for r in caplog.records if r.name == "buyer_api.main"]
    assert [r.getMessage() for r in records] == ["session unavailable"]
    assert records[0].levelno == _sessmirror_logging.WARNING
    caplog.clear()
    with caplog.at_level(_sessmirror_logging.WARNING, logger="buyer_api.main"):
        exc = _sessmirror_unavailable()
    assert isinstance(exc, HTTPException)
    assert exc.status_code == 500
    assert exc.detail == "Session unavailable"
    records = [r for r in caplog.records if r.name == "buyer_api.main"]
    assert [r.getMessage() for r in records] == ["session unavailable"]


def _sessmirror_persist_record(session_id="persist-sess"):
    return SessionRecord(
        owner_sub="user-a",
        session_id=session_id,
        agent_state={
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": "PRIMEIRA30",
            "nested": {"n": [1]},
        },
        history=[{"role": "user", "content": "buy"}],
        version=2,
        created_at="CREATED",
        updated_at="UPDATED",
    )


def test_sessmirror_persist_first_save_success_no_get():
    record = _sessmirror_persist_record()
    store = _SessMirrorDirectStore()
    user_entry = {"role": "user", "content": "buy"}
    assistant_entry = {"role": "assistant", "content": "ok"}
    assert (
        _sessmirror_persist(store, record, user_entry, assistant_entry) is None
    )
    assert len(store.save_args) == 1 and store.save_args[0] is record
    assert store.get_args == []


def test_sessmirror_persist_conflict_retry_wholesale_deepcopy_semantics():
    record = _sessmirror_persist_record()
    fresh = SessionRecord(
        owner_sub="user-a",
        session_id="persist-sess",
        agent_state={
            "product_id": "stale",
            "locked_store": None,
            "coupon_code": None,
            "extra_fresh": 1,
        },
        history=[{"role": "user", "content": "earlier"}],
        version=3,
        created_at="CREATED",
        updated_at="FRESH-UPDATED",
    )
    store = _SessMirrorDirectStore(
        fresh=fresh, save_errors=[_SessMirrorConflict("conflict-secret")]
    )
    user_entry = {
        "role": "user", "content": "buy", "meta": {"tags": ["t1"]}
    }
    assistant_entry = {
        "role": "assistant", "content": "ok", "meta": {"tags": ["t2"]}
    }
    _sessmirror_persist(store, record, user_entry, assistant_entry)
    assert store.get_args == ["persist-sess"]
    assert len(store.save_args) == 2
    assert store.save_args[0] is record
    assert store.save_args[1] is fresh
    assert fresh.agent_state == record.agent_state
    assert "extra_fresh" not in fresh.agent_state
    assert fresh.agent_state is not record.agent_state
    assert fresh.history == [
        {"role": "user", "content": "earlier"},
        {"role": "user", "content": "buy", "meta": {"tags": ["t1"]}},
        {"role": "assistant", "content": "ok", "meta": {"tags": ["t2"]}},
    ]
    assert fresh.history[1] is not user_entry
    assert fresh.history[2] is not assistant_entry
    record.agent_state["nested"]["n"].append(99)
    user_entry["meta"]["tags"].append("evil")
    assistant_entry["meta"]["tags"].append("evil")
    assert fresh.agent_state["nested"]["n"] == [1]
    assert fresh.history[1]["meta"]["tags"] == ["t1"]
    assert fresh.history[2]["meta"]["tags"] == ["t2"]


@pytest.mark.parametrize(
    "first_error",
    [
        RuntimeError("first-secret"),
        _SessMirrorTooLarge("big-secret"),
        ValueError("bad-secret"),
    ],
)
def test_sessmirror_persist_first_nonconflict_maps_500_no_retry(first_error):
    record = _sessmirror_persist_record()
    store = _SessMirrorDirectStore(save_errors=[first_error])
    with pytest.raises(HTTPException) as excinfo:
        _sessmirror_persist(
            store, record, {"role": "user"}, {"role": "assistant"}
        )
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Session unavailable"
    assert str(first_error) not in excinfo.value.detail
    assert len(store.save_args) == 1
    assert store.get_args == []


def test_sessmirror_persist_retry_get_fault_and_missing_map_500():
    record = _sessmirror_persist_record()
    raising = _SessMirrorDirectStore(
        save_errors=[_SessMirrorConflict("conflict")],
        get_error=ValueError("schema-secret"),
    )
    with pytest.raises(HTTPException) as excinfo:
        _sessmirror_persist(
            raising, record, {"role": "user"}, {"role": "assistant"}
        )
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Session unavailable"
    assert "schema-secret" not in excinfo.value.detail
    assert raising.get_args == ["persist-sess"]
    assert len(raising.save_args) == 1
    missing = _SessMirrorDirectStore(
        fresh=None, save_errors=[_SessMirrorConflict("conflict")]
    )
    with pytest.raises(HTTPException) as missing_info:
        _sessmirror_persist(
            missing, record, {"role": "user"}, {"role": "assistant"}
        )
    assert missing_info.value.status_code == 500
    assert missing_info.value.detail == "Session unavailable"
    assert missing.get_args == ["persist-sess"]
    assert len(missing.save_args) == 1


@pytest.mark.parametrize(
    "second_error",
    [
        _SessMirrorConflict("again-secret"),
        _SessMirrorTooLarge("retry-big-secret"),
        RuntimeError("retry-boom-secret"),
    ],
)
def test_sessmirror_persist_second_save_fault_maps_500(second_error):
    record = _sessmirror_persist_record()
    fresh = SessionRecord(
        owner_sub="user-a", session_id="persist-sess", version=3
    )
    store = _SessMirrorDirectStore(
        fresh=fresh,
        save_errors=[_SessMirrorConflict("conflict"), second_error],
    )
    with pytest.raises(HTTPException) as excinfo:
        _sessmirror_persist(
            store, record, {"role": "user"}, {"role": "assistant"}
        )
    assert excinfo.value.status_code == 500
    assert excinfo.value.detail == "Session unavailable"
    assert str(second_error) not in excinfo.value.detail
    assert len(store.save_args) == 2
    assert store.save_args[1] is fresh


def test_sessmirror_http_conflict_once_persists_trio_and_history():
    inner = InMemorySessionStore()
    store = _SessMirrorScriptedStore(
        inner, [_SessMirrorConflict("conflict-secret")]
    )
    runner = ChatMirrorRunner()
    runner.during_turn = lambda request: request.agent_state.update(
        {"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    client = _sessmirror_http_client(store, runner)
    response = client.post(
        "/chat", json={"message": "buy"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    assert store.save_calls == 2
    record = inner.get(response.json()["session_id"])
    assert record.agent_state["product_id"] == "fone-xyz"
    assert record.agent_state["locked_store"] == "libre_store"
    assert [entry["role"] for entry in record.history] == ["user", "assistant"]
    assert record.history[0] == {"role": "user", "content": "buy"}
    assert record.history[1]["content"] == "ok"


def test_sessmirror_http_double_conflict_generic_500_no_leak():
    inner = InMemorySessionStore()
    store = _SessMirrorScriptedStore(
        inner,
        [
            _SessMirrorConflict("conflict-secret"),
            _SessMirrorConflict("again-secret"),
        ],
    )
    client = _sessmirror_http_client(store, ChatMirrorRunner())
    response = client.post(
        "/chat", json={"message": "buy"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "conflict-secret" not in response.text
    assert "again-secret" not in response.text
    assert store.save_calls == 2


def test_sessmirror_http_nonconflict_first_save_500_no_retry():
    inner = InMemorySessionStore()
    store = _SessMirrorScriptedStore(
        inner, [_SessMirrorTooLarge("toolarge-secret")]
    )
    client = _sessmirror_http_client(store, ChatMirrorRunner())
    response = client.post(
        "/chat", json={"message": "buy"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "toolarge-secret" not in response.text
    assert store.save_calls == 1


def test_sessmirror_http_missing_fresh_on_retry_500():
    inner = InMemorySessionStore()
    store = _SessMirrorScriptedStore(
        inner,
        [_SessMirrorConflict("conflict-secret")],
        fresh_missing=True,
    )
    client = _sessmirror_http_client(store, ChatMirrorRunner())
    response = client.post(
        "/chat", json={"message": "buy"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "conflict-secret" not in response.text
    assert store.save_calls == 1
    assert len(store.get_args) == 1
    assert isinstance(store.get_args[0], str) and store.get_args[0]


def test_sessmirror_http_schema_unsupported_500_no_runner():
    table = _SessMirrorTable()
    table.seed(
        {
            "pk": "SESSION#fixed-sess", "sk": "SESSION",
            "schema_version": Decimal(2),
            "session_id": "fixed-sess", "owner_sub": "user-a",
        }
    )
    runner = ChatMirrorRunner()
    client = _sessmirror_http_client(_SessMirrorDynamoStore(table), runner)
    response = client.post(
        "/chat",
        json={"session_id": "fixed-sess", "message": "hi"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "unsupported" not in response.text
    assert runner.requests == []


def test_sessmirror_http_dynamo_too_large_500_zero_session_updates():
    table = _SessMirrorTable()
    runner = ChatMirrorRunner()

    def blow_up(request):
        request.agent_state["blob"] = "x" * 400_000

    runner.during_turn = blow_up
    client = _sessmirror_http_client(_SessMirrorDynamoStore(table), runner)
    response = client.post(
        "/chat", json={"message": "buy"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert table.update_calls == []
    assert len(table.put_calls) == 1


class _SessMirrorCombinedTable(_LedgerCompFake):
    """Ledger fake + SESSION put/update + TRACE put/scan on one table."""

    def __init__(self):
        super().__init__(name="task-ledger")
        self.session_put_calls = []
        self.trace_put_calls = []
        self._sess_put_errors = []

    def fail_session_put(self, error):
        self._sess_put_errors.append(error)

    def put_item(self, **kwargs):
        item = kwargs["Item"]
        if item.get("sk") == "SESSION":
            with self._lock:
                self.session_put_calls.append(copy.deepcopy(kwargs))
                assert (
                    kwargs.get("ConditionExpression")
                    == "attribute_not_exists(pk)"
                )
                if self._sess_put_errors:
                    raise self._sess_put_errors.pop(0)
                key = (self.name, item["pk"], item["sk"])
                if key in self._items:
                    raise _sessmirror_conditional("PutItem")
                self._items[key] = copy.deepcopy(item)
                return {}
        with self._lock:
            self.trace_put_calls.append(copy.deepcopy(kwargs))
            self._items[(self.name, item["pk"], item["sk"])] = copy.deepcopy(
                item
            )
            return {}

    def update_item(self, **kwargs):
        if kwargs.get("UpdateExpression") == _SESSMIRROR_UPDATE:
            with self._lock:
                assert kwargs.get("ConditionExpression") == "version = :oldv"
                values = kwargs["ExpressionAttributeValues"]
                key = (
                    self.name,
                    kwargs["Key"]["pk"],
                    kwargs["Key"]["sk"],
                )
                item = self._items.get(key)
                if item is None or item.get("version") != values[":oldv"]:
                    raise _sessmirror_conditional()
                item["agent_state"] = copy.deepcopy(values[":as"])
                item["history"] = copy.deepcopy(values[":hist"])
                item["title"] = copy.deepcopy(values[":title"])
                item["starred"] = copy.deepcopy(values[":starred"])
                item["version"] = values[":newv"]
                item["updated_at"] = values[":ts"]
                return {"Attributes": copy.deepcopy(item)}
        return super().update_item(**kwargs)

    def scan(self, **kwargs):
        return {"Items": []}


def test_sessmirror_create_app_dynamo_env_reuses_shared_table_once(monkeypatch):
    import boto3

    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    monkeypatch.delenv("DYNAMODB_TASK_LEDGER_TABLE", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("DYNAMODB_ENDPOINT_URL", raising=False)
    combined = _SessMirrorCombinedTable()
    resource_calls = []
    table_calls = []

    class _Resource:
        def Table(self, name):
            table_calls.append(name)
            return combined

    def fake_resource(*args, **kwargs):
        resource_calls.append((args, kwargs))
        return _Resource()

    monkeypatch.setattr(boto3, "resource", fake_resource)
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        settings_store=InMemorySettingsStore(),
        turn_runner=ChatMirrorRunner(),
    )
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        "/chat", json={"message": "hi"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert response.status_code == 200, response.text
    assert table_calls == ["task-ledger"]
    assert resource_calls == [
        (("dynamodb",), {"region_name": None, "endpoint_url": None})
    ]
    session_items = [
        item for (_n, _pk, sk), item in combined._items.items()
        if sk == "SESSION"
    ]
    ledger_items = [
        item for (_n, _pk, sk), item in combined._items.items()
        if sk == "LEDGER"
    ]
    trace_items = [
        item for (_n, _pk, sk), item in combined._items.items()
        if sk == "TRACE"
    ]
    assert len(session_items) == 1
    assert session_items[0]["pk"] == (
        f"SESSION#{response.json()['session_id']}"
    )
    assert len(ledger_items) == 1
    assert len(trace_items) == 1
    assert len(combined.session_put_calls) == 1
    continued = client.post(
        "/chat",
        json={"session_id": response.json()["session_id"], "message": "again"},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert continued.status_code == 200, continued.text
    assert continued.json()["session_id"] == response.json()["session_id"]
    assert table_calls == ["task-ledger"]
    assert len(resource_calls) == 1


# ---------------------------------------------------------------------------
# Plan 69 session-persistence root mirror: GET /sessions(+{id}) own reads,
# GET /traces own scope, §D-C finalize enrichment, list_by_owner units.
# Mirrors apps/buyer-api/tests/test_session_reads.py over chatmirror_*
# seams; mutmut collects root tests/.
# ---------------------------------------------------------------------------
from buyer_api.stores import (
    SESSION_LIST_LIMIT as _SESSREAD_LIST_LIMIT,
)
from buyer_api.stores import (
    SESSION_LIST_MAX_SCAN_ITEMS as _SESSREAD_MAX_SCAN,
)


class _SessReadExplodingStore:
    """Session store whose reads fault with secret-bearing text."""

    def create(self, owner_sub):
        raise RuntimeError("sessread-boom-secret")

    def get(self, session_id):
        raise RuntimeError("sessread-boom-secret")

    def save(self, record):
        raise RuntimeError("sessread-boom-secret")

    def list_by_owner(self, owner_sub, *, limit):
        raise RuntimeError("sessread-boom-secret")


class _SessReadExplodingTraceStore:
    def record(self, trace):
        pass

    def list_traces(self, *, user_id, limit, session_id=None):
        raise RuntimeError("sessread-trace-secret")


def _sessread_client(session_store=None, trace_store=None, runner=None):
    app = buyer_create_app(
        verify_fn=chatmirror_verify,
        settings_store=InMemorySettingsStore(),
        session_store=InMemorySessionStore()
        if session_store is None
        else session_store,
        ledger=InMemoryLedger(),
        turn_runner=ChatMirrorRunner() if runner is None else runner,
        trace_store=ChatMirrorTraceStore()
        if trace_store is None
        else trace_store,
    )
    return TestClient(app, raise_server_exceptions=False)


def _sessread_seed(store, owner, session_id, history, updated_at):
    record = SessionRecord(
        owner_sub=owner,
        session_id=session_id,
        history=history,
        created_at="2026-12-14T09:00:00+00:00",
        updated_at=updated_at,
    )
    store._by_id[session_id] = record
    return record


def test_sessread_constants_pinned():
    assert _SESSREAD_LIST_LIMIT == 100
    assert _SESSREAD_MAX_SCAN == 10_000


def test_sessread_list_isolation_order_params_ignored():
    store = InMemorySessionStore()
    stamp = "2026-12-14T10:00:00+00:00"
    for session_id in ("sess-a", "sess-c", "sess-b"):
        _sessread_seed(store, "user-a", session_id, [], stamp)
    _sessread_seed(
        store,
        "user-a",
        "sess-new",
        [{"role": "user", "content": "  olá,\n quero   comprar "}],
        "2026-12-14T11:00:00+00:00",
    )
    _sessread_seed(store, "user-b", "sess-b1", [], "2026-12-14T12:00:00+00:00")
    client = _sessread_client(session_store=store)
    response = client.get(
        "/sessions",
        params={"user_id": "user-b", "limit": 1},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limit"] == 100
    assert body["count"] == 4
    assert [s["session_id"] for s in body["sessions"]] == [
        "sess-new",
        "sess-c",
        "sess-b",
        "sess-a",
    ]
    assert body["sessions"][0]["title"] == "olá, quero comprar"
    for summary in body["sessions"]:
        assert set(summary) == {"session_id", "title", "created_at", "updated_at", "starred"}
    assert "sess-b1" not in response.text
    assert client.get("/sessions").status_code == 401
    nosub = {"Authorization": "Bearer chatmirror-token-nosub"}
    assert client.get("/sessions", headers=nosub).status_code == 401


def test_sessread_list_exploding_store_generic_500_no_leak():
    client = _sessread_client(session_store=_SessReadExplodingStore())
    response = client.get("/sessions", headers=CHAT_MIRROR_AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "sessread-boom-secret" not in response.text


def test_sessread_detail_own_foreign_unknown_exploding():
    store = InMemorySessionStore()
    history = [
        {"role": "user", "content": "quero um fone"},
        {"role": "assistant", "content": "resposta antiga"},
    ]
    record = _sessread_seed(
        store, "user-a", "sess-own", history, "2026-12-14T10:00:00+00:00"
    )
    record.agent_state["product_id"] = "fone-xyz"
    client = _sessread_client(session_store=store)
    own = client.get("/sessions/sess-own", headers=CHAT_MIRROR_AUTH_A)
    assert own.status_code == 200, own.text
    body = own.json()
    assert set(body) == {
        "session_id",
        "title",
        "created_at",
        "updated_at",
        "agent_state",
        "history",
    }
    assert body["title"] == "quero um fone"
    assert body["agent_state"]["product_id"] == "fone-xyz"
    assert body["history"] == history

    foreign = client.get("/sessions/sess-own", headers=CHAT_MIRROR_AUTH_B)
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": "Session not accessible"}
    assert "quero um fone" not in foreign.text
    unknown = client.get("/sessions/sess-nope", headers=CHAT_MIRROR_AUTH_A)
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Session not found"}
    assert client.get("/sessions/sess-own").status_code == 401

    exploding = _sessread_client(session_store=_SessReadExplodingStore())
    fault = exploding.get("/sessions/sess-own", headers=CHAT_MIRROR_AUTH_A)
    assert fault.status_code == 500
    assert fault.json() == {"detail": "Session unavailable"}
    assert "sessread-boom-secret" not in fault.text


def test_sessread_enrichment_entry_matches_trace_payload():
    trace_store = ChatMirrorTraceStore()
    client = _sessread_client(trace_store=trace_store)
    created = client.post(
        "/chat", json={"message": "comprar"}, headers=CHAT_MIRROR_AUTH_A
    )
    assert created.status_code == 200, created.text
    body = created.json()
    detail = client.get(
        f"/sessions/{body['session_id']}", headers=CHAT_MIRROR_AUTH_A
    )
    assert detail.status_code == 200, detail.text
    history = detail.json()["history"]
    assert history[0] == {"role": "user", "content": "comprar"}
    assistant = history[1]
    assert assistant["task_id"] == body["task_id"]
    assert assistant["commits"] == [
        {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}
    ]
    assert assistant["blocked"] == [CHAT_MIRROR_BLOCKED]
    assert trace_store.recorded[0]["task_id"] == body["task_id"]
    assert trace_store.recorded[0]["commits"] == assistant["commits"]
    assert trace_store.recorded[0]["blocked"] == assistant["blocked"]


def test_sessread_own_traces_params_ignored_and_fault():
    trace_store = ChatMirrorTraceStore()
    trace_store.record(
        {
            "task_id": "task-a1",
            "user_id": "user-a",
            "created_at": "2026-12-13T10:00:00+00:00",
            "status": "completed",
            "cap_usdc": 0.05,
            "spend_total_usdc": 0.0,
            "commits": [],
            "blocked": [],
        }
    )
    trace_store.record(
        {
            "task_id": "task-b1",
            "user_id": "user-b",
            "created_at": "2026-12-13T11:00:00+00:00",
            "status": "completed",
            "cap_usdc": 0.05,
            "spend_total_usdc": 0.0,
            "commits": [],
            "blocked": [],
        }
    )
    client = _sessread_client(trace_store=trace_store)
    response = client.get(
        "/traces",
        params={"user_id": "user-b", "limit": 1},
        headers=CHAT_MIRROR_AUTH_A,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["limit"] == 20
    assert [t["task_id"] for t in body["traces"]] == ["task-a1"]
    assert client.get("/traces").status_code == 401

    exploding = _sessread_client(trace_store=_SessReadExplodingTraceStore())
    fault = exploding.get("/traces", headers=CHAT_MIRROR_AUTH_A)
    assert fault.status_code == 500
    assert fault.json() == {"detail": "Trace service unavailable"}
    assert "sessread-trace-secret" not in fault.text


def _sessread_item(session_id, owner_sub, updated_at, schema=1):
    return {
        "pk": f"SESSION#{session_id}",
        "sk": "SESSION",
        "schema_version": Decimal(schema),
        "session_id": session_id,
        "owner_sub": owner_sub,
        "agent_state": dict(_SESSMIRROR_TRIO),
        "history": [{"role": "user", "content": "hi"}],
        "version": Decimal(0),
        "created_at": "2026-12-14T09:00:00+00:00",
        "updated_at": updated_at,
    }


def test_sessread_list_by_owner_inmemory_parity():
    store = InMemorySessionStore()
    first = store.create("user-a")
    second = store.create("user-a")
    other = store.create("user-b")
    store._by_id[first.session_id].updated_at = "2026-12-14T10:00:00+00:00"
    store._by_id[second.session_id].updated_at = "2026-12-14T11:00:00+00:00"
    store._by_id[other.session_id].updated_at = "2026-12-14T12:00:00+00:00"
    listed = store.list_by_owner("user-a", limit=100)
    assert [r.session_id for r in listed] == [second.session_id, first.session_id]
    listed[0].agent_state["product_id"] = "mutated"
    listed[0].history.append({"role": "user", "content": "ghost"})
    assert store.get(second.session_id).agent_state == _SESSMIRROR_TRIO
    assert store.get(second.session_id).history == []
    assert store.list_by_owner("user-a", limit=0) == []
    assert store.list_by_owner("user-a", limit=-1) == []


def test_sessread_list_by_owner_dynamo_pagination_filters_budget(monkeypatch):
    table = _SessMirrorTable()
    table.page_size = 2
    table.seed(_sessread_item("s-old", "user-a", "2026-12-14T09:00:00+00:00"))
    # Other owner's future-schema item: filtered pre-conversion, no raise.
    table.seed(_sessread_item("s-future", "user-b", "2026-12-14T13:00:00+00:00", 2))
    table.seed(
        {"pk": "TASK#t1", "sk": "TRACE", "owner_sub": "user-a", "schema_version": Decimal(2)}
    )
    table.seed(_sessread_item("s-new", "user-a", "2026-12-14T11:00:00+00:00"))
    store = _SessMirrorDynamoStore(table)
    listed = store.list_by_owner("user-a", limit=100)
    assert [r.session_id for r in listed] == ["s-new", "s-old"]
    assert len(table.scan_calls) >= 2
    assert table.scan_calls[0] == {}
    assert "ExclusiveStartKey" in table.scan_calls[1]

    # Own future-schema item poisons the own list (ValueError out).
    table.seed(_sessread_item("s-own-future", "user-a", "2026-12-14T12:00:00+00:00", 2))
    with pytest.raises(ValueError, match="unsupported session schema_version"):
        store.list_by_owner("user-a", limit=100)

    # Budget exhaustion stops the scan and returns what was collected.
    monkeypatch.setattr("buyer_api.stores.SESSION_LIST_MAX_SCAN_ITEMS", 3)
    budget_table = _SessMirrorTable()
    budget_table.page_size = 2
    for index in range(5):
        budget_table.seed(
            _sessread_item(f"s-{index}", "user-a", f"2026-12-14T1{index}:00:00+00:00")
        )
    collected = _SessMirrorDynamoStore(budget_table).list_by_owner(
        "user-a", limit=100
    )
    assert len(budget_table.scan_calls) == 2
    assert [r.session_id for r in collected] == ["s-2", "s-1", "s-0"]


# ---------------------------------------------------------------------------
# Plan 69 mutation-hardening pins (gauntlet hardender): _session_title exact
# boundaries/selection, list_by_owner limit/lock/scan-call pins for both
# store impls, and _collect_session_scan_page fallback + budget counting.
# Direct white-box calls over the same seams the endpoint tests exercise.
# ---------------------------------------------------------------------------
from buyer_api.main import _session_title as _sesshard_title
from buyer_api.stores import _collect_session_scan_page as _sesshard_collect


def _sesshard_user(content):
    return {"role": "user", "content": content}


def test_sesshard_title_exact_boundaries():
    # 79/80 chars pass through unchanged; 81 truncates to [:79] + ellipsis.
    assert _sesshard_title([_sesshard_user("x" * 79)]) == "x" * 79
    assert _sesshard_title([_sesshard_user("x" * 80)]) == "x" * 80
    assert _sesshard_title([_sesshard_user("x" * 81)]) == "x" * 79 + "…"
    assert _sesshard_title([_sesshard_user("x" * 200)]) == "x" * 79 + "…"
    # Trailing spaces inside the [:79] slice are rstripped before ellipsis.
    assert _sesshard_title([_sesshard_user("a" * 78 + "  bcdef")]) == "a" * 78 + "…"
    # An interior space near the cut survives (rstrip trims the tail only).
    assert (
        _sesshard_title([_sesshard_user("a" * 77 + "  bcdefghij")])
        == "a" * 77 + " b…"
    )


def test_sesshard_title_selection_and_fallbacks():
    # Non-dict entries are skipped without raising; later user string wins.
    assert _sesshard_title(["junk", 123, None, _sesshard_user("oi")]) == "oi"
    assert _sesshard_title(["junk", 123, None]) == "Nova conversa"
    # Assistant entries before the first user entry are skipped.
    assert (
        _sesshard_title(
            [{"role": "assistant", "content": "oi"}, _sesshard_user("pergunta")]
        )
        == "pergunta"
    )
    # Non-string user content is skipped; a later user string wins.
    assert _sesshard_title([_sesshard_user(123), _sesshard_user("depois")]) == "depois"
    assert (
        _sesshard_title(
            [_sesshard_user(None), _sesshard_user(["x"]), _sesshard_user({"k": 1}), _sesshard_user("fim")]
        )
        == "fim"
    )
    assert _sesshard_title([_sesshard_user(123)]) == "Nova conversa"
    # Role comparison is exact: "User"/"USER" never match.
    assert (
        _sesshard_title([{"role": "User", "content": "cap"}, _sesshard_user("real")])
        == "real"
    )
    assert _sesshard_title([{"role": "User", "content": "cap"}]) == "Nova conversa"
    assert (
        _sesshard_title([{"role": "USER", "content": "cap"}, _sesshard_user("low")])
        == "low"
    )
    # First user string wins over later user entries.
    assert (
        _sesshard_title([_sesshard_user("primeira"), _sesshard_user("segunda")])
        == "primeira"
    )
    # Whitespace-only first user string flattens empty -> fallback at once.
    assert _sesshard_title([_sesshard_user("   \n\t  ")]) == "Nova conversa"
    assert (
        _sesshard_title([_sesshard_user("   "), _sesshard_user("depois")])
        == "Nova conversa"
    )
    assert _sesshard_title([_sesshard_user("")]) == "Nova conversa"
    # Whitespace flattening is exact (tabs/newlines/runs collapse to one space).
    assert (
        _sesshard_title([_sesshard_user("  olá,\n\tquero   comprar  ")])
        == "olá, quero comprar"
    )
    # Missing/empty history fallbacks are the exact fallback string.
    assert _sesshard_title([]) == "Nova conversa"
    assert _sesshard_title(None) == "Nova conversa"
    assert (
        _sesshard_title([{"role": "assistant", "content": "só resposta"}])
        == "Nova conversa"
    )


def test_sesshard_list_by_owner_inmemory_limit_one_and_lock_identity():
    store = InMemorySessionStore()
    first = store.create("user-a")
    second = store.create("user-a")
    store._by_id[first.session_id].updated_at = "2026-12-14T10:00:00+00:00"
    store._by_id[second.session_id].updated_at = "2026-12-14T11:00:00+00:00"
    # limit=1 returns exactly the newest record (not []).
    assert [r.session_id for r in store.list_by_owner("user-a", limit=1)] == [
        second.session_id
    ]
    # Listed copies share the stored record's lock object.
    listed = store.list_by_owner("user-a", limit=100)
    assert listed[0].lock is second.lock
    assert listed[1].lock is first.lock


def test_sesshard_dynamo_list_by_owner_nonpositive_limit_never_scans():
    table = _SessMirrorTable()
    table.seed(_sessread_item("s-old", "user-a", "2026-12-14T09:00:00+00:00"))
    table.seed(_sessread_item("s-new", "user-a", "2026-12-14T11:00:00+00:00"))
    store = _SessMirrorDynamoStore(table)
    assert store.list_by_owner("user-a", limit=0) == []
    assert table.scan_calls == []
    assert store.list_by_owner("user-a", limit=-5) == []
    assert table.scan_calls == []
    # limit=1 scans and returns exactly the newest record.
    assert [r.session_id for r in store.list_by_owner("user-a", limit=1)] == ["s-new"]
    assert len(table.scan_calls) == 1


def test_sesshard_dynamo_list_by_owner_non_dict_responses_stop():
    class _SessHardJunkTable:
        def __init__(self, response):
            self.response = response
            self.scan_calls = []

        def scan(self, **kwargs):
            self.scan_calls.append(kwargs)
            return self.response

    for payload in (None, "junk", 0, [], {}):
        table = _SessHardJunkTable(payload)
        assert _SessMirrorDynamoStore(table).list_by_owner("user-a", limit=100) == []
        assert len(table.scan_calls) == 1


def _sesshard_own_item(**overrides):
    item = {
        "pk": "SESSION#s-1",
        "sk": "SESSION",
        "owner_sub": "user-a",
        "schema_version": Decimal(1),
        "created_at": "2026-12-14T09:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
    }
    item.update(overrides)
    return item


def test_sesshard_collect_session_id_fallback_exact():
    # Own SESSION item without a session_id key: fallback is exactly "".
    collected, scanned = _sesshard_collect([_sesshard_own_item()], "user-a", 0)
    assert scanned == 1
    assert [r.session_id for r in collected] == [""]
    collected, _ = _sesshard_collect(
        [_sesshard_own_item(session_id=None)], "user-a", 0
    )
    assert [r.session_id for r in collected] == [""]
    collected, _ = _sesshard_collect([_sesshard_own_item(session_id="")], "user-a", 0)
    assert [r.session_id for r in collected] == [""]
    # A present session_id is used verbatim.
    collected, _ = _sesshard_collect(
        [_sesshard_own_item(session_id="s-real")], "user-a", 0
    )
    assert [r.session_id for r in collected] == ["s-real"]


def test_sesshard_collect_budget_boundary_and_skip_counting():
    budget = _SESSREAD_MAX_SCAN
    own1 = _sesshard_own_item(session_id="s-1")
    own2 = _sesshard_own_item(session_id="s-2")
    other = _sesshard_own_item(session_id="s-3", owner_sub="user-b")
    trace_item = {
        "pk": "TASK#t1",
        "sk": "TRACE",
        "owner_sub": "user-a",
        "schema_version": Decimal(2),
    }
    # sk != "SESSION" and other-owner items are skipped but counted.
    collected, scanned = _sesshard_collect([trace_item, other, own1], "user-a", 0)
    assert [r.session_id for r in collected] == ["s-1"]
    assert scanned == 3
    # The item examined at scanned == budget - 1 is collected; the next stops.
    collected, scanned = _sesshard_collect([own1, own2], "user-a", budget - 1)
    assert [r.session_id for r in collected] == ["s-1"]
    assert scanned == budget
    # Already at budget: nothing is examined.
    collected, scanned = _sesshard_collect([own1], "user-a", budget)
    assert collected == []
    assert scanned == budget
    # Exhaustion mid-page: skips counted, collected-so-far exact.
    collected, scanned = _sesshard_collect([own1, other, own2], "user-a", budget - 2)
    assert [r.session_id for r in collected] == ["s-1"]
    assert scanned == budget
    # Other owner's future-schema item is filtered pre-conversion (no raise).
    future_other = _sesshard_own_item(
        session_id="s-future", owner_sub="user-b", schema_version=Decimal(2)
    )
    collected, scanned = _sesshard_collect([future_other, own1], "user-a", 0)
    assert [r.session_id for r in collected] == ["s-1"]
    assert scanned == 2
    # Own future-schema item raises out of conversion.
    with pytest.raises(ValueError, match="unsupported session schema_version"):
        _sesshard_collect(
            [_sesshard_own_item(session_id="s-f2", schema_version=Decimal(2))],
            "user-a",
            0,
        )


# --- Session-star mutation hardening (Plan 80 §B.7.8) ---
# Direct unit pins for the starred wiring in _session_copy and
# _session_from_item. Identity assertions (`is True`/`is False`)
# distinguish the original from None-valued, omitted-kwarg,
# wrong-key and inverted-comparison mutants of both expressions.


def _sessstar_item(**overrides):
    item = {
        "pk": "SESSION#sess-star-x",
        "sk": "SESSION",
        "schema_version": Decimal(1),
        "session_id": "sess-star-x",
        "owner_sub": "user-a",
        "version": Decimal(3),
        "created_at": "2026-12-14T09:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
        "title": "star-title",
    }
    item.update(overrides)
    return item


@pytest.mark.parametrize("starred", [True, False])
def test_sessstar_session_copy_starred_exact(starred):
    lock = _sessmirror_threading.Lock()
    source = SessionRecord(
        owner_sub="owner-star",
        session_id="sess-star-x",
        agent_state={**_SESSMIRROR_TRIO, "draft_product_name": "fone"},
        history=[{"role": "user", "content": "oi"}],
        lock=_sessmirror_threading.Lock(),
        version=7,
        created_at="CREATED-STAR",
        updated_at="UPDATED-STAR",
        title="star-title",
        starred=starred,
    )
    copied = _sessmirror_copy(source, lock)
    assert copied.starred is starred
    assert type(copied.starred) is bool
    assert copied.owner_sub == "owner-star"
    assert copied.session_id == "sess-star-x"
    assert copied.version == 7
    assert copied.created_at == "CREATED-STAR"
    assert copied.updated_at == "UPDATED-STAR"
    assert copied.title == "star-title"
    assert copied.lock is lock


@pytest.mark.parametrize(
    "stored,expected",
    [
        (True, True),
        (False, False),
        (1, False),
        (0, False),
        (Decimal(1), False),
        (Decimal(0), False),
        ("yes", False),
        ("true", False),
        ("", False),
        (None, False),
        ([True], False),
        ({"v": True}, False),
    ],
)
def test_sessstar_from_item_starred_strict_bool(stored, expected):
    record = _sessmirror_from_item(_sessstar_item(starred=stored), "sess-star-x")
    assert record.starred is expected
    assert type(record.starred) is bool
    assert record.owner_sub == "user-a"
    assert record.session_id == "sess-star-x"
    assert record.version == 3
    assert record.created_at == "2026-12-14T09:00:00+00:00"
    assert record.updated_at == "2026-12-14T10:00:00+00:00"
    assert record.title == "star-title"


def test_sessstar_from_item_starred_absent_is_false():
    item = _sessstar_item()
    assert "starred" not in item
    record = _sessmirror_from_item(item, "sess-star-x")
    assert record.starred is False
    assert type(record.starred) is bool

