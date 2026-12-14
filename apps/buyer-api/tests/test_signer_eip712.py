"""KMS EIP-712 signing (KMS-01..06): lib equivalence + offline recovery."""

import inspect
from decimal import Decimal

import pytest
from conftest import TEST_PAYER, TEST_PRIVATE_SCALAR, TEST_SELLER, FakeKmsSigner
from eth_keys import keys
from x402 import PaymentRequirements
from x402.http import decode_payment_signature_header
from x402.mechanisms.evm.eip712 import hash_eip3009_authorization
from x402.mechanisms.evm.types import ExactEIP3009Authorization

from buyer_api import signer as signer_module
from buyer_api.signer import EXPECTED_ASSET, Signer, eip3009_digest

N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
FIXED_NOW = 1700000000
FIXED_NONCE = "0x" + "00" * 31 + "01"
PINNED_DIGEST = (
    "afd75006d03c640ea5aceb3620e865c8e03e5fd8c8ec950c95093ef3efa01dd4"
)


def accepts(**overrides):
    entry = {
        "scheme": "exact",
        "amount": "20000",
        "asset": EXPECTED_ASSET,
        "network": "eip155:84532",
        "pay_to": TEST_SELLER,
        "extra": {"name": "USDC", "version": "2"},
    }
    entry.update(overrides)
    return [entry]


def _signer(kms=None):
    kms = kms if kms is not None else FakeKmsSigner()
    return Signer(kms_signer=kms, seller_address=TEST_SELLER), kms


def _pin(monkeypatch, nonce=FIXED_NONCE, now=FIXED_NOW):
    monkeypatch.setattr("time.time", lambda: now)
    monkeypatch.setattr(
        "x402.mechanisms.evm.utils.create_nonce", lambda: nonce
    )


def _auth_from_wire(wire):
    return ExactEIP3009Authorization(
        from_address=wire["from"],
        to=wire["to"],
        value=wire["value"],
        valid_after=wire["validAfter"],
        valid_before=wire["validBefore"],
        nonce=wire["nonce"],
    )


def _lib_digest(wire):
    return hash_eip3009_authorization(
        _auth_from_wire(wire), 84532, EXPECTED_ASSET, "USDC", "2"
    )


def _rsv(signature):
    raw = bytes.fromhex(signature.removeprefix("0x"))
    assert len(raw) == 65
    return (
        int.from_bytes(raw[:32], "big"),
        int.from_bytes(raw[32:64], "big"),
        raw[64],
    )


def _recover(signature, wire):
    r, s, v = _rsv(signature)
    sig = keys.Signature(vrs=(v - 27, r, s))
    return sig.recover_public_key_from_msg_hash(_lib_digest(wire)).to_address()


def _der_sign(digest, scalar=TEST_PRIVATE_SCALAR):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

    priv = ec.derive_private_key(scalar, ec.SECP256K1())
    return priv.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))


def _fixed_wire(**overrides):
    wire = {
        "from": TEST_PAYER,
        "to": TEST_SELLER,
        "value": "20000",
        "validAfter": "0",
        "validBefore": "2000000000",
        "nonce": FIXED_NONCE,
    }
    wire.update(overrides)
    return wire


def test_kms03_pinned_digest_matches_helper_and_lib():
    auth = _auth_from_wire(_fixed_wire())
    assert eip3009_digest(auth).hex() == PINNED_DIGEST
    assert (
        hash_eip3009_authorization(auth, 84532, EXPECTED_ASSET, "USDC", "2").hex()
        == PINNED_DIGEST
    )


def test_kms03_production_receives_pinned_digest(monkeypatch):
    # validBefore = now + 3600 == 2000000000 when now = 2000000000 - 3600.
    _pin(monkeypatch, now=2000000000 - 3600)
    signer, kms = _signer()
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.digests == [bytes.fromhex(PINNED_DIGEST)]
    decoded = decode_payment_signature_header(proof)
    assert _recover(decoded.payload["signature"], decoded.payload["authorization"]).lower() == TEST_PAYER.lower()


