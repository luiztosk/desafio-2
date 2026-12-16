"""CAT-01..23 catalog model tool: wrapper branches, spend, derivation.

The internal ``PaidTools.catalog_product`` stays a free transport read;
its model-facing wrapper (CAT-01) validates first, maps/filter only
the documented payloads, and never reserves/signs/settles/spends.
``build_agent`` derives exactly one catalog tool from the first
``PaidTools`` owner in the raw inventory, after the free trio and
before profile-paid tools, under every profile (CAT-12..15).
"""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from conftest import TASK_ID, make_stack

from buyer_api.agent import build_agent
from buyer_api.hooks import TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import PaidTools

FREE_NAMES = ["get_checkout_context", "commit_offer", "clear_product_lock"]
PAID_NAMES = ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]
BODY = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "prices_by_store": {"china_store": 175.14, "libre_store": 182.01},
    "weight_kg": 0.3,
    "category": "electronics",
}


class _ScriptedTransport:
    """Records raw calls; returns one canned response or raises once-type."""

    def __init__(self, response=None, exc=None):
        self.calls = []
        self._response = response
        self._exc = exc

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self._exc is not None:
            raise self._exc
        return self._response


class _RecordingExecutor:
    def __init__(self, transport="__missing__"):
        self.execute_calls = []
        if transport != "__missing__":
            self.transport = transport

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


def _ctx():
    return SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-cat"},
    )


def _paid(transport):
    executor = _RecordingExecutor(transport)
    return PaidTools(executor), executor


def _wrapper(paid):
    return paid.model_tools()["product_catalog"]


def _ok(body=None):
    return SimpleNamespace(status_code=200, json_body=dict(BODY) if body is None else body)


# ---------------------------------------------------------------------------
# CAT-01: lazy strands wrapper, exact name/signature/spec, no leaks
# ---------------------------------------------------------------------------
def test_catalog_wrapper_spec_name_fields_description_no_leak():
    paid, _executor = _paid(_ScriptedTransport(response=_ok()))
    wrapper = _wrapper(paid)

    assert wrapper.tool_spec["name"] == "product_catalog"
    assert wrapper.tool_name == "product_catalog"
    description = " ".join(wrapper.tool_spec["description"].split())
    assert "product/price-detail questions" in description
    assert "never invent prices" in description
    schema = wrapper.tool_spec["inputSchema"]["json"]
    assert set(schema["properties"]) == {"product_id", "name", "brand", "category", "store"}
    assert schema.get("required", []) == []
    dumped = json.dumps(wrapper.tool_spec)
    for leaked in ("tool_context", "task_id", "tool_use_id", '"inp"', "query"):
        assert leaked not in dumped


def test_import_buyer_api_tools_stays_strands_free():
    code = (
        "import sys, buyer_api.tools;"
        "assert 'strands' not in sys.modules, 'strands leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


def test_internal_catalog_product_signature_unchanged():
    import inspect

    params = list(inspect.signature(PaidTools.catalog_product).parameters)
    assert params == ["self", "product_id"]


def test_model_tools_exposes_catalog_as_fourth_key():
    paid, _executor = _paid(_ScriptedTransport(response=_ok()))
    tools = paid.model_tools()
    assert set(tools) == {*PAID_NAMES, "product_catalog"}
    assert "catalog_product" not in tools
    assert tools["product_catalog"].tool_spec["name"] == "product_catalog"


# ---------------------------------------------------------------------------
# CAT-03/04/05 + principal ruling: 200 filtering, verbatim, no mutation
# ---------------------------------------------------------------------------
def test_wrapper_no_store_success_verbatim_all_prices():
    transport = _ScriptedTransport(response=_ok())
    paid, executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id="fone-xyz")

    assert result == BODY
    assert transport.calls == [(("GET", "/catalog/products/fone-xyz", None, None, None), {})]
    assert executor.execute_calls == []


