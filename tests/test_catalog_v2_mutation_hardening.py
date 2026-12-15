"""Root mirror mutation killers for the catalog-v2 slice (run-1 survivors).

Mutmut collects only root ``tests/`` (see ``pyproject.toml``
``[tool.mutmut]`` + ``scripts/gates/mutation.sh``), so every pin here
targets a run-1 survivor class at the exact seam where it survived:

- ``postal_distance_km`` table precedence (bare known CEPs), ``% 430``
  formula boundaries, internal-space removal, and the exact pt-BR
  invalid detail (including the ``raw[6]`` non-digit discriminator).
- Seller search helpers called DIRECTLY (``_search_haystack``,
  ``_name_query_matches``, ``_brand_query_matches``,
  ``_category_query_matches``, ``_normalized_name_if_match`` wrapper):
  haystack composition, empty-query short-circuits, brand-only and
  category exact-vs-keyword-substring semantics.
- ``_select_best_coupon`` tie matrix (equal-pct first-purchase rules),
  ``_shipping_resource`` exact dicts, and
  ``DynamoCatalogSource.search_products`` category forwarding.
- Buyer tools: ``_search_validation_error`` field order incl. category,
  ``_map_search_product`` category passthrough, ``PaidTools``
  ``search_products`` params/failure echoes, and
  ``_product_catalog_search`` category threading.
- ``_append_v2_bucket`` (import-time generation, previously
  ``no tests``): direct calls with a monkeypatched empty catalog plus
  ``importlib.reload(sim_data.catalog)`` exact pins on
  first/rotation/last generated entries per bucket.
"""

import importlib
from decimal import Decimal
from types import SimpleNamespace

import pytest

import seller_api.main as seller_main
import sim_data.catalog as catalog_module
from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import (
    PaidTools,
    _map_search_product,
    _search_validation_error,
)
from seller_api.main import (
    DynamoCatalogSource,
    _brand_query_matches,
    _category_query_matches,
    _name_query_matches,
    _normalize_search_text,
    _normalized_name_if_match,
    _search_haystack,
    _select_best_coupon,
    _shipping_resource,
)
from sim_data.catalog import CATEGORY_KEYWORDS
from sim_data.postal_code_distance import postal_distance_km
from sim_data.price_derivation import derive_price_brl

CEP_DETAIL = "CEP inválido: informe 8 dígitos (ex.: 01310-000)"
ALL_STORES = ["china_store", "libre_store", "mara_stores"]
CHINA_LIBRE = ["china_store", "libre_store"]
LIBRE_MARA = ["libre_store", "mara_stores"]
CHINA_MARA = ["china_store", "mara_stores"]


# ---------------------------------------------------------------------------
# postal_distance_km: table precedence, formula boundaries, spaces, invalid
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cep", "expected"),
    [
        ("01310-000", 5.0),
        ("01310000", 5.0),
        ("01001-000", 1.0),
        ("01001000", 1.0),
        ("20000-000", 430.0),
        ("20000000", 430.0),
        ("30130-000", 45.0),
        ("30130000", 45.0),
        ("90000-000", 120.0),
        ("90000000", 120.0),
    ],
)
def test_postal_table_precedence_hyphen_and_bare(cep, expected):
    # Bare known CEPs distinguish table lookup from the % 430 formula
    # (e.g. 01310000: table 5.0 vs formula 25.0; 20000000: 430.0 vs 225.0).
    assert postal_distance_km(cep) == expected


@pytest.mark.parametrize(
    ("cep", "expected"),
    [
        ("00000-000", 5.0),
        ("00000000", 5.0),
        ("00429-000", 434.0),
        ("00429000", 434.0),
        ("00430-000", 5.0),
        ("00430000", 5.0),
        ("00431-000", 6.0),
        ("00100-000", 105.0),
        ("12345-678", 310.0),
        ("12345-000", 310.0),
        ("99999-000", 244.0),
        ("18109-899", 54.0),
        ("18109-000", 54.0),
        ("18109-999", 54.0),
        ("18109899", 54.0),
    ],
)
def test_postal_formula_edges_and_suffix_independence(cep, expected):
    assert postal_distance_km(cep) == expected


@pytest.mark.parametrize(
    "cep",
    [
        " 18109-899 ",
        "\t18109-899\n",
        "18109 - 899",
        "18109 899",
        "18 109 899",
        "18109- 899",
    ],
)
def test_postal_internal_and_surrounding_spaces_removed(cep):
    assert postal_distance_km(cep) == 54.0


def test_postal_bare_known_with_surrounding_spaces_uses_table():
    assert postal_distance_km(" 01310000 ") == 5.0


def test_postal_int_input_tolerated_via_str():
    result = postal_distance_km(18109899)
    assert result == 54.0
    assert isinstance(result, float)


@pytest.mark.parametrize(
    "cep",
    [
        "",
        " ",
        "abc",
        "1810-899",
        "181098999",
        "18109-89a",
        "18109-a99",
        "1810a-899",
        "18109/899",
        "18109-89",
        "18109-8999",
        "0131-0000",
        "18109--899",
        None,
        123,
        1.5,
        [],
    ],
)
def test_postal_invalid_raises_exact_detail(cep):
    with pytest.raises(ValueError) as excinfo:
        postal_distance_km(cep)
    assert excinfo.type is ValueError
    assert str(excinfo.value) == CEP_DETAIL


# ---------------------------------------------------------------------------
# Seller search helpers, direct
# ---------------------------------------------------------------------------
FULL_RECORD = {
    "name": "Alpha Thing",
    "brand": "ZebraBrand",
    "category": "electronics",
    "keywords": ["gadget", "super widget"],
}


def test_search_haystack_exact_composition_and_order():
    assert (
        _search_haystack(FULL_RECORD)
        == "alpha thing zebrabrand electronics gadget super widget"
    )
    assert _search_haystack({}) == ""
    assert (
        _search_haystack(
            {"name": None, "brand": None, "category": None, "keywords": None}
        )
        == ""
    )
    assert _search_haystack({"keywords": [123, "gadget"]}) == "123 gadget"
    # A plain-string keywords value iterates character by character.
    assert (
        _search_haystack(
            {"name": "A", "brand": "B", "category": "C", "keywords": "gadget"}
        )
        == "a b c g a d g e t"
    )