def test_kms01_02_header_shape_fields_and_recorded_digest(monkeypatch):
    _pin(monkeypatch)
    signer, kms = _signer()
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    assert kms.calls == 1
    decoded = decode_payment_signature_header(proof)
    assert set(decoded.payload) == {"authorization", "signature"}
    assert decoded.payload["authorization"] == {
        "from": TEST_PAYER,
        "to": TEST_SELLER,
        "value": "20000",
        "validAfter": "0",
        "validBefore": str(FIXED_NOW + 3600),
        "nonce": FIXED_NONCE,
    }
    assert kms.digests == [_lib_digest(decoded.payload["authorization"])]
    sig = decoded.payload["signature"]
    assert sig.startswith("0x") and len(sig) == 132
    r, s, v = _rsv(sig)
    assert 1 <= r < N and 1 <= s <= N // 2
    assert v in (27, 28)
    assert _recover(sig, decoded.payload["authorization"]).lower() == TEST_PAYER.lower()


def test_kms01_custom_max_timeout_drives_valid_before(monkeypatch):
    _pin(monkeypatch)
    signer, _kms = _signer()
    proof = signer.build_x402_header(
        "shipping_quotes",
        Decimal("0.02"),
        accepts(max_timeout_seconds=60),
        payer=TEST_PAYER,
    )
    decoded = decode_payment_signature_header(proof)
    assert decoded.payload["authorization"]["validBefore"] == str(FIXED_NOW + 60)
    assert decoded.accepted.max_timeout_seconds == 60


def test_kms01_lib_scheme_equivalence_except_nonce(monkeypatch):
    from eth_account import Account
    from x402.mechanisms.evm.exact.client import ExactEvmScheme
    from x402.mechanisms.evm.signers import EthAccountSigner

    _pin(monkeypatch)
    signer, _kms = _signer()
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    ours = decode_payment_signature_header(proof).payload["authorization"]
    requirements = PaymentRequirements(
        scheme="exact",
        network="eip155:84532",
        asset=EXPECTED_ASSET,
        amount="20000",
        pay_to=TEST_SELLER,
        max_timeout_seconds=3600,
        extra={"name": "USDC", "version": "2"},
    )
    account = Account.from_key(TEST_PRIVATE_SCALAR.to_bytes(32, "big"))
    assert account.address.lower() == TEST_PAYER.lower()
    lib_inner = ExactEvmScheme(EthAccountSigner(account)).create_payment_payload(
        requirements
    )
    for field in ("from", "to", "value", "validAfter", "validBefore"):
        assert ours[field] == lib_inner["authorization"][field]
    assert _recover(lib_inner["signature"], lib_inner["authorization"]).lower() == TEST_PAYER.lower()
    _r, _s, v = _rsv(lib_inner["signature"])
    assert v in (27, 28)


def test_kms04_both_recid_parities_recover():
    signer, kms = _signer()
    seen = {}
    for _i in range(40):
        proof = signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
        payload = decode_payment_signature_header(proof).payload
        _r, _s, v = _rsv(payload["signature"])
        seen.setdefault(v, payload)
        if set(seen) == {27, 28}:
            break
    assert set(seen) == {27, 28}
    for payload in seen.values():
        assert _recover(payload["signature"], payload["authorization"]).lower() == TEST_PAYER.lower()
    assert kms.calls >= 2


