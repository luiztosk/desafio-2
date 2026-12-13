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

SHIPPING_TABLE: dict[str, dict[str, float]] = {
    "china_store": {"standard": 5.00, "express": 12.00},
    "libre_store": {"standard": 8.00, "express": 15.00},
    "mara_stores": {"standard": 0.00, "express": 6.00},
}
