"""Offline predicate tests for scripts/smoke_live_x402.py (Plan 40 §5, T1–T4).

Supplement only: no frozen ACC is claimed here. The script is loaded by
path (importlib) and exercised through the REAL Signer verify +
BudgetGuardCore + PaidCallExecutor + InMemoryLedger with a validating
fake transport (EIP-712 shape + recovery checked on the signed retry).
Throwaway ``Account.create()`` keys exist only inside individual
tests — never printed, committed as fixture values, or asserted by
value. Socket-block fixture preserved: no network anywhere.
"""

import importlib.util
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from x402.http import decode_payment_signature_header

from buyer_api.paid import TransportResponse

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "smoke_live_x402.py"
ROOT = SCRIPT_PATH.parent.parent

SELLER = "0x" + "11" * 20
OTHER = "0x" + "99" * 20
ZERO = "0x" + "00" * 20
CONTRACT = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
EXTRA = {"name": "USDC", "version": "2"}
TASK_ID = "task-smoke-40"
TOOL_USE_ID = "tu-smoke-40"
SENTINEL = "sentinel-value-never-printed-0123456789"
NONCE_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
SIG_RE = re.compile(r"^0x[0-9a-fA-F]{130}$")

AUTH_TYPES = {
    "TransferWithAuthorization": [
        {"name": "from", "type": "address"},
        {"name": "to", "type": "address"},
        {"name": "value", "type": "uint256"},
        {"name": "validAfter", "type": "uint256"},
        {"name": "validBefore", "type": "uint256"},
        {"name": "nonce", "type": "bytes32"},
    ]
}


def _load_module(name: str = "smoke_live_x402_under_test"):
    if not SCRIPT_PATH.exists():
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
    """Any accidental socket use fails loudly in every test."""

    def _blocked(*args, **kwargs):
        raise AssertionError("network blocked in offline smoke tests")

    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)


@pytest.fixture
def forbidden_transport(monkeypatch, smoke):
    """HttpxSellerTransport factory that must never be constructed."""
    counters = {"transport": 0}

    def _raise(*args, **kwargs):
        counters["transport"] += 1
        raise AssertionError("transport factory called on a no-touch path")

    monkeypatch.setattr(smoke, "HttpxSellerTransport", _raise)
    return counters


class CountingAccount:
    """Wraps a throwaway LocalAccount counting sign_typed_data calls."""

    def __init__(self, inner):
        self._inner = inner
        self.sign_calls = 0

    @property
    def address(self):
        return self._inner.address

    def sign_typed_data(self, *args, **kwargs):
        self.sign_calls += 1
        return self._inner.sign_typed_data(*args, **kwargs)


def offers_body(seller=SELLER, price=0.01):
    return {
        "routes": [
            {
                "route": "/agregador/cupons",
                "price_usdc": price,
                "coverage": "all_stores",
                "refresh": "static",
            }
        ],
        "currency": "USDC",
        "network": "eip155:84532",
        "seller": seller,
    }


def accepts_dict(asset=CONTRACT, extra="keep", amount="10000", pay_to=SELLER):
    entry = {
        "scheme": "exact",
        "amount": amount,
        "asset": asset,
        "network": "eip155:84532",
        "payTo": pay_to,
        "maxTimeoutSeconds": 3600,
    }
    if extra == "keep":
        entry["extra"] = dict(EXTRA)
    elif extra is not None:
        entry["extra"] = extra
    return entry


class ValidatingTransport:
    """Fake seller+facilitator: validates EIP-712 shape+recovery on retry."""

    def __init__(self, *, accept_entry=None, evidence=True, reject_retry=False):
        self._entry = accept_entry or accepts_dict()
        self._evidence = evidence
        self._reject_retry = reject_retry
        self.calls = []
        self.proofs = []
        self.recovered = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": dict(params) if params else params,
                "headers": dict(headers or {}),
            }
        )
        if path == "/offers":
            return TransportResponse(200, offers_body(), {})
        proof = (headers or {}).get("PAYMENT-SIGNATURE") or (headers or {}).get(
            "X-PAYMENT"
        )
        if not proof:
            return TransportResponse(402, {"accepts": [dict(self._entry)]}, {})
        decoded = decode_payment_signature_header(proof)
        self.proofs.append(decoded)
        auth = decoded.payload["authorization"]
        signature = decoded.payload["signature"]
        assert NONCE_RE.match(auth["nonce"]), auth
        assert SIG_RE.match(signature), signature
        assert auth["validAfter"] == "0"
        signable = encode_typed_data(
            domain_data={
                "name": "USDC",
                "version": "2",
                "chainId": 84532,
                "verifyingContract": decoded.accepted.asset,
            },
            message_types=AUTH_TYPES,
            message_data={
                "from": auth["from"],
                "to": auth["to"],
                "value": int(auth["value"]),
                "validAfter": int(auth["validAfter"]),
                "validBefore": int(auth["validBefore"]),
                "nonce": bytes.fromhex(auth["nonce"][2:]),
            },
        )
        recovered = Account.recover_message(
            signable, signature=bytes.fromhex(signature[2:])
        )
        self.recovered.append(recovered)
        if self._reject_retry or recovered.lower() != auth["from"].lower():
            return TransportResponse(402, {"error": "invalid"}, {})
        headers_out = {"PAYMENT-RESPONSE": "c2V0dGxlZA=="} if self._evidence else {}
        return TransportResponse(200, {"coupons": [{"code": "PRIMEIRA30"}]}, headers_out)


class ScriptedTransport:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append({"method": method, "path": path, "headers": dict(headers or {})})
        return self._responses.pop(0)


def live_config(smoke, env=None, extra_args=()):
    return smoke.parse_config(
        ["--live", "--seller-base-url", "https://seller.example", *extra_args],
        env=env or {},
    )


def run_seam(smoke, transport, account, cap=0.01, env=None):
    from buyer_api.paid import InMemoryMismatchRecorder
    from shared_python.in_memory_ledger import InMemoryLedger

    ledger = InMemoryLedger()
    ledger.set_cap(TASK_ID, cap)
    recorder = InMemoryMismatchRecorder()
    config = live_config(smoke, env=env)
    rc = smoke.run_smoke(
        config,
        transport,
        account=account,
        ledger=ledger,
        recorder=recorder,
        task_id=TASK_ID,
        tool_use_id=TOOL_USE_ID,
    )
    return rc, ledger, recorder


# ---------------------------------------------------------------------------
# T1: help / removed flags
# ---------------------------------------------------------------------------
def test_t1_help_exits_zero_without_kms_or_key_flags(smoke, capsys):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--dry-run" in out and "--live" in out and "--buyer-wallet-address" in out
    assert "--kms-key-id" not in out
    assert "--private-key" not in out


def test_t1_kms_key_id_flag_rejected_by_argparse(smoke, capsys):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--live", "--kms-key-id", "any-value"])
    assert excinfo.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_unknown_arg_refused_exit_2(smoke, capsys, forbidden_transport):
    with pytest.raises(SystemExit) as excinfo:
        smoke.main(["--bogus-flag"], env={})
    assert excinfo.value.code == 2
    assert forbidden_transport["transport"] == 0


# ---------------------------------------------------------------------------
# T2: dry-run
# ---------------------------------------------------------------------------
def test_t2_dry_run_default_touches_nothing(smoke, capsys, forbidden_transport):
    assert smoke.main([], env={}) == 0
    out = capsys.readouterr().out
    assert "GET /offers" in out
    assert "GET /agregador/cupons?limit=20" in out
    assert "buyer_private_key_present: False" in out
    assert "rpc_url: https://sepolia.base.org" in out
    assert "kms" not in out.lower().replace("no kms", "") or "kms_key_id" not in out
    assert "kms_key_id" not in out
    assert forbidden_transport["transport"] == 0


