"""HttpFacilitatorAdapter unit tests (Plan 18 §2.3 production adapter).

The adapter is exercised with a fake sync facilitator client injected via
its ``client=`` seam — no network and no real facilitator URL is contacted.
Client exceptions propagate out of the adapter by design; the app gate maps
them to 402 (covered in test_payment_verify.py). Only decoding is absorbed
adapter-side, fail-closed.
"""

import logging
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from x402 import (
    PaymentPayload,
    PaymentPayloadV1,
    PaymentRequirements,
    SettleResponse,
    VerifyResponse,
)
from x402.http import (
    DEFAULT_FACILITATOR_URL,
    FacilitatorConfig,
    decode_payment_response_header,
    encode_payment_signature_header,
)

import seller_api.main as main_module
from seller_api.main import (
    HttpFacilitatorAdapter,
    SettleResult,
    VerifyResult,
    create_app,
    payment_requirements_for,
)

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


# ---------------------------------------------------------------------------
# Plan 42: CDP facilitator selection (C1-C6). Fake factories only; sentinel
# strings stand in for env values and are never real key material.
# ---------------------------------------------------------------------------
_CDP_URL = "https://api.cdp.coinbase.com/platform/v2/x402"
_SENTINEL_ID = "sentinel-cdp-id-9f27d1"
_SENTINEL_SECRET = "sentinel-cdp-secret-9f27d1"
_ENV_NAMES = ("CDP_API_KEY_ID", "CDP_API_KEY_SECRET", "FACILITATOR_URL")


class _CountingCDPFactory:
    def __init__(self, exc=None):
        self.calls = 0
        self.headers_calls = []
        self.config = {"url": _CDP_URL, "create_headers": self._create_headers}
        self.exc = exc

    def _create_headers(self, *args, **kwargs):
        self.headers_calls.append((args, kwargs))
        return {}

    def __call__(self):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return self.config


class _CapturingHTTPFactory:
    def __init__(self, client=None):
        self.configs = []
        self.clients = []
        self._client = client

    def __call__(self, config):
        self.configs.append(config)
        client = self._client or FakeSyncFacilitatorClient()
        self.clients.append(client)
        return client


def _apply_env(monkeypatch, *, key_id=None, key_secret=None, facilitator_url=None):
    values = {
        "CDP_API_KEY_ID": key_id,
        "CDP_API_KEY_SECRET": key_secret,
        "FACILITATOR_URL": facilitator_url,
    }
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        if value is not None:
            monkeypatch.setenv(name, value)


def _factory_adapter(cdp_factory, http_factory, **kwargs):
    return HttpFacilitatorAdapter(
        cdp_config_factory=cdp_factory,
        http_client_factory=http_factory,
        **kwargs,
    )


# C1 rows -------------------------------------------------------------------
def test_cdp_both_set_dict_passed_by_identity_and_factory_never_calls_headers(
    monkeypatch,
):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert cdp.calls == 0 and http.configs == []

    result = adapter.verify(_encoded_payload(), REQUIREMENTS)

    assert result.is_valid is True
    assert cdp.calls == 1
    assert len(http.configs) == 1
    assert http.configs[0] is cdp.config
    assert http.configs[0]["create_headers"] is cdp.config["create_headers"]
    assert cdp.headers_calls == []
    assert len(http.clients[0].verify_calls) == 1


def test_cdp_selection_is_lazy_and_cached_across_two_ops(monkeypatch):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert cdp.calls == 0 and http.configs == []

    undecodable = adapter.verify("!!!not-a-payment-payload!!!", REQUIREMENTS)
    assert undecodable.is_valid is False
    assert cdp.calls == 0 and http.configs == []

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True
    assert adapter.settle(_encoded_payload(), REQUIREMENTS).success is True
    assert cdp.calls == 1
    assert len(http.configs) == 1
    assert len(http.clients) == 1
    assert len(http.clients[0].verify_calls) == 1
    assert len(http.clients[0].settle_calls) == 1


