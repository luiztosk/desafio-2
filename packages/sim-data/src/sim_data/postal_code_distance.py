# Precomputed postal code -> distance (km) from store origin. Simulated; no live API.
POSTAL_CODE_DISTANCE_KM: dict[str, float] = {
    "01310-000": 5.0,
    "01001-000": 1.0,
    "20000-000": 430.0,
}

SHIPPING_COST_PER_KM: dict[str, float] = {
    "china_store": 0.03,
    "libre_store": 0.05,
    "mara_stores": 0.00,
}

SHIPPING_BASE: dict[str, float] = {
    "china_store": 5.00,
    "libre_store": 8.00,
    "mara_stores": 0.00,
}

MARA_STORES_FREE_SHIPPING_THRESHOLD = 150.0
