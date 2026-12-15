"""Per-tool enable/disable toggles (Plan 80 §B.7 supplement tests).

Exact-value pins for the frozen-for-this-slice working spec: settings
schema normalization/validation, the ``GET /tools`` catalog, the
``build_agent`` disabled filter, and the runner/worker plumbing.
No ACC covers toggles (``features/**`` untouched); these are model-
written supplements only. Offline: fake ``verify_fn``, spy store,
captured ``strands.Agent`` construction, no network or boto3.
"""

from typing import Any

import pytest
from conftest import make_stack
from test_catalog_tool import _names
from test_settings_load import AUTH_A, build_client

from buyer_api.agent import build_agent
from buyer_api.hooks import TOOL_PRICES_USDC
from buyer_api.main import _settings_payload, _settings_snapshot
from buyer_api.stores import (
    AccountSettings,
    DynamoSettingsStore,
    _settings_from_item,
)
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from buyer_api.worker import _settings_from_record

FREE_IDS = [
    "get_checkout_context",
    "commit_order",
    "clear_product_lock",
    "product_catalog",
]
PAID_IDS = ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]
FREE_TRIO = FREE_IDS[:3]

EXPECTED_TOOLS = [
    {"id": "get_checkout_context", "kind": "free", "price_usdc": None, "enabled": True},
    {"id": "commit_order", "kind": "free", "price_usdc": None, "enabled": True},
    {"id": "clear_product_lock", "kind": "free", "price_usdc": None, "enabled": True},
    {"id": "product_catalog", "kind": "free", "price_usdc": None, "enabled": True},
    {"id": "aggregator_coupons", "kind": "paid", "price_usdc": 0.01, "enabled": True},
    {"id": "store_applicable_coupons", "kind": "paid", "price_usdc": 0.03, "enabled": True},
    {"id": "shipping_quotes", "kind": "paid", "price_usdc": 0.02, "enabled": True},
]


def _put_disabled(stack, disabled):
    return stack.client.put(
        "/settings", json={"disabled_tools": disabled}, headers=AUTH_A
    )


def _get_settings(stack):
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    return response.json()


# --- Settings schema: defaults, roundtrip, normalization (B.7.2/B.7.3) ---