def test_cdp_beats_facilitator_url_env(monkeypatch):
    _apply_env(
        monkeypatch,
        key_id=_SENTINEL_ID,
        key_secret=_SENTINEL_SECRET,
        facilitator_url="http://env-facilitator.example",
    )
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert adapter._url == "http://env-facilitator.example"

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 1
    assert http.configs[0] is cdp.config
    assert isinstance(http.configs[0], dict)


def test_explicit_facilitator_url_beats_cdp_env(monkeypatch):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(
        cdp, http, facilitator_url="http://explicit.example"
    )

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 0
    assert len(http.configs) == 1
    assert isinstance(http.configs[0], FacilitatorConfig)
    assert http.configs[0].url == "http://explicit.example"


def test_empty_explicit_facilitator_url_does_not_beat_cdp_env(monkeypatch):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http, facilitator_url="")

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 1
    assert http.configs[0] is cdp.config


def test_cdp_absent_facilitator_url_env_uses_env_url(monkeypatch):
    _apply_env(monkeypatch, facilitator_url="http://env-facilitator.example")
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert adapter._url == "http://env-facilitator.example"

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 0
    assert isinstance(http.configs[0], FacilitatorConfig)
    assert http.configs[0].url == "http://env-facilitator.example"


def test_cdp_absent_and_no_url_env_uses_lib_default(monkeypatch):
    _apply_env(monkeypatch)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert adapter._url == DEFAULT_FACILITATOR_URL

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 0
    assert isinstance(http.configs[0], FacilitatorConfig)
    assert http.configs[0].url == DEFAULT_FACILITATOR_URL


@pytest.mark.parametrize(
    ("key_id", "key_secret"),
    [("   ", "   "), ("", ""), ("\t", "  "), (None, None)],
)
def test_cdp_whitespace_only_values_are_treated_absent(
    monkeypatch, key_id, key_secret
):
    _apply_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert cdp.calls == 0
    assert http.configs[0].url == "http://env-facilitator.example"


@pytest.mark.parametrize(
    ("key_id", "key_secret", "facilitator_url"),
    [
        (_SENTINEL_ID, _SENTINEL_SECRET, None),
        (_SENTINEL_ID, None, None),
        (None, _SENTINEL_SECRET, None),
        (None, None, "http://env-facilitator.example"),
        (None, None, None),
    ],
)
def test_injected_client_bypasses_factories_and_env(
    monkeypatch, key_id, key_secret, facilitator_url
):
    _apply_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url=facilitator_url,
    )
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    injected = FakeSyncFacilitatorClient()
    adapter = _factory_adapter(cdp, http, client=injected)

    assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True
    assert adapter.settle(_encoded_payload(), REQUIREMENTS).success is True

    assert cdp.calls == 0
    assert http.configs == []
    assert len(injected.verify_calls) == 1
    assert len(injected.settle_calls) == 1


# C2 rows -------------------------------------------------------------------
_PARTIAL_CASES = [
    (_SENTINEL_ID, None),
    (None, _SENTINEL_SECRET),
    (_SENTINEL_ID, "   "),
    ("   ", _SENTINEL_SECRET),
]


@pytest.mark.parametrize(("key_id", "key_secret"), _PARTIAL_CASES)
def test_partial_cdp_env_raises_at_first_paid_call_without_fallback(
    monkeypatch, key_id, key_secret
):
    _apply_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)
    assert cdp.calls == 0 and http.configs == []

    with pytest.raises(ValueError) as excinfo:
        adapter.verify(_encoded_payload(), REQUIREMENTS)
    message = str(excinfo.value)
    assert message == (
        "CDP_API_KEY_ID and CDP_API_KEY_SECRET must both be set "
        "(or both unset)"
    )
    assert "CDP_API_KEY_ID" in message
    assert "CDP_API_KEY_SECRET" in message
    assert _SENTINEL_ID not in message
    assert _SENTINEL_SECRET not in message
    assert cdp.calls == 0
    assert http.configs == []

    with pytest.raises(ValueError):
        adapter.settle(_encoded_payload(), REQUIREMENTS)
    assert cdp.calls == 0 and http.configs == []


