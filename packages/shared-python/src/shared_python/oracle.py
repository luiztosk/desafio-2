"""Checkout oracle — single source of truth for final price computation.

Called by: the evaluator, the benchmark runner, and (optionally) the buyer API.
Same implementation everywhere.
"""

from .schemas import OrderCommit, InvocationState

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
    return True


def coupon_discount(code: str, subtotal: float) -> float:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return 0.0
    return round(subtotal * coupon["discount_pct"] / 100.0, 2)


def cart_weight(commit: OrderCommit) -> float:
    # Simplified: one item per commit; real impl sums cart lines.
    product = CATALOG.get(commit.product_id, {})
    return float(product.get("weight_kg", 0.3))


# Simulated shipping cost table per store (BRL).
# SHIPPING[store][method](postal_code=..., weight_kg=...) -> cost
SHIPPING_TABLE: dict[str, dict[str, float]] = {
    "china_store": {"standard": 5.00, "express": 12.00},
    "libre_store": {"standard": 8.00, "express": 15.00},
    "mara_stores": {"standard": 0.00, "express": 6.00},
}
PICKUP_COST = 0.0


def compute_final_price(commit: OrderCommit, inv: InvocationState) -> float:
    product = CATALOG.get(commit.product_id)
    if product is None:
        raise ValueError(f"Unknown product_id: {commit.product_id}")

    subtotal = float(product["price"])

    if commit.coupon_code and coupon_applies(
        commit.coupon_code, commit.store, product, inv.customer_profile
    ):
        subtotal -= coupon_discount(commit.coupon_code, subtotal)

    if inv.shipping_method == "pickup":
        shipping = PICKUP_COST
    else:
        shipping = SHIPPING_TABLE.get(commit.store, {}).get(inv.shipping_method or "standard", 0.0)

    return round(subtotal + shipping, 2)
