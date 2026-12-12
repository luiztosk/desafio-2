"""KMS-backed x402 payment signer for the buyer agent (Plan 23 §2.1).

Before signing, the signer compares the seller's live 402 ``accepts``
payload against the buyer's published price and the reserved amount
(ADR 0003 three-way rule: reserved == published == live, on every field):

  1. Unknown tool -> refuse (D6), before any entry inspection.
  2. Reserved != published -> refuse, checked before the search (ACC-065),
     so a poisoned reservation cannot be laundered by a correct seller.
  3. No exact-scheme entry -> refuse (ACC-033).
  4. Search exact entries in order; the first fully matching entry wins
     (D5). If none matches, raise naming the first exact entry's first
      mismatching field (field order: amount, asset, network, pay_to, extra).

Canonical ``accepts`` dicts use ``pay_to`` (normalized at the transport
boundary in ``paid.py``); this core is deliberately strict and does not
read the camelCase ``payTo`` spelling the seller emits on the wire.

Proof format (probe evidence, Plan 23 §1.3): with base ``x402==2.31.0``
(no extras), ``encode_payment_signature_header`` round-trips a
``PaymentPayload`` carrying ``{"signature": <KMS signature hex>}`` and the
matched requirements — the signer therefore returns that lib-encoded
header. Honest boundary: the KMS signature is over ``sha256`` of the
canonical payload dict, NOT an EIP-712 ExactEVM authorization, so live
facilitator compatibility is explicitly NOT claimed in 4.4a (offline fake
facilitators accept any non-empty proof; header presence and single-sign
are the invariants). ``EthAccountSigner``/raw private keys are rejected
in production by design (ADR 0003 KMS seam); the ``[evm]`` extra is not
required by any symbol used here. Since Plan 40, the accepted leg now
requires the Base Sepolia USDC contract asset plus ``extra``
``{"name": "USDC", "version": "2"}`` (strict equality, checked last);
the inner KMS payload above is still NOT EIP-712 despite that accepted
contract+extra.

``boto3`` is imported lazily, only inside the production KMS adapter, so
importing this module never touches AWS libraries.
"""

import hashlib
import json
import os
from decimal import Decimal
from typing import Any, Protocol

from x402 import PaymentPayload, PaymentRequirements
from x402.http import encode_payment_signature_header

from .hooks import TOOL_PRICES_USDC

KMS_KEY_ID = os.getenv("X402_KMS_KEY_ID", "")
SELLER_ADDRESS = os.getenv("SELLER_ADDRESS", "0x" + "00" * 20)
EXPECTED_ASSET = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
EXPECTED_ASSET_NAME = "USDC"
EXPECTED_ASSET_VERSION = "2"
EXPECTED_EXTRA = {"name": EXPECTED_ASSET_NAME, "version": EXPECTED_ASSET_VERSION}
EXPECTED_NETWORK = "eip155:84532"  # Base Sepolia CAIP-2 (frozen F1)
USDC_DECIMALS = 6


class PriceMismatchError(Exception):
    """The live 402 accepts payload disagrees with the published price."""


class KmsSignerPort(Protocol):
    """KMS signing seam: sign a 32-byte digest, return raw signature bytes."""

    def sign(self, digest: bytes) -> bytes: ...


def amount_smallest_unit(amount_usdc: Decimal) -> str:
    """Format a USDC amount as the 6-decimal smallest-unit string."""
    return str(int(Decimal(str(amount_usdc)) * (10**USDC_DECIMALS)))


def _to_decimal(value: Any) -> Decimal:
    # str() round-trip so float 0.02 compares equal to Decimal("0.02").
    return Decimal(str(value))


def _first_mismatch(
    entry: dict[str, Any], expected_amount: str, seller_address: str
) -> str | None:
    """Return the first mismatching field name, in spec-pinned order."""
    if entry.get("amount") != expected_amount:
        return "amount"
    if entry.get("asset") != EXPECTED_ASSET:
        return "asset"
    if entry.get("network") != EXPECTED_NETWORK:
        return "network"
    if entry.get("pay_to") != seller_address:
        return "pay_to"
    if entry.get("extra") != EXPECTED_EXTRA:
        return "extra"
    return None


def _mismatch_message(
    field_name: str, entry: dict[str, Any], expected_amount: str, seller: str
) -> str:
    if field_name == "amount":
        return f"Amount mismatch: expected {expected_amount}, got {entry.get('amount')}"
    if field_name == "asset":
        return f"Unexpected asset: {entry.get('asset')}"
    if field_name == "network":
        return f"Unexpected network: {entry.get('network')}"
    if field_name == "extra":
        return f"Unexpected extra: {entry.get('extra')}"
    return f"Unexpected pay_to: expected {seller}, got {entry.get('pay_to')}"


class _LegacyKmsClientAdapter:
    """Adapts a pre-existing boto3-style kms client (``.sign(**kw)``)."""

    def __init__(self, kms_client: Any, key_id: str) -> None:
        self._client = kms_client
        self._key_id = key_id

    def sign(self, digest: bytes) -> bytes:
        resp = self._client.sign(
            KeyId=self._key_id,
            Message=digest,
            MessageType="DIGEST",
            SigningAlgorithm="ECDSA_SHA_256",
        )
        signature = resp["Signature"]
        return signature if isinstance(signature, bytes) else bytes(signature)


