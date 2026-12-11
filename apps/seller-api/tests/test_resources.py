"""4.3b resources: aggregator filter/limit, applicable eligibility matrix,
shipping formula rows, and 422 handling (Plan 18 §2.4-2.6).

All requests use a fresh scripted fake facilitator (verify + settle succeed
unless stated) through the ``create_app`` seam; no network is contacted.
Each request uses a distinct proof unless replay is under test.
"""

import pytest
from conftest import build_client

AGGREGATOR = "/agregador/cupons"
APPLICABLE = "/loja/cupons/aplicaveis"
SHIPPING = "/entregas/cotacoes"

_counter = 0


def _proof() -> str:
    global _counter
    _counter += 1
    return f"proof-resources-{_counter}"


def _get_aggregator(client, params=None):
    return client.get(AGGREGATOR, params=params or {}, headers={"X-PAYMENT": _proof()})


def _post_applicable(client, store, cart, first_purchase):
    return client.post(
        APPLICABLE,
        json={
            "store": store,
            "cart": cart,
            "customer_profile": {"first_purchase": first_purchase},
        },
        headers={"X-PAYMENT": _proof()},
    )


def _post_shipping(client, store, postal_code, cart):
    return client.post(
        SHIPPING,
        json={"store": store, "postal_code": postal_code, "cart": cart},
        headers={"X-PAYMENT": _proof()},
    )


def _codes(response) -> list:
    return [item["code"] for item in response.json()["coupons"]]


# ---------------------------------------------------------------------------
# Aggregator (§2.6): product filter, limit, unknown product
# ---------------------------------------------------------------------------
def test_aggregator_filter_by_product_stores():
    client, _fake, _store = build_client()

    libre_only = _get_aggregator(client, {"product_id": "prod_1004el730"})
    mara_only = _get_aggregator(client, {"product_id": "prod_1007el395"})
    all_stores = _get_aggregator(client, {"product_id": "fone-xyz"})

    assert libre_only.status_code == 200
    assert _codes(libre_only) == ["PRIMEIRA30", "ELETRO10", "GAMER10", "SOFT10"]
    assert _codes(mara_only) == ["DESCONTO20", "CASA20", "JOGO20"]
    assert _codes(all_stores) == [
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
    ]


def test_aggregator_unknown_product_returns_empty_list_after_payment():
    client, fake, _store = build_client()

    response = _get_aggregator(client, {"product_id": "no-such-product"})

    assert response.status_code == 200
    assert response.json() == {"coupons": []}
    assert len(fake.settle_calls) == 1


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (None, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25"]),
        (1, ["PRIMEIRA30"]),
        (2, ["PRIMEIRA30", "DESCONTO20"]),
        (0, []),
        (100, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25"]),
    ],
)
def test_aggregator_limit_caps_list(limit, expected):
    client, _fake, _store = build_client()
    params = {} if limit is None else {"limit": limit}

    response = _get_aggregator(client, params)

    assert response.status_code == 200
    assert _codes(response) == expected


def test_aggregator_filter_and_limit_compose_in_insertion_order():
    client, _fake, _store = build_client()

    response = _get_aggregator(client, {"product_id": "prod_1004el730", "limit": 1})

    assert response.status_code == 200
    assert _codes(response) == ["PRIMEIRA30"]


# ---------------------------------------------------------------------------
# Applicable (§2.4): eligibility matrix
# ---------------------------------------------------------------------------
def test_applicable_empty_cart_has_zero_subtotal_and_no_coupon():
    client, _fake, _store = build_client()

    response = _post_applicable(client, "libre_store", [], ["libre_store"])

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 0.0,
        "rules_applied": [],
    }


def test_applicable_mixed_category_cart_blocks_category_coupon():
    client, _fake, _store = build_client()
    mixed = [
        {"product_id": "fone-xyz", "qty": 1},
        {"product_id": "prod_2003hw286", "qty": 1},
    ]

    no_first = _post_applicable(client, "libre_store", mixed, [])
    first = _post_applicable(client, "libre_store", mixed, ["libre_store"])

    # Every-item rule: hardware item blocks ELETRO10; without first
    # purchase nothing matches. With it, the category-free PRIMEIRA30 wins.
    assert no_first.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 1200.00,
        "rules_applied": [],
    }
    assert first.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 1080.00,
        "rules_applied": ["first_purchase"],
    }


def test_applicable_category_free_coupon_matches_hardware_with_first_purchase():
    client, _fake, _store = build_client()

    response = _post_applicable(
        client,
        "libre_store",
        [{"product_id": "prod_2003hw286", "qty": 1}],
        ["libre_store"],
    )

    assert response.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 900.00,
        "rules_applied": ["first_purchase"],
    }


