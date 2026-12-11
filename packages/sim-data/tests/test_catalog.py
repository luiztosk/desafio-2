"""Unit tests for the sim-data catalog (Plan 17 Phase 4.2, section 6).

Pins the 32-product catalog: exact id set, id-pattern/category agreement,
field sets and types, category and per-store counts, store overlap classes,
the ACC-062 data leg, and one exact-dict spot pin per category.
"""

import re
from collections import Counter

from sim_data.catalog import CATALOG

CANONICAL_STORES = ["china_store", "libre_store", "mara_stores"]

LEGACY_IDS = {"fone-xyz", "fone-abc"}

EXPECTED_NEW_IDS = {
    # electronics (section 3.1)
    "prod_1001el482",
    "prod_1002el917",
    "prod_1003el263",
    "prod_1004el730",
    "prod_1005el158",
    "prod_1006el624",
    "prod_1007el395",
    # hardware (section 3.2)
    "prod_2001hw847",
    "prod_2002hw519",
    "prod_2003hw286",
    "prod_2004hw661",
    "prod_2005hw904",
    "prod_2006hw377",
    "prod_2007hw728",
    "prod_2008hw143",
    # furniture (section 3.3)
    "prod_3001fu562",
    "prod_3002fu918",
    "prod_3003fu274",
    "prod_3004fu689",
    "prod_3005fu831",
    "prod_3006fu257",
    # software (section 3.4)
    "prod_4001so745",
    "prod_4002so386",
    "prod_4003so651",
    "prod_4004so924",
    "prod_4005so418",
    "prod_4006so772",
    "prod_4007so239",
    "prod_4008so586",
    "prod_4009so913",
}

NEW_ID_PATTERN = re.compile(r"^prod_(1|2|3|4)[0-9]{3}(el|hw|fu|so)[0-9a-z]{3}$")

CATEGORY_BY_SERIES = {
    "1": ("electronics", "el"),
    "2": ("hardware", "hw"),
    "3": ("furniture", "fu"),
    "4": ("software", "so"),
}

EXPECTED_FIELD_SET = {"name", "brand", "price_brl", "weight_kg", "category", "stores"}

CATEGORIES = {"electronics", "hardware", "furniture", "software"}


def test_catalog_loads_with_exactly_32_entries():
    assert len(CATALOG) == 32


def test_new_id_set_exactly_matches_section_3():
    assert set(CATALOG) - LEGACY_IDS == EXPECTED_NEW_IDS


def test_legacy_ids_present_and_no_extra_ids():
    assert set(CATALOG) == EXPECTED_NEW_IDS | LEGACY_IDS


def test_legacy_entries_exact_unchanged_except_brand_and_stores():
    assert CATALOG["fone-xyz"] == {
        "name": "Fone XYZ",
        "brand": "XYZ",
        "price_brl": 200.00,
        "weight_kg": 0.3,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }
    assert CATALOG["fone-abc"] == {
        "name": "Fone ABC",
        "brand": "ABC",
        "price_brl": 150.00,
        "weight_kg": 0.25,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }


def test_new_ids_match_pattern_and_category_series_agrees():
    for product_id in EXPECTED_NEW_IDS:
        match = NEW_ID_PATTERN.match(product_id)
        assert match is not None, product_id
        assert len(product_id) == 14
        expected_category, expected_code = CATEGORY_BY_SERIES[match.group(1)]
        assert match.group(2) == expected_code, product_id
        assert CATALOG[product_id]["category"] == expected_category, product_id


def test_every_product_has_exact_field_set_and_types():
    for product_id, product in CATALOG.items():
        assert set(product) == EXPECTED_FIELD_SET, product_id
        assert type(product["name"]) is str, product_id
        assert product["name"] != ""
        assert type(product["brand"]) is str, product_id
        assert product["brand"] != ""
        assert type(product["price_brl"]) is float, product_id
        assert product["price_brl"] > 0, product_id
        assert round(product["price_brl"], 2) == product["price_brl"], product_id
        assert type(product["weight_kg"]) is float, product_id
        assert product["weight_kg"] > 0, product_id
        assert type(product["category"]) is str, product_id
        assert product["category"] in CATEGORIES, product_id
        assert type(product["stores"]) is list, product_id
        for store in product["stores"]:
            assert type(store) is str, product_id


def test_per_category_counts_including_legacy():
    counts = Counter(product["category"] for product in CATALOG.values())
    assert dict(counts) == {
        "electronics": 9,
        "hardware": 8,
        "furniture": 6,
        "software": 9,
    }


def test_stores_nonempty_subset_no_duplicates_canonical_order():
    for product_id, product in CATALOG.items():
        stores = product["stores"]
        assert len(stores) > 0, product_id
        assert len(stores) == len(set(stores)), product_id
        assert set(stores) <= set(CANONICAL_STORES), product_id
        assert stores == [s for s in CANONICAL_STORES if s in stores], product_id


def test_per_store_counts():
    counts = Counter(
        store for product in CATALOG.values() for store in product["stores"]
    )
    assert dict(counts) == {
        "china_store": 20,
        "libre_store": 24,
        "mara_stores": 24,
    }


def test_store_overlap_classes():
    overlap = Counter(len(product["stores"]) for product in CATALOG.values())
    assert overlap[3] == 12
    assert overlap[2] == 12
    assert overlap[1] == 8
    assert set(overlap) == {1, 2, 3}


def test_acc062_data_leg_prod_2005hw904():
    product = CATALOG["prod_2005hw904"]
    assert product["name"] == "Logitech M170 Wireless Mouse"
    assert product["brand"] == "Logitech"
    assert product["price_brl"] == 50.00
    assert "mara_stores" in product["stores"]


def test_spot_pin_electronics_exact_dict():
    assert CATALOG["prod_1004el730"] == {
        "name": "Apple iPhone 16e 128GB",
        "brand": "Apple",
        "price_brl": 3300.00,
        "weight_kg": 0.2,
        "category": "electronics",
        "stores": ["libre_store"],
    }


def test_spot_pin_hardware_exact_dict():
    assert CATALOG["prod_2003hw286"] == {
        "name": "Kingston NV3 1TB SSD",
        "brand": "Kingston",
        "price_brl": 1000.00,
        "weight_kg": 0.05,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }


def test_spot_pin_furniture_exact_dict():
    assert CATALOG["prod_3006fu257"] == {
        "name": "ELG F80N Monitor Arm",
        "brand": "ELG",
        "price_brl": 150.00,
        "weight_kg": 1.8,
        "category": "furniture",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }


def test_spot_pin_software_exact_dict():
    assert CATALOG["prod_4001so745"] == {
        "name": "Grand Theft Auto VI - PlayStation 5",
        "brand": "Rockstar Games",
        "price_brl": 450.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }
