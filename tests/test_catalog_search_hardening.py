"""Root mirror for free fuzzy catalog search (seller_api.main search helpers).

The mutmut runner collects only root ``tests/`` (its ``mutants/`` copy holds
``src/`` + root ``tests/``), so this file mirrors the killing predicates of
``apps/seller-api/tests/test_catalog_search.py`` over the same seams with
identical assertion strength, plus direct helper calls that HTTP legs mask:
``_normalize_search_text`` (combining-strip, casefold, whitespace collapse),
``_normalized_name_if_match`` (AND semantics, fields-only), ``_search_products``
(relevance-tier then normalized-name sort with product_id tiebreak,
``[:10]`` cap applied AFTER the tier sort, Decimal->float), both
``CatalogSource.search_products`` impls (SimData direct,
Dynamo two/three-page scan with ``ExclusiveStartKey``), and the nested
``GET /catalog/products/search`` route (422 both-absent/blank, stores sorted,
not swallowed by ``/{product_id}``; mutmut generates no mutants for nested
endpoint closures, so the route legs are manual-probe evidence).
"""

from decimal import Decimal

import pytest
from test_seller_hardening import build_client

from seller_api.main import (
    DynamoCatalogSource,
    SimDataCatalogSource,
    _normalize_search_text,
    _normalized_name_if_match,
    _product_record_from_item,
    _search_products,
    _search_relevance_tier,
)

SEARCH = "/catalog/products/search"


def _record(name, brand, prices=None):
    return {
        "name": name,
        "brand": brand,
        "prices_by_store": prices
        if prices is not None
        else {"china_store": 10.0},
        "weight_kg": 0.5,
        "category": "electronics",
    }


# ---------------------------------------------------------------------------
# _normalize_search_text: combining-strip, casefold, whitespace collapse
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Fone Áéreo Ultra", "fone aereo ultra"),
        ("TÉCLADO", "teclado"),
        ("é", "e"),
        ("é", "e"),
        ("Straße", "strasse"),
        ("  fone   xyz  ", "fone xyz"),
        ("a\tb\n  c   d", "a b c d"),
        ("GALAXY  S24", "galaxy s24"),
        ("", ""),
        ("   ", ""),
        (" \t\n ", ""),
        ("́", ""),
    ],
)
def test_normalize_search_text_exact(raw, expected):
    assert _normalize_search_text(raw) == expected


# ---------------------------------------------------------------------------
# _normalized_name_if_match: AND, fields-only, returns normalized name
# ---------------------------------------------------------------------------
_RECORD = {"name": "Fone Áéreo Ultra", "brand": "Áurea"}
_NORMALIZED = "fone aereo ultra"


@pytest.mark.parametrize(
    ("name_query", "brand_query", "expected"),
    [
        ("aereo", "", _NORMALIZED),
        ("", "aurea", _NORMALIZED),
        ("aereo", "aurea", _NORMALIZED),
        ("fone", "aurea", _NORMALIZED),
        ("", "", _NORMALIZED),
        ("aereo", "sony", None),
        ("sony", "aurea", None),
        # catalog-v2 haystack (name+brand+category+keywords): a brand-only
        # fragment now matches the name query via the brand leg.
        ("aurea", "", _NORMALIZED),
        ("", "fone", None),
        ("ultra", "ultra", None),
        ("fone aereo ultrax", "", None),
        ("zzz", "", None),
    ],
)
def test_normalized_name_if_match_matrix(name_query, brand_query, expected):
    assert (
        _normalized_name_if_match(_RECORD, name_query, brand_query) == expected
    )


