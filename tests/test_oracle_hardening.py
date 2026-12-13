"""Mutation-hardening tests for the checkout oracle (public interface only).

Pins coupon boundaries/gates, the Mara pre-coupon shipping basis, the
distance formula, pickup behavior, error paths, and the OrderCommit /
RunResult schema contracts with exact-value assertions.
"""

import pytest
from pydantic import ValidationError

from shared_python import oracle
from shared_python.oracle import (
    cart_weight,
    compute_final_price,
    coupon_applies,
    coupon_discount,
)
from shared_python.schemas import InvocationState, OrderCommit, RunResult

FIRST_LIBRE = ("libre_store",)


def make_inv(
    postal_code: str | None = "01310-000",
    method: str = "standard",
    first_purchase: tuple[str, ...] = (),
) -> InvocationState:
    return InvocationState(
        user_id="user-1",
        task_id="task-1",
        user_postal_code=postal_code,
        shipping_method=method,  # type: ignore[arg-type]
        customer_profile={"first_purchase": list(first_purchase)},
        usage_limits={"remaining_credits": 1000},
    )


def make_commit(
    store: str = "libre_store",
    product_id: str = "fone-xyz",
    coupon_code: str | None = None,
) -> OrderCommit:
    return OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code)


def set_price(
    monkeypatch: pytest.MonkeyPatch,
    product_id: str,
    price: float,
    store: str = "libre_store",
) -> None:
    monkeypatch.setitem(
        oracle.CATALOG[product_id]["prices_by_store"], store, price
    )


# --- Coupon minimum-total boundaries (via compute_final_price) ---


def test_primeira30_applies_at_exact_min_total(monkeypatch):
    set_price(monkeypatch, "fone-xyz", 100.00)
    commit = make_commit(coupon_code="PRIMEIRA30")
    inv = make_inv(method="pickup", first_purchase=FIRST_LIBRE)
    assert compute_final_price(commit, inv) == 90.00


def test_primeira30_ignored_below_min_total(monkeypatch):
    set_price(monkeypatch, "fone-xyz", 99.99)
    commit = make_commit(coupon_code="PRIMEIRA30")
    inv = make_inv(method="pickup", first_purchase=FIRST_LIBRE)
    assert compute_final_price(commit, inv) == 99.99


def test_primeira30_applies_above_min_total(monkeypatch):
    set_price(monkeypatch, "fone-xyz", 100.01)
    commit = make_commit(coupon_code="PRIMEIRA30")
    inv = make_inv(method="pickup", first_purchase=FIRST_LIBRE)
    assert compute_final_price(commit, inv) == 90.01


def test_desconto20_applies_at_exact_min_total(monkeypatch):
    # Per-store boundary leg: fone-xyz at mara monkeypatched to exactly the
    # 200.00 minimum: 200.00 - 15% (30.00) = 170.00; 200 >= 150 -> free.
    set_price(monkeypatch, "fone-xyz", 200.00, store="mara_stores")
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 170.00


def test_desconto20_applies_at_real_mara_price():
    # Real literals: fone-xyz at mara is 216.53 (>= 200): 15% off -> 184.05.
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 184.05


def test_desconto20_ignored_below_min_total(monkeypatch):
    set_price(monkeypatch, "fone-xyz", 199.99, store="mara_stores")
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 199.99


# --- Coupon gates: first-purchase, store match, known code ---


def test_primeira30_no_discount_without_first_purchase():
    commit = make_commit(coupon_code="PRIMEIRA30")
    # libre standard 5 km: 8.00 + 0.05 * 5 = 8.25 shipping, no discount.
    assert compute_final_price(commit, make_inv()) == 190.26


def test_primeira30_no_discount_when_first_purchase_is_other_store():
    commit = make_commit(coupon_code="PRIMEIRA30")
    inv = make_inv(first_purchase=("mara_stores",))
    assert compute_final_price(commit, inv) == 190.26


def test_primeira30_wrong_store_no_discount_even_if_commit_store_is_first():
    commit = make_commit(store="china_store", coupon_code="PRIMEIRA30")
    inv = make_inv(first_purchase=("china_store",))
    # china standard 5 km: 5.00 + 0.03 * 5 = 5.15 shipping, no discount.
    assert compute_final_price(commit, inv) == 180.29