def test_kms04_high_s_input_normalized_and_recovers(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        decode_dss_signature,
        encode_dss_signature,
    )

    _pin(monkeypatch)
    digest = hash_eip3009_authorization(
        _auth_from_wire(
            _fixed_wire(validBefore=str(FIXED_NOW + 3600))
        ),
        84532,
        EXPECTED_ASSET,
        "USDC",
        "2",
    )
    r, s = decode_dss_signature(_der_sign(digest))
    high_s = s if s > N // 2 else N - s
    assert high_s > N // 2
    kms = FakeKmsSigner(scripted_ders=[encode_dss_signature(r, high_s)])
    signer, kms = _signer(kms)
    proof = signer.build_x402_header(
        "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
    )
    payload = decode_payment_signature_header(proof).payload
    _r2, s2, _v = _rsv(payload["signature"])
    assert s2 == N - high_s and s2 <= N // 2
    assert _recover(payload["signature"], payload["authorization"]).lower() == TEST_PAYER.lower()


def test_kms04_top_bit_rs_der_decodes_and_recovers(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        decode_dss_signature,
    )

    _pin(monkeypatch, nonce=FIXED_NONCE)
    found = None
    for i in range(60):
        nonce = "0x" + i.to_bytes(32, "big").hex()
        monkeypatch.setattr(
            "x402.mechanisms.evm.utils.create_nonce", lambda n=nonce: n
        )
        signer, _kms = _signer()
        proof = signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
        payload = decode_payment_signature_header(proof).payload
        wire = payload["authorization"]
        # Input DER top-bit check: fake DER re-derived from lib digest.
        r_in, s_in = decode_dss_signature(_der_sign(_lib_digest(wire)))
        top = max(s_in, N - s_in)  # high-s DER member would be >= this
        if r_in >= 2**255 or top >= 2**255:
            found = payload
            break
    assert found is not None
    assert _recover(found["signature"], found["authorization"]).lower() == TEST_PAYER.lower()


def test_kms05_garbage_der_fails_loud_no_header():
    signer, kms = _signer(FakeKmsSigner(scripted_ders=[b"garbage-not-der"]))
    with pytest.raises(ValueError, match="invalid KMS signature DER"):
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert kms.calls == 1


def test_kms05_wrong_key_der_fails_loud_no_header(monkeypatch):
    _pin(monkeypatch)
    signer, kms = _signer(FakeKmsSigner(scalar=int("22" * 32, 16)))
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == (
        "KMS signature does not recover to payer address: "
        "refusing to emit payment header"
    )
    assert kms.calls == 1


@pytest.mark.parametrize("r_s", [(0, 1), (1, 0), (N, 1), (1, N)])
def test_kms05_out_of_range_rs_fails_loud(r_s):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        encode_dss_signature,
    )

    signer, kms = _signer(
        FakeKmsSigner(scripted_ders=[encode_dss_signature(*r_s)])
    )
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == "KMS signature r/s out of range [1, secp256k1 n)"
    assert kms.calls == 1


@pytest.mark.parametrize("r_s", [(1, 1), (1, N - 1), (N - 1, 1)])
def test_kms05_rs_inclusive_bounds_pass_range_then_payer_mismatch(r_s):
    from cryptography.hazmat.primitives.asymmetric.utils import (
        encode_dss_signature,
    )

    signer, kms = _signer(
        FakeKmsSigner(scripted_ders=[encode_dss_signature(*r_s)])
    )
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == (
        "KMS signature does not recover to payer address: "
        "refusing to emit payment header"
    )
    assert kms.calls == 1


def test_kms05_refusal_before_any_kms_call(signer, fake_kms):
    with pytest.raises(signer_module.PriceMismatchError):
        signer.build_x402_header(
            "shipping_quotes",
            Decimal("0.02"),
            accepts(amount="99999"),
            payer=TEST_PAYER,
        )
    assert fake_kms.calls == 0


def test_kms06_sha256_path_deleted_and_honest_docstrings():
    assert not hasattr(Signer, "sign_payment_payload")
    assert "DER" in (inspect.getdoc(signer_module.KmsSignerPort) or "")
    doc = signer_module.__doc__ or ""
    assert "EIP-712" in doc
    assert "post-deploy" in doc and "coordinator" in doc
    assert "NOT an EIP-712" not in doc
    assert "EthAccountSigner" in doc  # explicitly rejected in production path