def test_normalize_search_text_diacritics_casefold_whitespace():
    assert _normalize_search_text("  ÁÉÍ  x\nY ") == "aei x y"
    assert _normalize_search_text("STRASSE ß") == "strasse ss"
    assert _normalize_search_text("") == ""
    assert _normalize_search_text("Café   AÇAÍ") == "cafe acai"


@pytest.mark.parametrize(
    ("record", "query", "expected"),
    [
        (FULL_RECORD, "", True),
        ({}, "", True),
        ({"brand": "Acme"}, "", True),
        (FULL_RECORD, "alpha", True),
        (FULL_RECORD, "pha thi", True),
        (FULL_RECORD, "zebrabrand", True),
        (FULL_RECORD, "electronics", True),
        (FULL_RECORD, "gadget", True),
        (FULL_RECORD, "super widget", True),
        (FULL_RECORD, "thing zebrabrand", True),
        (FULL_RECORD, "thing electronics", False),
        (FULL_RECORD, "alpha thing extra", False),
        (FULL_RECORD, "Alpha", False),
        ({}, "x", False),
        ({"name": None, "keywords": None}, "x", False),
        ({"name": "Café Açaí"}, "cafe", True),
        ({"name": "Café Açaí"}, "acai", True),
        ({"keywords": [123]}, "123", True),
    ],
)
def test_name_query_matches_haystack_semantics(record, query, expected):
    assert _name_query_matches(record, query) is expected


@pytest.mark.parametrize(
    ("record", "query", "expected"),
    [
        (FULL_RECORD, "", True),
        ({}, "", True),
        ({"brand": None}, "", True),
        ({"brand": None}, "x", False),
        ({}, "x", False),
        (FULL_RECORD, "zebrabrand", True),
        (FULL_RECORD, "zebra", True),
        (FULL_RECORD, "brand", True),
        (FULL_RECORD, "zebrabrandx", False),
        (FULL_RECORD, "alpha", False),
        (FULL_RECORD, "electronics", False),
        (FULL_RECORD, "gadget", False),
        (
            {"name": "Zebra Phone", "brand": "Acme", "keywords": ["zebra"]},
            "zebra",
            False,
        ),
        ({"brand": "Samsung Electronics"}, "electronics", True),
        ({"brand": "Samsung Electronics"}, "samsung elect", True),
        ({"brand": "Éclair Brand"}, "eclair", True),
    ],
)
def test_brand_query_matches_brand_only_semantics(record, query, expected):
    assert _brand_query_matches(record, query) is expected


@pytest.mark.parametrize(
    ("record", "query", "expected"),
    [
        (FULL_RECORD, "", True),
        ({}, "", True),
        ({"category": None, "keywords": None}, "", True),
        (FULL_RECORD, "electronics", True),
        (FULL_RECORD, "electr", False),
        (FULL_RECORD, "electronicsx", False),
        (FULL_RECORD, "lectronics", False),
        ({"category": "electronics", "keywords": []}, "electr", False),
        ({"category": "electronics"}, "electronics", True),
        ({"category": "Smart Home"}, "smart home", True),
        ({"category": "smart_home"}, "smart_home", True),
        ({"category": "smart home"}, "smart_home", False),
        ({"category": "Eletrônicos"}, "eletronicos", True),
        (FULL_RECORD, "gad", True),
        (FULL_RECORD, "gadget", True),
        (FULL_RECORD, "super widget", True),
        (FULL_RECORD, "super widg", True),
        (FULL_RECORD, "gadgets", False),
        ({"keywords": ["Áudio Pro"]}, "audio", True),
        ({"keywords": ["audio"]}, "audio", True),
        ({"category": None, "keywords": ["audio"]}, "audio", True),
        ({}, "audio", False),
        # Falsy category normalizes to "" (not a sentinel): the literal
        # query "xxxx" must not match a missing/None/empty category.
        ({}, "xxxx", False),
        ({"category": None, "keywords": []}, "xxxx", False),
        ({"category": "", "keywords": []}, "xxxx", False),
        ({"category": "xxxx", "keywords": []}, "xxxx", True),
        ({"category": "electronics", "keywords": []}, "audio", False),
        (
            {
                "name": "Audio Speaker",
                "category": "electronics",
                "keywords": [],
            },
            "audio",
            False,
        ),
    ],
)
def test_category_query_matches_exact_or_keyword_substring(record, query, expected):
    assert _category_query_matches(record, query) is expected


@pytest.mark.parametrize(
    ("record", "name_q", "brand_q", "category_q", "expected"),
    [
        (FULL_RECORD, "", "", "", "alpha thing"),
        (FULL_RECORD, "alpha", "", "", "alpha thing"),
        (FULL_RECORD, "alpha", "zebra", "", "alpha thing"),
        (FULL_RECORD, "alpha", "zebra", "electronics", "alpha thing"),
        (FULL_RECORD, "alpha", "zebra", "gad", "alpha thing"),
        (FULL_RECORD, "nope", "", "", None),
        (FULL_RECORD, "", "alpha", "", None),
        (FULL_RECORD, "", "", "electr", None),
        (FULL_RECORD, "alpha", "zebrabrandx", "", None),
        (FULL_RECORD, "alpha", "zebra", "gadgets", None),
        ({}, "", "", "", ""),
        ({}, "x", "", "", None),
        ({"name": "  Café   Açaí  "}, "", "", "", "cafe acai"),
        ({"name": None}, "", "", "", ""),
    ],
)
def test_normalized_name_if_match_wrapper(
    record, name_q, brand_q, category_q, expected
):
    assert _normalized_name_if_match(record, name_q, brand_q, category_q) == expected


def test_normalized_name_if_match_default_category_arg():
    assert _normalized_name_if_match(FULL_RECORD, "alpha", "zebra") == "alpha thing"
    assert _normalized_name_if_match(FULL_RECORD, "alpha", "zebra", "") == "alpha thing"


# ---------------------------------------------------------------------------
# _select_best_coupon tie matrix
# ---------------------------------------------------------------------------
class _CouponStubSource:
    def __init__(self, coupons):
        self._coupons = coupons

    def list_coupons(self):
        return self._coupons