# ---------------------------------------------------------------------------
# _search_products: fields-only AND, normalization, sort, bound, floats
# ---------------------------------------------------------------------------
def test_search_products_fields_only_and_semantics():
    records = [
        ("p-brandonly", _record("Alpha Widget", "TargetBrand")),
        ("p-nameonly", _record("Target Widget", "OtherBrand")),
        ("p-both", _record("Target Widget", "TargetBrand")),
        ("p-gadget", _record("Target Gadget", "OtherBrand")),
    ]

    # Relevance tiers (slice/search-relevance): name-field hits (tier 0)
    # sort before the brand-field hit (tier 1), alphabetical within tier.
    by_name = _search_products(records, "target", None)
    assert [r["product_id"] for r in by_name] == [
        "p-gadget",
        "p-both",
        "p-nameonly",
        "p-brandonly",
    ]
    by_brand = _search_products(records, None, "targetbrand")
    assert [r["product_id"] for r in by_brand] == ["p-brandonly", "p-both"]
    # p-both (name-field hit, tier 0) sorts before p-brandonly (name query
    # matched its brand field only, tier 1).
    assert _search_products(records, "target", "targetbrand") == [
        {
            "product_id": "p-both",
            "name": "Target Widget",
            "brand": "TargetBrand",
            "category": "electronics",
            "prices_by_store": {"china_store": 10.0},
        },
        {
            "product_id": "p-brandonly",
            "name": "Alpha Widget",
            "brand": "TargetBrand",
            "category": "electronics",
            "prices_by_store": {"china_store": 10.0},
        },
    ]
    assert _search_products(records, "target", "missingbrand") == []
    # Brand text is in the name-query haystack (catalog-v2).
    assert [
        r["product_id"] for r in _search_products(records, "targetbrand", None)
    ] == ["p-brandonly", "p-both"]
    assert _search_products(records, None, "widget") == []
    assert _search_products(records, "p-both", None) == []
    assert _search_products(records, None, "p-both") == []


def test_search_products_normalizes_queries_and_keeps_record_text_verbatim():
    records = [
        ("acc-1", _record("Teclado Simples", "PlainBrand")),
        ("acc-2", _record("Fone Áéreo", "Áurea")),
        ("gal-1", _record("Galaxy S24", "Samsung")),
    ]

    assert [r["product_id"] for r in _search_products(records, "TÉCLADO", None)] == [
        "acc-1"
    ]
    accented = _search_products(records, "aereo", None)
    assert accented == [
        {
            "product_id": "acc-2",
            "name": "Fone Áéreo",
            "brand": "Áurea",
            "category": "electronics",
            "prices_by_store": {"china_store": 10.0},
        }
    ]
    assert [
        r["product_id"] for r in _search_products(records, None, "aurea")
    ] == ["acc-2"]
    assert [
        r["product_id"] for r in _search_products(records, "  fone   aereo ", None)
    ] == ["acc-2"]
    assert [r["product_id"] for r in _search_products(records, "alaxy", None)] == [
        "gal-1"
    ]
    assert _search_products(records, "galaxyx", None) == []


def test_search_products_sort_normalized_name_then_product_id():
    records = [
        ("a-beta-id", _record("Beta Item", "B")),
        ("z-alpha-id", _record("Alpha Item", "B")),
        ("y-alpha-id", _record("alpha item", "B")),
    ]

    result = _search_products(records, None, "B")

    assert [r["product_id"] for r in result] == [
        "y-alpha-id",
        "z-alpha-id",
        "a-beta-id",
    ]


def test_search_products_sort_equal_keys_stable_no_record_compare():
    # Duplicate (normalized_name, product_id) entries: the explicit
    # (entry[0], entry[1]) sort key is stable and never compares the
    # record dicts (a key=None tuple sort would raise TypeError here).
    records = [
        ("dup-id", _record("Dup Item", "BrandX", prices={"a_store": 1.0})),
        ("dup-id", _record("Dup Item", "BrandY", prices={"b_store": 2.0})),
    ]

    result = _search_products(records, "dup", None)

    assert [r["brand"] for r in result] == ["BrandX", "BrandY"]


# ---------------------------------------------------------------------------
# _search_relevance_tier: best-field tier per provided param (0 best)
# ---------------------------------------------------------------------------
_TIER_RECORD = {
    "name": "Alpha Thing",
    "brand": "ZebraBrand",
    "category": "electronics",
    "keywords": ["gadget"],
}


@pytest.mark.parametrize(
    ("name_query", "brand_query", "category_query", "expected"),
    [
        ("alpha", "", "", 0),
        ("thing", "", "", 0),
        ("zebrabrand", "", "", 1),
        ("zebra", "", "", 1),
        ("gadget", "", "", 2),
        ("electronics", "", "", 2),
        ("", "zebra", "", 1),
        ("", "", "electronics", 0),
        ("", "", "gad", 2),
        ("gadget", "zebra", "", 1),
        ("gadget", "", "electronics", 0),
        ("alpha", "zebra", "gad", 0),
        ("", "", "", 0),
    ],
)
def test_search_relevance_tier_matrix(
    name_query, brand_query, category_query, expected
):
    assert (
        _search_relevance_tier(_TIER_RECORD, name_query, brand_query, category_query)
        == expected
    )


