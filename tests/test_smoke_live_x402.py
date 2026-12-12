"""Offline predicate tests for scripts/smoke_live_x402.py (Plan 35 §5, T1-T12).

Supplement only: no frozen ACC is claimed here. The script is loaded by
path (importlib) and exercised through the REAL Signer +
BudgetGuardCore + PaidCallExecutor + InMemoryLedger with a scripted
fake transport and a counting fake KMS port. No network (socket-block
fixture), no real HttpxSellerTransport/boto3 construction, no key
material anywhere.
"""

import hashlib
import importlib.util
import socket
from pathlib import Path

import pytest

from buyer_api.paid import TransportResponse

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "smoke_live_x402.py"

SELLER = "0x" + "11" * 20
PAYER = "0x" + "22" * 20
OTHER = "0x" + "99" * 20
ZERO = "0x" + "00" * 20
KMS_ID = "kms-key-0123abcd"
SECRET_VALUE = "raw-secret-value-never-printed"
TASK_ID = "task-smoke-1"
TOOL_USE_ID = "tu-smoke-1"


def _load_module(name: str = "smoke_live_x402_under_test"):
    if not SCRIPT_PATH.exists():
        # Mutation sandbox copies tests/ without scripts/ (Plan 35 §1.4:
        # the script is outside mutation scope) — skip, never error.
        pytest.skip(
            "smoke script missing outside the normal tree "
            "(mutation sandbox copy; script outside mutation scope)"
        )
    spec = importlib.util.spec_from_file_location(name, SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def smoke():
    return _load_module()


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """T12: any accidental socket use fails loudly in every test."""

    def _blocked(*args, **kwargs):
        raise AssertionError("network blocked in offline smoke tests")

    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)


@pytest.fixture
def forbidden_factories(monkeypatch, smoke):
    """Factories that must never be called (dry-run / refusal paths)."""
    counters = {"transport": 0, "kms": 0, "signer": 0}

    def make_raiser(key):
        def _raise(*args, **kwargs):
            counters[key] += 1
            raise AssertionError(f"{key} factory called on a no-touch path")

        return _raise

    monkeypatch.setattr(smoke, "HttpxSellerTransport", make_raiser("transport"))
    monkeypatch.setattr(smoke, "KmsSignerAdapter", make_raiser("kms"))
    monkeypatch.setattr(smoke, "Signer", make_raiser("signer"))
    return counters


class FakeKmsSigner:
    """Counting KmsSignerPort fake (through the real Signer)."""

    def __init__(self):
        self.digests = []

    @property
    def calls(self):
        return len(self.digests)

    def sign(self, digest):
        self.digests.append(digest)
        return hashlib.sha256(b"fake-kms:" + digest).digest()