def _stub_coupon(pct, first_only):
    return {
        "store": "libre_store",
        "discount_pct": pct,
        "first_purchase_only": first_only,
        "min_total_brl": 0.0,
        "category": None,
    }


def _select(entries, first_purchases):
    coupons = {
        code: _stub_coupon(pct, first_only) for code, (pct, first_only) in entries
    }
    return _select_best_coupon(
        "libre_store",
        200.0,
        [],
        first_purchases,
        source=_CouponStubSource(coupons),
    )


@pytest.mark.parametrize(
    ("entries", "first_purchases", "expected_code"),
    [
        ([], ["libre_store"], None),
        ([("A10F", (10.0, True))], ["libre_store"], "A10F"),
        # Equal pct: first-purchase candidate replaces non-first incumbent.
        ([("A10", (10.0, False)), ("B10F", (10.0, True))], ["libre_store"], "B10F"),
        # Equal pct: non-first candidate does NOT replace first incumbent.
        ([("B10F", (10.0, True)), ("A10", (10.0, False))], ["libre_store"], "B10F"),
        # Equal pct: first candidate does NOT replace first incumbent.
        ([("A10F", (10.0, True)), ("B10F", (10.0, True))], ["libre_store"], "A10F"),
        # Equal pct: neither first -> incumbent kept.
        ([("A10", (10.0, False)), ("B10", (10.0, False))], ["libre_store"], "A10"),
        # Greater pct replaces any incumbent.
        ([("A10F", (10.0, True)), ("B20", (20.0, False))], ["libre_store"], "B20"),
        ([("A10", (10.0, False)), ("B20F", (20.0, True))], ["libre_store"], "B20F"),
        ([("A10F", (10.0, True)), ("B20F", (20.0, True))], ["libre_store"], "B20F"),
        # Lesser pct never replaces, first or not.
        ([("A20", (20.0, False)), ("B10F", (10.0, True))], ["libre_store"], "A20"),
        ([("A20F", (20.0, True)), ("B10", (10.0, False))], ["libre_store"], "A20F"),
        ([("A20F", (20.0, True)), ("B10F", (10.0, True))], ["libre_store"], "A20F"),
        # Three-coupon sequences.
        (
            [
                ("A10", (10.0, False)),
                ("B10F", (10.0, True)),
                ("C10F", (10.0, True)),
            ],
            ["libre_store"],
            "B10F",
        ),
        (
            [
                ("A10", (10.0, False)),
                ("B10F", (10.0, True)),
                ("C10", (10.0, False)),
                ("D20", (20.0, False)),
            ],
            ["libre_store"],
            "D20",
        ),
        (
            [
                ("A10F", (10.0, True)),
                ("B20", (20.0, False)),
                ("C20F", (20.0, True)),
            ],
            ["libre_store"],
            "C20F",
        ),
        (
            [
                ("A20", (20.0, False)),
                ("B20F", (20.0, True)),
                ("C20F", (20.0, True)),
            ],
            ["libre_store"],
            "B20F",
        ),
        # First-purchase coupons are ineligible without first purchase.
        ([("A10", (10.0, False)), ("B10F", (10.0, True))], [], "A10"),
        ([("B20F", (20.0, True))], [], None),
        ([("B20F", (20.0, True))], None, None),
    ],
)
def test_select_best_coupon_tie_matrix(entries, first_purchases, expected_code):
    code, coupon = _select(entries, first_purchases)
    assert code == expected_code
    if expected_code is None:
        assert coupon is None
    else:
        assert coupon is not None
        assert coupon["discount_pct"] == dict(entries)[expected_code][0]


# ---------------------------------------------------------------------------
# _shipping_resource exact dicts
# ---------------------------------------------------------------------------
def test_shipping_resource_libre_18109_exact():
    body = {
        "store": "libre_store",
        "postal_code": "18109-899",
        "cart": [{"product_id": "fone-xyz", "qty": 1}],
    }
    assert _shipping_resource(body) == {
        "store": "libre_store",
        "postal_code": "18109-899",
        "options": [
            {"method": "standard", "cost": 21.92, "eta_days": 7},
            {"method": "express", "cost": 21.92, "eta_days": 2},
        ],
    }


def test_shipping_resource_libre_bare_cep_echoed_empty_cart():
    body = {"store": "libre_store", "postal_code": "18109899", "cart": []}
    assert _shipping_resource(body) == {
        "store": "libre_store",
        "postal_code": "18109899",
        "options": [
            {"method": "standard", "cost": 21.92, "eta_days": 7},
            {"method": "express", "cost": 21.92, "eta_days": 2},
        ],
    }


def test_shipping_resource_china_18109_exact():
    body = {"store": "china_store", "postal_code": "18109-899", "cart": []}
    assert _shipping_resource(body) == {
        "store": "china_store",
        "postal_code": "18109-899",
        "options": [
            {"method": "standard", "cost": 14.76, "eta_days": 15},
            {"method": "express", "cost": 14.76, "eta_days": 3},
        ],
    }


def test_shipping_resource_mara_below_and_above_threshold():
    below = {
        "store": "mara_stores",
        "postal_code": "18109-899",
        "cart": [{"product_id": "fone-abc", "qty": 1}],
    }
    assert _shipping_resource(below) == {
        "store": "mara_stores",
        "postal_code": "18109-899",
        "options": [
            {"method": "standard", "cost": 20.0, "eta_days": 5},
            {"method": "express", "cost": 20.0, "eta_days": 2},
        ],
    }
    above = {
        "store": "mara_stores",
        "postal_code": "18109-899",
        "cart": [{"product_id": "fone-xyz", "qty": 1}],
    }
    assert _shipping_resource(above) == {
        "store": "mara_stores",
        "postal_code": "18109-899",
        "options": [
            {"method": "standard", "cost": 0.0, "eta_days": 5},
            {"method": "express", "cost": 0.0, "eta_days": 2},
        ],
    }


def test_shipping_resource_mara_exact_threshold_boundary(monkeypatch):
    monkeypatch.setitem(
        seller_main.CATALOG["fone-abc"]["prices_by_store"], "mara_stores", 199.0
    )
    at_body = {
        "store": "mara_stores",
        "postal_code": "18109-899",
        "cart": [{"product_id": "fone-abc", "qty": 1}],
    }
    assert _shipping_resource(at_body)["options"][0]["cost"] == 0.0

    monkeypatch.setitem(
        seller_main.CATALOG["fone-abc"]["prices_by_store"], "mara_stores", 198.99
    )
    assert _shipping_resource(at_body)["options"][0]["cost"] == 20.0


