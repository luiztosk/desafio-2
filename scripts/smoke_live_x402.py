"""Manual live-smoke script for the deployed x402 seller (Plan 40, D1 deviation).

Operator tool, not acceptance: exercises the real buyer -> seller path
against a DEPLOYED seller (free ``GET /offers`` -> unsigned 402 ->
reserve -> signer verify -> sign once -> signed retry -> settle
evidence). The default mode is ``--dry-run``, which touches nothing:
no network, no transport/signer construction, no key read, no spend.

Live path (Plan 40 §3.3, Plan 38 D1): a script-local EIP-712 signer
(``ScriptEip712Signer`` over ``ExactEvmScheme``) signs a recoverable
``TransferWithAuthorization`` authorization. This deviation is scoped
to this manual testnet script only; production KMS signing (ADR 0003)
is untouched and agents never run this script live, never handle a
key value, and never settle. Exit 0 requires a 200 retry carrying a
non-empty ``PAYMENT-RESPONSE`` header (D6 evidence).

Safety: no flag accepts key material. ``BUYER_PRIVATE_KEY`` is read by
env name only, only in ``main``'s live branch via
``load_eip712_signer``; only its presence boolean enters config.
Legacy raw-key env vars are refused by name (value never printed) in
both modes; ``BUYER_PRIVATE_KEY`` present refuses dry-run and missing
refuses live, both exit 2 before any network call.
"""

import argparse
import json
import os
import re
import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from buyer_api.hooks import TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import (
    AggregatorCouponsInput,
    HttpxSellerTransport,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    aggregator_request,
)
from buyer_api.signer import EXPECTED_EXTRA, Signer
from shared_python.in_memory_ledger import InMemoryLedger

TOOL_NAME = "aggregator_coupons"
ROUTE_PATH = "/agregador/cupons"
OFFERS_PATH = "/offers"
EXPECTED_NETWORK = "eip155:84532"
EXPECTED_CURRENCY = "USDC"
DEFAULT_FACILITATOR_URL = "https://x402.org/facilitator"
DEFAULT_RPC_URL = "https://sepolia.base.org"
ZERO_ADDRESS = "0x" + "00" * 20
PAYMENT_RESPONSE_HEADER = "PAYMENT-RESPONSE"

# Env vars that must never be present around this script: refused by
# NAME only; the value is never read into output. BUYER_PRIVATE_KEY is
# deliberately NOT here: it is the sanctioned live-only script key.
RAW_KEY_ENVS = (
    "PRIVATE_KEY",
    "EVM_PRIVATE_KEY",
    "ETH_PRIVATE_KEY",
    "PRIVATE_KEY_HEX",
    "MNEMONIC",
    "SEED_PHRASE",
)

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


@dataclass(frozen=True)
class SmokeConfig:
    """Resolved CLI/env configuration (CLI wins over env, Plan 35 §3.1)."""

    mode: str  # "dry-run" (default) or "live"
    seller_base_url: str = ""
    buyer_wallet_address: str = ""
    buyer_address: str = ""
    buyer_private_key_present: bool = False
    expected_seller: str | None = None  # SELLER_ADDRESS env, if set
    facilitator_url: str = DEFAULT_FACILITATOR_URL
    rpc_url: str = DEFAULT_RPC_URL


@dataclass(frozen=True)
class LiveComponents:
    """Real live-mode components built by :func:`build_live_components`."""

    transport: Any  # RecordingTransport wrapping the real transport
    eip712_signer: Any = None


class _RaisingPort:
    """Inert KMS port: any accidental KMS sign through this path fails loudly."""

    def sign(self, digest: bytes) -> bytes:
        raise AssertionError("KMS sign must not be called by the script EIP-712 path")


