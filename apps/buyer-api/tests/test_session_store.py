"""S0a durable session store tests (Plan 68 §3/§7): snapshot+CAS parity."""

import copy
import json
import subprocess
import sys
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from buyer_api.main import _resolve_session_store, create_app
from buyer_api.stores import (
    SESSION_ITEM_SIZE_GUARD_CHARS,
    DynamoSessionStore,
    InMemorySessionStore,
    InMemorySettingsStore,
    SessionItemTooLarge,
    SessionVersionConflict,
)
from buyer_api.turn_runner import TurnOutcome
from shared_python.in_memory_ledger import InMemoryLedger

SESSION_UPDATE = (
    "SET agent_state = :as, history = :hist, version = :newv, updated_at = :ts"
)
TRIO = {"product_id": None, "locked_store": None, "coupon_code": None}
TOKENS = {
    "token-a": {"sub": "user-a", "token_use": "id"},
    "token-b": {"sub": "user-b", "token_use": "id"},
}
AUTH_A = {"Authorization": "Bearer token-a"}
AUTH_B = {"Authorization": "Bearer token-b"}


def _conditional(op="UpdateItem"):
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "nope"}},
        op,
    )


class FakeSessionTable:
    """Offline task-ledger fake pinned to the S0a SESSION dialect."""

    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()
        self.get_calls = []
        self.put_calls = []
        self.update_calls = []
        self._put_errors = []

    def fail_put_with(self, error):
        self._put_errors.append(error)

    def seed(self, item):
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        with self.lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConsistentRead") is True
            item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
            return {} if item is None else {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        with self.lock:
            self.put_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConditionExpression") == "attribute_not_exists(pk)"
            if self._put_errors:
                raise self._put_errors.pop(0)
            item = kwargs["Item"]
            key = (item["pk"], item["sk"])
            if key in self.items:
                raise _conditional("PutItem")
            self.items[key] = copy.deepcopy(item)
            return {}

    def update_item(self, **kwargs):
        with self.lock:
            self.update_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("UpdateExpression") == SESSION_UPDATE
            assert kwargs.get("ConditionExpression") == "version = :oldv"
            values = kwargs["ExpressionAttributeValues"]
            item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
            if item is None or item.get("version") != values[":oldv"]:
                raise _conditional()
            item["agent_state"] = copy.deepcopy(values[":as"])
            item["history"] = copy.deepcopy(values[":hist"])
            item["version"] = values[":newv"]
            item["updated_at"] = values[":ts"]
            return {"Attributes": copy.deepcopy(item)}


@pytest.fixture(params=["memory", "dynamo"])
def parity(request):
    if request.param == "memory":
        return SimpleNamespace(store=InMemorySessionStore(), table=None)
    table = FakeSessionTable()
    return SimpleNamespace(store=DynamoSessionStore(table), table=table)


def fake_verify(token):
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class StubRunner:
    def __init__(self, error=None):
        self.error = error
        self.during = None
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        if self.during is not None:
            self.during(request)
        if self.error is not None:
            raise self.error
        return TurnOutcome(text="ok")


class ScriptedSaveStore:
    """Delegating store whose first saves raise scripted errors."""

    def __init__(self, inner, errors):
        self.inner = inner
        self.errors = list(errors)
        self.save_calls = 0

    def create(self, owner_sub):
        return self.inner.create(owner_sub)

    def get(self, session_id):
        return self.inner.get(session_id)

    def save(self, record):
        self.save_calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.inner.save(record)


def build_client(session_store, runner):
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        session_store=session_store,
        ledger=InMemoryLedger(),
        turn_runner=runner,
    )
    return TestClient(app, raise_server_exceptions=False)


def _serialized_len(agent_state, history):
    return len(json.dumps([agent_state, history], default=str))


# --- Parity over both implementations -------------------------------------


def test_create_get_defaults_version_zero(parity):
    record = parity.store.create("user-a")
    assert record.owner_sub == "user-a"
    assert record.agent_state == TRIO
    assert record.history == []
    assert record.version == 0
    fetched = parity.store.get(record.session_id)
    assert fetched is not None
    assert fetched.owner_sub == "user-a"
    assert fetched.agent_state == TRIO
    assert fetched.version == 0
    assert fetched.session_id == record.session_id


def test_unknown_session_none(parity):
    assert parity.store.get("00000000-0000-4000-8000-000000000000") is None