@pytest.mark.parametrize(
    "body",
    [
        {"store": "libre_store", "postal_code": "abc", "cart": []},
        {"store": "libre_store", "cart": [{"product_id": "fone-xyz", "qty": 1}]},
    ],
)
def test_shipping_resource_invalid_or_missing_cep_raises_exact(body):
    with pytest.raises(seller_main._UnknownReference) as excinfo:
        _shipping_resource(body)
    assert str(excinfo.value) == CEP_DETAIL


def test_shipping_resource_unknown_store_raises_exact():
    body = {"store": "nope", "postal_code": "18109-899", "cart": []}
    with pytest.raises(seller_main._UnknownReference) as excinfo:
        _shipping_resource(body)
    assert str(excinfo.value) == "unknown store: nope"


def test_shipping_resource_missing_store_raises_exact_empty_detail():
    body = {"postal_code": "01310-000", "cart": []}
    with pytest.raises(seller_main._UnknownReference) as excinfo:
        _shipping_resource(body)
    assert str(excinfo.value) == "unknown store: "


# ---------------------------------------------------------------------------
# DynamoCatalogSource.search_products: category forwarding + pagination
# ---------------------------------------------------------------------------
ITEM_A = {
    "product_id": "prod_a",
    "name": "Alpha Speaker",
    "brand": "Acme",
    "prices_by_store": {
        "libre_store": Decimal("10.50"),
        "china_store": Decimal("11.00"),
    },
    "weight_kg": Decimal("0.3"),
    "category": "electronics",
    "keywords": ["audio", "som"],
}
ITEM_B = {
    "product_id": "prod_b",
    "name": "Beta Phone",
    "brand": "Acme",
    "prices_by_store": {"libre_store": Decimal(20)},
    "weight_kg": Decimal("0.2"),
    "category": "phones",
    "keywords": ["celular"],
}
RECORD_A = {
    "product_id": "prod_a",
    "name": "Alpha Speaker",
    "brand": "Acme",
    "category": "electronics",
    "prices_by_store": {"libre_store": 10.5, "china_store": 11.0},
}
RECORD_B = {
    "product_id": "prod_b",
    "name": "Beta Phone",
    "brand": "Acme",
    "category": "phones",
    "prices_by_store": {"libre_store": 20.0},
}


class _SearchTable:
    def __init__(self, resource):
        self._resource = resource

    def scan(self, **kwargs):
        self._resource.scan_calls.append(dict(kwargs))
        if len(self._resource.scan_calls) > 40:
            raise AssertionError("scan pagination did not terminate")
        if "ExclusiveStartKey" not in kwargs:
            return {
                "Items": [dict(ITEM_A)],
                "LastEvaluatedKey": {"product_id": "prod_a"},
            }
        return {"Items": [dict(ITEM_B)]}


class _SearchResource:
    def __init__(self):
        self.table_names = []
        self.scan_calls = []

    def Table(self, name):
        self.table_names.append(name)
        return _SearchTable(self)


def _dynamo_search_source():
    resource = _SearchResource()
    return DynamoCatalogSource(resource), resource


def test_dynamo_search_category_forwarded_keyword_hit_exact():
    source, resource = _dynamo_search_source()

    result = source.search_products(None, None, category="audio")

    assert result == [RECORD_A]
    assert all(type(price) is float for price in result[0]["prices_by_store"].values())
    assert resource.table_names == ["product-catalog"]
    assert resource.scan_calls == [
        {"ConsistentRead": True},
        {
            "ConsistentRead": True,
            "ExclusiveStartKey": {"product_id": "prod_a"},
        },
    ]


def test_dynamo_search_category_exact_and_partial_field():
    source, _resource = _dynamo_search_source()

    assert source.search_products(None, None, category="phones") == [RECORD_B]
    # Partial category-field text must not match, and dropping the
    # category argument entirely would return both records here.
    assert source.search_products(None, None, category="electr") == []
    assert source.search_products(None, None, category="electronics") == [RECORD_A]


def test_dynamo_search_name_brand_and_triangulation():
    source, resource = _dynamo_search_source()

    assert source.search_products("alpha", None) == [RECORD_A]
    assert source.search_products(None, "acme") == [RECORD_A, RECORD_B]
    assert source.search_products("alpha", "acme", category="phones") == []
    assert source.search_products(None, None) == [RECORD_A, RECORD_B]
    assert len(resource.scan_calls) == 8


# ---------------------------------------------------------------------------
# Buyer tools: validation order, mapping, search params/failures, threading
# ---------------------------------------------------------------------------
class _RawTransport:
    """Records raw positional args (arg-count mutants stay observable)."""

    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.calls = []

    def request(self, *args):
        self.calls.append(args)
        if self._exc is not None:
            raise self._exc
        return self._response


class _StubExecutor:
    def __init__(self, transport="missing"):
        if transport != "missing":
            self.transport = transport
        self.execute_calls = []

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        raise AssertionError("search_products must never execute a paid call")


def _response(body, status=200):
    return SimpleNamespace(status_code=status, json_body=body)


