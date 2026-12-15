"""ACC-001..007 driver invariants + build_agent conformance (Plan 23 §5/§2.6).

Steps are dictated by the frozen scenarios; assertions cover tool
sequencing, spend accounting, blocked adaptation, and commit shape —
never model choice (driver honesty boundary).
"""

from typing import ClassVar

import pytest
from conftest import TASK_ID, make_stack
from driver import (
    Ambiguous,
    NotFound,
    Resolved,
    ScriptedTurnDriver,
    resolve_product,
)

from buyer_api.agent import build_agent, invocation_state_for
from shared_python.profiles import PROFILES
from shared_python.prompts import SYSTEM_PROMPT


def _driver(cap: float):
    stack = make_stack(cap=cap)
    return stack, ScriptedTurnDriver(stack)


def _run_libre_fork_delivery(cap: float):
    """Shared ACC-003/ACC-006 plan: resolve -> applicable -> shipping -> commit."""
    stack, driver = _driver(cap=cap)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            (
                "store_applicable_coupons",
                {"store": "libre_store", "customer_profile": {}},
            ),
            ("shipping_quotes", {"store": "libre_store", "postal_code": "01310-000"}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    return stack, driver, result


def _assert_commit_once_last(result, *, store: str, product_id: str):
    assert len(result.commits) == 1
    commit = result.commits[0]
    assert result.tool_names[-1] == "commit_order"
    assert set(commit.model_dump()) <= {"store", "product_id", "coupon_code"}
    assert commit.store == store
    assert commit.product_id == product_id
    return commit


# ---------------------------------------------------------------------------
# Fuzzy seam pinned examples (Plan 23 §9)
# ---------------------------------------------------------------------------
def test_resolve_unique_query():
    outcome = resolve_product("Fone XYZ")
    assert outcome == Resolved(product_id="fone-xyz")


def test_resolve_ambiguous_query():
    outcome = resolve_product("PlayStation 5")
    assert isinstance(outcome, Ambiguous)
    assert len(outcome.candidate_ids) >= 2
    assert "prod_1001el482" in outcome.candidate_ids


def test_resolve_zero_match_query():
    outcome = resolve_product("zxqw gibberish nonexistent")
    assert isinstance(outcome, NotFound)


# ---------------------------------------------------------------------------
# ACC-001 generic delivery: resolve->aggregator->shipping->applicable->commit
# ---------------------------------------------------------------------------
def test_acc001_generic_delivery_spend_006():
    stack, driver = _driver(cap=0.06)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("aggregator_coupons", {}),
            ("shipping_quotes", {"store": "libre_store", "postal_code": "01310-000"}),
            (
                "store_applicable_coupons",
                {
                    "store": "libre_store",
                    "customer_profile": {"first_purchase": ["libre_store"]},
                },
            ),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.tool_names == [
        "resolve_product",
        "aggregator_coupons",
        "shipping_quotes",
        "store_applicable_coupons",
        "commit_order",
    ]
    commit = _assert_commit_once_last(
        result, store="libre_store", product_id="fone-xyz"
    )
    assert (
        commit.coupon_code == result.results["store_applicable_coupons"]["best_coupon"]
    )
    assert commit.coupon_code is not None
    assert stack.recorder.count == 0
    assert driver.remaining() == pytest.approx(0.00)
    assert driver.spent(0.06) == pytest.approx(0.06)


# ---------------------------------------------------------------------------
# ACC-002 pickup: shipping never called, commit once with confirmed coupon
# ---------------------------------------------------------------------------
def test_acc002_pickup_skips_shipping():
    stack, driver = _driver(cap=0.10)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("aggregator_coupons", {}),
            (
                "store_applicable_coupons",
                {"store": "libre_store", "customer_profile": {}},
            ),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert "shipping_quotes" not in result.tool_names
    assert all(req["path"] != "/entregas/cotacoes" for req in stack.transport.requests)
    commit = _assert_commit_once_last(
        result, store="libre_store", product_id="fone-xyz"
    )
    assert (
        commit.coupon_code == result.results["store_applicable_coupons"]["best_coupon"]
    )
    assert driver.spent(0.10) == pytest.approx(0.04)


# ---------------------------------------------------------------------------
# ACC-003 specific-store fork delivery (libre): no aggregator, spend 0.05
# ---------------------------------------------------------------------------
def test_acc003_fork_delivery_libre_spend_005():
    _stack, driver, result = _run_libre_fork_delivery(cap=0.05)
    assert "aggregator_coupons" not in result.tool_names
    assert "store_applicable_coupons" in result.tool_names
    assert "shipping_quotes" in result.tool_names
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.spent(0.05) == pytest.approx(0.05)
    assert driver.remaining() == pytest.approx(0.00)


# ---------------------------------------------------------------------------
# ACC-004 specific-store fork pickup (mara): applicable only, spend 0.03
# ---------------------------------------------------------------------------
def test_acc004_fork_pickup_mara_spend_003():
    _stack, driver = _driver(cap=0.03)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            (
                "store_applicable_coupons",
                {"store": "mara_stores", "customer_profile": {}},
            ),
            ("commit", {"store": "mara_stores"}),
        ]
    )
    assert result.tool_names == [
        "resolve_product",
        "store_applicable_coupons",
        "commit_order",
    ]
    commit = _assert_commit_once_last(
        result, store="mara_stores", product_id="fone-xyz"
    )
    assert commit.coupon_code == "DESCONTO20"
    assert driver.spent(0.03) == pytest.approx(0.03)


