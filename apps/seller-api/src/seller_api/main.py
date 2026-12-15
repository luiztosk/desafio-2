"""apps/seller-api — x402 seller API (Shopping track).

Routes:
  GET  /offers                     free, lists the 3 paid routes + prices
  GET  /catalog/products/{id}      free, per-store catalog prices (Q5)
  GET  /catalog/products/search    free, fuzzy name/brand catalog search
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
import logging
import os
import time
import unicodedata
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
    INVALID_POSTAL_CODE_DETAIL,
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
    postal_distance_km,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration (env / Secrets Manager in prod; defaults for local smoke tests)
# ---------------------------------------------------------------------------
NETWORK = "eip155:84532"  # Base Sepolia CAIP-2 network identifier (frozen F1)
USDC_DECIMALS = 6
USDC = "USDC"  # /offers currency only; wire asset is USDC_ASSET (Plan 40 D1', supersedes ACC-026 pin)
USDC_ASSET = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
USDC_NAME = "USDC"
USDC_VERSION = "2"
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
        asset=USDC_ASSET,
        amount=amount_smallest_unit(ROUTE_PRICES[route_name]),
        pay_to=seller_address,
        max_timeout_seconds=MAX_TIMEOUT_SECONDS,
        extra={"name": USDC_NAME, "version": USDC_VERSION},
    )


# ---------------------------------------------------------------------------
# Resource data (Plan 18 §2.4-2.6). Catalog/coupon/postal data comes from
# sim_data (D3 inward edge); the oracle is never called to price a resource
# — its rules are mirrored over sim_data field names. Only constants absent
# from sim_data are taken from shared_python (mara below-threshold flat).
# ---------------------------------------------------------------------------
VALID_UNTIL = "2027-12-31"  # presentation constant stamped on aggregator items
AGGREGATOR_LIMIT_CAP = 20
PRODUCT_SEARCH_LIMIT = 10
SHIPPING_METHODS = ("standard", "express")
SHIPPING_ETA_DAYS = {
    "china_store": {"standard": 15, "express": 3},
    "libre_store": {"standard": 7, "express": 2},
    "mara_stores": {"standard": 5, "express": 2},
}


class _UnknownReference(ValueError):
    """A cart/store/postal reference absent from the catalog data (422)."""


def _normalize_search_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_marks.casefold().split())


def _search_haystack(record) -> str:
    parts = [
        str(record.get("name") or ""),
        str(record.get("brand") or ""),
        str(record.get("category") or ""),
        *[str(keyword) for keyword in (record.get("keywords") or [])],
    ]
    return _normalize_search_text(" ".join(parts))


def _name_query_matches(record, name_query) -> bool:
    if not name_query:
        return True
    return name_query in _search_haystack(record)


def _brand_query_matches(record, brand_query) -> bool:
    if not brand_query:
        return True
    return brand_query in _normalize_search_text(str(record.get("brand") or ""))


def _category_query_matches(record, category_query) -> bool:
    if not category_query:
        return True
    normalized_category = _normalize_search_text(
        str(record.get("category") or "")
    )
    if category_query == normalized_category:
        return True
    keywords = [
        _normalize_search_text(str(keyword))
        for keyword in (record.get("keywords") or [])
    ]
    return any(category_query in keyword for keyword in keywords)


def _normalized_name_if_match(record, name_query, brand_query, category_query=""):
    if not _name_query_matches(record, name_query):
        return None
    if not _brand_query_matches(record, brand_query):
        return None
    if not _category_query_matches(record, category_query):
        return None
    return _normalize_search_text(str(record.get("name") or ""))


def _name_query_tier(record, name_query):
    """Tier of the name param's best field: 0 name, 1 brand, else 2."""
    normalized_name = _normalize_search_text(str(record.get("name") or ""))
    if name_query in normalized_name:
        return 0
    normalized_brand = _normalize_search_text(str(record.get("brand") or ""))
    return 1 if name_query in normalized_brand else 2


