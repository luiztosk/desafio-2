"""KMS payer derivation tests (Plan 45 §4.4 deferral slice).

Pins DER -> Ethereum address derivation (Keccak-256, EIP-55), the
``derive_payer_address`` KMS seam (injected client, no-key refusal,
default-client cache), and the ``PaidCallExecutor`` payer guard.
All offline: cryptography generates test keys locally; fake KMS
clients record calls. No network, no real AWS.
"""

import sys
import types
from dataclasses import dataclass, field

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from buyer_api import signer as signer_module
from buyer_api.hooks import BudgetGuardCore
from buyer_api.paid import (
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    TransportResponse,
)
from buyer_api.signer import (
    Signer,
    address_from_public_key_der,
    derive_payer_address,
)
from shared_python.in_memory_ledger import InMemoryLedger

TEST_SELLER = "0x" + "11" * 20
TEST_PAYER = "0x" + "22" * 20
ZERO_ADDRESS = "0x" + "00" * 20

PRIV1_ADDRESS = "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf"
PRIV2_HEX = (
    "ac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
)
PRIV2_ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"


def _spki_der(private_key) -> bytes:
    return private_key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _secp256k1_der(priv_int: int) -> bytes:
    key = ec.derive_private_key(priv_int, ec.SECP256K1())
    return _spki_der(key)


PRIV1_DER = _secp256k1_der(1)
PRIV2_DER = _secp256k1_der(int(PRIV2_HEX, 16))


@dataclass
class FakeKmsGetPublicKeyClient:
    """KMS client double: records KeyId kwargs, scripted responses/errors."""

    response: dict = field(default_factory=lambda: {"PublicKey": PRIV1_DER})
    exc: Exception | None = None
    calls: list = field(default_factory=list)

    def get_public_key(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.response


@dataclass
class FakeKmsSigner:
    digests: list = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        return b"\x00" * 32


class StubTransport:
    def __init__(self, responses=()):
        self._responses = list(responses)
        self.calls: list = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append((method, path, params, json_body, headers))
        return self._responses.pop(0) if self._responses else TransportResponse(200)


@pytest.fixture(autouse=True)
def _clear_payer_cache():
    signer_module._PAYER_ADDRESS_CACHE.clear()
    yield
    signer_module._PAYER_ADDRESS_CACHE.clear()


# ---------------------------------------------------------------------------
# 1. Address vectors
# ---------------------------------------------------------------------------
def test_address_from_public_key_der_priv1_vector():
    assert address_from_public_key_der(PRIV1_DER) == PRIV1_ADDRESS


def test_address_from_public_key_der_priv2_vector():
    assert address_from_public_key_der(PRIV2_DER) == PRIV2_ADDRESS


def test_address_from_public_key_der_accepts_bytearray():
    assert address_from_public_key_der(bytearray(PRIV1_DER)) == PRIV1_ADDRESS


# ---------------------------------------------------------------------------
# 2. Invalid DER refused
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "der",
    [
        b"",
        b"garbage",
        _spki_der(rsa.generate_private_key(public_exponent=65537, key_size=2048)),
        _spki_der(ec.generate_private_key(ec.SECP256R1())),
        _spki_der(ec.generate_private_key(ec.SECP384R1())),
    ],
    ids=["empty", "garbage", "rsa", "secp256r1", "secp384r1"],
)
def test_address_from_public_key_der_invalid_refused(der):
    with pytest.raises(ValueError):
        address_from_public_key_der(der)


# ---------------------------------------------------------------------------
# 3. Fake KMS client derivation
# ---------------------------------------------------------------------------
def test_derive_payer_address_injected_client_records_key_id():
    fake = FakeKmsGetPublicKeyClient()
    result = derive_payer_address(key_id="test-key-1", kms_client=fake)
    assert result == PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "test-key-1"}]


def test_derive_payer_address_missing_public_key_value_error():
    fake = FakeKmsGetPublicKeyClient(response={})
    with pytest.raises(ValueError):
        derive_payer_address(key_id="test-key-1", kms_client=fake)
    assert fake.calls == [{"KeyId": "test-key-1"}]


def test_derive_payer_address_none_public_key_value_error():
    fake = FakeKmsGetPublicKeyClient(response={"PublicKey": None})
    with pytest.raises(ValueError):
        derive_payer_address(key_id="test-key-1", kms_client=fake)


def test_derive_payer_address_client_exception_propagates():
    fake = FakeKmsGetPublicKeyClient(exc=RuntimeError("kms boom"))
    with pytest.raises(RuntimeError, match="kms boom"):
        derive_payer_address(key_id="test-key-1", kms_client=fake)


# ---------------------------------------------------------------------------
# 4. No key id -> refuse without touching any client
# ---------------------------------------------------------------------------
def test_derive_payer_address_no_key_refuses_without_client(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "")
    fake = FakeKmsGetPublicKeyClient()
    with pytest.raises(ValueError, match="X402_KMS_KEY_ID"):
        derive_payer_address(key_id="", kms_client=fake)
    assert fake.calls == []


def test_derive_payer_address_no_key_default_path_refuses(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "")
    with pytest.raises(ValueError, match="X402_KMS_KEY_ID"):
        derive_payer_address(key_id=None, kms_client=None)


def test_derive_payer_address_falls_back_to_module_key_id(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "module-fallback-key")
    fake = FakeKmsGetPublicKeyClient()
    result = derive_payer_address(key_id=None, kms_client=fake)
    assert result == PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "module-fallback-key"}]