@pytest.mark.parametrize(
    ("name", "brand", "store", "category", "expected"),
    [
        ("fone", "XYZ", "libre_store", "phones", None),
        ("fone", "XYZ", "libre_store", None, None),
        ("fone", "XYZ", "libre_store", " phones ", None),
        (
            "fone",
            "XYZ",
            "libre_store",
            "",
            {"error": "validation_error", "field": "category"},
        ),
        (
            "fone",
            "XYZ",
            "libre_store",
            "  ",
            {"error": "validation_error", "field": "category"},
        ),
        (
            "fone",
            "XYZ",
            "libre_store",
            123,
            {"error": "validation_error", "field": "category"},
        ),
        (
            "fone",
            "XYZ",
            "libre_store",
            b"phones",
            {"error": "validation_error", "field": "category"},
        ),
        (
            "fone",
            "XYZ",
            "libre_store",
            [],
            {"error": "validation_error", "field": "category"},
        ),
        ("fone", "XYZ", "", 123, {"error": "validation_error", "field": "category"}),
        ("fone", "", "", 123, {"error": "validation_error", "field": "brand"}),
        ("", "", "", "  ", {"error": "validation_error", "field": "name"}),
        (
            123,
            "XYZ",
            "libre_store",
            123,
            {"error": "validation_error", "field": "name"},
        ),
        ("fone", "XYZ", "", "phones", {"error": "validation_error", "field": "store"}),
        ("fone", "XYZ", 123, "phones", {"error": "validation_error", "field": "store"}),
        (None, None, None, None, None),
    ],
)
def test_search_validation_error_category_order(name, brand, store, category, expected):
    assert _search_validation_error(name, brand, store, category) == expected


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (
            {
                "product_id": "p1",
                "name": "Phone One",
                "brand": "Acme",
                "category": "phones",
                "stores": ["libre_store"],
            },
            {
                "product_id": "p1",
                "name": "Phone One",
                "brand": "Acme",
                "category": "phones",
                "stores": ["libre_store"],
            },
        ),
        (
            {
                "product_id": "p2",
                "name": "Phone Two",
                "brand": "Acme",
                "category": "",
                "stores": ["libre_store", 123, None, "mara_stores"],
            },
            {
                "product_id": "p2",
                "name": "Phone Two",
                "brand": "Acme",
                "category": "",
                "stores": ["libre_store", "mara_stores"],
            },
        ),
        (
            {
                "product_id": "p3",
                "name": "Phone Three",
                "brand": "Acme",
                "category": 123,
                "stores": "libre_store",
            },
            {
                "product_id": "p3",
                "name": "Phone Three",
                "brand": "Acme",
                "category": 123,
                "stores": [],
            },
        ),
    ],
)
def test_map_search_product_category_value_passthrough(item, expected):
    assert _map_search_product(item) == expected


@pytest.mark.parametrize(
    ("kwargs", "params"),
    [
        ({"category": "phones"}, {"category": "phones"}),
        (
            {"name": "fone", "brand": "XYZ", "category": "audio"},
            {"name": "fone", "brand": "XYZ", "category": "audio"},
        ),
        ({"category": ""}, {"category": ""}),
        (
            {"name": "", "brand": "", "category": ""},
            {"name": "", "brand": "", "category": ""},
        ),
        ({"name": "fone", "category": None}, {"name": "fone"}),
        ({}, {}),
    ],
)
def test_search_products_params_category_threading(kwargs, params):
    body = {"products": [], "count": 0}
    transport = _RawTransport(_response(body))
    executor = _StubExecutor(transport)
    paid = PaidTools(executor)

    assert paid.search_products(**kwargs) == body
    assert transport.calls == [("GET", "/catalog/products/search", params, None, None)]
    assert list(transport.calls[0][2]) == list(params)
    assert executor.execute_calls == []


def test_search_products_failure_payloads_echo_category_value():
    missing = PaidTools(_StubExecutor())
    assert missing.search_products(name="fone", category="audio") == {
        "error": "catalog_unavailable",
        "name": "fone",
        "brand": None,
        "category": "audio",
    }
    assert missing.search_products(category="audio") == {
        "error": "catalog_unavailable",
        "name": None,
        "brand": None,
        "category": "audio",
    }

    timeout_transport = _RawTransport(exc=SellerTimeoutError("slow"))
    timeout_executor = _StubExecutor(timeout_transport)
    timeout_paid = PaidTools(timeout_executor)
    assert timeout_paid.search_products(name="fone", brand="XYZ", category="audio") == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": "XYZ",
        "category": "audio",
    }
    assert timeout_executor.execute_calls == []

    status_transport = _RawTransport(_response({"x": 1}, status=503))
    status_executor = _StubExecutor(status_transport)
    status_paid = PaidTools(status_executor)
    assert status_paid.search_products(name="fone", brand="XYZ", category="audio") == {
        "error": "unexpected_status_503",
        "name": "fone",
        "brand": "XYZ",
        "category": "audio",
        "status": 503,
    }
    assert status_executor.execute_calls == []


SEARCH_ITEM_WITH_CATEGORY = {
    "product_id": "p1",
    "name": "Phone One",
    "brand": "Acme",
    "category": "phones",
    "stores": ["libre_store", 42, "mara_stores"],
    "extra": "drop",
}
SEARCH_MAPPED_WITH_CATEGORY = {
    "product_id": "p1",
    "name": "Phone One",
    "brand": "Acme",
    "category": "phones",
    "stores": ["libre_store", "mara_stores"],
}


def test_product_catalog_search_threads_category_to_transport():
    transport = _RawTransport(
        _response({"products": [dict(SEARCH_ITEM_WITH_CATEGORY)], "count": 999})
    )
    executor = _StubExecutor(transport)
    paid = PaidTools(executor)

    assert paid._product_catalog_search(
        "fone", "Acme", "libre_store", category="phones"
    ) == {"products": [dict(SEARCH_MAPPED_WITH_CATEGORY)], "count": 1}
    assert transport.calls == [
        (
            "GET",
            "/catalog/products/search",
            {"name": "fone", "brand": "Acme", "category": "phones"},
            None,
            None,
        )
    ]

    transport.calls.clear()
    assert paid._product_catalog_search("fone", "Acme", "libre_store") == {
        "products": [dict(SEARCH_MAPPED_WITH_CATEGORY)],
        "count": 1,
    }
    assert transport.calls == [
        (
            "GET",
            "/catalog/products/search",
            {"name": "fone", "brand": "Acme"},
            None,
            None,
        )
    ]
    assert executor.execute_calls == []