def test_wrapper_store_found_filters_to_exactly_one_price_without_mutation():
    body = _ok()
    transport = _ScriptedTransport(response=body)
    paid, _executor = _paid(transport)
    wrapper = _wrapper(paid)

    result = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="libre_store")

    assert result == {**BODY, "prices_by_store": {"libre_store": 182.01}}
    assert result is not body.json_body
    # Internal result dict must be untouched: a second call still sees both.
    assert body.json_body["prices_by_store"] == BODY["prices_by_store"]
    second = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="china_store")
    assert second["prices_by_store"] == {"china_store": 175.14}
    assert body.json_body["prices_by_store"] == BODY["prices_by_store"]


def test_wrapper_store_absent_exact_error_no_price_values():
    paid, _executor = _paid(_ScriptedTransport(response=_ok()))

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="unknown_store"
    )

    assert result == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "unknown_store",
        "available_stores": ["china_store", "libre_store"],
    }


def test_wrapper_store_absent_empty_prices_dict_is_not_found():
    body = {**BODY, "prices_by_store": {}}
    paid, _executor = _paid(_ScriptedTransport(response=_ok(body)))

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    )

    assert result == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "libre_store",
        "available_stores": [],
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"product_id": "fone-xyz", "name": "Fone XYZ"},
        {**BODY, "prices_by_store": None},
        {**BODY, "prices_by_store": "n/a"},
        {**BODY, "prices_by_store": ["libre_store"]},
    ],
)
def test_wrapper_200_without_prices_dict_verbatim_despite_store(body):
    paid, _executor = _paid(_ScriptedTransport(response=_ok(body)))

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    )

    assert result == body


def test_wrapper_non_dict_result_verbatim_with_store():
    paid, _executor = _paid(_ScriptedTransport(response=_ok(["unexpected"])))

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    )

    assert result == ["unexpected"]


# ---------------------------------------------------------------------------
# CAT-06/07/08: 404 map, other non-200 verbatim, timeout/unavailable verbatim
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("store", [None, "libre_store"])
def test_wrapper_404_mapped_to_not_found(store):
    transport = _ScriptedTransport(
        response=SimpleNamespace(status_code=404, json_body={"detail": "nope"})
    )
    paid, executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id="nope", store=store)

    assert result == {"error": "not_found", "product_id": "nope", "status": 404}
    assert executor.execute_calls == []


def test_wrapper_500_verbatim_even_with_store():
    transport = _ScriptedTransport(
        response=SimpleNamespace(status_code=500, json_body={"x": 1})
    )
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-abc", store="libre_store"
    )

    assert result == {
        "error": "unexpected_status_500",
        "product_id": "fone-abc",
        "status": 500,
    }


def test_wrapper_timeout_verbatim_even_with_store():
    transport = _ScriptedTransport(exc=SellerTimeoutError("slow"))
    paid, executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    )

    assert result == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "product_id": "fone-xyz",
    }
    assert executor.execute_calls == []


@pytest.mark.parametrize("transport", ["__missing__", None])
def test_wrapper_catalog_unavailable_verbatim_even_with_store(transport):
    paid, executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    )

    assert result == {"error": "catalog_unavailable", "product_id": "fone-xyz"}
    assert executor.execute_calls == []


# ---------------------------------------------------------------------------
# CAT-09: validation first, product_id before store, zero transport
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_product", [None, 123, b"fone-xyz", "", "   ", "\t\n"])
def test_wrapper_invalid_product_id_validation_zero_transport(bad_product):
    transport = _ScriptedTransport(response=_ok())
    paid, executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id=bad_product)

    assert result == {"error": "validation_error", "field": "product_id"}
    assert transport.calls == []
    assert executor.execute_calls == []