def test_applicable_first_purchase_of_other_store_does_not_unlock_coupon():
    client, _fake, _store = build_client()

    response = _post_applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["mara_stores"],
    )

    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 180.00,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    ("store", "cart", "first", "expected"),
    [
        # min_total boundary: exactly at threshold is eligible (>=).
        (
            "mara_stores",
            [{"product_id": "fone-xyz", "qty": 1}],
            [],
            {
                "best_coupon": "DESCONTO20",
                "subtotal_after_discount": 170.00,
                "rules_applied": [],
            },
        ),
        (
            "china_store",
            [{"product_id": "prod_4006so772", "qty": 5}],
            [],
            {
                "best_coupon": "BLACK20",
                "subtotal_after_discount": 240.00,
                "rules_applied": [],
            },
        ),
        # Just below threshold: no coupon.
        (
            "mara_stores",
            [{"product_id": "prod_1005el158", "qty": 1}],
            [],
            {
                "best_coupon": None,
                "subtotal_after_discount": 190.00,
                "rules_applied": [],
            },
        ),
        (
            "libre_store",
            [{"product_id": "prod_4006so772", "qty": 1}],
            ["libre_store"],
            {
                "best_coupon": None,
                "subtotal_after_discount": 60.00,
                "rules_applied": [],
            },
        ),
        # qty multiplies the catalog price.
        (
            "china_store",
            [{"product_id": "fone-xyz", "qty": 2}],
            [],
            {
                "best_coupon": "BLACK20",
                "subtotal_after_discount": 320.00,
                "rules_applied": [],
            },
        ),
        # Store mismatch: libre coupons never apply to mara carts.
        (
            "mara_stores",
            [{"product_id": "fone-xyz", "qty": 1}],
            ["mara_stores"],
            {
                "best_coupon": "DESCONTO20",
                "subtotal_after_discount": 170.00,
                "rules_applied": [],
            },
        ),
    ],
)
def test_applicable_eligibility_rows(store, cart, first, expected):
    client, _fake, _store = build_client()

    response = _post_applicable(client, store, cart, first)

    assert response.status_code == 200
    assert response.json() == expected


# ---------------------------------------------------------------------------
# Applicable 422s: unknown product (any position), no settlement
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "cart",
    [
        [{"product_id": "no-such-product", "qty": 1}],
        [
            {"product_id": "fone-xyz", "qty": 1},
            {"product_id": "no-such-product", "qty": 1},
        ],
    ],
)
def test_applicable_unknown_product_is_422_without_settlement(cart):
    client, fake, _store = build_client()

    response = _post_applicable(client, "libre_store", cart, ["libre_store"])

    assert response.status_code == 422
    assert "best_coupon" not in response.json()
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


# ---------------------------------------------------------------------------
# Shipping (§2.5): oracle formula rows, mara threshold, eta pinning
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("store", "postal_code", "cart", "expected_options"),
    [
        (
            "libre_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 8.25, "eta_days": 7},
                {"method": "express", "cost": 8.25, "eta_days": 2},
            ],
        ),
        (
            "libre_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 29.50, "eta_days": 7},
                {"method": "express", "cost": 29.50, "eta_days": 2},
            ],
        ),
        (
            "china_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 5.15, "eta_days": 15},
                {"method": "express", "cost": 5.15, "eta_days": 3},
            ],
        ),
        (
            "china_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 17.90, "eta_days": 15},
                {"method": "express", "cost": 17.90, "eta_days": 3},
            ],
        ),
        # mara at/above threshold: free regardless of distance.
        (
            "mara_stores",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 0.00, "eta_days": 5},
                {"method": "express", "cost": 0.00, "eta_days": 2},
            ],
        ),
        # mara exactly at threshold (150.00): free (>= boundary).
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "fone-abc", "qty": 1}],
            [
                {"method": "standard", "cost": 0.00, "eta_days": 5},
                {"method": "express", "cost": 0.00, "eta_days": 2},
            ],
        ),
        # qty pushes mara over the threshold (60.00 x 3 = 180.00).
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4006so772", "qty": 3}],
            [
                {"method": "standard", "cost": 0.00, "eta_days": 5},
                {"method": "express", "cost": 0.00, "eta_days": 2},
            ],
        ),
        # mara below threshold: flat 20.00 (140.00 cart, then 120.00 cart).
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4005so418", "qty": 1}],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
        (
            "mara_stores",
            "20000-000",
            [{"product_id": "prod_4006so772", "qty": 2}],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
        # Empty cart: libre still prices by distance; mara pays flat.
        (
            "libre_store",
            "01310-000",
            [],
            [
                {"method": "standard", "cost": 8.25, "eta_days": 7},
                {"method": "express", "cost": 8.25, "eta_days": 2},
            ],
        ),
        (
            "mara_stores",
            "01310-000",
            [],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
    ],
)
def test_shipping_formula_rows(store, postal_code, cart, expected_options):
    client, _fake, _store = build_client()

    response = _post_shipping(client, store, postal_code, cart)

    assert response.status_code == 200
    assert response.json() == {
        "store": store,
        "postal_code": postal_code,
        "options": expected_options,
    }
    # Method-independent cost: standard and express quote the same price.
    options = response.json()["options"]
    assert options[0]["cost"] == options[1]["cost"]


# ---------------------------------------------------------------------------
# Shipping 422s: unknown store / postal / product, no settlement
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("store", "postal_code", "cart"),
    [
        ("no_such_store", "01310-000", [{"product_id": "fone-xyz", "qty": 1}]),
        ("libre_store", "99999-999", [{"product_id": "fone-xyz", "qty": 1}]),
        # mara validates the postal code even though its cost is flat.
        ("mara_stores", "99999-999", [{"product_id": "fone-xyz", "qty": 1}]),
        ("libre_store", "01310-000", [{"product_id": "no-such-product", "qty": 1}]),
    ],
)
def test_shipping_unknown_refs_are_422_without_settlement(store, postal_code, cart):
    client, fake, _store = build_client()

    response = _post_shipping(client, store, postal_code, cart)

    assert response.status_code == 422
    assert "options" not in response.json()
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []
