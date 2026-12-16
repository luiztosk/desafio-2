"""Root mirror for the catalog model tool (CAT-01..15 mutant killers).

Compact companions to ``apps/buyer-api/tests/test_catalog_tool.py`` over
the same public seams, sharing helpers from the sibling root hardening
modules: validation order (product_id before store) with non-string /
empty / whitespace pins for both fields, the 200-without-``prices_by_store``-
dict verbatim ruling (missing key, non-dict, list value) vs empty-dict
``store_not_found`` with ordered ``available_stores``, non-dict result
verbatim, 404 mapping before store filtering, 500 / timeout /
``catalog_unavailable`` pass-through despite a store, no-store verbatim
success, non-mutation of the internal result, first-owner delegation
(including last-entry-is-second-owner), one-shot iterator
materialization, no-owner inventories (None/empty/plain fakes/foreign
``__self__``), non-owner-first derivation, and registry membership in a
real built agent.
"""

from types import SimpleNamespace

import pytest
from strands.models.model import Model
from test_buyer_hardening import FakeAgent, _tool_names, make_stack
from test_per_store_presentation_hardening import (
    RecordingExecutor,
    ScriptedTransport,
)

from buyer_api.agent import (
    _catalog_tools_for_inventory,
    _offered_tools,
    _resolve_profile_tools,
    build_agent,
)
from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import (
    PaidTools,
    _filter_prices_by_store,
    _invalid_optional_field,
    _is_invalid,
    _map_search_product,
    _map_search_result,
    _search_validation_error,
)

FREE = ["get_checkout_context", "commit_offer", "clear_product_lock"]
PAID = ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]
BODY = {
    "product_id": "fone-xyz",
    "prices_by_store": {"china_store": 175.14, "libre_store": 182.01},
}


def _ctx():
    return SimpleNamespace(
        invocation_state={"task_id": "task-1"},
        tool_use={"toolUseId": "tu-cat-hardening"},
    )


def _paid(transport):
    executor = RecordingExecutor()
    executor.transport = transport
    return PaidTools(executor), executor


def _catalog(paid):
    return paid.model_tools()["product_catalog"]


def _response(body, status=200):
    return SimpleNamespace(status_code=status, json_body=body)


def test_validation_product_before_store_zero_transport():
    transport = ScriptedTransport(_response(dict(BODY)))
    paid, executor = _paid(transport)
    wrapper = _catalog(paid)

    assert wrapper(tool_context=_ctx(), product_id="  ", store=123) == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert wrapper(tool_context=_ctx(), product_id="fone-xyz", store=" ") == {
        "error": "validation_error",
        "field": "store",
    }
    assert transport.calls == []
    assert executor.execute_calls == []


@pytest.mark.parametrize("bad_product", [None, 123, b"fone-xyz", "", "   ", "\t\n"])
def test_validation_bad_product_id_types_and_empty_zero_transport(bad_product):
    transport = ScriptedTransport(_response(dict(BODY)))
    paid, executor = _paid(transport)

    assert _catalog(paid)(tool_context=_ctx(), product_id=bad_product) == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert transport.calls == []
    assert executor.execute_calls == []


@pytest.mark.parametrize("bad_store", ["", "   ", 123, b"libre_store"])
def test_validation_bad_store_types_and_empty_zero_transport(bad_store):
    transport = ScriptedTransport(_response(dict(BODY)))
    paid, executor = _paid(transport)

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store=bad_store
    ) == {"error": "validation_error", "field": "store"}
    assert transport.calls == []
    assert executor.execute_calls == []


def test_no_store_success_verbatim_and_transport_path():
    transport = ScriptedTransport(_response(dict(BODY)))
    paid, executor = _paid(transport)

    assert _catalog(paid)(tool_context=_ctx(), product_id="fone-xyz") == BODY
    assert transport.calls == [
        ("GET", "/catalog/products/fone-xyz", None, None, None)
    ]
    assert executor.execute_calls == []


