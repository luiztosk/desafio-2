"""Settings-load tests (Plan 62 §6, issue #73): ``GET /settings`` + store parity.

Repro-first supplement for the proposed ACC-087+ acceptance: own-user
GET returns stored values, unset accounts read the D5 defaults, auth
failures never touch the store, accounts never see each other's
settings, and a stored zero cap round-trips as zero. The DynamoDB
settings store is pinned against a dict-backed fake table mirroring
the ``FakeDynamoTable`` style of ``test_ledger_composition.py``.
Offline only: fake ``verify_fn``, spy runner, no network or boto3.
"""

import copy
import threading
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from buyer_api.main import _resolve_settings_store, _user_settings_table, create_app
from buyer_api.stores import (
    AccountSettings,
    DynamoSettingsStore,
    InMemorySettingsStore,
    _cap_from_item,
    _profile_from_item,
    _settings_from_item,
)
from buyer_api.turn_runner import TurnOutcome

TOKENS = {
    "token-a": {"sub": "user-a", "token_use": "id"},
    "token-b": {"sub": "user-b", "token_use": "id"},
    "token-access": {"sub": "user-a", "token_use": "access"},
    "token-nosub": {"email": "a@example.com", "token_use": "id"},
}
AUTH_A = {"Authorization": "Bearer token-a"}
AUTH_B = {"Authorization": "Bearer token-b"}
AUTH_ACCESS = {"Authorization": "Bearer token-access"}

DEFAULTS = {
    "postal_code": None,
    "shipping_method": None,
    "customer_profile": {},
    "per_turn_spending_usdc": 0.05,
    "disabled_tools": [],
}


def fake_verify(token: str) -> dict[str, Any]:
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class SpyRunner:
    """Runner double that only satisfies the factory (settings routes)."""

    def run(self, request: Any) -> TurnOutcome:
        return TurnOutcome(text="ok")


class SpySettingsStore(InMemorySettingsStore):
    """Real in-memory store recording every read/write (no-read probe)."""

    def __init__(self) -> None:
        super().__init__()
        self.get_calls: list[str] = []
        self.save_calls: list[str] = []

    def get(self, sub: str) -> AccountSettings | None:
        self.get_calls.append(sub)
        return super().get(sub)

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings:
        self.save_calls.append(sub)
        return super().save(sub, settings)


