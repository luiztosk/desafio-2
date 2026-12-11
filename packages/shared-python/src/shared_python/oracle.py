"""Checkout oracle — single source of truth for final price computation.

Called by: the evaluator, the benchmark runner, and (optionally) the buyer API.
Same implementation everywhere.
"""

from .schemas import InvocationState, OrderCommit

# Simulated catalog (BRL). Keys match product_id used by commit_order.
CATALOG: dict[str, dict] = {
    "fone-xyz": {"name": "Fone XYZ", "price": 200.00, "weight_kg": 0.3, "category": "electronics"},
    "fone-abc": {"name": "Fone ABC", "price": 150.00, "weight_kg": 0.25, "category": "electronics"},
    "prod_1001el482": {
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "price": 4500.00,
        "weight_kg": 3.9,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1002el917": {
        "name": "Nintendo Switch 2 256GB",
        "brand": "Nintendo",
        "price": 4000.00,
        "weight_kg": 0.6,
        "category": "electronics",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_1003el263": {
        "name": "Samsung Galaxy A17 128GB",
        "brand": "Samsung",
        "price": 950.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1004el730": {
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "price": 3300.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["libre_store"],
    },
    "prod_1005el158": {
        "name": "JBL Tune 530BT Wireless Headphones",
        "brand": "JBL",
        "price": 190.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_1006el624": {
        "name": "Amazon Echo Dot (5th Generation)",
        "brand": "Amazon",
        "price": 390.00,
        "weight_kg": 0.3,
        "category": "electronics",
        "stores": ["china_store", "libre_store"],
    },
    "prod_1007el395": {
        "name": "Samsung 32-inch LED Smart TV",
        "brand": "Samsung",
        "price": 1000.00,
        "weight_kg": 3.8,
        "category": "electronics",
        "stores": ["mara_stores"],
    },
    "prod_2001hw847": {
        "name": "NVIDIA GeForce RTX 5060 Ti 16GB Graphics Card",
        "brand": "NVIDIA",
        "price": 6000.00,
        "weight_kg": 1.2,
        "category": "hardware",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_2002hw519": {
        "name": "AMD Ryzen 5 5500 Processor",
        "brand": "AMD",
        "price": 650.00,
        "weight_kg": 0.3,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_2003hw286": {
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "price": 1000.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2004hw661": {
        "name": "Kingston FURY Beast 16GB DDR5 Memory",
        "brand": "Kingston",
        "price": 450.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["china_store"],
    },
    "prod_2005hw904": {
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "price": 50.00,
        "weight_kg": 0.09,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_2006hw377": {
        "name": "Redragon Cobra Chroma RGB Gaming Mouse",
        "brand": "Redragon",
        "price": 90.00,
        "weight_kg": 0.12,
        "category": "hardware",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_2007hw728": {
        "name": "AOC AGON G50 24-inch Gaming Monitor",
        "brand": "AOC",
        "price": 650.00,
        "weight_kg": 3.5,
        "category": "hardware",
        "stores": ["mara_stores"],
    },
    "prod_2008hw143": {
        "name": "Havit Fuxi H3 Wireless Gaming Headset",
        "brand": "Havit",
        "price": 170.00,
        "weight_kg": 0.3,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3001fu562": {
        "name": "Secretlab TITAN Evo Gaming Chair",
        "brand": "Secretlab",
        "price": 3500.00,
        "weight_kg": 28.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3002fu918": {
        "name": "ThunderX3 TC5 Gaming Chair",
        "brand": "ThunderX3",
        "price": 1200.00,
        "weight_kg": 17.0,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_3003fu274": {
        "name": "DT3 Diana Gaming Chair",
        "brand": "DT3",
        "price": 900.00,
        "weight_kg": 15.0,
        "category": "furniture",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_3004fu689": {
        "name": "Herman Miller Aeron Office Chair",
        "brand": "Herman Miller",
        "price": 6000.00,
        "weight_kg": 18.0,
        "category": "furniture",
        "stores": ["libre_store"],
    },
    "prod_3005fu831": {
        "name": "Secretlab MAGNUS Pro Desk",
        "brand": "Secretlab",
        "price": 4000.00,
        "weight_kg": 35.0,
        "category": "furniture",
        "stores": ["mara_stores"],
    },
    "prod_3006fu257": {
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "price": 150.00,
        "weight_kg": 1.8,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4001so745": {
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "price": 450.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4002so386": {
        "name": "EA Sports FC 27 - PlayStation 5",
        "brand": "Electronic Arts",
        "price": 320.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4003so651": {
        "name": "Mario Kart World - Nintendo Switch 2",
        "brand": "Nintendo",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4004so924": {
        "name": "The Legend of Zelda: Ocarina of Time - Nintendo Switch 2",
        "brand": "Nintendo",
        "price": 440.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
    "prod_4005so418": {
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "price": 140.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4006so772": {
        "name": "God of War Hits - PlayStation 4",
        "brand": "PlayStation",
        "price": 60.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    },
    "prod_4007so239": {
        "name": "Ghost of Tsushima - PlayStation 4",
        "brand": "PlayStation",
        "price": 70.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
    },
    "prod_4008so586": {
        "name": "Microsoft 365 Family (1 Year)",
        "brand": "Microsoft",
        "price": 300.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["libre_store", "mara_stores"],
    },
    "prod_4009so913": {
        "name": "Xbox Game Pass Ultimate (1 Month)",
        "brand": "Xbox",
        "price": 60.00,
        "weight_kg": 0.01,
        "category": "software",
        "stores": ["china_store", "libre_store"],
    },
}

# Simulated coupon DB: code -> {store, discount_pct, first_purchase_only, min_total, category}
# ("category" is None for unrestricted coupons; entries without the key are
# treated the same by coupon_applies.)
COUPON_DB: dict[str, dict] = {
    "PRIMEIRA30": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": True,
        "min_total": 100.0,
        "category": None,
    },
    "DESCONTO20": {
        "store": "mara_stores",
        "discount_pct": 15.0,
        "first_purchase_only": False,
        "min_total": 200.0,
        "category": None,
    },
    "BLACK20": {
        "store": "china_store",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total": 300.0,
        "category": None,
    },
    "ELETRO10": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total": 100.0,
        "category": "electronics",
    },
}


def coupon_applies(code: str, store: str, product: dict, customer_profile: dict) -> bool:
    coupon = COUPON_DB.get(code)
    if coupon is None:
        return False
    if coupon["store"] != store:
        return False
    # Category restriction: None (or a missing key on legacy/test entries)
    # means unrestricted; otherwise the product category must match.
    coupon_category = coupon.get("category")
    if coupon_category is not None and product.get("category") != coupon_category:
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
