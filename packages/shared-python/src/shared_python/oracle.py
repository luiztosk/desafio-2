"""Checkout oracle — single source of truth for final price computation.

Called by: the evaluator, the benchmark runner, and (optionally) the buyer API.
Same implementation everywhere.
"""

from .schemas import InvocationState, OrderCommit

# Simulated catalog (BRL). Keys match product_id used by commit_order.
CATALOG: dict[str, dict] = {
    "fone-xyz": {"name": "Fone XYZ", "price": 200.00, "weight_kg": 0.3, "category": "electronics"},
    "fone-abc": {"name": "Fone ABC", "price": 150.00, "weight_kg": 0.25, "category": "electronics"},
}

# Simulated coupon DB: code -> {store, discount_pct, first_purchase_only, min_total}
COUPON_DB: dict[str, dict] = {
    "PRIMEIRA30": {"store": "libre_store", "discount_pct": 10.0, "first_purchase_only": True, "min_total": 100.0},
    "DESCONTO20": {"store": "mara_stores", "discount_pct": 15.0, "first_purchase_only": False, "min_total": 200.0},
}


def coupon_applies(code: str, store: str, product: dict, customer_profile: dict) -> bool:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return False
    if coupon["store"] != store:
        return False
    if coupon["first_purchase_only"]:
        first = customer_profile.get("first_purchase", [])
        if store not in first:
            return False
    return float(product["price"]) >= float(coupon["min_total"])


def coupon_discount(code: str, subtotal: float) -> float:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return 0.0
    return round(subtotal * coupon["discount_pct"] / 100.0, 2)


def cart_weight(commit: OrderCommit) -> float:
    # Simplified: one item per commit; real impl sums cart lines.
    product = CATALOG.get(commit.product_id, {})
    return float(product.get("weight_kg", 0.3))


# Shipping formula (frozen F2): base + per_km * distance(postal_code),
# method- and weight-independent. Literal copies of the values authored in
# packages/sim-data/src/sim_data/postal_code_distance.py (SHIPPING_BASE,
# SHIPPING_COST_PER_KM, POSTAL_CODE_DISTANCE_KM,
# MARA_STORES_FREE_SHIPPING_THRESHOLD) — copied by value at authoring time;
# shared_python must not import sim_data (import-linter contracts), so this
# table intentionally stays a plain literal.
SHIPPING_BASE: dict[str, float] = {
    "china_store": 5.00,
    "libre_store": 8.00,
    "mara_stores": 0.00,
}
SHIPPING_COST_PER_KM: dict[str, float] = {
    "china_store": 0.03,
    "libre_store": 0.05,
    "mara_stores": 0.00,
}
POSTAL_CODE_DISTANCE_KM: dict[str, float] = {
    "01310-000": 5.0,
    "01001-000": 1.0,
    "20000-000": 430.0,
}
MARA_STORES_FREE_SHIPPING_THRESHOLD = 150.00
MARA_BELOW_THRESHOLD_SHIPPING = 20.00
MARA_STORES = "mara_stores"
PICKUP_COST = 0.0


def _non_pickup_shipping(commit: OrderCommit, inv: InvocationState, catalog_subtotal: float) -> float:
    postal_code = inv.user_postal_code
    if postal_code not in POSTAL_CODE_DISTANCE_KM:
        raise ValueError(f"Unknown postal_code: {postal_code}")
    if commit.store == MARA_STORES:
        if catalog_subtotal >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.0
        return MARA_BELOW_THRESHOLD_SHIPPING
    if commit.store not in SHIPPING_BASE:
        raise ValueError(f"Unknown store: {commit.store}")
    return SHIPPING_BASE[commit.store] + SHIPPING_COST_PER_KM[commit.store] * POSTAL_CODE_DISTANCE_KM[postal_code]


def compute_final_price(commit: OrderCommit, inv: InvocationState) -> float:
    product = CATALOG.get(commit.product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {commit.product_id}")

    catalog_subtotal = float(product["price"])
    subtotal = catalog_subtotal

    if commit.coupon_code and coupon_applies(
        commit.coupon_code, commit.store, product, inv.customer_profile
    ):
        subtotal -= coupon_discount(commit.coupon_code, subtotal)

    if inv.shipping_method == "pickup":
        shipping = PICKUP_COST
    else:
        shipping = _non_pickup_shipping(commit, inv, catalog_subtotal)

    return round(subtotal + shipping, 2)