@pytest.mark.parametrize(("key_id", "key_secret"), _PARTIAL_CASES)
def test_partial_cdp_env_create_app_offers_200_and_paid_route_402(
    monkeypatch, key_id, key_secret
):
    _apply_env(
        monkeypatch,
        key_id=key_id,
        key_secret=key_secret,
        facilitator_url="http://env-facilitator.example",
    )
    app = create_app(seller_address=SELLER)
    client = TestClient(app)

    offers = client.get("/offers")
    assert offers.status_code == 200
    assert offers.json()["seller"] == SELLER
    assert offers.json()["network"] == "eip155:84532"

    proof = _encoded_payload(
        payment_requirements_for("aggregator_coupons", SELLER)
    )
    paid = client.get(
        "/agregador/cupons", headers={"X-PAYMENT": proof}
    )
    assert paid.status_code == 402
    body = paid.json()
    assert body["error"] == "Payment required"
    assert body["accepts"][0]["amount"] == "10000"
    assert body["extensions"] == {"seller": SELLER, "network": "eip155:84532"}
    assert "coupons" not in body
    assert _SENTINEL_ID not in paid.text
    assert _SENTINEL_SECRET not in paid.text


# C3 row --------------------------------------------------------------------
def test_no_cdp_import_on_legacy_injected_or_fake_factory_paths():
    script = (
        "import os, sys\n"
        "for name in ('CDP_API_KEY_ID', 'CDP_API_KEY_SECRET', "
        "'FACILITATOR_URL'):\n"
        "    os.environ.pop(name, None)\n"
        "from x402 import PaymentPayload, PaymentRequirements\n"
        "from x402.http import encode_payment_signature_header\n"
        "from seller_api.main import HttpFacilitatorAdapter, create_app\n"
        "assert 'cdp' not in sys.modules, 'cdp imported at module import'\n"
        "app = create_app()\n"
        "assert 'cdp' not in sys.modules, 'cdp imported by create_app'\n"
        "req = PaymentRequirements(scheme='exact', network='eip155:84532', "
        "asset='0x036CbD53842c5426634e7929541eC2318f3dCF7e', amount='20000', "
        "pay_to='0x' + '11' * 20, max_timeout_seconds=3600)\n"
        "payload = PaymentPayload(x402_version=2, "
        "payload={'signature': '0xabc', 'authorization': {}}, accepted=req)\n"
        "encoded = encode_payment_signature_header(payload)\n"
        "class Resp:\n"
        "    is_valid = True\n"
        "    invalid_reason = None\n"
        "    invalid_message = None\n"
        "    payer = '0x' + '22' * 20\n"
        "    success = True\n"
        "    error_reason = None\n"
        "    error_message = None\n"
        "    transaction = '0xtx123'\n"
        "    network = req.network\n"
        "    amount = '20000'\n"
        "class Stub:\n"
        "    def verify(self, payload, requirements):\n"
        "        return Resp()\n"
        "    def settle(self, payload, requirements):\n"
        "        return Resp()\n"
        "legacy = HttpFacilitatorAdapter("
        "facilitator_url='http://legacy.example', "
        "http_client_factory=lambda config: Stub())\n"
        "assert legacy.verify(encoded, req).is_valid is True\n"
        "assert 'cdp' not in sys.modules, 'cdp imported by legacy row'\n"
        "injected = HttpFacilitatorAdapter(client=Stub())\n"
        "assert injected.verify(encoded, req).is_valid is True\n"
        "assert 'cdp' not in sys.modules, 'cdp imported by injected row'\n"
        "os.environ['CDP_API_KEY_ID'] = 'fake-id'\n"
        "os.environ['CDP_API_KEY_SECRET'] = 'fake-secret'\n"
        "cdp_row = HttpFacilitatorAdapter("
        "cdp_config_factory=lambda: {'url': 'http://cdp.example', "
        "'create_headers': lambda path=None: {}}, "
        "http_client_factory=lambda config: Stub())\n"
        "assert cdp_row.verify(encoded, req).is_valid is True\n"
        "assert 'cdp' not in sys.modules, 'cdp imported by fake CDP row'\n"
        "print('IMPORT-SAFE')\n"
    )
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in _ENV_NAMES
    }
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "IMPORT-SAFE" in completed.stdout