def test_save_increments_persists_and_overwrites(parity):
    record = parity.store.create("user-a")
    record.agent_state["product_id"] = "fone-xyz"
    record.history.append({"role": "user", "content": "first"})
    saved = parity.store.save(record)
    assert saved.version == 1
    assert saved.updated_at
    fetched = parity.store.get(record.session_id)
    assert fetched.version == 1
    assert fetched.agent_state["product_id"] == "fone-xyz"
    assert fetched.history == [{"role": "user", "content": "first"}]
    assert fetched.updated_at == saved.updated_at
    fetched.agent_state["coupon_code"] = "PRIMEIRA30"
    fetched.history.append({"role": "assistant", "content": "ok"})
    saved2 = parity.store.save(fetched)
    assert saved2.version == 2
    again = parity.store.get(record.session_id)
    assert again.version == 2
    assert again.agent_state["coupon_code"] == "PRIMEIRA30"
    assert [e["role"] for e in again.history] == ["user", "assistant"]


def test_snapshot_isolation_both_directions(parity):
    record = parity.store.create("user-a")
    record.agent_state["product_id"] = "mutated-before-save"
    assert parity.store.get(record.session_id).agent_state == TRIO
    record.agent_state["product_id"] = "fone-xyz"
    saved = parity.store.save(record)
    saved.agent_state["product_id"] = "mutated-after-save"
    saved.history.append({"role": "user", "content": "ghost"})
    fetched = parity.store.get(record.session_id)
    assert fetched.agent_state["product_id"] == "fone-xyz"
    assert fetched.history == []


def test_cas_conflict_second_writer_loses(parity):
    record = parity.store.create("user-a")
    copy_a = parity.store.get(record.session_id)
    copy_b = parity.store.get(record.session_id)
    copy_a.agent_state["product_id"] = "writer-a"
    assert parity.store.save(copy_a).version == 1
    copy_b.agent_state["product_id"] = "writer-b"
    with pytest.raises(SessionVersionConflict):
        parity.store.save(copy_b)
    assert parity.store.get(record.session_id).agent_state["product_id"] == "writer-a"


def test_inmemory_lock_shared_between_copies():
    store = InMemorySessionStore()
    record = store.create("user-a")
    fetched = store.get(record.session_id)
    assert fetched.lock is record.lock


def test_inmemory_has_no_size_guard():
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.history.append({"role": "user", "content": "x" * 400_000})
    assert store.save(record).version == 1


# --- Dynamo-only dialect pins ----------------------------------------------


def test_dynamo_create_retry_then_contention_and_other_error():
    table = FakeSessionTable()
    table.fail_put_with(_conditional("PutItem"))
    table.fail_put_with(_conditional("PutItem"))
    store = DynamoSessionStore(table)
    assert store.create("user-a").version == 0
    assert len(table.put_calls) == 3
    for _ in range(3):
        table.fail_put_with(_conditional("PutItem"))
    with pytest.raises(RuntimeError, match="session create contention"):
        store.create("user-a")
    assert len(table.put_calls) == 6
    other = ClientError(
        {"Error": {"Code": "ValidationException", "Message": "bad"}}, "PutItem"
    )
    table.fail_put_with(other)
    with pytest.raises(ClientError):
        store.create("user-a")
    assert len(table.put_calls) == 7


def test_dynamo_partial_item_defaults():
    table = FakeSessionTable()
    table.seed(
        {
            "pk": "SESSION#s1",
            "sk": "SESSION",
            "session_id": "s1",
            "owner_sub": "user-a",
        }
    )
    table.seed(
        {
            "pk": "SESSION#s2",
            "sk": "SESSION",
            "session_id": "s2",
            "owner_sub": "user-a",
            "agent_state": "not-a-dict",
            "history": "not-a-list",
            "version": Decimal(0),
        }
    )
    table.seed(
        {
            "pk": "SESSION#s3",
            "sk": "SESSION",
            "session_id": "s3",
            "owner_sub": "user-a",
            "agent_state": {
                "product_id": "fone-xyz",
                "score": Decimal("1.5"),
                "extra": Decimal(2),
            },
            "history": [{"role": "user", "content": "hi", "n": Decimal(3)}],
            "version": Decimal(4),
            "created_at": "2026-12-14T00:00:00+00:00",
            "updated_at": "2026-12-14T00:01:00+00:00",
        }
    )
    store = DynamoSessionStore(table)
    first = store.get("s1")
    assert first.agent_state == TRIO
    assert first.history == []
    assert first.version == 0
    assert first.created_at == "" and first.updated_at == ""
    second = store.get("s2")
    assert second.agent_state == TRIO
    assert second.history == []
    third = store.get("s3")
    assert third.agent_state == {
        "product_id": "fone-xyz",
        "locked_store": None,
        "coupon_code": None,
        "score": 1.5,
        "extra": 2.0,
    }
    assert third.history == [{"role": "user", "content": "hi", "n": 3.0}]
    assert third.version == 4
    assert type(third.version) is int
    assert third.created_at == "2026-12-14T00:00:00+00:00"
    assert table.get_calls[0] == {
        "Key": {"pk": "SESSION#s1", "sk": "SESSION"},
        "ConsistentRead": True,
    }


