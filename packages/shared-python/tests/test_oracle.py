"""Unit tests for the checkout oracle (Plan 16 Phase 4.1 slice).

Pins ACC-035..042 and the ACC-062 oracle leg with frozen expected prices.
These tests express observable behavior that would fail for plausible
wrong implementations (flat shipping, ignored coupon minimum, wrong
threshold basis, silent unknown handling).
"""

import pytest

from shared_python import oracle
from shared_python.oracle import (
    compute_final_price,
    coupon_applies,
    price_for_store,
    rank_offers,
)
from shared_python.schemas import InvocationState, OrderCommit


def make_commit(store="libre_store", product_id="fone-xyz", coupon_code=None):
    return OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code)


def make_inv(shipping_method="pickup", user_postal_code=None, customer_profile=None):
    return InvocationState(
        user_id="user-1",
        task_id="task-1",
        shipping_method=shipping_method,
        user_postal_code=user_postal_code,
        customer_profile=customer_profile or {},
    )


# --- ACC-041: distance-based shipping matrix (frozen expected prices) ---


@pytest.mark.parametrize(
    ("store", "method", "postal_code", "expected"),
    [
        ("china_store", "standard", "01310-000", 180.29),
        ("libre_store", "standard", "01310-000", 190.26),
        ("china_store", "standard", "01001-000", 180.17),
        ("libre_store", "standard", "01001-000", 190.06),
        ("china_store", "express", "01310-000", 180.29),
        ("libre_store", "express", "01310-000", 190.26),
        ("mara_stores", "standard", "01310-000", 216.53),
    ],
)
def test_acc041_distance_shipping_matrix(store, method, postal_code, expected):
    commit = make_commit(store=store)
    inv = make_inv(shipping_method=method, user_postal_code=postal_code)
    assert compute_final_price(commit, inv) == expected


@pytest.mark.parametrize(
    ("store", "expected"),
    [
        ("china_store", 193.04),  # 175.14 + 5.00 + 0.03 * 430.0
        ("libre_store", 211.51),  # 182.01 + 8.00 + 0.05 * 430.0
        ("mara_stores", 216.53),
    ],
)
def test_shipping_uses_long_distance_postal_code(store, expected):
    commit = make_commit(store=store)
    inv = make_inv(shipping_method="standard", user_postal_code="20000-000")
    assert compute_final_price(commit, inv) == expected