class ScriptEip712Signer:
    """Script-local EIP-712 signer (Plan 40 §3.3, D1 deviation scope).

    Verify delegates verbatim to the real ADR 0003 ``Signer`` (with an
    inert raising KMS port, offers-pinned seller); signing builds a lib
    ``PaymentRequirements`` from the matched entry and signs a
    recoverable ``TransferWithAuthorization`` via ``ExactEvmScheme``
    (domain ``{name:"USDC",version:"2",chainId:84532,
    verifyingContract:<asset>}``, ``validAfter="0"``,
    ``validBefore=now+maxTimeout``, 32-byte CSPRNG nonce). EVM imports
    are lazy inside :meth:`build_x402_header` (import safety).
    """

    def __init__(self, verifier_signer: Any, account: Any) -> None:
        self._verifier = verifier_signer
        self._account = account

    @property
    def address(self) -> str:
        return self._account.address

    def verify_accepts(self, tool_name: str, reserved_amount_usdc: Any, accepts: Any):
        return self._verifier.verify_accepts(tool_name, reserved_amount_usdc, accepts)

    def build_x402_header(
        self, tool_name: str, reserved_amount_usdc: Any, accepts: Any, payer: str
    ) -> str:
        if not isinstance(payer, str) or payer.lower() != self.address.lower():
            raise ValueError(
                "payer does not match the derived key address: refused before signing"
            )
        matched = self.verify_accepts(tool_name, reserved_amount_usdc, accepts)
        from x402 import PaymentPayload, PaymentRequirements
        from x402.http import encode_payment_signature_header
        from x402.mechanisms.evm.exact.client import ExactEvmScheme
        from x402.mechanisms.evm.signers import EthAccountSigner

        requirements = PaymentRequirements(
            scheme=matched.get("scheme") or "exact",
            network=matched.get("network"),
            asset=matched.get("asset"),
            amount=str(matched.get("amount")),
            pay_to=matched.get("pay_to"),
            max_timeout_seconds=int(matched.get("max_timeout_seconds") or 3600),
            extra=dict(matched.get("extra") or EXPECTED_EXTRA),
        )
        inner = ExactEvmScheme(EthAccountSigner(self._account)).create_payment_payload(
            requirements
        )
        proof = PaymentPayload(x402_version=2, accepted=requirements, payload=inner)
        return encode_payment_signature_header(proof)


def load_eip712_signer(env: Mapping[str, str], config: SmokeConfig):
    """Load the script account from env (live branch only, Plan 40 §3.3).

    Reads ``BUYER_PRIVATE_KEY`` from the mapping passed in (test
    injectable), derives the address lazily, and cross-checks it
    case-insensitively against each set ``BUYER_ADDRESS`` /
    buyer-wallet value. Malformed key or mismatch raises ``ValueError``
    with no key value in the message; the value is never stored on
    config, repr, or logs.
    """
    from eth_account import Account  # lazy: import-safety (Plan 40 §3.3)

    raw = env.get("BUYER_PRIVATE_KEY", "")
    key = raw.strip() if isinstance(raw, str) else ""
    if not key:
        raise ValueError(
            "BUYER_PRIVATE_KEY missing in live mode: set it in the local env"
        )
    try:
        account = Account.from_key(key)
    except Exception:  # noqa: BLE001  (malformed key of any shape refuses fail-closed)
        raise ValueError(
            "BUYER_PRIVATE_KEY malformed: refused before any network call"
        ) from None
    derived = account.address
    for label, expected in (
        ("BUYER_ADDRESS", config.buyer_address),
        ("BUYER_WALLET_ADDRESS/--buyer-wallet-address", config.buyer_wallet_address),
    ):
        if expected and derived.lower() != expected.lower():
            raise ValueError(
                f"derived address mismatch vs {label}: refused before signing"
            )
    return account