def _search_relevance_tier(record, name_query, brand_query, category_query):
    """Best-field relevance tier for an already AND-matched record (0 best).

    Per provided param, the tier of its best matching field: name -> 0 for
    a name-field substring hit, 1 for a brand-field substring hit, else 2
    (category-field/keyword haystack only); brand -> 1 (the brand param
    matches the brand field only, as ``_brand_query_matches`` enforces);
    category -> 0 for an exact normalized-category match, else 2 (the
    keyword-substring fallback ``_category_query_matches`` enforces).
    The record tier is the minimum over provided params; with no params
    every record is tier 0, so an unfiltered listing keeps pure name
    order. AND matching itself is unchanged (``_normalized_name_if_match``);
    tiers only order the matches.
    """
    tiers = []
    if name_query:
        tiers.append(_name_query_tier(record, name_query))
    if brand_query:
        tiers.append(1)
    if category_query:
        normalized_category = _normalize_search_text(
            str(record.get("category") or "")
        )
        tiers.append(0 if category_query == normalized_category else 2)
    return min(tiers) if tiers else 0


def _search_products(records, name, brand, category=None):
    name_query = _normalize_search_text(name) if name is not None else ""
    brand_query = _normalize_search_text(brand) if brand is not None else ""
    category_query = _normalize_search_text(category) if category is not None else ""
    matches = []
    for product_id, record in records:
        normalized_name = _normalized_name_if_match(
            record, name_query, brand_query, category_query
        )
        if normalized_name is not None:
            tier = _search_relevance_tier(
                record, name_query, brand_query, category_query
            )
            matches.append((tier, normalized_name, product_id, record))
    matches.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
    return [
        {
            "product_id": product_id,
            "name": record["name"],
            "brand": record["brand"],
            "category": record.get("category"),
            "prices_by_store": {
                store: float(price) for store, price in record["prices_by_store"].items()
            },
        }
        for _tier, _normalized_name, product_id, record in matches[
            :PRODUCT_SEARCH_LIMIT
        ]
    ]


def _product_record_from_item(item):
    return {
        "name": item["name"],
        "brand": item["brand"],
        "prices_by_store": {
            store: float(price) for store, price in item["prices_by_store"].items()
        },
        "weight_kg": float(item["weight_kg"]),
        "category": item["category"],
        "keywords": [str(k) for k in (item.get("keywords") or [])],
    }


class CatalogSource(Protocol):
    """Read seam for catalog/coupon data (Plan 34 D2)."""

    def get_product(self, product_id: str) -> dict | None:
        """Return the sim-data-shaped product record, or None when absent."""

    def list_coupons(self) -> dict[str, dict]:
        """Return every coupon keyed by coupon code, in source order."""

    def search_products(
        self, name: str | None, brand: str | None, category: str | None = None
    ) -> list[dict[str, Any]]:
        """Return bounded fuzzy name/brand matches in search order."""


class DynamoTable(Protocol):
    """Duck-typed resource Table; a boto3 resource ``Table`` satisfies it."""

    def get_item(self, *, Key: dict, ConsistentRead: bool) -> dict: ...
    def scan(
        self,
        *,
        ConsistentRead: bool,
        ExclusiveStartKey: dict | None = None,
    ) -> dict: ...


class DynamoResource(Protocol):
    """Duck-typed boto3 resource; ``boto3.resource("dynamodb", …)`` satisfies it."""

    def Table(self, name: str) -> DynamoTable: ...


class SimDataCatalogSource:
    """Default source reading the module globals on every call (D6).

    Reads go through the ``CATALOG``/``COUPON_DB`` globals per call (never a
    construction-time snapshot), so mutations of those dicts stay visible
    to already-built apps exactly as under the legacy direct reads.
    """

    def get_product(self, product_id: str) -> dict | None:
        return CATALOG.get(product_id)

    def list_coupons(self) -> dict[str, dict]:
        return COUPON_DB

    def search_products(
        self, name: str | None, brand: str | None, category: str | None = None
    ) -> list[dict[str, Any]]:
        return _search_products(CATALOG.items(), name, brand, category)


_SIMDATA_SOURCE = SimDataCatalogSource()