# C4 rows -------------------------------------------------------------------
def _passthrough_script(adapter, client):
    other = REQUIREMENTS.model_copy(update={"amount": "30000"})

    result = adapter.verify(_encoded_payload(), other)
    assert result.is_valid is True
    assert result.payer == "0x" + "22" * 20
    assert result.requirements == REQUIREMENTS
    assert client.verify_calls[0][1] == other

    client.verify_response = VerifyResponse(
        is_valid=False,
        invalid_reason="invalid_signature",
        invalid_message="signature recovery failed",
    )
    result = adapter.verify(_encoded_payload(), REQUIREMENTS)
    assert result.is_valid is False
    assert result.invalid_reason == "invalid_signature"
    assert result.invalid_message == "signature recovery failed"

    settle = adapter.settle(_encoded_payload(), REQUIREMENTS)
    assert settle.success is True
    assert settle.response_header is not None
    decoded = decode_payment_response_header(settle.response_header)
    assert decoded.success is True
    assert decoded.transaction == "0xtx123"

    client.settle_response = SettleResponse(
        success=False,
        transaction="",
        network="eip155:84532",
        error_reason="insufficient_funds",
        error_message="payer balance too low",
    )
    settle = adapter.settle(_encoded_payload(), REQUIREMENTS)
    assert settle.success is False
    assert settle.response_header is None
    assert settle.error_reason == "insufficient_funds"
    assert settle.error_message == "payer balance too low"

    verify_before = len(client.verify_calls)
    settle_before = len(client.settle_calls)
    assert (
        adapter.verify("!!!not-a-payment-payload!!!", REQUIREMENTS).invalid_reason
        == "undecodable_payload"
    )
    assert (
        adapter.settle("!!!not-a-payment-payload!!!", REQUIREMENTS).error_reason
        == "undecodable_payload"
    )
    assert len(client.verify_calls) == verify_before
    assert len(client.settle_calls) == settle_before

    client.verify_exc = RuntimeError("facilitator unreachable")
    with pytest.raises(RuntimeError, match="facilitator unreachable"):
        adapter.verify(_encoded_payload(), REQUIREMENTS)
    client.verify_exc = None
    client.settle_exc = RuntimeError("settle unreachable")
    with pytest.raises(RuntimeError, match="settle unreachable"):
        adapter.settle(_encoded_payload(), REQUIREMENTS)


@pytest.mark.parametrize("mode", ["legacy", "cdp"])
def test_passthrough_parity_in_legacy_and_cdp_modes(monkeypatch, mode):
    scripted = FakeSyncFacilitatorClient()
    http = _CapturingHTTPFactory(client=scripted)
    cdp = _CountingCDPFactory()
    if mode == "cdp":
        _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
        adapter = _factory_adapter(cdp, http)
    else:
        _apply_env(monkeypatch)
        adapter = _factory_adapter(
            cdp, http, facilitator_url="http://explicit.example"
        )

    _passthrough_script(adapter, scripted)

    if mode == "cdp":
        assert cdp.calls == 1
        assert http.configs[0] is cdp.config
        assert cdp.headers_calls == []
    else:
        assert cdp.calls == 0
        assert isinstance(http.configs[0], FacilitatorConfig)
        assert http.configs[0].url == "http://explicit.example"


# C5 rows -------------------------------------------------------------------
def test_sentinel_hygiene_after_cdp_selection(monkeypatch, caplog, capsys):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    adapter = _factory_adapter(cdp, http)

    with caplog.at_level(logging.DEBUG):
        assert adapter.verify(_encoded_payload(), REQUIREMENTS).is_valid is True

    assert _SENTINEL_ID not in repr(adapter)
    assert _SENTINEL_SECRET not in repr(adapter)
    assert _SENTINEL_ID not in caplog.text
    assert _SENTINEL_SECRET not in caplog.text
    captured = capsys.readouterr()
    assert _SENTINEL_ID not in captured.out + captured.err
    assert _SENTINEL_SECRET not in captured.out + captured.err
    for value in vars(adapter).values():
        assert value != _SENTINEL_ID
        assert value != _SENTINEL_SECRET
        assert value is not cdp.config
        assert value != cdp.config