@pytest.mark.parametrize("bad_store", ["", "   ", 123, b"libre_store"])
def test_wrapper_invalid_store_validation_zero_transport(bad_store):
    transport = _ScriptedTransport(response=_ok())
    paid, executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store=bad_store
    )

    assert result == {"error": "validation_error", "field": "store"}
    assert transport.calls == []
    assert executor.execute_calls == []


def test_wrapper_validation_product_checked_before_store():
    transport = _ScriptedTransport(response=_ok())
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id="  ", store=123)

    assert result == {"error": "validation_error", "field": "product_id"}
    assert transport.calls == []


def test_wrapper_padded_valid_product_id_passed_verbatim():
    transport = _ScriptedTransport(response=_ok())
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id="  fone-xyz  ")

    assert result == BODY
    assert transport.calls == [
        (("GET", "/catalog/products/  fone-xyz  ", None, None, None), {})
    ]


# ---------------------------------------------------------------------------
# CAT-10: zero spend on every path; absent from TOOL_PRICES_USDC
# ---------------------------------------------------------------------------
def test_catalog_product_absent_from_tool_prices_and_guard_noop():
    assert "product_catalog" not in TOOL_PRICES_USDC
    assert "catalog_product" not in TOOL_PRICES_USDC
    stack = make_stack()
    core = BudgetGuardCore(stack.ledger)
    before = stack.ledger.remaining(TASK_ID)

    assert core.reserve_for("product_catalog", TASK_ID, "tu-cat") == {
        "reserved": True,
        "price": None,
        "remaining": None,
    }
    assert stack.ledger.remaining(TASK_ID) == before == pytest.approx(1.00)


def test_wrapper_real_stack_success_and_errors_never_spend():
    stack = make_stack()
    execute_calls = []
    original = stack.executor.execute

    def spy(*args, **kwargs):
        execute_calls.append((args, kwargs))
        return original(*args, **kwargs)

    stack.executor.execute = spy
    wrapper = _wrapper(stack.tools)

    found = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="libre_store")
    assert found["prices_by_store"] == {"libre_store": 182.01}
    absent = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="nope_store")
    assert absent["error"] == "store_not_found"
    missing = wrapper(tool_context=_ctx(), product_id="no-such-product", store="libre_store")
    assert missing == {
        "error": "not_found",
        "product_id": "no-such-product",
        "status": 404,
    }
    invalid = wrapper(tool_context=_ctx(), product_id="", store="libre_store")
    assert invalid == {"error": "validation_error", "field": "product_id"}

    assert execute_calls == []
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert stack.fake_facilitator.verify_calls == []
    assert stack.fake_facilitator.settle_calls == []


# ---------------------------------------------------------------------------
# Search dispatch: precedence, branch validation, mapping (spec section 2c)
# ---------------------------------------------------------------------------
def _search_ok(items, count=999):
    return SimpleNamespace(
        status_code=200, json_body={"products": items, "count": count}
    )


SEARCH_ITEM = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "stores": ["libre_store", "china_store"],
    "prices_by_store": {"china_store": 175.14},
    "extra": "leak",
}


def test_dispatch_product_id_precedence_ignores_name_brand():
    transport = _ScriptedTransport(response=_ok())
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), product_id="fone-xyz", name=123, brand=""
    )

    assert result == BODY
    assert transport.calls == [(("GET", "/catalog/products/fone-xyz", None, None, None), {})]


def test_dispatch_invalid_product_id_beats_valid_name_zero_transport():
    transport = _ScriptedTransport(response=_search_ok([dict(SEARCH_ITEM)]))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), product_id="  ", name="fone")

    assert result == {"error": "validation_error", "field": "product_id"}
    assert transport.calls == []


