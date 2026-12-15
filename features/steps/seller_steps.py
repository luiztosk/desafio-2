"""Step definitions for the bound scenarios of
features/005-x402_seller_and_signer.feature (Plan 18 slice 4.3b).

Bound scenarios: ACC-027, ACC-029, ACC-030 (incl. the DELTA-1 freeze
amendment to ACC-030). The app under test is built through
``seller_api.main.create_app`` with a scripted fake facilitator mirroring
apps/seller-api/tests/conftest.py (paid proof = any non-empty string the
fake accepts); no network is contacted. Background steps pin the frozen
network/asset/price premises from the feature file itself.

The ACC-029 given "the customer profile records first purchase at
{store}" is textually identical to the oracle step, so it is reused
from oracle_steps (shared ``oracle_ctx`` profile) rather than
redefined; ACC-030's "records no first purchase at {store}" given
writes the same shared profile.
"""

from dataclasses import dataclass, field
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pytest_bdd import given, then, when
from pytest_bdd.parsers import parse
from x402 import PaymentRequirements
from x402.http import decode_payment_required_header

from seller_api import main as seller_main
from seller_api.main import (
    InMemoryReplayStore,
    SettleResult,
    VerifyResult,
    create_app,
    payment_requirements_for,
)
from sim_data.catalog import CATALOG

TEST_SELLER = "0x" + "11" * 20


