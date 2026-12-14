"""Paid-call orchestration (Plan 23 §2.3): ports, transport, executor.

``PaidCallExecutor`` owns the one paid-call seam:

    reserve (BudgetGuardCore, published price)
      -> blocked: structured blocked result, NO seller call, NO sign
    unsigned seller call (no proof headers)
      -> non-402 unexpected: error result + release reservation
      -> 402: parse accepts (body first, PAYMENT-REQUIRED header fallback),
         normalize to canonical dicts {scheme, amount, asset, network, pay_to}
         (seller wire ``payTo`` is mapped to ``pay_to`` HERE, at the
         transport boundary — the signer core stays strict ``pay_to``)
      -> signer.verify_accepts(reserved=published): mismatch releases the
         reservation, records exactly once via ``MismatchRecorder`` and
         returns a structured ``price_mismatch`` result (ACC-034: KMS 0)
      -> match: sign exactly once, ONE retry through the SAME transport
         carrying BOTH ``PAYMENT-SIGNATURE`` and ``X-PAYMENT`` headers,
         200 resource -> settle success=True

Double-reserve note (§2.3): in production the strands hook path also calls
the guard core before the tool body. The executor nevertheless reserves
through the core directly, and ledger idempotence on ``tool_use_id``
makes hook+executor double-entry harmless (same reservation, charged
once). The strands hook is the 4.4b agent-path adapter; it is never a
second charge.

The retry is the payment flow itself, executed once inside the tool —
never a wrapper-level auto-retry (Plan 23 §2.3 / Plan 18 App A).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from .hooks import BudgetGuardCore
from .signer import PriceMismatchError, Signer

PAYMENT_SIGNATURE_HEADER = "PAYMENT-SIGNATURE"
X_PAYMENT_HEADER = "X-PAYMENT"
PAYMENT_REQUIRED_HEADER = "PAYMENT-REQUIRED"
_ZERO_PAYER_ADDRESS = "0x" + "00" * 20


# ---------------------------------------------------------------------------
# Ports / transport types (Plan 23 §2.5)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TransportResponse:
    status_code: int
    json_body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TransportRequest:
    """One seller HTTP request spec, reused verbatim for the signed retry."""

    method: str
    path: str
    params: dict[str, Any] | None = None
    json_body: dict[str, Any] | None = None


class SellerTimeoutError(Exception):
    """Seller call timed out (translated at the httpx boundary)."""


class SellerTransport(Protocol):
    """Seller HTTP seam (buyer talks to the seller over HTTP only)."""

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> TransportResponse: ...


def _dict_json_body(response: Any) -> dict[str, Any] | None:
    """Response JSON body when it is a dict; ``None`` otherwise/on error."""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001  (non-JSON body -> None; status decides)
        return None
    return body if isinstance(body, dict) else None


# Timeout budget (frozen TMO spec): the HTTP API ~30s cap and the buyer
# Lambda 29s budget (Plan 52 D7/R2) bound the whole turn, model calls
# included. read=25s is sized to the coordinator-measured 24.7s cold seller
# invoke (secrets fetch + imports + CDP verify/settle); a FIRST paid call
# against a cold seller can eat nearly all of it on ONE of the unsigned /
# signed-retry invokes, so multi-paid-tool turns can still be
# gateway-truncated (the caller then sees a gateway error, not the
# structured blocked dict). Warm settles take seconds — 25s is cold
# headroom, not a promise. connect/write/pool 5/10/5 are generous for small
# JSON to one endpoint and should never bind. The 2s pre-warm on this same
# client only triggers/overlaps cold start; it never completes a 24.7s
# cold invoke, and its result is ignored.
class HttpxSellerTransport:
    """Production transport over ``httpx`` (lazy import, cached client)."""

    def __init__(self, base_url: str, client: Any = None) -> None:
        self.base_url = base_url
        self._client = client

    def _http_client(self) -> Any:
        if self._client is None:
            import httpx  # lazy: production adapter only

            self._client = httpx.Client(
                base_url=self.base_url,
                timeout=httpx.Timeout(
                    connect=5.0, read=25.0, write=10.0, pool=5.0
                ),
            )
        return self._client

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> TransportResponse:
        import httpx  # lazy: production adapter only

        kwargs: dict[str, Any] = {
            "params": params,
            "json": json_body,
            "headers": headers,
        }
        if timeout is not None:
            kwargs["timeout"] = timeout
        try:
            response = self._http_client().request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            # Message from str(exc) only: never touch exc.request (unset on
            # bare timeout exceptions, where access raises RuntimeError).
            raise SellerTimeoutError(str(exc)) from exc
        json_body = _dict_json_body(response)
        return TransportResponse(
            status_code=response.status_code,
            json_body=json_body,
            headers=dict(response.headers),
        )


class MismatchRecorder(Protocol):
    """Price-mismatch recording seam (ACC-034; benchmark count consumes it)."""

    def record(self, tool: str, tool_use_id: str, reason: str) -> None: ...


class InMemoryMismatchRecorder:
    """In-memory ``MismatchRecorder``: list of records + count property."""

    def __init__(self) -> None:
        self.records: list[dict[str, str]] = []

    @property
    def count(self) -> int:
        return len(self.records)

    def record(self, tool: str, tool_use_id: str, reason: str) -> None:
        self.records.append(
            {"tool": tool, "tool_use_id": tool_use_id, "reason": reason}
        )


# ---------------------------------------------------------------------------
# Paid-tool inputs (Plan 05 C.4 shapes; simple typed dataclasses — §2.5)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CartItem:
    product_id: str
    qty: int = 1


def _cart_payload(cart: Any) -> list[dict[str, Any]]:
    """Accept CartItem dataclasses, shared CartItems, or plain dicts."""
    payload: list[dict[str, Any]] = []
    for item in cart or []:
        if isinstance(item, dict):
            payload.append(
                {"product_id": item["product_id"], "qty": int(item.get("qty", 1))}
            )
        else:
            payload.append({"product_id": item.product_id, "qty": int(item.qty)})
    return payload


@dataclass(frozen=True)
class AggregatorCouponsInput:
    # Plan 05 C.4.1 requires product_id; the seller contract also allows
    # omitting it (all stores) — kept optional to match the landed seller.
    product_id: str | None = None
    limit: int = 20


@dataclass(frozen=True)
class ApplicableCouponsInput:
    store: str
    cart: list[Any]
    customer_profile: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ShippingQuoteInput:
    store: str
    postal_code: str
    cart: list[Any] = field(default_factory=list)


def aggregator_request(inp: AggregatorCouponsInput) -> TransportRequest:
    params: dict[str, Any] = {"limit": inp.limit}
    if inp.product_id is not None:
        params["product_id"] = inp.product_id
    return TransportRequest(method="GET", path="/agregador/cupons", params=params)


def applicable_request(inp: ApplicableCouponsInput) -> TransportRequest:
    return TransportRequest(
        method="POST",
        path="/loja/cupons/aplicaveis",
        json_body={
            "store": inp.store,
            "cart": _cart_payload(inp.cart),
            "customer_profile": inp.customer_profile or {},
        },
    )


def shipping_request(inp: ShippingQuoteInput) -> TransportRequest:
    return TransportRequest(
        method="POST",
        path="/entregas/cotacoes",
        json_body={
            "store": inp.store,
            "postal_code": inp.postal_code,
            "cart": _cart_payload(inp.cart),
        },
    )


# ---------------------------------------------------------------------------
# 402 parsing / normalization at the transport boundary (Plan 23 §2.2)
# ---------------------------------------------------------------------------
def _normalize_entry(entry: Any) -> dict[str, Any]:
    """Map one accepts entry (dict or lib object) to the canonical dict."""
    if isinstance(entry, dict):
        pay_to = entry.get("pay_to") or entry.get("payTo")
        timeout = entry.get("max_timeout_seconds", entry.get("maxTimeoutSeconds"))
        amount = entry.get("amount")
        scheme = entry.get("scheme")
        asset = entry.get("asset")
        network = entry.get("network")
        extra = entry.get("extra")
    else:
        pay_to = getattr(entry, "pay_to", None)
        timeout = getattr(entry, "max_timeout_seconds", None)
        amount = getattr(entry, "amount", None)
        scheme = getattr(entry, "scheme", None)
        asset = getattr(entry, "asset", None)
        network = getattr(entry, "network", None)
        extra = getattr(entry, "extra", None)
    normalized: dict[str, Any] = {
        "scheme": scheme,
        "amount": str(amount) if amount is not None else None,
        "asset": asset,
        "network": network,
        "pay_to": pay_to,
        "extra": extra,
    }
    if timeout is not None:
        normalized["max_timeout_seconds"] = timeout
    return normalized


def _normalize_accepts(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list):
        return []
    return [_normalize_entry(entry) for entry in entries]


def _header_value(headers: dict[str, str], name: str) -> str | None:
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value
    return None


def parse_accepts(response: TransportResponse) -> list[dict[str, Any]]:
    """Body-first accepts parse; PAYMENT-REQUIRED header fallback (§2.2)."""
    body = response.json_body
    if isinstance(body, dict):
        accepted = _normalize_accepts(body.get("accepts"))
        if accepted:
            return accepted
    header = _header_value(response.headers, PAYMENT_REQUIRED_HEADER)
    if header:
        try:
            from x402.http import decode_payment_required_header

            decoded = decode_payment_required_header(header)
        except Exception:  # noqa: BLE001  (unparseable 402 is a mismatch, never sign)
            return []
        return _normalize_accepts(list(getattr(decoded, "accepts", []) or []))
    return []


# ---------------------------------------------------------------------------
# Executor (Plan 23 §2.3)
# ---------------------------------------------------------------------------
class PaidCallExecutor:
    """Reserve -> unsigned call -> 402 verify -> sign once -> signed retry."""

    def __init__(
        self,
        *,
        guard_core: BudgetGuardCore,
        signer: Signer,
        transport: SellerTransport,
        recorder: MismatchRecorder,
        payer: str = _ZERO_PAYER_ADDRESS,
    ) -> None:
        # KMS-backed guard (Plan 45 §4.4): a signer declaring a non-empty
        # KMS key id must never sign with the zero/empty placeholder payer.
        # Duck signers without a ``key_id`` attribute are not KMS-backed.
        if hasattr(signer, "key_id") and bool(signer.key_id):
            normalized = str(payer or "").strip().lower()
            if normalized in ("", _ZERO_PAYER_ADDRESS):
                raise ValueError(
                    "KMS-backed signer requires an explicit non-zero payer "
                    "address derived from the KMS public key"
                )
        self.guard_core = guard_core
        self.signer = signer
        self.transport = transport
        self.recorder = recorder
        # Offline placeholder by default; production composition passes the
        # buyer's wallet address (KMS key metadata) — live wiring is 4.4b+.
        self.payer = payer

    def _send(
        self, request: TransportRequest, headers: dict[str, str] | None = None
    ) -> TransportResponse:
        # Positional call: duck-typed transports may name params differently.
        return self.transport.request(
            request.method, request.path, request.params, request.json_body, headers
        )

    def _settle(
        self, tool_name: str, task_id: str, tool_use_id: str, success: bool
    ) -> None:
        self.guard_core.settle_for(
            tool_name, task_id, tool_use_id, success=success, was_cancelled=False
        )

    def _timeout_result(
        self, tool_name: str, task_id: str, tool_use_id: str
    ) -> dict[str, Any]:
        self._settle(tool_name, task_id, tool_use_id, success=False)
        return {"blocked": "timeout", "tool": tool_name}

    def warm_seller(self) -> None:
        """Best-effort pre-warm: free route, never raises, no spend."""
        try:
            self.transport.request("GET", "/offers", None, None, None, timeout=2.0)
        except Exception:  # noqa: BLE001  (pre-warm is strictly best-effort)
            return

    def _error_result(
        self,
        tool_name: str,
        task_id: str,
        tool_use_id: str,
        response: TransportResponse,
    ) -> dict[str, Any]:
        self._settle(tool_name, task_id, tool_use_id, success=False)
        return {
            "error": f"unexpected_status_{response.status_code}",
            "tool": tool_name,
            "status": response.status_code,
            "body": response.json_body,
        }

    def execute(
        self,
        tool_name: str,
        task_id: str,
        tool_use_id: str,
        request: TransportRequest,
    ) -> dict[str, Any]:
        reservation = self.guard_core.reserve_for(tool_name, task_id, tool_use_id)
        if "blocked" in reservation:
            return reservation
        if reservation["price"] is None:
            # Executor serves paid tools only; an unknown/free name never
            # reaches the seller, the signer, or the ledger.
            return {"error": "unknown_tool", "tool": tool_name}

        reserved = Decimal(str(reservation["price"]))

        try:
            unsigned = self._send(request)
        except SellerTimeoutError:
            return self._timeout_result(tool_name, task_id, tool_use_id)
        if unsigned.status_code != 402:
            return self._error_result(tool_name, task_id, tool_use_id, unsigned)

        accepts = parse_accepts(unsigned)
        try:
            self.signer.verify_accepts(tool_name, reserved, accepts)
        except PriceMismatchError as exc:
            # ACC-034: release, record exactly once, never sign/send proof.
            self._settle(tool_name, task_id, tool_use_id, success=False)
            self.recorder.record(tool_name, tool_use_id, str(exc))
            return {
                "price_mismatch": True,
                "tool": tool_name,
                "reason": str(exc),
            }

        proof = self.signer.build_x402_header(
            tool_name, reserved, accepts, payer=self.payer
        )
        try:
            retry = self._send(
                request,
                headers={
                    PAYMENT_SIGNATURE_HEADER: proof,
                    X_PAYMENT_HEADER: proof,
                },
            )
        except SellerTimeoutError:
            return self._timeout_result(tool_name, task_id, tool_use_id)
        if retry.status_code != 200:
            return self._error_result(tool_name, task_id, tool_use_id, retry)
        self._settle(tool_name, task_id, tool_use_id, success=True)
        return retry.json_body or {}
