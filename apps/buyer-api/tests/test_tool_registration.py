"""REG-01..06: Haiku tool-registration offline proofs (Plan 61 F1+F2).

Zero network/AWS/model calls: a scripted fake strands Model drives the
real Agent loop; the seller is the in-process conftest stack.
"""

import json
from types import SimpleNamespace

import pytest
from conftest import TASK_ID, make_stack
from strands.models.model import Model

from buyer_api.agent import _model_tools_for_resolved, build_agent, invocation_state_for
from buyer_api.paid import CartItem
from buyer_api.tools import PaidTools, commit_offer
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import OrderCommit

FREE_NAMES = ["get_checkout_context", "commit_offer", "clear_product_lock"]
PAID_NAMES = ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]
CATALOG_NAMES = ["product_catalog"]
ALL_NAMES = FREE_NAMES + CATALOG_NAMES + PAID_NAMES


class _FakeModel(Model):
    """Minimal inert Model for registry/BedrockModel-independent builds."""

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


def _tool_events(name, tool_use_id, inp):
    return [
        {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": name}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(inp)}}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
    ]


def _text_events(text):
    return [
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": text}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "end_turn"}},
    ]


class _ScriptedModel(Model):
    """Plays back queued Bedrock-style event batches, one per stream call."""

    def __init__(self, scripts):
        self._scripts = list(scripts)
        self.calls = 0

    def get_config(self):
        return {"model_id": "fake-model"}

    def update_config(self, **kwargs):
        pass

    async def structured_output(self, *args, **kwargs):
        if False:
            yield {}

    async def stream(self, messages=None, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        for event in self._scripts.pop(0):
            yield event


def _bound_inventory(stack):
    tools = stack.tools
    return [tools.aggregator_coupons, tools.store_applicable_coupons, tools.shipping_quotes]


def _build(profile="all", model=None, stack=None):
    stack = stack or make_stack()
    return stack, build_agent(
        stack.ledger,
        model=model or _FakeModel(),
        profile=profile,
        paid_tools=_bound_inventory(stack),
    )


# ---------------------------------------------------------------------------
# REG-01: registry contains exactly the 7 tools (per-tool pins)
# ---------------------------------------------------------------------------
def test_registry_all_exactly_seven():
    _stack, agent = _build()
    assert set(agent.tool_registry.registry) == set(ALL_NAMES)
    assert len(agent.tool_registry.registry) == 7


def test_catalog_product_in_registry_and_specs_all_profile():
    _stack, agent = _build(profile="all")
    assert "product_catalog" in agent.tool_registry.registry
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    assert "product_catalog" in specs


@pytest.mark.parametrize("tool_name", ALL_NAMES)
def test_registry_contains_each_tool_name(tool_name):
    _stack, agent = _build()
    assert tool_name in agent.tool_registry.registry


@pytest.mark.parametrize("tool_name", ALL_NAMES)
def test_tool_spec_present_for_each_tool(tool_name):
    _stack, agent = _build()
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    assert tool_name in specs


def test_registry_public_only_trio_plus_catalog_with_inventory():
    _stack, agent = _build(profile="public_only")
    assert set(agent.tool_registry.registry) == {*FREE_NAMES, *CATALOG_NAMES}
    assert "product_catalog" in agent.tool_registry.registry
    for paid in PAID_NAMES:
        assert paid not in agent.tool_registry.registry


def test_registry_public_only_no_inventory_exactly_trio():
    stack = make_stack()
    agent = build_agent(
        stack.ledger, model=_FakeModel(), profile="public_only", paid_tools=None
    )
    assert set(agent.tool_registry.registry) == set(FREE_NAMES)
    assert "product_catalog" not in agent.tool_registry.registry


# ---------------------------------------------------------------------------
# REG-02: BedrockModel format_request carries toolConfig + temperature 0
# ---------------------------------------------------------------------------
def test_default_string_model_is_bedrock_temperature_zero():
    from strands.models.bedrock import BedrockModel

    stack = make_stack()
    agent = build_agent(
        stack.ledger, profile="all", paid_tools=_bound_inventory(stack)
    )
    assert isinstance(agent.model, BedrockModel)
    config = agent.model.get_config()
    assert config["temperature"] == 0
    assert config["model_id"] == "us.anthropic.claude-haiku-4-5-20251001-v1:0"


def test_format_request_toolconfig_and_inference():
    stack = make_stack()
    agent = build_agent(
        stack.ledger, profile="all", paid_tools=_bound_inventory(stack)
    )
    req = agent.model.format_request(
        messages=[{"role": "user", "content": [{"text": "hi"}]}],
        tool_specs=agent.tool_registry.get_all_tool_specs(),
        system_prompt_content=[{"text": SYSTEM_PROMPT}],
    )
    assert "toolConfig" in req
    names = [t["toolSpec"]["name"] for t in req["toolConfig"]["tools"]]
    assert names == ALL_NAMES
    assert req["toolConfig"]["toolChoice"] == {"auto": {}}
    assert req["inferenceConfig"]["temperature"] == 0
    assert "maxTokens" in req["inferenceConfig"]


# ---------------------------------------------------------------------------
# REG-03/05: schema pins — no internal ids leak; business fields present
# ---------------------------------------------------------------------------
_BUSINESS = {
    "aggregator_coupons": ["product_id", "limit"],
    "store_applicable_coupons": ["store", "cart", "customer_profile"],
    "shipping_quotes": ["store", "postal_code", "cart"],
}


@pytest.mark.parametrize("tool_name", PAID_NAMES)
def test_paid_tool_spec_no_internal_leak_and_business_fields(tool_name):
    _stack, agent = _build()
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    dumped = json.dumps(specs[tool_name])
    for leaked in ("task_id", "tool_use_id", '"inp"'):
        assert leaked not in dumped
    for field_name in _BUSINESS[tool_name]:
        assert field_name in dumped


def test_free_tool_specs_names_and_no_context_param():
    _stack, agent = _build()
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    for name in FREE_NAMES:
        dumped = json.dumps(specs[name])
        assert "tool_context" not in dumped


def test_commit_offer_spec_surface_trigger_example_and_schema_unchanged():
    # Spec-surface probe only: proves the model-facing description and
    # schema reach the registry through the real build_agent. It does NOT
    # prove a live model will choose to call commit_offer; live seq3/seq9
    # post-deploy is the witness for that choice.
    _stack, agent = _build()
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    spec = specs["commit_offer"]
    description = " ".join(spec["description"].split())
    lowered = description.lower()
    for needle in [
        "call this when you are about to present the winning (best) offer",
        "closing the offer-finding task",
        "closing the offer is not a purchase",
        "before your final text answer, not after it",
        "exactly once",
        "most recent tool results for this product/store",
        "never from the example",
        "no applicable coupon",
        "coupon_code: null",
        "never include prices or shipping",
        "do not call it for price-only questions",
        "greetings",
        "clarification",
        "no composed offer",
        "after it returns, present the best offer declaratively",
    ]:
        assert needle in lowered, needle
    for example_value in ("libre_store", "fone-xyz", "PRIMEIRA30"):
        assert example_value in description, example_value
    assert "model_dump" not in lowered
    assert "coerced" not in lowered
    schema = spec["inputSchema"]["json"]
    assert schema["required"] == ["commit"]
    inner = schema["$defs"]["OrderCommit"]
    assert set(inner["properties"]) == {"store", "product_id", "coupon_code"}
    assert inner["required"] == ["store", "product_id"]


# ---------------------------------------------------------------------------
# PaidTools internal Python API preserved + wrapper server-side sourcing
# ---------------------------------------------------------------------------
def test_paid_wrapper_sourcing_shipping_quotes_direct():
    stack = make_stack()
    before = stack.ledger.remaining(TASK_ID)
    assert before == pytest.approx(1.00)
    ctx = SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-reg"},
    )
    wrapper = stack.tools.model_tools()["shipping_quotes"]
    # Empty cart: the seller shipping resource does not need a catalog
    # price lookup (catalog price-shape drift on this branch breaks the
    # non-empty-cart seller path independently of this slice).
    result = wrapper(
        tool_context=ctx,
        store="libre_store",
        postal_code="01310-000",
    )
    assert result["store"] == "libre_store"
    assert result["options"]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(before - 0.02)
    assert stack.recorder.count == 0


def test_paid_wrapper_sourcing_aggregator_direct():
    stack = make_stack()
    ctx = SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-reg-agg"},
    )
    wrapper = stack.tools.model_tools()["aggregator_coupons"]
    result = wrapper(tool_context=ctx)
    assert result["coupons"]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.99)
    assert stack.recorder.count == 0