def test_dynamo_schema_version_absent_ok_above_one_raises():
    table = FakeSessionTable()
    table.seed(
        {
            "pk": "SESSION#s9",
            "sk": "SESSION",
            "schema_version": Decimal(2),
            "session_id": "s9",
            "owner_sub": "user-a",
        }
    )
    store = DynamoSessionStore(table)
    with pytest.raises(ValueError, match="unsupported session schema_version"):
        store.get("s9")


def test_dynamo_roundtrip_unicode_clarification_and_int_version():
    table = FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    record.agent_state["coupon_code"] = None
    record.history = [
        {"role": "user", "content": "olá, quero comprar um fone — ação"},
        {
            "role": "assistant",
            "content": "ok",
            "status": "clarification",
            "clarification": None,
        },
    ]
    store.save(record)
    fetched = store.get(record.session_id)
    assert fetched.history[0]["content"] == "olá, quero comprar um fone — ação"
    assert fetched.history[1]["clarification"] is None
    assert fetched.version == 1
    assert type(fetched.version) is int


def test_size_guard_constant_boundary_and_zero_writes():
    assert SESSION_ITEM_SIZE_GUARD_CHARS == 350_000
    table = FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    base = _serialized_len(record.agent_state, [{"role": "user", "content": ""}])
    record.history = [{"role": "user", "content": "x" * (350_000 - base)}]
    assert _serialized_len(record.agent_state, record.history) == 350_000
    assert store.save(record).version == 1
    over = store.get(record.session_id)
    over.history[0]["content"] += "x"
    assert _serialized_len(over.agent_state, over.history) == 350_001
    writes_before = len(table.put_calls) + len(table.update_calls)
    with pytest.raises(SessionItemTooLarge):
        store.save(over)
    assert len(table.put_calls) + len(table.update_calls) == writes_before


def test_two_store_instances_one_table_env_split():
    table = FakeSessionTable()
    store_a = DynamoSessionStore(table)
    store_b = DynamoSessionStore(table)
    record = store_a.create("user-a")
    via_b = store_b.get(record.session_id)
    assert via_b is not None and via_b.owner_sub == "user-a"
    via_b.agent_state["product_id"] = "fone-xyz"
    store_b.save(via_b)
    assert store_a.get(record.session_id).agent_state["product_id"] == "fone-xyz"


# --- HTTP pins --------------------------------------------------------------


def test_http_env_split_two_apps_shared_table():
    table = FakeSessionTable()
    client_a = build_client(DynamoSessionStore(table), StubRunner())
    client_b = build_client(DynamoSessionStore(table), StubRunner())
    created = client_a.post("/chat", json={"message": "first"}, headers=AUTH_A)
    assert created.status_code == 200, created.text
    session_id = created.json()["session_id"]
    continued = client_b.post(
        "/chat", json={"session_id": session_id, "message": "second"}, headers=AUTH_A
    )
    assert continued.status_code == 200, continued.text
    foreign = client_b.post(
        "/chat", json={"session_id": session_id, "message": "mine"}, headers=AUTH_B
    )
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": "Session not accessible"}
    unknown = client_b.post(
        "/chat",
        json={"session_id": "00000000-0000-4000-8000-000000000000", "message": "hi"},
        headers=AUTH_A,
    )
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Session not found"}


def test_http_conflict_retry_once_succeeds_and_persists_trio():
    inner = InMemorySessionStore()
    store = ScriptedSaveStore(inner, [SessionVersionConflict("conflict-secret")])
    runner = StubRunner()
    runner.during = lambda req: req.agent_state.update(
        {"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    client = build_client(store, runner)
    response = client.post("/chat", json={"message": "buy"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert store.save_calls == 2
    record = inner.get(response.json()["session_id"])
    assert record.agent_state["product_id"] == "fone-xyz"
    assert record.agent_state["locked_store"] == "libre_store"
    assert [e["role"] for e in record.history] == ["user", "assistant"]


def _post_expect_generic_500_no_leak(errors, secret):
    inner = InMemorySessionStore()
    store = ScriptedSaveStore(inner, errors)
    client = build_client(store, StubRunner())
    response = client.post("/chat", json={"message": "buy"}, headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert secret not in response.text


def test_http_double_conflict_generic_500_no_leak():
    errors = [
        SessionVersionConflict("conflict-secret"),
        SessionVersionConflict("again"),
    ]
    _post_expect_generic_500_no_leak(errors, "conflict-secret")


def test_http_too_large_generic_500_no_leak():
    _post_expect_generic_500_no_leak(
        [SessionItemTooLarge("toolarge-secret")], "toolarge-secret"
    )


def test_http_unsupported_schema_generic_500():
    table = FakeSessionTable()
    table.seed(
        {
            "pk": "SESSION#fixed-sess",
            "sk": "SESSION",
            "schema_version": Decimal(2),
            "session_id": "fixed-sess",
            "owner_sub": "user-a",
        }
    )
    runner = StubRunner()
    client = build_client(DynamoSessionStore(table), runner)
    response = client.post(
        "/chat", json={"session_id": "fixed-sess", "message": "hi"}, headers=AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "unsupported" not in response.text
    assert runner.requests == []


def test_http_runner_exception_history_user_user_assistant():
    store = InMemorySessionStore()
    runner = StubRunner(error=RuntimeError("boom"))
    client = build_client(store, runner)
    failed = client.post("/chat", json={"message": "explode"}, headers=AUTH_A)
    assert failed.status_code == 500
    session_id = runner.requests[0].session_id
    runner.error = None
    recovered = client.post(
        "/chat", json={"session_id": session_id, "message": "again"}, headers=AUTH_A
    )
    assert recovered.status_code == 200, recovered.text
    record = store.get(session_id)
    assert [e["role"] for e in record.history] == ["user", "user", "assistant"]


# --- Composition + import isolation ----------------------------------------


def _capture_factory(monkeypatch):
    calls = []
    sentinel = object()

    def fake_factory(env, dynamo_client, table_name):
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    return calls, sentinel


def test_resolve_session_store_all_branches(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    client_table = object()
    via_client = _resolve_session_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=client_table
    )
    assert isinstance(via_client, DynamoSessionStore)
    assert via_client._table is client_table
    calls, sentinel = _capture_factory(monkeypatch)
    injected = object()
    assert (
        _resolve_session_store(
            injected, ledger=object(), environ={"LEDGER_BACKEND": "bogus"}
        )
        is injected
    )
    assert isinstance(
        _resolve_session_store(
            None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}
        ),
        InMemorySessionStore,
    )
    for environ in [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}]:
        assert isinstance(
            _resolve_session_store(None, environ=environ), InMemorySessionStore
        )
    assert calls == []
    table = object()
    shared = _resolve_session_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(shared, DynamoSessionStore)
    assert shared._table is table
    assert calls == []
    environ = {"LEDGER_BACKEND": "dynamo", "DYNAMODB_TASK_LEDGER_TABLE": "custom-ledger"}
    fallback = _resolve_session_store(None, environ=environ)
    assert isinstance(fallback, DynamoSessionStore)
    assert fallback._table is sentinel
    assert calls == [(environ, None, "custom-ledger")]
    with pytest.raises(ValueError) as excinfo:
        _resolve_session_store(None, environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )


def test_resolve_session_store_environ_argument_wins(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    assert isinstance(
        _resolve_session_store(None, environ={"LEDGER_BACKEND": "memory"}),
        InMemorySessionStore,
    )


def test_stores_import_constructs_no_boto3_resource():
    code = (
        "import sys, buyer_api.stores;"
        "assert 'boto3' not in sys.modules, 'boto3 leaked';"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'shared_python.dynamo_ledger' not in sys.modules, 'ledger leaked';"
        "assert hasattr(buyer_api.stores, 'DynamoSessionStore')"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
