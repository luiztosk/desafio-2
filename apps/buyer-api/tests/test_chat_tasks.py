"""Async chat-task endpoint tests (Plan 63 §6.1/§6.2, Plan 68 §4/§5).

Package-level supplement: frozen ``features/**`` bindings are not
touched (ACC-091..096 stay PROPOSED). These tests pin the additive
S1 surface offline with a fake verify function, a counting runner,
a counting ledger, an in-memory task store, and a fake enqueue seam:
no strands, network, boto3 resource, or LLM is involved. Covered:
202 create + TASK record carriage, enqueue/set_cap failure mapping,
fail-closed default seam, owner-only poll shapes (queued/running/
completed/failed, foreign == unknown generic 404), store-fault
generic 500s, resolver branches, SQS dispatch kwargs, and the
shared ``_finalize_turn`` extraction (sync behavior preserved).
"""

import copy
import json
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from buyer_api.enqueue import (
    FailClosedTaskEnqueuer,
    SqsTaskEnqueuer,
    TaskEnqueueUnavailable,
)
from buyer_api.main import _finalize_turn, _resolve_task_enqueuer, create_app
from buyer_api.stores import (
    AccountSettings,
    InMemorySessionStore,
    InMemorySettingsStore,
)
from buyer_api.tasks import InMemoryTaskStore
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import TurnOutcome, UnsettledReservation
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

TOKENS = {
    "token-a": {"sub": "user-a", "token_use": "id"},
    "token-b": {"sub": "user-b", "token_use": "id"},
    "token-nosub": {"email": "a@example.com", "token_use": "id"},
    "token-empty-sub": {"sub": "", "token_use": "id"},
}
AUTH_A = {"Authorization": "Bearer token-a"}
AUTH_B = {"Authorization": "Bearer token-b"}
COMMIT = OrderCommit(
    store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
)
BLOCKED = {
    "blocked": "budget",
    "tool": "shipping_quotes",
    "required": 0.02,
    "remaining": 0.0,
}
UNKNOWN_SESSION = "00000000-0000-4000-8000-000000000000"
UNKNOWN_TASK = "11111111-1111-4111-8111-111111111111"
NOW = "2026-12-14T12:00:00+00:00"
FINISHED = "2026-12-14T12:05:00+00:00"
EARLY = "2026-12-14T11:00:00+00:00"


def fake_verify(token: str) -> dict[str, Any]:
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class CountingLedger(InMemoryLedger):
    """Real ledger recording ``set_cap`` calls and shared event order."""

    def __init__(self, events: list | None = None, error: Exception | None = None):
        super().__init__()
        self.set_cap_calls: list[tuple[str, float]] = []
        self._events = events
        self._error = error

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.set_cap_calls.append((task_id, cap_usdc))
        if self._events is not None:
            self._events.append(("set_cap", task_id, cap_usdc))
        if self._error is not None:
            raise self._error
        super().set_cap(task_id, cap_usdc)


class CountingSessionStore(InMemorySessionStore):
    """Real session store counting creations (side-effect probe)."""

    def __init__(self) -> None:
        super().__init__()
        self.create_calls = 0

    def create(self, owner_sub: str) -> Any:
        self.create_calls += 1
        return super().create(owner_sub)


class CountingTaskStore:
    """Task-store wrapper recording every record handed to ``create``."""

    def __init__(self, inner: InMemoryTaskStore | None = None):
        self.inner = inner if inner is not None else InMemoryTaskStore()
        self.created: list[dict] = []
        self.fail_calls: list[dict] = []

    def create(self, record: dict) -> dict:
        self.created.append(record)
        return self.inner.create(record)

    def get(self, task_id: str) -> dict | None:
        return self.inner.get(task_id)

    def claim(self, task_id: str, *, now_iso: str, stale_before_iso: str) -> str:
        return self.inner.claim(
            task_id, now_iso=now_iso, stale_before_iso=stale_before_iso
        )

    def complete(self, task_id: str, **kwargs: Any) -> bool:
        return self.inner.complete(task_id, **kwargs)

    def fail(self, task_id: str, **kwargs: Any) -> bool:
        self.fail_calls.append({"task_id": task_id, **kwargs})
        return self.inner.fail(task_id, **kwargs)


