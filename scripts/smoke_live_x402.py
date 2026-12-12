"""Manual live-smoke script for the deployed x402 seller (Plan 35, D1=A).

Operator tool, not acceptance: exercises the real buyer -> seller path
against a DEPLOYED seller (free ``GET /offers`` -> unsigned 402 ->
reserve -> signer verify -> sign once -> signed retry -> settle
evidence). The default mode is ``--dry-run``, which touches nothing:
no network, no KMS, no transport/signer construction, no spend.

Honest live boundary (Plan 35 §1.3 / D1 option A): the buyer KMS proof
is a signature over ``sha256(canonical payload)``, NOT an EIP-712
ExactEVM authorization, so a live facilitator will very likely reject
the signed retry. The seller then withholds the resource and this
script reports ``ABORT: retry_status_402 ... no spend`` (exit 1)
instead of claiming a live payment worked. Exit 0 requires a 200
retry carrying a non-empty ``PAYMENT-RESPONSE`` header (D6).

Safety (D5): no flag or env var accepts key material. Raw-key env vars
are refused by name (value never printed) in both modes; ``--live``
additionally refuses missing/malformed config and a KMS key id shaped
like raw key material before anything is sent or signed.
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
from buyer_api.signer import KmsSignerAdapter, Signer
from shared_python.in_memory_ledger import InMemoryLedger

TOOL_NAME = "aggregator_coupons"
ROUTE_PATH = "/agregador/cupons"
OFFERS_PATH = "/offers"
EXPECTED_NETWORK = "eip155:84532"
EXPECTED_CURRENCY = "USDC"
DEFAULT_FACILITATOR_URL = "https://x402.org/facilitator"
ZERO_ADDRESS = "0x" + "00" * 20
PAYMENT_RESPONSE_HEADER = "PAYMENT-RESPONSE"

# Env vars that must never be present around this script (D5): refused
# by NAME only; the value is never read into output.
RAW_KEY_ENVS = (
    "PRIVATE_KEY",
    "EVM_PRIVATE_KEY",
    "ETH_PRIVATE_KEY",
    "PRIVATE_KEY_HEX",
    "MNEMONIC",
    "SEED_PHRASE",
)

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_KMS_HEX_RE = re.compile(r"^(0x)?[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class SmokeConfig:
    """Resolved CLI/env configuration (CLI wins over env, Plan 35 §3.1)."""

    mode: str  # "dry-run" (default) or "live"
    seller_base_url: str = ""
    buyer_wallet_address: str = ""
    kms_key_id: str = ""
    expected_seller: str | None = None  # SELLER_ADDRESS env, if set
    facilitator_url: str = DEFAULT_FACILITATOR_URL


@dataclass(frozen=True)
class LiveComponents:
    """Real live-mode components built by :func:`build_live_components`."""

    transport: Any  # RecordingTransport wrapping the real transport
    signer_port: Any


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
            "(Plan 35, option A). Default is --dry-run: no network, no "
            "KMS, no signing. Under --live the KMS sha256 proof is not "
            "an EIP-712 authorization, so the facilitator will very "
            "likely reject the retry and the script aborts without spend."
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
        help="Funded KMS wallet address (env fallback: BUYER_WALLET_ADDRESS).",
    )
    parser.add_argument(
        "--kms-key-id",
        default=None,
        help="AWS KMS key id, not key material (env fallback: X402_KMS_KEY_ID).",
    )
    args = parser.parse_args(argv)

    def pick(cli_value: str | None, env_name: str) -> str:
        if cli_value is not None:
            return cli_value.strip()
        return _stripped(env, env_name)

    expected_seller = _stripped(env, "SELLER_ADDRESS") or None
    facilitator_url = _stripped(env, "FACILITATOR_URL") or DEFAULT_FACILITATOR_URL
    return SmokeConfig(
        mode="live" if args.live else "dry-run",
        seller_base_url=pick(args.seller_base_url, "SELLER_BASE_URL"),
        buyer_wallet_address=pick(args.buyer_wallet_address, "BUYER_WALLET_ADDRESS"),
        kms_key_id=pick(args.kms_key_id, "X402_KMS_KEY_ID"),
        expected_seller=expected_seller,
        facilitator_url=facilitator_url,
    )


def preflight_refusals(
    config: SmokeConfig, env: Mapping[str, str] | None = None
) -> list[str]:
    """Return refusal reasons (empty = cleared). Nothing is sent/signed.

    Raw-key env refusals apply in both modes (D5); the missing/malformed
    config refusals apply only to ``--live``. Values of raw-key env vars
    are never included in a refusal message.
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
    if config.mode != "live":
        return refusals
    if not config.seller_base_url:
        refusals.append(
            "seller base URL missing: pass --seller-base-url or set SELLER_BASE_URL"
        )
    payer = config.buyer_wallet_address
    if not payer:
        refusals.append(
            "buyer wallet address missing: pass --buyer-wallet-address "
            "or set BUYER_WALLET_ADDRESS"
        )
    elif not _ADDRESS_RE.match(payer):
        refusals.append(
            "buyer wallet address malformed: expected 0x followed by 40 hex characters"
        )
    elif payer.lower() == ZERO_ADDRESS:
        refusals.append("buyer wallet address is the zero address: refused")
    if not config.kms_key_id:
        refusals.append("KMS key id missing: pass --kms-key-id or set X402_KMS_KEY_ID")
    elif _KMS_HEX_RE.match(config.kms_key_id):
        refusals.append(
            "KMS key id looks like raw key material (64 hex characters): refused"
        )
    return refusals