def test_t2_dry_run_with_buyer_private_key_refused_sentinel_absent(
    smoke, capsys, forbidden_transport
):
    env = {"BUYER_PRIVATE_KEY": SENTINEL}
    assert smoke.main(["--dry-run"], env=env) == 2
    captured = capsys.readouterr()
    assert "BUYER_PRIVATE_KEY" in captured.err
    assert SENTINEL not in captured.out + captured.err
    assert forbidden_transport["transport"] == 0


@pytest.mark.parametrize(
    "raw_name",
    ["PRIVATE_KEY", "EVM_PRIVATE_KEY", "ETH_PRIVATE_KEY", "PRIVATE_KEY_HEX", "MNEMONIC", "SEED_PHRASE"],
)
@pytest.mark.parametrize("mode_args", [[], ["--live"]])
def test_raw_key_envs_refused_both_modes_by_name_only(
    smoke, capsys, forbidden_transport, raw_name, mode_args
):
    env = {raw_name: SENTINEL, "SELLER_BASE_URL": "https://seller.example"}
    assert smoke.main(mode_args, env=env) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert raw_name in combined
    assert SENTINEL not in combined
    assert forbidden_transport["transport"] == 0


# ---------------------------------------------------------------------------
# T2/T4: live refusal matrix (exit 2, transport constructions == 0)
# ---------------------------------------------------------------------------
def _valid_env(account):
    return {
        "SELLER_BASE_URL": "https://seller.example",
        "BUYER_PRIVATE_KEY": account.key.hex(),
    }


@pytest.mark.parametrize(
    "env_builder,needle",
    [
        pytest.param(lambda a: {"SELLER_BASE_URL": "https://seller.example"}, "BUYER_PRIVATE_KEY missing", id="missing-key"),
        pytest.param(lambda a: {"SELLER_BASE_URL": "https://seller.example", "BUYER_PRIVATE_KEY": "  "}, "BUYER_PRIVATE_KEY missing", id="empty-key"),
        pytest.param(lambda a: {"BUYER_PRIVATE_KEY": a.key.hex()}, "seller base URL missing", id="missing-base-url"),
        pytest.param(lambda a: {**_valid_env(a), "BUYER_WALLET_ADDRESS": ZERO}, "zero address", id="zero-wallet-set"),
        pytest.param(lambda a: {**_valid_env(a), "BUYER_WALLET_ADDRESS": "0x1234"}, "malformed", id="malformed-wallet-set"),
    ],
)
def test_live_refusal_matrix(smoke, capsys, forbidden_transport, env_builder, needle):
    account = Account.create()
    env = env_builder(account)
    assert smoke.main(["--live"], env=env) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert needle in combined
    assert account.key.hex() not in combined
    assert SENTINEL not in combined
    assert forbidden_transport["transport"] == 0


def test_live_malformed_key_refused_before_transport(smoke, capsys, forbidden_transport):
    env = {
        "SELLER_BASE_URL": "https://seller.example",
        "BUYER_PRIVATE_KEY": SENTINEL,
    }
    assert smoke.main(["--live"], env=env) == 2
    captured = capsys.readouterr()
    assert "malformed" in captured.err
    assert SENTINEL not in captured.out + captured.err
    assert forbidden_transport["transport"] == 0


def test_live_derived_mismatch_buyer_address_refused(smoke, capsys, forbidden_transport):
    account = Account.create()
    env = {**_valid_env(account), "BUYER_ADDRESS": OTHER}
    assert smoke.main(["--live"], env=env) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "mismatch" in combined
    assert account.key.hex() not in combined
    assert forbidden_transport["transport"] == 0