def test_product_catalog_search_spy_receives_category_kwarg():
    executor = _StubExecutor(_RawTransport(_response({})))
    paid = PaidTools(executor)
    seen = {}

    def spy(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return {"products": [dict(SEARCH_ITEM_WITH_CATEGORY)], "count": 999}

    paid.search_products = spy

    assert paid._product_catalog_search(
        "fone", "Acme", "libre_store", category="phones"
    ) == {"products": [dict(SEARCH_MAPPED_WITH_CATEGORY)], "count": 1}
    assert seen["args"] == ()
    assert seen["kwargs"] == {
        "name": "fone",
        "brand": "Acme",
        "category": "phones",
    }

    seen.clear()
    paid._product_catalog_search("fone", "Acme", None)
    assert seen["kwargs"] == {"name": "fone", "brand": "Acme", "category": None}


@pytest.mark.parametrize(
    ("name", "brand", "store", "category", "field"),
    [
        ("fone", "Acme", "libre_store", "", "category"),
        ("fone", "Acme", "libre_store", 123, "category"),
        ("fone", "Acme", "", 123, "category"),
        ("fone", "", "", 123, "brand"),
        ("", "", "", 123, "name"),
    ],
)
def test_product_catalog_search_category_validation_zero_transport(
    name, brand, store, category, field
):
    transport = _RawTransport(_response({"products": [], "count": 0}))
    paid = PaidTools(_StubExecutor(transport))

    assert paid._product_catalog_search(name, brand, store, category=category) == {
        "error": "validation_error",
        "field": field,
    }
    assert transport.calls == []


def test_product_catalog_search_timeout_echoes_category():
    transport = _RawTransport(exc=SellerTimeoutError("slow"))
    paid = PaidTools(_StubExecutor(transport))

    assert paid._product_catalog_search(
        "fone", "Acme", "libre_store", category="audio"
    ) == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": "Acme",
        "category": "audio",
    }


# ---------------------------------------------------------------------------
# _append_v2_bucket direct calls (monkeypatched empty catalog)
# ---------------------------------------------------------------------------
def _expected_record(name, brand, anchor, weight, category, stores, product_id):
    return {
        "name": name,
        "brand": brand,
        "prices_by_store": {
            store: derive_price_brl(store, product_id, anchor) for store in stores
        },
        "weight_kg": weight,
        "category": category,
    }


def test_append_v2_bucket_direct_exact_generation_and_target_cutoff(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "testcat",
        3,
        "zz",
        5,
        [("Alpha Line", "BrandA", 100, 0.5), ("Beta Line", "BrandB", 200, 1.5)],
        ["V1", "V2", "V3"],
    )

    # Line-major / variant-minor; seq 5 hits target=5 and returns before
    # Beta Line V3 would be appended.
    assert list(fresh) == [
        "prod_3001zz170",
        "prod_3002zz307",
        "prod_3003zz444",
        "prod_3004zz581",
        "prod_3005zz718",
    ]
    assert fresh == {
        "prod_3001zz170": _expected_record(
            "Alpha Line V1",
            "BrandA",
            100,
            0.5,
            "testcat",
            ALL_STORES,
            "prod_3001zz170",
        ),
        "prod_3002zz307": _expected_record(
            "Alpha Line V2",
            "BrandA",
            100,
            0.5,
            "testcat",
            CHINA_LIBRE,
            "prod_3002zz307",
        ),
        "prod_3003zz444": _expected_record(
            "Alpha Line V3",
            "BrandA",
            100,
            0.5,
            "testcat",
            LIBRE_MARA,
            "prod_3003zz444",
        ),
        "prod_3004zz581": _expected_record(
            "Beta Line V1",
            "BrandB",
            200,
            1.5,
            "testcat",
            CHINA_MARA,
            "prod_3004zz581",
        ),
        "prod_3005zz718": _expected_record(
            "Beta Line V2",
            "BrandB",
            200,
            1.5,
            "testcat",
            ALL_STORES,
            "prod_3005zz718",
        ),
    }


def test_append_v2_bucket_direct_empty_variant_strip_and_padding(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "solo", 0, "aa", 1, [("Solo Line", "BBrand", 50, 2.0)], [""]
    )

    assert fresh == {
        "prod_0001aa137": _expected_record(
            "Solo Line", "BBrand", 50, 2.0, "solo", ALL_STORES, "prod_0001aa137"
        )
    }


def test_append_v2_bucket_direct_rotation_wrap_and_suffix_padding(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)

    catalog_module._append_v2_bucket(
        "padcat",
        0,
        "zz",
        9,
        [("Pad Line", "PBrand", 10, 0.1)],
        ["V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9"],
    )

    assert list(fresh) == [
        "prod_0001zz137",
        "prod_0002zz274",
        "prod_0003zz411",
        "prod_0004zz548",
        "prod_0005zz685",
        "prod_0006zz822",
        "prod_0007zz959",
        "prod_0008zz096",
        "prod_0009zz233",
    ]
    assert [list(r["prices_by_store"]) for r in fresh.values()] == [
        ALL_STORES,
        CHINA_LIBRE,
        LIBRE_MARA,
        CHINA_MARA,
        ALL_STORES,
        CHINA_LIBRE,
        LIBRE_MARA,
        CHINA_MARA,
        ALL_STORES,
    ]
    for seq, (pid, record) in enumerate(fresh.items(), start=1):
        assert record == _expected_record(
            f"Pad Line V{seq}",
            "PBrand",
            10,
            0.1,
            "padcat",
            list(record["prices_by_store"]),
            pid,
        )
    assert fresh["prod_0008zz096"]["name"] == "Pad Line V8"


def test_append_v2_bucket_direct_target_beyond_combos_and_empty_inputs(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)
    catalog_module._append_v2_bucket(
        "onlycat", 1, "oo", 99, [("Only Line", "OBrand", 10, 1.0)], ["A", "B"]
    )
    assert list(fresh) == ["prod_1001oo148", "prod_1002oo285"]
    assert fresh["prod_1001oo148"] == _expected_record(
        "Only Line A", "OBrand", 10, 1.0, "onlycat", ALL_STORES, "prod_1001oo148"
    )
    assert fresh["prod_1002oo285"] == _expected_record(
        "Only Line B", "OBrand", 10, 1.0, "onlycat", CHINA_LIBRE, "prod_1002oo285"
    )

    fresh.clear()
    catalog_module._append_v2_bucket("emptycat", 1, "oo", 5, [], ["A"])
    assert fresh == {}
    catalog_module._append_v2_bucket(
        "emptycat", 1, "oo", 5, [("Only Line", "OBrand", 10, 1.0)], []
    )
    assert fresh == {}


