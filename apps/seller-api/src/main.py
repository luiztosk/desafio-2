"""apps/seller-api — x402 seller API (Shopping track).

Routes:
  GET  /offers                     free, lists the 3 paid routes + prices
  GET  /agregador/cupons           x402 0.01 USDC
  POST /loja/cupons/aplicaveis     x402 0.03 USDC
  POST /entregas/cotacoes          x402 0.02 USDC

Paid routes return HTTP 402 with a `PaymentRequired` body when no valid
`X-PAYMENT` header is present, and the resource when payment verifies.

The paid routes are deliberately dumb: deterministic data. All x402/crypto
complexity (KMS signer + CDP facilitator on Base Sepolia) lives on the buyer
side.
"""

import os
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Header, Request, status
from fastapi.responses import JSONResponse

from x402 import PaymentRequired, PaymentRequirements

# ---------------------------------------------------------------------------
# Configuration (env / Secrets Manager in prod; defaults for local smoke tests)
# ---------------------------------------------------------------------------
SELLER_ADDRESS = os.getenv("SELLER_ADDRESS", "0x" + "00" * 20)
# Base Sepolia CAIP-2 network identifier
NETWORK = "eip155:8453"
USDC_DECIMALS = 6

USDC = "USDC"  # asset identifier; in prod this is the USDC contract address


def amount_smallest_unit(usdc: Decimal) -> str:
    return str(int(usdc * Decimal(10**USDC_DECIMALS)))


# ---------------------------------------------------------------------------
# Published prices (from /offers). Same values the buyer's BudgetGuard uses.
# ---------------------------------------------------------------------------
ROUTE_PRICES = {
    "aggregator_coupons": Decimal("0.01"),
    "store_applicable_coupons": Decimal("0.03"),
    "shipping_quotes": Decimal("0.02"),
}


def payment_requirements_for(route_name: str) -> list[PaymentRequirements]:
    usdc = ROUTE_PRICES[route_name]
    return [
        PaymentRequirements(
            scheme="exact",
            network=NETWORK,
            asset=USDC,
            amount=amount_smallest_unit(usdc),
            pay_to=SELLER_ADDRESS,
            max_timeout_seconds=3600,
        )
    ]


# ---------------------------------------------------------------------------
# Deterministic "resource" data returned after payment (sim_data mirror)
# ---------------------------------------------------------------------------
AGGREGATOR_COUPONS = [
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
]

SHIPPING_OPTIONS = {
    "china_store": [
        {"method": "standard", "cost": 5.00, "eta_days": 15},
        {"method": "express", "cost": 12.00, "eta_days": 3},
    ],
    "libre_store": [
        {"method": "standard", "cost": 8.00, "eta_days": 7},
        {"method": "express", "cost": 15.00, "eta_days": 2},
    ],
    "mara_stores": [
        {"method": "standard", "cost": 0.00, "eta_days": 5},
        {"method": "express", "cost": 6.00, "eta_days": 2},
    ],
}


# ---------------------------------------------------------------------------
# Payment verification (pluggable). Real impl recovers the payload via KMS +
# settles through the CDP facilitator on Base Sepolia.
# ---------------------------------------------------------------------------
class PaymentVerifier:
    def __init__(self, verify_fn=None) -> None:
        self._verify = verify_fn or self._default_verify

    def _default_verify(self, payload: str) -> bool:
        """Local smoke-test fallback: accept any non-empty payload."""
        return bool(payload and payload.strip())

    def verify(self, x_payment: str | None) -> bool:
        if not x_payment:
            return False
        return self._verify(x_payment)


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="desafio-2 seller-api", version="0.1.0")
verifier = PaymentVerifier()


def x402_response(route_name: str) -> JSONResponse:
    body = PaymentRequired(
        x402_version=2,
        error="Payment required",
        accepts=payment_requirements_for(route_name),
        extensions={"seller": SELLER_ADDRESS, "network": NETWORK},
    )
    return JSONResponse(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        content=body.model_dump(mode="json"),
    )


@app.get("/offers", tags=["free"])
def list_offers() -> dict[str, Any]:
    return {
        "routes": [
            {"route": "/agregador/cupons", "price_usdc": 0.01},
            {"route": "/loja/cupons/aplicaveis", "price_usdc": 0.03},
            {"route": "/entregas/cotacoes", "price_usdc": 0.02},
        ],
        "currency": USDC,
        "network": NETWORK,
        "seller": SELLER_ADDRESS,
    }


@app.get("/agregador/cupons", tags=["paid"])
async def aggregator_coupons(x_payment: str | None = Header(default=None)):
    if not verifier.verify(x_payment):
        return x402_response("aggregator_coupons")
    return {"coupons": AGGREGATOR_COUPONS}


@app.post("/loja/cupons/aplicaveis", tags=["paid"])
async def store_applicable_coupons(
    request: Request, x_payment: str | None = Header(default=None)
):
    if not verifier.verify(x_payment):
        return x402_response("store_applicable_coupons")
    body = await request.json()
    store = body.get("store", "")
    cart = body.get("cart", [])
    customer_profile = body.get("customer_profile", {})
    best_coupon = None
    subtotal = 200.0  # fone-xyz reference price
    for coupon in AGGREGATOR_COUPONS:
        if coupon["store"] != store:
            continue
        if coupon["first_purchase_only"] and store not in customer_profile.get(
            "first_purchase", []
        ):
            continue
        best_coupon = coupon["code"]
        subtotal = round(subtotal * (1 - coupon["discount_pct"] / 100), 2)
        break
    return {
        "best_coupon": best_coupon,
        "subtotal_after_discount": subtotal,
        "rules_applied": ["first_purchase"] if best_coupon else [],
    }


@app.post("/entregas/cotacoes", tags=["paid"])
async def shipping_quotes(
    request: Request, x_payment: str | None = Header(default=None)
):
    if not verifier.verify(x_payment):
        return x402_response("shipping_quotes")
    body = await request.json()
    store = body.get("store", "")
    postal_code = body.get("postal_code", "")
    cart = body.get("cart", [])
    options = SHIPPING_OPTIONS.get(store, [])
    return {"store": store, "postal_code": postal_code, "options": options}
