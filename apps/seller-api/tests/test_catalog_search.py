"""Free fuzzy catalog search: GET /catalog/products/search (sim-data + Dynamo)."""

from decimal import Decimal

import pytest
from conftest import TEST_SELLER, FakeFacilitator, build_client
from fastapi.testclient import TestClient

import sim_data
from seller_api import main as main_module
from seller_api.main import (
    DynamoCatalogSource,
    InMemoryReplayStore,
    create_app,
)

SEARCH = "/catalog/products/search"
DETAIL = "/catalog/products/fone-xyz"


@pytest.fixture()
def client():
    test_client, _fake, _store = build_client()
    return test_client


def _record(name, brand, prices=None):
    return {
        "name": name,
        "brand": brand,
        "prices_by_store": prices or {"china_store": 10.0},
        "weight_kg": 0.5,
        "category": "electronics",
    }


@pytest.fixture()
def extra_products():
    added: dict = {}
    try:
        yield added
    finally:
        for product_id in added:
            sim_data.CATALOG.pop(product_id, None)
            main_module.CATALOG.pop(product_id, None)


def _install(extra, items):
    extra.update(items)
    sim_data.CATALOG.update(items)
    main_module.CATALOG.update(items)


def _search(client, params):
    return client.get(SEARCH, params=params)


def _ids(response):
    return [item["product_id"] for item in response.json()["products"]]


# ---------------------------------------------------------------------------
# Sim-data search semantics
# ---------------------------------------------------------------------------
def test_search_name_only(client):
    response = _search(client, {"name": "Fone XYZ"})

    assert response.status_code == 200
    assert _ids(response) == ["fone-xyz"]
    assert response.json()["count"] == 1


def test_search_brand_only(client):
    response = _search(client, {"brand": "XYZ"})

    assert response.status_code == 200
    assert _ids(response) == ["fone-xyz"]


def test_search_both_and_ordered_by_normalized_name(client):
    response = _search(client, {"name": "Galaxy", "brand": "Samsung"})

    assert response.status_code == 200
    assert _ids(response) == [
        "prod_5001ph192",
        "prod_5002ph329",
        "prod_5003ph466",
        "prod_1003el263",
        "prod_5004ph603",
        "prod_5005ph740",
        "prod_5006ph877",
        "prod_1015el4v9",
        "prod_1010el5q7",
        "prod_1008el3x9",
    ]


def test_search_both_and_one_side_miss_excluded(client):
    response = _search(client, {"name": "Galaxy", "brand": "Sony"})

    assert response.status_code == 200
    assert response.json() == {"products": [], "count": 0}


def test_search_brand_case_insensitive_sony(client):
    response = _search(client, {"brand": "SONY"})

    assert response.status_code == 200
    assert _ids(response) == [
        "prod_1001el482",
        "prod_6021au943",
        "prod_6020au806",
        "prod_6019au669",
        "prod_1019el9f5",
        "prod_6006au888",
        "prod_6005au751",
        "prod_6004au614",
    ]


def test_search_accent_insensitive_query_without_accent(client, extra_products):
    _install(
        extra_products,
        {"test-accent-1": _record("Fone Áéreo Ultra", "Áurea")},
    )

    by_name = _search(client, {"name": "aereo"})
    by_brand = _search(client, {"brand": "aurea"})

    assert _ids(by_name) == ["test-accent-1"]
    assert _ids(by_brand) == ["test-accent-1"]


def test_search_accent_insensitive_accented_query_plain_record(client, extra_products):
    _install(
        extra_products,
        {"test-plain-1": _record("Teclado Simples", "PlainBrand")},
    )

    response = _search(client, {"name": "TÉCLADO", "brand": "PlainBrand"})

    assert response.status_code == 200
    assert _ids(response) == ["test-plain-1"]


def test_search_padded_multiword_whitespace(client):
    response = _search(client, {"name": "  fone   xyz  "})

    assert _ids(response) == ["fone-xyz"]