class DynamoCatalogSource:
    """Catalog source over the seeded DynamoDB tables (Plan 34 D2/D4).

    The resource is injected in tests (a hand-written fake); in production it
    is built lazily on the first read, mirroring ``HttpFacilitatorAdapter``
    — importing this module or constructing the source never imports
    ``boto3``. Items arrive in native shape (Decimal numerics) and are
    normalized here, the single Decimal-to-float site, into the plain
    dicts the legacy helpers already consume. Coupons are returned in
    ``coupon_code`` ascending order (D3); scan order is undefined.
    """

    def __init__(
        self,
        resource: DynamoResource | None = None,
        product_catalog_table: str = "product-catalog",
        coupons_table: str = "coupons",
    ) -> None:
        self._resource = resource
        self._product_catalog_table_name = product_catalog_table
        self._coupons_table_name = coupons_table
        self._product_table_obj: DynamoTable | None = None
        self._coupons_table_obj: DynamoTable | None = None

    def _dynamo_resource(self) -> DynamoResource:
        if self._resource is None:
            import boto3

            self._resource = boto3.resource(
                "dynamodb",
                region_name=os.getenv("AWS_REGION") or None,
                endpoint_url=os.getenv("DYNAMODB_ENDPOINT_URL") or None,
            )
        return self._resource

    def _product_table(self) -> DynamoTable:
        if self._product_table_obj is None:
            self._product_table_obj = self._dynamo_resource().Table(
                self._product_catalog_table_name
            )
        return self._product_table_obj

    def _coupons_table(self) -> DynamoTable:
        if self._coupons_table_obj is None:
            self._coupons_table_obj = self._dynamo_resource().Table(
                self._coupons_table_name
            )
        return self._coupons_table_obj

    @staticmethod
    def _product_record_from_item(item):
        return _product_record_from_item(item)

    def get_product(self, product_id: str) -> dict | None:
        response = self._product_table().get_item(
            Key={"product_id": product_id},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            return None
        return _product_record_from_item(item)

    def search_products(
        self, name: str | None, brand: str | None, category: str | None = None
    ) -> list[dict[str, Any]]:
        items: list[dict] = []
        exclusive_start_key: dict | None = None
        while True:
            scan_kwargs: dict[str, Any] = {
                "ConsistentRead": True,
            }
            if exclusive_start_key is not None:
                scan_kwargs["ExclusiveStartKey"] = exclusive_start_key
            response = self._product_table().scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            exclusive_start_key = response.get("LastEvaluatedKey")
            if not exclusive_start_key:
                break
        return _search_products(
            [(item["product_id"], _product_record_from_item(item)) for item in items],
            name,
            brand,
            category,
        )

    def list_coupons(self) -> dict[str, dict]:
        items: list[dict] = []
        exclusive_start_key: dict | None = None
        while True:
            scan_kwargs: dict[str, Any] = {
                "ConsistentRead": True,
            }
            if exclusive_start_key is not None:
                scan_kwargs["ExclusiveStartKey"] = exclusive_start_key
            response = self._coupons_table().scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            exclusive_start_key = response.get("LastEvaluatedKey")
            if not exclusive_start_key:
                break
        coupons: dict[str, dict] = {}
        for item in sorted(items, key=lambda entry: entry["coupon_code"]):
            coupons[item["coupon_code"]] = {
                "store": item["store"],
                "discount_pct": float(item["discount_pct"]),
                "first_purchase_only": item["first_purchase_only"],
                "min_total_brl": float(item["min_total_brl"]),
                "category": item.get("category"),
            }
        return coupons


def _resolve_source(source: CatalogSource | None) -> CatalogSource:
    return source if source is not None else _SIMDATA_SOURCE


def _catalog_subtotal(
    cart: Any, store: str, source: CatalogSource | None = None
) -> float:
    """Pre-discount cart subtotal at ``store`` prices, round2.

    Empty cart -> 0.0 (the store check is skipped: no item needs a price).
    Unknown product, a store the product is not sold at, or a non-list
    cart -> 422 signal.
    """
    if not isinstance(cart, list):
        raise _UnknownReference("cart must be a list of items")
    resolved = _resolve_source(source)
    subtotal = 0.0
    for item in cart:
        product_id = item.get("product_id") if isinstance(item, dict) else None
        product = (
            resolved.get_product(product_id) if isinstance(product_id, str) else None
        )
        if product is None:
            raise _UnknownReference(f"unknown product_id: {product_id}")
        prices_by_store = product["prices_by_store"]
        if store not in prices_by_store:
            raise _UnknownReference(
                f"unknown store for product: {store} not sold {product_id}"
            )
        subtotal += float(prices_by_store[store]) * int(item.get("qty", 1))
    return round(subtotal, 2)


def _effective_limit(raw_limit: Any) -> int:
    try:
        requested = int(raw_limit) if raw_limit is not None else AGGREGATOR_LIMIT_CAP
    except (TypeError, ValueError):
        requested = AGGREGATOR_LIMIT_CAP
    return max(0, min(requested, AGGREGATOR_LIMIT_CAP))


def _aggregator_items(
    product_id: Any, raw_limit: Any, source: CatalogSource | None = None
) -> list[dict[str, Any]]:
    """§2.6: all coupons, or those for the product's stores, in source
    order. Unknown product -> empty list (still a paid 200)."""
    resolved = _resolve_source(source)
    items = [
        {
            "store": coupon["store"],
            "code": code,
            "discount_pct": coupon["discount_pct"],
            "valid_until": VALID_UNTIL,
            "first_purchase_only": coupon["first_purchase_only"],
        }
        for code, coupon in resolved.list_coupons().items()
    ]
    if product_id is not None:
        product = resolved.get_product(product_id)
        if product is None:
            return []
        allowed_stores = set(product["prices_by_store"])
        items = [item for item in items if item["store"] in allowed_stores]
    return items[: _effective_limit(raw_limit)]


def _category_matches(
    coupon_category: Any, cart: list, source: CatalogSource | None = None
) -> bool:
    if coupon_category is None:
        return True
    resolved = _resolve_source(source)
    return all(
        resolved.get_product(item["product_id"])["category"] == coupon_category
        for item in cart
    )


def _coupon_eligible(
    coupon: dict,
    store: str,
    subtotal: float,
    cart: list,
    first_purchase_stores: Any,
    source: CatalogSource | None = None,
) -> bool:
    if coupon["store"] != store:
        return False
    if subtotal < float(coupon["min_total_brl"]):
        return False
    if not _category_matches(coupon.get("category"), cart, source=source):
        return False
    return not (
        coupon["first_purchase_only"] and store not in (first_purchase_stores or [])
    )


def _select_best_coupon(
    store: str,
    subtotal: float,
    cart: list,
    first_purchase_stores: Any,
    source: CatalogSource | None = None,
) -> tuple[str | None, dict | None]:
    """Highest discount_pct wins; on equal pct a first-purchase-only
    candidate replaces a non-first incumbent, otherwise the incumbent
    (source mapping order) is kept (strict ``>`` plus the first-purchase
    tie-break — Plan 18 §2.4, catalog-v2)."""
    resolved = _resolve_source(source)
    best_code: str | None = None
    best_coupon: dict | None = None
    for code, coupon in resolved.list_coupons().items():
        if not _coupon_eligible(
            coupon, store, subtotal, cart, first_purchase_stores, source=resolved
        ):
            continue
        if (
            best_coupon is None
            or coupon["discount_pct"] > best_coupon["discount_pct"]
            or (
                coupon["discount_pct"] == best_coupon["discount_pct"]
                and coupon.get("first_purchase_only")
                and not best_coupon.get("first_purchase_only")
            )
        ):
            best_code, best_coupon = code, coupon
    return best_code, best_coupon


def _applicable_resource(
    body: dict, source: CatalogSource | None = None
) -> dict[str, Any]:
    store = body.get("store", "")
    cart = body.get("cart", [])
    profile = body.get("customer_profile") or {}
    first_purchase = (
        profile.get("first_purchase", []) if isinstance(profile, dict) else []
    )
    subtotal = _catalog_subtotal(cart, store, source=source)
    if source is None or isinstance(source, SimDataCatalogSource):
        # Legacy 4-argument call shape on the sim-data path (D6): spies and
        # direct callers bound to the old signature keep working untouched.
        code, coupon = _select_best_coupon(store, subtotal, cart, first_purchase)
    else:
        code, coupon = _select_best_coupon(
            store, subtotal, cart, first_purchase, source=source
        )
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
    try:
        distance_km = postal_distance_km(postal_code)
    except ValueError as exc:
        raise _UnknownReference(str(exc)) from exc
    if store == MARA_STORES:
        if subtotal >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.00
        return MARA_BELOW_THRESHOLD_SHIPPING
    if store not in SHIPPING_BASE:
        raise _UnknownReference(f"unknown store: {store}")
    return round(
        SHIPPING_BASE[store]
        + SHIPPING_COST_PER_KM[store] * distance_km,
        2,
    )


def _shipping_resource(
    body: dict, source: CatalogSource | None = None
) -> dict[str, Any]:
    store = body.get("store", "")
    postal_code = body.get("postal_code")
    subtotal = _catalog_subtotal(body.get("cart", []), store, source=source)
    if postal_code is None:
        raise _UnknownReference(INVALID_POSTAL_CODE_DETAIL)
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

    def __init__(
        self,
        facilitator_url: str | None = None,
        client: Any = None,
        *,
        cdp_config_factory: Callable[[], Any] | None = None,
        http_client_factory: Callable[[Any], Any] | None = None,
    ) -> None:
        self._url = (
            facilitator_url or os.getenv("FACILITATOR_URL") or DEFAULT_FACILITATOR_URL
        )
        self._explicit_url = facilitator_url or None
        self._client = client
        self._cdp_config_factory = cdp_config_factory
        self._http_client_factory = http_client_factory

    def _build_http_client(self, config: Any) -> Any:
        if self._http_client_factory is not None:
            return self._http_client_factory(config)
        from x402.http import HTTPFacilitatorClientSync

        return HTTPFacilitatorClientSync(config)

    def _cdp_config(self) -> Any:
        if self._cdp_config_factory is not None:
            return self._cdp_config_factory()
        from cdp.x402 import create_facilitator_config

        return create_facilitator_config()

    def _facilitator_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._explicit_url is not None:
            from x402.http import FacilitatorConfig

            self._client = self._build_http_client(
                FacilitatorConfig(url=self._explicit_url)
            )
            return self._client
        has_key_id = bool((os.getenv("CDP_API_KEY_ID") or "").strip())
        has_key_secret = bool((os.getenv("CDP_API_KEY_SECRET") or "").strip())
        if has_key_id and has_key_secret:
            self._client = self._build_http_client(self._cdp_config())
            return self._client
        if has_key_id or has_key_secret:
            raise ValueError(
                "CDP_API_KEY_ID and CDP_API_KEY_SECRET must both be set "
                "(or both unset)"
            )
        from x402.http import FacilitatorConfig

        self._client = self._build_http_client(FacilitatorConfig(url=self._url))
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
        and getattr(candidate, "extra", None) == expected.extra
    )