def test_empty_prices_dict_not_found_but_missing_or_nondict_verbatim():
    empty = _paid(ScriptedTransport(_response({**BODY, "prices_by_store": {}})))[0]
    assert _catalog(empty)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    ) == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "libre_store",
        "available_stores": [],
    }
    for body in ({}, {**BODY, "prices_by_store": None}, {**BODY, "prices_by_store": "x"}):
        # Rebuild dicts: the wrapper must never mutate the scripted body.
        scripted_body = dict(body)
        paid, _executor = _paid(ScriptedTransport(_response(scripted_body)))
        result = _catalog(paid)(
            tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
        )
        assert result == body


def test_wrapper_list_prices_value_verbatim_despite_store():
    body = {**BODY, "prices_by_store": ["libre_store"]}
    paid, _executor = _paid(ScriptedTransport(_response(dict(body))))

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    ) == body


def test_wrapper_non_dict_result_verbatim_despite_store():
    paid, _executor = _paid(ScriptedTransport(_response(["unexpected"])))

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    ) == ["unexpected"]


def test_store_not_found_exact_payload_available_stores_in_order():
    paid, _executor = _paid(ScriptedTransport(_response(dict(BODY))))

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="unknown_store"
    ) == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "unknown_store",
        "available_stores": ["china_store", "libre_store"],
    }


def test_404_mapped_before_store_filtering():
    paid, _executor = _paid(
        ScriptedTransport(_response({"detail": "nope"}, status=404))
    )

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="nope", store="libre_store"
    ) == {"error": "not_found", "product_id": "nope", "status": 404}
    assert _catalog(_paid(TimeoutTransport())[0])(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    ) == {"blocked": "timeout", "tool": "product_catalog", "product_id": "fone-xyz"}


def test_wrapper_500_verbatim_despite_store():
    paid, executor = _paid(ScriptedTransport(_response({"x": 1}, status=500)))

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-abc", store="libre_store"
    ) == {
        "error": "unexpected_status_500",
        "product_id": "fone-abc",
        "status": 500,
    }
    assert executor.execute_calls == []


@pytest.mark.parametrize("transport", ["missing", None])
def test_wrapper_catalog_unavailable_verbatim_despite_store(transport):
    if transport == "missing":
        executor = RecordingExecutor()
        paid = PaidTools(executor)
    else:
        paid, executor = _paid(None)

    assert _catalog(paid)(
        tool_context=_ctx(), product_id="fone-xyz", store="libre_store"
    ) == {"error": "catalog_unavailable", "product_id": "fone-xyz"}
    assert executor.execute_calls == []


class TimeoutTransport:
    """One-shot timeout transport for the pass-through pin above."""

    def request(self, *args, **kwargs):
        raise SellerTimeoutError("slow")


def test_store_found_filtering_does_not_mutate_internal_result():
    body = {**BODY, "prices_by_store": dict(BODY["prices_by_store"])}
    paid, _executor = _paid(ScriptedTransport(_response(body)))
    wrapper = _catalog(paid)

    result = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="libre_store")

    assert result["prices_by_store"] == {"libre_store": 182.01}
    assert result is not body
    assert body["prices_by_store"] == BODY["prices_by_store"]
    again = wrapper(tool_context=_ctx(), product_id="fone-xyz", store="china_store")
    assert again["prices_by_store"] == {"china_store": 175.14}


def _capture_tools(monkeypatch, profile, inventory, disabled_tools=None):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    build_agent(
        object(),
        model=object(),
        profile=profile,
        paid_tools=inventory,
        disabled_tools=disabled_tools,
    )
    assert len(FakeAgent.instances) == 1
    return FakeAgent.instances[-1].kwargs["tools"]


def _named_tool(name):
    def tool():
        return {}

    tool.__name__ = name
    return tool


def _real_inventory():
    paid, _executor = _paid(None)
    return [paid.shipping_quotes, paid.aggregator_coupons, paid.store_applicable_coupons]


@pytest.mark.parametrize("disabled_id", [*FREE, "product_catalog", *PAID])
def test_build_agent_single_disabled_exact_offering(monkeypatch, disabled_id):
    tools = _capture_tools(
        monkeypatch, "all", _real_inventory(), disabled_tools=[disabled_id]
    )
    assert _tool_names(tools) == [
        name for name in [*FREE, "product_catalog", *PAID] if name != disabled_id
    ]


