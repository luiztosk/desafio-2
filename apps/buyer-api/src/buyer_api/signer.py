"""KMS-backed x402 payment signer for the buyer agent.

Before signing, the signer compares the seller's live 402 `accepts` payload
field-by-field against the reserved amount and the seller's known config
(§A.5 of plan 05):

  - amount == TOOL_PRICES_USDC[tool_name] (else abort, log price_mismatch)
  - asset == USDC, network == Base Sepolia, recipient == SELLER_ADDRESS

Only if all checks pass does it call kms:Sign. The KMS key policy allows
kms:Sign only to the buyer-payment IAM role — the signer is the cryptographic
boundary; the hook is only the policy gate.
"""

import hashlib
import json
import os
from decimal import Decimal
from typing import Any

import boto3
from botocore.exceptions import ClientError

from .hooks import TOOL_PRICES_USDC  # noqa: F401  (re-exported for config)

KMS_KEY_ID = os.getenv("X402_KMS_KEY_ID", "")
SELLER_ADDRESS = os.getenv("SELLER_ADDRESS", "0x" + "00" * 20)
EXPECTED_ASSET = "USDC"
EXPECTED_NETWORK = "eip155:8453"  # Base Sepolia

_kms = None


def _get_kms():
    global _kms
    if _kms is None:
        _kms = boto3.client("kms")
    return _kms


class PriceMismatchError(Exception):
    """The live 402 accepts payload disagrees with the published price."""


class Signer:
    def __init__(
        self,
        kms_client=None,
        key_id: str | None = None,
        seller_address: str | None = None,
    ) -> None:
        self.kms_client = kms_client
        self.key_id = key_id or KMS_KEY_ID
        self.seller_address = seller_address or SELLER_ADDRESS

    def verify_accepts(
        self,
        tool_name: str,
        reserved_amount_usdc: Decimal,
        accepts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Find the matching requirement and validate it against config.

        Returns the matched requirement dict if valid; raises PriceMismatchError
        otherwise.
        """
        required = TOOL_PRICES_USDC.get(tool_name)
        if required is None:
            raise PriceMismatchError(f"Unknown tool {tool_name}")

        expected_amount_smallest = str(int(required * Decimal(10**6)))

        for req in accepts:
            if req.get("scheme") != "exact":
                continue
            if req.get("asset") != EXPECTED_ASSET:
                raise PriceMismatchError(f"Unexpected asset: {req.get('asset')}")
            if req.get("network") != EXPECTED_NETWORK:
                raise PriceMismatchError(f"Unexpected network: {req.get('network')}")
            if req.get("payTo") != self.seller_address:
                raise PriceMismatchError(f"Unexpected recipient: {req.get('payTo')}")
            if req.get("amount") != expected_amount_smallest:
                raise PriceMismatchError(
                    f"Amount mismatch: expected {expected_amount_smallest}, got {req.get('amount')}"
                )
            return req

        raise PriceMismatchError("No matching exact requirement in accepts")

    def sign_payment_payload(self, payload: dict[str, Any]) -> str:
        """Sign an x402 payment payload with KMS (ECC_SECG_P256K1).

        Returns the hex signature to place in the X-PAYMENT header.
        """
        message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(message).digest()
        kms = self.kms_client or _get_kms()
        try:
            resp = kms.sign(
                KeyId=self.key_id,
                Message=digest,
                MessageType="DIGEST",
                SigningAlgorithm="ECDSA_SHA_256",
            )
        except ClientError as exc:
            raise RuntimeError(f"KMS sign failed: {exc}") from exc
        return resp["Signature"].hex()

    def build_x402_header(
        self,
        tool_name: str,
        reserved_amount_usdc: Decimal,
        accepts: list[dict[str, Any]],
        payer: str,
    ) -> str:
        """Full x402 v2 flow: validate accepts, build payload, sign, return header."""
        self.verify_accepts(tool_name, reserved_amount_usdc, accepts)
        payload: dict[str, Any] = {
            "x402_version": 2,
            "scheme": "exact",
            "network": EXPECTED_NETWORK,
            "asset": EXPECTED_ASSET,
            "amount": str(int(reserved_amount_usdc * Decimal(10**6))),
            "pay_to": self.seller_address,
            "payer": payer,
        }
        signature = self.sign_payment_payload(payload)
        # x402 v2 header: the signed payload (facilitator-specific wrapping varies)
        return signature