@pytest.mark.parametrize(
    ("kwargs", "params"),
    [
        ({"name": "fone"}, {"name": "fone"}),
        ({"brand": "XYZ"}, {"brand": "XYZ"}),
        ({"name": "fone", "brand": "XYZ"}, {"name": "fone", "brand": "XYZ"}),
        ({"name": "  fone  "}, {"name": "  fone  "}),
    ],
)
def test_dispatch_search_params_verbatim_and_mapping_whitelist(kwargs, params):
    transport = _ScriptedTransport(response=_search_ok([dict(SEARCH_ITEM)]))
    paid, executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), **kwargs)

    assert result == {
        "products": [
            {
                "product_id": "fone-xyz",
                "name": "Fone XYZ",
                "brand": "XYZ",
                "category": None,
                "stores": ["libre_store", "china_store"],
            }
        ],
        "count": 1,
    }
    assert transport.calls == [
        (("GET", "/catalog/products/search", params, None, None), {})
    ]
    assert executor.execute_calls == []


def test_dispatch_search_valid_store_validated_then_ignored():
    transport = _ScriptedTransport(response=_search_ok([dict(SEARCH_ITEM)]))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(
        tool_context=_ctx(), name="fone", store="libre_store"
    )

    assert result["count"] == 1
    assert result["products"][0]["stores"] == ["libre_store", "china_store"]


@pytest.mark.parametrize("store", [None, "libre_store"])
def test_dispatch_neither_product_id_field_zero_transport(store):
    transport = _ScriptedTransport(response=_search_ok([dict(SEARCH_ITEM)]))
    paid, executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), store=store)

    assert result == {"error": "validation_error", "field": "product_id"}
    assert transport.calls == []
    assert executor.execute_calls == []


@pytest.mark.parametrize("bad_name", [123, b"fone", "", "   "])
def test_search_invalid_name_field_zero_transport(bad_name):
    transport = _ScriptedTransport(response=_search_ok([]))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), name=bad_name, brand="XYZ")

    assert result == {"error": "validation_error", "field": "name"}
    assert transport.calls == []


@pytest.mark.parametrize("bad_brand", [123, b"XYZ", "", "   "])
def test_search_invalid_brand_field_zero_transport(bad_brand):
    transport = _ScriptedTransport(response=_search_ok([]))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), name="fone", brand=bad_brand)

    assert result == {"error": "validation_error", "field": "brand"}
    assert transport.calls == []


@pytest.mark.parametrize("bad_store", ["", "   ", 123, b"libre_store"])
def test_search_invalid_store_field_zero_transport(bad_store):
    transport = _ScriptedTransport(response=_search_ok([]))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), name="fone", store=bad_store)

    assert result == {"error": "validation_error", "field": "store"}
    assert transport.calls == []


def test_search_validation_order_name_before_brand_before_store():
    transport = _ScriptedTransport(response=_search_ok([]))
    paid, _executor = _paid(transport)
    wrapper = _wrapper(paid)

    assert wrapper(tool_context=_ctx(), name="", brand="", store="") == {
        "error": "validation_error",
        "field": "name",
    }
    assert wrapper(tool_context=_ctx(), name="fone", brand="", store="") == {
        "error": "validation_error",
        "field": "brand",
    }
    assert transport.calls == []


def test_search_mapping_skips_non_dict_and_filters_stores():
    items = [
        "junk",
        {**SEARCH_ITEM, "stores": ["china_store", 123, None, "libre_store"]},
        42,
        {"product_id": "x-1", "name": "X One", "brand": "X"},
        {**SEARCH_ITEM, "product_id": "x-2", "stores": "china_store"},
    ]
    transport = _ScriptedTransport(response=_search_ok(items, count=555))
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=_ctx(), brand="XYZ")

    assert result == {
        "products": [
            {
                "product_id": "fone-xyz",
                "name": "Fone XYZ",
                "brand": "XYZ",
                "category": None,
                "stores": ["china_store", "libre_store"],
            },
            {
                "product_id": "x-1",
                "name": "X One",
                "brand": "X",
                "category": None,
                "stores": [],
            },
            {
                "product_id": "x-2",
                "name": "Fone XYZ",
                "brand": "XYZ",
                "category": None,
                "stores": [],
            },
        ],
        "count": 3,
    }