@pytest.mark.parametrize(
    "disabled,expected",
    [
        (None, PAID),
        (set(), PAID),
        ({"aggregator_coupons"}, PAID[1:]),
        ({"store_applicable_coupons"}, [PAID[0], PAID[2]]),
        ({"shipping_quotes"}, PAID[:2]),
    ],
)
def test_resolve_profile_tools_disabled_exact(disabled, expected):
    inventory = [_named_tool(name) for name in PAID]
    assert [
        tool.__name__ for tool in _resolve_profile_tools("all", inventory, disabled)
    ] == expected
    partial = inventory[:2]
    assert [
        tool.__name__
        for tool in _resolve_profile_tools("all", partial, {"shipping_quotes"})
    ] == PAID[:2]


def test_catalog_tools_for_inventory_disabled_gate():
    paid, _executor = _paid(None)
    inventory = [paid.shipping_quotes]
    assert _catalog_tools_for_inventory(inventory, {"product_catalog"}) == []
    assert _tool_names(_catalog_tools_for_inventory(inventory, set())) == [
        "product_catalog"
    ]
    assert _tool_names(_catalog_tools_for_inventory(inventory)) == ["product_catalog"]
    assert _catalog_tools_for_inventory([], {"product_catalog"}) == []


def test_offered_tools_disabled_paid_and_catalog_absent():
    offered = _offered_tools(
        "all", _real_inventory(), ["aggregator_coupons", "product_catalog"]
    )
    assert _tool_names(offered) == [*FREE, "store_applicable_coupons", "shipping_quotes"]


def test_offered_tools_free_trio_slice_bound(monkeypatch):
    monkeypatch.setattr(
        "buyer_api.agent.free_model_tools",
        lambda: [_named_tool(name) for name in [*FREE, "product_catalog"]],
    )
    inventory = [_named_tool(name) for name in PAID]
    assert _tool_names(_offered_tools("all", inventory, [])) == [*FREE, *PAID]


def test_first_owner_delegation_exactly_once(monkeypatch):
    body_b = {**BODY, "brand": "first-owner"}
    transport_b = ScriptedTransport(_response(body_b))
    transport_a = ScriptedTransport(_response({**BODY, "brand": "second-owner"}))
    paid_b, _exec_b = _paid(transport_b)
    paid_a, _exec_a = _paid(transport_a)
    inventory = [
        paid_b.shipping_quotes,
        paid_a.aggregator_coupons,
        paid_b.store_applicable_coupons,
        paid_b.shipping_quotes,
    ]

    tools = _capture_tools(monkeypatch, "all", inventory)
    names = _tool_names(tools)
    assert names == [*FREE, "product_catalog", *PAID]
    assert names.count("product_catalog") == 1

    catalog = tools[3]
    assert catalog(tool_context=_ctx(), product_id="fone-xyz") == body_b
    assert len(transport_b.calls) == 1
    assert transport_a.calls == []


def test_one_shot_iterator_inventory_materialized_once(monkeypatch):
    paid, _executor = _paid(ScriptedTransport(_response(dict(BODY))))
    inventory = iter([paid.shipping_quotes, paid.aggregator_coupons, paid.store_applicable_coupons])

    tools = _capture_tools(monkeypatch, "public_only", inventory)

    assert _tool_names(tools) == [*FREE, "product_catalog"]


def test_first_owner_wins_when_last_entry_belongs_to_second_owner(monkeypatch):
    body_b = {**BODY, "brand": "first-owner"}
    transport_b = ScriptedTransport(_response(body_b))
    transport_a = ScriptedTransport(_response({**BODY, "brand": "second-owner"}))
    paid_b, _exec_b = _paid(transport_b)
    paid_a, _exec_a = _paid(transport_a)
    inventory = [
        paid_b.shipping_quotes,
        paid_a.aggregator_coupons,
        paid_b.store_applicable_coupons,
        paid_a.shipping_quotes,
    ]

    tools = _capture_tools(monkeypatch, "all", inventory)
    names = _tool_names(tools)
    assert names == [*FREE, "product_catalog", *PAID]
    assert names.count("product_catalog") == 1

    catalog = tools[3]
    assert catalog(tool_context=_ctx(), product_id="fone-xyz") == body_b
    assert len(transport_b.calls) == 1
    assert transport_a.calls == []


