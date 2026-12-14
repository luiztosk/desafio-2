"""Offline fixtures for buyer-api slice 4.4a (ACC-031/032/033/034/065 + hooks legs).

Fake KMS records digests (call count is the ACC invariant); the seller is a
real ``seller_api`` app behind a ``TestClient`` transport with a scripted
fake facilitator mirroring ``apps/seller-api/tests/conftest.py``. Test code
may import ``seller_api``; the ``buyer_api`` package may not.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from x402 import PaymentRequirements

from buyer_api.hooks import BudgetGuardCore
from buyer_api.paid import (
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    TransportResponse,
)
from buyer_api.signer import Signer
from buyer_api.tools import PaidTools
from seller_api.main import (
    InMemoryReplayStore,
    SettleResult,
    VerifyResult,
    create_app,
)
from shared_python.in_memory_ledger import InMemoryLedger

TEST_SELLER = "0x" + "11" * 20
TEST_PRIVATE_SCALAR = int("11" * 32, 16)
TEST_PAYER = "0x19E7E376E7C213B7E7e7e46cc70A5dD086DAff2A"
TASK_ID = "task-1"


@dataclass
class FakeKmsSigner:
    """``KmsSignerPort`` double: records digests, signs real DER offline.

    ``scripted_ders`` (if any) are returned verbatim in order;
    ``scalar`` selects the signing key (wrong-key tests override it).
    """

    digests: list[bytes] = field(default_factory=list)
    scripted_ders: list[bytes] = field(default_factory=list)
    scalar: int = TEST_PRIVATE_SCALAR

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        if self.scripted_ders:
            return self.scripted_ders.pop(0)
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

        priv = ec.derive_private_key(self.scalar, ec.SECP256K1())
        return priv.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))


@dataclass
class FakeFacilitator:
    """Scripted seller ``FacilitatorPort`` double (mirrors seller conftest)."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    settle_success: bool = True
    verify_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)
    settle_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        self.verify_calls.append((payload, requirements))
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
        return SettleResult(
            success=self.settle_success,
            error_reason=None if self.settle_success else "settle_failed",
        )


class SellerTestTransport:
    """``SellerTransport`` over the seller app via ``TestClient``.

    Captures every request (method/path/params/json/headers) so tests can
    assert unsigned-then-signed request counts and dual proof headers.
    """

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self.requests: list[dict] = []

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
        except Exception:  # noqa: BLE001  (non-JSON body -> None, tests assert status)
            body = None
        return TransportResponse(
            status_code=response.status_code,
            json_body=body,
            headers=dict(response.headers),
        )


class DivergentAmountTransport:
    """Wraps a transport and rewrites the live 402 amount (ACC-034).

    Only the unsigned (no-proof) 402 response is mutated; the inner seller
    request count still proves the buyer never retried.
    """

    def __init__(self, inner: SellerTestTransport, amount: str = "99999") -> None:
        self._inner = inner
        self._amount = amount

    @property
    def requests(self) -> list[dict]:
        return self._inner.requests

    def request(self, method, path, params=None, json_body=None, headers=None):
        response = self._inner.request(method, path, params, json_body, headers)
        if response.status_code != 402 or not isinstance(response.json_body, dict):
            return response
        body = dict(response.json_body)
        accepts = [dict(entry) for entry in body.get("accepts", [])]
        for entry in accepts:
            entry["amount"] = self._amount
        body["accepts"] = accepts
        return TransportResponse(
            status_code=response.status_code,
            json_body=body,
            headers=response.headers,
        )


def build_seller_transport(fake: FakeFacilitator | None = None):
    """Return (transport, fake, client) wired through the seller seam."""
    fake = fake if fake is not None else FakeFacilitator()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
    )
    client = TestClient(app)
    return SellerTestTransport(client), fake, client


def make_stack(cap: float = 1.00, transport=None, kms: FakeKmsSigner | None = None):
    """Compose ledger+core, signer, recorder, executor, paid tools (offline)."""
    ledger = InMemoryLedger()
    ledger.set_cap(TASK_ID, cap)
    kms = kms if kms is not None else FakeKmsSigner()
    signer = Signer(kms_signer=kms, seller_address=TEST_SELLER)
    recorder = InMemoryMismatchRecorder()
    core = BudgetGuardCore(ledger)
    seller_transport, fake, client = build_seller_transport()
    transport = transport if transport is not None else seller_transport
    executor = PaidCallExecutor(
        guard_core=core,
        signer=signer,
        transport=transport,
        recorder=recorder,
        payer=TEST_PAYER,
    )
    return SimpleNamespace(
        ledger=ledger,
        kms=kms,
        signer=signer,
        recorder=recorder,
        core=core,
        transport=transport,
        seller_transport=seller_transport,
        fake_facilitator=fake,
        client=client,
        executor=executor,
        tools=PaidTools(executor),
        task_id=TASK_ID,
    )


@pytest.fixture
def fake_kms() -> FakeKmsSigner:
    return FakeKmsSigner()


@pytest.fixture
def signer(fake_kms) -> Signer:
    return Signer(kms_signer=fake_kms, seller_address=TEST_SELLER)


@pytest.fixture
def stack():
    return make_stack()
