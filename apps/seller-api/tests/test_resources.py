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
    assert _codes(libre_only) == ["PRIMEIRA30", "ELETRO10", "GAMER10", "SOFT10", "CELULAR35"]
    assert _codes(mara_only) == ["DESCONTO20", "CASA20", "JOGO20", "SMART5"]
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
        "CELULAR35",
        "AUDIO40",
        "SMART5",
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
        (None, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"]),
        (1, ["PRIMEIRA30"]),
        (2, ["PRIMEIRA30", "DESCONTO20"]),
        (0, []),
        (100, ["PRIMEIRA30", "DESCONTO20", "BLACK20", "ELETRO10", "GAMER10", "SOFT10", "CASA20", "JOGO20", "TECH25", "SETUP25", "CELULAR35", "AUDIO40", "SMART5"]),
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
        "subtotal_after_discount": 988.90,
        "rules_applied": [],
    }
    assert first.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 890.01,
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
        "subtotal_after_discount": 726.20,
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
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


@pytest.mark.parametrize(
    ("store", "cart", "first", "expected"),
    [
        # DESCONTO20 at mara: fone-xyz mara 216.53 >= min 200 eligible.
        (
            "mara_stores",
            [{"product_id": "fone-xyz", "qty": 1}],
            [],
            {
                "best_coupon": "DESCONTO20",
                "subtotal_after_discount": 184.05,
                "rules_applied": [],
            },
        ),
        # Per-store price below BLACK20 min at china (57.73 x 5 = 288.65
        # < 300): no coupon. The eligible BLACK20 leg is fone-xyz x2 below.
        (
            "china_store",
            [{"product_id": "prod_4006so772", "qty": 5}],
            [],
            {
                "best_coupon": None,
                "subtotal_after_discount": 288.65,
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
                "subtotal_after_discount": 178.97,
                "rules_applied": [],
            },
        ),
        (
            "libre_store",
            [{"product_id": "prod_4006so772", "qty": 1}],
            ["libre_store"],
            {
                "best_coupon": None,
                "subtotal_after_discount": 51.43,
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
                "subtotal_after_discount": 280.22,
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
                "subtotal_after_discount": 184.05,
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
                {"method": "standard", "cost": 15.55, "eta_days": 7},
                {"method": "express", "cost": 15.55, "eta_days": 2},
            ],
        ),
        (
            "libre_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 70.80, "eta_days": 7},
                {"method": "express", "cost": 70.80, "eta_days": 2},
            ],
        ),
        (
            "china_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 10.35, "eta_days": 15},
                {"method": "express", "cost": 10.35, "eta_days": 3},
            ],
        ),
        (
            "china_store",
            "20000-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 48.60, "eta_days": 15},
                {"method": "express", "cost": 48.60, "eta_days": 3},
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
        # mara below threshold at its per-store price (fone-abc mara
        # 125.04 < 150.00): flat 20.00.
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "fone-abc", "qty": 1}],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
        # qty pushes mara over the threshold (68.96 x 3 = 206.88).
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4006so772", "qty": 3}],
            [
                {"method": "standard", "cost": 0.00, "eta_days": 5},
                {"method": "express", "cost": 0.00, "eta_days": 2},
            ],
        ),
        # mara below threshold: flat 20.00 (per-store subtotal < 150.00).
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
                {"method": "standard", "cost": 15.55, "eta_days": 7},
                {"method": "express", "cost": 15.55, "eta_days": 2},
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
        ("libre_store", "99999-99", [{"product_id": "fone-xyz", "qty": 1}]),
        # mara validates the postal code even though its cost is flat.
        ("mara_stores", "99999-99", [{"product_id": "fone-xyz", "qty": 1}]),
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