def test_search_empty_products_recomputes_count_zero():
    transport = _ScriptedTransport(response=_search_ok([], count=999))
    paid, _executor = _paid(transport)

    assert _wrapper(paid)(tool_context=_ctx(), name="nope") == {
        "products": [],
        "count": 0,
    }


@pytest.mark.parametrize(
    "body",
    [{}, {"count": 3}, {"products": None}, {"products": "nope"}],
)
def test_search_missing_or_non_list_products_verbatim(body):
    transport = _ScriptedTransport(
        response=SimpleNamespace(status_code=200, json_body=dict(body))
    )
    paid, _executor = _paid(transport)

    assert _wrapper(paid)(tool_context=_ctx(), name="fone") == body


def test_search_timeout_verbatim_echoes_name_brand():
    transport = _ScriptedTransport(exc=SellerTimeoutError("slow"))
    paid, executor = _paid(transport)

    assert _wrapper(paid)(tool_context=_ctx(), name="fone", brand="XYZ") == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": "XYZ",
        "category": None,
    }
    assert executor.execute_calls == []


def test_search_unavailable_and_500_verbatim_echo():
    paid, _executor = _paid(None)
    assert _wrapper(paid)(tool_context=_ctx(), name="fone") == {
        "error": "catalog_unavailable",
        "name": "fone",
        "brand": None,
        "category": None,
    }
    transport = _ScriptedTransport(
        response=SimpleNamespace(status_code=500, json_body={"x": 1})
    )
    paid, _executor = _paid(transport)
    assert _wrapper(paid)(tool_context=_ctx(), brand="XYZ") == {
        "error": "unexpected_status_500",
        "name": None,
        "brand": "XYZ",
        "category": None,
        "status": 500,
    }