class RecordingTransport:
    """Decorator capturing every response (status + headers).

    ``PaidCallExecutor.execute`` returns only the resource body and
    discards headers, so the settle-evidence check (D6: non-empty
    ``PAYMENT-RESPONSE`` on the retry) needs this wrapper.
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.responses: list[Any] = []
        self.calls: list[dict[str, Any]] = []

    @property
    def last_response(self) -> Any:
        return self.responses[-1] if self.responses else None

    def request(
        self,
        method: str,
        path: str,
        params: Any = None,
        json_body: Any = None,
        headers: Any = None,
    ) -> Any:
        response = self.inner.request(method, path, params, json_body, headers)
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": params,
                "json_body": json_body,
                "headers": dict(headers or {}),
            }
        )
        self.responses.append(response)
        return response


def _stripped(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    return value.strip() if isinstance(value, str) else ""


def parse_config(
    argv: list[str] | None = None, env: Mapping[str, str] | None = None
) -> SmokeConfig:
    """Parse CLI args with env fallback (CLI > env). May raise SystemExit."""
    if env is None:
        env = os.environ
    parser = argparse.ArgumentParser(
        prog="smoke_live_x402.py",
        description=(
            "Manual live smoke against a deployed x402 seller "
            "(Plan 40). Default is --dry-run: no network, no signing. "
            "Under --live a script-local EIP-712 signer signs a "
            "TransferWithAuthorization; BUYER_PRIVATE_KEY is read by env "
            "name only in the live branch."
        ),
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the would-be sequence and touch nothing (default).",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Run against the deployed seller at --seller-base-url.",
    )
    parser.add_argument(
        "--seller-base-url",
        default=None,
        help="Deployed seller base URL (env fallback: SELLER_BASE_URL).",
    )
    parser.add_argument(
        "--buyer-wallet-address",
        default=None,
        help=(
            "Public buyer wallet address (env fallback: BUYER_WALLET_ADDRESS); "
            "cross-checked against the derived key address, never key material."
        ),
    )
    args = parser.parse_args(argv)

    def pick(cli_value: str | None, env_name: str) -> str:
        if cli_value is not None:
            return cli_value.strip()
        return _stripped(env, env_name)

    expected_seller = _stripped(env, "SELLER_ADDRESS") or None
    facilitator_url = _stripped(env, "FACILITATOR_URL") or DEFAULT_FACILITATOR_URL
    rpc_url = _stripped(env, "RPC_URL") or DEFAULT_RPC_URL
    return SmokeConfig(
        mode="live" if args.live else "dry-run",
        seller_base_url=pick(args.seller_base_url, "SELLER_BASE_URL"),
        buyer_wallet_address=pick(args.buyer_wallet_address, "BUYER_WALLET_ADDRESS"),
        buyer_address=_stripped(env, "BUYER_ADDRESS"),
        buyer_private_key_present=bool(env.get("BUYER_PRIVATE_KEY", "").strip())
        if isinstance(env.get("BUYER_PRIVATE_KEY", ""), str)
        else False,
        expected_seller=expected_seller,
        facilitator_url=facilitator_url,
        rpc_url=rpc_url,
    )


def preflight_refusals(
    config: SmokeConfig, env: Mapping[str, str] | None = None
) -> list[str]:
    """Return refusal reasons (empty = cleared). Nothing is sent/signed.

    Raw-key env refusals apply in both modes; ``BUYER_PRIVATE_KEY``
    present refuses dry-run and missing refuses live. Values are never
    included in a refusal message.
    """
    if env is None:
        env = os.environ
    refusals: list[str] = []
    for name in RAW_KEY_ENVS:
        if name in env:
            refusals.append(
                f"raw key material env present: {name} "
                "(value never printed; unset it before running)"
            )
    key_present = config.buyer_private_key_present or bool(
        _stripped(env, "BUYER_PRIVATE_KEY")
    )
    if config.mode != "live":
        if key_present:
            refusals.append(
                "BUYER_PRIVATE_KEY present: unset it for dry-run "
                "(value never printed)"
            )
        return refusals
    if not key_present:
        refusals.append(
            "BUYER_PRIVATE_KEY missing in live mode: set it in the local env"
        )
    if not config.seller_base_url:
        refusals.append(
            "seller base URL missing: pass --seller-base-url or set SELLER_BASE_URL"
        )
    payer = config.buyer_wallet_address
    if payer:
        if not _ADDRESS_RE.match(payer):
            refusals.append(
                "buyer wallet address malformed: expected 0x followed by 40 hex characters"
            )
        elif payer.lower() == ZERO_ADDRESS:
            refusals.append("buyer wallet address is the zero address: refused")
    return refusals


def dry_run_lines(config: SmokeConfig) -> list[str]:
    """Would-be sequence for --dry-run. Secrets as booleans only."""
    return [
        "dry-run: no network calls, no signing, no spend",
        f"mode: {config.mode}",
        f"seller_base_url: {config.seller_base_url or '(missing)'}",
        f"buyer_wallet_address: {config.buyer_wallet_address or '(missing)'}",
        f"buyer_private_key_present: {config.buyer_private_key_present}",
        f"expected_seller: {config.expected_seller or '(from GET /offers)'}",
        (
            f"facilitator_url: {config.facilitator_url} "
            "(informational only; the seller calls the facilitator)"
        ),
        (
            f"rpc_url: {config.rpc_url} "
            "(informational only; the script never calls RPC)"
        ),
        "would-be sequence:",
        "  1. GET /offers",
        "  2. GET /agregador/cupons?limit=20 (unsigned, no proof headers)",
        "  3. GET /agregador/cupons?limit=20 (signed retry, one signing)",
        "     PAYMENT-SIGNATURE: <redacted-proof-not-built-in-dry-run>",
        "     X-PAYMENT: <redacted-proof-not-built-in-dry-run>",
        (
            "live note: script-local EIP-712 signer (Plan 40 D1), cheapest "
            "route aggregator_coupons only, human-run settle; key by env "
            "name only (BUYER_PRIVATE_KEY), unset it for dry-run."
        ),
    ]


def parse_offers(body: Any, expected_seller: str | None) -> str:
    """Validate /offers pins; return the seller or raise TypeError/ValueError."""
    if not isinstance(body, dict):
        raise TypeError("offers body is not a JSON object")
    routes = body.get("routes")
    if not isinstance(routes, list):
        raise TypeError("offers routes is not a list")
    entry = next(
        (r for r in routes if isinstance(r, dict) and r.get("route") == ROUTE_PATH),
        None,
    )
    if entry is None:
        raise ValueError(f"offers missing route {ROUTE_PATH}")
    published = TOOL_PRICES_USDC[TOOL_NAME]
    raw_price = entry.get("price_usdc")
    try:
        price = Decimal(str(raw_price))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(
            f"offers price drift for {ROUTE_PATH}: expected {published}, got {raw_price!r}"
        ) from None
    if price != published:
        raise ValueError(
            f"offers price drift for {ROUTE_PATH}: expected {published}, got {raw_price!r}"
        )
    if body.get("currency") != EXPECTED_CURRENCY:
        raise ValueError(
            f"offers currency drift: expected {EXPECTED_CURRENCY}, "
            f"got {body.get('currency')!r}"
        )
    if body.get("network") != EXPECTED_NETWORK:
        raise ValueError(
            f"offers network drift: expected {EXPECTED_NETWORK}, "
            f"got {body.get('network')!r}"
        )
    seller = body.get("seller")
    if not isinstance(seller, str) or not _ADDRESS_RE.match(seller):
        raise ValueError("offers seller missing or malformed")
    if seller.lower() == ZERO_ADDRESS:
        raise ValueError("offers seller is the zero address")
    if expected_seller is not None and seller.lower() != expected_seller.lower():
        raise ValueError(
            f"offers seller {seller} != SELLER_ADDRESS env {expected_seller}"
        )
    return seller


def build_live_components(
    config: SmokeConfig, transport: Any = None, eip712_signer: Any = None
) -> LiveComponents:
    """Build the real (live) transport; optionally validate an injected signer.

    Refuses a non-``ScriptEip712Signer`` when one is passed: fakes
    exist only behind the ``run_smoke`` test seam. When ``None`` (CLI)
    it builds transport only and the signer account is supplied by
    ``main``'s live branch (built in ``run_smoke`` after offers).
    Construction is lazy (no network) until the first call.
    """
    if eip712_signer is not None and not isinstance(eip712_signer, ScriptEip712Signer):
        raise ValueError(
            "live builder requires a ScriptEip712Signer; "
            "fake signers are reachable only via the run_smoke test seam"
        )
    if transport is None:
        transport = HttpxSellerTransport(config.seller_base_url)
    recording = (
        transport
        if isinstance(transport, RecordingTransport)
        else RecordingTransport(transport)
    )
    return LiveComponents(transport=recording, eip712_signer=eip712_signer)


def _header_value(headers: Any, name: str) -> str | None:
    for key, value in (headers or {}).items():
        if isinstance(key, str) and key.lower() == name.lower():
            return value if isinstance(value, str) else str(value)
    return None


def _recorder_count(recorder: Any) -> int:
    count = getattr(recorder, "count", None)
    if isinstance(count, int):
        return count
    records = getattr(recorder, "records", None)
    return len(records) if isinstance(records, list) else 0


def _settle_tx_hash(header: str) -> str:
    """Tx hash from the seller's PAYMENT-RESPONSE header (display only).

    The header is the x402 lib's base64 ``SettleResponse``; its
    ``transaction`` field is the on-chain settle hash. Any decode
    failure (e.g. fake evidence headers in tests) prints
    ``unavailable`` and never fails an otherwise-settled run.
    """
    try:
        from x402.http import decode_payment_response_header

        decoded = decode_payment_response_header(header)
        tx = getattr(decoded, "transaction", None)
        if isinstance(tx, str) and tx.strip():
            return tx.strip()
    except Exception:  # noqa: BLE001  (display only; settle evidence already proven)
        pass
    return "unavailable (header not decodable)"


def run_smoke(
    config: SmokeConfig,
    transport: Any = None,
    eip712_signer: Any = None,
    *,
    account: Any = None,
    ledger: Any = None,
    recorder: Any = None,
    task_id: str | None = None,
    tool_use_id: str | None = None,
) -> int:
    """Run the live smoke flow; return the process exit code (0/1).

    Test seam: tests pass a fake transport and either a real
    ``ScriptEip712Signer`` (``eip712_signer``, used as-is) or a
    throwaway ``account`` (the signer is then constructed here after
    ``parse_offers``, exactly as in the CLI live path). The optional
    ``ledger``/``recorder``/id injection is reachable only from tests,
    never from the CLI.
    """
    if isinstance(transport, RecordingTransport):
        recording = transport
    elif transport is not None:
        recording = RecordingTransport(transport)
    else:
        recording = RecordingTransport(HttpxSellerTransport(config.seller_base_url))
    task_id = task_id or uuid.uuid4().hex
    tool_use_id = tool_use_id or uuid.uuid4().hex
    if ledger is None:
        ledger = InMemoryLedger()
        ledger.set_cap(task_id, float(TOOL_PRICES_USDC[TOOL_NAME]))
    if recorder is None:
        recorder = InMemoryMismatchRecorder()

    # 1. Free /offers FIRST, before any reserve/sign (drift => signing 0).
    try:
        offers_response = recording.request("GET", OFFERS_PATH)
    except Exception as exc:  # noqa: BLE001  (transport failure is an abort)
        print(f"ABORT: offers transport failed: {type(exc).__name__}: {exc}")
        return 1
    if offers_response.status_code != 200:
        print(
            f"ABORT: offers_status_{offers_response.status_code}: "
            "expected 200 from GET /offers"
        )
        return 1
    try:
        expected_seller = parse_offers(
            offers_response.json_body, config.expected_seller
        )
    except (TypeError, ValueError) as exc:
        print(f"ABORT: offers drift: {exc}")
        return 1
    print(
        f"offers ok: route={ROUTE_PATH} price_usdc={TOOL_PRICES_USDC[TOOL_NAME]} "
        f"currency={EXPECTED_CURRENCY} network={EXPECTED_NETWORK} "
        f"seller={expected_seller}"
    )

    # 2. Signer constructed HERE, after offers pin the seller (Plan 40 §3.3),
    #    unless a test injected a pre-built ScriptEip712Signer used as-is.
    if eip712_signer is not None:
        signer = eip712_signer
    elif account is not None:
        verifier_signer = Signer(
            kms_signer=_RaisingPort(), seller_address=expected_seller
        )
        signer = ScriptEip712Signer(verifier_signer, account)
    else:
        print(
            "ABORT: no EIP-712 signer/account supplied to run_smoke "
            "(main loads it via load_eip712_signer; tests inject account)"
        )
        return 1
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(ledger),
        signer=signer,
        transport=recording,
        recorder=recorder,
        payer=signer.address,
    )
    request = aggregator_request(AggregatorCouponsInput(limit=20))
    try:
        result = executor.execute(TOOL_NAME, task_id, tool_use_id, request)
    except Exception as exc:  # noqa: BLE001  (signing/transport failure is an abort)
        print(f"ABORT: {type(exc).__name__}: {exc}")
        return 1

    if "blocked" in result:
        print(f"ABORT: blocked budget: {result}")
        return 1
    if result.get("price_mismatch"):
        print(
            f"ABORT: price_mismatch recorder_count={_recorder_count(recorder)} "
            f"reason={result.get('reason')}"
        )
        return 1
    if "error" in result:
        if (
            result.get("error") == "unexpected_status_402"
            or result.get("status") == 402
        ):
            print(
                "ABORT: retry_status_402 signed retry rejected by the seller; "
                "no spend: settle was withheld by the seller"
            )
        else:
            print(f"ABORT: executor error result: {result}")
        return 1

    # 3. Settle evidence (D6): 200 alone is not enough.
    print(f"resource: {json.dumps(result, sort_keys=True, indent=2)}")
    last = recording.last_response
    header = _header_value(last.headers, PAYMENT_RESPONSE_HEADER) if last else None
    if not header or not header.strip():
        print(
            "ABORT: settled-not-evidenced retry returned 200 without a "
            "non-empty PAYMENT-RESPONSE header"
        )
        return 1
    print(f"buyer_wallet_address: {signer.address}")
    print(f"transaction: {_settle_tx_hash(header)}")
    print("OK: settled with PAYMENT-RESPONSE evidence")
    return 0


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """CLI entry point. Returns 0 (ok/dry-run), 1 (abort) or 2 (refusal)."""
    if env is None:
        env = os.environ
    config = parse_config(argv, env)  # argparse: --help/exit-2 via SystemExit
    refusals = preflight_refusals(config, env)
    if refusals:
        for reason in refusals:
            print(f"REFUSAL: {reason}", file=sys.stderr)
        return 2
    if config.mode != "live":
        # Dry-run returns BEFORE any transport/signer construction or key read.
        for line in dry_run_lines(config):
            print(line)
        return 0
    print(
        f"live preflight: facilitator_url={config.facilitator_url} (informational only)"
    )
    print(f"live preflight: rpc_url={config.rpc_url} (informational only)")
    print(f"live preflight: seller_base_url={config.seller_base_url}")
    print(
        "live preflight: buyer_wallet_address_present="
        f"{bool(config.buyer_wallet_address)}"
    )
    print(f"live preflight: buyer_private_key_present={config.buyer_private_key_present}")
    try:
        account = load_eip712_signer(env, config)
    except ValueError as exc:
        print(f"REFUSAL: {exc}", file=sys.stderr)
        return 2
    try:
        components = build_live_components(config)
    except ValueError as exc:
        print(f"REFUSAL: {exc}", file=sys.stderr)
        return 2
    return run_smoke(config, components.transport, account=account)


if __name__ == "__main__":
    raise SystemExit(main())