def _gate_log_extra(
    route_name: str,
    gate_event: str,
    invalid_reason: str | None = None,
    invalid_message: str | None = None,
    error_reason: str | None = None,
    error_message: str | None = None,
    exc: Exception | None = None,
) -> dict[str, Any]:
    extra: dict[str, Any] = {
        "route_name": route_name,
        "gate_event": gate_event,
        "invalid_reason": invalid_reason,
        "invalid_message": invalid_message,
        "error_reason": error_reason,
        "error_message": error_message,
    }
    if exc is not None:
        extra["exc_type"] = type(exc).__name__
        extra["exc_message"] = str(exc)
    return extra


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
    except Exception as exc:  # noqa: BLE001  (fail closed: any facilitator error is unpaid, ACC-063)
        logger.warning(
            "payment gate verify exception route_name=%s gate_event=%s exc_type=%s exc_message=%s",
            route_name,
            "verify_exception",
            type(exc).__name__,
            str(exc),
            extra=_gate_log_extra(route_name, "verify_exception", exc=exc),
        )
        return _x402_response(route_name, seller_address)
    if result is None:
        logger.warning(
            "payment gate verify rejected route_name=%s gate_event=%s invalid_reason=%s invalid_message=%s",
            route_name,
            "verify_no_result",
            None,
            None,
            extra=_gate_log_extra(route_name, "verify_no_result"),
        )
        return _x402_response(route_name, seller_address)
    if not result.is_valid:
        logger.warning(
            "payment gate verify rejected route_name=%s gate_event=%s invalid_reason=%s invalid_message=%s",
            route_name,
            "verify_invalid",
            result.invalid_reason,
            result.invalid_message,
            extra=_gate_log_extra(
                route_name,
                "verify_invalid",
                invalid_reason=result.invalid_reason,
                invalid_message=result.invalid_message,
            ),
        )
        return _x402_response(route_name, seller_address)
    if not _requirements_match(result.requirements, expected):
        logger.warning(
            "payment gate verify rejected route_name=%s gate_event=%s invalid_reason=%s invalid_message=%s",
            route_name,
            "verify_requirements_mismatch",
            result.invalid_reason,
            result.invalid_message,
            extra=_gate_log_extra(
                route_name,
                "verify_requirements_mismatch",
                invalid_reason=result.invalid_reason,
                invalid_message=result.invalid_message,
            ),
        )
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
    except Exception as exc:  # noqa: BLE001  (fail closed: no settle, no resource, §2.3 step 4)
        logger.warning(
            "payment gate settle exception route_name=%s gate_event=%s exc_type=%s exc_message=%s",
            route_name,
            "settle_exception",
            type(exc).__name__,
            str(exc),
            extra=_gate_log_extra(route_name, "settle_exception", exc=exc),
        )
        return _x402_response(route_name, seller_address)
    if result is None:
        logger.warning(
            "payment gate settle rejected route_name=%s gate_event=%s error_reason=%s error_message=%s",
            route_name,
            "settle_no_result",
            None,
            None,
            extra=_gate_log_extra(route_name, "settle_no_result"),
        )
        return _x402_response(route_name, seller_address)
    if not result.success:
        logger.warning(
            "payment gate settle rejected route_name=%s gate_event=%s error_reason=%s error_message=%s",
            route_name,
            "settle_failed",
            result.error_reason,
            result.error_message,
            extra=_gate_log_extra(
                route_name,
                "settle_failed",
                error_reason=result.error_reason,
                error_message=result.error_message,
            ),
        )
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
def _resolve_catalog_backend(catalog_backend: str | None) -> str:
    resolved = (
        catalog_backend
        if catalog_backend is not None
        else (os.getenv("SELLER_CATALOG_BACKEND") or "simdata")
    )
    if resolved not in ("simdata", "dynamo"):
        raise ValueError(
            f"unknown catalog backend: {resolved} (expected 'simdata' or 'dynamo')"
        )
    return resolved


