COUPON_DB: dict[str, dict] = {
    "PRIMEIRA30": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": True,
        "min_total_brl": 100.0,
        "category": None,
    },
    "DESCONTO20": {
        "store": "mara_stores",
        "discount_pct": 15.0,
        "first_purchase_only": False,
        "min_total_brl": 200.0,
        "category": None,
    },
    "BLACK20": {
        "store": "china_store",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total_brl": 300.0,
        "category": None,
    },
    "ELETRO10": {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total_brl": 100.0,
        "category": "electronics",
    },
}