def test_search_mid_word_substring(client):
    response = _search(client, {"name": "alaxy"})

    assert set(_ids(response)) == {
        "prod_5001ph192",
        "prod_5002ph329",
        "prod_5003ph466",
        "prod_1003el263",
        "prod_5004ph603",
        "prod_5005ph740",
        "prod_5006ph877",
        "prod_1015el4v9",
        "prod_1010el5q7",
        "prod_1008el3x9",
    }


def test_search_relevance_name_hit_beats_keyword_hit(client, extra_products):
    _install(
        extra_products,
        {
            "rel-kw": {
                **_record("Aardvark RelWidget", "OtherBrand"),
                "keywords": ["relkw"],
            },
            "rel-name": _record("Zebra Relkw Pro", "OtherBrand"),
        },
    )

    response = _search(client, {"name": "relkw"})

    assert _ids(response) == ["rel-name", "rel-kw"]


@pytest.mark.parametrize("fragment", ["fone-xyz", "prod_1001"])
def test_search_product_id_fragment_not_matched(client, fragment):
    response = _search(client, {"name": fragment})

    assert response.status_code == 200
    assert response.json() == {"products": [], "count": 0}


def test_search_no_match_empty_200(client):
    response = _search(client, {"name": "zzz-no-such-name"})

    assert response.status_code == 200
    assert response.json() == {"products": [], "count": 0}


def test_search_both_absent_422_exact(client):
    response = client.get(SEARCH)

    assert response.status_code == 422
    assert response.json() == {"detail": "name, brand or category is required"}


@pytest.mark.parametrize(
    "params",
    [
        {"name": ""},
        {"name": "   "},
        {"brand": ""},
        {"brand": "  "},
        {"name": "", "brand": " "},
        {"name": " ", "brand": ""},
    ],
)
def test_search_blank_params_422_exact(client, params):
    response = _search(client, params)

    assert response.status_code == 422
    assert response.json() == {"detail": "name, brand or category is required"}


def test_search_bound_exactly_ten(client, extra_products):
    items = {
        f"bound-{index:02d}": _record(f"Bound Item {index:02d}", "BoundBrand")
        for index in range(1, 13)
    }
    _install(extra_products, items)

    response = _search(client, {"brand": "boundbrand"})

    assert response.status_code == 200
    assert response.json()["count"] == 10
    assert _ids(response) == [f"bound-{index:02d}" for index in range(1, 11)]


def test_search_ordering_product_id_tiebreak(client, extra_products):
    _install(
        extra_products,
        {
            "tie-b": _record("Tie Product", "TieBrand"),
            "tie-a": _record("Tie Product", "TieBrand"),
        },
    )

    response = _search(client, {"name": "Tie Product"})

    assert _ids(response) == ["tie-a", "tie-b"]


def test_search_stores_sorted(client, extra_products):
    _install(
        extra_products,
        {
            "store-sort-1": _record(
                "Store Sort Widget",
                "SortBrand",
                prices={"mara_stores": 30.0, "libre_store": 20.0, "china_store": 10.0},
            )
        },
    )

    response = _search(client, {"name": "Store Sort Widget"})

    assert response.json()["products"][0]["stores"] == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]


def test_search_exact_lean_key_set(client):
    response = _search(client, {"name": "Fone XYZ"})

    assert response.status_code == 200
    for item in response.json()["products"]:
        assert set(item) == {"product_id", "name", "brand", "category", "stores"}


# ---------------------------------------------------------------------------
# Regressions: routing, detail, offers
# ---------------------------------------------------------------------------
def test_search_route_not_swallowed_by_product_id_route(client):
    response = _search(client, {"name": "Fone XYZ"})

    assert response.status_code == 200
    assert "fone-xyz" in _ids(response)


def test_detail_200_unchanged(client):
    response = client.get(DETAIL)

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


def test_detail_404_unchanged(client):
    response = client.get("/catalog/products/no-such-product")

    assert response.status_code == 404
    assert response.json() == {"detail": "unknown product_id: no-such-product"}


def test_offers_still_exactly_three_routes(client):
    response = client.get("/offers")

    assert response.status_code == 200
    routes = response.json()["routes"]
    assert len(routes) == 3
    assert [route["route"] for route in routes] == [
        "/agregador/cupons",
        "/loja/cupons/aplicaveis",
        "/entregas/cotacoes",
    ]


