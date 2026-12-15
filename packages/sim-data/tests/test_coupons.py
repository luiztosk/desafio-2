"""Unit tests for the sim-data coupon DB (Plan 17 Phase 4.2, sections 4 and 6).

Pins the exact coupon code set, the frozen legacy entries (now carrying a
``category`` key), the BLACK20/ELETRO10 fixture pins, and the ACC-043 data
leg (ELETRO10 plus the electronics/hardware products it discriminates).
"""

from collections import Counter

from sim_data.catalog import CATALOG
from sim_data.coupons import COUPON_DB

CANONICAL_STORES = {"china_store", "libre_store", "mara_stores"}

CATEGORIES = {
    "electronics",
    "hardware",
    "furniture",
    "software",
    "phones",
    "audio",
    "smart_home",
}

EXPECTED_FIELD_SET = {
    "store",
    "discount_pct",
    "first_purchase_only",
    "min_total_brl",
    "category",
}


def test_exact_coupon_code_set():
    assert set(COUPON_DB) == {
        "PRIMEIRA30",
        "DESCONTO20",
        "BLACK20",
        "ELETRO10",
        "GAMER10",
        "SOFT10",
        "CASA20",
        "JOGO20",
        "TECH25",
        "SETUP25",
        "CELULAR35",
        "AUDIO40",
        "SMART5",
    }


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
    assert "libre_store" in positive["prices_by_store"]
    assert "libre_store" in negative["prices_by_store"]
    assert positive["prices_by_store"]["libre_store"] >= eletro10["min_total_brl"]
    assert negative["prices_by_store"]["libre_store"] >= eletro10["min_total_brl"]
    assert positive["prices_by_store"]["libre_store"] == 182.01
    assert negative["prices_by_store"]["libre_store"] == 806.89


def test_per_store_coupon_counts():
    counts = Counter(coupon["store"] for coupon in COUPON_DB.values())
    assert dict(counts) == {"libre_store": 5, "mara_stores": 4, "china_store": 4}


def test_scaleup_coupon_pins_exact():
    assert COUPON_DB["GAMER10"] == {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total_brl": 1500.0,
        "category": "hardware",
    }
    assert COUPON_DB["SOFT10"] == {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total_brl": 200.0,
        "category": "software",
    }
    assert COUPON_DB["CASA20"] == {
        "store": "mara_stores",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total_brl": 500.0,
        "category": "furniture",
    }
    assert COUPON_DB["JOGO20"] == {
        "store": "mara_stores",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total_brl": 300.0,
        "category": "software",
    }
    assert COUPON_DB["TECH25"] == {
        "store": "china_store",
        "discount_pct": 25.0,
        "first_purchase_only": False,
        "min_total_brl": 500.0,
        "category": "electronics",
    }
    assert COUPON_DB["SETUP25"] == {
        "store": "china_store",
        "discount_pct": 25.0,
        "first_purchase_only": False,
        "min_total_brl": 800.0,
        "category": "hardware",
    }


def test_catalog_v2_coupon_pins_exact():
    assert COUPON_DB["CELULAR35"] == {
        "store": "libre_store",
        "discount_pct": 35.0,
        "first_purchase_only": False,
        "min_total_brl": 500.0,
        "category": "phones",
    }
    assert COUPON_DB["AUDIO40"] == {
        "store": "china_store",
        "discount_pct": 40.0,
        "first_purchase_only": False,
        "min_total_brl": 150.0,
        "category": "audio",
    }
    assert COUPON_DB["SMART5"] == {
        "store": "mara_stores",
        "discount_pct": 5.0,
        "first_purchase_only": True,
        "min_total_brl": 100.0,
        "category": "smart_home",
    }
    assert list(COUPON_DB)[-3:] == ["CELULAR35", "AUDIO40", "SMART5"]