def test_wrapper_real_stack_search_then_detail_never_spend():
    stack = make_stack()
    execute_calls = []
    original = stack.executor.execute

    def spy(*args, **kwargs):
        execute_calls.append((args, kwargs))
        return original(*args, **kwargs)

    stack.executor.execute = spy
    wrapper = _wrapper(stack.tools)

    found = wrapper(tool_context=_ctx(), name="Fone XYZ")
    assert found == {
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
    detail = wrapper(
        tool_context=_ctx(),
        product_id=found["products"][0]["product_id"],
        store="libre_store",
    )
    assert detail["prices_by_store"] == {"libre_store": 182.01}
    assert execute_calls == []
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0


# ---------------------------------------------------------------------------
# CAT-19: no search/list tool, no query/name param
# ---------------------------------------------------------------------------
def test_no_separate_search_tool_or_query_param():
    paid, _executor = _paid(_ScriptedTransport(response=_ok()))
    tools = paid.model_tools()
    assert set(tools) == {*PAID_NAMES, "product_catalog"}
    assert "catalog_product" not in tools
    props = tools["product_catalog"].tool_spec["inputSchema"]["json"]["properties"]
    assert "query" not in props
    assert set(props) == {"product_id", "name", "brand", "category", "store"}


# ---------------------------------------------------------------------------
# CAT-12..15: build_agent derivation (captured Agent, no live model)
# ---------------------------------------------------------------------------
def _captured_tools(monkeypatch, profile, paid_tools):
    import strands

    constructed = []

    class _CapturingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    build_agent(object(), model=object(), profile=profile, paid_tools=paid_tools)
    assert len(constructed) == 1
    return constructed[0]["tools"]


def _names(tools):
    names = []
    for tool in tools:
        name = getattr(tool, "tool_name", None) or getattr(tool, "__name__", None)
        if name is None and hasattr(tool, "tool_spec"):
            name = tool.tool_spec["name"]
        names.append(name)
    return names


def _real_inventory():
    paid, _executor = _paid(_ScriptedTransport(response=_ok()))
    inventory = [paid.shipping_quotes, paid.aggregator_coupons, paid.store_applicable_coupons]
    return paid, inventory


@pytest.mark.parametrize(
    ("profile", "expected_paid"),
    [
        ("all", PAID_NAMES),
        ("plus_aggregator", ["aggregator_coupons"]),
        ("plus_applicable", ["store_applicable_coupons"]),
        ("plus_shipping", ["shipping_quotes"]),
        ("public_only", []),
    ],
)
def test_catalog_exactly_once_every_profile_order(monkeypatch, profile, expected_paid):
    _paid_obj, inventory = _real_inventory()

    tools = _captured_tools(monkeypatch, profile, inventory)

    names = _names(tools)
    assert names == [*FREE_NAMES, "product_catalog", *expected_paid]
    assert names.count("product_catalog") == 1


@pytest.mark.parametrize("paid_tools", [None, []])
def test_no_owner_none_or_empty_no_catalog(monkeypatch, paid_tools):
    tools = _captured_tools(monkeypatch, "public_only", paid_tools)
    assert _names(tools) == FREE_NAMES


def test_no_owner_plain_fakes_no_catalog_identical_positions(monkeypatch):
    def aggregator_coupons():
        return {}

    def store_applicable_coupons():
        return {}

    def shipping_quotes():
        return {}

    tools = _captured_tools(
        monkeypatch,
        "all",
        [shipping_quotes, aggregator_coupons, store_applicable_coupons],
    )

    assert _names(tools) == [*FREE_NAMES, *PAID_NAMES]
    assert "product_catalog" not in _names(tools)
    assert tools[3] is aggregator_coupons


def test_no_owner_foreign_self_no_catalog(monkeypatch):
    fake = SimpleNamespace(__self__=object(), __name__="shipping_quotes")
    tools = _captured_tools(monkeypatch, "public_only", [fake])
    assert _names(tools) == FREE_NAMES


def _owner_paid(body):
    transport = _ScriptedTransport(response=_ok(body))
    paid, _executor = _paid(transport)
    return paid, transport


def test_first_owner_delegation_and_exactly_once_with_duplicates(monkeypatch):
    body_b = {**BODY, "brand": "B"}
    paid_b, transport_b = _owner_paid(body_b)
    paid_a, transport_a = _owner_paid({**BODY, "brand": "A"})
    inventory = [
        paid_b.shipping_quotes,
        paid_a.aggregator_coupons,
        paid_b.store_applicable_coupons,
        paid_b.shipping_quotes,
        paid_a.shipping_quotes,
    ]

    tools = _captured_tools(monkeypatch, "all", inventory)
    names = _names(tools)
    assert names == [*FREE_NAMES, "product_catalog", *PAID_NAMES]
    assert names.count("product_catalog") == 1

    catalog = next(t for t in tools if _names([t]) == ["product_catalog"])
    result = catalog(tool_context=_ctx(), product_id="fone-xyz")
    assert result == body_b
    assert len(transport_b.calls) == 1
    assert transport_a.calls == []


def test_one_shot_iterator_inventory_behaves_like_list(monkeypatch):
    _paid_obj, inventory = _real_inventory()

    tools = _captured_tools(monkeypatch, "all", iter(inventory))

    assert _names(tools) == [*FREE_NAMES, "product_catalog", *PAID_NAMES]


def test_one_shot_generator_public_only_still_derives_catalog(monkeypatch):
    _paid_obj, inventory = _real_inventory()

    tools = _captured_tools(
        monkeypatch, "public_only", (tool for tool in inventory)
    )

    assert _names(tools) == [*FREE_NAMES, "product_catalog"]


def test_catalog_derived_when_plain_fake_precedes_owner(monkeypatch):
    def plain_fake():
        return {}

    _paid_obj, inventory = _real_inventory()

    tools = _captured_tools(monkeypatch, "public_only", [plain_fake, inventory[0]])

    assert _names(tools) == [*FREE_NAMES, "product_catalog"]
