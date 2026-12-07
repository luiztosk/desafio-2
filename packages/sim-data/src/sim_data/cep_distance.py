# Precomputed CEP → distance (km) from store origin. Simulated; no live API.
CEP_DISTANCE_KM: dict[str, float] = {
    "01310-000": 5.0,
    "01001-000": 1.0,
    "20000-000": 430.0,
}

SHIPPING_COST_PER_KM: dict[str, float] = {
    "china_store": 0.03,
    "tienda_libre": 0.05,
    "lojas_mara": 0.00,
}

SHIPPING_BASE: dict[str, float] = {
    "china_store": 5.00,
    "tienda_libre": 8.00,
    "lojas_mara": 0.00,
}

LOJAS_MARA_FREE_THR = 150.0
