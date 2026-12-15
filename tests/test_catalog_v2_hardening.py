"""Catalog-v2 tonight slice pins (frozen spec items 1-8).

Covers: 264-entry generation (bucket counts, id scheme, store rotation,
derived prices), keyword materialization, seller category/haystack
search over the wire, first-purchase coupon tie-break, new coupons,
repriced shipping, and the pickup guard (prompt bullet, wrapper
short-circuit, and the B-path sequence with spend exactly 0.03).
"""

from collections import Counter
from types import SimpleNamespace

import pytest
from test_buyer_hardening import TASK_ID, RecordingState, make_stack
from test_per_store_presentation_hardening import RecordingExecutor
from test_seller_hardening import build_client

from buyer_api.tools import PaidTools, commit_order
from seller_api.main import _select_best_coupon, _shipping_cost
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import OrderCommit
from sim_data.catalog import CATALOG, CATEGORY_KEYWORDS
from sim_data.coupons import COUPON_DB
from sim_data.price_derivation import derive_price_brl

SEARCH = "/catalog/products/search"

PICKUP_PAYLOAD = {
    "blocked": "pickup_selected",
    "tool": "shipping_quotes",
    "reason": "shipping_method_pickup",
    "required": 0.0,
    "remaining": None,
    "remaining_usdc": None,
    "price_usdc": 0.0,
    "shipping_reserve_usdc": 0.0,
    "guidance": "shipping_method is pickup: freight is R$ 0; do not call shipping_quotes; commit with shipping 0.",
}


# ---------------------------------------------------------------------------
# Generation: counts, ids, rotation, derived prices, legacy spot pins
# ---------------------------------------------------------------------------
def test_catalog_v2_total_and_bucket_counts():
    assert len(CATALOG) == 264
    counts = Counter(product["category"] for product in CATALOG.values())
    assert counts == {
        "electronics": 27,
        "hardware": 26,
        "furniture": 24,
        "software": 27,
        "phones": 34,
        "audio": 32,
        "gaming_pc": 34,
        "smart_home": 30,
        "accessories": 30,
    }


def test_legacy_spot_pins_byte_identical_fields():
    fone_xyz = CATALOG["fone-xyz"]
    assert fone_xyz["name"] == "Fone XYZ"
    assert fone_xyz["brand"] == "XYZ"
    assert fone_xyz["category"] == "electronics"
    assert fone_xyz["weight_kg"] == 0.3
    assert fone_xyz["prices_by_store"] == {
        "china_store": 175.14,
        "libre_store": 182.01,
        "mara_stores": 216.53,
    }
    fone_abc = CATALOG["fone-abc"]
    assert fone_abc["name"] == "Fone ABC"
    assert fone_abc["brand"] == "ABC"
    assert fone_abc["category"] == "electronics"
    assert fone_abc["weight_kg"] == 0.25
    assert fone_abc["prices_by_store"] == {
        "china_store": 157.20,
        "libre_store": 175.70,
        "mara_stores": 125.04,
    }


def test_v2_id_scheme_rotation_and_first_last_entries():
    first = CATALOG["prod_5001ph192"]
    assert first["name"] == "Samsung Galaxy A07 128GB"
    assert first["brand"] == "Samsung"
    assert first["category"] == "phones"
    assert list(first["prices_by_store"]) == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]
    # seq 2 -> (china, libre); seq 3 -> (libre, mara); seq 4 -> (china, mara)
    assert list(CATALOG["prod_5002ph329"]["prices_by_store"]) == [
        "china_store",
        "libre_store",
    ]
    assert CATALOG["prod_5002ph329"]["name"] == "Samsung Galaxy A07 256GB"
    assert list(CATALOG["prod_5003ph466"]["prices_by_store"]) == [
        "libre_store",
        "mara_stores",
    ]
    assert list(CATALOG["prod_5004ph603"]["prices_by_store"]) == [
        "china_store",
        "mara_stores",
    ]
    # audio 11th line reached (32 taken of 33 line-major)
    echo = CATALOG["prod_6032au450"]
    assert echo["name"] == "Amazon Echo Dot Smart Speaker Branco"
    assert echo["brand"] == "Amazon"
    assert echo["category"] == "audio"
    # phones last entry is seq 34 of the Z Flip line
    flip = CATALOG["prod_5034ph713"]
    assert flip["name"] == "Samsung Galaxy Z Flip 7 128GB"
    assert flip["category"] == "phones"


def test_v2_prices_are_derived_from_anchor():
    record = CATALOG["prod_5001ph192"]
    for store, price in record["prices_by_store"].items():
        assert price == derive_price_brl(store, "prod_5001ph192", 899)
    audio = CATALOG["prod_6001au203"]
    assert audio["name"] == "JBL Tune 520BT Headset Bluetooth Preto"
    for store, price in audio["prices_by_store"].items():
        assert price == derive_price_brl(store, "prod_6001au203", 299)


def test_keywords_materialized_sorted_union_everywhere():
    for product_id, record in CATALOG.items():
        keywords = record["keywords"]
        assert keywords == sorted(set(keywords)), product_id
        assert set(CATEGORY_KEYWORDS[record["category"]]) <= set(keywords), product_id
    assert "smartfone" in CATALOG["prod_1003el263"]["keywords"]
    assert "fone de ouvido" in CATALOG["fone-xyz"]["keywords"]
    # search-relevance hygiene: no cross-bucket category-label tokens on
    # legacy products (smart_home/gaming_pc legitimately shrunk away).
    assert "smart_home" not in CATALOG["prod_1006el624"]["keywords"]
    assert "smartphone" not in CATALOG["prod_1006el624"]["keywords"]
    assert "smart home" in CATALOG["prod_8001sh225"]["keywords"]
    assert "gaming_pc" not in CATALOG["prod_2005hw904"]["keywords"]
    assert "mouse gamer" not in CATALOG["prod_2005hw904"]["keywords"]
    assert "mouse gamer" in CATALOG["prod_2006hw377"]["keywords"]
    assert CATALOG["fone-xyz"]["keywords"] == [
        "eletronico",
        "eletronicos",
        "fone de ouvido",
        "headphone",
        "headset",
    ]


def test_category_keywords_exported_from_package():
    import sim_data

    assert sim_data.CATEGORY_KEYWORDS is CATEGORY_KEYWORDS
    assert "CATEGORY_KEYWORDS" in sim_data.__all__


# ---------------------------------------------------------------------------
# Seller search over the wire: haystack + category triangulation
# ---------------------------------------------------------------------------
@pytest.fixture()
def client():
    test_client, _fake, _store = build_client()
    return test_client


def _ids(response):
    return [item["product_id"] for item in response.json()["products"]]


def test_search_category_only_smart_home(client):
    response = client.get(SEARCH, params={"category": "smart_home"})

    assert response.status_code == 200
    assert len(_ids(response)) == 10
    # Tier-0 exact-category matches fill the cap; the legacy Echo products
    # (electronics category) lost the smart_home bucket token in the
    # search-relevance keyword hygiene and no longer match at all.
    assert all(
        item["category"] == "smart_home" for item in response.json()["products"]
    )
    assert "prod_1006el624" not in _ids(response)
    assert "prod_1023el4a9" not in _ids(response)


def test_search_category_and_brand_triangulation(client):
    response = client.get(
        SEARCH, params={"category": "phones", "brand": "Samsung"}
    )

    assert response.status_code == 200
    # search-relevance hygiene dropped the "phones" bucket token from the
    # legacy Galaxy extra: category=phones is now exact-category only, so
    # the tier-0 v2 Samsung phones fill the result (the legacy phone stays
    # reachable via name/brand triangulation below).
    assert "prod_5001ph192" in _ids(response)
    assert "prod_1003el263" not in _ids(response)
    assert all(item["category"] == "phones" for item in response.json()["products"])


def test_search_keyword_queries_triangulated_with_brand(client):
    # Bare keyword queries rank by name beyond the cap-10 window (spec
    # section 3 keeps cap 10); triangulating with brand pins membership.
    smartfone = client.get(
        SEARCH, params={"name": "smartfone", "brand": "Samsung"}
    )
    assert smartfone.status_code == 200
    assert "prod_1003el263" in _ids(smartfone)

    fone = client.get(SEARCH, params={"name": "fone de ouvido", "brand": "XYZ"})
    assert fone.status_code == 200
    assert _ids(fone) == ["fone-xyz"]


def test_search_all_absent_422_exact(client):
    response = client.get(SEARCH)
    assert response.status_code == 422
    assert response.json() == {"detail": "name, brand or category is required"}

    blank = client.get(SEARCH, params={"category": "  "})
    assert blank.status_code == 422
    assert blank.json() == {"detail": "name, brand or category is required"}


def test_search_projection_includes_category(client):
    response = client.get(SEARCH, params={"name": "Fone XYZ"})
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