def test_shipping_method_none_treated_as_standard():
    commit = make_commit(store="china_store")
    inv = make_inv(shipping_method=None, user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 180.29


# --- ACC-035 / ACC-036: pickup and applying first-purchase coupon ---


def test_acc035_pickup_no_coupon_catalog_price():
    commit = make_commit(store="libre_store")
    assert compute_final_price(commit, make_inv()) == 182.01


def test_acc036_first_purchase_coupon_applies():
    commit = make_commit(store="libre_store", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    assert compute_final_price(commit, inv) == 163.81


def test_acc037_first_purchase_coupon_ignored_without_first_purchase():
    commit = make_commit(store="libre_store", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": []})
    assert compute_final_price(commit, inv) == 182.01


def test_acc038_coupon_ignored_at_wrong_store():
    commit = make_commit(store="mara_stores", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": ["mara_stores"]})
    assert compute_final_price(commit, inv) == 216.53


# --- ACC-039 / ACC-040: coupon minimum is pre-discount and inclusive ---


def test_acc039_coupon_ignored_below_min_total():
    commit = make_commit(store="mara_stores", product_id="fone-abc", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 125.04


def test_acc040_coupon_applies_at_min_total_boundary():
    # fone-xyz at mara is 216.53 (>= 200 minimum): 15% off -> 184.05.
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 184.05


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (99.99, False),
        (100.00, True),
        (100.01, True),
    ],
)
def test_coupon_applies_min_total_boundary_inclusive(price, expected):
    product = {"prices_by_store": {"libre_store": price}}
    profile = {"first_purchase": ["libre_store"]}
    assert coupon_applies("PRIMEIRA30", "libre_store", product, profile) is expected


def test_unknown_coupon_code_silently_ignored():
    commit = make_commit(store="libre_store", coupon_code="NO_SUCH_COUPON")
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    assert compute_final_price(commit, inv) == 182.01


# --- ACC-042 + Mara threshold: free at/above 150, flat 20.00 below (ACC-062 leg) ---


def test_acc042_mara_standard_free_at_threshold():
    # Plan 60 re-pick: fone-xyz at mara (216.53) is at/above the 150 threshold.
    commit = make_commit(store="mara_stores", product_id="fone-xyz")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 216.53


@pytest.mark.parametrize("method", ["standard", "express"])
@pytest.mark.parametrize(
    ("product_id", "expected"),
    [("fone-xyz", 216.53), ("prod_1001el482", 4037.71)],
)
def test_mara_free_shipping_at_or_above_threshold_both_methods(method, product_id, expected):
    commit = make_commit(store="mara_stores", product_id=product_id)
    inv = make_inv(shipping_method=method, user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == expected


@pytest.mark.parametrize("method", ["standard", "express"])
def test_acc062_mara_below_threshold_pays_flat_20(method, monkeypatch):
    monkeypatch.setitem(
        oracle.CATALOG,
        "mara-cheap",
        {"name": "Mara Cheap", "prices_by_store": {"mara_stores": 100.00}, "weight_kg": 0.1, "category": "electronics"},
    )
    commit = make_commit(store="mara_stores", product_id="mara-cheap")
    inv = make_inv(shipping_method=method, user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 120.00


def test_acc062_mara_just_below_threshold_pays_flat_20(monkeypatch):
    monkeypatch.setitem(
        oracle.CATALOG,
        "mara-149",
        {"name": "Mara 149", "prices_by_store": {"mara_stores": 149.99}, "weight_kg": 0.1, "category": "electronics"},
    )
    commit = make_commit(store="mara_stores", product_id="mara-149")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 169.99


def test_mara_threshold_evaluated_on_pre_coupon_subtotal(monkeypatch):
    # Per-store price 160.00, coupon 15% would drop it to 136.00 (< 150) if
    # evaluated post-discount. Frozen basis is pre-discount store price, so
    # shipping stays free.
    monkeypatch.setitem(
        oracle.CATALOG,
        "mara-160",
        {"name": "Mara 160", "prices_by_store": {"mara_stores": 160.00}, "weight_kg": 0.1, "category": "electronics"},
    )
    monkeypatch.setitem(
        oracle.COUPON_DB,
        "TEST15",
        {"store": "mara_stores", "discount_pct": 15.0, "first_purchase_only": False, "min_total": 100.0},
    )
    commit = make_commit(store="mara_stores", product_id="mara-160", coupon_code="TEST15")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 136.00


# --- Pickup ignores postal entirely; unknown store pickup raises (ACC-085) ---


def test_pickup_free_with_unknown_postal_code():
    commit = make_commit(store="libre_store")
    inv = make_inv(shipping_method="pickup", user_postal_code="99999-000")
    assert compute_final_price(commit, inv) == 182.01


def test_pickup_free_with_missing_postal_code():
    commit = make_commit(store="china_store")
    inv = make_inv(shipping_method="pickup", user_postal_code=None)
    assert compute_final_price(commit, inv) == 175.14


def test_unknown_store_pickup_raises_value_error():
    # ACC-085: a store with no per-store price never prices at another
    # store's price, not even for pickup.
    commit = make_commit(store="unknown_store")
    inv = make_inv(shipping_method="pickup", user_postal_code=None)
    with pytest.raises(ValueError):
        compute_final_price(commit, inv)


# --- ValueError paths ---


@pytest.mark.parametrize("method", ["standard", "express", None])
def test_unknown_postal_code_non_pickup_raises(method):
    commit = make_commit(store="china_store")
    inv = make_inv(shipping_method=method, user_postal_code="99999-000")
    with pytest.raises(ValueError):
        compute_final_price(commit, inv)


@pytest.mark.parametrize("postal_code", [None, "99999-000"])
@pytest.mark.parametrize("method", ["standard", "express"])
def test_missing_or_unknown_postal_raises_even_for_mara_above_threshold(method, postal_code):
    commit = make_commit(store="mara_stores")
    inv = make_inv(shipping_method=method, user_postal_code=postal_code)
    with pytest.raises(ValueError):
        compute_final_price(commit, inv)


def test_unknown_store_non_pickup_raises():
    commit = make_commit(store="unknown_store")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    with pytest.raises(ValueError):
        compute_final_price(commit, inv)


def test_unknown_product_raises():
    commit = make_commit(store="libre_store", product_id="no-such-product")
    with pytest.raises(ValueError):
        compute_final_price(commit, make_inv())


# --- Phase 4.2b oracle copy-sync: category coupons and new catalog products ---


def test_eletro10_applies_to_electronics_product():
    # ACC-043 positive leg: ELETRO10 (libre_store, 10%, electronics only) on
    # fone-xyz (electronics, libre price 182.01) pickup -> 163.81. ELETRO10 is
    # not first-purchase-only, so no customer profile is needed.
    commit = make_commit(store="libre_store", product_id="fone-xyz", coupon_code="ELETRO10")
    assert compute_final_price(commit, make_inv()) == 163.81
    assert coupon_applies("ELETRO10", "libre_store", oracle.CATALOG["fone-xyz"], {}) is True


def test_eletro10_ignored_for_hardware_product():
    # ACC-043 negative leg: same store and coupon, but prod_2003hw286 is
    # hardware (libre price 806.89 >= the 100.00 minimum), so no discount.
    commit = make_commit(store="libre_store", product_id="prod_2003hw286", coupon_code="ELETRO10")
    assert compute_final_price(commit, make_inv()) == 806.89
    assert (
        coupon_applies("ELETRO10", "libre_store", oracle.CATALOG["prod_2003hw286"], {})
        is False
    )


def test_black20_unrestricted_category_applies_to_hardware_product():
    # BLACK20 has category None (unrestricted): 20% off the china price
    # 1198.29 hardware product at pickup -> 958.63.
    commit = make_commit(store="china_store", product_id="prod_2003hw286", coupon_code="BLACK20")
    assert compute_final_price(commit, make_inv()) == 958.63
    assert (
        coupon_applies("BLACK20", "china_store", oracle.CATALOG["prod_2003hw286"], {})
        is True
    )


def test_acc062_prod_2005hw904_mara_standard_below_threshold():
    # ACC-062 unit leg: prod_2005hw904 at mara (42.79 < 150.00) with
    # standard shipping pays the flat 20.00 -> 62.79.
    commit = make_commit(store="mara_stores", product_id="prod_2005hw904")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 62.79


def test_new_product_spot_pins_faithful_copy():
    # Exact-dict pins: a value mutation in name/brand/prices_by_store/
    # weight/category for these products must fail loudly.
    assert oracle.CATALOG["prod_1001el482"] == {
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "prices_by_store": {"china_store": 4876.85, "libre_store": 4444.74, "mara_stores": 4037.71},
        "weight_kg": 3.9,
        "category": "electronics",
    }
    assert oracle.CATALOG["prod_2005hw904"] == {
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "prices_by_store": {"china_store": 57.44, "libre_store": 49.65, "mara_stores": 42.79},
        "weight_kg": 0.09,
        "category": "hardware",
    }
    assert oracle.CATALOG["prod_4005so418"] == {
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "prices_by_store": {"china_store": 135.90, "mara_stores": 115.69},
        "weight_kg": 0.1,
        "category": "software",
    }


def test_new_coupons_exact_entries_and_legacy_category_none():
    assert oracle.COUPON_DB["BLACK20"] == {
        "store": "china_store",
        "discount_pct": 20.0,
        "first_purchase_only": False,
        "min_total": 300.0,
        "category": None,
    }
    assert oracle.COUPON_DB["ELETRO10"] == {
        "store": "libre_store",
        "discount_pct": 10.0,
        "first_purchase_only": False,
        "min_total": 100.0,
        "category": "electronics",
    }
    # Frozen legacy coupons stay unrestricted under the new category rule.
    assert oracle.COUPON_DB["PRIMEIRA30"]["category"] is None
    assert oracle.COUPON_DB["DESCONTO20"]["category"] is None


def test_legacy_catalog_entries_unchanged():
    # Legacy fixtures keep no brand key (oracle copy); their per-store
    # prices are the Plan 60 derived literals pinned here.
    assert oracle.CATALOG["fone-xyz"] == {
        "name": "Fone XYZ",
        "prices_by_store": {"china_store": 175.14, "libre_store": 182.01, "mara_stores": 216.53},
        "weight_kg": 0.3,
        "category": "electronics",
    }
    assert oracle.CATALOG["fone-abc"] == {
        "name": "Fone ABC",
        "prices_by_store": {"china_store": 157.20, "libre_store": 175.70, "mara_stores": 125.04},
        "weight_kg": 0.25,
        "category": "electronics",
    }


def test_coupon_applies_unknown_code_with_electronics_product_returns_false():
    assert (
        coupon_applies("ELETRO99", "libre_store", oracle.CATALOG["fone-xyz"], {})
        is False
    )


# --- Scale-up (Plan 21 Slice B): per-row exact pins for new rows ---
# Every literal in every new oracle row (72 products + 6 coupons) is
# covered by an exact-dict equality assertion below, transcribed from
# Plan 21 section 3/4 (cross-checked against sim_data).

NEW_PRODUCTS: list[tuple[str, dict]] = [
    (
        "prod_1008el3x9",
        {
            "name": "Samsung Galaxy S25 256GB",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 3652.51, "libre_store": 3393.36, "mara_stores": 3329.85},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1009el8m2",
        {
            "name": "Xiaomi Redmi Note 14 128GB",
            "brand": "Xiaomi",
            "prices_by_store": {"china_store": 1274.43, "libre_store": 975.24},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1010el5q7",
        {
            "name": "Samsung Galaxy Fit3 Smartwatch",
            "brand": "Samsung",
            "prices_by_store": {"libre_store": 245.35},
            "weight_kg": 0.03,
            "category": "electronics",
        },
    ),
    (
        "prod_1011el9w4",
        {
            "name": "Apple iPhone 17 256GB",
            "brand": "Apple",
            "prices_by_store": {"china_store": 5716.31, "libre_store": 6177.15, "mara_stores": 5025.70},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1012el2n8",
        {
            "name": "Amazon Fire TV Stick HD",
            "brand": "Amazon",
            "prices_by_store": {"libre_store": 332.48, "mara_stores": 357.34},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1013el6r3",
        {
            "name": "JBL Flip 7 Portable Speaker",
            "brand": "JBL",
            "prices_by_store": {"mara_stores": 657.40},
            "weight_kg": 0.7,
            "category": "electronics",
        },
    ),
    (
        "prod_1014el8t5",
        {
            "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2642.03, "libre_store": 2857.49, "mara_stores": 2559.74},
            "weight_kg": 12.0,
            "category": "electronics",
        },
    ),
    (
        "prod_1015el4v9",
        {
            "name": "Samsung Galaxy A57 5G 128GB",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2483.20, "mara_stores": 1940.07},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1016el1z6",
        {
            "name": "Motorola Moto G35 5G 128GB",
            "brand": "Motorola",
            "prices_by_store": {"china_store": 1056.86},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1017el7b2",
        {
            "name": "Apple Watch Series 11 45mm",
            "brand": "Apple",
            "prices_by_store": {"china_store": 3181.97, "libre_store": 3548.77, "mara_stores": 2924.68},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1018el3d8",
        {
            "name": "Xiaomi Poco X7 256GB",
            "brand": "POCO",
            "prices_by_store": {"china_store": 1476.11, "libre_store": 1561.13},
            "weight_kg": 0.2,
            "category": "electronics",
        },
    ),
    (
        "prod_1019el9f5",
        {
            "name": "Sony WH-1000XM6 Wireless Headphones",
            "brand": "Sony",
            "prices_by_store": {"libre_store": 2426.75},
            "weight_kg": 0.3,
            "category": "electronics",
        },
    ),
    (
        "prod_1020el2h7",
        {
            "name": "LG 55-inch UHD 4K Smart TV",
            "brand": "LG",
            "prices_by_store": {"china_store": 3255.18, "libre_store": 3067.71, "mara_stores": 2425.99},
            "weight_kg": 14.0,
            "category": "electronics",
        },
    ),
    (
        "prod_1021el6j4",
        {
            "name": "Anker Soundcore P20i True Wireless Earbuds",
            "brand": "Anker",
            "prices_by_store": {"libre_store": 157.32, "mara_stores": 175.65},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1022el8s1",
        {
            "name": "Philips TAT1109 True Wireless Earbuds",
            "brand": "Philips",
            "prices_by_store": {"mara_stores": 97.72},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1023el4a9",
        {
            "name": "Amazon Echo Show 5 (3rd Generation)",
            "brand": "Amazon",
            "prices_by_store": {"china_store": 579.43, "libre_store": 748.37, "mara_stores": 549.80},
            "weight_kg": 0.4,
            "category": "electronics",
        },
    ),
    (
        "prod_1024el5c6",
        {
            "name": "Garmin Forerunner 255 Smartwatch",
            "brand": "Garmin",
            "prices_by_store": {"china_store": 1890.82, "mara_stores": 2523.86},
            "weight_kg": 0.05,
            "category": "electronics",
        },
    ),
    (
        "prod_1025el1e3",
        {
            "name": "Roku Streaming Stick HD 2025",
            "brand": "Roku",
            "prices_by_store": {"china_store": 225.55},
            "weight_kg": 0.03,
            "category": "electronics",
        },
    ),
    (
        "prod_2009hw6t8",
        {
            "name": "AMD Ryzen 7 5800X3D Processor",
            "brand": "AMD",
            "prices_by_store": {"china_store": 2595.04, "libre_store": 2127.13, "mara_stores": 2283.96},
            "weight_kg": 0.3,
            "category": "hardware",
        },
    ),
    (
        "prod_2010hw3n5",
        {
            "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
            "brand": "ASRock",
            "prices_by_store": {"china_store": 3334.13, "libre_store": 3543.87},
            "weight_kg": 0.8,
            "category": "hardware",
        },
    ),
    (
        "prod_2011hw9q2",
        {
            "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
            "brand": "NVIDIA",
            "prices_by_store": {"libre_store": 5149.25},
            "weight_kg": 1.1,
            "category": "hardware",
        },
    ),
    (
        "prod_2012hw4r7",
        {
            "name": "Kingston KC3000 2TB SSD",
            "brand": "Kingston",
            "prices_by_store": {"china_store": 1985.12, "libre_store": 1844.94, "mara_stores": 1488.11},
            "weight_kg": 0.06,
            "category": "hardware",
        },
    ),
    (
        "prod_2013hw8v3",
        {
            "name": "XPG Spectrix D35G 8GB DDR4 Memory",
            "brand": "XPG",
            "prices_by_store": {"libre_store": 261.96, "mara_stores": 201.76},
            "weight_kg": 0.05,
            "category": "hardware",
        },
    ),
    (
        "prod_2014hw2x6",
        {
            "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
            "brand": "Corsair",
            "prices_by_store": {"mara_stores": 1005.44},
            "weight_kg": 0.1,
            "category": "hardware",
        },
    ),
    (
        "prod_2015hw7z4",
        {
            "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
            "brand": "Logitech",
            "prices_by_store": {"china_store": 751.25, "libre_store": 926.23, "mara_stores": 913.43},
            "weight_kg": 0.06,
            "category": "hardware",
        },
    ),
    (
        "prod_2016hw5b1",
        {
            "name": "Razer DeathAdder V3 Wireless Mouse",
            "brand": "Razer",
            "prices_by_store": {"china_store": 673.67, "mara_stores": 743.39},
            "weight_kg": 0.07,
            "category": "hardware",
        },
    ),
    (
        "prod_2017hw1d9",
        {
            "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
            "brand": "Samsung",
            "prices_by_store": {"china_store": 2117.30},
            "weight_kg": 5.5,
            "category": "hardware",
        },
    ),
    (
        "prod_2018hw6f3",
        {
            "name": "LG UltraGear 27-inch QHD Gaming Monitor",
            "brand": "LG",
            "prices_by_store": {"china_store": 2378.94, "libre_store": 1965.56, "mara_stores": 2609.48},
            "weight_kg": 5.0,
            "category": "hardware",
        },
    ),
    (
        "prod_2019hw3h8",
        {
            "name": "HyperX Cloud III Wireless Headset",
            "brand": "HyperX",
            "prices_by_store": {"china_store": 769.11, "libre_store": 922.84},
            "weight_kg": 0.35,
            "category": "hardware",
        },
    ),
    (
        "prod_2020hw9j5",
        {
            "name": "ASUS TUF Gaming B650M-Plus Motherboard",
            "brand": "ASUS",
            "prices_by_store": {"libre_store": 1228.50},
            "weight_kg": 1.0,
            "category": "hardware",
        },
    ),
    (
        "prod_2021hw4k2",
        {
            "name": "Gigabyte P650G 650W Power Supply",
            "brand": "Gigabyte",
            "prices_by_store": {"china_store": 269.40, "libre_store": 355.81, "mara_stores": 365.29},
            "weight_kg": 1.4,
            "category": "hardware",
        },
    ),
    (
        "prod_2022hw8m7",
        {
            "name": "Corsair RM850e 850W Power Supply",
            "brand": "Corsair",
            "prices_by_store": {"libre_store": 661.86, "mara_stores": 689.24},
            "weight_kg": 1.6,
            "category": "hardware",
        },
    ),
    (
        "prod_2023hw2p4",
        {
            "name": "Western Digital Black SN7100 1TB SSD",
            "brand": "Western Digital",
            "prices_by_store": {"mara_stores": 819.21},
            "weight_kg": 0.05,
            "category": "hardware",
        },
    ),
    (
        "prod_2024hw5s9",
        {
            "name": "Logitech MX Master 3S Wireless Mouse",
            "brand": "Logitech",
            "prices_by_store": {"china_store": 719.73, "libre_store": 574.98, "mara_stores": 535.62},
            "weight_kg": 0.14,
            "category": "hardware",
        },
    ),
    (
        "prod_2025hw1t6",
        {
            "name": "Razer BlackWidow V4 Mechanical Keyboard",
            "brand": "Razer",
            "prices_by_store": {"china_store": 947.02, "mara_stores": 931.14},
            "weight_kg": 1.2,
            "category": "hardware",
        },
    ),
    (
        "prod_2026hw7w3",
        {
            "name": "Attack Shark X11 Wireless Gaming Mouse",
            "brand": "Attack Shark",
            "prices_by_store": {"china_store": 202.67},
            "weight_kg": 0.08,
            "category": "hardware",
        },
    ),
    (
        "prod_3007fu8x4",
        {
            "name": "DXRacer Formula Gaming Chair",
            "brand": "DXRacer",
            "prices_by_store": {"china_store": 1473.70, "libre_store": 1455.30, "mara_stores": 1390.35},
            "weight_kg": 17.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3008fu3n7",
        {
            "name": "AKRacing Core EX Gaming Chair",
            "brand": "AKRacing",
            "prices_by_store": {"china_store": 1289.76, "libre_store": 1843.50},
            "weight_kg": 20.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3009fu9q5",
        {
            "name": "Steelcase Series 1 Office Chair",
            "brand": "Steelcase",
            "prices_by_store": {"libre_store": 2692.50},
            "weight_kg": 15.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3010fu4r2",
        {
            "name": "Herman Miller Sayl Office Chair",
            "brand": "Herman Miller",
            "prices_by_store": {"china_store": 4377.30, "libre_store": 3660.40, "mara_stores": 4110.89},
            "weight_kg": 16.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3011fu8v6",
        {
            "name": "ThunderX3 XCore Gaming Chair",
            "brand": "ThunderX3",
            "prices_by_store": {"libre_store": 1063.64, "mara_stores": 1084.11},
            "weight_kg": 16.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3012fu2x9",
        {
            "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
            "brand": "Secretlab",
            "prices_by_store": {"mara_stores": 5813.54},
            "weight_kg": 45.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3013fu7z3",
        {
            "name": "DT3 Diana XL Gaming Chair",
            "brand": "DT3",
            "prices_by_store": {"china_store": 932.71, "libre_store": 1139.61, "mara_stores": 1046.18},
            "weight_kg": 17.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3014fu5b8",
        {
            "name": "Elements Astra Gaming Desk",
            "brand": "Elements",
            "prices_by_store": {"china_store": 1613.62, "mara_stores": 1634.08},
            "weight_kg": 28.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3015fu1d4",
        {
            "name": "Multilaser Monitor Arm",
            "brand": "Multilaser",
            "prices_by_store": {"china_store": 104.26},
            "weight_kg": 1.5,
            "category": "furniture",
        },
    ),
    (
        "prod_3016fu6f7",
        {
            "name": "Husky Gaming G500 Chair",
            "brand": "Husky",
            "prices_by_store": {"china_store": 952.89, "libre_store": 911.23, "mara_stores": 911.38},
            "weight_kg": 15.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3017fu3h2",
        {
            "name": "Secretlab Premium Footrest",
            "brand": "Secretlab",
            "prices_by_store": {"china_store": 568.37, "libre_store": 628.84},
            "weight_kg": 3.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3018fu9j6",
        {
            "name": "DT3 Evo Gaming Desk",
            "brand": "DT3",
            "prices_by_store": {"libre_store": 1548.00},
            "weight_kg": 25.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3019fu4k8",
        {
            "name": "Herman Miller Embody Office Chair",
            "brand": "Herman Miller",
            "prices_by_store": {"china_store": 7248.19, "libre_store": 7351.63, "mara_stores": 6563.07},
            "weight_kg": 22.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3020fu8m5",
        {
            "name": "Steelcase Leap Office Chair",
            "brand": "Steelcase",
            "prices_by_store": {"libre_store": 5885.25, "mara_stores": 5352.97},
            "weight_kg": 18.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3021fu2p1",
        {
            "name": "Mancer Phoenix Gaming Chair",
            "brand": "Mancer",
            "prices_by_store": {"mara_stores": 815.39},
            "weight_kg": 14.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3022fu5s7",
        {
            "name": "Elements Venus Gaming Chair",
            "brand": "Elements",
            "prices_by_store": {"china_store": 992.90, "libre_store": 685.24, "mara_stores": 1005.66},
            "weight_kg": 14.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3023fu1t3",
        {
            "name": "Multilaser Gaming Desk",
            "brand": "Multilaser",
            "prices_by_store": {"china_store": 1334.61, "mara_stores": 1326.02},
            "weight_kg": 25.0,
            "category": "furniture",
        },
    ),
    (
        "prod_3024fu7w9",
        {
            "name": "DXRacer King Series Gaming Chair",
            "brand": "DXRacer",
            "prices_by_store": {"china_store": 1864.28},
            "weight_kg": 24.0,
            "category": "furniture",
        },
    ),
    (
        "prod_4010so6x2",
        {
            "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
            "brand": "Bandai Namco",
            "prices_by_store": {"china_store": 400.05, "libre_store": 315.83, "mara_stores": 414.80},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4011so3n9",
        {
            "name": "Black Myth: Wukong - PlayStation 5",
            "brand": "Game Science",
            "prices_by_store": {"china_store": 446.60, "libre_store": 428.36},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4012so9q4",
        {
            "name": "Call of Duty: Black Ops 7 - PlayStation 5",
            "brand": "Activision",
            "prices_by_store": {"libre_store": 377.98},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4013so4r8",
        {
            "name": "Ghost of Yotei - PlayStation 5",
            "brand": "PlayStation",
            "prices_by_store": {"china_store": 502.51, "libre_store": 433.35, "mara_stores": 462.39},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4014so8v5",
        {
            "name": "Death Stranding 2: On the Beach - PlayStation 5",
            "brand": "PlayStation",
            "prices_by_store": {"libre_store": 410.13, "mara_stores": 412.32},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4015so2x7",
        {
            "name": "Super Mario Bros. Wonder - Nintendo Switch",
            "brand": "Nintendo",
            "prices_by_store": {"mara_stores": 300.81},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4016so7z1",
        {
            "name": "Donkey Kong Bananza - Nintendo Switch 2",
            "brand": "Nintendo",
            "prices_by_store": {"china_store": 390.31, "libre_store": 514.55, "mara_stores": 503.60},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4017so5b6",
        {
            "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
            "brand": "Nintendo",
            "prices_by_store": {"china_store": 369.70, "mara_stores": 340.09},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4018so1d3",
        {
            "name": "Forza Horizon 6 - Xbox Series X",
            "brand": "Xbox",
            "prices_by_store": {"china_store": 376.92},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
    (
        "prod_4019so6f9",
        {
            "name": "Microsoft Office Home & Student 2024",
            "brand": "Microsoft",
            "prices_by_store": {"china_store": 1070.99, "libre_store": 927.97, "mara_stores": 1019.26},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4020so3h5",
        {
            "name": "Windows 11 Pro (Digital License)",
            "brand": "Microsoft",
            "prices_by_store": {"china_store": 1419.59, "libre_store": 1053.06},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4021so9j2",
        {
            "name": "Xbox Game Pass Ultimate (3 Months)",
            "brand": "Xbox",
            "prices_by_store": {"libre_store": 141.76},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4022so4k7",
        {
            "name": "PlayStation Store Gift Card BRL 100",
            "brand": "PlayStation",
            "prices_by_store": {"china_store": 94.13, "libre_store": 112.10, "mara_stores": 114.60},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4023so8m4",
        {
            "name": "Nintendo eShop Gift Card BRL 100",
            "brand": "Nintendo",
            "prices_by_store": {"libre_store": 87.83, "mara_stores": 102.48},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4024so2p8",
        {
            "name": "Adobe Creative Cloud (1 Year)",
            "brand": "Adobe",
            "prices_by_store": {"mara_stores": 1431.35},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4025so5s3",
        {
            "name": "Spotify Premium (12 Months)",
            "brand": "Spotify",
            "prices_by_store": {"china_store": 234.77, "libre_store": 280.90, "mara_stores": 291.93},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4026so1t7",
        {
            "name": "Kaspersky Premium Antivirus (1 Year)",
            "brand": "Kaspersky",
            "prices_by_store": {"china_store": 182.51, "mara_stores": 161.54},
            "weight_kg": 0.01,
            "category": "software",
        },
    ),
    (
        "prod_4027so7w5",
        {
            "name": "EA Sports FC 27 - Nintendo Switch 2",
            "brand": "Electronic Arts",
            "prices_by_store": {"china_store": 287.03},
            "weight_kg": 0.1,
            "category": "software",
        },
    ),
]

NEW_COUPONS: list[tuple[str, dict]] = [
    (
        "GAMER10",
        {
            "store": "libre_store",
            "discount_pct": 10.0,
            "first_purchase_only": False,
            "min_total": 1500.0,
            "category": "hardware",
        },
    ),
    (
        "SOFT10",
        {
            "store": "libre_store",
            "discount_pct": 10.0,
            "first_purchase_only": False,
            "min_total": 200.0,
            "category": "software",
        },
    ),
    (
        "CASA20",
        {
            "store": "mara_stores",
            "discount_pct": 20.0,
            "first_purchase_only": False,
            "min_total": 500.0,
            "category": "furniture",
        },
    ),
    (
        "JOGO20",
        {
            "store": "mara_stores",
            "discount_pct": 20.0,
            "first_purchase_only": False,
            "min_total": 300.0,
            "category": "software",
        },
    ),
    (
        "TECH25",
        {
            "store": "china_store",
            "discount_pct": 25.0,
            "first_purchase_only": False,
            "min_total": 500.0,
            "category": "electronics",
        },
    ),
    (
        "SETUP25",
        {
            "store": "china_store",
            "discount_pct": 25.0,
            "first_purchase_only": False,
            "min_total": 800.0,
            "category": "hardware",
        },
    ),
]


@pytest.mark.parametrize(("product_id", "expected"), NEW_PRODUCTS)
def test_scaleup_new_product_exact_dict(product_id, expected):
    assert oracle.CATALOG[product_id] == expected


@pytest.mark.parametrize(("code", "expected"), NEW_COUPONS)
def test_scaleup_new_coupon_exact_dict(code, expected):
    assert oracle.COUPON_DB[code] == expected


# --- Plan 60 per-store pricing: coverage, derivation, lookup, ranking ---


def test_oracle_prices_by_store_coverage_counts():
    assert len(oracle.CATALOG) == 104
    total = sum(len(p["prices_by_store"]) for p in oracle.CATALOG.values())
    assert total == 212
    counts = {
        store: sum(
            1 for p in oracle.CATALOG.values() if store in p["prices_by_store"]
        )
        for store in ("china_store", "libre_store", "mara_stores")
    }
    assert counts == {"china_store": 68, "libre_store": 72, "mara_stores": 72}


def test_inline_derivation_vector_matches_fone_xyz_literals():
    # Independent in-test reproduction of Plan 60 section 2.3 (no sim_data
    # import): anchors are the pre-change globals stated here.
    import hashlib
    from decimal import ROUND_HALF_UP, Decimal, localcontext

    def inline_price(store, product_id, anchor):
        material = f"{store}:{product_id}".encode()
        u64 = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
        with localcontext() as ctx:
            ctx.prec = 50
            multiplier = Decimal("0.8") + Decimal("0.4") * (
                Decimal(u64) / Decimal(2**64)
            )
            return float(
                (Decimal(str(anchor)) * multiplier).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            )

    for store, expected in (
        ("china_store", 175.14),
        ("libre_store", 182.01),
        ("mara_stores", 216.53),
    ):
        assert inline_price(store, "fone-xyz", 200.00) == expected
        assert oracle.CATALOG["fone-xyz"]["prices_by_store"][store] == expected
    assert inline_price("libre_store", "prod_2003hw286", 1000.00) == 806.89
    assert inline_price("mara_stores", "prod_2005hw904", 50.00) == 42.79


def test_price_for_store_known_store():
    assert price_for_store("fone-xyz", "mara_stores") == 216.53
    assert price_for_store("fone-xyz", "china_store") == 175.14


def test_price_for_store_unknown_product_raises():
    with pytest.raises(ValueError):
        price_for_store("no-such-product", "libre_store")


def test_price_for_store_unknown_store_raises():
    with pytest.raises(ValueError):
        price_for_store("prod_1004el730", "china_store")
    with pytest.raises(ValueError):
        price_for_store("fone-xyz", "unknown_store")


def test_compute_final_price_known_product_unknown_store_pickup_raises():
    commit = make_commit(store="china_store", product_id="prod_1004el730")
    with pytest.raises(ValueError):
        compute_final_price(commit, make_inv())


def test_rank_offers_pickup_price_winner():
    offers = rank_offers("fone-xyz", make_inv())
    assert [o["store"] for o in offers] == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]
    assert offers[0]["total"] == 175.14
    assert offers[1]["total"] == 182.01
    assert offers[2]["total"] == 216.53
    assert all(o["tied"] is False for o in offers)


def test_rank_offers_price_beats_shipping():
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    offers = rank_offers("fone-xyz", inv)
    assert offers[0]["store"] == "china_store"
    assert offers[0]["total"] == 180.29
    mara = next(o for o in offers if o["store"] == "mara_stores")
    assert mara["shipping"] == 0.0
    assert mara["total"] == 216.53


def test_rank_offers_coupon_flips_winner():
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers("fone-xyz", inv, {"libre_store": "PRIMEIRA30"})
    assert offers[0]["store"] == "libre_store"
    assert offers[0]["coupon_code"] == "PRIMEIRA30"
    assert offers[0]["discount"] == 18.20
    assert offers[0]["total"] == 163.81
    china = next(o for o in offers if o["store"] == "china_store")
    assert china["total"] == 175.14
    assert china["coupon_code"] is None


def test_rank_offers_tie_both_flagged_canonical_order_none_dropped(monkeypatch):
    monkeypatch.setitem(
        oracle.CATALOG,
        "tie-fixture",
        {
            "name": "Tie Fixture",
            "prices_by_store": {"china_store": 100.00, "libre_store": 100.00},
            "weight_kg": 0.1,
            "category": "electronics",
        },
    )
    offers = rank_offers("tie-fixture", make_inv())
    assert len(offers) == 2
    assert [o["store"] for o in offers] == ["china_store", "libre_store"]
    assert all(o["tied"] is True for o in offers)
    assert all(o["total"] == 100.00 for o in offers)


def test_rank_offers_shipping_tiebreak_lower_shipping_first(monkeypatch):
    # Equal totals (108.00): china shipping 5.15 < libre 8.25, so china
    # first even though totals tie; shipping differs so neither is tied.
    monkeypatch.setitem(
        oracle.CATALOG,
        "ship-tie-fixture",
        {
            "name": "Ship Tie Fixture",
            "prices_by_store": {"china_store": 102.85, "libre_store": 99.75},
            "weight_kg": 0.1,
            "category": "electronics",
        },
    )
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    offers = rank_offers("ship-tie-fixture", inv)
    assert [o["total"] for o in offers] == [108.00, 108.00]
    assert [o["store"] for o in offers] == ["china_store", "libre_store"]
    assert all(o["tied"] is False for o in offers)


def test_rank_offers_discount_tiebreak_higher_discount_first(monkeypatch):
    # Equal totals (100.00) and shipping (pickup 0): libre discount 11.11
    # beats china discount 0.00, so libre first and neither tied.
    monkeypatch.setitem(
        oracle.CATALOG,
        "disc-tie-fixture",
        {
            "name": "Disc Tie Fixture",
            "prices_by_store": {"china_store": 100.00, "libre_store": 111.11},
            "weight_kg": 0.1,
            "category": "electronics",
        },
    )
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers("disc-tie-fixture", inv, {"libre_store": "PRIMEIRA30"})
    assert [o["total"] for o in offers] == [100.00, 100.00]
    assert [o["store"] for o in offers] == ["libre_store", "china_store"]
    assert offers[0]["discount"] == 11.11
    assert all(o["tied"] is False for o in offers)


def test_rank_offers_unknown_product_raises():
    with pytest.raises(ValueError):
        rank_offers("no-such-product", make_inv())