class FakeSettingsTable:
    """Dict-backed ``user-settings`` Table fake recording every call.

    Keyed by ``user_id``; ``get_item`` asserts the pinned key shape and
    returns a deep copy (or ``{}`` when absent); ``put_item`` stores a
    deep copy of the full-replace item.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        self.get_calls: list[dict] = []
        self.put_calls: list[dict] = []

    def seed(self, item: dict) -> None:
        with self._lock:
            self._items[item["user_id"]] = copy.deepcopy(item)

    def get_item(self, **kwargs: Any) -> dict:
        with self._lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert set(kwargs["Key"]) == {"user_id"}, kwargs
            item = self._items.get(kwargs["Key"]["user_id"])
            if item is None:
                return {}
            return {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs: Any) -> dict:
        with self._lock:
            self.put_calls.append(copy.deepcopy(kwargs))
            item = kwargs["Item"]
            self._items[item["user_id"]] = copy.deepcopy(item)
            return {}


_UNSET = object()


def build_client(settings_store: Any = _UNSET, **kwargs: Any) -> SimpleNamespace:
    # ``_UNSET`` (not None) selects the default spy: passing None must
    # reach create_app untouched so precedence branch 2 is exercised.
    settings_store = SpySettingsStore() if settings_store is _UNSET else settings_store
    app = create_app(
        verify_fn=fake_verify,
        settings_store=settings_store,
        turn_runner=SpyRunner(),
        **kwargs,
    )
    return SimpleNamespace(
        app=app,
        client=TestClient(app),
        settings_store=settings_store,
    )


STORED = AccountSettings(
    postal_code="01310-000",
    shipping_method="express",
    customer_profile={"first_purchase": ["libre_store", "mara_stores"]},
    per_turn_spending_usdc=0.03,
)
STORED_PAYLOAD = {
    "postal_code": "01310-000",
    "shipping_method": "express",
    "customer_profile": {"first_purchase": ["libre_store", "mara_stores"]},
    "per_turn_spending_usdc": 0.03,
    "disabled_tools": [],
}


# --- GET /settings (Plan 62 §1.4 regression: authenticated GET was 405) ---


def test_get_settings_returns_own_stored_values():
    stack = build_client()
    stack.settings_store.save("user-a", STORED)
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == STORED_PAYLOAD
    assert stack.settings_store.get_calls == ["user-a"]


def test_get_settings_unset_account_returns_defaults():
    stack = build_client()
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == DEFAULTS


def test_get_settings_no_token_401_and_no_store_read():
    stack = build_client()
    stack.settings_store.save("user-a", STORED)
    stack.settings_store.get_calls.clear()
    response = stack.client.get("/settings")
    assert response.status_code == 401
    assert stack.settings_store.get_calls == []


def test_get_settings_non_id_token_use_401_and_no_store_read():
    stack = build_client()
    stack.settings_store.save("user-a", STORED)
    stack.settings_store.get_calls.clear()
    response = stack.client.get("/settings", headers=AUTH_ACCESS)
    assert response.status_code == 401
    assert stack.settings_store.get_calls == []


def test_get_settings_cross_account_never_returns_other_settings():
    stack = build_client()
    stack.settings_store.save("user-a", STORED)
    response = stack.client.get("/settings", headers=AUTH_B)
    assert response.status_code == 200, response.text
    assert response.json() == DEFAULTS
    # A's settings are untouched and still only visible to A.
    response_a = stack.client.get("/settings", headers=AUTH_A)
    assert response_a.json() == STORED_PAYLOAD


def test_get_settings_zero_cap_round_trips_as_zero():
    stack = build_client()
    put = stack.client.put(
        "/settings", json={"per_turn_spending_usdc": 0.0}, headers=AUTH_A
    )
    assert put.status_code == 200, put.text
    assert put.json()["per_turn_spending_usdc"] == 0.0
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {**DEFAULTS, "per_turn_spending_usdc": 0.0}


def test_put_then_get_consistency():
    stack = build_client()
    put = stack.client.put(
        "/settings",
        json={
            "postal_code": "20040-020",
            "shipping_method": "pickup",
            "customer_profile": {"first_purchase": ["china_store"]},
            "per_turn_spending_usdc": 0.11,
        },
        headers=AUTH_A,
    )
    assert put.status_code == 200, put.text
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == put.json()


def test_get_after_put_partial_merge_preserves_unseen_fields():
    stack = build_client()
    first = stack.client.put(
        "/settings", json={"postal_code": "01310-000"}, headers=AUTH_A
    )
    assert first.status_code == 200, first.text
    second = stack.client.put(
        "/settings",
        json={"per_turn_spending_usdc": 0.03},
        headers=AUTH_A,
    )
    assert second.status_code == 200, second.text
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "postal_code": "01310-000",
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.03,
        "disabled_tools": [],
    }


def test_get_settings_missing_sub_401_and_no_store_read():
    stack = build_client()
    response = stack.client.get(
        "/settings", headers={"Authorization": "Bearer token-nosub"}
    )
    assert response.status_code == 401
    assert stack.settings_store.get_calls == []


# --- DynamoSettingsStore parity vs InMemorySettingsStore (Plan 62 §6.2) ---


def _dynamo_store() -> Any:
    from buyer_api.stores import DynamoSettingsStore

    table = FakeSettingsTable()
    return DynamoSettingsStore(table), table


def test_dynamo_store_missing_item_returns_none_with_consistent_read():
    store, table = _dynamo_store()
    assert store.get("user-nobody") is None
    assert table.get_calls == [
        {"Key": {"user_id": "user-nobody"}, "ConsistentRead": True}
    ]


def test_dynamo_store_round_trip_incl_explicit_nulls_and_zero_cap():
    store, table = _dynamo_store()
    settings = AccountSettings(
        postal_code=None,
        shipping_method=None,
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=0.0,
    )
    saved = store.save("user-a", settings)
    assert saved == settings
    item = table.put_calls[-1]["Item"]
    assert item["user_id"] == "user-a"
    assert item["postal_code"] is None
    assert item["shipping_method"] is None
    # The cap crosses the wire as Decimal(str(float)), never float/int.
    assert isinstance(item["per_turn_spending_usdc"], Decimal)
    assert item["per_turn_spending_usdc"] == Decimal("0.0")
    loaded = store.get("user-a")
    assert loaded == settings
    assert loaded.per_turn_spending_usdc == 0.0
    assert isinstance(loaded.per_turn_spending_usdc, float)


def test_dynamo_store_profile_numbers_become_decimal_bool_preserved():
    store, table = _dynamo_store()
    settings = AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={
            "first_purchase": ["mara_stores"],
            "score": 1.5,
            "count": 3,
            "premium": True,
            "nested": {"ratio": 0.25, "flag": False},
        },
        per_turn_spending_usdc=0.07,
    )
    store.save("user-a", settings)
    profile = table.put_calls[-1]["Item"]["customer_profile"]
    assert profile["score"] == Decimal("1.5")
    assert isinstance(profile["score"], Decimal)
    assert profile["count"] == Decimal(3)
    assert profile["premium"] is True
    assert profile["nested"]["ratio"] == Decimal("0.25")
    assert profile["nested"]["flag"] is False
    loaded = store.get("user-a")
    assert loaded.customer_profile["score"] == 1.5
    assert loaded.customer_profile["count"] == 3
    assert loaded.customer_profile["premium"] is True
    assert loaded.customer_profile["nested"] == {"ratio": 0.25, "flag": False}
    assert loaded.per_turn_spending_usdc == 0.07


def test_dynamo_store_overwrite_replaces_item():
    store, table = _dynamo_store()
    store.save("user-a", STORED)
    replacement = AccountSettings(postal_code="99999-000")
    store.save("user-a", replacement)
    assert store.get("user-a") == replacement
    assert len(table.put_calls) == 2
    assert table.put_calls[-1]["Item"]["postal_code"] == "99999-000"


def test_dynamo_store_partial_item_reads_defaults_for_absent_fields():
    store, table = _dynamo_store()
    table.seed({"user_id": "user-a", "postal_code": "01310-000"})
    loaded = store.get("user-a")
    assert loaded == AccountSettings(postal_code="01310-000")


def test_dynamo_store_partial_item_explicit_nulls_preserved():
    store, table = _dynamo_store()
    table.seed(
        {
            "user_id": "user-a",
            "postal_code": None,
            "shipping_method": None,
            "customer_profile": {"first_purchase": ["china_store"]},
            "per_turn_spending_usdc": Decimal("0.0"),
        }
    )
    loaded = store.get("user-a")
    assert loaded.postal_code is None
    assert loaded.shipping_method is None
    assert loaded.customer_profile == {"first_purchase": ["china_store"]}
    assert loaded.per_turn_spending_usdc == 0.0


def test_dynamo_store_isolated_by_user_id():
    store, _table = _dynamo_store()
    store.save("user-a", STORED)
    assert store.get("user-b") is None
    assert store.get("user-a") == STORED


def test_dynamo_store_deep_copies_profile_both_directions():
    store, _table = _dynamo_store()
    settings = AccountSettings(
        customer_profile={"first_purchase": ["libre_store"], "nested": {"n": 1}}
    )
    store.save("user-a", settings)
    settings.customer_profile["first_purchase"].append("china_store")
    settings.customer_profile["nested"]["n"] = 99
    loaded = store.get("user-a")
    assert loaded.customer_profile == {
        "first_purchase": ["libre_store"],
        "nested": {"n": 1},
    }
    loaded.customer_profile["first_purchase"].append("mara_stores")
    again = store.get("user-a")
    assert again.customer_profile["first_purchase"] == ["libre_store"]


def test_store_parity_memory_vs_dynamo_fake():
    scenarios = [
        AccountSettings(),
        AccountSettings(
            postal_code=None,
            shipping_method=None,
            customer_profile={},
            per_turn_spending_usdc=0.0,
        ),
        STORED,
        AccountSettings(
            postal_code="20040-020",
            shipping_method="pickup",
            customer_profile={"score": 2.5, "premium": False},
            per_turn_spending_usdc=1.25,
        ),
    ]
    dynamo_store, _table = _dynamo_store()
    memory_store = InMemorySettingsStore()
    for index, scenario in enumerate(scenarios):
        sub = f"user-{index}"
        dynamo_store.save(sub, scenario)
        memory_store.save(sub, scenario)
        assert dynamo_store.get(sub) == memory_store.get(sub) == scenario
    assert dynamo_store.get("user-absent") is None
    assert memory_store.get("user-absent") is None


# --- Composition precedence (Plan 62 §6.3) ---


def test_composition_injected_settings_table_wires_dynamo_store():
    table = FakeSettingsTable()
    stack = build_client(settings_store=None, settings_table=table)
    put = stack.client.put(
        "/settings",
        json={"postal_code": "01310-000", "per_turn_spending_usdc": 0.04},
        headers=AUTH_A,
    )
    assert put.status_code == 200, put.text
    assert table.put_calls[-1]["Item"]["user_id"] == "user-a"
    assert table.put_calls[-1]["Item"]["per_turn_spending_usdc"] == Decimal("0.04")
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["postal_code"] == "01310-000"
    assert response.json()["per_turn_spending_usdc"] == 0.04


def test_composition_injected_store_wins_over_settings_table():
    table = FakeSettingsTable()
    spy = SpySettingsStore()
    stack = build_client(settings_store=spy, settings_table=table)
    spy.save("user-a", STORED)
    response = stack.client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == STORED_PAYLOAD
    assert table.get_calls == []


def test_composition_injected_ledger_keeps_settings_in_memory(monkeypatch):
    # Branch 3: an injected ledger (test precedent) never builds a
    # DynamoDB settings table, even under LEDGER_BACKEND=dynamo.
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    from shared_python.in_memory_ledger import InMemoryLedger

    app = create_app(
        verify_fn=fake_verify,
        ledger=InMemoryLedger(),
        turn_runner=SpyRunner(),
    )
    client = TestClient(app)
    put = client.put("/settings", json={"per_turn_spending_usdc": 0.06}, headers=AUTH_A)
    assert put.status_code == 200, put.text
    response = client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["per_turn_spending_usdc"] == 0.06


def test_composition_dynamo_env_wires_own_user_settings_table(
    monkeypatch: pytest.MonkeyPatch,
):
    # Branch 5: LEDGER_BACKEND=dynamo resolves the ledger Table and the
    # settings store's OWN user-settings Table via the lazy factory;
    # the ledger client object is never reused for settings.
    import boto3

    class FakeResource:
        def __init__(self) -> None:
            self.table_names: list[str] = []
            self.settings_table = FakeSettingsTable()

        def Table(self, name: str) -> Any:
            self.table_names.append(name)
            if name == "custom-settings":
                return self.settings_table
            # Ledger table: never exercised (no /chat in this test);
            # DynamoLedger only wraps it at composition time.
            return SimpleNamespace(name=name)

    resource = FakeResource()
    monkeypatch.setattr(boto3, "resource", lambda *args, **kwargs: resource)
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    monkeypatch.setenv("DYNAMODB_USER_SETTINGS_TABLE", "custom-settings")
    app = create_app(verify_fn=fake_verify, turn_runner=SpyRunner())
    assert resource.table_names == ["task-ledger", "custom-settings"]
    client = TestClient(app)
    put = client.put("/settings", json={"per_turn_spending_usdc": 0.02}, headers=AUTH_A)
    assert put.status_code == 200, put.text
    assert resource.settings_table.put_calls[-1]["Item"]["user_id"] == "user-a"
    response = client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["per_turn_spending_usdc"] == 0.02


# --- Mutation-hardening pins: exact branches of the new helpers ---
#
# Each case pins one observable difference: env-name/default resolution
# and factory arguments, resolver precedence order, field-by-field item
# mapping (incl. shipping_method and absent-vs-null), the exact written
# Dynamo item shape, and deepcopy isolation of the saved profile.


class _RecordingTable:
    """By-reference Table fake (no copies): records objects as handed over."""

    def __init__(self, response: Any = None) -> None:
        self.response = {} if response is None else response
        self.get_calls: list[dict] = []
        self.put_calls: list[dict] = []

    def get_item(self, **kwargs: Any) -> Any:
        self.get_calls.append(kwargs)
        return self.response

    def put_item(self, **kwargs: Any) -> dict:
        self.put_calls.append(kwargs)
        return {}


def _capture_factory(monkeypatch: pytest.MonkeyPatch) -> tuple[list, object]:
    calls: list[tuple] = []
    sentinel = object()

    def fake_factory(env: Any, dynamo_client: Any, table_name: Any) -> object:
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    return calls, sentinel


@pytest.mark.parametrize(
    "env,expected_name",
    [
        ({"DYNAMODB_USER_SETTINGS_TABLE": "custom-settings"}, "custom-settings"),
        ({"DYNAMODB_USER_SETTINGS_TABLE": ""}, "user-settings"),
        ({}, "user-settings"),
    ],
)
def test_user_settings_table_env_name_branches(monkeypatch, env, expected_name):
    calls, sentinel = _capture_factory(monkeypatch)
    assert _user_settings_table(env) is sentinel
    # Exact factory seam: same env object, ledger client never reused
    # (None), and the resolved table name (custom / empty / missing env).
    assert calls == [(env, None, expected_name)]


def test_resolver_injected_store_wins_and_short_circuits(monkeypatch):
    calls, _sentinel = _capture_factory(monkeypatch)
    spy = SpySettingsStore()
    table = FakeSettingsTable()
    resolved = _resolve_settings_store(
        spy,
        ledger=object(),
        settings_table=table,
        environ={"LEDGER_BACKEND": "bogus"},
    )
    assert resolved is spy
    assert calls == []
    assert table.get_calls == [] and table.put_calls == []


def test_resolver_injected_table_wins_over_ledger_and_dynamo_env(monkeypatch):
    calls, _sentinel = _capture_factory(monkeypatch)
    table = FakeSettingsTable()
    resolved = _resolve_settings_store(
        None,
        ledger=object(),
        settings_table=table,
        environ={"LEDGER_BACKEND": "dynamo"},
    )
    assert isinstance(resolved, DynamoSettingsStore)
    assert resolved._table is table
    assert calls == []


def test_resolver_injected_ledger_keeps_memory_under_dynamo_env(monkeypatch):
    calls, _sentinel = _capture_factory(monkeypatch)
    resolved = _resolve_settings_store(
        None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}
    )
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


@pytest.mark.parametrize(
    "environ",
    [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}],
)
def test_resolver_memory_backends_stay_in_memory(monkeypatch, environ):
    calls, _sentinel = _capture_factory(monkeypatch)
    resolved = _resolve_settings_store(None, environ=environ)
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


@pytest.mark.parametrize(
    "settings_env,expected_name",
    [
        ({"DYNAMODB_USER_SETTINGS_TABLE": "custom-settings"}, "custom-settings"),
        ({"DYNAMODB_USER_SETTINGS_TABLE": ""}, "user-settings"),
        ({}, "user-settings"),
    ],
)
def test_resolver_dynamo_branch_builds_own_table(
    monkeypatch, settings_env, expected_name
):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    calls, sentinel = _capture_factory(monkeypatch)
    environ = {"LEDGER_BACKEND": "dynamo", **settings_env}
    resolved = _resolve_settings_store(None, environ=environ)
    assert isinstance(resolved, DynamoSettingsStore)
    assert resolved._table is sentinel
    assert calls == [(environ, None, expected_name)]


def test_resolver_environ_argument_wins_over_process_env(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    calls, _sentinel = _capture_factory(monkeypatch)
    resolved = _resolve_settings_store(None, environ={"LEDGER_BACKEND": "memory"})
    assert isinstance(resolved, InMemorySettingsStore)
    assert calls == []


def test_resolver_unknown_backend_raises_pinned_value_error():
    with pytest.raises(ValueError, match="unknown LEDGER_BACKEND 'bogus'"):
        _resolve_settings_store(None, environ={"LEDGER_BACKEND": "bogus"})


_FULL_ITEM = {
    "user_id": "user-a",
    "postal_code": "01310-000",
    "shipping_method": "express",
    "customer_profile": {
        "score": Decimal("1.5"),
        "count": Decimal(3),
        "premium": True,
        "tags": ["libre_store"],
        "nested": {"ratio": Decimal("0.25"), "flag": False},
    },
    "per_turn_spending_usdc": Decimal("0.07"),
}
_FULL_SETTINGS = AccountSettings(
    postal_code="01310-000",
    shipping_method="express",
    customer_profile={
        "score": 1.5,
        "count": 3.0,
        "premium": True,
        "tags": ["libre_store"],
        "nested": {"ratio": 0.25, "flag": False},
    },
    per_turn_spending_usdc=0.07,
)


@pytest.mark.parametrize(
    "item,expected",
    [
        (_FULL_ITEM, _FULL_SETTINGS),
        ({"user_id": "user-a"}, AccountSettings()),
        (
            {
                "postal_code": None,
                "shipping_method": None,
                "customer_profile": None,
                "per_turn_spending_usdc": Decimal("0.0"),
            },
            AccountSettings(per_turn_spending_usdc=0.0),
        ),
        (
            {
                "postal_code": "20040-020",
                "customer_profile": {"first_purchase": ["china_store"]},
            },
            AccountSettings(
                postal_code="20040-020",
                customer_profile={"first_purchase": ["china_store"]},
            ),
        ),
    ],
)
def test_settings_from_item_field_by_field(item, expected):
    loaded = _settings_from_item(item)
    assert loaded == expected
    assert loaded.postal_code == expected.postal_code
    assert loaded.shipping_method == expected.shipping_method
    assert loaded.customer_profile == expected.customer_profile
    assert loaded.per_turn_spending_usdc == expected.per_turn_spending_usdc
    assert isinstance(loaded.per_turn_spending_usdc, float)


def test_settings_from_item_full_item_types():
    loaded = _settings_from_item(_FULL_ITEM)
    assert loaded.shipping_method == "express"
    assert isinstance(loaded.customer_profile["score"], float)
    assert isinstance(loaded.customer_profile["count"], float)
    assert loaded.customer_profile["premium"] is True
    assert loaded.customer_profile["nested"] == {"ratio": 0.25, "flag": False}


@pytest.mark.parametrize("profile", [None, "text", 42, 1.5, True, ["x"]])
def test_profile_from_item_non_dict_or_absent_is_empty(profile):
    assert _profile_from_item({"customer_profile": profile}) == {}
    assert _profile_from_item({}) == {}


def test_profile_from_item_non_dict_conversion_falls_back_empty(monkeypatch):
    # A converted value that is not a dict must read back as {} (the
    # isinstance guard on the converted profile), never leak through.
    monkeypatch.setattr(
        "buyer_api.stores._from_dynamo_numbers", lambda value: ["not-a-dict"]
    )
    assert _profile_from_item({"customer_profile": {"a": 1}}) == {}


@pytest.mark.parametrize(
    "item,expected",
    [
        ({}, 0.05),
        ({"per_turn_spending_usdc": Decimal("0.0")}, 0.0),
        ({"per_turn_spending_usdc": Decimal("1.25")}, 1.25),
        ({"per_turn_spending_usdc": 2}, 2.0),
        ({"per_turn_spending_usdc": 0.07}, 0.07),
    ],
)
def test_cap_from_item_absent_default_and_present_values(item, expected):
    loaded = _cap_from_item(item)
    assert loaded == expected
    assert isinstance(loaded, float)


@pytest.mark.parametrize("response", [None, [], "raw", 7, {"Item": None}, {"Other": 1}])
def test_dynamo_get_non_item_responses_return_none(response):
    table = _RecordingTable(response=response)
    assert DynamoSettingsStore(table).get("user-a") is None
    assert table.get_calls == [{"Key": {"user_id": "user-a"}, "ConsistentRead": True}]


def test_dynamo_get_full_item_field_by_field():
    table = _RecordingTable(response={"Item": dict(_FULL_ITEM)})
    loaded = DynamoSettingsStore(table).get("user-a")
    assert loaded == _FULL_SETTINGS
    assert loaded.shipping_method == "express"
    assert table.get_calls == [{"Key": {"user_id": "user-a"}, "ConsistentRead": True}]


def test_dynamo_save_exact_item_shape():
    table = _RecordingTable()
    settings = AccountSettings(
        postal_code="01310-000",
        shipping_method="express",
        customer_profile={
            "score": 1.5,
            "count": 3,
            "premium": True,
            "nested": {"ratio": 0.25},
            "tags": ["libre_store"],
        },
        per_turn_spending_usdc=0.07,
    )
    assert DynamoSettingsStore(table).save("user-a", settings) is settings
    assert table.put_calls == [
        {
            "Item": {
                "user_id": "user-a",
                "postal_code": "01310-000",
                "shipping_method": "express",
                "customer_profile": {
                    "score": Decimal("1.5"),
                    "count": Decimal(3),
                    "premium": True,
                    "nested": {"ratio": Decimal("0.25")},
                    "tags": ["libre_store"],
                },
                "per_turn_spending_usdc": Decimal("0.07"),
                "disabled_tools": [],
            }
        }
    ]
    written = table.put_calls[0]["Item"]
    assert isinstance(written["per_turn_spending_usdc"], Decimal)
    assert isinstance(written["customer_profile"]["score"], Decimal)
    assert written["customer_profile"]["premium"] is True


def test_dynamo_save_null_fields_present_with_default_cap():
    table = _RecordingTable()
    DynamoSettingsStore(table).save("user-a", AccountSettings())
    assert table.put_calls == [
        {
            "Item": {
                "user_id": "user-a",
                "postal_code": None,
                "shipping_method": None,
                "customer_profile": {},
                "per_turn_spending_usdc": Decimal("0.05"),
                "disabled_tools": [],
            }
        }
    ]


@pytest.mark.parametrize(
    "cap,expected",
    [
        (0.0, Decimal("0.0")),
        (0.07, Decimal("0.07")),
        (1.25, Decimal("1.25")),
        (2, Decimal("2.0")),
    ],
)
def test_dynamo_save_cap_is_decimal_str_of_float(cap, expected):
    table = _RecordingTable()
    DynamoSettingsStore(table).save(
        "user-a", AccountSettings(per_turn_spending_usdc=cap)
    )
    written = table.put_calls[0]["Item"]["per_turn_spending_usdc"]
    assert isinstance(written, Decimal)
    assert written == expected
    assert str(written) == str(expected)


def test_dynamo_save_deep_copies_profile_including_mutable_leaves():
    # A set leaf passes through the number conversion by reference, so
    # only the store's deepcopy isolates the written item from later
    # mutation of the caller's profile structures.
    table = _RecordingTable()
    profile: dict[str, Any] = {
        "labels": {"libre_store"},
        "nested": {"n": 1},
        "tags": ["mara_stores"],
    }
    DynamoSettingsStore(table).save("user-a", AccountSettings(customer_profile=profile))
    profile["labels"].add("china_store")
    profile["nested"]["n"] = 99
    profile["tags"].append("china_store")
    written = table.put_calls[0]["Item"]["customer_profile"]
    assert written["labels"] == {"libre_store"}
    assert written["labels"] is not profile["labels"]
    assert written["nested"] == {"n": 1}
    assert written["tags"] == ["mara_stores"]


def test_create_app_settings_table_beats_injected_ledger(monkeypatch):
    # Factory plumbing (branch 2 over branch 3): with an injected
    # ledger and a dynamo backend env, PUT/GET still go through the
    # injected settings Table object, never an in-memory fallback.
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    from shared_python.in_memory_ledger import InMemoryLedger

    table = FakeSettingsTable()
    app = create_app(
        verify_fn=fake_verify,
        settings_table=table,
        ledger=InMemoryLedger(),
        turn_runner=SpyRunner(),
    )
    client = TestClient(app)
    put = client.put(
        "/settings",
        json={
            "postal_code": "01310-000",
            "shipping_method": "express",
            "per_turn_spending_usdc": 0.04,
        },
        headers=AUTH_A,
    )
    assert put.status_code == 200, put.text
    written = table.put_calls[-1]["Item"]
    assert written["user_id"] == "user-a"
    assert written["shipping_method"] == "express"
    assert written["per_turn_spending_usdc"] == Decimal("0.04")
    response = client.get("/settings", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "postal_code": "01310-000",
        "shipping_method": "express",
        "customer_profile": {},
        "per_turn_spending_usdc": 0.04,
        "disabled_tools": [],
    }


def test_create_app_unknown_backend_raises_before_settings_resolution(monkeypatch):
    # Ledger resolution runs first: an unknown backend surfaces its
    # pinned ValueError even with an injected settings Table, and the
    # settings table is never touched.
    monkeypatch.setenv("LEDGER_BACKEND", "bogus")
    table = FakeSettingsTable()
    with pytest.raises(ValueError, match="unknown LEDGER_BACKEND 'bogus'"):
        create_app(
            verify_fn=fake_verify,
            settings_table=table,
            turn_runner=SpyRunner(),
        )
    assert table.get_calls == []
    assert table.put_calls == []
