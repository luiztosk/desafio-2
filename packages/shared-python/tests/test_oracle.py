"""Unit tests for the checkout oracle (Plan 16 Phase 4.1 slice).

Pins ACC-035..042 and the ACC-062 oracle leg with frozen expected prices.
These tests express observable behavior that would fail for plausible
wrong implementations (flat shipping, ignored coupon minimum, wrong
threshold basis, silent unknown handling).
"""

import pytest

from shared_python import oracle
from shared_python.oracle import compute_final_price, coupon_applies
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
        ("china_store", "standard", "01310-000", 205.15),
        ("libre_store", "standard", "01310-000", 208.25),
        ("china_store", "standard", "01001-000", 205.03),
        ("libre_store", "standard", "01001-000", 208.05),
        ("china_store", "express", "01310-000", 205.15),
        ("libre_store", "express", "01310-000", 208.25),
        ("mara_stores", "standard", "01310-000", 200.00),
    ],
)
def test_acc041_distance_shipping_matrix(store, method, postal_code, expected):
    commit = make_commit(store=store)
    inv = make_inv(shipping_method=method, user_postal_code=postal_code)
    assert compute_final_price(commit, inv) == expected


@pytest.mark.parametrize(
    ("store", "expected"),
    [
        ("china_store", 217.90),  # 200 + 5.00 + 0.03 * 430.0
        ("libre_store", 229.50),  # 200 + 8.00 + 0.05 * 430.0
        ("mara_stores", 200.00),
    ],
)
def test_shipping_uses_long_distance_postal_code(store, expected):
    commit = make_commit(store=store)
    inv = make_inv(shipping_method="standard", user_postal_code="20000-000")
    assert compute_final_price(commit, inv) == expected


