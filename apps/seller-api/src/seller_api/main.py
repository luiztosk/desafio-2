"""apps/seller-api — x402 seller API (Shopping track).

Routes:
  GET  /offers                     free, lists the 3 paid routes + prices
  GET  /agregador/cupons           x402 0.01 USDC
  POST /loja/cupons/aplicaveis     x402 0.03 USDC
  POST /entregas/cotacoes          x402 0.02 USDC

Paid routes return HTTP 402 with a ``PaymentRequired`` body (and the same
body encoded in the ``PAYMENT-REQUIRED`` header) when no valid payment proof
is present, and the resource once the facilitator has verified the proof
and settled it after the handler succeeded (Plan 18 §2). The payment gate
is hand-rolled FastAPI wiring behind injected ports; all facilitator crypto
lives in the production adapter / remote facilitator (hybrid, D1).
"""

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from x402 import PaymentPayload, PaymentRequired, PaymentRequirements
from x402.http import (
    DEFAULT_FACILITATOR_URL,
    PAYMENT_REQUIRED_HEADER,
    PAYMENT_RESPONSE_HEADER,
    PAYMENT_SIGNATURE_HEADER,
    X_PAYMENT_HEADER,
    decode_payment_signature_header,
    encode_payment_required_header,
    encode_payment_response_header,
)

from shared_python.oracle import MARA_BELOW_THRESHOLD_SHIPPING, MARA_STORES
from sim_data.catalog import CATALOG
from sim_data.coupons import COUPON_DB
from sim_data.postal_code_distance import (
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    POSTAL_CODE_DISTANCE_KM,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
)

# ---------------------------------------------------------------------------
# Configuration (env / Secrets Manager in prod; defaults for local smoke tests)
# ---------------------------------------------------------------------------
NETWORK = "eip155:84532"  # Base Sepolia CAIP-2 network identifier (frozen F1)
USDC_DECIMALS = 6
USDC = "USDC"  # asset identifier pinned by the frozen acceptance set (ACC-026)
MAX_TIMEOUT_SECONDS = 3600

# ---------------------------------------------------------------------------
# Published prices: the single catalog feeding both /offers and 402 accepts.
# ---------------------------------------------------------------------------
ROUTE_PRICES = {
    "aggregator_coupons": Decimal("0.01"),
    "store_applicable_coupons": Decimal("0.03"),
    "shipping_quotes": Decimal("0.02"),
}

# (route path, ROUTE_PRICES key, offers coverage) — coverage values are
# pinned by Plan 18 §2.1 so tests assert exact strings.
ROUTE_CATALOG = [
    ("/agregador/cupons", "aggregator_coupons", "all_stores"),
    ("/loja/cupons/aplicaveis", "store_applicable_coupons", "per_store_cart"),
    ("/entregas/cotacoes", "shipping_quotes", "per_store_postal_code"),
]


def amount_smallest_unit(usdc: Decimal) -> str:
    return str(int(usdc * Decimal(10**USDC_DECIMALS)))


def payment_requirements_for(
    route_name: str, seller_address: str
) -> PaymentRequirements:
    return PaymentRequirements(
        scheme="exact",
        network=NETWORK,
        asset=USDC,
        amount=amount_smallest_unit(ROUTE_PRICES[route_name]),
        pay_to=seller_address,
        max_timeout_seconds=MAX_TIMEOUT_SECONDS,
    )


# ---------------------------------------------------------------------------
# Resource data (Plan 18 §2.4-2.6). Catalog/coupon/postal data comes from
# sim_data (D3 inward edge); the oracle is never called to price a resource
# — its rules are mirrored over sim_data field names. Only constants absent
# from sim_data are taken from shared_python (mara below-threshold flat).
# ---------------------------------------------------------------------------
VALID_UNTIL = "2027-12-31"  # presentation constant stamped on aggregator items
AGGREGATOR_LIMIT_CAP = 20
SHIPPING_METHODS = ("standard", "express")
SHIPPING_ETA_DAYS = {
    "china_store": {"standard": 15, "express": 3},
    "libre_store": {"standard": 7, "express": 2},
    "mara_stores": {"standard": 5, "express": 2},
}