@pytest.mark.parametrize("inventory", [None, []])
def test_no_owner_none_or_empty_inventory_no_catalog(monkeypatch, inventory):
    tools = _capture_tools(monkeypatch, "public_only", inventory)

    assert _tool_names(tools) == FREE


def test_no_owner_plain_fakes_no_catalog(monkeypatch):
    def aggregator_coupons():
        return {}

    def store_applicable_coupons():
        return {}

    def shipping_quotes():
        return {}

    tools = _capture_tools(
        monkeypatch,
        "all",
        [shipping_quotes, aggregator_coupons, store_applicable_coupons],
    )

    assert _tool_names(tools) == [*FREE, *PAID]
    assert tools[3] is aggregator_coupons


def test_no_owner_foreign_self_no_catalog(monkeypatch):
    fake = SimpleNamespace(__self__=object(), __name__="shipping_quotes")

    tools = _capture_tools(monkeypatch, "public_only", [fake])

    assert _tool_names(tools) == FREE


def test_catalog_derived_when_nonowner_entry_precedes_owner(monkeypatch):
    def plain_fake():
        return {}

    paid, _executor = _paid(ScriptedTransport(_response(dict(BODY))))

    tools = _capture_tools(
        monkeypatch, "public_only", [plain_fake, paid.shipping_quotes]
    )

    assert _tool_names(tools) == [*FREE, "product_catalog"]


class _FakeModel(Model):
    def get_config(self):
        return {"model_id": "fake-model"}

    def update_config(self, **kwargs):
        pass

    async def stream(self, *args, **kwargs):
        if False:
            yield {}

    async def structured_output(self, *args, **kwargs):
        if False:
            yield {}


@pytest.mark.parametrize("profile", ["all", "public_only"])
def test_catalog_in_registry_and_specs_of_real_built_agent(profile):
    stack = make_stack(cap=1.00)
    tools = stack.tools
    inventory = [
        tools.aggregator_coupons,
        tools.store_applicable_coupons,
        tools.shipping_quotes,
    ]

    agent = build_agent(stack.ledger, model=_FakeModel(), profile=profile, paid_tools=inventory)

    assert "product_catalog" in agent.tool_registry.registry
    spec_names = [spec["name"] for spec in agent.tool_registry.get_all_tool_specs()]
    assert "product_catalog" in spec_names
    assert spec_names.count("product_catalog") == 1


# ---------------------------------------------------------------------------
# Search mirror (mutmut-collected root legs for the apps search contracts):
# direct helper pins first (wrapper paths mask several helper mutants),
# then PaidTools.search_products / _product_catalog_search /
# _product_catalog_detail direct, then nested-wrapper dispatch probes
# (mutmut generates no mutants inside @tool wrappers; manual evidence).
# ---------------------------------------------------------------------------
SEARCH_ITEM = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "stores": ["libre_store", "china_store"],
    "prices_by_store": {"china_store": 175.14},
    "extra": "leak",
}


class _RawTransport:
    """Records raw positional args (arg-count mutants stay observable)."""

    def __init__(self, response):
        self._response = response
        self.calls = []

    def request(self, *args):
        self.calls.append(args)
        return self._response
SEARCH_MAPPED = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "category": None,
    "stores": ["libre_store", "china_store"],
}


def _search_body(items, count=999):
    return {"products": items, "count": count}


@pytest.mark.parametrize(
    "value", [None, 123, 1.5, b"fone", "", "   ", "\t\n", [], {}]
)
def test_is_invalid_matrix(value):
    assert _is_invalid(value) is True