# ---------------------------------------------------------------------------
# 5. Default-client cache via fake boto3 module
# ---------------------------------------------------------------------------
class _CountingBoto3:
    def __init__(self, der: bytes):
        self.der = der
        self.client_constructions = 0
        self.get_public_key_calls: list = []
        self.requested_services: list = []

    def client(self, service, **kwargs):
        self.client_constructions += 1
        self.requested_services.append(service)
        outer = self

        class _Client:
            def get_public_key(self, **kw):
                outer.get_public_key_calls.append(kw)
                return {"PublicKey": outer.der}

        return _Client()


@pytest.fixture
def fake_boto3(monkeypatch):
    module = _CountingBoto3(PRIV1_DER)
    fake_module = types.ModuleType("boto3")
    fake_module.client = module.client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake_module)
    return module


def test_derive_payer_address_default_client_cached(fake_boto3):
    first = derive_payer_address(key_id="cache-key-a")
    second = derive_payer_address(key_id="cache-key-a")
    assert first == PRIV1_ADDRESS
    assert second == PRIV1_ADDRESS
    assert fake_boto3.client_constructions == 1
    assert fake_boto3.requested_services == ["kms"]
    assert fake_boto3.get_public_key_calls == [{"KeyId": "cache-key-a"}]


def test_derive_payer_address_default_client_cache_per_key(fake_boto3):
    derive_payer_address(key_id="cache-key-a")
    derive_payer_address(key_id="cache-key-b")
    assert fake_boto3.client_constructions == 2
    assert fake_boto3.get_public_key_calls == [
        {"KeyId": "cache-key-a"},
        {"KeyId": "cache-key-b"},
    ]


def test_derive_payer_address_injected_client_never_cached():
    fake = FakeKmsGetPublicKeyClient()
    assert derive_payer_address(key_id="test-key-1", kms_client=fake) == PRIV1_ADDRESS
    assert derive_payer_address(key_id="test-key-1", kms_client=fake) == PRIV1_ADDRESS
    assert fake.calls == [{"KeyId": "test-key-1"}, {"KeyId": "test-key-1"}]
    assert signer_module._PAYER_ADDRESS_CACHE == {}


def test_derive_payer_address_injected_client_does_not_populate_cache_then_default_calls(
    fake_boto3,
):
    fake = FakeKmsGetPublicKeyClient()
    derive_payer_address(key_id="cache-key-a", kms_client=fake)
    assert signer_module._PAYER_ADDRESS_CACHE == {}
    # Default path still constructs a client and calls KMS for the same key.
    assert derive_payer_address(key_id="cache-key-a") == PRIV1_ADDRESS
    assert fake_boto3.get_public_key_calls == [{"KeyId": "cache-key-a"}]
    assert signer_module._PAYER_ADDRESS_CACHE == {"cache-key-a": PRIV1_ADDRESS}


# ---------------------------------------------------------------------------
# 6. Executor payer guard
# ---------------------------------------------------------------------------
def _guard_core():
    return BudgetGuardCore(InMemoryLedger())


def _executor(signer, payer_marker, transport=None):
    kwargs = {}
    if payer_marker != "omitted":
        kwargs["payer"] = payer_marker
    return PaidCallExecutor(
        guard_core=_guard_core(),
        signer=signer,
        transport=transport if transport is not None else StubTransport(),
        recorder=InMemoryMismatchRecorder(),
        **kwargs,
    )


def test_executor_guard_kms_backed_default_payer_refused():
    transport = StubTransport()
    signer = Signer(key_id="prod-like-key", seller_address=TEST_SELLER)
    with pytest.raises(ValueError) as excinfo:
        _executor(signer, "omitted", transport)
    message = str(excinfo.value)
    assert "payer" in message.lower()
    assert "KMS" in message
    assert transport.calls == []


@pytest.mark.parametrize(
    "payer",
    [ZERO_ADDRESS, "0X" + "00" * 20, "  " + ZERO_ADDRESS + "  ", "", None],
    ids=["zero", "zero-upper", "zero-padded", "empty", "none"],
)
def test_executor_guard_kms_backed_empty_or_zero_payer_refused(payer):
    signer = Signer(key_id="prod-like-key", seller_address=TEST_SELLER)
    with pytest.raises(ValueError) as excinfo:
        _executor(signer, payer)
    assert "payer" in str(excinfo.value).lower()
    assert "KMS" in str(excinfo.value)


def test_executor_guard_kms_backed_explicit_payer_allowed():
    signer = Signer(key_id="prod-like-key", seller_address=TEST_SELLER)
    executor = _executor(signer, TEST_PAYER)
    assert executor.payer == TEST_PAYER


def test_executor_guard_fake_port_signer_default_payer_allowed(monkeypatch):
    monkeypatch.setattr(signer_module, "KMS_KEY_ID", "")
    signer = Signer(kms_signer=FakeKmsSigner(), seller_address=TEST_SELLER)
    assert signer.key_id == ""
    executor = _executor(signer, "omitted")
    assert executor.payer == ZERO_ADDRESS


def test_executor_guard_duck_signer_without_key_id_allowed():
    signer = types.SimpleNamespace()
    executor = _executor(signer, "omitted")
    assert executor.payer == ZERO_ADDRESS