def test_live_derived_mismatch_cli_wallet_refused(smoke, capsys, forbidden_transport):
    account = Account.create()
    env = _valid_env(account)
    assert (
        smoke.main(["--live", "--buyer-wallet-address", OTHER], env=env) == 2
    )
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "mismatch" in combined
    assert account.key.hex() not in combined
    assert forbidden_transport["transport"] == 0


def test_load_eip712_signer_crosscheck_case_insensitive_and_key_absent(smoke):
    account = Account.create()
    env = {"BUYER_PRIVATE_KEY": account.key.hex()}
    cfg_ok = smoke.parse_config(
        ["--live"], env={**env, "BUYER_ADDRESS": account.address.lower()}
    )
    loaded = smoke.load_eip712_signer(env, cfg_ok)
    assert loaded.address == account.address
    assert account.key.hex() not in repr(cfg_ok)
    cfg_bad = smoke.parse_config(["--live"], env={**env, "BUYER_ADDRESS": OTHER})
    with pytest.raises(ValueError) as excinfo:
        smoke.load_eip712_signer(env, cfg_bad)
    assert account.key.hex() not in str(excinfo.value)


def test_config_precedence_and_fields(smoke):
    account = Account.create()
    env = {
        "SELLER_BASE_URL": "https://env.example",
        "BUYER_ADDRESS": account.address,
        "BUYER_PRIVATE_KEY": account.key.hex(),
        "SELLER_ADDRESS": SELLER,
        "RPC_URL": "https://rpc.example",
        "FACILITATOR_URL": "https://facilitator.example",
    }
    cli = smoke.parse_config(
        ["--live", "--seller-base-url", "https://cli.example", "--buyer-wallet-address", OTHER],
        env=env,
    )
    assert cli.seller_base_url == "https://cli.example"
    assert cli.buyer_wallet_address == OTHER
    assert cli.buyer_address == account.address
    assert cli.buyer_private_key_present is True
    assert cli.rpc_url == "https://rpc.example"
    assert cli.facilitator_url == "https://facilitator.example"
    assert not hasattr(cli, "kms_key_id")
    assert account.key.hex() not in repr(cli)
    bare = smoke.parse_config([], env={})
    assert bare.mode == "dry-run"
    assert bare.buyer_private_key_present is False
    assert bare.rpc_url == "https://sepolia.base.org"


def test_preflight_dry_run_and_live_key_rules(smoke):
    dry = smoke.SmokeConfig(mode="dry-run", buyer_private_key_present=True)
    reasons = smoke.preflight_refusals(dry, env={"BUYER_PRIVATE_KEY": SENTINEL})
    assert any("unset it for dry-run" in r for r in reasons)
    assert all(SENTINEL not in r for r in reasons)
    live = smoke.SmokeConfig(mode="live", seller_base_url="https://s.example")
    reasons = smoke.preflight_refusals(live, env={})
    assert any("BUYER_PRIVATE_KEY missing" in r for r in reasons)


def test_build_live_components_refuses_fake_signer(smoke):
    config = live_config(smoke)
    transport = ScriptedTransport([])
    with pytest.raises(ValueError, match="ScriptEip712Signer"):
        smoke.build_live_components(config, transport=transport, eip712_signer=object())
    assert transport.calls == []


def test_build_live_components_wraps_transport(smoke):
    config = live_config(smoke)
    plain = ScriptedTransport([])
    components = smoke.build_live_components(config, transport=plain)
    assert isinstance(components.transport, smoke.RecordingTransport)
    assert components.transport.inner is plain
    assert components.eip712_signer is None


