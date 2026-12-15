"""Root mirror mutation-hardening tests for the seller DynamoDB seam (Plan 34).

The mutmut runner collects only root ``tests/`` (its ``mutants/`` copy holds
``src/`` + root ``tests/``), so this file mirrors
``apps/seller-api/tests/test_dynamo_catalog.py`` over the same public seams
with identical assertion strength — inlined the way
``tests/test_seller_hardening.py`` inlines its fakes: no ``conftest``
import, self-contained ``FakeFacilitator``/``build_client`` equivalents, and
``seller_api.main`` imports. The fake is a hand-written duck-typed
resource (Plan 37 S1): fake Tables with bound names and a plain
get_item/scan surface, native-shaped items (Decimal numerics, plain
strings/lists/bools) seeded from the sim-data records, with the
``category`` attribute omitted entirely for the coupons whose sim-data
category is ``None`` (Plan 25 D2). Zero network/AWS: every app is built
through the ``create_app`` seam. A final section pins seams the HTTP legs
alone leave masked (direct resolver/predicate units, scan-response edges).
"""

import os
import subprocess
import sys
import textwrap
import types
from dataclasses import dataclass, field
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from x402 import PaymentRequirements

from seller_api import main as main_module
from seller_api.main import (
    DynamoCatalogSource,
    InMemoryReplayStore,
    SettleResult,
    SimDataCatalogSource,
    VerifyResult,
    create_app,
)
from sim_data.catalog import CATALOG
from sim_data.coupons import COUPON_DB

# Inlined equivalents of apps/seller-api/tests/conftest.py (root-collection
# mirror; the apps suite keeps importing its own conftest).
TEST_SELLER = "0x" + "11" * 20