@pytest.mark.parametrize("value", ["x", " fone-xyz ", "0", "libre_store"])
def test_is_valid_matrix(value):
    assert _is_invalid(value) is False


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("store", None, None),
        ("name", None, None),
        ("brand", None, None),
        ("brand", "XYZ", None),
        ("store", " libre_store ", None),
        ("store", "", {"error": "validation_error", "field": "store"}),
        ("store", "   ", {"error": "validation_error", "field": "store"}),
        ("name", "  ", {"error": "validation_error", "field": "name"}),
        ("name", 123, {"error": "validation_error", "field": "name"}),
        ("brand", b"XYZ", {"error": "validation_error", "field": "brand"}),
    ],
)
def test_invalid_optional_field_matrix(field, value, expected):
    assert _invalid_optional_field(field, value) == expected


@pytest.mark.parametrize(
    ("name", "brand", "store", "expected"),
    [
        ("", "", "", {"error": "validation_error", "field": "name"}),
        (123, "", "", {"error": "validation_error", "field": "name"}),
        ("fone", "", "", {"error": "validation_error", "field": "brand"}),
        ("fone", b"XYZ", 123, {"error": "validation_error", "field": "brand"}),
        ("fone", "XYZ", "", {"error": "validation_error", "field": "store"}),
        ("fone", "XYZ", 123, {"error": "validation_error", "field": "store"}),
        (None, None, None, None),
        (" fone ", " XYZ ", " libre_store ", None),
        (None, "XYZ", None, None),
    ],
)
def test_search_validation_error_order(name, brand, store, expected):
    assert _search_validation_error(name, brand, store) == expected


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"prices_by_store": None},
        {"prices_by_store": "n/a"},
        {"prices_by_store": ["libre_store"]},
        {"prices_by_store": 123},
    ],
)
def test_filter_prices_by_store_non_dict_prices_verbatim_identity(body):
    assert _filter_prices_by_store(body, "fone-xyz", "libre_store") is body


def test_filter_prices_by_store_found_single_new_dict_no_mutation():
    prices = {"china_store": 175.14, "libre_store": 182.01}
    body = {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "prices_by_store": prices,
        "other": 1,
    }

    result = _filter_prices_by_store(body, "fone-xyz", "libre_store")

    assert result == {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "prices_by_store": {"libre_store": 182.01},
        "other": 1,
    }
    assert result is not body
    assert result["prices_by_store"] is not prices
    assert body["prices_by_store"] == {
        "china_store": 175.14,
        "libre_store": 182.01,
    }


def test_filter_prices_by_store_not_found_order_and_empty():
    body = {
        "prices_by_store": {"mara_stores": 216.53, "china_store": 175.14}
    }

    assert _filter_prices_by_store(body, "fone-xyz", "unknown_store") == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "unknown_store",
        "available_stores": ["mara_stores", "china_store"],
    }
    assert _filter_prices_by_store(
        {"prices_by_store": {}}, "fone-xyz", "libre_store"
    ) == {
        "error": "store_not_found",
        "product_id": "fone-xyz",
        "store": "libre_store",
        "available_stores": [],
    }


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (dict(SEARCH_ITEM), dict(SEARCH_MAPPED)),
        (
            {**SEARCH_ITEM, "stores": ["china_store", 123, None, b"x", True, "mara_stores"]},
            {**SEARCH_MAPPED, "stores": ["china_store", "mara_stores"]},
        ),
        ({**SEARCH_ITEM, "stores": "china_store"}, {**SEARCH_MAPPED, "stores": []}),
        (
            {**SEARCH_ITEM, "stores": ("china_store", "libre_store")},
            {**SEARCH_MAPPED, "stores": []},
        ),
        ({**SEARCH_ITEM, "stores": None}, {**SEARCH_MAPPED, "stores": []}),
        (
            {"product_id": "x-1", "name": "X One", "brand": "X"},
            {
                "product_id": "x-1",
                "name": "X One",
                "brand": "X",
                "category": None,
                "stores": [],
            },
        ),
        (
            {},
            {
                "product_id": None,
                "name": None,
                "brand": None,
                "category": None,
                "stores": [],
            },
        ),
        ({**SEARCH_ITEM, "stores": []}, {**SEARCH_MAPPED, "stores": []}),
    ],
)
def test_map_search_product_whitelist_and_stores_filter(item, expected):
    result = _map_search_product(item)

    assert result == expected
    assert set(result) == {"product_id", "name", "brand", "category", "stores"}