# ---------------------------------------------------------------------------
# T3: happy offline path with real EIP-712 signer + validating transport
# ---------------------------------------------------------------------------
def test_t3_happy_path_recovery_and_shape(smoke, capsys):
    account = Account.create()
    counting = CountingAccount(account)
    transport = ValidatingTransport()
    before = int(time.time())
    rc, ledger, recorder = run_seam(smoke, transport, counting)
    after = int(time.time())
    out = capsys.readouterr().out
    assert rc == 0
    assert "OK: settled with PAYMENT-RESPONSE evidence" in out
    assert [c["path"] for c in transport.calls] == [
        "/offers",
        "/agregador/cupons",
        "/agregador/cupons",
    ]
    assert counting.sign_calls == 1
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.0)
    assert len(transport.proofs) == 1
    proof = transport.proofs[0]
    auth = proof.payload["authorization"]
    assert auth["from"] == account.address
    assert auth["to"] == SELLER
    assert auth["value"] == "10000"
    assert auth["validAfter"] == "0"
    valid_before = int(auth["validBefore"])
    assert before + 3600 - 5 <= valid_before <= after + 3600 + 5
    assert NONCE_RE.match(auth["nonce"])
    assert SIG_RE.match(proof.payload["signature"])
    assert proof.accepted.asset == CONTRACT
    assert proof.accepted.extra == EXTRA
    assert transport.recovered == [account.address]
    assert account.key.hex() not in out


def test_t3_two_builds_differ_in_nonce_and_signature(smoke):
    from buyer_api.signer import Signer

    account = Account.create()
    verifier = Signer(kms_signer=smoke._RaisingPort(), seller_address=SELLER)
    signer = smoke.ScriptEip712Signer(verifier, account)
    entry = {
        "scheme": "exact",
        "amount": "10000",
        "asset": CONTRACT,
        "network": "eip155:84532",
        "pay_to": SELLER,
        "extra": dict(EXTRA),
    }
    h1 = signer.build_x402_header("aggregator_coupons", "0.01", [entry], payer=account.address)
    h2 = signer.build_x402_header("aggregator_coupons", "0.01", [entry], payer=account.address)
    p1 = decode_payment_signature_header(h1).payload
    p2 = decode_payment_signature_header(h2).payload
    assert p1["authorization"]["nonce"] != p2["authorization"]["nonce"]
    assert p1["signature"] != p2["signature"]
    assert p1["authorization"]["from"] == account.address


def test_script_signer_refuses_wrong_payer_before_signing(smoke):
    from buyer_api.signer import Signer

    account = Account.create()
    counting = CountingAccount(account)
    verifier = Signer(kms_signer=smoke._RaisingPort(), seller_address=SELLER)
    signer = smoke.ScriptEip712Signer(verifier, counting)
    entry = {
        "scheme": "exact",
        "amount": "10000",
        "asset": CONTRACT,
        "network": "eip155:84532",
        "pay_to": SELLER,
        "extra": dict(EXTRA),
    }
    with pytest.raises(ValueError, match="payer"):
        signer.build_x402_header("aggregator_coupons", "0.01", [entry], payer=OTHER)
    assert counting.sign_calls == 0


def test_t3_injected_eip712_signer_used_as_is(smoke, capsys):
    from buyer_api.signer import Signer

    account = Account.create()
    verifier = Signer(kms_signer=smoke._RaisingPort(), seller_address=SELLER)
    signer = smoke.ScriptEip712Signer(verifier, account)
    transport = ValidatingTransport()
    config = live_config(smoke)
    from buyer_api.paid import InMemoryMismatchRecorder
    from shared_python.in_memory_ledger import InMemoryLedger

    ledger = InMemoryLedger()
    ledger.set_cap(TASK_ID, 0.01)
    rc = smoke.run_smoke(
        config,
        transport,
        signer,
        ledger=ledger,
        recorder=InMemoryMismatchRecorder(),
        task_id=TASK_ID,
        tool_use_id=TOOL_USE_ID,
    )
    assert rc == 0
    assert transport.recovered == [account.address]


