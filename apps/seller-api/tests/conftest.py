"""Shared offline fixtures for the seller payment gate tests (ACC-025/026/028/063/064).

The fake facilitator is scripted per test: it records every call, echoes the
requirements it was given on a valid verdict (unless a mismatched set is
scripted), and can be told to fail verification or settlement or to raise.
No network is ever contacted: the app under test is built through the
``create_app`` construction-injection seam.
"""

from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from x402 import PaymentRequirements

from seller_api.main import (
    InMemoryReplayStore,
    SettleResult,
    VerifyResult,
    create_app,
)

TEST_SELLER = "0x" + "11" * 20


@dataclass
class FakeFacilitator:
    """Scripted ``FacilitatorPort`` double recording every call."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    verify_exc: Exception | None = None
    settle_success: bool = True
    settle_header: str | None = None
    settle_exc: Exception | None = None
    verify_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)
    settle_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        self.verify_calls.append((payload, requirements))
        if self.verify_exc is not None:
            raise self.verify_exc
        returned = (
            self.verify_requirements
            if self.verify_requirements is not None
            else requirements
        )
        return VerifyResult(
            is_valid=self.verify_valid,
            requirements=returned,
            invalid_reason=None if self.verify_valid else "forged_proof",
        )

    def settle(self, payload: str, requirements: PaymentRequirements) -> SettleResult:
        self.settle_calls.append((payload, requirements))
        if self.settle_exc is not None:
            raise self.settle_exc
        return SettleResult(
            success=self.settle_success,
            response_header=self.settle_header if self.settle_success else None,
            error_reason=None if self.settle_success else "settle_failed",
        )


def mismatched_requirements(**overrides: object) -> PaymentRequirements:
    """A requirements set differing from the seller's in one scripted field."""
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


def build_client(fake: FakeFacilitator | None = None):
    """Return (client, fake, replay_store) wired through the injection seam."""
    fake = fake if fake is not None else FakeFacilitator()
    store = InMemoryReplayStore()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=store,
    )
    return TestClient(app), fake, store


@pytest.fixture
def client_and_fake():
    return build_client()