def test_sentinel_hygiene_on_partial_env_exception(monkeypatch, caplog):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID)
    adapter = _factory_adapter(_CountingCDPFactory(), _CapturingHTTPFactory())

    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError) as excinfo:
        adapter.verify(_encoded_payload(), REQUIREMENTS)

    message = str(excinfo.value)
    assert "CDP_API_KEY_ID" in message
    assert "CDP_API_KEY_SECRET" in message
    assert _SENTINEL_ID not in message
    assert _SENTINEL_ID not in repr(adapter)
    assert _SENTINEL_ID not in caplog.text
    for value in vars(adapter).values():
        assert value != _SENTINEL_ID


def test_sentinel_hygiene_on_cdp_factory_exception(monkeypatch, caplog):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory(exc=RuntimeError("cdp factory failed"))
    adapter = _factory_adapter(cdp, _CapturingHTTPFactory())

    with caplog.at_level(logging.DEBUG), pytest.raises(
        RuntimeError, match="cdp factory failed"
    ):
        adapter.verify(_encoded_payload(), REQUIREMENTS)

    assert _SENTINEL_ID not in caplog.text
    assert _SENTINEL_SECRET not in caplog.text
    for value in vars(adapter).values():
        assert value != _SENTINEL_ID
        assert value != _SENTINEL_SECRET
        assert value is not cdp.config


# C6 rows -------------------------------------------------------------------
class _RecordingPort:
    """Minimal in-file FacilitatorPort fake for the C6 injected-port row.

    A bare ``from conftest import ...`` inside the test body resolves to
    ``features/conftest.py`` under full-suite prepend collection (module
    basename collision), so this file-local port avoids that seam entirely.
    Recorded calls are asserted by the test; outcomes are always success.
    """

    def __init__(self):
        self.verify_calls = []
        self.settle_calls = []

    def verify(self, payload, requirements):
        self.verify_calls.append((payload, requirements))
        return VerifyResult(is_valid=True, requirements=requirements)

    def settle(self, payload, requirements):
        self.settle_calls.append((payload, requirements))
        return SettleResult(success=True)


def _post_shipping_quotes(client):
    proof = _encoded_payload(payment_requirements_for("shipping_quotes", SELLER))
    return client.post(
        "/entregas/cotacoes",
        json={"store": "libre_store", "postal_code": "01310-000", "cart": []},
        headers={"PAYMENT-SIGNATURE": proof},
    )


def test_create_app_injected_facilitator_serves_with_cdp_env(monkeypatch):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    built = []

    class _SpyAdapter(HttpFacilitatorAdapter):
        def __init__(self, *args, **kwargs):
            built.append(self)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(main_module, "HttpFacilitatorAdapter", _SpyAdapter)
    fake = _RecordingPort()
    app = create_app(seller_address=SELLER, facilitator=fake)
    client = TestClient(app)

    assert built == []
    assert client.get("/offers").status_code == 200
    paid = _post_shipping_quotes(client)
    assert paid.status_code == 200
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_create_app_facilitator_url_forwarding_beats_cdp_env(monkeypatch):
    _apply_env(monkeypatch, key_id=_SENTINEL_ID, key_secret=_SENTINEL_SECRET)
    cdp = _CountingCDPFactory()
    http = _CapturingHTTPFactory()
    built = []

    class _SpyAdapter(HttpFacilitatorAdapter):
        def __init__(self, facilitator_url=None, client=None, **kwargs):
            built.append(self)
            super().__init__(
                facilitator_url,
                client=client,
                cdp_config_factory=cdp,
                http_client_factory=http,
                **kwargs,
            )

    monkeypatch.setattr(main_module, "HttpFacilitatorAdapter", _SpyAdapter)
    app = create_app(
        seller_address=SELLER, facilitator_url="http://explicit.example"
    )

    assert len(built) == 1
    assert built[0]._url == "http://explicit.example"

    client = TestClient(app)
    paid = _post_shipping_quotes(client)
    assert paid.status_code == 200
    assert cdp.calls == 0
    assert isinstance(http.configs[0], FacilitatorConfig)
    assert http.configs[0].url == "http://explicit.example"