def test_paid_tools_plain_internal_api_unchanged():
    # Direct (task_id, tool_use_id, inp) calls still work byte-compatibly.
    from buyer_api.paid import ShippingQuoteInput

    stack = make_stack()
    result = stack.tools.shipping_quotes(
        TASK_ID,
        "tu-plain",
        ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[],
        ),
    )
    assert result["store"] == "libre_store"
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(0.98)


def test_free_model_tools_names():
    from buyer_api.tools import free_model_tools

    tools = free_model_tools()
    assert [t.tool_spec["name"] for t in tools] == FREE_NAMES


def test_paid_model_tools_keys_and_specs():
    stack = make_stack()
    tools = stack.tools.model_tools()
    assert set(tools) == {*PAID_NAMES, *CATALOG_NAMES}
    for name, wrapper in tools.items():
        assert wrapper.tool_spec["name"] == name


# ---------------------------------------------------------------------------
# REG-04: mocked-model loop executes commit_offer end-to-end
# Scripted probe: proves plumbing (dict input, state trio) only, not live
# model choice to call commit_offer.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("coupon_code", ["PRIMEIRA30", None])
def test_mocked_loop_commit_offer_end_to_end(coupon_code):
    stack = make_stack()
    model = _ScriptedModel(
        [
            _tool_events(
                "commit_offer",
                "tu-commit-1",
                {
                    "commit": {
                        "store": "libre_store",
                        "product_id": "fone-xyz",
                        "coupon_code": coupon_code,
                    }
                },
            ),
            _text_events("Order committed."),
        ]
    )
    _s, agent = _build(model=model, stack=stack)
    result = agent(
        "buy fone-xyz from libre_store",
        invocation_state=invocation_state_for(
            "u1", TASK_ID, user_postal_code="01310-000"
        ),
    )
    assert agent.state.get("product_id") == "fone-xyz"
    assert agent.state.get("locked_store") == "libre_store"
    assert agent.state.get("coupon_code") == coupon_code
    assert "<function_calls>" not in str(result)
    assert model.calls == 2