@pytest.mark.parametrize("result", [["x"], "text", None, 42, ("a",)])
def test_map_search_result_non_dict_verbatim(result):
    assert _map_search_result(result) == result


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"count": 3},
        {"products": None},
        {"products": "nope"},
        {"products": {"a": 1}},
    ],
)
def test_map_search_result_missing_or_non_list_products_verbatim(body):
    assert _map_search_result(body) == body


def test_map_search_result_recomputes_count_skips_non_dict_drops_extras():
    mapped_item = {**SEARCH_MAPPED, "stores": ["china_store", "libre_store"]}
    body = {
        "products": [
            "junk",
            {**SEARCH_ITEM, "stores": ["china_store", 123, "libre_store"]},
            42,
            {"product_id": "x-1", "name": "X One", "brand": "X"},
        ],
        "count": 999,
        "extra_top": "drop",
    }

    assert _map_search_result(body) == {
        "products": [
            mapped_item,
            {
                "product_id": "x-1",
                "name": "X One",
                "brand": "X",
                "category": None,
                "stores": [],
            },
        ],
        "count": 2,
    }
    assert _map_search_result({"products": [], "count": 999}) == {
        "products": [],
        "count": 0,
    }


@pytest.mark.parametrize(
    ("kwargs", "params"),
    [
        ({"name": "fone"}, {"name": "fone"}),
        ({"brand": "XYZ"}, {"brand": "XYZ"}),
        ({"name": "fone", "brand": "XYZ"}, {"name": "fone", "brand": "XYZ"}),
        ({"name": "  fone  ", "brand": " XYZ "}, {"name": "  fone  ", "brand": " XYZ "}),
        ({}, {}),
    ],
)
def test_search_products_direct_params_provided_only_verbatim(kwargs, params):
    body = {"products": [], "count": 0}
    transport = _RawTransport(_response(body))
    paid, executor = _paid(transport)

    assert paid.search_products(**kwargs) == body
    assert transport.calls == [
        ("GET", "/catalog/products/search", params, None, None)
    ]
    assert list(transport.calls[0][2]) == list(params)
    assert executor.execute_calls == []


def test_search_products_direct_failure_payloads_exact_echoes():
    missing = PaidTools(RecordingExecutor())
    assert missing.search_products(name="fone", brand="XYZ") == {
        "error": "catalog_unavailable",
        "name": "fone",
        "brand": "XYZ",
        "category": None,
    }
    paid_none, executor_none = _paid(None)
    assert paid_none.search_products(name="fone") == {
        "error": "catalog_unavailable",
        "name": "fone",
        "brand": None,
        "category": None,
    }
    assert executor_none.execute_calls == []

    timeout_paid, timeout_executor = _paid(TimeoutTransport())
    assert timeout_paid.search_products(name="fone", brand="XYZ") == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": "XYZ",
        "category": None,
    }
    assert timeout_executor.execute_calls == []

    for status in (500, 404):
        transport = ScriptedTransport(
            _response({"x": 1}, status=status)
        )
        paid, executor = _paid(transport)
        assert paid.search_products(name="fone", brand="XYZ") == {
            "error": f"unexpected_status_{status}",
            "name": "fone",
            "brand": "XYZ",
            "category": None,
            "status": status,
        }
        assert executor.execute_calls == []


@pytest.mark.parametrize(
    "json_body",
    [{"products": [], "count": 0}, {}, None, ["verbatim-list"]],
)
def test_search_products_direct_200_body_or_empty(json_body):
    transport = ScriptedTransport(
        SimpleNamespace(status_code=200, json_body=json_body)
    )
    paid, executor = _paid(transport)

    assert paid.search_products(name="fone") == (json_body or {})
    assert executor.execute_calls == []