# ---------------------------------------------------------------------------
# Catalog-dedupe slice (run-2 survivors, root-collected): mutmut sees only
# tests/, so the sim-data dedupe pins are mirrored here compactly. The
# emit-arg None mutants only bite dedupe_storage_variants=True (None is
# falsy, like the default False the direct tests above already pin).
# ---------------------------------------------------------------------------
def _dedupe_bucket(target):
    catalog_module._append_v2_bucket(
        "phones", 0, "aa", target,
        [("Fake Phone X", "FakeBrand", 100, 0.2)],
        ["128GB", "256GB", "512GB"],
        dedupe_storage_variants=True,
    )


# Hash-min winner of seq 1..3 (and of seq 1..2): prod_0002aa274, whose own
# seq-2 rotation is CHINA_LIBRE; the record is identical via either emit.
_DEDUPE_WINNER = {
    "prod_0002aa274": _expected_record(
        "Fake Phone X 256GB", "FakeBrand", 100, 0.2, "phones",
        CHINA_LIBRE, "prod_0002aa274",
    )
}


def test_append_v2_bucket_dedupe_line_end_emit(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)
    _dedupe_bucket(99)  # line completes; emit happens at line end
    assert fresh == _DEDUPE_WINNER


def test_append_v2_bucket_dedupe_cutoff_flush_emit(monkeypatch):
    fresh = {}
    monkeypatch.setattr(catalog_module, "CATALOG", fresh)
    _dedupe_bucket(2)  # seq 2 hits target; emit happens at the cutoff flush
    assert fresh == _DEDUPE_WINNER


_DEDUPE_KEY_ROWS = [
    ("Apple iPhone 17 256GB", "Apple", ("apple", "iphone")),
    ("Apple iPhone 17 Case Silicone", "Apple",
     ("apple", "apple iphone 17 case silicone")),
    ("Apple iPhone 17 Capa de Silicone", "Apple",
     ("apple", "apple iphone 17 capa de silicone")),
    ("Apple iPhone 17 Case Capa de Silicone", "Apple",
     ("apple", "apple iphone 17 case capa de silicone")),
    ("Samsung iPhone 17 256GB", "Samsung", ("samsung", "samsung iphone 17")),
    ("Samsung Galaxy S25 256GB", "Samsung", ("samsung", "samsung galaxy s25")),
    ("Samsung Galaxy S25 1TB", "Samsung", ("samsung", "samsung galaxy s25")),
]


def test_catalog_dedupe_key_literals():
    for name, brand, expected in _DEDUPE_KEY_ROWS:
        product = {"name": name, "brand": brand}
        assert catalog_module._catalog_dedupe_key(product) == expected


def test_is_iphone_cluster_name_exclusion_words_direct():
    excluded = [
        "apple iphone 17 case silicone",
        "apple iphone 17 capa de silicone",
        "apple iphone 17 case capa de silicone",
    ]
    for name in excluded:
        assert catalog_module._is_iphone_cluster_name("apple", name) is False
    assert catalog_module._is_iphone_cluster_name("apple", "apple iphone 17 256gb")
    assert not catalog_module._is_iphone_cluster_name(
        "samsung", "samsung iphone 17 256gb"
    )


def test_collapse_close_clusters_exactly_two_entry_groups():
    fake = {
        "prod_1004el730": {"name": "Apple iPhone 16e 128GB", "brand": "Apple"},
        "prod_1011el9w4": {"name": "Apple iPhone 17 256GB", "brand": "Apple"},
        "prod_0001aa137": {"name": "Fake Phone X 128GB", "brand": "FakeBrand"},
        "prod_0002aa274": {"name": "Fake Phone X 256GB", "brand": "FakeBrand"},
        "solo-s25": {"name": "Samsung Galaxy S25 256GB", "brand": "Samsung"},
    }
    catalog_module._collapse_close_clusters(fake)
    assert list(fake) == ["prod_1004el730", "prod_0002aa274", "solo-s25"]