class _UnknownReference(ValueError):
    """A cart/store/postal reference absent from the catalog data (422)."""


def _catalog_subtotal(cart: Any) -> float:
    """Pre-discount cart subtotal from sim_data catalog prices, round2.

    Empty cart -> 0.0. Unknown product (or non-list cart) -> 422 signal.
    """
    if not isinstance(cart, list):
        raise _UnknownReference("cart must be a list of items")
    subtotal = 0.0
    for item in cart:
        product_id = item.get("product_id") if isinstance(item, dict) else None
        product = CATALOG.get(product_id) if isinstance(product_id, str) else None
        if product is None:
            raise _UnknownReference(f"unknown product_id: {product_id}")
        subtotal += float(product["price_brl"]) * int(item.get("qty", 1))
    return round(subtotal, 2)


def _effective_limit(raw_limit: Any) -> int:
    try:
        requested = int(raw_limit) if raw_limit is not None else AGGREGATOR_LIMIT_CAP
    except (TypeError, ValueError):
        requested = AGGREGATOR_LIMIT_CAP
    return max(0, min(requested, AGGREGATOR_LIMIT_CAP))


def _aggregator_items(product_id: Any, raw_limit: Any) -> list[dict[str, Any]]:
    """§2.6: all coupons, or those for the product's stores, in COUPON_DB
    insertion order. Unknown product -> empty list (still a paid 200)."""
    items = [
        {
            "store": coupon["store"],
            "code": code,
            "discount_pct": coupon["discount_pct"],
            "valid_until": VALID_UNTIL,
            "first_purchase_only": coupon["first_purchase_only"],
        }
        for code, coupon in COUPON_DB.items()
    ]
    if product_id is not None:
        product = CATALOG.get(product_id)
        if product is None:
            return []
        allowed_stores = set(product["stores"])
        items = [item for item in items if item["store"] in allowed_stores]
    return items[: _effective_limit(raw_limit)]


def _category_matches(coupon_category: Any, cart: list) -> bool:
    if coupon_category is None:
        return True
    return all(
        CATALOG[item["product_id"]]["category"] == coupon_category for item in cart
    )


def _coupon_eligible(
    coupon: dict,
    store: str,
    subtotal: float,
    cart: list,
    first_purchase_stores: Any,
) -> bool:
    if coupon["store"] != store:
        return False
    if subtotal < float(coupon["min_total_brl"]):
        return False
    if not _category_matches(coupon.get("category"), cart):
        return False
    return not (
        coupon["first_purchase_only"] and store not in (first_purchase_stores or [])
    )


def _select_best_coupon(
    store: str, subtotal: float, cart: list, first_purchase_stores: Any
) -> tuple[str | None, dict | None]:
    """Highest discount_pct wins; ties keep COUPON_DB insertion order
    (strict ``>`` replacement, never a sort — Plan 18 §2.4)."""
    best_code: str | None = None
    best_coupon: dict | None = None
    for code, coupon in COUPON_DB.items():
        if not _coupon_eligible(coupon, store, subtotal, cart, first_purchase_stores):
            continue
        if best_coupon is None or coupon["discount_pct"] > best_coupon["discount_pct"]:
            best_code, best_coupon = code, coupon
    return best_code, best_coupon


def _applicable_resource(body: dict) -> dict[str, Any]:
    store = body.get("store", "")
    cart = body.get("cart", [])
    profile = body.get("customer_profile") or {}
    first_purchase = (
        profile.get("first_purchase", []) if isinstance(profile, dict) else []
    )
    subtotal = _catalog_subtotal(cart)
    code, coupon = _select_best_coupon(store, subtotal, cart, first_purchase)
    if coupon is None:
        return {
            "best_coupon": None,
            "subtotal_after_discount": subtotal,
            "rules_applied": [],
        }
    return {
        "best_coupon": code,
        "subtotal_after_discount": round(
            subtotal * (1 - float(coupon["discount_pct"]) / 100), 2
        ),
        "rules_applied": ["first_purchase"] if coupon["first_purchase_only"] else [],
    }