class ScriptedTransport:
    """Queued-response transport recording every call."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": dict(params) if params else params,
                "json_body": json_body,
                "headers": dict(headers or {}),
            }
        )
        if not self._responses:
            raise AssertionError(f"unexpected extra transport call: {method} {path}")
        return self._responses.pop(0)


def offers_body(
    seller=SELLER,
    price=0.01,
    currency="USDC",
    network="eip155:84532",
    include_route=True,
):
    routes = [
        {
            "route": "/agregador/cupons",
            "price_usdc": price,
            "coverage": "all_stores",
            "refresh": "static",
        },
        {
            "route": "/loja/cupons/aplicaveis",
            "price_usdc": 0.03,
            "coverage": "per_store_cart",
            "refresh": "static",
        },
        {
            "route": "/entregas/cotacoes",
            "price_usdc": 0.02,
            "coverage": "per_store_postal_code",
            "refresh": "static",
        },
    ]
    if not include_route:
        routes = [r for r in routes if r["route"] != "/agregador/cupons"]
    return {
        "routes": routes,
        "currency": currency,
        "network": network,
        "seller": seller,
    }


def accepts_body(amount="10000", pay_to=SELLER):
    return {
        "accepts": [
            {
                "scheme": "exact",
                "amount": amount,
                "asset": "USDC",
                "network": "eip155:84532",
                "payTo": pay_to,
                "maxTimeoutSeconds": 3600,
            }
        ]
    }


def offers_response(**kwargs):
    return TransportResponse(200, offers_body(**kwargs), {})


def live_config(smoke, env=None):
    return smoke.parse_config(
        [
            "--live",
            "--seller-base-url",
            "https://seller.example",
            "--buyer-wallet-address",
            PAYER,
            "--kms-key-id",
            KMS_ID,
        ],
        env=env or {},
    )


def run_seam(smoke, transport, kms, cap=0.01, env=None):
    """Inject ledger/recorder/ids (test seam only; CLI never injects)."""
    from buyer_api.paid import InMemoryMismatchRecorder
    from shared_python.in_memory_ledger import InMemoryLedger

    ledger = InMemoryLedger()
    ledger.set_cap(TASK_ID, cap)
    recorder = InMemoryMismatchRecorder()
    config = live_config(smoke, env=env)
    rc = smoke.run_smoke(
        config,
        transport,
        kms,
        ledger=ledger,
        recorder=recorder,
        task_id=TASK_ID,
        tool_use_id=TOOL_USE_ID,
    )
    return rc, ledger, recorder


# ---------------------------------------------------------------------------
# T1 --help
# ---------------------------------------------------------------------------
def test_t1_help_exits_zero_and_has_no_route_or_key_flags(smoke, capsys):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--dry-run" in out and "--live" in out and "--kms-key-id" in out
    assert "--route" not in out  # D2: no --route in this slice
    assert "--private-key" not in out  # no key-material flag, ever


# ---------------------------------------------------------------------------
# T2 dry-run default
# ---------------------------------------------------------------------------
def test_t2_dry_run_default_touches_nothing(smoke, capsys, forbidden_factories):
    assert smoke.main([], env={}) == 0
    out = capsys.readouterr().out
    assert "GET /offers" in out
    assert "GET /agregador/cupons?limit=20" in out
    assert "PAYMENT-SIGNATURE" in out and "X-PAYMENT" in out
    assert "<redacted-proof-not-built-in-dry-run>" in out
    assert "kms_key_id_present: False" in out
    assert forbidden_factories == {"transport": 0, "kms": 0, "signer": 0}


def test_t2_dry_run_never_prints_kms_key_id_value(smoke, capsys, forbidden_factories):
    env = {
        "SELLER_BASE_URL": "https://seller.example",
        "BUYER_WALLET_ADDRESS": PAYER,
        "X402_KMS_KEY_ID": "super-secret-kms-id-value",
    }
    assert smoke.main(["--dry-run"], env=env) == 0
    out = capsys.readouterr().out
    assert "super-secret-kms-id-value" not in out
    assert "kms_key_id_present: True" in out
    assert PAYER in out  # payer is a public address, may be shown
    assert forbidden_factories == {"transport": 0, "kms": 0, "signer": 0}


# ---------------------------------------------------------------------------
# T3 dry-run refusals
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw_name",
    [
        "PRIVATE_KEY",
        "EVM_PRIVATE_KEY",
        "ETH_PRIVATE_KEY",
        "PRIVATE_KEY_HEX",
        "MNEMONIC",
        "SEED_PHRASE",
    ],
)
def test_t3_dry_run_raw_key_env_refused_by_name_only(
    smoke, capsys, forbidden_factories, raw_name
):
    assert smoke.main([], env={raw_name: SECRET_VALUE}) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert raw_name in combined
    assert SECRET_VALUE not in combined
    assert forbidden_factories == {"transport": 0, "kms": 0, "signer": 0}


def test_t3_live_and_dry_run_together_refused(smoke, capsys):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--live", "--dry-run"], env={})
    assert excinfo.value.code == 2


# ---------------------------------------------------------------------------
# T4 live refusal matrix (+ config precedence supplement)
# ---------------------------------------------------------------------------
VALID_ENV = {
    "SELLER_BASE_URL": "https://seller.example",
    "BUYER_WALLET_ADDRESS": PAYER,
    "X402_KMS_KEY_ID": KMS_ID,
}


@pytest.mark.parametrize(
    "env,needle",
    [
        pytest.param(
            {"BUYER_WALLET_ADDRESS": PAYER, "X402_KMS_KEY_ID": KMS_ID},
            "seller base URL missing",
            id="missing-base-url",
        ),
        pytest.param(
            {"SELLER_BASE_URL": "https://seller.example", "X402_KMS_KEY_ID": KMS_ID},
            "buyer wallet address missing",
            id="missing-payer",
        ),
        pytest.param(
            {
                "SELLER_BASE_URL": "https://seller.example",
                "BUYER_WALLET_ADDRESS": PAYER,
            },
            "KMS key id missing",
            id="missing-kms",
        ),
        pytest.param(
            {**VALID_ENV, "BUYER_WALLET_ADDRESS": ZERO},
            "zero address",
            id="zero-payer",
        ),
        pytest.param(
            {**VALID_ENV, "BUYER_WALLET_ADDRESS": "0x1234"},
            "malformed",
            id="malformed-payer-short",
        ),
        pytest.param(
            {**VALID_ENV, "BUYER_WALLET_ADDRESS": "not-an-address"},
            "malformed",
            id="malformed-payer-text",
        ),
        pytest.param(
            {**VALID_ENV, "X402_KMS_KEY_ID": "ab" * 32},
            "raw key material",
            id="kms-64hex",
        ),
        pytest.param(
            {**VALID_ENV, "X402_KMS_KEY_ID": "0x" + "cd" * 32},
            "raw key material",
            id="kms-0x64hex",
        ),
        pytest.param(
            {**VALID_ENV, "X402_KMS_KEY_ID": "AB" * 32},
            "raw key material",
            id="kms-64hex-uppercase",
        ),
        pytest.param(
            {**VALID_ENV, "PRIVATE_KEY": SECRET_VALUE},
            "PRIVATE_KEY",
            id="raw-private-key",
        ),
        pytest.param(
            {**VALID_ENV, "MNEMONIC": SECRET_VALUE},
            "MNEMONIC",
            id="raw-mnemonic",
        ),
    ],
)
def test_t4_live_refusal_matrix(smoke, capsys, forbidden_factories, env, needle):
    assert smoke.main(["--live"], env=env) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert needle in combined
    assert SECRET_VALUE not in combined
    assert KMS_ID not in combined  # key id value never printed
    assert forbidden_factories == {"transport": 0, "kms": 0, "signer": 0}


def test_t4_live_builder_refuses_fake_signer_port(smoke):
    config = live_config(smoke)
    fake_transport = ScriptedTransport([])
    with pytest.raises(ValueError, match="KmsSignerAdapter"):
        smoke.build_live_components(
            config, transport=fake_transport, signer_port=FakeKmsSigner()
        )
    assert fake_transport.calls == []


def test_config_precedence_cli_over_env_and_env_fallback(smoke):
    env = {
        "SELLER_BASE_URL": "https://env.example",
        "BUYER_WALLET_ADDRESS": OTHER,
        "X402_KMS_KEY_ID": "env-kms-id",
        "SELLER_ADDRESS": SELLER,
        "FACILITATOR_URL": "https://facilitator.example",
    }
    cli = smoke.parse_config(
        [
            "--live",
            "--seller-base-url",
            "https://cli.example",
            "--buyer-wallet-address",
            PAYER,
            "--kms-key-id",
            "cli-kms-id",
        ],
        env=env,
    )
    assert cli.seller_base_url == "https://cli.example"
    assert cli.buyer_wallet_address == PAYER
    assert cli.kms_key_id == "cli-kms-id"
    assert cli.expected_seller == SELLER
    assert cli.facilitator_url == "https://facilitator.example"
    from_env = smoke.parse_config(["--live"], env=env)
    assert from_env.seller_base_url == "https://env.example"
    assert from_env.buyer_wallet_address == OTHER
    assert from_env.kms_key_id == "env-kms-id"
    bare = smoke.parse_config([], env={})
    assert bare.mode == "dry-run"
    assert bare.facilitator_url == "https://x402.org/facilitator"
    assert bare.expected_seller is None


# ---------------------------------------------------------------------------
# T5 offers pins (drift aborts BEFORE reserve; KMS 0, ledger untouched)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "body_kwargs,env",
    [
        pytest.param({"price": 0.03}, {}, id="price-drift"),
        pytest.param({"network": "eip155:1"}, {}, id="network-drift"),
        pytest.param({"currency": "USDT"}, {}, id="currency-drift"),
        pytest.param({"include_route": False}, {}, id="missing-route"),
        pytest.param({}, {"SELLER_ADDRESS": OTHER}, id="env-seller-mismatch"),
        pytest.param({"seller": ZERO}, {}, id="zero-seller"),
    ],
)
def test_t5_offers_drift_aborts_before_reserve(smoke, capsys, body_kwargs, env):
    transport = ScriptedTransport([offers_response(**body_kwargs)])
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms, env=env)
    assert rc == 1
    out = capsys.readouterr().out
    assert "ABORT" in out and "offers drift" in out
    assert [c["path"] for c in transport.calls] == ["/offers"]
    assert kms.calls == 0
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_t5_offers_non200_aborts_before_reserve(smoke, capsys):
    transport = ScriptedTransport([TransportResponse(500, {"detail": "down"}, {})])
    kms = FakeKmsSigner()
    rc, ledger, _ = run_seam(smoke, transport, kms)
    assert rc == 1
    assert "offers_status_500" in capsys.readouterr().out
    assert len(transport.calls) == 1 and kms.calls == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_t5_parse_offers_returns_seller_and_rejects_zero(smoke):
    assert smoke.parse_offers(offers_body(), None) == SELLER
    assert smoke.parse_offers(offers_body(), SELLER) == SELLER
    with pytest.raises(ValueError, match="zero address"):
        smoke.parse_offers(offers_body(seller=ZERO), None)


# ---------------------------------------------------------------------------
# T6 happy offline path (fake facilitator semantics)
# ---------------------------------------------------------------------------
def _happy_transport(retry_headers):
    return ScriptedTransport(
        [
            offers_response(),
            TransportResponse(402, accepts_body(), {}),
            TransportResponse(
                200, {"coupons": [{"code": "PRIMEIRA30"}]}, retry_headers
            ),
        ]
    )


def test_t6_happy_path_settles_with_evidence(smoke, capsys):
    transport = _happy_transport({"PAYMENT-RESPONSE": "c2V0dGxlZA=="})
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 0
    assert "PRIMEIRA30" in out  # resource printed
    assert [c["path"] for c in transport.calls] == [
        "/offers",
        "/agregador/cupons",
        "/agregador/cupons",
    ]
    offers_call, unsigned, retry = transport.calls
    assert offers_call["headers"] == {}
    assert unsigned["headers"] == {}  # unsigned: no proof headers
    assert unsigned["params"] == {"limit": 20}
    assert set(retry["headers"]) == {"PAYMENT-SIGNATURE", "X-PAYMENT"}
    assert retry["headers"]["PAYMENT-SIGNATURE"] != ""
    assert retry["headers"]["PAYMENT-SIGNATURE"] == retry["headers"]["X-PAYMENT"]
    assert retry["method"] == unsigned["method"] == "GET"
    assert retry["params"] == unsigned["params"]
    assert kms.calls == 1  # signed exactly once
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.0)  # cap 0.01 spent


def test_t6_payment_response_header_is_case_insensitive(smoke, capsys):
    transport = _happy_transport({"payment-response": "c2V0dGxlZA=="})
    kms = FakeKmsSigner()
    rc, _, _ = run_seam(smoke, transport, kms)
    assert rc == 0
    assert kms.calls == 1


# ---------------------------------------------------------------------------
# T7 expected-A abort path (retry 402: release, no settle claim)
# ---------------------------------------------------------------------------
def test_t7_retry_402_aborts_without_spend(smoke, capsys):
    transport = ScriptedTransport(
        [
            offers_response(),
            TransportResponse(402, accepts_body(), {}),
            TransportResponse(402, {"detail": "verify rejected"}, {}),
        ]
    )
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ABORT: retry_status_402" in out
    assert "no spend" in out
    assert "settled-not-evidenced" not in out
    assert "OK:" not in out
    assert kms.calls == 1  # signed once, then rejected
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)  # released


# ---------------------------------------------------------------------------
# T8 mismatch path (accepts drift: recorder 1, KMS 0, no retry)
# ---------------------------------------------------------------------------
def test_t8_price_mismatch_records_once_and_never_signs(smoke, capsys):
    transport = ScriptedTransport(
        [
            offers_response(),
            TransportResponse(402, accepts_body(amount="99999"), {}),
        ]
    )
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "price_mismatch" in out and "recorder_count=1" in out
    assert kms.calls == 0
    assert [c["path"] for c in transport.calls] == ["/offers", "/agregador/cupons"]
    assert recorder.count == 1
    assert recorder.records[0]["tool"] == "aggregator_coupons"
    assert "amount" in recorder.records[0]["reason"].lower()
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)  # released


# ---------------------------------------------------------------------------
# T9 blocked path (injected ledger cap < price, run-seam only)
# ---------------------------------------------------------------------------
def test_t9_blocked_budget_never_calls_paid_route(smoke, capsys):
    transport = ScriptedTransport([offers_response()])
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms, cap=0.005)
    out = capsys.readouterr().out
    assert rc == 1
    assert "blocked" in out
    # Only the free /offers call happened; zero paid transport calls.
    assert [c["path"] for c in transport.calls] == ["/offers"]
    assert kms.calls == 0
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.005)


# ---------------------------------------------------------------------------
# T10 unsigned != 402
# ---------------------------------------------------------------------------
def test_t10_unsigned_200_is_error_and_never_signs(smoke, capsys):
    transport = ScriptedTransport(
        [offers_response(), TransportResponse(200, {"coupons": []}, {})]
    )
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ABORT" in out and "unexpected_status_200" in out
    assert kms.calls == 0
    assert len(transport.calls) == 2
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


# ---------------------------------------------------------------------------
# T11 200 without settle evidence (D6)
# ---------------------------------------------------------------------------
def test_t11_200_without_payment_response_is_not_evidence(smoke, capsys):
    transport = _happy_transport({})
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "settled-not-evidenced" in out
    assert "PRIMEIRA30" in out  # resource still printed
    assert "OK:" not in out
    assert kms.calls == 1
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.0)


def test_t11_empty_payment_response_header_is_not_evidence(smoke, capsys):
    transport = _happy_transport({"PAYMENT-RESPONSE": ""})
    kms = FakeKmsSigner()
    rc, _, _ = run_seam(smoke, transport, kms)
    assert rc == 1
    assert "settled-not-evidenced" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# T12 import safety (fresh load under patched factories; socket-blocked)
# ---------------------------------------------------------------------------
def test_t12_import_constructs_no_transport_or_kms(monkeypatch):
    import buyer_api.paid as paid_module
    import buyer_api.signer as signer_module

    counters = {"transport": 0, "kms": 0}

    def make_raiser(key):
        def _raise(*args, **kwargs):
            counters[key] += 1
            raise AssertionError("factory called during import")

        return _raise

    monkeypatch.setattr(paid_module, "HttpxSellerTransport", make_raiser("transport"))
    monkeypatch.setattr(signer_module, "KmsSignerAdapter", make_raiser("kms"))
    fresh = _load_module("smoke_live_x402_fresh_import")
    # The patches really took effect in the fresh module namespace...
    assert fresh.HttpxSellerTransport is paid_module.HttpxSellerTransport
    assert fresh.KmsSignerAdapter is signer_module.KmsSignerAdapter
    # ...yet importing constructed/called nothing.
    assert counters == {"transport": 0, "kms": 0}
    assert callable(fresh.main)


# ---------------------------------------------------------------------------
# Hardender gap-fill: predicates without a killing assertion in the original
# 39 (unknown arg, sandbox guard, whitespace header, retry non-402 else
# branch, malformed parse_offers legs, offers transport failure, builder
# wrap/passthrough). All offline: fake transport/KMS only, socket-blocked.
# ---------------------------------------------------------------------------
def test_unknown_arg_refused_exit_2(smoke, capsys, forbidden_factories):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--bogus-flag"], env={})
    assert excinfo.value.code == 2
    captured = capsys.readouterr()
    assert "unrecognized arguments" in captured.err
    assert "--bogus-flag" in captured.err
    assert forbidden_factories == {"transport": 0, "kms": 0, "signer": 0}


def test_sandbox_skip_guard_skips_when_script_missing(monkeypatch):
    import sys

    monkeypatch.setattr(
        sys.modules[__name__],
        "SCRIPT_PATH",
        Path("/definitely/missing/scripts/smoke_live_x402.py"),
    )
    with pytest.raises(pytest.skip.Exception, match="mutation sandbox"):
        _load_module("smoke_live_x402_missing_script_probe")


def test_t11_whitespace_payment_response_is_not_evidence(smoke, capsys):
    transport = _happy_transport({"PAYMENT-RESPONSE": "   "})
    kms = FakeKmsSigner()
    rc, _, _ = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "settled-not-evidenced" in out
    assert "OK:" not in out
    assert kms.calls == 1


def test_retry_non402_error_aborts_without_spend_claim(smoke, capsys):
    transport = ScriptedTransport(
        [
            offers_response(),
            TransportResponse(402, accepts_body(), {}),
            TransportResponse(500, {"detail": "facilitator down"}, {}),
        ]
    )
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ABORT: executor error result" in out
    assert "unexpected_status_500" in out
    assert "retry_status_402" not in out
    assert "OK:" not in out
    assert [c["path"] for c in transport.calls] == [
        "/offers",
        "/agregador/cupons",
        "/agregador/cupons",
    ]
    assert kms.calls == 1
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)  # released


def test_parse_offers_rejects_malformed_body_price_and_seller(smoke):
    with pytest.raises(TypeError, match="not a JSON object"):
        smoke.parse_offers("not-a-dict", None)
    bad_routes = offers_body()
    bad_routes["routes"] = "not-a-list"
    with pytest.raises(TypeError, match="routes is not a list"):
        smoke.parse_offers(bad_routes, None)
    with pytest.raises(ValueError, match="price drift"):
        smoke.parse_offers(offers_body(price="bogus"), None)
    with pytest.raises(ValueError, match="missing or malformed"):
        smoke.parse_offers(offers_body(seller="not-an-address"), None)
    missing_seller = offers_body()
    del missing_seller["seller"]
    with pytest.raises(ValueError, match="missing or malformed"):
        smoke.parse_offers(missing_seller, None)
    # Seller/env comparison is case-insensitive on both sides.
    mixed = "0x" + "aB" * 20
    assert smoke.parse_offers(offers_body(seller=mixed), "0x" + "Ab" * 20) == mixed


def test_offers_transport_exception_aborts_before_kms(smoke, capsys):
    class ExplodingTransport:
        def __init__(self):
            self.calls = []

        def request(self, method, path, params=None, json_body=None, headers=None):
            self.calls.append({"method": method, "path": path})
            raise RuntimeError("boom-offline")

    transport = ExplodingTransport()
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "offers transport failed" in out
    assert "RuntimeError" in out and "boom-offline" in out
    assert transport.calls == [{"method": "GET", "path": "/offers"}]
    assert kms.calls == 0
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_build_live_components_wraps_and_passes_through(smoke):
    config = live_config(smoke)
    plain = ScriptedTransport([])
    adapter = smoke.KmsSignerAdapter(KMS_ID)  # lazy: no boto3/network on init
    components = smoke.build_live_components(
        config, transport=plain, signer_port=adapter
    )
    assert isinstance(components.transport, smoke.RecordingTransport)
    assert components.transport.inner is plain
    assert components.signer_port is adapter
    recording = smoke.RecordingTransport(plain)
    passthrough = smoke.build_live_components(
        config, transport=recording, signer_port=adapter
    )
    assert passthrough.transport is recording
    assert passthrough.signer_port is adapter


# ---------------------------------------------------------------------------
# Hardender round 2: accumulation/boundary/strip predicates, per-leg offers
# messages, dry-run placeholders, executor-exception branch, unsigned-500,
# main --live wiring, helper units, socket-fixture meta-test.
# ---------------------------------------------------------------------------
def test_preflight_accumulates_all_refusals_and_dry_run_only_raw_keys(smoke):
    live_empty = smoke.SmokeConfig(mode="live")
    reasons = smoke.preflight_refusals(live_empty, env={})
    joined = "\n".join(reasons)
    assert len(reasons) == 3
    assert "seller base URL missing" in joined
    assert "buyer wallet address missing" in joined
    assert "KMS key id missing" in joined
    # Dry-run never checks live config; only raw-key envs refuse there.
    assert smoke.preflight_refusals(smoke.SmokeConfig(mode="dry-run"), env={}) == []
    dry_raw = smoke.preflight_refusals(
        smoke.SmokeConfig(mode="dry-run"), env={"PRIVATE_KEY": SECRET_VALUE}
    )
    assert len(dry_raw) == 1 and "PRIVATE_KEY" in dry_raw[0]
    assert "seller base URL missing" not in dry_raw[0]
    # Live mode accumulates raw-key AND missing-config refusals together.
    live_raw = smoke.preflight_refusals(live_empty, env={"MNEMONIC": SECRET_VALUE})
    assert any("MNEMONIC" in r for r in live_raw)
    assert any("KMS key id missing" in r for r in live_raw)
    assert all(SECRET_VALUE not in r for r in live_raw)


def test_preflight_kms_and_payer_shape_boundaries(smoke):
    def reasons(payer=PAYER, kms=KMS_ID):
        cfg = smoke.SmokeConfig(
            mode="live",
            seller_base_url="https://seller.example",
            buyer_wallet_address=payer,
            kms_key_id=kms,
        )
        return smoke.preflight_refusals(cfg, env={})

    assert reasons() == []
    assert reasons(payer="0x" + "aB" * 20) == []  # uppercase hex payer valid
    assert reasons(kms="ab" * 31 + "a") == []  # 63 hex: not raw-shaped
    assert reasons(kms="ab" * 32 + "a") == []  # 65 hex: not raw-shaped
    assert reasons(kms="zz" * 32) == []  # 64 non-hex chars: not raw-shaped
    assert any("raw key material" in r for r in reasons(kms="ab" * 32))
    assert any("malformed" in r for r in reasons(payer="0x" + "ab" * 20 + "c"))
    assert any("malformed" in r for r in reasons(payer="ab" * 20))  # no 0x prefix
    assert any("malformed" in r for r in reasons(payer="0x" + "zz" * 20))


def test_parse_config_strips_and_cli_empty_overrides_env(smoke):
    cfg = smoke.parse_config(
        [
            "--live",
            "--seller-base-url",
            "  https://cli.example  ",
            "--kms-key-id",
            "",
        ],
        env={**VALID_ENV, "SELLER_ADDRESS": "   "},
    )
    assert cfg.seller_base_url == "https://cli.example"  # CLI value stripped
    assert cfg.kms_key_id == ""  # explicit CLI empty wins over env
    assert cfg.expected_seller is None  # whitespace-only env treated as unset
    env_ws = smoke.parse_config(
        ["--live"],
        env={**VALID_ENV, "SELLER_BASE_URL": "  ", "FACILITATOR_URL": " "},
    )
    assert env_ws.seller_base_url == ""
    assert env_ws.facilitator_url == smoke.DEFAULT_FACILITATOR_URL
    assert smoke._stripped({"A": 123}, "A") == ""
    assert smoke._stripped({"A": " x "}, "A") == "x"
    assert smoke._stripped({}, "A") == ""


def test_parse_offers_each_drift_leg_has_its_own_message(smoke):
    with pytest.raises(ValueError, match="price drift"):
        smoke.parse_offers(offers_body(price=0.03), None)
    with pytest.raises(ValueError, match="price drift"):
        smoke.parse_offers(offers_body(price=None), None)
    with pytest.raises(ValueError, match="currency drift"):
        smoke.parse_offers(offers_body(currency="EUR"), None)
    with pytest.raises(ValueError, match="network drift"):
        smoke.parse_offers(offers_body(network="eip155:1"), None)
    with pytest.raises(ValueError, match="missing route"):
        smoke.parse_offers(offers_body(include_route=False), None)
    with pytest.raises(ValueError, match="SELLER_ADDRESS"):
        smoke.parse_offers(offers_body(), OTHER)
    no_currency = offers_body()
    del no_currency["currency"]
    with pytest.raises(ValueError, match="currency drift"):
        smoke.parse_offers(no_currency, None)
    no_network = offers_body()
    del no_network["network"]
    with pytest.raises(ValueError, match="network drift"):
        smoke.parse_offers(no_network, None)
    # String price equal to the published price is accepted, and non-dict
    # route entries are skipped while scanning for the target route.
    assert smoke.parse_offers(offers_body(price="0.01"), None) == SELLER
    junky = offers_body()
    junky["routes"].insert(0, "junk-entry")
    assert smoke.parse_offers(junky, None) == SELLER


def test_dry_run_lines_missing_placeholders_and_populated_values(smoke):
    empty = "\n".join(smoke.dry_run_lines(smoke.SmokeConfig(mode="dry-run")))
    assert "seller_base_url: (missing)" in empty
    assert "buyer_wallet_address: (missing)" in empty
    assert "expected_seller: (from GET /offers)" in empty
    assert "kms_key_id_present: False" in empty
    full_cfg = smoke.parse_config(
        [
            "--dry-run",
            "--seller-base-url",
            "https://s.example",
            "--buyer-wallet-address",
            PAYER,
            "--kms-key-id",
            KMS_ID,
        ],
        env={"SELLER_ADDRESS": SELLER},
    )
    text = "\n".join(smoke.dry_run_lines(full_cfg))
    assert "seller_base_url: https://s.example" in text
    assert f"buyer_wallet_address: {PAYER}" in text
    assert f"expected_seller: {SELLER}" in text
    assert "kms_key_id_present: True" in text
    assert KMS_ID not in text  # key id value never printed, boolean only
    assert "(missing)" not in text
    assert "(from GET /offers)" not in text


def test_paid_call_transport_exception_aborts_via_executor_guard(smoke, capsys):
    class ExplodingPaidTransport:
        def __init__(self):
            self.inner = ScriptedTransport([offers_response()])

        def request(self, method, path, params=None, json_body=None, headers=None):
            if path == "/offers":
                return self.inner.request(method, path, params, json_body, headers)
            raise RuntimeError("paid-boom-offline")

    kms = FakeKmsSigner()
    rc, _, recorder = run_seam(smoke, ExplodingPaidTransport(), kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ABORT: RuntimeError" in out and "paid-boom-offline" in out
    assert "OK:" not in out and "settled-not-evidenced" not in out
    assert kms.calls == 0  # unsigned call exploded before any signing
    assert recorder.count == 0


def test_unsigned_500_is_error_and_never_signs(smoke, capsys):
    transport = ScriptedTransport(
        [offers_response(), TransportResponse(500, {"detail": "down"}, {})]
    )
    kms = FakeKmsSigner()
    rc, ledger, recorder = run_seam(smoke, transport, kms)
    out = capsys.readouterr().out
    assert rc == 1
    assert "unexpected_status_500" in out
    assert "retry_status_402" not in out and "OK:" not in out
    assert kms.calls == 0
    assert [c["path"] for c in transport.calls] == ["/offers", "/agregador/cupons"]
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)  # released


def test_main_live_builds_components_and_never_prints_kms_id(
    smoke, capsys, monkeypatch
):
    transport = _happy_transport({"PAYMENT-RESPONSE": "c2V0dGxlZA=="})
    kms = FakeKmsSigner()
    seen = {}

    def fake_build(config):
        seen["config"] = config
        return smoke.LiveComponents(transport=transport, signer_port=kms)

    monkeypatch.setattr(smoke, "build_live_components", fake_build)
    assert smoke.main(["--live"], env=dict(VALID_ENV)) == 0
    out = capsys.readouterr().out
    assert seen["config"].seller_base_url == "https://seller.example"
    assert "live preflight:" in out
    assert "kms_key_id_present=True" in out
    assert KMS_ID not in out  # key id value never printed
    assert PAYER not in out  # live preflight prints presence booleans only
    assert kms.calls == 1


def test_main_live_builder_valueerror_is_refusal_2(smoke, capsys, monkeypatch):
    def refusing_build(config):
        raise ValueError("live builder requires a KmsSignerAdapter signer port")

    monkeypatch.setattr(smoke, "build_live_components", refusing_build)
    assert smoke.main(["--live"], env=dict(VALID_ENV)) == 2
    captured = capsys.readouterr()
    assert "REFUSAL:" in captured.err and "KmsSignerAdapter" in captured.err
    assert KMS_ID not in captured.out + captured.err


def test_recorder_count_and_header_value_helpers(smoke):
    class CountOnly:
        count = 3

    class RecordsOnly:
        def __init__(self):
            self.records = [{}, {}]

    class Neither:
        records = "not-a-list"

    assert smoke._recorder_count(CountOnly()) == 3
    assert smoke._recorder_count(RecordsOnly()) == 2
    assert smoke._recorder_count(Neither()) == 0
    assert smoke._recorder_count(object()) == 0
    assert smoke._header_value({"payment-response": "abc"}, "PAYMENT-RESPONSE") == "abc"
    headers = {"X-Other": 7, "PAYMENT-RESPONSE": "v"}
    assert smoke._header_value(headers, "PAYMENT-RESPONSE") == "v"
    assert smoke._header_value({"PAYMENT-RESPONSE": 42}, "PAYMENT-RESPONSE") == "42"
    mixed_keys = {42: "v", "PAYMENT-RESPONSE": "w"}
    assert smoke._header_value(mixed_keys, "PAYMENT-RESPONSE") == "w"
    assert smoke._header_value(None, "PAYMENT-RESPONSE") is None
    assert smoke._header_value({}, "PAYMENT-RESPONSE") is None


def test_socket_block_fixture_actually_blocks_connections():
    with pytest.raises(AssertionError, match="network blocked"):
        socket.create_connection(("seller.example", 443), timeout=1)
    with pytest.raises(AssertionError, match="network blocked"):
        socket.socket().connect(("seller.example", 443))
