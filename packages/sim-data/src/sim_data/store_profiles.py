STORE_PROFILES: dict[str, dict] = {
    "china_store": {
        "name": "ChinaStore",
        "shipping_profile": "lento_gratis",
        "price_tier": "baixo_mais_icms",
        "coupons": "maiores",
    },
    "tienda_libre": {
        "name": "TiendaLibre",
        "shipping_profile": "rapido_pago",
        "price_tier": "mais_alto",
        "coupons": "normais",
    },
    "lojas_mara": {
        "name": "LojasMara",
        "shipping_profile": "pago_lento",
        "price_tier": "alto",
        "coupons": "maiores",
    },
}

SHIPPING_TABLE: dict[str, dict[str, float]] = {
    "china_store": {"standard": 5.00, "express": 12.00},
    "tienda_libre": {"standard": 8.00, "express": 15.00},
    "lojas_mara": {"standard": 0.00, "express": 6.00},
}
