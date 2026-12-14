"""Signer three-way check (ACC-031/032/033/065) — Plan 23 §2.1/§5.

Every mismatch path asserts the KMS call count stayed at zero: a signer
that verifies after (or instead of) refusing would be caught here.
"""

from decimal import Decimal

import pytest
from conftest import TEST_PAYER, TEST_SELLER
from x402.http import decode_payment_signature_header

from buyer_api.signer import PriceMismatchError, amount_smallest_unit


def accepts(**overrides):
    """One canonical exact entry for shipping_quotes (published 0.02)."""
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


def assert_build_refuses_before_signing(signer, fake_kms, overrides, needle):
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(**overrides), payer=TEST_PAYER
        )
    assert needle in str(excinfo.value).lower()
    assert fake_kms.calls == 0


# ---------------------------------------------------------------------------
# ACC-031: match -> verify passes, KMS called exactly once, proof decodes
# ---------------------------------------------------------------------------
def test_acc031_verify_passes_without_signing(signer, fake_kms):
    matched = signer.verify_accepts("shipping_quotes", Decimal("0.02"), accepts())
    assert matched["pay_to"] == TEST_SELLER
    assert matched["amount"] == "20000"
    assert fake_kms.calls == 0


def test_acc031_signs_exactly_once_on_match(signer, fake_kms):
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert fake_kms.calls == 1
    assert proof
    decoded = decode_payment_signature_header(proof)
    assert decoded.accepted.pay_to == TEST_SELLER
    assert decoded.accepted.amount == "20000"
    assert decoded.accepted.asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert decoded.accepted.network == "eip155:84532"
    # The KMS signature travels as the payload signature (probe: round-trips).
    assert decoded.payload["signature"].startswith("0x")
    assert len(decoded.payload["signature"]) == 132


def test_reserved_float_is_converted_via_str(signer, fake_kms):
    # Decimal(0.02) != Decimal("0.02") in binary; float input must still pass.
    proof = signer.build_x402_header(
        "shipping_quotes", 0.02, accepts(), payer=TEST_PAYER
    )
    assert proof
    assert fake_kms.calls == 1


# ---------------------------------------------------------------------------
# ACC-032 x4: each drifted field refuses before signing
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"amount": "99999"}, "amount"),
        ({"asset": "DAI"}, "asset"),
        ({"network": "eip155:1"}, "network"),
        ({"pay_to": "0x" + "99" * 20}, "pay_to"),
    ],
)
def test_acc032_refuses_field_drift(signer, fake_kms, overrides, needle):
    assert_build_refuses_before_signing(signer, fake_kms, overrides, needle)


def test_signer_is_strict_pay_to_camelcase_is_boundarys_job(signer, fake_kms):
    # Canonical dicts use pay_to (paid.py normalization maps seller payTo).
    # A payTo-only entry must NOT be accepted by the signer core itself.
    entry = accepts()[0]
    entry["payTo"] = entry.pop("pay_to")
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), [entry])
    assert fake_kms.calls == 0


# ---------------------------------------------------------------------------
# ACC-033: no exact-scheme entry -> refuse, no KMS call
# ---------------------------------------------------------------------------
def test_acc033_no_exact_entry_refuses(signer, fake_kms):
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts(
            "shipping_quotes", Decimal("0.02"), accepts(scheme="upto")
        )
    assert fake_kms.calls == 0


def test_acc033_empty_accepts_refuses(signer, fake_kms):
    with pytest.raises(PriceMismatchError):
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), [], payer=TEST_PAYER
        )
    assert fake_kms.calls == 0


# ---------------------------------------------------------------------------
# ACC-065: reserved != published refuses even when accepts == published
# ---------------------------------------------------------------------------
def test_acc065_reserved_differs_from_published_refuses(signer, fake_kms):
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.03"), accepts(), payer=TEST_PAYER
        )
    assert "reserved" in str(excinfo.value).lower()
    assert fake_kms.calls == 0