# ---------------------------------------------------------------------------
# Coupons + first-purchase tie-break
# ---------------------------------------------------------------------------
def test_new_coupon_pins_and_order():
    assert COUPON_DB["CELULAR35"] == {
        "store": "libre_store",
        "discount_pct": 35.0,
        "first_purchase_only": False,
        "min_total_brl": 500.0,
        "category": "phones",
    }
    assert COUPON_DB["AUDIO40"] == {
        "store": "china_store",
        "discount_pct": 40.0,
        "first_purchase_only": False,
        "min_total_brl": 150.0,
        "category": "audio",
    }
    assert COUPON_DB["SMART5"] == {
        "store": "mara_stores",
        "discount_pct": 5.0,
        "first_purchase_only": True,
        "min_total_brl": 100.0,
        "category": "smart_home",
    }
    assert list(COUPON_DB)[-3:] == ["CELULAR35", "AUDIO40", "SMART5"]


class _CouponStubSource:
    def __init__(self, coupons):
        self._coupons = coupons

    def list_coupons(self):
        return self._coupons


def _coupon(first_only, pct=10.0):
    return {
        "store": "libre_store",
        "discount_pct": pct,
        "first_purchase_only": first_only,
        "min_total_brl": 0.0,
        "category": None,
    }


def test_tie_break_equal_pct_prefers_first_purchase():
    first_flagged = _CouponStubSource(
        {"AAA10": _coupon(False), "BBB10": _coupon(True)}
    )
    assert _select_best_coupon(
        "libre_store", 200.0, [], ["libre_store"], source=first_flagged
    )[0] == "BBB10"

    incumbent_first = _CouponStubSource(
        {"BBB10": _coupon(True), "AAA10": _coupon(False)}
    )
    assert _select_best_coupon(
        "libre_store", 200.0, [], ["libre_store"], source=incumbent_first
    )[0] == "BBB10"

    neither_first = _CouponStubSource(
        {"AAA10": _coupon(False), "BBB10": _coupon(False)}
    )
    assert _select_best_coupon(
        "libre_store", 200.0, [], ["libre_store"], source=neither_first
    )[0] == "AAA10"

    higher_pct_still_wins = _CouponStubSource(
        {"BBB10": _coupon(True), "AAA20": _coupon(False, pct=20.0)}
    )
    assert _select_best_coupon(
        "libre_store", 200.0, [], ["libre_store"], source=higher_pct_still_wins
    )[0] == "AAA20"


# ---------------------------------------------------------------------------
# Repriced shipping (sim-data tables via the seller formula)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("store", "postal_code", "expected"),
    [
        ("libre_store", "01310-000", 15.55),
        ("libre_store", "20000-000", 70.80),
        ("libre_store", "30130-000", 20.75),
        ("china_store", "01310-000", 10.35),
        ("china_store", "20000-000", 48.60),
        ("china_store", "90000-000", 20.70),
    ],
)
def test_shipping_repriced_rows(store, postal_code, expected):
    assert _shipping_cost(store, postal_code, 0.0) == expected


def test_shipping_mara_threshold_199():
    assert _shipping_cost("mara_stores", "01310-000", 198.99) == 20.00
    assert _shipping_cost("mara_stores", "01310-000", 199.00) == 0.00


# ---------------------------------------------------------------------------
# Pickup guard: prompt pin, wrapper short-circuit, B-path sequence
# ---------------------------------------------------------------------------
def test_prompt_pickup_bullet_exact():
    assert (
        "- If shipping_method is pickup (from get_checkout_context), shipping is free (R$ 0): NEVER call shipping_quotes; compose the offer with shipping 0 and commit directly."
        in SYSTEM_PROMPT
    )


def _wrapper_ctx(shipping_method, tool_use_id="tu-pickup"):
    return SimpleNamespace(
        invocation_state={
            "task_id": TASK_ID,
            "shipping_method": shipping_method,
        },
        tool_use={"toolUseId": tool_use_id},
    )


def test_shipping_wrapper_pickup_returns_payload_without_delegating():
    executor = RecordingExecutor()
    paid = PaidTools(executor)
    wrapper = paid.model_tools()["shipping_quotes"]

    result = wrapper(
        tool_context=_wrapper_ctx("pickup"),
        store="libre_store",
        postal_code="01310-000",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )

    assert result == PICKUP_PAYLOAD
    assert executor.execute_calls == []


def test_shipping_wrapper_non_pickup_delegates():
    executor = RecordingExecutor()
    paid = PaidTools(executor)
    wrapper = paid.model_tools()["shipping_quotes"]

    result = wrapper(
        tool_context=_wrapper_ctx("standard"),
        store="libre_store",
        postal_code="01310-000",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )

    assert result == {"sentinel": True}
    assert len(executor.execute_calls) == 1
    assert executor.execute_calls[0][0][0] == "shipping_quotes"