def test_search_relevance_tier_missing_fields_do_not_fabricate_hits():
    assert _search_relevance_tier({"brand": "ZebraBrand"}, "x", "", "") == 2
    assert _search_relevance_tier({"name": "Alpha Thing"}, "x", "", "") == 2
    assert _search_relevance_tier({"name": "Alpha Thing"}, "", "", "xxxx") == 2


def test_search_products_brand_param_supplies_best_tier():
    keyword_hit = {**_record("Aaa Item", "BrandA"), "keywords": ["targetkw"]}
    brand_hit = _record("Zzz Item", "BrandA Targetkw")

    result = _search_products(
        [("p-brandhit", brand_hit), ("p-keywordhit", keyword_hit)],
        "targetkw",
        "BrandA",
    )

    # Both tier 1 (brand param for p-keywordhit, brand-field name hit for
    # p-brandhit), so alphabetical order decides.
    assert [r["product_id"] for r in result] == ["p-keywordhit", "p-brandhit"]


def test_search_products_tier_beats_alphabetical_name_order():
    records = [
        (
            "p-keyword",
            {**_record("Aardvark Widget", "OtherBrand"), "keywords": ["targetkw"]},
        ),
        ("p-brand", _record("Middle Widget", "TargetkwBrand")),
        ("p-name", _record("Zebra Targetkw Pro", "OtherBrand")),
    ]

    result = _search_products(records, "targetkw", None)

    assert [r["product_id"] for r in result] == ["p-name", "p-brand", "p-keyword"]


def test_search_products_category_exact_beats_keyword_fallback():
    exact = {**_record("Zebra Phone", "Acme"), "category": "phones", "keywords": []}
    fallback = {
        **_record("Alpha Phone", "Acme"),
        "category": "electronics",
        "keywords": ["phones"],
    }

    result = _search_products(
        [("p-fallback", fallback), ("p-exact", exact)],
        None,
        None,
        category="phones",
    )

    assert [r["product_id"] for r in result] == ["p-exact", "p-fallback"]


def test_search_products_cap_applies_after_tier_sort():
    keyword_records = [
        (
            f"kw-{index:02d}",
            {**_record(f"Aaa Item {index:02d}", "OtherBrand"), "keywords": ["targetkw"]},
        )
        for index in range(1, 10)
    ]
    name_records = [
        (f"nm-{index:02d}", _record(f"Zzz Targetkw {index:02d}", "OtherBrand"))
        for index in range(1, 4)
    ]

    result = _search_products(keyword_records + name_records, "targetkw", None)

    assert [r["product_id"] for r in result] == [
        "nm-01",
        "nm-02",
        "nm-03",
    ] + [f"kw-{index:02d}" for index in range(1, 8)]


def _bound_records(count):
    return [
        (f"bound-{index:02d}", _record(f"Bound Item {index:02d}", "BoundBrand"))
        for index in range(count, 0, -1)
    ]


@pytest.mark.parametrize("count", [9, 10, 11])
def test_search_products_bound_at_ten(count):
    result = _search_products(_bound_records(count), None, "boundbrand")

    expected = min(count, 10)
    assert len(result) == expected
    assert [r["product_id"] for r in result] == [
        f"bound-{index:02d}" for index in range(1, expected + 1)
    ]


def test_search_products_none_and_blank_queries_are_absent():
    records = [
        ("b-id", _record("Beta", "BrandB")),
        ("a-id", _record("Alpha", "BrandA")),
    ]
    all_sorted = ["a-id", "b-id"]

    assert [r["product_id"] for r in _search_products(records, None, None)] == all_sorted
    assert [r["product_id"] for r in _search_products(records, "   ", None)] == all_sorted
    assert [r["product_id"] for r in _search_products(records, None, "")] == all_sorted
    assert [r["product_id"] for r in _search_products(records, "", "  ")] == all_sorted
    assert [
        r["product_id"] for r in _search_products(records, None, "branda")
    ] == ["a-id"]


