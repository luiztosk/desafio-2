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