@dataclass
class FakeFacilitator:
    """Scripted facilitator double (mirrors the seller-api test fake)."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    verify_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)
    settle_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        self.verify_calls.append((payload, requirements))
        returned = (
            self.verify_requirements
            if self.verify_requirements is not None
            else requirements
        )
        return VerifyResult(
            is_valid=self.verify_valid,
            requirements=returned,
            invalid_reason=None if self.verify_valid else "forged_proof",
        )

    def settle(self, payload: str, requirements: PaymentRequirements) -> SettleResult:
        self.settle_calls.append((payload, requirements))
        return SettleResult(success=True, response_header=None, error_reason=None)


@dataclass
class SellerContext:
    fake: FakeFacilitator = field(default_factory=FakeFacilitator)
    client: TestClient | None = None
    cart: list = field(default_factory=list)
    route: str | None = None
    response: object | None = None
    seller: str = TEST_SELLER
    expected_price: float | None = None

    def __post_init__(self):
        app = create_app(
            seller_address=self.seller,
            facilitator=self.fake,
            replay_store=InMemoryReplayStore(),
        )
        self.client = TestClient(app)


@pytest.fixture
def seller_ctx():
    return SellerContext()


# --- Background premises (frozen in the feature file) ---


@given(
    parse(
        "the seller network is {network}, the asset is the Base Sepolia USDC "
        "contract {asset} and the offers currency is {currency}, and the seller "
        "address is configured"
    )
)
def seller_network_premise(seller_ctx, network, asset, currency):
    assert network == seller_main.NETWORK == "eip155:84532"
    assert asset == seller_main.USDC_ASSET
    assert currency == seller_main.USDC == "USDC"
    assert seller_ctx.seller == TEST_SELLER


@given(
    parse(
        "published prices are {agg} for /agregador/cupons, {applicable} for "
        "/loja/cupons/aplicaveis and {shipping} for /entregas/cotacoes"
    ),
    converters={"agg": Decimal, "applicable": Decimal, "shipping": Decimal},
)
def published_prices_premise(seller_ctx, agg, applicable, shipping):
    assert seller_main.ROUTE_PRICES["aggregator_coupons"] == agg
    assert seller_main.ROUTE_PRICES["store_applicable_coupons"] == applicable
    assert seller_main.ROUTE_PRICES["shipping_quotes"] == shipping


# --- ACC-026: unpaid paid routes return 402 terms matching published offers ---


@when(parse("an unauthenticated client calls {route} without an X-PAYMENT header"))
def unauthenticated_client_calls_route(seller_ctx, route):
    seller_ctx.route = route
    if route == "/agregador/cupons":
        seller_ctx.response = seller_ctx.client.get(route)
    elif route in ("/loja/cupons/aplicaveis", "/entregas/cotacoes"):
        seller_ctx.response = seller_ctx.client.post(route, json={})
    else:  # pragma: no cover - frozen examples name only the three routes
        raise AssertionError(f"unexpected ACC-026 route: {route}")


@then(parse("the response is HTTP 402 with x402 version 2 and error {error}"))
def response_is_402_with_x402_version_and_error(seller_ctx, error):
    assert seller_ctx.response.status_code == 402, seller_ctx.response.text
    body = seller_ctx.response.json()
    assert body["x402Version"] == 2
    assert body["error"] == error.strip('"')
    assert seller_ctx.fake.verify_calls == []
    assert seller_ctx.fake.settle_calls == []


@then(
    parse(
        "the accepts entry has scheme exact, network {network}, asset {asset}, "
        "amount {amount} and pay_to the seller address and extra with name "
        "{extra_name} and version {extra_version}"
    )
)
def accepts_entry_has_exact_terms(
    seller_ctx, network, asset, amount, extra_name, extra_version
):
    body = seller_ctx.response.json()
    assert len(body["accepts"]) == 1
    accept = body["accepts"][0]
    assert accept["scheme"] == "exact"
    assert accept["network"] == network
    assert accept["asset"] == asset == seller_main.USDC_ASSET
    assert accept["amount"] == str(amount)
    assert accept["payTo"] == seller_ctx.seller == TEST_SELLER
    assert accept["extra"] == {"name": extra_name, "version": extra_version}
    decoded = decode_payment_required_header(
        seller_ctx.response.headers["payment-required"]
    )
    assert decoded.model_dump(mode="json") == body


# --- ACC-027: paid routes return their resource after verified payment ---


@when(
    parse(
        "a client whose X-PAYMENT proof the facilitator verified for this "
        "route's exact amount, asset, network and recipient calls {route}"
    )
)
def verified_client_calls_route(seller_ctx, route):
    seller_ctx.route = route
    if route == "/agregador/cupons":
        seller_ctx.response = seller_ctx.client.get(
            route, headers={"X-PAYMENT": "bdd-proof-aggregator"}
        )
    elif route == "/loja/cupons/aplicaveis":
        seller_ctx.response = seller_ctx.client.post(
            route,
            json={
                "store": "libre_store",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
                "customer_profile": {"first_purchase": ["libre_store"]},
            },
            headers={"X-PAYMENT": "bdd-proof-applicable"},
        )
    elif route == "/entregas/cotacoes":
        seller_ctx.response = seller_ctx.client.post(
            route,
            json={
                "store": "libre_store",
                "postal_code": "01310-000",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            headers={"X-PAYMENT": "bdd-proof-shipping"},
        )
    else:  # pragma: no cover - frozen examples name only the three routes
        raise AssertionError(f"unexpected ACC-027 route: {route}")


def _assert_paid_once(seller_ctx, route_name):
    expected = payment_requirements_for(route_name, TEST_SELLER)
    assert len(seller_ctx.fake.verify_calls) == 1
    assert len(seller_ctx.fake.settle_calls) == 1
    _payload, seen = seller_ctx.fake.verify_calls[0]
    assert seen.amount == expected.amount
    assert seen.asset == expected.asset == seller_main.USDC_ASSET
    assert seen.network == expected.network == "eip155:84532"
    assert seen.pay_to == expected.pay_to == TEST_SELLER
    assert seen.scheme == expected.scheme == "exact"
    assert seen.extra == expected.extra


@then(parse("the response is 200 with the {resource}"))
def response_is_200_with_resource(seller_ctx, resource):
    assert seller_ctx.response.status_code == 200, seller_ctx.response.text
    body = seller_ctx.response.json()
    if resource.startswith("coupon list"):
        _assert_paid_once(seller_ctx, "aggregator_coupons")
        assert body == {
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
    elif resource.startswith("best_coupon"):
        _assert_paid_once(seller_ctx, "store_applicable_coupons")
        assert body == {
            "best_coupon": "PRIMEIRA30",
            "subtotal_after_discount": 163.81,
            "rules_applied": ["first_purchase"],
        }
    elif resource.startswith("shipping options"):
        _assert_paid_once(seller_ctx, "shipping_quotes")
        assert body == {
            "store": "libre_store",
            "postal_code": "01310-000",
            "options": [
                {"method": "standard", "cost": 15.55, "eta_days": 7},
                {"method": "express", "cost": 15.55, "eta_days": 2},
            ],
        }
    else:  # pragma: no cover - frozen examples name only these resources
        raise AssertionError(f"unexpected ACC-027 resource: {resource}")


# --- ACC-029 / ACC-030 (DELTA-1): applicable coupons ---


@given(
    parse("a cart with one {product_id} whose price is {price} BRL"),
    converters={"price": float},
)
def cart_with_one_product(seller_ctx, product_id, price):
    # Per-store pricing: the store is only known at payment time, so the
    # price premise is asserted inside buyer_pays_applicable.
    seller_ctx.expected_price = price
    seller_ctx.cart = [{"product_id": product_id, "qty": 1}]


@given(parse("the customer profile records no first purchase at {store}"))
def no_first_purchase_at_store(seller_ctx, oracle_ctx, store):
    oracle_ctx.customer_profile = {"first_purchase": []}


@when(parse("the buyer pays for POST /loja/cupons/aplicaveis for {store}"))
def buyer_pays_applicable(seller_ctx, oracle_ctx, store):
    product_id = seller_ctx.cart[0]["product_id"]
    assert CATALOG[product_id]["prices_by_store"][store] == seller_ctx.expected_price
    seller_ctx.response = seller_ctx.client.post(
        "/loja/cupons/aplicaveis",
        json={
            "store": store,
            "cart": seller_ctx.cart,
            "customer_profile": oracle_ctx.customer_profile,
        },
        headers={"X-PAYMENT": "bdd-proof-applicable-cart"},
    )


@then(
    parse(
        "the best coupon is {best_coupon} and the subtotal after discount is "
        "{subtotal} BRL"
    ),
    converters={"subtotal": float},
)
def best_coupon_and_subtotal(seller_ctx, best_coupon, subtotal):
    expected_coupon = None if best_coupon == "null" else best_coupon
    assert seller_ctx.response.status_code == 200, seller_ctx.response.text
    expected_rules = ["first_purchase"] if expected_coupon == "PRIMEIRA30" else []
    assert seller_ctx.response.json() == {
        "best_coupon": expected_coupon,
        "subtotal_after_discount": subtotal,
        "rules_applied": expected_rules,
    }
    assert len(seller_ctx.fake.verify_calls) == 1
    assert len(seller_ctx.fake.settle_calls) == 1