# ---------------------------------------------------------------------------
# ACC-005 free data sufficient (public_only): zero paid calls, commit once
# ---------------------------------------------------------------------------
def test_acc005_public_only_zero_spend():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("get_checkout_context", {}),
            ("commit", {"store": "libre_store", "coupon_code": None}),
        ]
    )
    assert stack.transport.requests == []
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.spent(0.05) == 0.0
    assert driver.remaining() == pytest.approx(0.05)


# ---------------------------------------------------------------------------
# ACC-006 blocked paid call still commits once (KMS unchanged by the block)
# ---------------------------------------------------------------------------
def test_acc006_cap_exhausted_still_commits_once():
    stack, driver, result = _run_libre_fork_delivery(cap=0.03)
    assert result.blocked == [
        {
            "blocked": "budget",
            "tool": "shipping_quotes",
            "required": 0.02,
            "remaining": 0.0,
        }
    ]
    # Exactly one sign total (the successful applicable call); the blocked
    # shipping attempt never reached the signer or the seller.
    assert stack.kms.calls == 1
    assert all(req["path"] != "/entregas/cotacoes" for req in stack.transport.requests)
    assert len(stack.transport.requests) == 2  # unsigned+retry of applicable only
    _assert_commit_once_last(result, store="libre_store", product_id="fone-xyz")
    assert driver.remaining() == pytest.approx(0.00)


# ---------------------------------------------------------------------------
# ACC-007 ambiguous resolution: clarification ends turn, no commit; follow-up ok
# ---------------------------------------------------------------------------
def test_acc007_ambiguous_ends_turn_without_commit():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "PlayStation 5"}),
            ("aggregator_coupons", {}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.clarification == "ambiguous"
    assert result.commits == []
    assert "commit_order" not in result.tool_names
    assert stack.transport.requests == []
    assert stack.kms.calls == 0
    # Follow-up turn with an exact product may commit (same driver/state).
    follow = driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("commit", {"store": "libre_store", "coupon_code": None}),
        ]
    )
    assert follow.clarification is None
    _assert_commit_once_last(follow, store="libre_store", product_id="fone-xyz")


def test_acc007_not_found_ends_turn_without_commit():
    stack, driver = _driver(cap=0.05)
    result = driver.run(
        [
            ("resolve_product", {"query": "zxqw gibberish nonexistent"}),
            ("commit", {"store": "libre_store"}),
        ]
    )
    assert result.clarification == "not_found"
    assert result.commits == []
    assert stack.kms.calls == 0


# ---------------------------------------------------------------------------
# build_agent construction conformance (strands.Agent seam, no live LLM)
# ---------------------------------------------------------------------------
class _CapturingAgent:
    captured: ClassVar[dict] = {}

    def __init__(self, **kwargs):
        type(self).captured = kwargs
        self.kwargs = kwargs