def dry_run_lines(config: SmokeConfig) -> list[str]:
    """Would-be sequence for --dry-run. Secrets as booleans only (D5)."""
    return [
        "dry-run: no network calls, no KMS calls, no signing, no spend",
        f"mode: {config.mode}",
        f"seller_base_url: {config.seller_base_url or '(missing)'}",
        f"buyer_wallet_address: {config.buyer_wallet_address or '(missing)'}",
        f"kms_key_id_present: {bool(config.kms_key_id)}",
        f"expected_seller: {config.expected_seller or '(from GET /offers)'}",
        (
            f"facilitator_url: {config.facilitator_url} "
            "(informational only; the seller calls the facilitator)"
        ),
        "would-be sequence:",
        "  1. GET /offers",
        "  2. GET /agregador/cupons?limit=20 (unsigned, no proof headers)",
        "  3. GET /agregador/cupons?limit=20 (signed retry, one signing)",
        "     PAYMENT-SIGNATURE: <redacted-proof-not-built-in-dry-run>",
        "     X-PAYMENT: <redacted-proof-not-built-in-dry-run>",
        (
            "live note: under option A the KMS sha256 proof is not an EIP-712 "
            "ExactEVM authorization, so a live facilitator will very likely "
            "reject the signed retry (abort without spend)."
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
    config: SmokeConfig, transport: Any = None, signer_port: Any = None
) -> LiveComponents:
    """Build the real (live) transport + KMS signer port.

    Refuses a non-``KmsSignerAdapter`` signer port: fake ports exist
    only behind the ``run_smoke`` test seam, unreachable from the CLI.
    Construction is lazy (no network, no boto3) until the first call.
    """
    if signer_port is not None and not isinstance(signer_port, KmsSignerAdapter):
        raise ValueError(
            "live builder requires a KmsSignerAdapter signer port; "
            "fake signer ports are reachable only via the run_smoke test seam"
        )
    if transport is None:
        transport = HttpxSellerTransport(config.seller_base_url)
    recording = (
        transport
        if isinstance(transport, RecordingTransport)
        else RecordingTransport(transport)
    )
    if signer_port is None:
        signer_port = KmsSignerAdapter(config.kms_key_id)
    return LiveComponents(transport=recording, signer_port=signer_port)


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


def run_smoke(
    config: SmokeConfig,
    transport: Any = None,
    signer_port: Any = None,
    *,
    ledger: Any = None,
    recorder: Any = None,
    task_id: str | None = None,
    tool_use_id: str | None = None,
) -> int:
    """Run the live smoke flow; return the process exit code (0/1).

    Test seam: tests pass a fake transport and a fake KMS signer port
    (bypassing the live builder's ``KmsSignerAdapter`` check). The
    optional ``ledger``/``recorder``/id injection is reachable only
    from tests, never from the CLI: when a ledger is injected the
    caller owns its cap setup (e.g. cap < price for the blocked path);
    otherwise a fresh ledger gets cap == published price (0.01).
    """
    if isinstance(transport, RecordingTransport):
        recording = transport
    elif transport is not None:
        recording = RecordingTransport(transport)
    else:
        recording = RecordingTransport(HttpxSellerTransport(config.seller_base_url))
    if signer_port is None:
        signer_port = KmsSignerAdapter(config.kms_key_id)
    task_id = task_id or uuid.uuid4().hex
    tool_use_id = tool_use_id or uuid.uuid4().hex
    if ledger is None:
        ledger = InMemoryLedger()
        ledger.set_cap(task_id, float(TOOL_PRICES_USDC[TOOL_NAME]))
    if recorder is None:
        recorder = InMemoryMismatchRecorder()

    # 1. Free /offers FIRST, before any reserve/sign (drift => KMS 0).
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

    # 2. Real executor verbatim (D1=A): reserve -> unsigned 402 ->
    #    verify_accepts -> sign once -> signed retry with both headers.
    signer = Signer(
        kms_signer=signer_port,
        seller_address=expected_seller,
        key_id=config.kms_key_id,
    )
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(ledger),
        signer=signer,
        transport=recording,
        recorder=recorder,
        payer=config.buyer_wallet_address,
    )
    request = aggregator_request(AggregatorCouponsInput(limit=20))
    try:
        result = executor.execute(TOOL_NAME, task_id, tool_use_id, request)
    except Exception as exc:  # noqa: BLE001  (KMS/transport failure is an abort)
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
                "ABORT: retry_status_402 signed retry rejected by the seller "
                "(expected under option A: the KMS sha256 proof is not an "
                "EIP-712 authorization); no spend: settle was withheld "
                "by the seller"
            )
        else:
            print(f"ABORT: executor error result: {result}")
        return 1

    # 3. Settle evidence (D6): 200 alone is not enough.
    print(f"resource: {json.dumps(result, sort_keys=True)}")
    last = recording.last_response
    header = _header_value(last.headers, PAYMENT_RESPONSE_HEADER) if last else None
    if not header or not header.strip():
        print(
            "ABORT: settled-not-evidenced retry returned 200 without a "
            "non-empty PAYMENT-RESPONSE header"
        )
        return 1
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
        # Dry-run returns BEFORE any transport/signer construction (D5).
        for line in dry_run_lines(config):
            print(line)
        return 0
    print(
        f"live preflight: facilitator_url={config.facilitator_url} (informational only)"
    )
    print(f"live preflight: seller_base_url={config.seller_base_url}")
    print(
        "live preflight: buyer_wallet_address_present="
        f"{bool(config.buyer_wallet_address)}"
    )
    print(f"live preflight: kms_key_id_present={bool(config.kms_key_id)}")
    try:
        components = build_live_components(config)
    except ValueError as exc:
        print(f"REFUSAL: {exc}", file=sys.stderr)
        return 2
    return run_smoke(config, components.transport, components.signer_port)


if __name__ == "__main__":
    raise SystemExit(main())