# ---------------------------------------------------------------------------
# Per-store pricing (Plan 60 S2): store-for-product 422s, per-store coupon
# and mara-threshold boundaries, aggregator by price keys, free catalog read
# ---------------------------------------------------------------------------
def test_applicable_and_shipping_unknown_store_for_product_are_422():
    client, fake, _store = build_client()
    # prod_1004el730 is sold only at libre_store (single price key).
    cart = [{"product_id": "prod_1004el730", "qty": 1}]

    applicable = _post_applicable(client, "mara_stores", cart, [])
    shipping = _post_shipping(client, "mara_stores", "01310-000", cart)

    for response in (applicable, shipping):
        assert response.status_code == 422
        assert response.json() == {
            "detail": "unknown store for product: mara_stores not sold prod_1004el730"
        }
    assert fake.settle_calls == []


def test_applicable_subtotal_uses_body_store_price():
    client, _fake, _store = build_client()
    cart = [{"product_id": "fone-xyz", "qty": 1}]

    china = _post_applicable(client, "china_store", cart, [])
    libre = _post_applicable(client, "libre_store", cart, [])

    # No china coupon reaches its minimum at 175.14; the raw per-store
    # subtotal is exposed. Libre discounts its own 182.01 price.
    assert china.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 175.14,
        "rules_applied": [],
    }
    assert libre.json()["subtotal_after_discount"] == 163.81


def test_applicable_coupon_minimum_uses_per_store_price():
    client, _fake, _store = build_client()

    # DESCONTO20 (mara, min 200): fone-xyz mara 216.53 qualifies;
    # fone-abc mara 125.04 does not, but qty 2 (250.08) does.
    eligible = _post_applicable(
        client, "mara_stores", [{"product_id": "fone-xyz", "qty": 1}], []
    )
    below = _post_applicable(
        client, "mara_stores", [{"product_id": "fone-abc", "qty": 1}], []
    )
    qty_over = _post_applicable(
        client, "mara_stores", [{"product_id": "fone-abc", "qty": 2}], []
    )

    assert eligible.json()["best_coupon"] == "DESCONTO20"
    assert eligible.json()["subtotal_after_discount"] == 184.05
    assert below.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 125.04,
        "rules_applied": [],
    }
    assert qty_over.json()["best_coupon"] == "DESCONTO20"
    assert qty_over.json()["subtotal_after_discount"] == 212.57


def test_shipping_mara_threshold_uses_per_store_price():
    client, _fake, _store = build_client()

    free = _post_shipping(
        client, "mara_stores", "01310-000", [{"product_id": "fone-xyz", "qty": 1}]
    )
    flat = _post_shipping(
        client, "mara_stores", "01310-000", [{"product_id": "fone-abc", "qty": 1}]
    )

    assert free.json()["options"][0]["cost"] == 0.00
    assert flat.json()["options"][0]["cost"] == 20.00


def test_aggregator_filter_uses_price_keys():
    client, _fake, _store = build_client()

    # prod_1002el917 prices exist only at libre/mara: china coupons excluded.
    response = _get_aggregator(client, {"product_id": "prod_1002el917"})

    assert response.status_code == 200
    assert _codes(response) == [
        "PRIMEIRA30",
        "DESCONTO20",
        "ELETRO10",
        "GAMER10",
        "SOFT10",
        "CASA20",
        "JOGO20",
        "CELULAR35",
        "SMART5",
    ]


def test_free_catalog_product_endpoint_and_offers_still_three_routes():
    client, fake, _store = build_client()

    response = client.get("/catalog/products/fone-xyz")

    assert response.status_code == 200
    assert response.json() == {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "brand": "XYZ",
        "prices_by_store": {
            "china_store": 175.14,
            "libre_store": 182.01,
            "mara_stores": 216.53,
        },
        "weight_kg": 0.3,
        "category": "electronics",
    }
    assert fake.verify_calls == [] and fake.settle_calls == []

    missing = client.get("/catalog/products/no-such-product")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "unknown product_id: no-such-product"}

    offers = client.get("/offers")
    assert [route["route"] for route in offers.json()["routes"]] == [
        "/agregador/cupons",
        "/loja/cupons/aplicaveis",
        "/entregas/cotacoes",
    ]