def _shipping_cost(store: str, postal_code: str, subtotal: float) -> float:
    """§2.5/F2: base + per_km x distance, method-independent; mara
    free at/above threshold, else the shared flat below-threshold cost."""
    if postal_code not in POSTAL_CODE_DISTANCE_KM:
        raise _UnknownReference(f"unknown postal_code: {postal_code}")
    if store == MARA_STORES:
        if subtotal >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.00
        return MARA_BELOW_THRESHOLD_SHIPPING
    if store not in SHIPPING_BASE:
        raise _UnknownReference(f"unknown store: {store}")
    return round(
        SHIPPING_BASE[store]
        + SHIPPING_COST_PER_KM[store] * POSTAL_CODE_DISTANCE_KM[postal_code],
        2,
    )


def _shipping_resource(body: dict) -> dict[str, Any]:
    store = body.get("store", "")
    postal_code = body.get("postal_code", "")
    subtotal = _catalog_subtotal(body.get("cart", []))
    cost = _shipping_cost(store, postal_code, subtotal)
    return {
        "store": store,
        "postal_code": postal_code,
        "options": [
            {
                "method": method,
                "cost": cost,
                "eta_days": SHIPPING_ETA_DAYS[store][method],
            }
            for method in SHIPPING_METHODS
        ],
    }


def _unprocessable(detail: str) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": detail})


# ---------------------------------------------------------------------------
# Payment gate ports (Plan 18 §2.3). Tests inject fakes; no live network.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VerifyResult:
    is_valid: bool
    requirements: PaymentRequirements | None = None
    invalid_reason: str | None = None
    invalid_message: str | None = None
    payer: str | None = None


@dataclass(frozen=True)
class SettleResult:
    success: bool
    response_header: str | None = None
    error_reason: str | None = None
    error_message: str | None = None


class FacilitatorPort(Protocol):
    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        """Verify a payment proof against the route's requirements."""

    def settle(self, payload: str, requirements: PaymentRequirements) -> SettleResult:
        """Settle a previously verified payment proof."""


class ReplayStore(Protocol):
    def check_and_record(self, proof_hash: str, route: str) -> bool:
        """Record a proof hash; return True only on first sight."""


class InMemoryReplayStore:
    """Per-process replay guard expiring entries after the payment timeout."""

    def __init__(
        self,
        ttl_seconds: int = MAX_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._seen: dict[str, float] = {}

    def check_and_record(self, proof_hash: str, route: str) -> bool:
        now = self._clock()
        expires_at = self._seen.get(proof_hash)
        if expires_at is not None and expires_at > now:
            return False
        self._seen[proof_hash] = now + self._ttl_seconds
        return True


class HttpFacilitatorAdapter:
    """Production ``FacilitatorPort`` over the lib's HTTP facilitator client.

    The client is built lazily so importing this module never requires the
    facilitator transport. Undecodable proofs are reported invalid rather
    than raised; transport errors propagate to the gate, which maps any
    exception to 402.
    """

    def __init__(self, facilitator_url: str | None = None, client: Any = None) -> None:
        self._url = (
            facilitator_url or os.getenv("FACILITATOR_URL") or DEFAULT_FACILITATOR_URL
        )
        self._client = client

    def _facilitator_client(self) -> Any:
        if self._client is None:
            from x402.http import FacilitatorConfig, HTTPFacilitatorClientSync

            self._client = HTTPFacilitatorClientSync(FacilitatorConfig(url=self._url))
        return self._client

    @staticmethod
    def _decode(payload: str) -> PaymentPayload | None:
        try:
            decoded = decode_payment_signature_header(payload)
        except Exception:  # noqa: BLE001  (fail closed: undecodable proof is invalid)
            return None
        return decoded if isinstance(decoded, PaymentPayload) else None

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        decoded = self._decode(payload)
        if decoded is None:
            return VerifyResult(
                is_valid=False,
                requirements=requirements,
                invalid_reason="undecodable_payload",
            )
        response = self._facilitator_client().verify(decoded, requirements)
        accepted = getattr(decoded, "accepted", None)
        return VerifyResult(
            is_valid=response.is_valid,
            requirements=accepted if accepted is not None else requirements,
            invalid_reason=response.invalid_reason,
            invalid_message=response.invalid_message,
            payer=response.payer,
        )

    def settle(self, payload: str, requirements: PaymentRequirements) -> SettleResult:
        decoded = self._decode(payload)
        if decoded is None:
            return SettleResult(success=False, error_reason="undecodable_payload")
        response = self._facilitator_client().settle(decoded, requirements)
        header = None
        if response.success:
            try:
                header = encode_payment_response_header(response)
            except Exception:  # noqa: BLE001  (header is additive; never fail a settlement on encoding)
                header = None
        return SettleResult(
            success=response.success,
            response_header=header,
            error_reason=response.error_reason,
            error_message=response.error_message,
        )


# ---------------------------------------------------------------------------
# Gate helpers (order per Plan 18 §2.3: proof -> replay -> verify -> settle)
# ---------------------------------------------------------------------------
def _x402_response(route_name: str, seller_address: str) -> JSONResponse:
    body = PaymentRequired(
        x402_version=2,
        error="Payment required",
        accepts=[payment_requirements_for(route_name, seller_address)],
        extensions={"seller": seller_address, "network": NETWORK},
    )
    return JSONResponse(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        content=body.model_dump(mode="json"),
        headers={PAYMENT_REQUIRED_HEADER: encode_payment_required_header(body)},
    )


def _read_proof(request: Request) -> str | None:
    signature = request.headers.get(PAYMENT_SIGNATURE_HEADER)
    if signature is not None and signature.strip():
        return signature
    legacy = request.headers.get(X_PAYMENT_HEADER)
    if legacy is not None and legacy.strip():
        return legacy
    return None


def _requirements_match(
    candidate: PaymentRequirements | None, expected: PaymentRequirements
) -> bool:
    if candidate is None:
        return False
    return (
        getattr(candidate, "scheme", None) == expected.scheme
        and getattr(candidate, "amount", None) == expected.amount
        and getattr(candidate, "asset", None) == expected.asset
        and getattr(candidate, "network", None) == expected.network
        and getattr(candidate, "pay_to", None) == expected.pay_to
    )


def _check_payment(
    route_name: str,
    request: Request,
    seller_address: str,
    facilitator: FacilitatorPort,
    replay_store: ReplayStore,
) -> tuple[str, PaymentRequirements] | JSONResponse:
    proof = _read_proof(request)
    if proof is None:
        return _x402_response(route_name, seller_address)
    expected = payment_requirements_for(route_name, seller_address)
    proof_hash = hashlib.sha256(proof.encode("utf-8")).hexdigest()
    if not replay_store.check_and_record(proof_hash, route_name):
        return _x402_response(route_name, seller_address)
    try:
        result = facilitator.verify(proof, expected)
    except Exception:  # noqa: BLE001  (fail closed: any facilitator error is unpaid, ACC-063)
        return _x402_response(route_name, seller_address)
    if (
        result is None
        or not result.is_valid
        or not _requirements_match(result.requirements, expected)
    ):
        return _x402_response(route_name, seller_address)
    return proof, expected


def _settle_or_402(
    route_name: str,
    proof: str,
    expected: PaymentRequirements,
    seller_address: str,
    facilitator: FacilitatorPort,
) -> SettleResult | JSONResponse:
    try:
        result = facilitator.settle(proof, expected)
    except Exception:  # noqa: BLE001  (fail closed: no settle, no resource, §2.3 step 4)
        return _x402_response(route_name, seller_address)
    if result is None or not result.success:
        return _x402_response(route_name, seller_address)
    return result


def _paid_response(resource: dict[str, Any], settled: SettleResult) -> JSONResponse:
    headers: dict[str, str] = {}
    if settled.response_header:
        headers[PAYMENT_RESPONSE_HEADER] = settled.response_header
    return JSONResponse(content=resource, headers=headers)


# ---------------------------------------------------------------------------
# App factory: construction-injection seam for tests (fakes, no env hacks).
# ---------------------------------------------------------------------------
def create_app(
    *,
    seller_address: str | None = None,
    facilitator: FacilitatorPort | None = None,
    replay_store: ReplayStore | None = None,
    facilitator_url: str | None = None,
) -> FastAPI:
    resolved_seller = (
        seller_address
        if seller_address is not None
        else os.getenv("SELLER_ADDRESS", "0x" + "00" * 20)
    )
    resolved_facilitator: FacilitatorPort = (
        facilitator
        if facilitator is not None
        else HttpFacilitatorAdapter(facilitator_url)
    )
    resolved_store: ReplayStore = (
        replay_store if replay_store is not None else InMemoryReplayStore()
    )

    app = FastAPI(title="desafio-2 seller-api", version="0.1.0")

    @app.get("/offers", tags=["free"])
    def list_offers() -> dict[str, Any]:
        return {
            "routes": [
                {
                    "route": path,
                    "price_usdc": float(ROUTE_PRICES[route_name]),
                    "coverage": coverage,
                    "refresh": "static",
                }
                for path, route_name, coverage in ROUTE_CATALOG
            ],
            "currency": USDC,
            "network": NETWORK,
            "seller": resolved_seller,
        }

    @app.get("/agregador/cupons", tags=["paid"])
    async def aggregator_coupons(request: Request) -> JSONResponse:
        gate = _check_payment(
            "aggregator_coupons",
            request,
            resolved_seller,
            resolved_facilitator,
            resolved_store,
        )
        if isinstance(gate, JSONResponse):
            return gate
        proof, expected = gate
        resource = {
            "coupons": _aggregator_items(
                request.query_params.get("product_id"),
                request.query_params.get("limit"),
            )
        }
        settled = _settle_or_402(
            "aggregator_coupons", proof, expected, resolved_seller, resolved_facilitator
        )
        if isinstance(settled, JSONResponse):
            return settled
        return _paid_response(resource, settled)

    @app.post("/loja/cupons/aplicaveis", tags=["paid"])
    async def store_applicable_coupons(request: Request) -> JSONResponse:
        gate = _check_payment(
            "store_applicable_coupons",
            request,
            resolved_seller,
            resolved_facilitator,
            resolved_store,
        )
        if isinstance(gate, JSONResponse):
            return gate
        proof, expected = gate
        body = await request.json()
        try:
            resource = _applicable_resource(body)
        except ValueError as exc:  # unknown product -> 422, never priced at 0
            return _unprocessable(str(exc))
        settled = _settle_or_402(
            "store_applicable_coupons",
            proof,
            expected,
            resolved_seller,
            resolved_facilitator,
        )
        if isinstance(settled, JSONResponse):
            return settled
        return _paid_response(resource, settled)

    @app.post("/entregas/cotacoes", tags=["paid"])
    async def shipping_quotes(request: Request) -> JSONResponse:
        gate = _check_payment(
            "shipping_quotes",
            request,
            resolved_seller,
            resolved_facilitator,
            resolved_store,
        )
        if isinstance(gate, JSONResponse):
            return gate
        proof, expected = gate
        body = await request.json()
        try:
            resource = _shipping_resource(body)
        except ValueError as exc:  # unknown store/postal/product -> 422
            return _unprocessable(str(exc))
        settled = _settle_or_402(
            "shipping_quotes", proof, expected, resolved_seller, resolved_facilitator
        )
        if isinstance(settled, JSONResponse):
            return settled
        return _paid_response(resource, settled)

    return app


app = create_app()