def test_product_catalog_search_direct_validation_mapping_store_not_sent():
    transport = _RawTransport(_response(_search_body([dict(SEARCH_ITEM)])))
    paid, executor = _paid(transport)

    assert paid._product_catalog_search("", "XYZ", None) == {
        "error": "validation_error",
        "field": "name",
    }
    assert paid._product_catalog_search(None, "", 123) == {
        "error": "validation_error",
        "field": "brand",
    }
    assert paid._product_catalog_search("fone", "XYZ", "") == {
        "error": "validation_error",
        "field": "store",
    }
    assert transport.calls == []

    assert paid._product_catalog_search("fone", "XYZ", "libre_store") == {
        "products": [dict(SEARCH_MAPPED)],
        "count": 1,
    }
    assert transport.calls == [
        ("GET", "/catalog/products/search", {"name": "fone", "brand": "XYZ"}, None, None)
    ]
    assert executor.execute_calls == []


def test_product_catalog_detail_direct_validation_filter_and_404():
    transport = ScriptedTransport(_response(dict(BODY)))
    paid, _executor = _paid(transport)

    assert paid._product_catalog_detail("  ", 123) == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert paid._product_catalog_detail(None, "libre_store") == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert paid._product_catalog_detail("fone-xyz", 123) == {
        "error": "validation_error",
        "field": "store",
    }
    assert paid._product_catalog_detail("fone-xyz", "") == {
        "error": "validation_error",
        "field": "store",
    }
    assert transport.calls == []

    filtered = paid._product_catalog_detail("fone-xyz", "libre_store")
    assert filtered["prices_by_store"] == {"libre_store": 182.01}

    missing_paid, _e = _paid(
        ScriptedTransport(_response({"detail": "nope"}, status=404))
    )
    assert missing_paid._product_catalog_detail("nope", "libre_store") == {
        "error": "not_found",
        "product_id": "nope",
        "status": 404,
    }

    nondict_paid, _e2 = _paid(
        ScriptedTransport(_response(["unexpected"]))
    )
    assert nondict_paid._product_catalog_detail(
        "fone-xyz", "libre_store"
    ) == ["unexpected"]


def test_wrapper_dispatch_precedence_invalid_and_neither_manual_probe():
    detail_transport = ScriptedTransport(_response(dict(BODY)))
    paid, executor = _paid(detail_transport)
    wrapper = _catalog(paid)

    assert wrapper(
        tool_context=_ctx(), product_id="fone-xyz", name=123, brand=""
    ) == BODY
    assert detail_transport.calls == [
        ("GET", "/catalog/products/fone-xyz", None, None, None)
    ]

    search_transport = ScriptedTransport(
        _response(_search_body([dict(SEARCH_ITEM)]))
    )
    paid2, executor2 = _paid(search_transport)
    wrapper2 = _catalog(paid2)

    assert wrapper2(tool_context=_ctx(), product_id="  ", name="fone") == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert wrapper2(tool_context=_ctx(), product_id=123, name="fone") == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert wrapper2(tool_context=_ctx()) == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert wrapper2(tool_context=_ctx(), store="") == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert wrapper2(tool_context=_ctx(), store=123) == {
        "error": "validation_error",
        "field": "product_id",
    }
    assert search_transport.calls == []
    assert executor.execute_calls == []
    assert executor2.execute_calls == []


def test_wrapper_search_branch_manual_probe_mapping_and_failures():
    transport = ScriptedTransport(
        _response(_search_body([dict(SEARCH_ITEM)]))
    )
    paid, executor = _paid(transport)
    wrapper = _catalog(paid)

    assert wrapper(tool_context=_ctx(), name="fone", store="") == {
        "error": "validation_error",
        "field": "store",
    }
    assert transport.calls == []

    assert wrapper(
        tool_context=_ctx(), name="fone", brand="XYZ", store="libre_store"
    ) == {"products": [dict(SEARCH_MAPPED)], "count": 1}
    assert transport.calls == [
        ("GET", "/catalog/products/search", {"name": "fone", "brand": "XYZ"}, None, None)
    ]
    assert executor.execute_calls == []

    timeout_paid, timeout_executor = _paid(TimeoutTransport())
    assert _catalog(timeout_paid)(
        tool_context=_ctx(), name="fone", brand="XYZ"
    ) == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": "XYZ",
        "category": None,
    }
    assert timeout_executor.execute_calls == []