def aggregator_coupons():
    """Fake paid tool for construction tests; never invoked."""
    return {}


def store_applicable_coupons():
    """Fake paid tool for construction tests; never invoked."""
    return {}


def shipping_quotes():
    """Fake paid tool for construction tests; never invoked."""
    return {}


FREE_NAMES = ["get_checkout_context", "commit_order", "clear_product_lock"]


def _names_of(tools):
    """Tool names for decorated wrappers (tool_name) and plain fakes (__name__)."""
    names = []
    for tool in tools:
        name = getattr(tool, "tool_name", None) or getattr(tool, "__name__", None)
        if name is None and hasattr(tool, "tool_spec"):
            name = tool.tool_spec["name"]
        names.append(name if name is not None else tool)
    return names


def _install_counting_agent(monkeypatch):
    """Patch strands.Agent with a fake recording every construction."""
    import strands

    constructed: list[dict] = []

    class _CountingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)
            self.kwargs = kwargs

    monkeypatch.setattr(strands, "Agent", _CountingAgent)
    return constructed


def test_build_agent_construction(monkeypatch):
    import strands

    from buyer_api.hooks import BudgetGuard as LazyBudgetGuard

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    monkeypatch.setitem(PROFILES, "all", ["aggregator_coupons"])
    profiles_before = {k: list(v) for k, v in PROFILES.items()}
    fake_ledger = object()
    agent = build_agent(
        fake_ledger,
        model="fake-model-x",
        profile="all",
        paid_tools=[aggregator_coupons],
    )
    assert isinstance(agent, _CapturingAgent)
    kwargs = _CapturingAgent.captured
    from strands.models.bedrock import BedrockModel

    assert isinstance(kwargs["model"], BedrockModel)
    assert kwargs["model"].get_config()["model_id"] == "fake-model-x"
    assert kwargs["model"].get_config()["temperature"] == 0
    assert kwargs["system_prompt"] == SYSTEM_PROMPT
    assert len(kwargs["hooks"]) == 1
    assert isinstance(kwargs["hooks"][0], LazyBudgetGuard)
    assert _names_of(kwargs["tools"]) == [
        "get_checkout_context",
        "commit_order",
        "clear_product_lock",
        "aggregator_coupons",
    ]
    assert all(hasattr(tool, "tool_spec") for tool in kwargs["tools"][:3])
    assert kwargs["tools"][3] is aggregator_coupons
    assert not any(isinstance(tool, str) for tool in kwargs["tools"])
    assert kwargs["state"] == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    # Composition must not mutate the shared PROFILES dict.
    assert {k: list(v) for k, v in PROFILES.items()} == profiles_before


def test_invocation_state_for_has_no_cap_key():
    state = invocation_state_for("u1", TASK_ID, user_postal_code="01310-000")
    assert set(state) == {
        "user_id",
        "task_id",
        "user_postal_code",
        "shipping_method",
        "customer_profile",
        "usage_limits",
    }
    assert not any("cap" in key for key in state)