# ---------------------------------------------------------------------------
# Dynamo legs: two-page product scan, Decimal normalization
# ---------------------------------------------------------------------------
def _decimal_item(product_id, name, brand, prices):
    return {
        "product_id": product_id,
        "name": name,
        "brand": brand,
        "prices_by_store": {store: Decimal(price) for store, price in prices.items()},
        "weight_kg": Decimal("1.5"),
        "category": "electronics",
    }


class _FakeDynamoTable:
    def __init__(self, name, resource):
        self.name = name
        self._resource = resource

    def get_item(self, *, Key, ConsistentRead):
        assert ConsistentRead is True
        for item in self._resource._items:
            if item["product_id"] == Key["product_id"]:
                return {"Item": dict(item)}
        return {}

    def scan(self, *, ConsistentRead, ExclusiveStartKey=None):
        assert ConsistentRead is True
        resource = self._resource
        resource.scan_calls.append(
            {
                "table": self.name,
                "ConsistentRead": ConsistentRead,
                "ExclusiveStartKey": ExclusiveStartKey,
            }
        )
        if self.name != "product-catalog":
            return {"Items": []}
        start = 0
        if ExclusiveStartKey is not None:
            ids = [item["product_id"] for item in resource._items]
            start = ids.index(ExclusiveStartKey["product_id"]) + 1
        page = resource._items[start : start + resource._page_size]
        response = {"Items": [dict(item) for item in page]}
        if page and start + resource._page_size < len(resource._items):
            response["LastEvaluatedKey"] = {"product_id": page[-1]["product_id"]}
        return response


class _FakeDynamoResource:
    def __init__(self, items, page_size=2):
        self._items = items
        self._page_size = page_size
        self.scan_calls = []
        self._tables = {}

    def Table(self, name):
        if name not in self._tables:
            self._tables[name] = _FakeDynamoTable(name, self)
        return self._tables[name]


def _dynamo_items():
    return [
        _decimal_item(
            "dyn-1",
            "Dynamo Alpha",
            "DynBrand",
            {"mara_stores": "10.5", "china_store": "9.5"},
        ),
        _decimal_item("dyn-2", "Dynamo Beta", "OtherBrand", {"libre_store": "20.0"}),
        _decimal_item(
            "dyn-3", "Dynamo Gamma", "DynBrand", {"libre_store": "30.0"}
        ),
    ]


def test_dynamo_search_two_page_scan_and_decimal_normalized():
    fake = _FakeDynamoResource(_dynamo_items(), page_size=2)
    source = DynamoCatalogSource(fake)

    records = source.search_products(None, "dynbrand")

    assert [record["product_id"] for record in records] == ["dyn-1", "dyn-3"]
    assert records[0]["prices_by_store"] == {
        "mara_stores": 10.5,
        "china_store": 9.5,
    }
    assert all(
        type(price) is float
        for record in records
        for price in record["prices_by_store"].values()
    )
    product_scans = [call for call in fake.scan_calls if call["table"] == "product-catalog"]
    assert len(product_scans) == 2
    assert product_scans[0]["ExclusiveStartKey"] is None
    assert product_scans[1]["ExclusiveStartKey"] == {"product_id": "dyn-2"}
    assert all(call["ConsistentRead"] is True for call in product_scans)


def test_dynamo_search_endpoint_stores_are_strings_sorted():
    fake_resource = _FakeDynamoResource(_dynamo_items(), page_size=2)
    app = create_app(
        seller_address=TEST_SELLER,
        facilitator=FakeFacilitator(),
        replay_store=InMemoryReplayStore(),
        catalog_backend="dynamo",
        dynamo_resource=fake_resource,
    )
    client = TestClient(app)

    response = client.get(SEARCH, params={"brand": "DynBrand"})

    assert response.status_code == 200
    assert response.json()["count"] == 2
    first, second = response.json()["products"]
    assert first["product_id"] == "dyn-1"
    assert first["stores"] == ["china_store", "mara_stores"]
    assert all(type(store) is str for store in first["stores"])
    assert second["stores"] == ["libre_store"]
    assert set(first) == {"product_id", "name", "brand", "category", "stores"}