def test_settings_absent_disabled_tools_defaults_empty():
    stack = build_client()
    assert _get_settings(stack) == {
        "postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }


def test_put_disabled_tools_roundtrip_echo_and_get():
    stack = build_client()
    put = _put_disabled(stack, ["commit_order"])
    assert put.status_code == 200, put.text
    assert put.json()["disabled_tools"] == ["commit_order"]
    assert _get_settings(stack)["disabled_tools"] == ["commit_order"]
    assert stack.settings_store.get("user-a").disabled_tools == ["commit_order"]


def test_put_disabled_tools_dedupes_and_catalog_orders():
    stack = build_client()
    put = _put_disabled(
        stack,
        ["shipping_quotes", "commit_order", "shipping_quotes", "get_checkout_context"],
    )
    assert put.status_code == 200, put.text
    expected = ["get_checkout_context", "commit_order", "shipping_quotes"]
    assert put.json()["disabled_tools"] == expected
    assert _get_settings(stack)["disabled_tools"] == expected
    assert stack.settings_store.get("user-a").disabled_tools == expected


def test_put_unknown_disabled_tool_422_names_id_and_stored_unchanged():
    stack = build_client()
    seed = stack.client.put(
        "/settings",
        json={"postal_code": "01310-000", "disabled_tools": ["commit_order"]},
        headers=AUTH_A,
    )
    assert seed.status_code == 200, seed.text
    stack.settings_store.get_calls.clear()
    stack.settings_store.save_calls.clear()
    rejected = stack.client.put(
        "/settings",
        json={
            "postal_code": "99999-000",
            "disabled_tools": ["bogus_tool", "commit_order"],
        },
        headers=AUTH_A,
    )
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["detail"] == "Unknown disabled_tools: bogus_tool"
    assert stack.settings_store.get_calls == []
    assert stack.settings_store.save_calls == []
    stored = _get_settings(stack)
    assert stored["postal_code"] == "01310-000"
    assert stored["disabled_tools"] == ["commit_order"]


def test_put_nonstring_disabled_tool_422_named_via_str():
    stack = build_client()
    seed = _put_disabled(stack, ["commit_order"])
    assert seed.status_code == 200, seed.text
    rejected = stack.client.put(
        "/settings",
        json={"disabled_tools": ["nope", 7, ["commit_order"]]},
        headers=AUTH_A,
    )
    assert rejected.status_code == 422, rejected.text
    assert (
        rejected.json()["detail"]
        == "Unknown disabled_tools: nope, 7, ['commit_order']"
    )
    assert _get_settings(stack)["disabled_tools"] == ["commit_order"]


def test_put_absent_disabled_tools_keeps_stored_normalized():
    stack = build_client()
    # Legacy stored junk (reversed/duplicated/unknown/non-string) reaches
    # the merge fallback raw: the absent-field branch must normalize it
    # into the stored value, not merely echo a normalized GET view.
    stack.settings_store.save(
        "user-a",
        AccountSettings(
            disabled_tools=[
                "shipping_quotes",
                "store_applicable_coupons",
                "commit_order",
                "aggregator_coupons",
                "commit_order",
                "bogus_tool",
                7,
                ["shipping_quotes"],
            ]
        ),
    )
    put = stack.client.put(
        "/settings", json={"postal_code": "20040-020"}, headers=AUTH_A
    )
    assert put.status_code == 200, put.text
    expected = [
        "commit_order",
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
    ]
    assert put.json()["disabled_tools"] == expected
    assert put.json()["postal_code"] == "20040-020"
    assert stack.settings_store.get("user-a").disabled_tools == expected


def test_put_explicit_empty_disabled_tools_clears():
    stack = build_client()
    assert _put_disabled(stack, ["commit_order", "shipping_quotes"]).status_code == 200
    cleared = _put_disabled(stack, [])
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["disabled_tools"] == []
    assert _get_settings(stack)["disabled_tools"] == []


def test_get_settings_legacy_unknown_stored_ids_ignored_on_read():
    stack = build_client()
    stack.settings_store.save(
        "user-a",
        AccountSettings(
            disabled_tools=["retired_tool", "commit_order", "commit_order"]
        ),
    )
    assert _get_settings(stack)["disabled_tools"] == ["commit_order"]


def test_settings_snapshot_copies_disabled_tools_list():
    stack = build_client()
    seed = [
        "shipping_quotes",
        "commit_order",
        "shipping_quotes",
        "bogus_tool",
        7,
        ["commit_order"],
        "aggregator_coupons",
    ]
    stack.settings_store.save("user-a", AccountSettings(disabled_tools=seed))
    snapshot = _settings_snapshot(stack.settings_store, "user-a")
    assert snapshot.disabled_tools == [
        "commit_order",
        "aggregator_coupons",
        "shipping_quotes",
    ]
    snapshot.disabled_tools.append("get_checkout_context")
    assert stack.settings_store.get("user-a").disabled_tools == seed


def test_settings_payload_normalizes_and_copies_disabled_tools():
    seed = ["shipping_quotes", "commit_order", "commit_order", "bogus_tool", 7, ["x"]]
    settings = AccountSettings(disabled_tools=seed)
    payload = _settings_payload(settings)
    assert payload["disabled_tools"] == ["commit_order", "shipping_quotes"]
    payload["disabled_tools"].append("aggregator_coupons")
    assert settings.disabled_tools == seed


# --- Dynamo store roundtrip (B.7.2) ---


class _RecordingTable:
    """By-reference Table fake: written items are recorded as handed over."""

    def __init__(self) -> None:
        self.put_calls: list[dict] = []
        self._items: dict[str, dict] = {}

    def seed(self, item: dict) -> None:
        self._items[item["user_id"]] = item

    def get_item(self, **kwargs: Any) -> dict:
        item = self._items.get(kwargs["Key"]["user_id"])
        return {"Item": item} if item is not None else {}

    def put_item(self, **kwargs: Any) -> dict:
        self.put_calls.append(kwargs)
        self._items[kwargs["Item"]["user_id"]] = kwargs["Item"]
        return {}


def test_dynamo_roundtrip_disabled_tools_as_copy():
    table = _RecordingTable()
    store = DynamoSettingsStore(table)
    settings = AccountSettings(disabled_tools=["commit_order", "shipping_quotes"])
    store.save("user-a", settings)
    written = table.put_calls[-1]["Item"]["disabled_tools"]
    assert written == ["commit_order", "shipping_quotes"]
    assert written is not settings.disabled_tools
    settings.disabled_tools.append("aggregator_coupons")
    loaded = store.get("user-a")
    assert loaded.disabled_tools == ["commit_order", "shipping_quotes"]
    loaded.disabled_tools.append("aggregator_coupons")
    assert store.get("user-a").disabled_tools == ["commit_order", "shipping_quotes"]


def test_dynamo_absent_disabled_tools_field_reads_empty():
    table = _RecordingTable()
    table.seed({"user_id": "user-a", "postal_code": "01310-000"})
    loaded = DynamoSettingsStore(table).get("user-a")
    assert loaded.disabled_tools == []


def test_settings_from_item_disabled_tools_variants():
    assert _settings_from_item({}).disabled_tools == []
    assert (
        _settings_from_item({"disabled_tools": ["commit_order"]}).disabled_tools
        == ["commit_order"]
    )
    assert _settings_from_item({"disabled_tools": "commit_order"}).disabled_tools == []
    assert _settings_from_item({"disabled_tools": None}).disabled_tools == []
    assert (
        _settings_from_item(
            {"disabled_tools": ["commit_order", 7, None, "shipping_quotes"]}
        ).disabled_tools
        == ["commit_order", "shipping_quotes"]
    )


# --- GET /tools (B.7.4) ---


def test_tools_exact_catalog_vs_tool_prices():
    stack = build_client()
    response = stack.client.get("/tools", headers=AUTH_A)
    assert response.status_code == 200, response.text
    tools = response.json()
    assert tools == EXPECTED_TOOLS
    assert [tool["id"] for tool in tools] == FREE_IDS + list(TOOL_PRICES_USDC)
    assert [tool["id"] for tool in tools[4:]] == PAID_IDS
    for tool in tools[4:]:
        assert tool["price_usdc"] == float(TOOL_PRICES_USDC[tool["id"]])
        assert isinstance(tool["price_usdc"], float)
    for tool in tools[:4]:
        assert tool["price_usdc"] is None


def test_tools_enabled_flags_track_disabled_tools():
    stack = build_client()
    put = _put_disabled(stack, ["shipping_quotes", "product_catalog"])
    assert put.status_code == 200, put.text
    response = stack.client.get("/tools", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert [tool["enabled"] for tool in response.json()] == [
        True,
        True,
        True,
        False,
        True,
        True,
        False,
    ]


def test_tools_unauthenticated_401_before_store_read():
    stack = build_client()
    stack.settings_store.get_calls.clear()
    response = stack.client.get("/tools")
    assert response.status_code == 401
    assert stack.settings_store.get_calls == []
    bad = stack.client.get("/tools", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401
    assert stack.settings_store.get_calls == []
    nosub = stack.client.get(
        "/tools", headers={"Authorization": "Bearer token-nosub"}
    )
    assert nosub.status_code == 401
    assert stack.settings_store.get_calls == []


# --- build_agent disabled filter (B.7.5) ---


def _captured_tools(monkeypatch, paid_tools, disabled_tools="__omit__", profile="all"):
    import strands

    constructed = []

    class _CapturingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    kwargs: dict[str, Any] = {
        "ledger": object(),
        "model": object(),
        "profile": profile,
        "paid_tools": paid_tools,
    }
    if disabled_tools != "__omit__":
        kwargs["disabled_tools"] = disabled_tools
    build_agent(**kwargs)
    assert len(constructed) == 1
    return constructed[0]["tools"]


def _real_inventory():
    stack = make_stack()
    paid = stack.tools
    return [paid.shipping_quotes, paid.aggregator_coupons, paid.store_applicable_coupons]


def test_agent_default_offering_identical(monkeypatch):
    tools = _captured_tools(monkeypatch, _real_inventory())
    assert _names(tools) == [*FREE_TRIO, "product_catalog", *PAID_IDS]


@pytest.mark.parametrize("disabled_id", FREE_IDS + PAID_IDS)
def test_agent_single_disabled_tool_exact_offering(monkeypatch, disabled_id):
    tools = _captured_tools(
        monkeypatch, _real_inventory(), disabled_tools=[disabled_id]
    )
    assert _names(tools) == [
        name for name in FREE_IDS + PAID_IDS if name != disabled_id
    ]


def _fake_paid(*names):
    def _make(name):
        def _tool():
            return {}

        _tool.__name__ = name
        return _tool

    return [_make(name) for name in names]


def test_agent_disabled_paid_missing_from_inventory_does_not_raise(monkeypatch):
    inventory = _fake_paid("aggregator_coupons", "store_applicable_coupons")
    tools = _captured_tools(
        monkeypatch, inventory, disabled_tools=["shipping_quotes"]
    )
    assert _names(tools) == [
        *FREE_TRIO,
        "aggregator_coupons",
        "store_applicable_coupons",
    ]
    # ...while the same missing tool still raises when enabled (default).
    with pytest.raises(ValueError, match="shipping_quotes"):
        _captured_tools(monkeypatch, inventory)


def test_agent_unknown_and_nonstring_disabled_ignored(monkeypatch):
    for disabled in (
        ["bogus_tool", 7, None, ["commit_order"], {"id": "commit_order"}],
        [],
    ):
        tools = _captured_tools(
            monkeypatch, _real_inventory(), disabled_tools=disabled
        )
        assert _names(tools) == [*FREE_TRIO, "product_catalog", *PAID_IDS]


# --- Runner / worker plumbing (B.7.5) ---


class _FakeAgent:
    def __call__(self, message, invocation_state=None):
        return "ok"


def _turn_request(disabled_tools):
    return TurnRequest(
        message="hi",
        task_id="task-1",
        session_id="session-1",
        user_id="user-a",
        invocation_state={},
        ledger=object(),
        agent_state={},
        settings_snapshot=AccountSettings(disabled_tools=list(disabled_tools)),
    )


def _run_with_capturing_factory(request):
    captured: dict[str, Any] = {}

    def factory(**kwargs):
        captured.update(kwargs)
        return _FakeAgent()

    runner = StrandsTurnRunner(agent_factory=factory)
    outcome = runner.run(request)
    assert outcome.text == "ok"
    return captured


def test_turn_runner_passes_disabled_tools_when_nonempty():
    request = _turn_request(["commit_order"])
    captured = _run_with_capturing_factory(request)
    assert captured["disabled_tools"] == ["commit_order"]
    captured["disabled_tools"].append("shipping_quotes")
    assert request.settings_snapshot.disabled_tools == ["commit_order"]


def test_turn_runner_omits_disabled_tools_when_empty():
    captured = _run_with_capturing_factory(_turn_request([]))
    assert "disabled_tools" not in captured


def test_worker_settings_from_record_carries_disabled_tools():
    settings = _settings_from_record(
        {
            "settings_snapshot": {
                "per_turn_spending_usdc": 0.05,
                "disabled_tools": ["commit_order", 7, None, "shipping_quotes"],
            }
        },
        0.05,
    )
    assert settings.disabled_tools == ["commit_order", "shipping_quotes"]


def test_worker_settings_from_record_absent_or_nonlist_empty():
    assert _settings_from_record({"settings_snapshot": {}}, 0.05).disabled_tools == []
    assert (
        _settings_from_record(
            {"settings_snapshot": {"disabled_tools": "commit_order"}}, 0.05
        ).disabled_tools
        == []
    )
    assert _settings_from_record({}, 0.05).disabled_tools == []


def test_chat_task_record_carries_disabled_tools():
    from test_chat_tasks import build_stack

    stack = build_stack()
    stack.settings_store.save(
        "user-a",
        AccountSettings(disabled_tools=["shipping_quotes", "commit_order"]),
    )
    session = stack.session_store.create("user-a")
    response = stack.client.post(
        "/chat/tasks",
        json={"session_id": session.session_id, "message": "hi"},
        headers=AUTH_A,
    )
    assert response.status_code == 202, response.text
    record = stack.inner_task_store.get(response.json()["task_id"])
    assert record["settings_snapshot"]["disabled_tools"] == [
        "commit_order",
        "shipping_quotes",
    ]