# ---------------------------------------------------------------------------
# REG-06: text-only XML fake invokes nothing; registry stays non-empty pin
# ---------------------------------------------------------------------------
def test_text_only_xml_fake_invokes_nothing_registry_pinned():
    stack = make_stack()
    xml = (
        '<function_calls><invoke name="commit_offer">'
        '<parameter name="commit">{"store": "libre_store", '
        '"product_id": "fone-xyz"}</parameter></invoke></function_calls>'
    )
    model = _ScriptedModel([_text_events(xml)])
    _s, agent = _build(model=model, stack=stack)
    result = agent(
        "buy it",
        invocation_state=invocation_state_for(
            "u1", TASK_ID, user_postal_code="01310-000"
        ),
    )
    assert agent.state.get("product_id") is None
    assert agent.state.get("locked_store") is None
    assert agent.state.get("coupon_code") is None
    # Same class cannot regress silently: registry pin stays non-empty/full.
    assert set(agent.tool_registry.registry) == set(ALL_NAMES)
    assert "<function_calls>" in str(result)  # text passed through, never invoked


# ---------------------------------------------------------------------------
# Mutant-killing pins for new branches (hardender audit of tools/agent diff)
# ---------------------------------------------------------------------------
class _CaptureExecutor:
    """Records execute() calls verbatim; returns a per-tool sentinel."""

    def __init__(self):
        self.calls = []

    def execute(self, tool_name, task_id, tool_use_id, request):
        self.calls.append((tool_name, task_id, tool_use_id, request))
        return {"sentinel_tool": tool_name}