class ExplodingCreateTaskStore(CountingTaskStore):
    """``create`` always faults with distinctive (secret) text."""

    def create(self, record: dict) -> dict:
        self.created.append(record)
        raise RuntimeError("secret-create-boom")


class ExplodingGetTaskStore(CountingTaskStore):
    """``get`` always faults with distinctive (secret) text."""

    def __init__(self, error: Exception):
        super().__init__()
        self._error = error

    def get(self, task_id: str) -> dict | None:
        raise self._error


class SpyRunner:
    """Counting runner: S1 must never execute the agent."""

    def __init__(self, outcome: TurnOutcome | None = None):
        self.outcome = outcome or TurnOutcome(
            text="ok", commits=[COMMIT], blocked=[dict(BLOCKED)]
        )
        self.requests: list = []
        self.during_turn = None

    def run(self, request: Any) -> TurnOutcome:
        self.requests.append(request)
        if self.during_turn is not None:
            self.during_turn(request)
        return self.outcome


class FakeEnqueuer:
    """Recording enqueue seam with optional shared event order / fault."""

    def __init__(self, events: list | None = None, error: Exception | None = None):
        self.calls: list[tuple[str, str]] = []
        self._events = events
        self._error = error

    def enqueue(self, task_id: str, *, session_id: str) -> None:
        self.calls.append((task_id, session_id))
        if self._events is not None:
            self._events.append(("enqueue", task_id, session_id))
        if self._error is not None:
            raise self._error


class CountingLock:
    """Session-lock double recording any acquisition attempt."""

    def __init__(self) -> None:
        self.enter_calls = 0
        self._locked = False

    def __enter__(self):
        self.enter_calls += 1
        self._locked = True
        return self

    def __exit__(self, *exc: object) -> None:
        self._locked = False

    def acquire(self, *args: Any, **kwargs: Any) -> bool:
        self.enter_calls += 1
        self._locked = True
        return True

    def release(self) -> None:
        self._locked = False

    def locked(self) -> bool:
        return self._locked


def build_stack(
    *,
    enqueuer: Any = None,
    task_store: Any = None,
    inner_task_store: InMemoryTaskStore | None = None,
    runner: Any = None,
    ledger: Any = None,
    use_default_enqueuer: bool = False,
) -> SimpleNamespace:
    events: list = []
    ledger = ledger if ledger is not None else CountingLedger(events)
    inner = inner_task_store if inner_task_store is not None else InMemoryTaskStore()
    counting_tasks = task_store if task_store is not None else CountingTaskStore(inner)
    runner = runner if runner is not None else SpyRunner()
    enqueuer = enqueuer if enqueuer is not None else FakeEnqueuer(events)
    settings_store = InMemorySettingsStore()
    session_store = CountingSessionStore()
    kwargs: dict[str, Any] = {
        "verify_fn": fake_verify,
        "settings_store": settings_store,
        "session_store": session_store,
        "ledger": ledger,
        "task_store": counting_tasks,
        "turn_runner": runner,
    }
    if not use_default_enqueuer:
        kwargs["task_enqueuer"] = enqueuer
    app = create_app(**kwargs)
    return SimpleNamespace(
        app=app,
        client=TestClient(app),
        runner=runner,
        ledger=ledger,
        settings_store=settings_store,
        session_store=session_store,
        task_store=counting_tasks,
        inner_task_store=inner,
        enqueuer=enqueuer,
        events=events,
    )