# ---------------------------------------------------------------------------
# Profile resolution (Plan 28 §4): PROFILES names resolve via the paid_tools
# inventory by __name__; extras dropped; missing names fail before construction.
# ---------------------------------------------------------------------------
def test_build_agent_resolves_hit_in_profile_order_not_inventory_order(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(PROFILES, "all", ["shipping_quotes", "aggregator_coupons"])
    build_agent(
        object(), profile="all", paid_tools=[aggregator_coupons, shipping_quotes]
    )
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _names_of(tools) == [*FREE_NAMES, "shipping_quotes", "aggregator_coupons"]
    assert tools[3] is shipping_quotes
    assert tools[4] is aggregator_coupons
    assert not any(isinstance(tool, str) for tool in tools)


def test_build_agent_profile_subset_governs_and_drops_extras(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(PROFILES, "plus_shipping", ["shipping_quotes"])
    build_agent(
        object(),
        profile="plus_shipping",
        paid_tools=[aggregator_coupons, store_applicable_coupons, shipping_quotes],
    )
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _names_of(tools) == [*FREE_NAMES, "shipping_quotes"]
    assert tools[-1] is shipping_quotes
    assert aggregator_coupons not in tools
    assert store_applicable_coupons not in tools


def test_build_agent_public_only_trio_only_with_inventory_and_none(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    build_agent(
        object(),
        profile="public_only",
        paid_tools=[aggregator_coupons, store_applicable_coupons, shipping_quotes],
    )
    build_agent(object(), profile="public_only", paid_tools=None)
    assert len(constructed) == 2
    assert _names_of(constructed[0]["tools"]) == FREE_NAMES
    assert _names_of(constructed[1]["tools"]) == FREE_NAMES


def test_build_agent_unknown_tool_name_raises_before_construction(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(PROFILES, "custom_unknown", ["nope_tool"])
    with pytest.raises(ValueError) as excinfo:
        build_agent(object(), profile="custom_unknown", paid_tools=[aggregator_coupons])
    message = str(excinfo.value)
    assert "unresolved profile tools" in message
    assert "'custom_unknown'" in message
    assert "nope_tool" in message
    assert constructed == []


def test_build_agent_two_missing_names_listed_in_profile_order_exact_message(
    monkeypatch,
):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(
        PROFILES,
        "custom_missing",
        ["zeta_missing", "shipping_quotes", "alpha_missing"],
    )
    with pytest.raises(ValueError) as excinfo:
        build_agent(object(), profile="custom_missing", paid_tools=[shipping_quotes])
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_missing': "
        "zeta_missing, alpha_missing"
    )
    assert constructed == []
    # One entry per profile occurrence: a duplicated missing name lists twice.
    monkeypatch.setitem(PROFILES, "custom_missing", ["missing_x", "missing_x"])
    with pytest.raises(ValueError) as excinfo:
        build_agent(object(), profile="custom_missing", paid_tools=[shipping_quotes])
    assert str(excinfo.value) == (
        "unresolved profile tools for profile 'custom_missing': missing_x, missing_x"
    )
    assert constructed == []


def test_build_agent_none_and_empty_inventory_with_names_raise(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(
        PROFILES, "custom_names", ["shipping_quotes", "aggregator_coupons"]
    )
    for paid_tools in (None, []):
        with pytest.raises(ValueError) as excinfo:
            build_agent(object(), profile="custom_names", paid_tools=paid_tools)
        assert str(excinfo.value) == (
            "unresolved profile tools for profile 'custom_names': "
            "shipping_quotes, aggregator_coupons"
        )
    assert constructed == []


def test_build_agent_duplicate_inventory_names_first_wins(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)

    def make_shipping():
        def shipping_quotes():
            return {}

        return shipping_quotes

    first_shipping = make_shipping()
    second_shipping = make_shipping()
    assert first_shipping is not second_shipping
    monkeypatch.setitem(PROFILES, "custom_dup", ["shipping_quotes"])
    build_agent(
        object(),
        profile="custom_dup",
        paid_tools=[first_shipping, second_shipping],
    )
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _names_of(tools) == [*FREE_NAMES, "shipping_quotes"]
    assert tools[-1] is first_shipping
    assert second_shipping not in tools


def test_build_agent_unnamed_inventory_entries_skipped(monkeypatch):
    from types import SimpleNamespace

    constructed = _install_counting_agent(monkeypatch)
    odd_named = SimpleNamespace(__name__=123)
    monkeypatch.setitem(PROFILES, "custom_unnamed", ["shipping_quotes"])
    with pytest.raises(ValueError) as excinfo:
        build_agent(
            object(), profile="custom_unnamed", paid_tools=[object(), odd_named]
        )
    assert "unresolved profile tools" in str(excinfo.value)
    assert "shipping_quotes" in str(excinfo.value)
    assert constructed == []
    build_agent(object(), profile="public_only", paid_tools=[object(), odd_named])
    assert len(constructed) == 1
    assert _names_of(constructed[0]["tools"]) == FREE_NAMES


def test_build_agent_string_in_inventory_never_indexed(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    monkeypatch.setitem(PROFILES, "custom_strinv", ["shipping_quotes"])
    with pytest.raises(ValueError) as excinfo:
        build_agent(object(), profile="custom_strinv", paid_tools=["shipping_quotes"])
    assert "unresolved profile tools" in str(excinfo.value)
    assert "shipping_quotes" in str(excinfo.value)
    assert constructed == []


def test_build_agent_non_string_profile_entry_passthrough(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    sentinel_profile_tool = object()
    monkeypatch.setitem(
        PROFILES, "custom_mixed", [sentinel_profile_tool, "shipping_quotes"]
    )
    build_agent(object(), profile="custom_mixed", paid_tools=[shipping_quotes])
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _names_of(tools[:3]) == FREE_NAMES
    assert tools[3] is sentinel_profile_tool
    assert tools[4] is shipping_quotes


def test_build_agent_unknown_profile_keyerror_before_construction(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    with pytest.raises(KeyError):
        build_agent(object(), profile="no_such_profile", paid_tools=[shipping_quotes])
    assert constructed == []


def test_build_agent_resolves_real_bound_paid_tools_to_wrapper(monkeypatch):
    constructed = _install_counting_agent(monkeypatch)
    stack = make_stack()
    bound_aggregator = stack.tools.aggregator_coupons
    bound_shipping = stack.tools.shipping_quotes
    monkeypatch.setitem(PROFILES, "custom_real", ["aggregator_coupons"])
    build_agent(
        stack.ledger,
        profile="custom_real",
        paid_tools=[bound_shipping, bound_aggregator],
    )
    assert len(constructed) == 1
    tools = constructed[0]["tools"]
    assert _names_of(tools) == [*FREE_NAMES, "product_catalog", "aggregator_coupons"]
    assert tools[3].tool_spec["name"] == "product_catalog"
    assert tools[-1] is not bound_aggregator
    assert tools[-1].tool_spec["name"] == "aggregator_coupons"
    assert bound_shipping not in tools


def test_build_agent_real_strands_construction_all_and_public_only(monkeypatch):
    from strands import Agent as RealAgent
    from strands import tool
    from strands.models.model import Model

    from shared_python.in_memory_ledger import InMemoryLedger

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

    @tool
    def aggregator_coupons(product_id: str = "") -> dict:
        """Fake aggregator tool."""
        return {}

    @tool
    def store_applicable_coupons(store: str = "") -> dict:
        """Fake applicable tool."""
        return {}

    @tool
    def shipping_quotes(store: str = "") -> dict:
        """Fake shipping tool."""
        return {}

    ledger = InMemoryLedger()
    monkeypatch.setitem(
        PROFILES,
        "all",
        ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"],
    )
    fake_model = _FakeModel()
    agent = build_agent(
        ledger,
        model=fake_model,
        profile="all",
        paid_tools=[shipping_quotes, aggregator_coupons, store_applicable_coupons],
    )
    assert isinstance(agent, RealAgent)
    assert agent.model is fake_model
    paid_names = {"aggregator_coupons", "store_applicable_coupons", "shipping_quotes"}
    assert paid_names <= set(agent.tool_registry.registry)

    # Real bound PaidTools methods also construct offline (no raw strings).
    stack = make_stack()
    bound_model = _FakeModel()
    bound_agent = build_agent(
        stack.ledger,
        model=bound_model,
        profile="all",
        paid_tools=[
            stack.tools.shipping_quotes,
            stack.tools.aggregator_coupons,
            stack.tools.store_applicable_coupons,
        ],
    )
    assert isinstance(bound_agent, RealAgent)
    assert bound_agent.model is bound_model
    assert set(bound_agent.tool_registry.registry) == {
        "get_checkout_context",
        "commit_order",
        "clear_product_lock",
        "product_catalog",
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
    }

    public_model = _FakeModel()
    public_agent = build_agent(
        ledger, model=public_model, profile="public_only", paid_tools=None
    )
    assert isinstance(public_agent, RealAgent)
    assert public_agent.model is public_model
    assert not paid_names & set(public_agent.tool_registry.registry)