def _capture_paid():
    executor = _CaptureExecutor()
    return executor, PaidTools(executor)


def _ctx():
    return SimpleNamespace(
        invocation_state={"task_id": "task-reg-1"},
        tool_use={"toolUseId": "tu-reg-1"},
    )


def test_paid_wrapper_aggregator_delegation_defaults_and_explicit():
    executor, paid = _capture_paid()
    wrappers = paid.model_tools()
    result = wrappers["aggregator_coupons"](tool_context=_ctx())
    assert result == {"sentinel_tool": "aggregator_coupons"}
    tool, task_id, tool_use_id, request = executor.calls[-1]
    assert (tool, task_id, tool_use_id) == (
        "aggregator_coupons",
        "task-reg-1",
        "tu-reg-1",
    )
    assert request.method == "GET"
    assert request.path == "/agregador/cupons"
    assert request.params == {"limit": 20}
    wrappers["aggregator_coupons"](
        tool_context=_ctx(), product_id="fone-xyz", limit=7
    )
    assert executor.calls[-1][3].params == {"limit": 7, "product_id": "fone-xyz"}


def test_paid_wrapper_shipping_delegation_none_and_explicit_cart():
    executor, paid = _capture_paid()
    wrappers = paid.model_tools()
    result = wrappers["shipping_quotes"](
        tool_context=_ctx(), store="libre_store", postal_code="01310-000"
    )
    assert result == {"sentinel_tool": "shipping_quotes"}
    tool, task_id, tool_use_id, request = executor.calls[-1]
    assert (tool, task_id, tool_use_id) == (
        "shipping_quotes",
        "task-reg-1",
        "tu-reg-1",
    )
    assert request.method == "POST"
    assert request.path == "/entregas/cotacoes"
    assert request.json_body == {
        "store": "libre_store",
        "postal_code": "01310-000",
        "cart": [],
    }
    cart = [CartItem(product_id="fone-xyz", qty=2), CartItem(product_id="capa-abc")]
    wrappers["shipping_quotes"](
        tool_context=_ctx(),
        store="mara_stores",
        postal_code="20000-000",
        cart=cart,
    )
    assert executor.calls[-1][3].json_body == {
        "store": "mara_stores",
        "postal_code": "20000-000",
        "cart": [
            {"product_id": "fone-xyz", "qty": 2},
            {"product_id": "capa-abc", "qty": 1},
        ],
    }


def test_paid_wrapper_store_applicable_delegation_none_and_explicit():
    executor, paid = _capture_paid()
    wrappers = paid.model_tools()
    result = wrappers["store_applicable_coupons"](
        tool_context=_ctx(), store="libre_store"
    )
    assert result == {"sentinel_tool": "store_applicable_coupons"}
    tool, task_id, tool_use_id, request = executor.calls[-1]
    assert (tool, task_id, tool_use_id) == (
        "store_applicable_coupons",
        "task-reg-1",
        "tu-reg-1",
    )
    assert request.method == "POST"
    assert request.path == "/loja/cupons/aplicaveis"
    assert request.json_body == {
        "store": "libre_store",
        "cart": [],
        "customer_profile": {},
    }
    cart = [CartItem(product_id="fone-xyz", qty=3)]
    wrappers["store_applicable_coupons"](
        tool_context=_ctx(),
        store="mara_stores",
        cart=cart,
        customer_profile={"tier": "gold"},
    )
    assert executor.calls[-1][3].json_body == {
        "store": "mara_stores",
        "cart": [{"product_id": "fone-xyz", "qty": 3}],
        "customer_profile": {"tier": "gold"},
    }


@pytest.mark.parametrize("tool_name", [*PAID_NAMES, *CATALOG_NAMES])
def test_paid_tool_specs_no_tool_context_leak(tool_name):
    _stack, agent = _build()
    specs = {spec["name"]: spec for spec in agent.tool_registry.get_all_tool_specs()}
    assert "tool_context" not in json.dumps(specs[tool_name])