class KmsSignerAdapter:
    """Production ``KmsSignerPort`` over AWS KMS (ECC_SECG_P256K1, DIGEST).

    ``boto3`` is imported lazily on first sign so module import and offline
    tests never require AWS libraries. Sign semantics match the original
    signer: ``MessageType="DIGEST"``, ``SigningAlgorithm="ECDSA_SHA_256"``.
    """

    def __init__(self, key_id: str | None = None, kms_client: Any = None) -> None:
        self.key_id = key_id if key_id is not None else KMS_KEY_ID
        self._client = kms_client

    def _kms(self) -> Any:
        if self._client is None:
            import boto3  # lazy: production adapter only (Plan 23 §3)

            self._client = boto3.client("kms")
        return self._client

    def sign(self, digest: bytes) -> bytes:
        try:
            resp = self._kms().sign(
                KeyId=self.key_id,
                Message=digest,
                MessageType="DIGEST",
                SigningAlgorithm="ECDSA_SHA_256",
            )
        except Exception as exc:
            raise RuntimeError(f"KMS sign failed: {exc}") from exc
        signature = resp["Signature"]
        return signature if isinstance(signature, bytes) else bytes(signature)


class Signer:
    """Verify-then-sign boundary (ADR 0003): sign only on a full match."""

    def __init__(
        self,
        kms_signer: KmsSignerPort | None = None,
        kms_client: Any = None,
        key_id: str | None = None,
        seller_address: str | None = None,
    ) -> None:
        self.key_id = key_id or KMS_KEY_ID
        self.seller_address = seller_address or SELLER_ADDRESS
        # Legacy boto3-style client is wrapped; the port is the primary seam.
        self.kms_client = kms_client
        if kms_signer is not None:
            self.kms_signer = kms_signer
        elif kms_client is not None:
            self.kms_signer = _LegacyKmsClientAdapter(kms_client, self.key_id)
        else:
            self.kms_signer = KmsSignerAdapter(self.key_id)

    def verify_accepts(
        self,
        tool_name: str,
        reserved_amount_usdc: Decimal | float | str,
        accepts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Return the first fully matching exact entry or raise (Plan 23 §2.1)."""
        published = TOOL_PRICES_USDC.get(tool_name)
        if published is None:
            raise PriceMismatchError(f"Unknown tool {tool_name}")
        reserved = _to_decimal(reserved_amount_usdc)
        if reserved != published:
            raise PriceMismatchError(
                f"Reserved amount mismatch for {tool_name}: "
                f"reserved {reserved} != published {published}"
            )
        exact_entries = [e for e in accepts if e.get("scheme") == "exact"]
        if not exact_entries:
            raise PriceMismatchError("No matching exact requirement in accepts")
        expected_amount = amount_smallest_unit(published)
        for entry in exact_entries:
            if _first_mismatch(entry, expected_amount, self.seller_address) is None:
                return entry
        first = exact_entries[0]
        field_name = _first_mismatch(first, expected_amount, self.seller_address)
        # field_name cannot be None here: the loop above found no full match.
        raise PriceMismatchError(
            _mismatch_message(
                field_name or "amount", first, expected_amount, self.seller_address
            )
        )

    def sign_payment_payload(self, payload: dict[str, Any]) -> str:
        """Sign a canonical payload dict with KMS; return the signature hex."""
        message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(message).digest()
        return self.kms_signer.sign(digest).hex()

    def build_x402_header(
        self,
        tool_name: str,
        reserved_amount_usdc: Decimal | float | str,
        accepts: list[dict[str, Any]],
        payer: str,
    ) -> str:
        """Verify (exactly-checked), sign exactly once, return encoded proof.

        The returned value is the lib-encoded ``PaymentPayload`` carrying
        the KMS signature hex (see module docstring for the live boundary).
        """
        matched = self.verify_accepts(tool_name, reserved_amount_usdc, accepts)
        payload: dict[str, Any] = {
            "x402_version": 2,
            "scheme": "exact",
            "network": EXPECTED_NETWORK,
            "asset": EXPECTED_ASSET,
            "amount": amount_smallest_unit(_to_decimal(reserved_amount_usdc)),
            "pay_to": self.seller_address,
            "payer": payer,
        }
        signature = self.sign_payment_payload(payload)
        requirements = PaymentRequirements(
            scheme="exact",
            network=EXPECTED_NETWORK,
            asset=EXPECTED_ASSET,
            amount=payload["amount"],
            pay_to=self.seller_address,
            max_timeout_seconds=int(matched.get("max_timeout_seconds") or 3600),
            extra=dict(EXPECTED_EXTRA),
        )
        proof = PaymentPayload(
            x402_version=2,
            accepted=requirements,
            payload={"signature": signature},
        )
        return encode_payment_signature_header(proof)