@dataclass
class FakeFacilitator:
    """Scripted ``FacilitatorPort`` double recording every call."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    verify_exc: Exception | None = None
    settle_success: bool = True
    settle_header: str | None = None
    settle_exc: Exception | None = None
    verify_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)
    settle_calls: list[tuple[str, PaymentRequirements]] = field(default_factory=list)

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        self.verify_calls.append((payload, requirements))
        if self.verify_exc is not None:
            raise self.verify_exc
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
        if self.settle_exc is not None:
            raise self.settle_exc
        return SettleResult(
            success=self.settle_success,
            response_header=self.settle_header if self.settle_success else None,
            error_reason=None if self.settle_success else "settle_failed",
        )


def build_client(fake: FakeFacilitator | None = None):
    """Return (client, fake, replay_store) wired through the injection seam."""
    fake = fake if fake is not None else FakeFacilitator()
    store = InMemoryReplayStore()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=store,
    )
    return TestClient(app), fake, store


AGGREGATOR = "/agregador/cupons"
APPLICABLE = "/loja/cupons/aplicaveis"
SHIPPING = "/entregas/cotacoes"

SORTED_CODES = [
    "AUDIO40",
    "BLACK20",
    "CASA20",
    "CELULAR35",
    "DESCONTO20",
    "ELETRO10",
    "GAMER10",
    "JOGO20",
    "PRIMEIRA30",
    "SETUP25",
    "SMART5",
    "SOFT10",
    "TECH25",
]
INSERTION_CODES = [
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

_counter = 0


def _proof() -> str:
    global _counter
    _counter += 1
    return f"proof-dynamo-{_counter}"


@pytest.fixture(autouse=True)
def _clean_catalog_env(monkeypatch):
    for name in (
        "SELLER_CATALOG_BACKEND",
        "DYNAMODB_PRODUCT_CATALOG_TABLE",
        "DYNAMODB_COUPONS_TABLE",
    ):
        monkeypatch.delenv(name, raising=False)


def _product_item(product_id: str, record: dict) -> dict:
    return {
        "product_id": product_id,
        "name": record["name"],
        "brand": record["brand"],
        "prices_by_store": {
            store: Decimal(str(price))
            for store, price in record["prices_by_store"].items()
        },
        "weight_kg": Decimal(str(record["weight_kg"])),
        "category": record["category"],
        "keywords": list(record.get("keywords") or []),
    }


def _coupon_item(code: str, record: dict) -> dict:
    item = {
        "coupon_code": code,
        "store": record["store"],
        "discount_pct": Decimal(str(record["discount_pct"])),
        "first_purchase_only": record["first_purchase_only"],
        "min_total_brl": Decimal(str(record["min_total_brl"])),
    }
    if record["category"] is not None:
        item["category"] = record["category"]
    return item


class FakeDynamoTable:
    """Bound-name fake resource Table with plain get_item/scan surface."""

    def __init__(self, name, resource):
        self.name = name
        self._resource = resource

    def get_item(self, *, Key, ConsistentRead):
        self._resource.get_item_calls.append(
            {"Key": dict(Key), "ConsistentRead": ConsistentRead}
        )
        item = self._resource._products.get(Key["product_id"])
        return {"Item": dict(item)} if item is not None else {}

    def scan(self, *, ConsistentRead, **kwargs):
        exclusive_start_key = kwargs.get("ExclusiveStartKey")
        resource = self._resource
        resource.scan_calls.append(
            {
                "ConsistentRead": ConsistentRead,
                "ExclusiveStartKey": exclusive_start_key,
                "has_exclusive_start_key": "ExclusiveStartKey" in kwargs,
                "kwarg_names": set(kwargs),
            }
        )
        if len(resource.scan_calls) > 20:
            raise AssertionError("scan pagination did not terminate")
        coupons = resource._coupons
        if resource._page_size is None:
            start = 0
            if exclusive_start_key is not None:
                codes = [item["coupon_code"] for item in coupons]
                start = codes.index(exclusive_start_key["coupon_code"]) + 1
            return {"Items": [dict(item) for item in coupons[start:]]}
        start = 0
        if exclusive_start_key is not None:
            codes = [item["coupon_code"] for item in coupons]
            start = codes.index(exclusive_start_key["coupon_code"]) + 1
        page = coupons[start : start + resource._page_size]
        response = {"Items": [dict(item) for item in page]}
        if start + resource._page_size < len(coupons):
            response["LastEvaluatedKey"] = {"coupon_code": page[-1]["coupon_code"]}
        return response


class FakeDynamoResource:
    """Fake boto3 resource recording ``.Table(name)`` and aggregating calls."""

    def __init__(self, products=None, coupons=None, page_size=None):
        self._products = (
            {pid: _product_item(pid, rec) for pid, rec in CATALOG.items()}
            if products is None
            else products
        )
        self._coupons = (
            [_coupon_item(code, rec) for code, rec in COUPON_DB.items()]
            if coupons is None
            else coupons
        )
        self._page_size = page_size
        self.get_item_calls: list[dict] = []
        self.scan_calls: list[dict] = []
        self.table_names: list[str] = []
        self._tables: dict[str, FakeDynamoTable] = {}

    def Table(self, name):
        self.table_names.append(name)
        if name not in self._tables:
            self._tables[name] = FakeDynamoTable(name, self)
        return self._tables[name]


def build_dynamo_client(fake=None, dynamo=None, **create_kwargs):
    fake = fake if fake is not None else FakeFacilitator()
    dynamo = dynamo if dynamo is not None else FakeDynamoResource()
    create_kwargs.setdefault("catalog_backend", "dynamo")
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
        dynamo_resource=dynamo,
        **create_kwargs,
    )
    return TestClient(app), fake, dynamo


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
# D7.1 Backend resolution: param/env/default, fail-fast rows
# ---------------------------------------------------------------------------
def test_backend_param_dynamo_serves_sorted_aggregator():
    client, _fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES
    assert dynamo.scan_calls


def test_backend_env_dynamo_serves_sorted_aggregator(monkeypatch):
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "dynamo")
    fake = FakeFacilitator()
    dynamo = FakeDynamoResource()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
        dynamo_resource=dynamo,
    )
    client = TestClient(app)

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES


def test_backend_param_simdata_overrides_env_dynamo(monkeypatch):
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "dynamo")
    fake = FakeFacilitator()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
        catalog_backend="simdata",
    )
    client = TestClient(app)

    aggregator = _get_aggregator(client)
    applicable = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], ["libre_store"]
    )

    assert _codes(aggregator) == INSERTION_CODES
    assert applicable.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 163.81,
        "rules_applied": ["first_purchase"],
    }


def test_backend_param_dynamo_overrides_unknown_env(monkeypatch):
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "bogus-env-value")
    client, _fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES
    assert dynamo.scan_calls


def test_backend_unset_defaults_simdata_legacy_insertion_and_tie():
    client, _fake, _store = build_client()

    aggregator = _get_aggregator(client)
    applicable = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], ["libre_store"]
    )

    assert _codes(aggregator) == INSERTION_CODES
    assert applicable.json()["best_coupon"] == "PRIMEIRA30"
    assert applicable.json()["rules_applied"] == ["first_purchase"]


def test_backend_param_simdata_legacy_with_table_params_inert():
    fake = FakeFacilitator()
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=fake,
        replay_store=InMemoryReplayStore(),
        catalog_backend="simdata",
        product_catalog_table="unused-products",
        coupons_table="unused-coupons",
    )
    client = TestClient(app)

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == INSERTION_CODES


def test_unknown_backend_param_raises_valueerror_containing_value():
    with pytest.raises(ValueError, match="bogus-backend"):
        create_app(catalog_backend="bogus-backend", facilitator=FakeFacilitator())


def test_unknown_backend_env_raises_valueerror_containing_value(monkeypatch):
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "dynamo-typo")
    with pytest.raises(ValueError, match="dynamo-typo"):
        create_app(facilitator=FakeFacilitator())


def test_empty_backend_env_treated_as_unset_simdata(monkeypatch):
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "")
    app = create_app(seller_address=TEST_SELLER, facilitator=FakeFacilitator())
    client = TestClient(app)

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == INSERTION_CODES


@pytest.mark.parametrize(
    ("env_value", "param"),
    [
        (None, None),
        (None, "simdata"),
        ("simdata", None),
        ("dynamo", "simdata"),
        ("simdata", "simdata"),
    ],
)
def test_dynamo_resource_without_dynamo_backend_raises(env_value, param, monkeypatch):
    if env_value is not None:
        monkeypatch.setenv("SELLER_CATALOG_BACKEND", env_value)
    kwargs = {} if param is None else {"catalog_backend": param}
    with pytest.raises(ValueError, match="dynamo"):
        create_app(
            facilitator=FakeFacilitator(),
            dynamo_resource=FakeDynamoResource(),
            **kwargs,
        )


def test_empty_table_envs_fall_back_to_default_table_names(monkeypatch):
    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "")
    monkeypatch.setenv("DYNAMODB_COUPONS_TABLE", "")
    client, _fake, dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert set(dynamo.table_names) == {"product-catalog", "coupons"}
    assert dynamo.get_item_calls
    assert dynamo.scan_calls


# ---------------------------------------------------------------------------
# D7.2 Wire pins: GetItem/Scan kwargs, custom tables, pagination
# ---------------------------------------------------------------------------
def test_wire_get_item_and_scan_defaults():
    client, _fake, dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert dynamo.get_item_calls
    assert dynamo.table_names[0] == "product-catalog"
    assert dynamo.get_item_calls[0]["Key"] == {"product_id": "fone-xyz"}
    assert all(call["ConsistentRead"] is True for call in dynamo.get_item_calls)
    assert all("TableName" not in call for call in dynamo.get_item_calls)
    assert dynamo.scan_calls
    assert "coupons" in dynamo.table_names
    assert all("TableName" not in call for call in dynamo.scan_calls)
    assert dynamo.scan_calls[0]["ConsistentRead"] is True
    assert dynamo.scan_calls[0]["has_exclusive_start_key"] is False
    assert dynamo.scan_calls[0]["kwarg_names"] == set()
    assert dynamo.scan_calls[0]["ExclusiveStartKey"] is None


def test_wire_custom_table_names_via_param():
    client, _fake, dynamo = build_dynamo_client(
        product_catalog_table="custom-products", coupons_table="custom-coupons"
    )

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert set(dynamo.table_names) == {"custom-products", "custom-coupons"}
    assert dynamo.get_item_calls
    assert dynamo.scan_calls


def test_wire_custom_table_names_via_env(monkeypatch):
    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "env-products")
    monkeypatch.setenv("DYNAMODB_COUPONS_TABLE", "env-coupons")
    client, _fake, dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert set(dynamo.table_names) == {"env-products", "env-coupons"}
    assert dynamo.get_item_calls
    assert dynamo.scan_calls


def test_wire_table_param_overrides_env(monkeypatch):
    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "env-products")
    monkeypatch.setenv("DYNAMODB_COUPONS_TABLE", "env-coupons")
    client, _fake, dynamo = build_dynamo_client(
        product_catalog_table="param-products", coupons_table="param-coupons"
    )

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert set(dynamo.table_names) == {"param-products", "param-coupons"}
    assert dynamo.get_item_calls
    assert dynamo.scan_calls


def test_scan_pagination_four_pages_all_coupons_sorted():
    dynamo = FakeDynamoResource(page_size=4)
    client, _fake, _dynamo = build_dynamo_client(dynamo=dynamo)

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES
    assert len(dynamo.scan_calls) == 4
    assert dynamo.scan_calls[0]["has_exclusive_start_key"] is False
    assert dynamo.scan_calls[0]["kwarg_names"] == set()
    assert dynamo.scan_calls[1]["kwarg_names"] == {"ExclusiveStartKey"}
    assert dynamo.scan_calls[2]["kwarg_names"] == {"ExclusiveStartKey"}
    assert dynamo.scan_calls[3]["kwarg_names"] == {"ExclusiveStartKey"}
    # The fake scans in COUPON_DB insertion order (source sorts after).
    assert dynamo.scan_calls[1]["ExclusiveStartKey"] == {"coupon_code": "ELETRO10"}
    assert dynamo.scan_calls[2]["ExclusiveStartKey"] == {"coupon_code": "JOGO20"}
    assert dynamo.scan_calls[3]["ExclusiveStartKey"] == {"coupon_code": "AUDIO40"}
    assert all(call["ConsistentRead"] is True for call in dynamo.scan_calls)
    assert dynamo.table_names == ["coupons"]
    assert all("TableName" not in call for call in dynamo.scan_calls)


# ---------------------------------------------------------------------------
# D7.3 Aggregator over dynamo
# ---------------------------------------------------------------------------
def test_aggregator_dynamo_all_coupons_sorted_exact_items():
    client, fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES
    assert response.json()["coupons"][0] == {
        "store": "china_store",
        "code": "AUDIO40",
        "discount_pct": 40.0,
        "valid_until": "2027-12-31",
        "first_purchase_only": False,
    }
    assert response.json()["coupons"][1] == {
        "store": "china_store",
        "code": "BLACK20",
        "discount_pct": 20.0,
        "valid_until": "2027-12-31",
        "first_purchase_only": False,
    }
    # Without product_id the aggregator is scan-only (no GetItem).
    assert dynamo.get_item_calls == []
    assert len(fake.settle_calls) == 1


def test_aggregator_dynamo_product_store_filter_sorted_subsets():
    client, _fake, _dynamo = build_dynamo_client()

    libre_only = _get_aggregator(client, {"product_id": "prod_1004el730"})
    mara_only = _get_aggregator(client, {"product_id": "prod_1007el395"})

    assert _codes(libre_only) == ["CELULAR35", "ELETRO10", "GAMER10", "PRIMEIRA30", "SOFT10"]
    assert _codes(mara_only) == ["CASA20", "DESCONTO20", "JOGO20", "SMART5"]


def test_aggregator_dynamo_unknown_product_paid_200_empty_with_settle():
    client, fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client, {"product_id": "no-such-product"})

    assert response.status_code == 200
    assert response.json() == {"coupons": []}
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1
    assert len(dynamo.get_item_calls) == 1
    assert dynamo.table_names == ["coupons", "product-catalog"]
    assert dynamo.get_item_calls[0]["Key"] == {"product_id": "no-such-product"}


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (None, SORTED_CODES),
        (1, ["AUDIO40"]),
        (2, ["AUDIO40", "BLACK20"]),
        (0, []),
        (100, SORTED_CODES),
    ],
)
def test_aggregator_dynamo_limit_over_sorted_order(limit, expected):
    client, _fake, _dynamo = build_dynamo_client()
    params = {} if limit is None else {"limit": limit}

    response = _get_aggregator(client, params)

    assert response.status_code == 200
    assert _codes(response) == expected


def test_aggregator_dynamo_filter_and_limit_compose_sorted():
    client, _fake, _dynamo = build_dynamo_client()

    response = _get_aggregator(client, {"product_id": "prod_1004el730", "limit": 1})

    assert response.status_code == 200
    assert _codes(response) == ["CELULAR35"]


# ---------------------------------------------------------------------------
# D7.4 Applicable over dynamo (incl. the D3 sorted-tie divergence)
# ---------------------------------------------------------------------------
def test_applicable_dynamo_acc029_cart_prefers_primeira30():
    client, fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], ["libre_store"]
    )

    assert response.status_code == 200
    # catalog-v2: first-purchase preferred on equal pct (PRIMEIRA30
    # replaces the sorted-first ELETRO10 at the same 10%).
    assert response.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 163.81,
        "rules_applied": ["first_purchase"],
    }
    assert len(fake.verify_calls) == 1 and len(fake.settle_calls) == 1


def test_applicable_dynamo_no_first_purchase_eletro10():
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


def test_applicable_dynamo_hardware_only_without_first_purchase_is_null():
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": "prod_2003hw286", "qty": 1}], []
    )

    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 806.89,
        "rules_applied": [],
    }


def test_applicable_dynamo_hardware_with_first_purchase_category_free_wins():
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client,
        "libre_store",
        [{"product_id": "prod_2003hw286", "qty": 1}],
        ["libre_store"],
    )

    # PRIMEIRA30 has no category attribute in the table; the normalized
    # None category makes it eligible for the hardware cart.
    assert response.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 726.20,
        "rules_applied": ["first_purchase"],
    }


def test_applicable_dynamo_empty_cart_no_get_item_scan_still_runs():
    client, _fake, dynamo = build_dynamo_client()

    response = _post_applicable(client, "libre_store", [], ["libre_store"])

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 0.0,
        "rules_applied": [],
    }
    assert dynamo.get_item_calls == []
    assert len(dynamo.scan_calls) == 1


def test_applicable_dynamo_mixed_category_blocks_category_coupon():
    client, _fake, _dynamo = build_dynamo_client()
    mixed = [
        {"product_id": "fone-xyz", "qty": 1},
        {"product_id": "prod_2003hw286", "qty": 1},
    ]

    no_first = _post_applicable(client, "libre_store", mixed, [])
    first = _post_applicable(client, "libre_store", mixed, ["libre_store"])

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
def test_applicable_dynamo_unknown_product_422_pre_settle_no_scan(cart):
    client, fake, dynamo = build_dynamo_client()

    response = _post_applicable(client, "libre_store", cart, ["libre_store"])

    assert response.status_code == 422
    assert response.json() == {"detail": "unknown product_id: no-such-product"}
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []
    assert dynamo.scan_calls == []
    assert dynamo.get_item_calls[-1]["Key"] == {"product_id": "no-such-product"}


# ---------------------------------------------------------------------------
# D7.5 Shipping over a dynamo-fed subtotal (constants unchanged)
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
            "china_store",
            "01310-000",
            [{"product_id": "fone-xyz", "qty": 1}],
            [
                {"method": "standard", "cost": 10.35, "eta_days": 15},
                {"method": "express", "cost": 10.35, "eta_days": 3},
            ],
        ),
        # mara fone-abc at mara 125.04 < 199.00 threshold: flat 20.00.
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "fone-abc", "qty": 1}],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
        # mara below threshold: flat 20.00.
        (
            "mara_stores",
            "01310-000",
            [{"product_id": "prod_4005so418", "qty": 1}],
            [
                {"method": "standard", "cost": 20.00, "eta_days": 5},
                {"method": "express", "cost": 20.00, "eta_days": 2},
            ],
        ),
    ],
)
def test_shipping_dynamo_fed_subtotal_rows(store, postal_code, cart, expected_options):
    client, _fake, dynamo = build_dynamo_client()

    response = _post_shipping(client, store, postal_code, cart)

    assert response.status_code == 200
    assert response.json() == {
        "store": store,
        "postal_code": postal_code,
        "options": expected_options,
    }
    assert dynamo.get_item_calls
    assert dynamo.scan_calls == []


@pytest.mark.parametrize(
    ("store", "postal_code", "cart", "detail"),
    [
        (
            "libre_store",
            "01310-000",
            [{"product_id": "no-such-product", "qty": 1}],
            "unknown product_id: no-such-product",
        ),
        (
            "libre_store",
            "99999-99",
            [{"product_id": "fone-xyz", "qty": 1}],
            "CEP inválido: informe 8 dígitos (ex.: 01310-000)",
        ),
        (
            "mara_stores",
            "99999-99",
            [{"product_id": "fone-xyz", "qty": 1}],
            "CEP inválido: informe 8 dígitos (ex.: 01310-000)",
        ),
    ],
)
def test_shipping_dynamo_unknown_refs_422_without_settlement(
    store, postal_code, cart, detail
):
    client, fake, dynamo = build_dynamo_client()

    response = _post_shipping(client, store, postal_code, cart)

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []
    assert dynamo.scan_calls == []


# ---------------------------------------------------------------------------
# D7.6 Gate order: unpaid/forged never touch the table source
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "route",
    ["aggregator", "applicable", "shipping"],
)
def test_gate_unpaid_dynamo_request_makes_zero_client_calls(route):
    client, fake, dynamo = build_dynamo_client()

    if route == "aggregator":
        response = client.get(AGGREGATOR)
    elif route == "applicable":
        response = client.post(
            APPLICABLE,
            json={
                "store": "libre_store",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
                "customer_profile": {"first_purchase": []},
            },
        )
    else:
        response = client.post(
            SHIPPING,
            json={
                "store": "libre_store",
                "postal_code": "01310-000",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
        )

    assert response.status_code == 402
    assert fake.verify_calls == [] and fake.settle_calls == []
    assert dynamo.get_item_calls == []
    assert dynamo.scan_calls == []


@pytest.mark.parametrize(
    "route",
    ["aggregator", "applicable", "shipping"],
)
def test_gate_forged_proof_dynamo_request_makes_zero_client_calls(route):
    client, fake, dynamo = build_dynamo_client(fake=FakeFacilitator(verify_valid=False))
    headers = {"X-PAYMENT": _proof()}

    if route == "aggregator":
        response = client.get(AGGREGATOR, headers=headers)
    elif route == "applicable":
        response = client.post(
            APPLICABLE,
            json={
                "store": "libre_store",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
                "customer_profile": {"first_purchase": []},
            },
            headers=headers,
        )
    else:
        response = client.post(
            SHIPPING,
            json={
                "store": "libre_store",
                "postal_code": "01310-000",
                "cart": [{"product_id": "fone-xyz", "qty": 1}],
            },
            headers=headers,
        )

    assert response.status_code == 402
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []
    assert dynamo.get_item_calls == []
    assert dynamo.scan_calls == []


# ---------------------------------------------------------------------------
# D7.7 Normalization units + construction laziness
# ---------------------------------------------------------------------------
def test_dynamo_get_product_normalization_types_and_shape():
    source = DynamoCatalogSource(FakeDynamoResource())

    product = source.get_product("fone-xyz")

    assert product is not None
    assert set(product) == {
        "name",
        "brand",
        "prices_by_store",
        "weight_kg",
        "category",
        "keywords",
    }
    assert "price_brl" not in product
    assert "stores" not in product
    assert "product_id" not in product
    assert product["name"] == "Fone XYZ"
    assert product["brand"] == "XYZ"
    assert product["prices_by_store"] == CATALOG["fone-xyz"]["prices_by_store"]
    assert product["prices_by_store"] == {
        "china_store": 175.14,
        "libre_store": 182.01,
        "mara_stores": 216.53,
    }
    assert all(
        type(price) is float for price in product["prices_by_store"].values()
    )
    assert product == CATALOG["fone-xyz"]
    assert list(product) == list(CATALOG["fone-xyz"])
    assert type(product["weight_kg"]) is float
    assert product["weight_kg"] == 0.3
    assert product["category"] == "electronics"


def test_dynamo_get_product_missing_returns_none():
    source = DynamoCatalogSource(FakeDynamoResource())

    assert source.get_product("no-such-product") is None


def test_dynamo_list_coupons_normalization_category_absent_and_types():
    source = DynamoCatalogSource(FakeDynamoResource())

    coupons = source.list_coupons()

    assert list(coupons) == SORTED_CODES
    for code in ("PRIMEIRA30", "DESCONTO20", "BLACK20"):
        assert "category" in coupons[code]
        assert coupons[code]["category"] is None
    assert coupons["ELETRO10"]["category"] == "electronics"
    assert coupons["PRIMEIRA30"]["first_purchase_only"] is True
    assert coupons["BLACK20"]["first_purchase_only"] is False
    for coupon in coupons.values():
        assert type(coupon["discount_pct"]) is float
        assert type(coupon["min_total_brl"]) is float
        assert set(coupon) == {
            "store",
            "discount_pct",
            "first_purchase_only",
            "min_total_brl",
            "category",
        }
    assert coupons["PRIMEIRA30"]["discount_pct"] == 10.0
    assert coupons["PRIMEIRA30"]["min_total_brl"] == 100.0


def test_dynamo_list_coupons_pagination_unit():
    dynamo = FakeDynamoResource(page_size=3)
    source = DynamoCatalogSource(dynamo)

    coupons = source.list_coupons()

    assert list(coupons) == SORTED_CODES
    assert len(dynamo.scan_calls) == 5


def test_dynamo_construction_and_create_app_make_zero_client_calls():
    dynamo = FakeDynamoResource()

    DynamoCatalogSource(dynamo, "product-catalog", "coupons")
    assert dynamo.get_item_calls == [] and dynamo.scan_calls == []
    assert dynamo.table_names == []

    build_dynamo_client(dynamo=dynamo)
    assert dynamo.get_item_calls == [] and dynamo.scan_calls == []
    assert dynamo.table_names == []


def test_lazy_boto3_resource_constructed_once_on_first_read(monkeypatch):
    dynamo = FakeDynamoResource()
    constructions = []

    def _factory(*args, **kwargs):
        constructions.append((args, kwargs))
        return dynamo

    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("DYNAMODB_ENDPOINT_URL", raising=False)
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(resource=_factory))
    source = DynamoCatalogSource(
        None, product_catalog_table="product-catalog", coupons_table="coupons"
    )

    assert constructions == []
    assert source.get_product("fone-xyz")["prices_by_store"]["libre_store"] == 182.01
    assert constructions == [(("dynamodb",), {"region_name": None, "endpoint_url": None})]
    assert list(source.list_coupons()) == SORTED_CODES
    assert constructions == [(("dynamodb",), {"region_name": None, "endpoint_url": None})]
    assert dynamo.table_names == ["product-catalog", "coupons"]


def test_lazy_boto3_resource_passes_env_region_and_endpoint(monkeypatch):
    dynamo = FakeDynamoResource()
    constructions = []

    def _factory(*args, **kwargs):
        constructions.append((args, kwargs))
        return dynamo

    monkeypatch.setenv("AWS_REGION", "sa-east-1")
    monkeypatch.setenv("DYNAMODB_ENDPOINT_URL", "http://localhost:18000")
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(resource=_factory))
    source = DynamoCatalogSource(
        None, product_catalog_table="product-catalog", coupons_table="coupons"
    )

    assert constructions == []
    assert source.get_product("fone-xyz")["prices_by_store"]["libre_store"] == 182.01
    assert constructions == [
        (
            ("dynamodb",),
            {"region_name": "sa-east-1", "endpoint_url": "http://localhost:18000"},
        )
    ]
    assert dynamo.table_names == ["product-catalog"]


def test_lazy_boto3_resource_empty_env_falls_back_to_none(monkeypatch):
    dynamo = FakeDynamoResource()
    constructions = []

    def _factory(*args, **kwargs):
        constructions.append((args, kwargs))
        return dynamo

    monkeypatch.setenv("AWS_REGION", "")
    monkeypatch.setenv("DYNAMODB_ENDPOINT_URL", "")
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(resource=_factory))
    source = DynamoCatalogSource(
        None, product_catalog_table="product-catalog", coupons_table="coupons"
    )

    assert source.get_product("fone-xyz")["prices_by_store"]["libre_store"] == 182.01
    assert constructions == [(("dynamodb",), {"region_name": None, "endpoint_url": None})]


# ---------------------------------------------------------------------------
# D6 default identity: per-call globals + legacy 4-arg selection spy
# ---------------------------------------------------------------------------
def test_default_simdata_reads_globals_per_call_after_construction(monkeypatch):
    client, _fake, _store = build_client()
    monkeypatch.setitem(
        main_module.COUPON_DB,
        "TESTHIGH50",
        {
            "store": "libre_store",
            "discount_pct": 50.0,
            "min_total_brl": 0.0,
            "category": None,
            "first_purchase_only": False,
        },
    )

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.json() == {
        "best_coupon": "TESTHIGH50",
        "subtotal_after_discount": 91.0,
        "rules_applied": [],
    }

    monkeypatch.setitem(
        main_module.CATALOG["fone-xyz"]["prices_by_store"], "libre_store", 33.337
    )
    discounted = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert discounted.json()["subtotal_after_discount"] == 16.67


def test_default_simdata_applicable_keeps_legacy_four_arg_select_call(monkeypatch):
    seen = {}
    real_select = main_module._select_best_coupon

    def spy(store, subtotal, cart, first_purchase_stores):
        seen["args"] = (store, subtotal, cart, first_purchase_stores)
        return real_select(store, subtotal, cart, first_purchase_stores)

    monkeypatch.setattr(main_module, "_select_best_coupon", spy)
    client, _fake, _store = build_client()

    response = _post_applicable(
        client,
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        [],
    )

    assert response.status_code == 200
    assert response.json()["best_coupon"] == "ELETRO10"
    assert seen["args"] == (
        "libre_store",
        182.01,
        [{"product_id": "fone-xyz", "qty": 1}],
        [],
    )


# ---------------------------------------------------------------------------
# D7.8 Import isolation (Plan 27 N3 spirit, subprocess)
# ---------------------------------------------------------------------------
def test_import_and_dynamo_app_need_no_boto3_at_import_or_read():
    script = textwrap.dedent(
        """\
        import sys
        from decimal import Decimal

        from fastapi.testclient import TestClient

        from seller_api.main import (
            InMemoryReplayStore,
            SettleResult,
            VerifyResult,
            create_app,
        )

        class FakeFacilitator:
            def verify(self, payload, requirements):
                return VerifyResult(is_valid=True, requirements=requirements)

            def settle(self, payload, requirements):
                return SettleResult(success=True)

        class FakeTable:
            def get_item(self, **kwargs):
                return {}

            def scan(self, **kwargs):
                return {"Items": [{
                    "coupon_code": "BLACK20",
                    "store": "china_store",
                    "discount_pct": Decimal("20.00"),
                    "first_purchase_only": False,
                    "min_total_brl": Decimal("300.00"),
                }]}

        class FakeResource:
            def Table(self, name):
                return FakeTable()

        app = create_app(
            seller_address="0x" + "11" * 20,
            facilitator=FakeFacilitator(),
            replay_store=InMemoryReplayStore(),
            catalog_backend="dynamo",
            dynamo_resource=FakeResource(),
        )
        client = TestClient(app)
        response = client.get("/agregador/cupons", headers={"X-PAYMENT": "proof-1"})
        assert response.status_code == 200, response.text
        assert [c["code"] for c in response.json()["coupons"]] == ["BLACK20"]
        assert "boto3" not in sys.modules
        assert "botocore" not in sys.modules
        print("isolation-ok")
        """
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("AWS_")
        and key
        not in {
            "SELLER_CATALOG_BACKEND",
            "DYNAMODB_PRODUCT_CATALOG_TABLE",
            "DYNAMODB_COUPONS_TABLE",
        }
    }
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "isolation-ok" in result.stdout


# ---------------------------------------------------------------------------
# D7.9 Exhaustive pins: seams the HTTP legs above leave masked.
# Direct resolver/predicate/subtotal units, scan-response edges, ordering
# and boundary rows over the dynamo source. Same public seams, same fake.
# ---------------------------------------------------------------------------
def test_aggregator_dynamo_exact_full_items_sorted():
    client, _fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client)

    assert response.status_code == 200
    assert response.json() == {
        "coupons": [
            {
                "store": "china_store",
                "code": "AUDIO40",
                "discount_pct": 40.0,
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
                "store": "mara_stores",
                "code": "CASA20",
                "discount_pct": 20.0,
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
                "store": "mara_stores",
                "code": "DESCONTO20",
                "discount_pct": 15.0,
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
                "store": "mara_stores",
                "code": "JOGO20",
                "discount_pct": 20.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": False,
            },
            {
                "store": "libre_store",
                "code": "PRIMEIRA30",
                "discount_pct": 10.0,
                "valid_until": "2027-12-31",
                "first_purchase_only": True,
            },
            {
                "store": "china_store",
                "code": "SETUP25",
                "discount_pct": 25.0,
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
            {
                "store": "libre_store",
                "code": "SOFT10",
                "discount_pct": 10.0,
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
        ]
    }
    assert dynamo.get_item_calls == []


def test_aggregator_dynamo_empty_product_id_filters_to_empty():
    client, fake, dynamo = build_dynamo_client()

    response = _get_aggregator(client, {"product_id": ""})

    assert response.status_code == 200
    assert response.json() == {"coupons": []}
    assert len(dynamo.get_item_calls) == 1
    assert dynamo.get_item_calls[0]["Key"] == {"product_id": ""}
    assert len(fake.settle_calls) == 1


def test_aggregator_dynamo_empty_limit_string_falls_back_to_cap():
    client, _fake, _dynamo = build_dynamo_client()

    response = _get_aggregator(client, {"limit": ""})

    assert response.status_code == 200
    assert _codes(response) == SORTED_CODES


def test_applicable_dynamo_exact_min_boundary_desconto20():
    # Re-pinned per-store: mara fone-xyz 216.53 >= DESCONTO20 min 200 -> 184.05.
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "mara_stores", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "DESCONTO20",
        "subtotal_after_discount": 184.05,
        "rules_applied": [],
    }


def test_applicable_dynamo_cart_without_qty_defaults_to_one():
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(client, "libre_store", [{"product_id": "fone-xyz"}], [])

    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


def test_applicable_dynamo_string_qty_multiplies_price():
    client, _fake, _dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "china_store", [{"product_id": "fone-xyz", "qty": "2"}], []
    )

    assert response.json() == {
        "best_coupon": "BLACK20",
        "subtotal_after_discount": 280.22,
        "rules_applied": [],
    }


def test_applicable_dynamo_first_purchase_none_profile_treated_empty():
    client, _fake, _dynamo = build_dynamo_client()

    response = client.post(
        APPLICABLE,
        json={
            "store": "libre_store",
            "cart": [{"product_id": "fone-xyz", "qty": 1}],
            "customer_profile": {"first_purchase": None},
        },
        headers={"X-PAYMENT": _proof()},
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": "ELETRO10",
        "subtotal_after_discount": 163.81,
        "rules_applied": [],
    }


def test_applicable_dynamo_unhashable_product_id_422_no_get_item():
    client, fake, dynamo = build_dynamo_client()

    response = _post_applicable(
        client, "libre_store", [{"product_id": ["x"], "qty": 1}], ["libre_store"]
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "unknown product_id: ['x']"}
    assert dynamo.get_item_calls == []
    assert dynamo.scan_calls == []
    assert fake.settle_calls == []


def test_applicable_dynamo_rounding_two_decimals_custom_prices():
    def _client_with_price(price):
        record = {
            **CATALOG["fone-xyz"],
            "prices_by_store": {
                **CATALOG["fone-xyz"]["prices_by_store"],
                "libre_store": price,
            },
        }
        dynamo = FakeDynamoResource(
            products={"fone-xyz": _product_item("fone-xyz", record)}
        )
        client, _fake, _dynamo = build_dynamo_client(dynamo=dynamo)
        return client

    discounted = _post_applicable(
        _client_with_price(199.99),
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )
    # catalog-v2: first-purchase preferred on equal pct (D3 tie-break).
    assert discounted.json() == {
        "best_coupon": "PRIMEIRA30",
        "subtotal_after_discount": 179.99,
        "rules_applied": ["first_purchase"],
    }

    below_min = _post_applicable(
        _client_with_price(33.337),
        "libre_store",
        [{"product_id": "fone-xyz", "qty": 1}],
        [],
    )
    assert below_min.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 33.34,
        "rules_applied": [],
    }


def _empty_category_coupon_item() -> dict:
    return {
        "coupon_code": "TESTEMPTYCAT",
        "store": "libre_store",
        "discount_pct": Decimal(90),
        "first_purchase_only": False,
        "min_total_brl": Decimal(0),
        "category": "",
    }


def test_applicable_dynamo_empty_string_category_never_matches():
    dynamo = FakeDynamoResource(coupons=[_empty_category_coupon_item()])
    client, _fake, _dynamo = build_dynamo_client(dynamo=dynamo)

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 182.01,
        "rules_applied": [],
    }

    source = DynamoCatalogSource(
        FakeDynamoResource(coupons=[_empty_category_coupon_item()])
    )
    coupons = source.list_coupons()
    assert coupons["TESTEMPTYCAT"]["category"] == ""
    assert type(coupons["TESTEMPTYCAT"]["category"]) is str


def test_list_coupons_scan_response_without_items_key_returns_empty():
    calls = []

    class NoItemsTable:
        def scan(self, **kwargs):
            calls.append(kwargs)
            if len(calls) > 5:
                raise AssertionError("scan pagination did not terminate")
            return {}

    class NoItemsResource:
        def Table(self, name):
            return NoItemsTable()

    source = DynamoCatalogSource(NoItemsResource())

    assert source.list_coupons() == {}
    assert calls == [{"ConsistentRead": True}]


def test_list_coupons_empty_last_evaluated_key_terminates():
    calls = []
    item = {
        "coupon_code": "BLACK20",
        "store": "china_store",
        "discount_pct": Decimal("20.00"),
        "first_purchase_only": False,
        "min_total_brl": Decimal("300.00"),
    }

    class EmptyKeyTable:
        def scan(self, **kwargs):
            calls.append(kwargs)
            if len(calls) > 5:
                raise AssertionError("scan pagination did not terminate")
            return {"Items": [dict(item)], "LastEvaluatedKey": {}}

    class EmptyKeyResource:
        def Table(self, name):
            return EmptyKeyTable()

    source = DynamoCatalogSource(EmptyKeyResource())

    coupons = source.list_coupons()

    assert list(coupons) == ["BLACK20"]
    assert coupons["BLACK20"]["category"] is None
    assert len(calls) == 1


def test_dynamo_get_product_custom_decimal_types_and_none_category():
    dynamo = FakeDynamoResource(
        products={
            "custom-1": {
                "product_id": "custom-1",
                "name": "Custom",
                "brand": "BrandX",
                "prices_by_store": {"libre_store": Decimal("12.50")},
                "weight_kg": Decimal("1.25"),
                "category": None,
            }
        }
    )
    source = DynamoCatalogSource(dynamo)

    product = source.get_product("custom-1")

    assert product == {
        "name": "Custom",
        "brand": "BrandX",
        "prices_by_store": {"libre_store": 12.5},
        "weight_kg": 1.25,
        "category": None,
        "keywords": [],
    }
    assert "price_brl" not in product
    assert "stores" not in product
    assert type(product["prices_by_store"]["libre_store"]) is float
    assert type(product["weight_kg"]) is float


def test_shipping_dynamo_unknown_store_and_error_ordering():
    client, fake, dynamo = build_dynamo_client()

    unknown_store = _post_shipping(
        client, "no_such_store", "01310-000", [{"product_id": "fone-xyz", "qty": 1}]
    )
    assert unknown_store.status_code == 422
    assert unknown_store.json() == {
        "detail": "unknown store for product: no_such_store not sold fone-xyz"
    }

    # Subtotal is computed before the shipping cost: an unknown product is
    # reported even when the postal code (and store) are also unknown.
    product_first = _post_shipping(
        client,
        "no_such_store",
        "99999-99",
        [{"product_id": "no-such-product", "qty": 1}],
    )
    assert product_first.status_code == 422
    assert product_first.json() == {"detail": "unknown product_id: no-such-product"}

    assert fake.settle_calls == []
    assert dynamo.scan_calls == []


def test_shipping_dynamo_empty_cart_rows():
    client, _fake, dynamo = build_dynamo_client()

    libre = _post_shipping(client, "libre_store", "01310-000", [])
    mara = _post_shipping(client, "mara_stores", "01310-000", [])

    assert libre.json() == {
        "store": "libre_store",
        "postal_code": "01310-000",
        "options": [
            {"method": "standard", "cost": 15.55, "eta_days": 7},
            {"method": "express", "cost": 15.55, "eta_days": 2},
        ],
    }
    assert mara.json() == {
        "store": "mara_stores",
        "postal_code": "01310-000",
        "options": [
            {"method": "standard", "cost": 20.00, "eta_days": 5},
            {"method": "express", "cost": 20.00, "eta_days": 2},
        ],
    }
    assert dynamo.get_item_calls == []
    assert dynamo.scan_calls == []


def test_simdata_source_direct_globals_identity():
    source = SimDataCatalogSource()

    assert source.get_product("fone-xyz") is CATALOG["fone-xyz"]
    assert source.get_product("no-such-product") is None
    assert source.list_coupons() is COUPON_DB


def test_resolve_source_and_table_name_direct_rows(monkeypatch):
    from seller_api.main import _SIMDATA_SOURCE, _resolve_source, _resolve_table_name

    custom = object()
    assert _resolve_source(None) is _SIMDATA_SOURCE
    assert _resolve_source(custom) is custom

    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "env-table")
    assert _resolve_table_name(
        "param-table", "DYNAMODB_PRODUCT_CATALOG_TABLE", "d"
    ) == ("param-table")
    assert (
        _resolve_table_name(None, "DYNAMODB_PRODUCT_CATALOG_TABLE", "d") == "env-table"
    )
    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "")
    assert _resolve_table_name(None, "DYNAMODB_PRODUCT_CATALOG_TABLE", "d") == "d"
    monkeypatch.delenv("DYNAMODB_PRODUCT_CATALOG_TABLE")
    assert _resolve_table_name(None, "DYNAMODB_PRODUCT_CATALOG_TABLE", "d") == "d"
    assert _resolve_table_name("", "DYNAMODB_PRODUCT_CATALOG_TABLE", "d") == ""


def test_resolve_catalog_backend_direct_rows(monkeypatch):
    from seller_api.main import _resolve_catalog_backend

    assert _resolve_catalog_backend(None) == "simdata"
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "")
    assert _resolve_catalog_backend(None) == "simdata"
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "dynamo")
    assert _resolve_catalog_backend(None) == "dynamo"
    assert _resolve_catalog_backend("simdata") == "simdata"
    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "bogus-env")
    assert _resolve_catalog_backend("dynamo") == "dynamo"
    with pytest.raises(ValueError, match="DYNAMO"):
        _resolve_catalog_backend("DYNAMO")
    with pytest.raises(ValueError, match="bogus-env"):
        _resolve_catalog_backend(None)


def test_build_catalog_source_direct_identity_and_tables(monkeypatch):
    from seller_api.main import _SIMDATA_SOURCE, _build_catalog_source

    assert _build_catalog_source("simdata", None, None, None) is _SIMDATA_SOURCE
    assert _build_catalog_source(None, None, None, None) is _SIMDATA_SOURCE

    dynamo_source = _build_catalog_source("dynamo", None, None, None)
    assert isinstance(dynamo_source, DynamoCatalogSource)
    assert dynamo_source._product_catalog_table_name == "product-catalog"
    assert dynamo_source._coupons_table_name == "coupons"

    monkeypatch.setenv("DYNAMODB_PRODUCT_CATALOG_TABLE", "env-products")
    monkeypatch.setenv("DYNAMODB_COUPONS_TABLE", "env-coupons")
    env_source = _build_catalog_source("dynamo", None, None, None)
    assert env_source._product_catalog_table_name == "env-products"
    assert env_source._coupons_table_name == "env-coupons"

    param_source = _build_catalog_source(
        "dynamo", None, "param-products", "param-coupons"
    )
    assert param_source._product_catalog_table_name == "param-products"
    assert param_source._coupons_table_name == "param-coupons"


def test_select_best_coupon_direct_source_tie_and_default():
    from seller_api.main import _select_best_coupon

    cart = [{"product_id": "fone-xyz", "qty": 1}]
    dynamo_source = DynamoCatalogSource(FakeDynamoResource())

    code, coupon = _select_best_coupon(
        "libre_store", 200.0, cart, ["libre_store"], source=dynamo_source
    )
    # catalog-v2: first-purchase preferred on equal pct.
    assert code == "PRIMEIRA30"
    assert coupon["store"] == "libre_store"
    assert coupon["discount_pct"] == 10.0

    default_code, default_coupon = _select_best_coupon(
        "libre_store", 200.0, cart, ["libre_store"]
    )
    assert default_code == "PRIMEIRA30"
    assert default_coupon["first_purchase_only"] is True


def test_applicable_resource_legacy_4arg_vs_dynamo_source_spy(monkeypatch):
    from seller_api.main import _applicable_resource

    seen = {}
    real_select = main_module._select_best_coupon

    def spy(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return real_select(*args, **kwargs)

    monkeypatch.setattr(main_module, "_select_best_coupon", spy)
    body = {
        "store": "libre_store",
        "cart": [{"product_id": "fone-xyz", "qty": 1}],
        "customer_profile": {"first_purchase": ["libre_store"]},
    }

    simdata_result = _applicable_resource(body)
    assert seen["args"] == (
        "libre_store",
        182.01,
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )
    assert seen["kwargs"] == {}
    assert simdata_result["best_coupon"] == "PRIMEIRA30"

    explicit_simdata = _applicable_resource(body, source=SimDataCatalogSource())
    assert seen["kwargs"] == {}
    assert explicit_simdata["best_coupon"] == "PRIMEIRA30"

    dynamo_source = DynamoCatalogSource(FakeDynamoResource())
    dynamo_result = _applicable_resource(body, source=dynamo_source)
    assert seen["args"] == (
        "libre_store",
        182.01,
        [{"product_id": "fone-xyz", "qty": 1}],
        ["libre_store"],
    )
    assert list(seen["kwargs"]) == ["source"]
    assert seen["kwargs"]["source"] is dynamo_source
    # catalog-v2: first-purchase preferred on equal pct.
    assert dynamo_result["best_coupon"] == "PRIMEIRA30"


def test_catalog_subtotal_direct_dynamo_and_bad_shapes():
    from seller_api.main import _catalog_subtotal, _UnknownReference

    dynamo = FakeDynamoResource()
    source = DynamoCatalogSource(dynamo)

    assert (
        _catalog_subtotal(
            [{"product_id": "fone-xyz", "qty": 2}], "libre_store", source=source
        )
        == 364.02
    )
    assert _catalog_subtotal([], "libre_store", source=source) == 0.0
    assert _catalog_subtotal([{"product_id": "fone-xyz"}], "libre_store") == 182.01

    with pytest.raises(_UnknownReference, match="cart must be a list of items"):
        _catalog_subtotal("not-a-list", "libre_store", source=source)

    calls_before = len(dynamo.get_item_calls)
    with pytest.raises(_UnknownReference, match=r"unknown product_id: None"):
        _catalog_subtotal([123], "libre_store", source=source)
    assert len(dynamo.get_item_calls) == calls_before

    with pytest.raises(_UnknownReference, match="unknown product_id: no-such-product"):
        _catalog_subtotal(
            [{"product_id": "no-such-product", "qty": 1}],
            "libre_store",
            source=source,
        )


def test_category_matches_direct_none_short_circuits_without_reads():
    from seller_api.main import _category_matches

    dynamo = FakeDynamoResource()
    source = DynamoCatalogSource(dynamo)
    cart = [{"product_id": "fone-xyz", "qty": 1}]

    assert _category_matches(None, cart, source=source) is True
    assert dynamo.get_item_calls == []

    assert _category_matches("electronics", cart, source=source) is True
    assert len(dynamo.get_item_calls) == 1

    mixed = cart + [{"product_id": "prod_2003hw286", "qty": 1}]
    assert _category_matches("electronics", mixed, source=source) is False
    assert _category_matches("", cart, source=source) is False


def test_coupon_eligible_direct_first_purchase_none_operand():
    from seller_api.main import _coupon_eligible

    coupon = {
        "store": "libre_store",
        "discount_pct": 10.0,
        "min_total_brl": 100.0,
        "category": None,
        "first_purchase_only": True,
    }

    assert (
        _coupon_eligible(coupon, "libre_store", 200.0, [], None, source=None) is False
    )
    assert (
        _coupon_eligible(coupon, "libre_store", 200.0, [], ["libre_store"], source=None)
        is True
    )
    assert (
        _coupon_eligible(coupon, "libre_store", 99.99, [], ["libre_store"], source=None)
        is False
    )
    assert (
        _coupon_eligible(coupon, "mara_stores", 200.0, [], ["mara_stores"], source=None)
        is False
    )


# ---------------------------------------------------------------------------
# D7.10 Survivor killers (fresh mutation run: 9 seller_api survivors).
# The seeded fake mirrors sim-data, which masks source=self plumbing; the
# divergent-category product below breaks that symmetry. Default-arg table
# strings and error-message strings are pinned byte-exactly / on the wire.
# ---------------------------------------------------------------------------
def test_dynamo_default_table_names_reach_the_wire():
    dynamo = FakeDynamoResource()
    source = DynamoCatalogSource(dynamo)

    assert source._product_catalog_table_name == "product-catalog"
    assert source._coupons_table_name == "coupons"

    assert source.get_product("fone-xyz")["prices_by_store"]["libre_store"] == 182.01
    assert list(source.list_coupons()) == SORTED_CODES
    assert dynamo.table_names == ["product-catalog", "coupons"]


def _divergent_category_dynamo() -> FakeDynamoResource:
    # fone-xyz is "electronics" in sim-data but "hardware" in this table:
    # any eligibility read falling back to the sim-data globals diverges.
    record = {**CATALOG["fone-xyz"], "category": "hardware"}
    return FakeDynamoResource(products={"fone-xyz": _product_item("fone-xyz", record)})


def test_applicable_dynamo_category_comes_from_dynamo_not_simdata():
    client, _fake, _dynamo = build_dynamo_client(dynamo=_divergent_category_dynamo())

    response = _post_applicable(
        client, "libre_store", [{"product_id": "fone-xyz", "qty": 1}], []
    )

    assert response.status_code == 200
    assert response.json() == {
        "best_coupon": None,
        "subtotal_after_discount": 182.01,
        "rules_applied": [],
    }


def test_eligibility_category_uses_injected_source_not_simdata_globals():
    from seller_api.main import _coupon_eligible, _select_best_coupon

    source = DynamoCatalogSource(_divergent_category_dynamo())
    eletro = source.list_coupons()["ELETRO10"]
    cart = [{"product_id": "fone-xyz", "qty": 1}]

    assert (
        _coupon_eligible(eletro, "libre_store", 200.0, cart, [], source=source) is False
    )
    # Contrast: the same coupon over the sim-data globals stays eligible.
    assert _coupon_eligible(eletro, "libre_store", 200.0, cart, [], source=None) is True

    assert _select_best_coupon("libre_store", 200.0, cart, [], source=source) == (
        None,
        None,
    )
    code, _coupon = _select_best_coupon("libre_store", 200.0, cart, [])
    assert code == "ELETRO10"


def test_unknown_backend_error_messages_exact(monkeypatch):
    with pytest.raises(ValueError) as param_exc:
        create_app(catalog_backend="bogus-backend", facilitator=FakeFacilitator())
    assert str(param_exc.value) == (
        "unknown catalog backend: bogus-backend (expected 'simdata' or 'dynamo')"
    )

    monkeypatch.setenv("SELLER_CATALOG_BACKEND", "dynamo-typo")
    with pytest.raises(ValueError) as env_exc:
        create_app(facilitator=FakeFacilitator())
    assert str(env_exc.value) == (
        "unknown catalog backend: dynamo-typo (expected 'simdata' or 'dynamo')"
    )


def test_dynamo_resource_requires_backend_error_message_exact():
    with pytest.raises(ValueError) as excinfo:
        create_app(facilitator=FakeFacilitator(), dynamo_resource=FakeDynamoResource())
    assert str(excinfo.value) == (
        "dynamo_resource requires the dynamo catalog backend (resolved backend: simdata)"
    )