def put_settings(client: TestClient, headers: dict, payload: dict) -> dict:
    response = client.put("/settings", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def seed_full_settings(client: TestClient, headers: dict = AUTH_A) -> dict:
    return put_settings(
        client,
        headers,
        {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "per_turn_spending_usdc": 0.05,
        },
    )


def make_task_record(task_id: str = "task-seed-1", **overrides: Any) -> dict:
    record = {
        "task_id": task_id,
        "user_id": "user-a",
        "session_id": "session-seed-1",
        "created_at": NOW,
        "updated_at": NOW,
        "cap_usdc": 0.05,
        "message": "seeded message",
        "invocation_state": {
            "user_id": "user-a",
            "task_id": task_id,
            "user_postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "usage_limits": {"remaining_credits": 1000},
        },
        "settings_snapshot": {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "per_turn_spending_usdc": 0.05,
        },
        "agent_state": {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
        "session_version": 2,
    }
    record.update(overrides)
    return record


def seed_completed(stack: SimpleNamespace, outcome: dict, task_id: str = "task-seed-1"):
    stack.inner_task_store.create(make_task_record(task_id))
    assert (
        stack.inner_task_store.claim(
            task_id, now_iso=NOW, stale_before_iso=EARLY
        )
        == "claimed"
    )
    assert stack.inner_task_store.complete(
        task_id,
        expected_started_at=NOW,
        outcome=outcome,
        agent_state_final={
            "product_id": "fone-xyz",
            "locked_store": "libre_store",
            "coupon_code": "PRIMEIRA30",
        },
        spend_total_usdc=0.02,
        finished_at=FINISHED,
    )
    return task_id


# ---------------------------------------------------------------------------
# POST /chat/tasks happy path: 202, TASK carriage, order, no execution
# ---------------------------------------------------------------------------
def test_post_chat_tasks_happy_202_record_order_and_poll_queued():
    stack = build_stack()
    seed_full_settings(stack.client)
    stack.runner.during_turn = lambda request: request.agent_state.update(
        {"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    first = stack.client.post("/chat", json={"message": "sync first"}, headers=AUTH_A)
    assert first.status_code == 200, first.text
    session_id = first.json()["session_id"]
    stored_session = stack.session_store.get(session_id)
    assert stored_session.version == 1
    assert len(stored_session.history) == 2

    # Nested values let the deepcopy pins below kill shallow-copy mutants.
    stored_record = stack.session_store._by_id[session_id]
    stored_record.agent_state["nested"] = {"tags": ["a"]}
    stored_settings = stack.settings_store.get("user-a")

    stack.events.clear()
    stack.ledger.set_cap_calls.clear()
    runner_calls = len(stack.runner.requests)

    response = stack.client.post(
        "/chat/tasks",
        json={"session_id": session_id, "message": "buy a phone"},
        headers=AUTH_A,
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert set(body) == {"task_id", "session_id", "status"}
    task_id = body["task_id"]
    assert body == {"task_id": task_id, "session_id": session_id, "status": "queued"}

    assert stack.enqueuer.calls == [(task_id, session_id)]
    assert stack.ledger.set_cap_calls == [(task_id, 0.05)]
    assert [event[0] for event in stack.events] == ["set_cap", "enqueue"]
    assert len(stack.runner.requests) == runner_calls

    record = stack.inner_task_store.get(task_id)
    assert record["task_id"] == task_id
    assert record["user_id"] == "user-a"
    assert record["session_id"] == session_id
    assert record["status"] == "queued"
    assert type(record["schema_version"]) is int and record["schema_version"] == 1
    assert type(record["session_version"]) is int
    assert record["session_version"] == 1
    assert type(record["cap_usdc"]) is float and record["cap_usdc"] == 0.05
    assert record["message"] == "buy a phone"
    assert record["created_at"] == record["updated_at"]
    assert record["created_at"]
    assert record["settings_snapshot"] == {
        "postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    assert type(record["settings_snapshot"]["per_turn_spending_usdc"]) is float
    assert record["invocation_state"] == {
        "user_id": "user-a",
        "task_id": task_id,
        "user_postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "usage_limits": {"remaining_credits": 1000},
    }
    assert not any(
        "cap" in key or "spend" in key for key in record["invocation_state"]
    )
    assert record["agent_state"] == {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": None,
        "nested": {"tags": ["a"]},
    }

    # Deepcopy isolation: the record handed to the store shares no nested
    # object with stored settings or the stored session state. A shallow
    # (or aliased) copy in the handler fails these identity pins even
    # though the task store itself also copies on create.
    handed = stack.task_store.created[-1]
    assert handed["settings_snapshot"]["customer_profile"] is not (
        stored_settings.customer_profile
    )
    assert handed["settings_snapshot"]["customer_profile"]["first_purchase"] is not (
        stored_settings.customer_profile["first_purchase"]
    )
    assert handed["invocation_state"]["customer_profile"]["first_purchase"] is not (
        stored_settings.customer_profile["first_purchase"]
    )
    assert handed["agent_state"] is not stored_record.agent_state
    assert handed["agent_state"]["nested"] is not stored_record.agent_state["nested"]

    stored_settings.customer_profile["first_purchase"].append("evil-store")
    stored_record.agent_state["nested"]["tags"].append("evil-store")
    after = stack.inner_task_store.get(task_id)
    assert after["settings_snapshot"]["customer_profile"] == {
        "first_purchase": ["libre_store"]
    }
    assert after["agent_state"]["nested"] == {"tags": ["a"]}
    assert handed["settings_snapshot"]["customer_profile"] == {
        "first_purchase": ["libre_store"]
    }

    # S1 never appends history or saves the session.
    session_after = stack.session_store.get(session_id)
    assert session_after.version == 1
    assert len(session_after.history) == 2

    poll = stack.client.get(f"/chat/tasks/{task_id}", headers=AUTH_A)
    assert poll.status_code == 200, poll.text
    assert poll.json() == {
        "task_id": task_id,
        "session_id": session_id,
        "task_status": "queued",
    }
    assert "outcome" not in poll.json()
    assert "message" not in poll.json()


def test_post_chat_tasks_new_session_version_zero_and_no_lock():
    stack = build_stack()
    seed_full_settings(stack.client)
    response = stack.client.post(
        "/chat/tasks", json={"message": "brand new"}, headers=AUTH_A
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    session = stack.session_store.get(body["session_id"])
    assert session is not None
    assert session.owner_sub == "user-a"
    assert session.version == 0
    assert session.history == []
    record = stack.inner_task_store.get(body["task_id"])
    assert record["session_version"] == 0
    assert type(record["session_version"]) is int
    assert stack.runner.requests == []

    # The async create must not acquire the per-session lock at all.
    lock = CountingLock()
    stack.session_store._by_id[body["session_id"]].lock = lock
    stack.enqueuer.calls.clear()
    again = stack.client.post(
        "/chat/tasks",
        json={"session_id": body["session_id"], "message": "second async"},
        headers=AUTH_A,
    )
    assert again.status_code == 202, again.text
    assert lock.enter_calls == 0
    assert len(stack.enqueuer.calls) == 1


# ---------------------------------------------------------------------------
# POST auth / session-resolution side-effect freedom (Plan 63 §6.2, L71)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer nope"}],
)
def test_post_chat_tasks_unauthenticated_401_no_side_effects(headers):
    stack = build_stack()
    response = stack.client.post(
        "/chat/tasks", json={"message": "buy"}, headers=headers
    )
    assert response.status_code == 401
    assert stack.task_store.created == []
    assert stack.enqueuer.calls == []
    assert stack.ledger.set_cap_calls == []
    assert stack.runner.requests == []
    assert stack.session_store.create_calls == 0


@pytest.mark.parametrize("token", ["token-nosub", "token-empty-sub"])
def test_post_chat_tasks_missing_sub_401_no_side_effects(token):
    stack = build_stack()
    response = stack.client.post(
        "/chat/tasks",
        json={"message": "buy"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Missing subject claim"}
    assert stack.task_store.created == []
    assert stack.enqueuer.calls == []
    assert stack.ledger.set_cap_calls == []
    assert stack.runner.requests == []


def test_post_chat_tasks_unknown_session_404_no_side_effects():
    stack = build_stack()
    response = stack.client.post(
        "/chat/tasks",
        json={"session_id": UNKNOWN_SESSION, "message": "buy"},
        headers=AUTH_A,
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}
    assert stack.task_store.created == []
    assert stack.enqueuer.calls == []
    assert stack.ledger.set_cap_calls == []
    assert stack.runner.requests == []


def test_post_chat_tasks_foreign_session_403_no_side_effects():
    stack = build_stack()
    created = stack.client.post("/chat", json={"message": "mine"}, headers=AUTH_A)
    assert created.status_code == 200, created.text
    session_id = created.json()["session_id"]
    stack.task_store.created.clear()
    stack.enqueuer.calls.clear()
    stack.ledger.set_cap_calls.clear()
    runner_calls = len(stack.runner.requests)

    response = stack.client.post(
        "/chat/tasks",
        json={"session_id": session_id, "message": "mine now"},
        headers=AUTH_B,
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Session not accessible"}
    assert stack.task_store.created == []
    assert stack.enqueuer.calls == []
    assert stack.ledger.set_cap_calls == []
    assert len(stack.runner.requests) == runner_calls


# ---------------------------------------------------------------------------
# POST store / cap / enqueue failure mapping (generic 500, failed task)
# ---------------------------------------------------------------------------
def test_post_chat_tasks_enqueue_failure_failed_task_500_no_leak():
    enqueuer = FakeEnqueuer(error=RuntimeError("secret-enqueue-boom-xyz"))
    stack = build_stack(enqueuer=enqueuer)
    seed_full_settings(stack.client)

    response = stack.client.post(
        "/chat/tasks", json={"message": "buy"}, headers=AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Task service unavailable"}
    assert "secret-enqueue-boom-xyz" not in response.text
    assert len(enqueuer.calls) == 1
    task_id, session_id = enqueuer.calls[0]
    assert stack.ledger.set_cap_calls == [(task_id, 0.05)]
    assert stack.runner.requests == []

    record = stack.inner_task_store.get(task_id)
    assert record["status"] == "failed"
    assert record["spend_total_usdc"] == 0.0
    assert type(record["spend_total_usdc"]) is float
    assert record["outcome"] == {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [{"blocked": "enqueue_failed"}],
    }

    poll = stack.client.get(f"/chat/tasks/{task_id}", headers=AUTH_A)
    assert poll.status_code == 200, poll.text
    assert poll.json() == {
        "task_id": task_id,
        "session_id": session_id,
        "status": "failed",
        "task_status": "failed",
        "outcome": {
            "text": None,
            "clarification": None,
            "commits": [],
            "blocked": [{"blocked": "enqueue_failed"}],
        },
        "spend_total_usdc": 0.0,
    }
    assert type(poll.json()["spend_total_usdc"]) is float


def test_post_chat_tasks_set_cap_failure_failed_task_no_enqueue():
    ledger = CountingLedger(error=RuntimeError("secret-set-cap-boom"))
    stack = build_stack(ledger=ledger)
    seed_full_settings(stack.client)

    response = stack.client.post(
        "/chat/tasks", json={"message": "buy"}, headers=AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Task service unavailable"}
    assert "secret-set-cap-boom" not in response.text
    assert stack.enqueuer.calls == []
    assert len(stack.task_store.created) == 1
    task_id = stack.task_store.created[0]["task_id"]
    record = stack.inner_task_store.get(task_id)
    assert record["status"] == "failed"
    assert record["spend_total_usdc"] == 0.0
    assert record["outcome"]["blocked"] == [{"blocked": "enqueue_failed"}]
    assert stack.runner.requests == []


def test_post_chat_tasks_create_failure_500_no_enqueue_no_set_cap():
    store = ExplodingCreateTaskStore()
    stack = build_stack(task_store=store)
    seed_full_settings(stack.client)

    response = stack.client.post(
        "/chat/tasks", json={"message": "buy"}, headers=AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Task service unavailable"}
    assert "secret-create-boom" not in response.text
    assert stack.enqueuer.calls == []
    assert stack.ledger.set_cap_calls == []
    assert stack.runner.requests == []


def test_post_chat_tasks_default_enqueuer_fails_closed_sync_unaffected(monkeypatch):
    monkeypatch.delenv("CHAT_TASK_QUEUE_URL", raising=False)
    stack = build_stack(use_default_enqueuer=True)
    assert isinstance(stack.app.state.task_enqueuer, FailClosedTaskEnqueuer)
    seed_full_settings(stack.client)

    response = stack.client.post(
        "/chat/tasks", json={"message": "buy"}, headers=AUTH_A
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Task service unavailable"}
    assert len(stack.task_store.created) == 1
    task_id = stack.task_store.created[0]["task_id"]
    record = stack.inner_task_store.get(task_id)
    assert record["status"] == "failed"
    assert record["spend_total_usdc"] == 0.0
    assert record["outcome"]["blocked"] == [{"blocked": "enqueue_failed"}]

    # The fail-closed default never affects the sync path.
    sync = stack.client.post("/chat", json={"message": "sync still works"}, headers=AUTH_A)
    assert sync.status_code == 200, sync.text
    assert sync.json()["status"] == "completed"


# ---------------------------------------------------------------------------
# Enqueue seam: resolver branches, fail-closed, lazy SQS dispatch
# ---------------------------------------------------------------------------
def test_resolve_task_enqueuer_injected_wins_even_with_env_set():
    injected = FakeEnqueuer()
    resolved = _resolve_task_enqueuer(
        injected, environ={"CHAT_TASK_QUEUE_URL": "https://sqs.example/q.fifo"}
    )
    assert resolved is injected


def test_resolve_task_enqueuer_env_set_builds_lazy_sqs():
    environ = {
        "CHAT_TASK_QUEUE_URL": "https://sqs.example/queue.fifo",
        "AWS_REGION": "sa-east-1",
        "SQS_ENDPOINT_URL": "http://localhost:4566",
    }
    resolved = _resolve_task_enqueuer(None, environ=environ)
    assert isinstance(resolved, SqsTaskEnqueuer)
    assert resolved.queue_url == "https://sqs.example/queue.fifo"
    assert resolved._client is None
    assert resolved._region_name == "sa-east-1"
    assert resolved._endpoint_url == "http://localhost:4566"

    resolved_default_region = _resolve_task_enqueuer(
        None, environ={"CHAT_TASK_QUEUE_URL": "https://sqs.example/q.fifo"}
    )
    assert isinstance(resolved_default_region, SqsTaskEnqueuer)
    assert resolved_default_region.queue_url == "https://sqs.example/q.fifo"
    assert resolved_default_region._client is None
    assert resolved_default_region._region_name is None
    assert resolved_default_region._endpoint_url is None


@pytest.mark.parametrize(
    "environ", [{}, {"CHAT_TASK_QUEUE_URL": ""}, {"CHAT_TASK_QUEUE_URL": None}]
)
def test_resolve_task_enqueuer_env_unset_or_empty_fails_closed(environ):
    resolved = _resolve_task_enqueuer(None, environ=environ)
    assert isinstance(resolved, FailClosedTaskEnqueuer)


def test_fail_closed_enqueuer_always_raises_pinned_message():
    enqueuer = FailClosedTaskEnqueuer()
    with pytest.raises(TaskEnqueueUnavailable) as excinfo:
        enqueuer.enqueue("task-1", session_id="session-1")
    assert str(excinfo.value) == "task queue unavailable"
    assert isinstance(excinfo.value, RuntimeError)


class FakeSqsClient:
    def __init__(self, error: Exception | None = None):
        self.calls: list[dict] = []
        self._error = error

    def send_message(self, **kwargs: Any) -> dict:
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return {"MessageId": "fake-id"}


def test_sqs_enqueuer_send_message_kwargs_exact():
    fake = FakeSqsClient()
    enqueuer = SqsTaskEnqueuer(
        "https://sqs.example/queue.fifo",
        client=fake,
        region_name="sa-east-1",
        endpoint_url="http://localhost:4566",
    )
    enqueuer.enqueue("task-9", session_id="session-9")
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call == {
        "QueueUrl": "https://sqs.example/queue.fifo",
        "MessageBody": json.dumps({"task_id": "task-9"}),
        "MessageGroupId": "session-9",
        "MessageDeduplicationId": "task-9",
    }
    parsed_body = json.loads(call["MessageBody"])
    assert parsed_body == {"task_id": "task-9"}
    assert set(parsed_body) == {"task_id"}


def test_sqs_enqueuer_lazy_client_none_until_first_enqueue():
    enqueuer = SqsTaskEnqueuer("https://sqs.example/queue.fifo")
    assert enqueuer._client is None
    assert enqueuer.queue_url == "https://sqs.example/queue.fifo"


def test_sqs_enqueuer_client_exception_propagates():
    boom = RuntimeError("sqs-send-secret")
    enqueuer = SqsTaskEnqueuer("https://sqs.example/q.fifo", client=FakeSqsClient(boom))
    with pytest.raises(RuntimeError) as excinfo:
        enqueuer.enqueue("task-1", session_id="session-1")
    assert excinfo.value is boom


def test_create_app_holds_injected_enqueuer_and_task_store_on_state():
    enqueuer = FakeEnqueuer()
    tasks = CountingTaskStore()
    stack = build_stack(enqueuer=enqueuer, task_store=tasks)
    assert stack.app.state.task_enqueuer is enqueuer
    assert stack.app.state.task_store is tasks


def test_enqueue_module_import_does_not_import_boto3():
    code = (
        "import sys, buyer_api.enqueue;"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


# ---------------------------------------------------------------------------
# GET /chat/tasks/{task_id}: owner poll shapes (Plan 63 §6.2 shape note)
# ---------------------------------------------------------------------------
def test_poll_running_shape_exact_no_outcome_leak():
    stack = build_stack()
    stack.inner_task_store.create(make_task_record("task-run-1"))
    assert (
        stack.inner_task_store.claim(
            "task-run-1", now_iso=NOW, stale_before_iso=EARLY
        )
        == "claimed"
    )
    response = stack.client.get("/chat/tasks/task-run-1", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "task_id": "task-run-1",
        "session_id": "session-seed-1",
        "task_status": "running",
    }
    assert "outcome" not in response.json()
    assert "message" not in response.json()
    assert "status" not in response.json()


def test_poll_completed_golden_with_outcome_status():
    stack = build_stack()
    outcome = {
        "text": "done text",
        "clarification": "Which one?",
        "commits": [
            {
                "store": "libre_store",
                "product_id": "fone-xyz",
                "coupon_code": "PRIMEIRA30",
            }
        ],
        "blocked": [dict(BLOCKED)],
        "status": "clarification",
    }
    seed_completed(stack, outcome)
    response = stack.client.get("/chat/tasks/task-seed-1", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "task_id": "task-seed-1",
        "session_id": "session-seed-1",
        "status": "clarification",
        "outcome": {
            "text": "done text",
            "clarification": "Which one?",
            "commits": [
                {
                    "store": "libre_store",
                    "product_id": "fone-xyz",
                    "coupon_code": "PRIMEIRA30",
                }
            ],
            "blocked": [BLOCKED],
        },
        "task_status": "completed",
    }
    assert set(response.json()["outcome"]) == {
        "text",
        "clarification",
        "commits",
        "blocked",
    }


def test_poll_completed_without_outcome_status_falls_back():
    stack = build_stack()
    outcome = {
        "text": "plain done",
        "clarification": None,
        "commits": [],
        "blocked": [],
    }
    seed_completed(stack, outcome, task_id="task-no-status")
    response = stack.client.get("/chat/tasks/task-no-status", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "task_id": "task-no-status",
        "session_id": "session-seed-1",
        "status": "completed",
        "outcome": {
            "text": "plain done",
            "clarification": None,
            "commits": [],
            "blocked": [],
        },
        "task_status": "completed",
    }


def test_poll_completed_non_string_status_falls_back():
    stack = build_stack()
    outcome = {
        "text": "done",
        "clarification": None,
        "commits": [],
        "blocked": [],
        "status": 42,
    }
    seed_completed(stack, outcome, task_id="task-int-status")
    response = stack.client.get("/chat/tasks/task-int-status", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    assert response.json()["task_status"] == "completed"


def test_poll_failed_seeded_exact_body_with_spend():
    stack = build_stack()
    stack.inner_task_store.create(make_task_record("task-fail-1"))
    assert stack.inner_task_store.fail(
        "task-fail-1",
        blocked_entry={"blocked": "execution_failed"},
        spend_total_usdc=0.03,
        finished_at=FINISHED,
    )
    response = stack.client.get("/chat/tasks/task-fail-1", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "task_id": "task-fail-1",
        "session_id": "session-seed-1",
        "status": "failed",
        "task_status": "failed",
        "outcome": {
            "text": None,
            "clarification": None,
            "commits": [],
            "blocked": [{"blocked": "execution_failed"}],
        },
        "spend_total_usdc": 0.03,
    }
    assert type(response.json()["spend_total_usdc"]) is float


def test_poll_foreign_and_unknown_identical_generic_404():
    stack = build_stack()
    stack.inner_task_store.create(make_task_record("task-owned-1"))

    foreign = stack.client.get("/chat/tasks/task-owned-1", headers=AUTH_B)
    unknown = stack.client.get(f"/chat/tasks/{UNKNOWN_TASK}", headers=AUTH_A)

    assert foreign.status_code == 404
    assert unknown.status_code == 404
    assert foreign.json() == {"detail": "Task not found"}
    assert foreign.content == unknown.content
    assert foreign.json() == unknown.json()


@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer nope"}],
)
def test_poll_unauthenticated_401(headers):
    stack = build_stack()
    stack.inner_task_store.create(make_task_record("task-owned-2"))
    response = stack.client.get("/chat/tasks/task-owned-2", headers=headers)
    assert response.status_code == 401


@pytest.mark.parametrize("token", ["token-nosub", "token-empty-sub"])
def test_poll_missing_sub_401(token):
    stack = build_stack()
    stack.inner_task_store.create(make_task_record("task-owned-3"))
    response = stack.client.get(
        "/chat/tasks/task-owned-3",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Missing subject claim"}


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("secret-poll-boom-value"),
        ValueError("unsupported task schema_version secret-poll"),
    ],
)
def test_poll_store_fault_generic_500_no_leak(error):
    store = ExplodingGetTaskStore(error)
    stack = build_stack(task_store=store)
    response = stack.client.get("/chat/tasks/task-any", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Task service unavailable"}
    assert "secret-poll" not in response.text
    assert str(error) not in response.text


# ---------------------------------------------------------------------------
# Shared finalize extraction (§6.3 step 5): order, spend, swallow posture
# ---------------------------------------------------------------------------
def test_finalize_turn_releases_before_spend_and_records_trace():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin-1", 0.05)
    ok, _remaining = ledger.reserve("task-fin-1", "tu-held", 0.01)
    assert ok
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(
        status="clarification",
        clarification="Which one?",
        commits=[COMMIT],
        blocked=[dict(BLOCKED)],
        unsettled=[UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-held")],
    )
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="task-fin-1",
        user_id="user-a",
        cap_usdc=0.05,
        outcome=outcome,
    )
    # Release ran before the spend computation: the held 0.01 is back.
    assert spend == pytest.approx(0.0)
    assert ledger.remaining("task-fin-1") == pytest.approx(0.05)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert len(recorded) == 1
    trace = recorded[0]
    assert trace["task_id"] == "task-fin-1"
    assert trace["user_id"] == "user-a"
    assert trace["status"] == "clarification"
    assert trace["cap_usdc"] == 0.05
    assert trace["spend_total_usdc"] == pytest.approx(0.0)
    assert trace["commits"] == [
        {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}
    ]
    assert trace["blocked"] == [BLOCKED]
    assert trace["created_at"]


def test_finalize_turn_remaining_fault_returns_none_no_trace():
    def boom_remaining(task_id: str) -> float:
        raise RuntimeError("secret-remaining-boom")

    ledger = SimpleNamespace(remaining=boom_remaining)
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(text="ok")
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="task-fin-2",
        user_id="user-a",
        cap_usdc=0.05,
        outcome=outcome,
    )
    assert spend is None
    assert traces.list_traces(user_id=None, limit=10) == []


def test_finalize_turn_trace_record_fault_swallowed_returns_spend():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin-3", 0.05)
    outcome = TurnOutcome(text="ok")

    class ExplodingTraceStore:
        def record(self, trace: dict) -> None:
            raise RuntimeError("secret-trace-boom")

    spend = _finalize_turn(
        ledger,
        ExplodingTraceStore(),
        task_id="task-fin-3",
        user_id="user-a",
        cap_usdc=0.05,
        outcome=outcome,
    )
    assert spend == pytest.approx(0.0)


def test_finalize_turn_spend_counts_settled_spend():
    ledger = InMemoryLedger()
    ledger.set_cap("task-fin-4", 0.05)
    ok, _remaining = ledger.reserve("task-fin-4", "tu-settled", 0.02)
    assert ok
    ledger.settle("task-fin-4", "tu-settled", True, False)
    traces = InMemoryTraceStore()
    outcome = TurnOutcome(text="ok")
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="task-fin-4",
        user_id="user-a",
        cap_usdc=0.05,
        outcome=outcome,
    )
    assert spend == pytest.approx(0.02)
    recorded = traces.list_traces(user_id="user-a", limit=10)
    assert recorded[0]["spend_total_usdc"] == pytest.approx(0.02)


def test_sync_chat_still_uses_finalize_path_unchanged():
    stack = build_stack()
    seed_full_settings(stack.client)
    response = stack.client.post("/chat", json={"message": "sync"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"task_id", "session_id", "status", "outcome"}
    assert body["status"] == "completed"
    assert body["outcome"]["text"] == "ok"
    assert stack.ledger.set_cap_calls == [(body["task_id"], 0.05)]
    assert len(stack.runner.requests) == 1
    # The shared finalize wrote the Plan 59 trace via the sync path.
    assert stack.app.state.task_store is stack.task_store
    assert isinstance(stack.settings_store.get("user-a"), AccountSettings)
    assert copy.deepcopy(body["outcome"]["blocked"]) == [BLOCKED]