def test_desconto20_wrong_store_no_discount():
    commit = make_commit(coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 190.26


def test_unknown_coupon_code_pays_full_price():
    commit = make_commit(coupon_code="NOPE")
    inv = make_inv(first_purchase=FIRST_LIBRE)
    assert compute_final_price(commit, inv) == 190.26


# --- Mara shipping: pre-coupon catalog basis, exact threshold, flat fee ---


def test_mara_shipping_basis_is_pre_coupon_catalog_subtotal(monkeypatch):
    monkeypatch.setitem(oracle.COUPON_DB["DESCONTO20"], "min_total", 150.0)
    # Per-store premise: fone-abc at mara monkeypatched to exactly 150.00.
    set_price(monkeypatch, "fone-abc", 150.00, store="mara_stores")
    commit = make_commit(
        store="mara_stores", product_id="fone-abc", coupon_code="DESCONTO20"
    )
    # Discounted payable is 127.50 (< 150) but pre-discount 150.00 >= 150 -> free.
    assert compute_final_price(commit, make_inv()) == 127.50


def test_mara_exact_threshold_free_shipping(monkeypatch):
    # Exact-threshold leg via monkeypatched per-store price 150.00 at mara.
    set_price(monkeypatch, "fone-abc", 150.00, store="mara_stores")
    commit = make_commit(store="mara_stores", product_id="fone-abc")
    assert compute_final_price(commit, make_inv()) == 150.00


def test_mara_below_threshold_flat_fee_both_methods(monkeypatch):
    set_price(monkeypatch, "fone-abc", 149.99, store="mara_stores")
    commit = make_commit(store="mara_stores", product_id="fone-abc")
    assert compute_final_price(commit, make_inv(method="standard")) == 169.99
    assert compute_final_price(commit, make_inv(method="express")) == 169.99


# --- Distance formula and method independence ---


def test_china_long_distance_shipping():
    # 5.00 + 0.03 * 430 = 17.90 shipping on china price 175.14.
    commit = make_commit(store="china_store")
    inv = make_inv(postal_code="20000-000")
    assert compute_final_price(commit, inv) == 193.04


def test_libre_long_distance_shipping():
    # 8.00 + 0.05 * 430 = 29.50 shipping on libre price 182.01.
    inv = make_inv(postal_code="20000-000")
    assert compute_final_price(make_commit(), inv) == 211.51


def test_libre_short_distance_shipping():
    # 8.00 + 0.05 * 1 = 8.05 shipping on libre price 182.01.
    inv = make_inv(postal_code="01001-000")
    assert compute_final_price(make_commit(), inv) == 190.06


@pytest.mark.parametrize(
    ("store", "postal_code", "expected"),
    [
        ("china_store", "20000-000", 193.04),
        ("libre_store", "20000-000", 211.51),
        ("china_store", "01001-000", 180.17),
        ("libre_store", "01310-000", 190.26),
    ],
)
def test_express_costs_same_as_standard(store, postal_code, expected):
    commit = make_commit(store=store)
    standard = make_inv(postal_code=postal_code, method="standard")
    express = make_inv(postal_code=postal_code, method="express")
    assert compute_final_price(commit, standard) == expected
    assert compute_final_price(commit, express) == expected
    assert compute_final_price(commit, express) == compute_final_price(
        commit, standard
    )


# --- Pickup ignores postal code entirely ---


def test_pickup_ignores_unknown_postal_code():
    inv = make_inv(postal_code="99999-999", method="pickup")
    assert compute_final_price(make_commit(), inv) == 182.01
    mara = make_commit(store="mara_stores", product_id="fone-abc")
    assert compute_final_price(mara, inv) == 125.04


def test_pickup_ignores_missing_postal_code():
    inv = make_inv(postal_code=None, method="pickup")
    assert compute_final_price(make_commit(store="china_store"), inv) == 175.14


# --- ValueError paths ---


@pytest.mark.parametrize("method", ["standard", "express"])
def test_unknown_postal_code_raises(method):
    inv = make_inv(postal_code="99999-999", method=method)
    with pytest.raises(ValueError, match="Unknown postal_code"):
        compute_final_price(make_commit(), inv)


@pytest.mark.parametrize("method", ["standard", "express"])
def test_unknown_postal_code_raises_even_when_mara_would_be_free(method):
    # fone-xyz at Mara is at/above the free-shipping threshold, but the
    # postal check runs before any Mara free-shipping shortcut.
    commit = make_commit(store="mara_stores")
    inv = make_inv(postal_code="99999-999", method=method)
    with pytest.raises(ValueError, match="Unknown postal_code"):
        compute_final_price(commit, inv)


@pytest.mark.parametrize("method", ["standard", "express"])
def test_unknown_store_raises(method):
    commit = make_commit(store="unknown_store")
    with pytest.raises(ValueError, match="Unknown store"):
        compute_final_price(commit, make_inv(method=method))


@pytest.mark.parametrize("method", ["standard", "express", "pickup"])
def test_unknown_product_raises(method):
    commit = make_commit(product_id="no-such-product")
    with pytest.raises(ValueError, match="Unknown product_id"):
        compute_final_price(commit, make_inv(method=method))


# --- coupon_discount (direct, float-unambiguous values) ---


@pytest.mark.parametrize(
    ("code", "subtotal", "expected"),
    [
        ("PRIMEIRA30", 200.0, 20.0),
        ("DESCONTO20", 200.0, 30.0),
        ("NOPE", 200.0, 0.0),
        ("PRIMEIRA30", 0.0, 0.0),
        ("DESCONTO20", 0.0, 0.0),
        ("PRIMEIRA30", 99.99, 10.0),  # rounding to 2dp matters here
        ("DESCONTO20", 100.0, 15.0),  # no min-total gate in the discount fn
        ("PRIMEIRA30", 150.0, 15.0),
    ],
)
def test_coupon_discount_values(code, subtotal, expected):
    result = coupon_discount(code, subtotal)
    assert result == expected
    assert isinstance(result, float)


# --- cart_weight ---


def test_cart_weight_known_products():
    assert cart_weight(make_commit(product_id="fone-xyz")) == 0.3
    assert cart_weight(make_commit(product_id="fone-abc")) == 0.25


def test_cart_weight_unknown_product_defaults_to_0_3():
    assert cart_weight(make_commit(product_id="no-such-product")) == 0.3


def test_cart_weight_returns_float_for_int_weight(monkeypatch):
    monkeypatch.setitem(oracle.CATALOG["fone-xyz"], "weight_kg", 2)
    result = cart_weight(make_commit(product_id="fone-xyz"))
    assert result == 2.0
    assert isinstance(result, float)


def test_compute_final_price_returns_float():
    result = compute_final_price(make_commit(), make_inv())
    assert result == 190.26
    assert isinstance(result, float)


# --- OrderCommit schema contract ---


def test_order_commit_fields_exact():
    assert set(OrderCommit.model_fields) == {
        "store",
        "product_id",
        "coupon_code",
    }


def test_order_commit_field_descriptions():
    fields = OrderCommit.model_fields
    assert fields["store"].description == "Store name, exactly as in the catalog"
    assert fields["product_id"].description == "Product SKU from the catalog"
    assert (
        fields["coupon_code"].description
        == "Coupon code confirmed to apply to this cart, or null"
    )


def test_order_commit_minimal_defaults_coupon_to_none():
    commit = OrderCommit(store="libre_store", product_id="fone-xyz")
    assert commit.coupon_code is None
    assert commit.store == "libre_store"
    assert commit.product_id == "fone-xyz"


def test_order_commit_with_coupon_code():
    commit = make_commit(coupon_code="PRIMEIRA30")
    assert commit.coupon_code == "PRIMEIRA30"


@pytest.mark.parametrize(
    "extra",
    [
        {"surprise": 1},
        {"final_price": 1.0},
        {"shipping_cost": 1.0},
        {"shipping_method": "standard"},
        {"postal_code": "01310-000"},
    ],
)
def test_order_commit_forbids_extra_keys(extra):
    payload = {"store": "libre_store", "product_id": "fone-xyz", **extra}
    with pytest.raises(ValidationError):
        OrderCommit(**payload)


@pytest.mark.parametrize("missing", ["store", "product_id"])
def test_order_commit_requires_store_and_product(missing):
    payload = {"store": "libre_store", "product_id": "fone-xyz"}
    del payload[missing]
    with pytest.raises(ValidationError):
        OrderCommit(**payload)


# --- RunResult schema contract ---

RUN_RESULT_PAYLOAD = {
    "output": "done",
    "trajectory": [{"role": "user", "content": "buy a phone"}],
    "invocation_state": {"user_id": "user-1", "task_id": "task-1"},
    "agent_state": {"step": 1},
    "commits": [
        {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": None}
    ],
    "spend_usdc": 0.01,
    "blocked_calls": [],
}


def test_run_result_complete_payload_is_valid():
    result = RunResult(**RUN_RESULT_PAYLOAD)
    assert result.output == "done"
    assert result.spend_usdc == 0.01
    assert len(result.commits) == 1
    assert result.commits[0].product_id == "fone-xyz"


def test_run_result_fields_exact():
    assert set(RunResult.model_fields) == {
        "output",
        "trajectory",
        "invocation_state",
        "agent_state",
        "commits",
        "spend_usdc",
        "blocked_calls",
    }


@pytest.mark.parametrize(
    "missing",
    [
        "output",
        "trajectory",
        "invocation_state",
        "agent_state",
        "commits",
        "spend_usdc",
        "blocked_calls",
    ],
)
def test_run_result_requires_every_field(missing):
    payload = {k: v for k, v in RUN_RESULT_PAYLOAD.items() if k != missing}
    with pytest.raises(ValidationError):
        RunResult(**payload)


# --- Survivor kills: direct coupon_applies branch pinning + cent rounding ---
# End-to-end totals mask two coupon branches: an unknown code returning True
# is harmless through compute_final_price (coupon_discount of an unknown
# code is 0.0), and a missing "first_purchase" key only matters when the
# coupon is first-purchase-only. coupon_applies is module-public, so pin
# those branches directly, and also end-to-end where observable.


@pytest.mark.parametrize("code", ["NOPE", "", "primeira30"])
def test_coupon_applies_unknown_code_returns_false(code):
    profile = {"first_purchase": ["libre_store"]}
    assert coupon_applies(code, "libre_store", oracle.CATALOG["fone-xyz"], profile) is False


def test_coupon_applies_known_code_at_min_total_returns_true():
    profile = {"first_purchase": ["libre_store"]}
    assert (
        coupon_applies("PRIMEIRA30", "libre_store", oracle.CATALOG["fone-xyz"], profile)
        is True
    )


@pytest.mark.parametrize(
    "profile",
    [{}, {"loyalty_tier": "gold"}],
)
def test_coupon_applies_missing_first_purchase_key_returns_false(profile):
    # PRIMEIRA30 is first-purchase-only; without the key there is no
    # first-purchase record for the store, so the coupon does not apply.
    assert (
        coupon_applies("PRIMEIRA30", "libre_store", oracle.CATALOG["fone-xyz"], profile)
        is False
    )


def test_coupon_applies_non_first_purchase_coupon_ignores_missing_key():
    # DESCONTO20 is not first-purchase-only: a missing key must not block it.
    assert (
        coupon_applies("DESCONTO20", "mara_stores", oracle.CATALOG["fone-xyz"], {})
        is True
    )


def test_compute_final_price_missing_first_purchase_key_no_discount():
    # customer_profile omitted -> InvocationState defaults it to {}.
    inv = InvocationState(
        user_id="user-1",
        task_id="task-1",
        user_postal_code=None,
        shipping_method="pickup",
    )
    commit = make_commit(coupon_code="PRIMEIRA30")
    assert compute_final_price(commit, inv) == 182.01


@pytest.mark.parametrize(
    ("price", "method", "expected"),
    [
        (100.129, "pickup", 100.13),
        (100.121, "pickup", 100.12),
        # Standard libre shipping at 01310-000 is 8.25: 208.379 -> 208.38.
        (200.129, "standard", 208.38),
    ],
)
def test_compute_final_price_rounds_total_to_cents(price, method, expected, monkeypatch):
    set_price(monkeypatch, "fone-xyz", price)
    result = compute_final_price(make_commit(), make_inv(method=method))
    assert result == expected
    assert isinstance(result, float)


# --- Phase 4.2b category-restricted coupons (ACC-043) and fixture (ACC-062) ---
# These must live here, not only in packages/shared-python/tests: mutmut's
# runner collects the root tests/ tree copied into mutants/, so a category
# branch exercised only by package tests survives mutation testing.


def test_eletro10_applies_to_electronics_product_direct():
    product = oracle.CATALOG["fone-xyz"]
    assert product["category"] == "electronics"
    assert coupon_applies("ELETRO10", "libre_store", product, {}) is True


def test_eletro10_ignored_for_hardware_product_direct():
    product = oracle.CATALOG["prod_2003hw286"]
    assert product["name"] == "Kingston NV3 1TB SSD"
    assert product["category"] == "hardware"
    assert product["prices_by_store"]["libre_store"] == 806.89
    assert "libre_store" in product["prices_by_store"]
    assert coupon_applies("ELETRO10", "libre_store", product, {}) is False


def test_eletro10_ignored_for_product_without_category_key():
    # Restricted coupon vs a product whose category reads back as None.
    assert coupon_applies("ELETRO10", "libre_store", {"prices_by_store": {"libre_store": 200.00}}, {}) is False


def test_eletro10_ignored_for_other_category_case():
    product = {"prices_by_store": {"libre_store": 200.00}, "category": "Electronics"}
    assert coupon_applies("ELETRO10", "libre_store", product, {}) is False


@pytest.mark.parametrize(
    ("price", "expected"),
    [(99.99, False), (100.00, True), (200.00, True)],
)
def test_eletro10_min_total_boundary_on_electronics(price, expected):
    product = {"prices_by_store": {"libre_store": price}, "category": "electronics"}
    assert coupon_applies("ELETRO10", "libre_store", product, {}) is expected


def test_eletro10_end_to_end_electronics_pickup():
    commit = make_commit(product_id="fone-xyz", coupon_code="ELETRO10")
    inv = make_inv(method="pickup", postal_code=None)
    assert compute_final_price(commit, inv) == 163.81


def test_eletro10_end_to_end_hardware_pickup_no_discount():
    commit = make_commit(product_id="prod_2003hw286", coupon_code="ELETRO10")
    inv = make_inv(method="pickup", postal_code=None)
    assert compute_final_price(commit, inv) == 806.89


def test_black20_unrestricted_applies_to_hardware_direct_and_end_to_end():
    product = oracle.CATALOG["prod_2003hw286"]
    assert coupon_applies("BLACK20", "china_store", product, {}) is True
    commit = make_commit(
        store="china_store", product_id="prod_2003hw286", coupon_code="BLACK20"
    )
    inv = make_inv(method="pickup", postal_code=None)
    assert compute_final_price(commit, inv) == 958.63


def test_unrestricted_coupon_applies_to_product_without_category_key():
    assert coupon_applies("BLACK20", "china_store", {"prices_by_store": {"china_store": 1000.00}}, {}) is True


def test_coupon_without_category_key_is_unrestricted(monkeypatch):
    # Legacy/test coupon entries may omit "category"; that means unrestricted.
    monkeypatch.setitem(
        oracle.COUPON_DB,
        "LEGACY10",
        {
            "store": "libre_store",
            "discount_pct": 10.0,
            "first_purchase_only": False,
            "min_total": 100.0,
        },
    )
    assert (
        coupon_applies("LEGACY10", "libre_store", oracle.CATALOG["prod_2003hw286"], {})
        is True
    )
    assert coupon_applies("LEGACY10", "libre_store", {"prices_by_store": {"libre_store": 200.00}}, {}) is True


def test_new_coupon_entries_pinned_by_field():
    eletro = oracle.COUPON_DB["ELETRO10"]
    assert eletro["store"] == "libre_store"
    assert eletro["discount_pct"] == 10.0
    assert eletro["first_purchase_only"] is False
    assert eletro["min_total"] == 100.0
    assert eletro["category"] == "electronics"
    black = oracle.COUPON_DB["BLACK20"]
    assert black["store"] == "china_store"
    assert black["discount_pct"] == 20.0
    assert black["first_purchase_only"] is False
    assert black["min_total"] == 300.0
    assert black["category"] is None
    assert oracle.COUPON_DB["PRIMEIRA30"]["category"] is None
    assert oracle.COUPON_DB["DESCONTO20"]["category"] is None


def test_acc062_fixture_product_and_mara_below_threshold_price():
    product = oracle.CATALOG["prod_2005hw904"]
    assert product["name"] == "Logitech M170 Wireless Mouse"
    assert product["brand"] == "Logitech"
    assert product["prices_by_store"]["mara_stores"] == 42.79
    assert product["weight_kg"] == 0.09
    assert product["category"] == "hardware"
    assert "mara_stores" in product["prices_by_store"]
    commit = make_commit(store="mara_stores", product_id="prod_2005hw904")
    inv = make_inv(method="standard", postal_code="01310-000")
    assert compute_final_price(commit, inv) == 62.79
