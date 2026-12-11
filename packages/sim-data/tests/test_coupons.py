"""Unit tests for the sim-data coupon DB (Plan 17 Phase 4.2, sections 4 and 6).

Pins the exact coupon code set, the frozen legacy entries (now carrying a
``category`` key), the BLACK20/ELETRO10 fixture pins, and the ACC-043 data
leg (ELETRO10 plus the electronics/hardware products it discriminates).
"""

from sim_data.catalog import CATALOG
from sim_data.coupons import COUPON_DB

CANONICAL_STORES = {"china_store", "libre_store", "mara_stores"}

CATEGORIES = {"electronics", "hardware", "furniture", "software"}

EXPECTED_FIELD_SET = {
    "store",
    "discount_pct",
    "first_purchase_only",
    "min_total_brl",
    "category",
}


def test_exact_coupon_code_set():
    assert set(COUPON_DB) == {"PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10"}


def test_legacy_coupons_exact_with_category_none():
    assert COUPON_DB["PRIMEIRA30"] == {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": True,
        "min_total_brl": 100.0,
        "category": None,
    }
    assert COUPON_DB["DESCONTO20"] == {
        "store": "mara_stores",
        "discount_pct": 15.0,
        "first_purchase_only": False,
        "min_total_brl": 200.0,
        "category": None,
    }
    assert COUPON_DB["PRIMEIRA30"]["category"] is None
    assert COUPON_DB["DESCONTO20"]["category"] is None


def test_every_coupon_exact_field_set_and_types():
    for code, coupon in COUPON_DB.items():
        assert set(coupon) == EXPECTED_FIELD_SET, code
        assert type(coupon["store"]) is str, code
        assert coupon["store"] in CANONICAL_STORES, code
        assert type(coupon["discount_pct"]) is float, code
        assert 0 < coupon["discount_pct"] < 100, code
        assert type(coupon["first_purchase_only"]) is bool, code
        assert type(coupon["min_total_brl"]) is float, code
        assert coupon["min_total_brl"] >= 0, code
        assert coupon["category"] is None or coupon["category"] in CATEGORIES, code


def test_each_store_has_at_least_one_unrestricted_coupon():
    for store in CANONICAL_STORES:
        unrestricted = [
            coupon
            for coupon in COUPON_DB.values()
            if coupon["store"] == store and coupon["category"] is None
        ]
        assert len(unrestricted) >= 1, store


def test_black20_fixture_pin_exact():
    assert COUPON_DB["BLACK20"] == {
        "store": "china_store",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total_brl": 300.0,
        "category": None,
    }


def test_eletro10_fixture_pin_exact_acc043_data_leg():
    assert COUPON_DB["ELETRO10"] == {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total_brl": 100.0,
        "category": "electronics",
    }


def test_acc043_data_leg_products_exist_with_category_relationship():
    eletro10 = COUPON_DB["ELETRO10"]
    positive = CATALOG["fone-xyz"]
    negative = CATALOG["prod_2003hw286"]
    assert positive["category"] == eletro10["category"] == "electronics"
    assert negative["category"] == "hardware"
    assert negative["category"] != eletro10["category"]
    assert "libre_store" in positive["stores"]
    assert "libre_store" in negative["stores"]
    assert positive["price_brl"] >= eletro10["min_total_brl"]
    assert negative["price_brl"] >= eletro10["min_total_brl"]
    assert positive["price_brl"] == 200.00
    assert negative["price_brl"] == 1000.00