def test_search_products_decimal_prices_become_floats_exact_keys():
    records = [
        (
            "dec-1",
            _record(
                "Decimal Widget",
                "DecBrand",
                prices={
                    "mara_stores": Decimal("10.5"),
                    "china_store": Decimal("9.5"),
                    "libre_store": 20,
                },
            ),
        )
    ]

    result = _search_products(records, "decimal", None)

    assert result == [
        {
            "product_id": "dec-1",
            "name": "Decimal Widget",
            "brand": "DecBrand",
            "category": "electronics",
            "prices_by_store": {
                "mara_stores": 10.5,
                "china_store": 9.5,
                "libre_store": 20.0,
            },
        }
    ]
    assert set(result[0]) == {
        "product_id",
        "name",
        "brand",
        "category",
        "prices_by_store",
    }
    assert all(
        type(price) is float for price in result[0]["prices_by_store"].values()
    )


# ---------------------------------------------------------------------------
# SimDataCatalogSource.search_products (direct; crossed-arg killers)
# ---------------------------------------------------------------------------
def test_simdata_search_products_direct_exact_and_crossed():
    source = SimDataCatalogSource()
    fone = {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "brand": "XYZ",
        "category": "electronics",
        "prices_by_store": {
            "china_store": 175.14,
            "libre_store": 182.01,
            "mara_stores": 216.53,
        },
    }

    assert source.search_products("Fone XYZ", None) == [fone]
    assert source.search_products(None, "XYZ") == [fone]
    assert [
        r["product_id"] for r in source.search_products("Galaxy", "Samsung")
    ] == [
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
    assert source.search_products("Galaxy", "Sony") == []
    # catalog-v2 haystack: "activision" matches via brand text now.
    assert [
        r["product_id"] for r in source.search_products("activision", None)
    ] == ["prod_4012so9q4"]
    assert source.search_products(None, "activision")
    assert all(
        r["brand"] == "Activision"
        for r in source.search_products(None, "activision")
    )
    assert source.search_products(None, "galaxy") == []
    assert len(source.search_products(None, None)) == 10


# ---------------------------------------------------------------------------
# Sim-data relevance (slice/search-relevance): keyword hygiene + tiers
# over the real catalog — phone queries return phone products only, Echo
# products never match "smartphone", fone name-hits lead the audio block.
# ---------------------------------------------------------------------------
_LEGACY_PHONE_IDS = {
    "prod_1003el263",
    "prod_1004el730",
    "prod_1008el3x9",
    "prod_1009el8m2",
    "prod_1011el9w4",
    "prod_1015el4v9",
    "prod_1016el1z6",
    "prod_1018el3d8",
}


@pytest.mark.parametrize("query", ["celular", "smartphone", "smartfone"])
def test_simdata_phone_queries_return_only_phone_products(query):
    results = SimDataCatalogSource().search_products(query, None)

    assert len(results) == 10
    assert all(
        result["category"] == "phones"
        or result["product_id"] in _LEGACY_PHONE_IDS
        for result in results
    )


def test_simdata_smartphone_query_excludes_echo_products():
    ids = [
        result["product_id"]
        for result in SimDataCatalogSource().search_products("smartphone", None)
    ]

    assert "prod_1006el624" not in ids
    assert "prod_1023el4a9" not in ids


def test_simdata_fone_query_name_hits_first_then_audio():
    results = SimDataCatalogSource().search_products("fone", None)
    ids = [result["product_id"] for result in results]

    assert ids[:2] == ["fone-abc", "fone-xyz"]
    assert all(
        result["category"] == "audio" or result["product_id"] == "prod_1021el6j4"
        for result in results[2:8]
    )


def test_simdata_category_phones_returns_tier0_phones_only():
    results = SimDataCatalogSource().search_products(
        None, None, category="phones"
    )

    assert len(results) == 10
    assert all(result["category"] == "phones" for result in results)


def test_simdata_smartfone_brand_triangulation_keeps_legacy_phone():
    ids = [
        result["product_id"]
        for result in SimDataCatalogSource().search_products("smartfone", "Samsung")
    ]

    assert "prod_1003el263" in ids


# ---------------------------------------------------------------------------
# _product_record_from_item (module + Dynamo static shim)
# ---------------------------------------------------------------------------
def _decimal_item():
    return {
        "product_id": "dyn-1",
        "name": "Dynamo Alpha",
        "brand": "DynBrand",
        "prices_by_store": {
            "mara_stores": Decimal("10.5"),
            "china_store": Decimal("9.5"),
        },
        "weight_kg": Decimal("1.5"),
        "category": "electronics",
    }


_EXPECTED_RECORD = {
    "name": "Dynamo Alpha",
    "brand": "DynBrand",
    "prices_by_store": {"mara_stores": 10.5, "china_store": 9.5},
    "weight_kg": 1.5,
    "category": "electronics",
    "keywords": [],
}


def test_product_record_from_item_module_exact_floats():
    record = _product_record_from_item(_decimal_item())

    assert record == _EXPECTED_RECORD
    assert set(record) == {
        "name",
        "brand",
        "prices_by_store",
        "weight_kg",
        "category",
        "keywords",
    }
    assert all(type(price) is float for price in record["prices_by_store"].values())
    assert type(record["weight_kg"]) is float


def test_dynamo_static_product_record_from_item_exact():
    assert DynamoCatalogSource._product_record_from_item(_decimal_item()) == (
        _EXPECTED_RECORD
    )
    source = DynamoCatalogSource(object())
    assert source._product_record_from_item(_decimal_item()) == _EXPECTED_RECORD


# ---------------------------------------------------------------------------
# DynamoCatalogSource.search_products: pagination + Decimal normalization
# ---------------------------------------------------------------------------
class _FakeDynamoTable:
    def __init__(self, name, resource):
        self.name = name
        self._resource = resource

    def scan(self, **kwargs):
        resource = self._resource
        resource.scan_calls.append(dict(kwargs))
        if len(resource.scan_calls) > 20:
            raise AssertionError("scan pagination did not terminate")
        if resource.mode == "missing_items":
            return {}
        resource.last_page_only = resource.mode == "falsy_key_first_page"
        start = 0
        key = kwargs.get("ExclusiveStartKey")
        if key is not None:
            ids = [item["product_id"] for item in resource.items]
            start = ids.index(key["product_id"]) + 1
        page = resource.items[start : start + resource.page_size]
        response = {"Items": [dict(item) for item in page]}
        if resource.mode == "falsy_key_first_page":
            response["LastEvaluatedKey"] = {}
        elif start + resource.page_size < len(resource.items):
            response["LastEvaluatedKey"] = {"product_id": page[-1]["product_id"]}
        return response


class _FakeDynamoResource:
    def __init__(self, items, page_size=1, mode="paged"):
        self.items = items
        self.page_size = page_size
        self.mode = mode
        self.scan_calls = []
        self._tables = {}

    def Table(self, name):
        if name not in self._tables:
            self._tables[name] = _FakeDynamoTable(name, self)
        return self._tables[name]


def _dyn_item(product_id, name, brand, prices):
    return {
        "product_id": product_id,
        "name": name,
        "brand": brand,
        "prices_by_store": {
            store: Decimal(price) for store, price in prices.items()
        },
        "weight_kg": Decimal("1.5"),
        "category": "electronics",
    }


def _dyn_items():
    return [
        _dyn_item("dyn-3", "Dynamo Gamma", "DynBrand", {"libre_store": "30.0"}),
        _dyn_item(
            "dyn-1",
            "Dynamo Alpha",
            "DynBrand",
            {"mara_stores": "10.5", "china_store": "9.5"},
        ),
        _dyn_item("dyn-2", "Dynamo Beta", "OtherBrand", {"libre_store": "20.0"}),
        _dyn_item("dyn-4", "Dynamo Delta", "DynBrand", {"libre_store": "40.0"}),
    ]


def test_dynamo_search_paginates_decimal_sorted():
    fake = _FakeDynamoResource(_dyn_items(), page_size=1)
    source = DynamoCatalogSource(fake)

    records = source.search_products(None, "dynbrand")

    assert [r["product_id"] for r in records] == ["dyn-1", "dyn-4", "dyn-3"]
    assert records[0] == {
        "product_id": "dyn-1",
        "name": "Dynamo Alpha",
        "brand": "DynBrand",
        "category": "electronics",
        "prices_by_store": {"mara_stores": 10.5, "china_store": 9.5},
    }
    assert all(
        type(price) is float
        for record in records
        for price in record["prices_by_store"].values()
    )
    assert len(fake.scan_calls) == 4
    assert fake.scan_calls[0] == {"ConsistentRead": True}
    assert fake.scan_calls[1] == {
        "ConsistentRead": True,
        "ExclusiveStartKey": {"product_id": "dyn-3"},
    }
    assert fake.scan_calls[2] == {
        "ConsistentRead": True,
        "ExclusiveStartKey": {"product_id": "dyn-1"},
    }
    assert fake.scan_calls[3] == {
        "ConsistentRead": True,
        "ExclusiveStartKey": {"product_id": "dyn-2"},
    }


def test_dynamo_search_crossed_queries_empty():
    source = DynamoCatalogSource(_FakeDynamoResource(_dyn_items(), page_size=2))

    # catalog-v2 haystack: brand text matches the name query.
    assert [
        r["product_id"] for r in source.search_products("dynbrand", None)
    ] == ["dyn-1", "dyn-4", "dyn-3"]
    assert source.search_products(None, "alpha") == []
    assert [
        r["product_id"] for r in source.search_products("alpha", None)
    ] == ["dyn-1"]


def test_dynamo_search_empty_missing_items_and_falsy_key_break():
    empty = _FakeDynamoResource([], page_size=2)
    assert DynamoCatalogSource(empty).search_products("x", None) == []
    assert len(empty.scan_calls) == 1

    missing = _FakeDynamoResource(_dyn_items(), page_size=2, mode="missing_items")
    assert DynamoCatalogSource(missing).search_products(None, "dynbrand") == []
    assert len(missing.scan_calls) == 1

    falsy = _FakeDynamoResource(
        _dyn_items()[:1], page_size=1, mode="falsy_key_first_page"
    )
    records = DynamoCatalogSource(falsy).search_products(None, "dynbrand")
    assert [r["product_id"] for r in records] == ["dyn-3"]
    assert len(falsy.scan_calls) == 1


# ---------------------------------------------------------------------------
# Nested route legs (manual probes: mutmut generates no endpoint mutants)
# ---------------------------------------------------------------------------
@pytest.fixture()
def client():
    test_client, _fake, _store = build_client()
    return test_client


def test_route_search_both_absent_422_exact(client):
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
def test_route_search_blank_params_422_exact(client, params):
    response = client.get(SEARCH, params=params)

    assert response.status_code == 422
    assert response.json() == {"detail": "name, brand or category is required"}


def test_route_search_exact_lean_payload_and_stores_sorted(client):
    response = client.get(SEARCH, params={"name": "Fone XYZ"})

    assert response.status_code == 200
    assert response.json() == {
        "products": [
            {
                "product_id": "fone-xyz",
                "name": "Fone XYZ",
                "brand": "XYZ",
                "category": "electronics",
                "stores": ["china_store", "libre_store", "mara_stores"],
            }
        ],
        "count": 1,
    }


def test_route_search_not_swallowed_and_detail_unchanged(client):
    search = client.get(SEARCH, params={"name": "Fone XYZ"})
    assert search.status_code == 200
    assert "fone-xyz" in [p["product_id"] for p in search.json()["products"]]

    detail = client.get("/catalog/products/fone-xyz")
    assert detail.status_code == 200
    assert detail.json() == {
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


def test_route_dynamo_search_stores_sorted_strings():
    fake = _FakeDynamoResource(_dyn_items(), page_size=2)
    dynamo_client, _fake, _store = build_client(
        catalog_backend="dynamo", dynamo_resource=fake
    )

    response = dynamo_client.get(SEARCH, params={"brand": "DynBrand"})

    assert response.status_code == 200
    assert response.json()["count"] == 3
    first = response.json()["products"][0]
    assert first["product_id"] == "dyn-1"
    assert first["stores"] == ["china_store", "mara_stores"]
    assert all(type(store) is str for store in first["stores"])
    assert set(first) == {"product_id", "name", "brand", "category", "stores"}
