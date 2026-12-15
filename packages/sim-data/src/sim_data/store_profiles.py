STORE_PROFILES: dict[str, dict] = {
    "china_store": {
        "name": "ChinaStore",
        "shipping_profile": "slow_free",
        "coupons": "larger",
    },
    "libre_store": {
        "name": "TiendaLibre",
        "shipping_profile": "fast_paid",
        "coupons": "normal",
    },
    "mara_stores": {
        "name": "LojasMara",
        "shipping_profile": "paid_slow",
        "coupons": "larger",
    },
}

# express = 2.2x standard base (catalog-v2 repricing).
SHIPPING_TABLE: dict[str, dict[str, float]] = {
    "china_store": {"standard": 9.90, "express": 21.78},
    "libre_store": {"standard": 14.90, "express": 32.78},
    "mara_stores": {"standard": 0.00, "express": 0.00},
}