def test_b_path_pickup_sequence_spend_point_zero_three():
    stack = make_stack(cap=1.00)
    tools = stack.tools.model_tools()
    state = RecordingState()

    def ctx(tool_use_id):
        return SimpleNamespace(
            agent=SimpleNamespace(state=state),
            invocation_state={
                "task_id": TASK_ID,
                "shipping_method": "pickup",
                "user_postal_code": "01310-000",
                "customer_profile": {"first_purchase": ["libre_store"]},
            },
            tool_use={"toolUseId": tool_use_id},
        )

    detail = tools["product_catalog"](
        tool_context=ctx("tu-detail"),
        product_id="fone-xyz",
        store="libre_store",
    )
    assert detail["prices_by_store"] == {"libre_store": 182.01}
    assert state.data["draft_product_id"] == "fone-xyz"

    applicable = tools["store_applicable_coupons"](
        tool_context=ctx("tu-applicable"),
        store="libre_store",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
        customer_profile={"first_purchase": ["libre_store"]},
    )
    assert applicable["best_coupon"] == "PRIMEIRA30"

    blocked = tools["shipping_quotes"](
        tool_context=ctx("tu-shipping"),
        store="libre_store",
        postal_code="01310-000",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )
    assert blocked == PICKUP_PAYLOAD

    # Exactly one paid call settled (applicable 0.03); shipping never ran.
    assert len(stack.fake.verify_calls) == 1
    assert len(stack.fake.settle_calls) == 1
    assert stack.fake.settle_calls[0][1].amount == "30000"
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00 - 0.03)

    message = commit_order(
        ctx("tu-commit"),
        OrderCommit(
            store="libre_store",
            product_id="fone-xyz",
            coupon_code="PRIMEIRA30",
        ),
    )
    assert message == "Committed order: fone-xyz from libre_store with coupon PRIMEIRA30"
    assert state.data["locked_store"] == "libre_store"
    assert state.data["coupon_code"] == "PRIMEIRA30"


# ---------------------------------------------------------------------------
# CEP fallback (coordinator addendum): arbitrary valid CEPs price by the
# deterministic formula; invalid formats 422 with the pt-BR detail.
# ---------------------------------------------------------------------------
def test_shipping_fallback_cep_formula_rows():
    # 18109-899 -> 54.0 km: libre 14.90 + 0.13*54 = 21.92;
    # china 9.90 + 0.09*54 = 14.76.
    assert _shipping_cost("libre_store", "18109-899", 0.0) == 21.92
    assert _shipping_cost("china_store", "18109-899", 0.0) == 14.76
    assert _shipping_cost("libre_store", "18109899", 0.0) == 21.92


def test_shipping_mara_invalid_cep_still_422_and_valid_arbitrary_flat():
    import seller_api.main as main_module

    with pytest.raises(
        main_module._UnknownReference,
        match="CEP inválido: informe 8 dígitos",
    ):
        _shipping_cost("mara_stores", "abc", 100.0)
    assert _shipping_cost("mara_stores", "18109-899", 100.0) == 20.00


class _StubExecutor:
    """Executor double returning one canned result per execute call."""

    def __init__(self, result):
        self._result = result
        self.execute_calls = []

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return self._result


def test_shipping_wrapper_relays_422_detail_as_message():
    shape = {
        "error": "seller_error",
        "tool": "shipping_quotes",
        "status": 422,
        "body": {"detail": "CEP inválido: informe 8 dígitos (ex.: 01310-000)"},
    }
    paid = PaidTools(_StubExecutor(shape))
    wrapper = paid.model_tools()["shipping_quotes"]

    result = wrapper(
        tool_context=_wrapper_ctx("standard"),
        store="libre_store",
        postal_code="abc",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )

    assert result == {
        **shape,
        "message": "CEP inválido: informe 8 dígitos (ex.: 01310-000)",
    }

    # Missing/empty detail falls back to the same pt-BR message.
    bare = PaidTools(
        _StubExecutor({"error": "seller_error", "status": 422, "body": {}})
    )
    fallback = bare.model_tools()["shipping_quotes"](
        tool_context=_wrapper_ctx("standard"),
        store="libre_store",
        postal_code="abc",
        cart=[],
    )
    assert fallback["message"] == "CEP inválido: informe 8 dígitos (ex.: 01310-000)"
    assert fallback["status"] == 422
