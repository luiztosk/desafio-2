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

from buyer_api.agent import build_agent
from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import PaidTools

FREE = ["get_checkout_context", "commit_order", "clear_product_lock"]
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
    return paid.model_tools()["catalog_product"]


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
    ) == {"blocked": "timeout", "tool": "catalog_product", "product_id": "fone-xyz"}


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


def _capture_tools(monkeypatch, profile, inventory):
    monkeypatch.setattr("strands.Agent", FakeAgent)
    FakeAgent.instances.clear()
    build_agent(object(), model=object(), profile=profile, paid_tools=inventory)
    assert len(FakeAgent.instances) == 1
    return FakeAgent.instances[-1].kwargs["tools"]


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
    assert names == [*FREE, "catalog_product", *PAID]
    assert names.count("catalog_product") == 1

    catalog = tools[3]
    assert catalog(tool_context=_ctx(), product_id="fone-xyz") == body_b
    assert len(transport_b.calls) == 1
    assert transport_a.calls == []


def test_one_shot_iterator_inventory_materialized_once(monkeypatch):
    paid, _executor = _paid(ScriptedTransport(_response(dict(BODY))))
    inventory = iter([paid.shipping_quotes, paid.aggregator_coupons, paid.store_applicable_coupons])

    tools = _capture_tools(monkeypatch, "public_only", inventory)

    assert _tool_names(tools) == [*FREE, "catalog_product"]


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
    assert names == [*FREE, "catalog_product", *PAID]
    assert names.count("catalog_product") == 1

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

    assert _tool_names(tools) == [*FREE, "catalog_product"]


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

    assert "catalog_product" in agent.tool_registry.registry
    spec_names = [spec["name"] for spec in agent.tool_registry.get_all_tool_specs()]
    assert "catalog_product" in spec_names
    assert spec_names.count("catalog_product") == 1