def _resolve_table_name(table: str | None, env_var: str, default: str) -> str:
    if table is not None:
        return table
    return os.getenv(env_var) or default


def _build_catalog_source(
    catalog_backend: str | None,
    dynamo_resource: DynamoResource | None,
    product_catalog_table: str | None,
    coupons_table: str | None,
) -> CatalogSource:
    resolved_backend = _resolve_catalog_backend(catalog_backend)
    if dynamo_resource is not None and resolved_backend != "dynamo":
        raise ValueError(
            "dynamo_resource requires the dynamo catalog backend "
            f"(resolved backend: {resolved_backend})"
        )
    resolved_product_catalog_table = _resolve_table_name(
        product_catalog_table, "DYNAMODB_PRODUCT_CATALOG_TABLE", "product-catalog"
    )
    resolved_coupons_table = _resolve_table_name(
        coupons_table, "DYNAMODB_COUPONS_TABLE", "coupons"
    )
    if resolved_backend != "dynamo":
        return _SIMDATA_SOURCE
    return DynamoCatalogSource(
        dynamo_resource, resolved_product_catalog_table, resolved_coupons_table
    )


def create_app(
    *,
    seller_address: str | None = None,
    facilitator: FacilitatorPort | None = None,
    replay_store: ReplayStore | None = None,
    facilitator_url: str | None = None,
    catalog_backend: str | None = None,
    dynamo_resource: DynamoResource | None = None,
    product_catalog_table: str | None = None,
    coupons_table: str | None = None,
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
    catalog_source = _build_catalog_source(
        catalog_backend, dynamo_resource, product_catalog_table, coupons_table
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

    @app.get("/catalog/products/search", tags=["free"])
    def search_catalog_products(
        name: str | None = None,
        brand: str | None = None,
        category: str | None = None,
    ) -> Any:
        name_absent = name is None or _normalize_search_text(name) == ""
        brand_absent = brand is None or _normalize_search_text(brand) == ""
        category_absent = category is None or _normalize_search_text(category) == ""
        if name_absent and brand_absent and category_absent:
            return _unprocessable("name, brand or category is required")
        records = catalog_source.search_products(name, brand, category)
        return {"products": [{"product_id": r["product_id"], "name": r["name"], "brand": r["brand"], "category": r.get("category"), "stores": sorted(r["prices_by_store"])} for r in records], "count": len(records)}

    @app.get("/catalog/products/{product_id}", tags=["free"])
    def get_catalog_product(product_id: str) -> Any:
        product = catalog_source.get_product(product_id)
        if product is None:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"detail": f"unknown product_id: {product_id}"},
            )
        return {
            "product_id": product_id,
            "name": product["name"],
            "brand": product["brand"],
            "prices_by_store": {
                store: float(price)
                for store, price in product["prices_by_store"].items()
            },
            "weight_kg": float(product["weight_kg"]),
            "category": product["category"],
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
                source=catalog_source,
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
            resource = _applicable_resource(body, source=catalog_source)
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
            resource = _shipping_resource(body, source=catalog_source)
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