class _FakeState:
    def __init__(self):
        self.data = {}

    def set(self, key, value):
        self.data[key] = value

    def get(self, key):
        return self.data.get(key)


def test_commit_offer_dict_and_ordercommit_both_ways():
    ctx = SimpleNamespace(agent=SimpleNamespace(state=_FakeState()))
    message = commit_offer(
        ctx,
        OrderCommit(
            store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
        ),
    )
    assert message == "Best offer registered: fone-xyz from libre_store with coupon PRIMEIRA30"
    assert ctx.agent.state.data == {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": "PRIMEIRA30",
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }
    ctx2 = SimpleNamespace(agent=SimpleNamespace(state=_FakeState()))
    message2 = commit_offer(
        ctx2, {"store": "mara_stores", "product_id": "fone-abc"}
    )
    assert message2 == "Best offer registered: fone-abc from mara_stores"
    assert ctx2.agent.state.data == {
        "product_id": "fone-abc",
        "locked_store": "mara_stores",
        "coupon_code": None,
        "draft_product_id": None,
        "draft_store": None,
        "draft_product_name": None,
    }


def test_model_tools_for_resolved_cache_per_owner_and_passthrough(monkeypatch):
    owners_called = []
    original = PaidTools.model_tools

    def counting(self):
        owners_called.append(id(self))
        return original(self)

    monkeypatch.setattr(PaidTools, "model_tools", counting)
    executor_a, paid_a = _capture_paid()
    executor_b, paid_b = _capture_paid()

    def plain_fake():
        return {}

    sentinel = object()
    odd_name = SimpleNamespace(__self__=paid_a, __name__=123)
    foreign_owner = SimpleNamespace(__self__=object(), __name__="shipping_quotes")

    single = _model_tools_for_resolved(
        [
            paid_a.aggregator_coupons,
            paid_a.store_applicable_coupons,
            paid_a.shipping_quotes,
        ]
    )
    assert [tool.tool_spec["name"] for tool in single] == PAID_NAMES
    assert owners_called == [id(paid_a)]

    owners_called.clear()
    resolved = _model_tools_for_resolved(
        [
            odd_name,
            paid_a.aggregator_coupons,
            paid_a.shipping_quotes,
            paid_b.shipping_quotes,
            plain_fake,
            sentinel,
            foreign_owner,
        ]
    )
    assert owners_called == [id(paid_a), id(paid_b)]
    assert resolved[0] is odd_name
    assert resolved[4] is plain_fake
    assert resolved[5] is sentinel
    assert resolved[6] is foreign_owner
    assert resolved[1](tool_context=_ctx()) == {"sentinel_tool": "aggregator_coupons"}
    assert resolved[2](
        tool_context=_ctx(), store="libre_store", postal_code="01310-000"
    ) == {"sentinel_tool": "shipping_quotes"}
    assert executor_a.calls[-1][:3] == (
        "shipping_quotes",
        "task-reg-1",
        "tu-reg-1",
    )
    assert resolved[3](
        tool_context=_ctx(), store="libre_store", postal_code="01310-000"
    ) == {"sentinel_tool": "shipping_quotes"}
    assert executor_b.calls[-1][:3] == (
        "shipping_quotes",
        "task-reg-1",
        "tu-reg-1",
    )
    assert len(executor_b.calls) == 1


def test_nonstring_model_passthrough_identity():
    fake = _FakeModel()
    _stack, agent = _build(model=fake)
    assert agent.model is fake


def test_string_model_custom_id_temperature_zero():
    from strands.models.bedrock import BedrockModel

    stack = make_stack()
    agent = build_agent(
        stack.ledger, model="custom-haiku-reg", profile="public_only", paid_tools=[]
    )
    assert isinstance(agent.model, BedrockModel)
    config = agent.model.get_config()
    assert config["model_id"] == "custom-haiku-reg"
    assert config["temperature"] == 0