# ---------------------------------------------------------------------------
# Reload: import-time generation pins (first / rotation / last per bucket)
# ---------------------------------------------------------------------------
RELOAD_ROWS = [
    # (product_id, name, brand, category, weight, stores, anchor)
    # Phones rows are the 11 storage-dedupe representatives only.
    (
        "prod_5003ph466",
        "Samsung Galaxy A07 512GB",
        "Samsung",
        "phones",
        0.2,
        LIBRE_MARA,
        899,
    ),
    (
        "prod_5004ph603",
        "Samsung Galaxy A27 128GB",
        "Samsung",
        "phones",
        0.2,
        CHINA_MARA,
        1399,
    ),
    (
        "prod_5007ph014",
        "Samsung Galaxy S25 FE 128GB",
        "Samsung",
        "phones",
        0.2,
        LIBRE_MARA,
        3499,
    ),
    (
        "prod_5010ph425",
        "Motorola Moto G55 128GB",
        "Motorola",
        "phones",
        0.2,
        CHINA_LIBRE,
        1099,
    ),
    (
        "prod_5015ph110",
        "Motorola Moto G85 512GB",
        "Motorola",
        "phones",
        0.2,
        LIBRE_MARA,
        1599,
    ),
    (
        "prod_5018ph521",
        "Xiaomi Redmi 15 512GB",
        "Xiaomi",
        "phones",
        0.2,
        CHINA_LIBRE,
        999,
    ),
    (
        "prod_5020ph795",
        "POCO X8 Pro 256GB",
        "POCO",
        "phones",
        0.2,
        CHINA_MARA,
        1799,
    ),
    (
        "prod_5023ph206",
        "Realme C75 256GB",
        "Realme",
        "phones",
        0.2,
        LIBRE_MARA,
        849,
    ),
    (
        "prod_5027ph754",
        "Infinix Note 50 512GB",
        "Infinix",
        "phones",
        0.2,
        LIBRE_MARA,
        1199,
    ),
    (
        "prod_5033ph576",
        "Asus ROG Phone 9 512GB",
        "Asus",
        "phones",
        0.25,
        ALL_STORES,
        5499,
    ),
    (
        "prod_5034ph713",
        "Samsung Galaxy Z Flip 7 128GB",
        "Samsung",
        "phones",
        0.2,
        CHINA_LIBRE,
        5999,
    ),
    (
        "prod_6001au203",
        "JBL Tune 520BT Headset Bluetooth Preto",
        "JBL",
        "audio",
        0.3,
        ALL_STORES,
        299,
    ),
    (
        "prod_6002au340",
        "JBL Tune 520BT Headset Bluetooth Branco",
        "JBL",
        "audio",
        0.3,
        CHINA_LIBRE,
        299,
    ),
    (
        "prod_6004au614",
        "Sony WH-CH520 Headphones Wireless Preto",
        "Sony",
        "audio",
        0.25,
        CHINA_MARA,
        349,
    ),
    (
        "prod_6005au751",
        "Sony WH-CH520 Headphones Wireless Branco",
        "Sony",
        "audio",
        0.25,
        ALL_STORES,
        349,
    ),
    (
        "prod_6031au313",
        "Amazon Echo Dot Smart Speaker Preto",
        "Amazon",
        "audio",
        0.3,
        LIBRE_MARA,
        449,
    ),
    (
        "prod_6032au450",
        "Amazon Echo Dot Smart Speaker Branco",
        "Amazon",
        "audio",
        0.3,
        CHINA_MARA,
        449,
    ),
    (
        "prod_7001gp214",
        "Logitech G PRO X TKL Keyboard",
        "Logitech",
        "gaming_pc",
        1.0,
        ALL_STORES,
        899,
    ),
    (
        "prod_7002gp351",
        "Logitech G PRO X TKL Keyboard Edicao Limitada",
        "Logitech",
        "gaming_pc",
        1.0,
        CHINA_LIBRE,
        899,
    ),
    (
        "prod_7004gp625",
        "Razer Huntsman V3 Keyboard",
        "Razer",
        "gaming_pc",
        1.1,
        CHINA_MARA,
        1299,
    ),
    (
        "prod_7005gp762",
        "Razer Huntsman V3 Keyboard Edicao Limitada",
        "Razer",
        "gaming_pc",
        1.1,
        ALL_STORES,
        1299,
    ),
    (
        "prod_7033gp598",
        "Corsair Vengeance 16GB DDR5 Memory Pro",
        "Corsair",
        "gaming_pc",
        0.05,
        ALL_STORES,
        399,
    ),
    (
        "prod_7034gp735",
        "NVIDIA GeForce RTX 5060 Graphics Card",
        "NVIDIA",
        "gaming_pc",
        1.0,
        CHINA_LIBRE,
        2899,
    ),
    (
        "prod_8001sh225",
        "Amazon Echo Pop Smart Speaker Branco",
        "Amazon",
        "smart_home",
        0.3,
        ALL_STORES,
        279,
    ),
    (
        "prod_8002sh362",
        "Amazon Echo Pop Smart Speaker Preto",
        "Amazon",
        "smart_home",
        0.3,
        CHINA_LIBRE,
        279,
    ),
    (
        "prod_8004sh636",
        "Amazon Echo Show 8 Smart Display Branco",
        "Amazon",
        "smart_home",
        1.0,
        CHINA_MARA,
        749,
    ),
    (
        "prod_8005sh773",
        "Amazon Echo Show 8 Smart Display Preto",
        "Amazon",
        "smart_home",
        1.0,
        ALL_STORES,
        749,
    ),
    (
        "prod_8029sh061",
        "LG WashTower Smart Washer Lavadora Preto",
        "LG",
        "smart_home",
        65.0,
        ALL_STORES,
        5499,
    ),
    (
        "prod_8030sh198",
        "LG WashTower Smart Washer Lavadora Inox",
        "LG",
        "smart_home",
        65.0,
        CHINA_LIBRE,
        5499,
    ),
    (
        "prod_9001ac236",
        "Anker PowerCore 20000 Power Bank",
        "Anker",
        "accessories",
        0.4,
        ALL_STORES,
        229,
    ),
    (
        "prod_9002ac373",
        "Anker PowerCore 20000 Power Bank Premium",
        "Anker",
        "accessories",
        0.4,
        CHINA_LIBRE,
        229,
    ),
    (
        "prod_9004ac647",
        "Baseus MagSafe Charger Carregador Magnetico",
        "Baseus",
        "accessories",
        0.2,
        CHINA_MARA,
        189,
    ),
    (
        "prod_9005ac784",
        "Baseus MagSafe Charger Carregador Magnetico Premium",
        "Baseus",
        "accessories",
        0.2,
        ALL_STORES,
        189,
    ),
    (
        "prod_9029ac072",
        "Suporte Notebook Stand de Aluminio Premium",
        "Multilaser",
        "accessories",
        0.6,
        ALL_STORES,
        179,
    ),
    (
        "prod_9030ac209",
        "Suporte Notebook Stand de Aluminio Compact",
        "Multilaser",
        "accessories",
        0.6,
        CHINA_LIBRE,
        179,
    ),
]


def test_append_v2_bucket_reload_regenerates_exact_entries():
    importlib.reload(catalog_module)
    catalog = catalog_module.CATALOG

    assert len(catalog) == 240
    counts = {}
    for record in catalog.values():
        counts[record["category"]] = counts.get(record["category"], 0) + 1
    assert counts == {
        "electronics": 26,
        "hardware": 26,
        "furniture": 24,
        "software": 27,
        "phones": 11,
        "audio": 32,
        "gaming_pc": 34,
        "smart_home": 30,
        "accessories": 30,
    }

    for pid, name, brand, category, weight, stores, anchor in RELOAD_ROWS:
        record = catalog[pid]
        assert record["name"] == name, pid
        assert record["brand"] == brand, pid
        assert record["category"] == category, pid
        assert record["weight_kg"] == weight, pid
        assert list(record["prices_by_store"]) == stores, pid
        assert record["prices_by_store"] == {
            store: derive_price_brl(store, pid, anchor) for store in stores
        }, pid
        assert record["keywords"] == sorted(CATEGORY_KEYWORDS[category]), pid


def test_append_v2_bucket_reload_first_entry_per_bucket_ids():
    importlib.reload(catalog_module)
    catalog = catalog_module.CATALOG

    first_ids = [
        pid
        for pid in catalog
        if pid
        in {
            "prod_5003ph466",
            "prod_6001au203",
            "prod_7001gp214",
            "prod_8001sh225",
            "prod_9001ac236",
        }
    ]
    assert first_ids == [
        "prod_5003ph466",
        "prod_6001au203",
        "prod_7001gp214",
        "prod_8001sh225",
        "prod_9001ac236",
    ]
