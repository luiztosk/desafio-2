"""ACC-026: unpaid paid routes return 402 terms matching published offers.

The 402 body keeps today's ``PaymentRequired`` v2 shape (camelCase wire keys
from ``model_dump(mode="json")``) and the ``PAYMENT-REQUIRED`` header must
decode to exactly the same body (Plan 18 §2.2).
"""

import pytest
from conftest import TEST_SELLER, build_client
from x402.http import decode_payment_required_header

ROUTE_ROWS = [
    ("GET", "/agregador/cupons", "10000"),
    ("POST", "/loja/cupons/aplicaveis", "30000"),
    ("POST", "/entregas/cotacoes", "20000"),
]


@pytest.mark.parametrize(("method", "route", "amount"), ROUTE_ROWS)
def test_unpaid_route_returns_exact_402_body_and_header(method, route, amount):
    client, fake, _store = build_client()

    if method == "GET":
        response = client.get(route)
    else:
        response = client.post(route, json={})

    assert response.status_code == 402
    body = response.json()
    assert body["x402Version"] == 2
    assert body["error"] == "Payment required"
    assert len(body["accepts"]) == 1
    accept = body["accepts"][0]
    assert accept["scheme"] == "exact"
    assert accept["network"] == "eip155:84532"
    assert accept["asset"] == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert accept["extra"] == {"name": "USDC", "version": "2"}
    assert accept["amount"] == amount
    assert accept["payTo"] == TEST_SELLER
    assert accept["maxTimeoutSeconds"] == 3600
    assert body["extensions"] == {"seller": TEST_SELLER, "network": "eip155:84532"}

    header_value = response.headers["payment-required"]
    decoded = decode_payment_required_header(header_value)
    assert decoded.model_dump(mode="json") == body
    assert decoded.x402_version == 2
    assert decoded.error == "Payment required"
    assert decoded.accepts[0].amount == amount
    assert decoded.accepts[0].asset == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert decoded.accepts[0].extra == {"name": "USDC", "version": "2"}
    assert decoded.accepts[0].pay_to == TEST_SELLER

    assert fake.verify_calls == []
    assert fake.settle_calls == []


# ---------------------------------------------------------------------------
# ACC-027: paid routes return their resource after verified + settled payment
# ---------------------------------------------------------------------------
def test_acc027_aggregator_returns_exact_coupon_items_after_payment():
    client, fake, _store = build_client()

    response = client.get(
        "/agregador/cupons", headers={"X-PAYMENT": "proof-aggregator-027"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "coupons": [
            {
                "store": "libre_store",
                "code": "PRIMEIRA30",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": True,
            },
            {
                "store": "mara_stores",
                "code": "DESCONTO20",
                "discount_pct": 15.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "BLACK20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "ELETRO10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "GAMER10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "SOFT10",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "CASA20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "JOGO20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "TECH25",
                "discount_pct": 25.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "SETUP25",
                "discount_pct": 25.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "CELULAR35",
                "discount_pct": 35.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "china_store",
                "code": "AUDIO40",
                "discount_pct": 40.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "mara_stores",
                "code": "SMART5",
                "discount_pct": 5.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": True,
            },
        ]
    }
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_acc027_applicable_and_shipping_return_exact_resources_after_payment():
    client, fake, _store = build_client()

    applicable = client.post(
        "/loja/cupons/aplicaveis",
        json={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": ["libre_store"]},
        },
        headers={"X-PAYMENT": "proof-applicable-027"},
    )
    shipping = client.post(
        "/entregas/cotacoes",
        json={
            "store": "libre_store",
            "postal_code": "01310-000",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
        },
        headers={"X-PAYMENT": "proof-shipping-027"},
    )

    assert applicable.status_code == 200
    assert applicable.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 163.81,
        "rules_applied": ["first_purchase"],
    }
    assert shipping.status_code == 200
    assert shipping.json() == {
        "store": "libre_store",
        "postal_code": "01310-000",
        "options": [
            {"method": "standard", "cost": 15.55, "eta_days": 7},
            {"method": "express", "cost": 15.55, "eta_days": 2},
        ],
    }
    assert len(fake.verify_calls) == 2
    assert len(fake.settle_calls) == 2


# ---------------------------------------------------------------------------
# ACC-029: first-purchase tie broken by sim_data insertion order
# ---------------------------------------------------------------------------
def test_acc029_first_purchase_coupon_wins_tie_over_eletro10():
    client, _fake, _store = build_client()

    response = client.post(
        "/loja/cupons/aplicaveis",
        json={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": ["libre_store"]},
        },
        headers={"X-PAYMENT": "proof-acc029"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 163.81,
        "rules_applied": ["first_purchase"],
    }


# ---------------------------------------------------------------------------
# DELTA-1 (ACC-030 freeze amendment, Plan 18 §6; binding lands with
# hardender later): no-first-purchase legs pinned pre-freeze-application.
# ---------------------------------------------------------------------------
def test_delta1_no_first_purchase_fone_xyz_matches_eletro10():
    client, _fake, _store = build_client()

    response = client.post(
        "/loja/cupons/aplicaveis",
        json={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": []},
        },
        headers={"X-PAYMENT": "proof-delta1-eletro"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


def test_delta1_hardware_only_no_first_purchase_returns_null():
    client, _fake, _store = build_client()

    response = client.post(
        "/loja/cupons/aplicaveis",
        json={
            "store": "libre_store",
            "cart": [{"product_id": "prod_2003hw286", "qty": 1}],
            "customer_profile": {"first_purchase": []},
        },
        headers={"X-PAYMENT": "proof-delta1-hardware"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 806.89,
        "rules_applied": [],
    }


def test_usdc_asset_constant_is_exact_contract_string():
    # Anti-CF7c regression pin (Plan 40 S1): exact literal, not a derivation.
    from seller_api.main import USDC_ASSET

    assert USDC_ASSET == "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    assert USDC_ASSET != "0x036CbD53842c5426634e7929541eC2318f3dCF7c"


def test_payment_requirements_extra_is_fresh_per_call():
    from seller_api.main import USDC_ASSET, payment_requirements_for

    first = payment_requirements_for("aggregator_coupons", TEST_SELLER)
    assert first.asset == USDC_ASSET
    assert first.extra == {"name": "USDC", "version": "2"}
    first.extra["name"] = "BROKEN"
    second = payment_requirements_for("aggregator_coupons", TEST_SELLER)
    assert second.extra == {"name": "USDC", "version": "2"}


def test_offers_currency_usdc_and_no_asset_field():
    client, _fake, _store = build_client()
    body = client.get("/offers").json()
    assert body["currency"] == "USDC"
    assert "asset" not in body