# ---------------------------------------------------------------------------
# Search semantics (D5): first FULLY matching exact entry wins
# ---------------------------------------------------------------------------
def test_second_exact_entry_matches(signer, fake_kms):
    entries = accepts(amount="99999") + accepts()
    matched = signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert matched["amount"] == "20000"
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), entries, payer=TEST_PAYER
    )
    assert proof
    assert fake_kms.calls == 1


def test_no_match_diagnostic_from_first_exact_first_field(signer, fake_kms):
    # First exact entry's first mismatching field (amount wins over asset);
    # a later entry matching on amount must not change the diagnostic.
    entries = accepts(amount="99999", asset="DAI") + accepts(asset="DAI")
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    message = str(excinfo.value).lower()
    assert "amount" in message
    assert "asset" not in message
    assert fake_kms.calls == 0


def test_non_exact_entries_are_skipped_not_fatal(signer, fake_kms):
    entries = accepts(scheme="upto", amount="1") + accepts()
    matched = signer.verify_accepts("shipping_quotes", Decimal("0.02"), entries)
    assert matched["amount"] == "20000"
    assert fake_kms.calls == 0


# ---------------------------------------------------------------------------
# Unknown tool / amount formatting
# ---------------------------------------------------------------------------
def test_unknown_tool_refuses_before_search(signer, fake_kms):
    with pytest.raises(PriceMismatchError):
        signer.verify_accepts("no_such_tool", Decimal("0.02"), accepts())
    with pytest.raises(PriceMismatchError):
        signer.build_x402_header("no_such_tool", Decimal("0.02"), accepts(), TEST_PAYER)
    assert fake_kms.calls == 0


@pytest.mark.parametrize(
    ("tool", "price", "amount"),
    [
        ("aggregator_coupons", Decimal("0.01"), "10000"),
        ("store_applicable_coupons", Decimal("0.03"), "30000"),
        ("shipping_quotes", Decimal("0.02"), "20000"),
    ],
)
def test_amount_formatting_per_tool(signer, fake_kms, tool, price, amount):
    assert amount_smallest_unit(price) == amount
    entries = [
        {
            "scheme": "exact",
            "amount": amount,
            "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
            "network": "eip155:84532",
            "pay_to": TEST_SELLER,
            "extra": {"name": "USDC", "version": "2"},
        }
    ]
    proof = signer.build_x402_header(tool, price, entries, payer=TEST_PAYER)
    decoded = decode_payment_signature_header(proof)
    assert decoded.accepted.amount == amount
    assert fake_kms.calls == 1


# ---------------------------------------------------------------------------
# Plan 40 B1: contract-asset + strict-extra refusal legs (KMS == 0 each)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"asset": "USDC"}, "asset"),
        ({"asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7c"}, "asset"),
        ({"asset": "USDT"}, "asset"),
        ({"extra": None}, "extra"),
        ({"extra": {"name": "USDT", "version": "2"}}, "extra"),
        ({"extra": {"name": "USDC", "version": "1"}}, "extra"),
        ({"extra": {"name": "USDC", "version": "2", "other": "x"}}, "extra"),
        ({"extra": {"name": "USDC"}}, "extra"),
    ],
)
def test_plan40_asset_and_extra_refusals_before_signing(signer, fake_kms, overrides, needle):
    assert_build_refuses_before_signing(signer, fake_kms, overrides, needle)


def test_plan40_missing_extra_refuses_before_signing(signer, fake_kms):
    entry = accepts()[0]
    del entry["extra"]
    with pytest.raises(PriceMismatchError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), [entry], payer=TEST_PAYER
        )
    assert "extra" in str(excinfo.value).lower()
    assert fake_kms.calls == 0


def test_plan40_build_header_accepted_contract_and_extra(signer, fake_kms):
    from buyer_api.signer import EXPECTED_ASSET, EXPECTED_EXTRA

    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    decoded = decode_payment_signature_header(proof)
    assert decoded.accepted.asset == EXPECTED_ASSET == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert decoded.accepted.extra == EXPECTED_EXTRA == {"name": "USDC", "version": "2"}
    assert set(decoded.payload) == {"authorization", "signature"}
    assert len(decoded.payload["signature"]) == 132