def test_shipping_method_none_treated_as_standard():
    commit = make_commit(store="china_store")
    inv = make_inv(shipping_method=None, user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 205.15


# --- ACC-035 / ACC-036: pickup and applying first-purchase coupon ---


def test_acc035_pickup_no_coupon_catalog_price():
    commit = make_commit(store="libre_store")
    assert compute_final_price(commit, make_inv()) == 200.00


def test_acc036_first_purchase_coupon_applies():
    commit = make_commit(store="libre_store", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    assert compute_final_price(commit, inv) == 180.00


def test_acc037_first_purchase_coupon_ignored_without_first_purchase():
    commit = make_commit(store="libre_store", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": []})
    assert compute_final_price(commit, inv) == 200.00


def test_acc038_coupon_ignored_at_wrong_store():
    commit = make_commit(store="mara_stores", coupon_code="PRIMEIRA30")
    inv = make_inv(customer_profile={"first_purchase": ["mara_stores"]})
    assert compute_final_price(commit, inv) == 200.00


# --- ACC-039 / ACC-040: coupon minimum is pre-discount and inclusive ---


def test_acc039_coupon_ignored_below_min_total():
    commit = make_commit(store="mara_stores", product_id="fone-abc", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 150.00


def test_acc040_coupon_applies_at_min_total_boundary():
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 170.00


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (99.99, False),
        (100.00, True),
        (100.01, True),
    ],
)
def test_coupon_applies_min_total_boundary_inclusive(price, expected):
    product = {"price": price}
    profile = {"first_purchase": ["libre_store"]}
    assert coupon_applies("PRIMEIRA30", "libre_store", product, profile) is expected


def test_unknown_coupon_code_silently_ignored():
    commit = make_commit(store="libre_store", coupon_code="NO_SUCH_COUPON")
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    assert compute_final_price(commit, inv) == 200.00


# --- ACC-042 + Mara threshold: free at/above 150, flat 20.00 below (ACC-062 leg) ---


def test_acc042_mara_standard_free_at_threshold():
    commit = make_commit(store="mara_stores", product_id="fone-abc")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 150.00


@pytest.mark.parametrize("method", ["standard", "express"])
@pytest.mark.parametrize(
    ("product_id", "expected"),
    [("fone-xyz", 200.00), ("fone-abc", 150.00)],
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
        {"name": "Mara Cheap", "price": 100.00, "weight_kg": 0.1, "category": "electronics"},
    )
    commit = make_commit(store="mara_stores", product_id="mara-cheap")
    inv = make_inv(shipping_method=method, user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 120.00


def test_acc062_mara_just_below_threshold_pays_flat_20(monkeypatch):
    monkeypatch.setitem(
        oracle.CATALOG,
        "mara-149",
        {"name": "Mara 149", "price": 149.99, "weight_kg": 0.1, "category": "electronics"},
    )
    commit = make_commit(store="mara_stores", product_id="mara-149")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 169.99


def test_mara_threshold_evaluated_on_pre_coupon_subtotal(monkeypatch):
    # Catalog 160.00, coupon 15% would drop it to 136.00 (< 150) if evaluated
    # post-discount. Frozen basis is the pre-coupon catalog subtotal, so
    # shipping stays free.
    monkeypatch.setitem(
        oracle.CATALOG,
        "mara-160",
        {"name": "Mara 160", "price": 160.00, "weight_kg": 0.1, "category": "electronics"},
    )
    monkeypatch.setitem(
        oracle.COUPON_DB,
        "TEST15",
        {"store": "mara_stores", "discount_pct": 15.0, "first_purchase_only": False, "min_total": 100.0},
    )
    commit = make_commit(store="mara_stores", product_id="mara-160", coupon_code="TEST15")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 136.00


# --- Pickup ignores postal entirely; unknown store pickup keeps catalog price ---


def test_pickup_free_with_unknown_postal_code():
    commit = make_commit(store="libre_store")
    inv = make_inv(shipping_method="pickup", user_postal_code="99999-000")
    assert compute_final_price(commit, inv) == 200.00


def test_pickup_free_with_missing_postal_code():
    commit = make_commit(store="china_store")
    inv = make_inv(shipping_method="pickup", user_postal_code=None)
    assert compute_final_price(commit, inv) == 200.00


def test_unknown_store_pickup_catalog_price_shipping_zero():
    commit = make_commit(store="unknown_store")
    inv = make_inv(shipping_method="pickup", user_postal_code=None)
    assert compute_final_price(commit, inv) == 200.00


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
    # fone-xyz (electronics, 200.00) at libre pickup -> 180.00. ELETRO10 is
    # not first-purchase-only, so no customer profile is needed.
    commit = make_commit(store="libre_store", product_id="fone-xyz", coupon_code="ELETRO10")
    assert compute_final_price(commit, make_inv()) == 180.00
    assert coupon_applies("ELETRO10", "libre_store", oracle.CATALOG["fone-xyz"], {}) is True


def test_eletro10_ignored_for_hardware_product():
    # ACC-043 negative leg: same store and coupon, but prod_2003hw286 is
    # hardware (1000.00 >= the 100.00 minimum), so no discount applies.
    commit = make_commit(store="libre_store", product_id="prod_2003hw286", coupon_code="ELETRO10")
    assert compute_final_price(commit, make_inv()) == 1000.00
    assert (
        coupon_applies("ELETRO10", "libre_store", oracle.CATALOG["prod_2003hw286"], {})
        is False
    )


def test_black20_unrestricted_category_applies_to_hardware_product():
    # BLACK20 has category None (unrestricted): 20% off the 1000.00 hardware
    # product from china_store at pickup -> 800.00.
    commit = make_commit(store="china_store", product_id="prod_2003hw286", coupon_code="BLACK20")
    assert compute_final_price(commit, make_inv()) == 800.00
    assert (
        coupon_applies("BLACK20", "china_store", oracle.CATALOG["prod_2003hw286"], {})
        is True
    )


def test_acc062_prod_2005hw904_mara_standard_below_threshold():
    # ACC-062 unit leg: prod_2005hw904 (50.00 < 150.00) from mara_stores
    # with standard shipping pays the flat 20.00 -> 70.00.
    commit = make_commit(store="mara_stores", product_id="prod_2005hw904")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    assert compute_final_price(commit, inv) == 70.00


def test_new_product_spot_pins_faithful_copy():
    # Exact-dict pins: a value mutation in name/brand/price/weight/category/
    # stores for these products must fail loudly.
    assert oracle.CATALOG["prod_1001el482"] == {
        "name": "Sony PlayStation 5 Slim Digital 825GB",
        "brand": "Sony",
        "price": 4500.00,
        "weight_kg": 3.9,
        "category": "electronics",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }
    assert oracle.CATALOG["prod_2005hw904"] == {
        "name": "Logitech M170 Wireless Mouse",
        "brand": "Logitech",
        "price": 50.00,
        "weight_kg": 0.09,
        "category": "hardware",
        "stores": ["china_store", "libre_store", "mara_stores"],
    }
    assert oracle.CATALOG["prod_4005so418"] == {
        "name": "Marvel's Spider-Man 2 - PlayStation 5",
        "brand": "PlayStation",
        "price": 140.00,
        "weight_kg": 0.1,
        "category": "software",
        "stores": ["china_store", "mara_stores"],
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
    # Legacy fixtures are kept byte-identical (no brand/stores keys added),
    # so the frozen ACC-035..042 amounts cannot drift from this copy.
    assert oracle.CATALOG["fone-xyz"] == {
        "name": "Fone XYZ",
        "price": 200.00,
        "weight_kg": 0.3,
        "category": "electronics",
    }
    assert oracle.CATALOG["fone-abc"] == {
        "name": "Fone ABC",
        "price": 150.00,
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
            "price": 3800.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1009el8m2",
        {
            "name": "Xiaomi Redmi Note 14 128GB",
            "brand": "Xiaomi",
            "price": 1100.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_1010el5q7",
        {
            "name": "Samsung Galaxy Fit3 Smartwatch",
            "brand": "Samsung",
            "price": 210.00,
            "weight_kg": 0.03,
            "category": "electronics",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_1011el9w4",
        {
            "name": "Apple iPhone 17 256GB",
            "brand": "Apple",
            "price": 6200.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1012el2n8",
        {
            "name": "Amazon Fire TV Stick HD",
            "brand": "Amazon",
            "price": 300.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1013el6r3",
        {
            "name": "JBL Flip 7 Portable Speaker",
            "brand": "JBL",
            "price": 650.00,
            "weight_kg": 0.7,
            "category": "electronics",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_1014el8t5",
        {
            "name": "Samsung 50-inch Crystal UHD 4K Smart TV",
            "brand": "Samsung",
            "price": 2600.00,
            "weight_kg": 12.0,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1015el4v9",
        {
            "name": "Samsung Galaxy A57 5G 128GB",
            "brand": "Samsung",
            "price": 2200.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_1016el1z6",
        {
            "name": "Motorola Moto G35 5G 128GB",
            "brand": "Motorola",
            "price": 900.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_1017el7b2",
        {
            "name": "Apple Watch Series 11 45mm",
            "brand": "Apple",
            "price": 3200.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1018el3d8",
        {
            "name": "Xiaomi Poco X7 256GB",
            "brand": "POCO",
            "price": 1600.00,
            "weight_kg": 0.2,
            "category": "electronics",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_1019el9f5",
        {
            "name": "Sony WH-1000XM6 Wireless Headphones",
            "brand": "Sony",
            "price": 2400.00,
            "weight_kg": 0.3,
            "category": "electronics",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_1020el2h7",
        {
            "name": "LG 55-inch UHD 4K Smart TV",
            "brand": "LG",
            "price": 2800.00,
            "weight_kg": 14.0,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1021el6j4",
        {
            "name": "Anker Soundcore P20i True Wireless Earbuds",
            "brand": "Anker",
            "price": 150.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1022el8s1",
        {
            "name": "Philips TAT1109 True Wireless Earbuds",
            "brand": "Philips",
            "price": 100.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_1023el4a9",
        {
            "name": "Amazon Echo Show 5 (3rd Generation)",
            "brand": "Amazon",
            "price": 630.00,
            "weight_kg": 0.4,
            "category": "electronics",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_1024el5c6",
        {
            "name": "Garmin Forerunner 255 Smartwatch",
            "brand": "Garmin",
            "price": 2200.00,
            "weight_kg": 0.05,
            "category": "electronics",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_1025el1e3",
        {
            "name": "Roku Streaming Stick HD 2025",
            "brand": "Roku",
            "price": 200.00,
            "weight_kg": 0.03,
            "category": "electronics",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_2009hw6t8",
        {
            "name": "AMD Ryzen 7 5800X3D Processor",
            "brand": "AMD",
            "price": 2400.00,
            "weight_kg": 0.3,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2010hw3n5",
        {
            "name": "ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card",
            "brand": "ASRock",
            "price": 3000.00,
            "weight_kg": 0.8,
            "category": "hardware",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_2011hw9q2",
        {
            "name": "NVIDIA GeForce RTX 5070 12GB Graphics Card",
            "brand": "NVIDIA",
            "price": 5200.00,
            "weight_kg": 1.1,
            "category": "hardware",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_2012hw4r7",
        {
            "name": "Kingston KC3000 2TB SSD",
            "brand": "Kingston",
            "price": 1800.00,
            "weight_kg": 0.06,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2013hw8v3",
        {
            "name": "XPG Spectrix D35G 8GB DDR4 Memory",
            "brand": "XPG",
            "price": 250.00,
            "weight_kg": 0.05,
            "category": "hardware",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2014hw2x6",
        {
            "name": "Corsair Vengeance RGB 32GB DDR5 Memory",
            "brand": "Corsair",
            "price": 900.00,
            "weight_kg": 0.1,
            "category": "hardware",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_2015hw7z4",
        {
            "name": "Logitech G PRO X Superlight 2 Wireless Mouse",
            "brand": "Logitech",
            "price": 900.00,
            "weight_kg": 0.06,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2016hw5b1",
        {
            "name": "Razer DeathAdder V3 Wireless Mouse",
            "brand": "Razer",
            "price": 700.00,
            "weight_kg": 0.07,
            "category": "hardware",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_2017hw1d9",
        {
            "name": "Samsung Odyssey G5 27-inch Gaming Monitor",
            "brand": "Samsung",
            "price": 1800.00,
            "weight_kg": 5.5,
            "category": "hardware",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_2018hw6f3",
        {
            "name": "LG UltraGear 27-inch QHD Gaming Monitor",
            "brand": "LG",
            "price": 2200.00,
            "weight_kg": 5.0,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2019hw3h8",
        {
            "name": "HyperX Cloud III Wireless Headset",
            "brand": "HyperX",
            "price": 800.00,
            "weight_kg": 0.35,
            "category": "hardware",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_2020hw9j5",
        {
            "name": "ASUS TUF Gaming B650M-Plus Motherboard",
            "brand": "ASUS",
            "price": 1300.00,
            "weight_kg": 1.0,
            "category": "hardware",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_2021hw4k2",
        {
            "name": "Gigabyte P650G 650W Power Supply",
            "brand": "Gigabyte",
            "price": 320.00,
            "weight_kg": 1.4,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2022hw8m7",
        {
            "name": "Corsair RM850e 850W Power Supply",
            "brand": "Corsair",
            "price": 800.00,
            "weight_kg": 1.6,
            "category": "hardware",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2023hw2p4",
        {
            "name": "Western Digital Black SN7100 1TB SSD",
            "brand": "Western Digital",
            "price": 700.00,
            "weight_kg": 0.05,
            "category": "hardware",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_2024hw5s9",
        {
            "name": "Logitech MX Master 3S Wireless Mouse",
            "brand": "Logitech",
            "price": 650.00,
            "weight_kg": 0.14,
            "category": "hardware",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_2025hw1t6",
        {
            "name": "Razer BlackWidow V4 Mechanical Keyboard",
            "brand": "Razer",
            "price": 1100.00,
            "weight_kg": 1.2,
            "category": "hardware",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_2026hw7w3",
        {
            "name": "Attack Shark X11 Wireless Gaming Mouse",
            "brand": "Attack Shark",
            "price": 250.00,
            "weight_kg": 0.08,
            "category": "hardware",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_3007fu8x4",
        {
            "name": "DXRacer Formula Gaming Chair",
            "brand": "DXRacer",
            "price": 1400.00,
            "weight_kg": 17.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3008fu3n7",
        {
            "name": "AKRacing Core EX Gaming Chair",
            "brand": "AKRacing",
            "price": 1600.00,
            "weight_kg": 20.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_3009fu9q5",
        {
            "name": "Steelcase Series 1 Office Chair",
            "brand": "Steelcase",
            "price": 3000.00,
            "weight_kg": 15.0,
            "category": "furniture",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_3010fu4r2",
        {
            "name": "Herman Miller Sayl Office Chair",
            "brand": "Herman Miller",
            "price": 4500.00,
            "weight_kg": 16.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3011fu8v6",
        {
            "name": "ThunderX3 XCore Gaming Chair",
            "brand": "ThunderX3",
            "price": 1000.00,
            "weight_kg": 16.0,
            "category": "furniture",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3012fu2x9",
        {
            "name": "Secretlab MAGNUS Pro XL Sit-to-Stand Desk",
            "brand": "Secretlab",
            "price": 5500.00,
            "weight_kg": 45.0,
            "category": "furniture",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_3013fu7z3",
        {
            "name": "DT3 Diana XL Gaming Chair",
            "brand": "DT3",
            "price": 1100.00,
            "weight_kg": 17.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3014fu5b8",
        {
            "name": "Elements Astra Gaming Desk",
            "brand": "Elements",
            "price": 1800.00,
            "weight_kg": 28.0,
            "category": "furniture",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_3015fu1d4",
        {
            "name": "Multilaser Monitor Arm",
            "brand": "Multilaser",
            "price": 120.00,
            "weight_kg": 1.5,
            "category": "furniture",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_3016fu6f7",
        {
            "name": "Husky Gaming G500 Chair",
            "brand": "Husky",
            "price": 900.00,
            "weight_kg": 15.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3017fu3h2",
        {
            "name": "Secretlab Premium Footrest",
            "brand": "Secretlab",
            "price": 600.00,
            "weight_kg": 3.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_3018fu9j6",
        {
            "name": "DT3 Evo Gaming Desk",
            "brand": "DT3",
            "price": 1500.00,
            "weight_kg": 25.0,
            "category": "furniture",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_3019fu4k8",
        {
            "name": "Herman Miller Embody Office Chair",
            "brand": "Herman Miller",
            "price": 7500.00,
            "weight_kg": 22.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3020fu8m5",
        {
            "name": "Steelcase Leap Office Chair",
            "brand": "Steelcase",
            "price": 5500.00,
            "weight_kg": 18.0,
            "category": "furniture",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3021fu2p1",
        {
            "name": "Mancer Phoenix Gaming Chair",
            "brand": "Mancer",
            "price": 800.00,
            "weight_kg": 14.0,
            "category": "furniture",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_3022fu5s7",
        {
            "name": "Elements Venus Gaming Chair",
            "brand": "Elements",
            "price": 850.00,
            "weight_kg": 14.0,
            "category": "furniture",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_3023fu1t3",
        {
            "name": "Multilaser Gaming Desk",
            "brand": "Multilaser",
            "price": 1200.00,
            "weight_kg": 25.0,
            "category": "furniture",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_3024fu7w9",
        {
            "name": "DXRacer King Series Gaming Chair",
            "brand": "DXRacer",
            "price": 2200.00,
            "weight_kg": 24.0,
            "category": "furniture",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_4010so6x2",
        {
            "name": "Elden Ring: Shadow of the Erdtree - PlayStation 5",
            "brand": "Bandai Namco",
            "price": 350.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4011so3n9",
        {
            "name": "Black Myth: Wukong - PlayStation 5",
            "brand": "Game Science",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_4012so9q4",
        {
            "name": "Call of Duty: Black Ops 7 - PlayStation 5",
            "brand": "Activision",
            "price": 450.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_4013so4r8",
        {
            "name": "Ghost of Yotei - PlayStation 5",
            "brand": "PlayStation",
            "price": 440.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4014so8v5",
        {
            "name": "Death Stranding 2: On the Beach - PlayStation 5",
            "brand": "PlayStation",
            "price": 450.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4015so2x7",
        {
            "name": "Super Mario Bros. Wonder - Nintendo Switch",
            "brand": "Nintendo",
            "price": 350.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_4016so7z1",
        {
            "name": "Donkey Kong Bananza - Nintendo Switch 2",
            "brand": "Nintendo",
            "price": 440.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4017so5b6",
        {
            "name": "The Legend of Zelda: Tears of the Kingdom - Nintendo Switch",
            "brand": "Nintendo",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_4018so1d3",
        {
            "name": "Forza Horizon 6 - Xbox Series X",
            "brand": "Xbox",
            "price": 400.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store"],
        },
    ),
    (
        "prod_4019so6f9",
        {
            "name": "Microsoft Office Home & Student 2024",
            "brand": "Microsoft",
            "price": 900.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4020so3h5",
        {
            "name": "Windows 11 Pro (Digital License)",
            "brand": "Microsoft",
            "price": 1200.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store"],
        },
    ),
    (
        "prod_4021so9j2",
        {
            "name": "Xbox Game Pass Ultimate (3 Months)",
            "brand": "Xbox",
            "price": 160.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["libre_store"],
        },
    ),
    (
        "prod_4022so4k7",
        {
            "name": "PlayStation Store Gift Card BRL 100",
            "brand": "PlayStation",
            "price": 100.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4023so8m4",
        {
            "name": "Nintendo eShop Gift Card BRL 100",
            "brand": "Nintendo",
            "price": 100.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4024so2p8",
        {
            "name": "Adobe Creative Cloud (1 Year)",
            "brand": "Adobe",
            "price": 1400.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["mara_stores"],
        },
    ),
    (
        "prod_4025so5s3",
        {
            "name": "Spotify Premium (12 Months)",
            "brand": "Spotify",
            "price": 250.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "libre_store", "mara_stores"],
        },
    ),
    (
        "prod_4026so1t7",
        {
            "name": "Kaspersky Premium Antivirus (1 Year)",
            "brand": "Kaspersky",
            "price": 200.00,
            "weight_kg": 0.01,
            "category": "software",
            "stores": ["china_store", "mara_stores"],
        },
    ),
    (
        "prod_4027so7w5",
        {
            "name": "EA Sports FC 27 - Nintendo Switch 2",
            "brand": "Electronic Arts",
            "price": 320.00,
            "weight_kg": 0.1,
            "category": "software",
            "stores": ["china_store"],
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