# ---------------------------------------------------------------------------
# T4: abort paths (signing == 0 on bad accepts / offers drift)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(accepts_dict(extra=None), id="missing-extra"),
        pytest.param(accepts_dict(asset="USDC"), id="literal-asset"),
        pytest.param(
            accepts_dict(extra={"name": "USDC", "version": "1"}), id="wrong-version"
        ),
        pytest.param(
            accepts_dict(asset="0x036CbD53842c5426634e7929541eC2318f3dCF7c"),
            id="cf7c-typo",
        ),
    ],
)
def test_t4_bad_accepts_never_signs(smoke, capsys, entry):
    account = CountingAccount(Account.create())
    transport = ScriptedTransport(
        [
            TransportResponse(200, offers_body(), {}),
            TransportResponse(402, {"accepts": [entry]}, {}),
        ]
    )
    rc, ledger, recorder = run_seam(smoke, transport, account)
    out = capsys.readouterr().out
    assert rc == 1
    assert "price_mismatch" in out and "recorder_count=1" in out
    assert account.sign_calls == 0
    assert [c["path"] for c in transport.calls] == ["/offers", "/agregador/cupons"]
    assert recorder.count == 1
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_t4_offers_drift_signing_zero(smoke, capsys):
    account = CountingAccount(Account.create())
    transport = ScriptedTransport([TransportResponse(200, offers_body(price=0.03), {})])
    rc, ledger, recorder = run_seam(smoke, transport, account)
    out = capsys.readouterr().out
    assert rc == 1
    assert "offers drift" in out
    assert [c["path"] for c in transport.calls] == ["/offers"]
    assert account.sign_calls == 0
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_t4_retry_402_aborts_released(smoke, capsys):
    account = CountingAccount(Account.create())
    transport = ValidatingTransport(reject_retry=True)
    rc, ledger, recorder = run_seam(smoke, transport, account)
    out = capsys.readouterr().out
    assert rc == 1
    assert "retry_status_402" in out
    assert "no spend" in out
    assert "OK:" not in out
    assert account.sign_calls == 1
    assert recorder.count == 0
    assert ledger.remaining(TASK_ID) == pytest.approx(0.01)


def test_t4_200_without_payment_response_not_evidence(smoke, capsys):
    account = CountingAccount(Account.create())
    transport = ValidatingTransport(evidence=False)
    rc, _ledger, recorder = run_seam(smoke, transport, account)
    out = capsys.readouterr().out
    assert rc == 1
    assert "settled-not-evidenced" in out
    assert "OK:" not in out
    assert account.sign_calls == 1
    assert recorder.count == 0


def test_blocked_budget_never_calls_paid_route(smoke, capsys):
    account = CountingAccount(Account.create())
    transport = ValidatingTransport()
    rc, _ledger, recorder = run_seam(smoke, transport, account, cap=0.005)
    assert rc == 1
    assert "blocked" in capsys.readouterr().out
    assert [c["path"] for c in transport.calls] == ["/offers"]
    assert account.sign_calls == 0
    assert recorder.count == 0


def test_parse_offers_pins(smoke):
    assert smoke.parse_offers(offers_body(), None) == SELLER
    with pytest.raises(ValueError, match="currency drift"):
        body = offers_body()
        body["currency"] = "USDT"
        smoke.parse_offers(body, None)


def test_t12_import_safety_no_evm_imports_at_import_time():
    if not SCRIPT_PATH.exists():
        pytest.skip(
            "smoke script missing outside the normal tree "
            "(mutation sandbox copy; script outside mutation scope)"
        )
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('smoke_fresh', {str(SCRIPT_PATH)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "bad = [n for n in ('eth_account', 'web3', 'x402.mechanisms.evm.exact.client', "
        "'x402.mechanisms.evm.signers') if n in sys.modules]\n"
        "print('BAD:' + ','.join(bad) if bad else 'CLEAN')\n"
        "print('main:' + str(callable(m.main)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "CLEAN" in result.stdout
    assert "main:True" in result.stdout


def test_socket_block_fixture_actually_blocks_connections():
    with pytest.raises(AssertionError, match="network blocked"):
        socket.create_connection(("seller.example", 443), timeout=1)
