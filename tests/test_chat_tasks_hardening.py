"""Root mirror mutation-hardening tests for Plan 63 S1 async endpoints.

The mutmut runner collects root ``tests/`` only, so this file re-pins
the killing predicates of ``apps/buyer-api/tests/test_chat_tasks.py``
over the same public seams with its own minimal doubles: enqueue
resolver precedence, lazy SQS dispatch kwargs, the fail-closed
default, 202 carriage with zero agent execution, owner-poll shapes
(foreign indistinguishable from unknown), and finalize ordering.
Offline only: no boto3 construction, network, strands, or LLM.
"""

import json
import logging
import sys
import types
from datetime import datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from buyer_api.enqueue import (
    FailClosedTaskEnqueuer,
    SqsTaskEnqueuer,
    TaskEnqueueUnavailable,
)
from buyer_api.main import (
    _finalize_turn,
    _log_task_unavailable,
    _poll_body,
    _poll_outcome,
    _poll_spend,
    _resolve_task_enqueuer,
    _task_unavailable,
    create_app,
)
from buyer_api.stores import InMemorySettingsStore
from buyer_api.tasks import InMemoryTaskStore
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import TurnOutcome, UnsettledReservation
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

CLAIMS = {
    "t-alice": {"sub": "alice", "token_use": "id"},
    "t-bob": {"sub": "bob", "token_use": "id"},
}
ALICE = {"Authorization": "Bearer t-alice"}
BOB = {"Authorization": "Bearer t-bob"}
START = "2026-12-14T08:00:00+00:00"
END = "2026-12-14T08:01:00+00:00"
BEFORE = "2026-12-14T07:00:00+00:00"


def gate(token: str) -> dict:
    if token not in CLAIMS:
        raise ValueError("nope")
    return dict(CLAIMS[token])


class StubRunner:
    def __init__(self) -> None:
        self.seen = 0

    def run(self, request):
        self.seen += 1
        return TurnOutcome(text="mirror-ok")


class RecEnqueuer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def enqueue(self, task_id: str, *, session_id: str) -> None:
        self.sent.append((task_id, session_id))


def wire(enqueuer=None, tasks=None):
    runner = StubRunner()
    store = tasks if tasks is not None else InMemoryTaskStore()
    settings = InMemorySettingsStore()
    kwargs = {
        "verify_fn": gate,
        "settings_store": settings,
        "ledger": InMemoryLedger(),
        "task_store": store,
        "turn_runner": runner,
    }
    if enqueuer is not None:
        kwargs["task_enqueuer"] = enqueuer
    app = create_app(**kwargs)
    return app, TestClient(app), runner, store, settings


def seed_rows(store: InMemoryTaskStore, tid: str, owner: str = "alice") -> None:
    store.create(
        {
            "task_id": tid,
            "user_id": owner,
            "session_id": "sess-mirror",
            "created_at": START,
            "updated_at": START,
            "cap_usdc": 0.09,
            "message": "mirror seed",
            "invocation_state": {"usage_limits": {"remaining_credits": 7}},
            "settings_snapshot": {
                "postal_code": None,
                "shipping_method": None,
                "customer_profile": {},
                "per_turn_spending_usdc": 0.09,
                "disabled_tools": [],
            },
            "agent_state": {"product_id": None, "locked_store": None, "coupon_code": None},
            "session_version": 4,
        }
    )


def test_mirror_resolver_three_branches():
    mine = RecEnqueuer()
    assert _resolve_task_enqueuer(mine, environ={"CHAT_TASK_QUEUE_URL": "u-fifo"}) is mine
    lazy = _resolve_task_enqueuer(
        None,
        environ={
            "CHAT_TASK_QUEUE_URL": "https://q.example/x.fifo",
            "AWS_REGION": "eu-west-1",
            "SQS_ENDPOINT_URL": "http://localstack:4566",
        },
    )
    assert isinstance(lazy, SqsTaskEnqueuer)
    assert lazy.queue_url == "https://q.example/x.fifo"
    assert lazy._client is None
    assert lazy._region_name == "eu-west-1"
    assert lazy._endpoint_url == "http://localstack:4566"
    assert isinstance(_resolve_task_enqueuer(None, environ={}), FailClosedTaskEnqueuer)
    assert isinstance(
        _resolve_task_enqueuer(None, environ={"CHAT_TASK_QUEUE_URL": ""}),
        FailClosedTaskEnqueuer,
    )


def test_mirror_sqs_kwargs_and_failclosed_message():
    sent: list[dict] = []

    class Wire:
        def send_message(self, **kw):
            sent.append(kw)
            return {}

    bare = SqsTaskEnqueuer("https://q.example/x.fifo")
    assert bare._client is None
    SqsTaskEnqueuer("https://q.example/x.fifo", client=Wire()).enqueue(
        "tid-m", session_id="sess-m"
    )
    assert sent == [
        {
            "QueueUrl": "https://q.example/x.fifo",
            "MessageBody": json.dumps({"task_id": "tid-m"}),
            "MessageGroupId": "sess-m",
            "MessageDeduplicationId": "tid-m",
        }
    ]
    with pytest.raises(TaskEnqueueUnavailable) as caught:
        FailClosedTaskEnqueuer().enqueue("tid-m", session_id="sess-m")
    assert str(caught.value) == "task queue unavailable"


def test_mirror_post_carriage_and_agent_silence():
    queue = RecEnqueuer()
    app, client, runner, tasks, _settings = wire(enqueuer=queue)
    put = client.put(
        "/settings",
        json={
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"vip": ["prime"]},
            "per_turn_spending_usdc": 0.09,
            "disabled_tools": [],
        },
        headers=ALICE,
    )
    assert put.status_code == 200
    sync = client.post("/chat", json={"message": "abrir sessão"}, headers=ALICE)
    assert sync.status_code == 200
    sid = sync.json()["session_id"]
    assert runner.seen == 1

    made = client.post(
        "/chat/tasks", json={"session_id": sid, "message": "quero o fone"}, headers=ALICE
    )
    assert made.status_code == 202
    body = made.json()
    assert body == {"task_id": body["task_id"], "session_id": sid, "status": "queued"}
    assert queue.sent == [(body["task_id"], sid)]
    assert runner.seen == 1

    row = tasks.get(body["task_id"])
    assert row["session_version"] == 1 and type(row["session_version"]) is int
    assert row["cap_usdc"] == 0.09 and type(row["cap_usdc"]) is float
    assert row["message"] == "quero o fone"
    assert row["settings_snapshot"] == {
        "postal_code": "20040-020",
        "shipping_method": "express",
        "customer_profile": {"vip": ["prime"]},
        "per_turn_spending_usdc": 0.09,
        "disabled_tools": [],
    }
    assert row["invocation_state"]["usage_limits"] == {"remaining_credits": 1000}
    assert "cap" not in row["invocation_state"]
    assert row["agent_state"] == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    assert app.state.task_enqueuer is queue

    poll = client.get(f"/chat/tasks/{body['task_id']}", headers=ALICE)
    assert poll.json() == {
        "task_id": body["task_id"],
        "session_id": sid,
        "task_status": "queued",
    }


def test_mirror_default_seam_post_fails_closed(monkeypatch):
    monkeypatch.delenv("CHAT_TASK_QUEUE_URL", raising=False)
    app, client, runner, tasks, _settings = wire()
    assert isinstance(app.state.task_enqueuer, FailClosedTaskEnqueuer)
    made = client.post("/chat/tasks", json={"message": "vai falhar"}, headers=ALICE)
    assert made.status_code == 500
    assert made.json() == {"detail": "Task service unavailable"}
    assert runner.seen == 0
    (tid,) = list(tasks._by_task_id)
    row = tasks.get(tid)
    assert row["status"] == "failed" and row["spend_total_usdc"] == 0.0
    assert row["outcome"]["blocked"] == [{"blocked": "enqueue_failed"}]


def test_mirror_poll_completed_variants_and_failed():
    _app, client, _runner, tasks, _s = wire(enqueuer=RecEnqueuer())

    seed_rows(tasks, "done-cancel")
    assert tasks.claim("done-cancel", now_iso=START, stale_before_iso=BEFORE) == "claimed"
    assert tasks.complete(
        "done-cancel",
        expected_started_at=START,
        outcome={
            "text": None,
            "clarification": "qual?",
            "commits": [],
            "blocked": [{"blocked": "budget"}],
            "status": "cancelled",
        },
        agent_state_final={"product_id": None, "locked_store": None, "coupon_code": None},
        spend_total_usdc=0.0,
        finished_at=END,
    )
    got = client.get("/chat/tasks/done-cancel", headers=ALICE)
    assert got.json() == {
        "task_id": "done-cancel",
        "session_id": "sess-mirror",
        "status": "cancelled",
        "outcome": {
            "text": None,
            "clarification": "qual?",
            "commits": [],
            "blocked": [{"blocked": "budget"}],
        },
        "task_status": "completed",
    }

    seed_rows(tasks, "done-plain")
    assert tasks.claim("done-plain", now_iso=START, stale_before_iso=BEFORE) == "claimed"
    assert tasks.complete(
        "done-plain",
        expected_started_at=START,
        outcome={"text": "feito", "clarification": None, "commits": [], "blocked": []},
        agent_state_final={"product_id": None, "locked_store": None, "coupon_code": None},
        spend_total_usdc=0.01,
        finished_at=END,
    )
    plain = client.get("/chat/tasks/done-plain", headers=ALICE)
    assert plain.json()["status"] == "completed"
    assert plain.json()["task_status"] == "completed"

    seed_rows(tasks, "dead-task")
    assert tasks.fail(
        "dead-task",
        blocked_entry={"blocked": "execution_failed"},
        spend_total_usdc=0.04,
        finished_at=END,
    )
    dead = client.get("/chat/tasks/dead-task", headers=ALICE)
    assert dead.json() == {
        "task_id": "dead-task",
        "session_id": "sess-mirror",
        "status": "failed",
        "task_status": "failed",
        "outcome": {
            "text": None,
            "clarification": None,
            "commits": [],
            "blocked": [{"blocked": "execution_failed"}],
        },
        "spend_total_usdc": 0.04,
    }


def test_mirror_poll_other_owner_matches_unknown_bytes():
    _app, client, _runner, tasks, _s = wire(enqueuer=RecEnqueuer())
    seed_rows(tasks, "alice-only")
    foreign = client.get("/chat/tasks/alice-only", headers=BOB)
    ghost = client.get("/chat/tasks/never-existed", headers=ALICE)
    assert foreign.status_code == ghost.status_code == 404
    assert foreign.content == ghost.content
    assert foreign.json() == {"detail": "Task not found"}


def test_mirror_finalize_releases_before_spend():
    ledger = InMemoryLedger()
    ledger.set_cap("fin-m", 0.09)
    ok, _left = ledger.reserve("fin-m", "hold-1", 0.03)
    assert ok
    traces = InMemoryTraceStore()
    held = TurnOutcome(
        status="clarification",
        unsettled=[UnsettledReservation(tool="shipping_quotes", tool_use_id="hold-1")],
    )
    spend = _finalize_turn(
        ledger, traces, task_id="fin-m", user_id="alice", cap_usdc=0.09, outcome=held
    )
    assert spend == pytest.approx(0.0)
    assert traces.list_traces(user_id="alice", limit=5)[0]["spend_total_usdc"] == (
        pytest.approx(0.0)
    )

    ledger.set_cap("fin-n", 0.09)
    ok, _left = ledger.reserve("fin-n", "gone-1", 0.03)
    assert ok
    ledger.settle("fin-n", "gone-1", True, False)
    settled_spend = _finalize_turn(
        ledger,
        InMemoryTraceStore(),
        task_id="fin-n",
        user_id="alice",
        cap_usdc=0.09,
        outcome=TurnOutcome(text="ok"),
    )
    assert settled_spend == pytest.approx(0.03)


# ---------------------------------------------------------------------------
# Direct poll-helper pins (mutation hardening): every branch of
# _poll_outcome / _poll_spend / _poll_body, incl. non-dict outcomes.
# ---------------------------------------------------------------------------
POLL_DEFAULTS = {"text": None, "clarification": None, "commits": [], "blocked": []}


@pytest.mark.parametrize(
    "stored,expected",
    [
        (
            {
                "text": "hello",
                "clarification": "which one?",
                "commits": [{"store": "libre_store", "product_id": "fone-xyz"}],
                "blocked": [{"blocked": "budget"}],
                "status": "clarification",
                "extra_key": "must-not-leak",
            },
            {
                "text": "hello",
                "clarification": "which one?",
                "commits": [{"store": "libre_store", "product_id": "fone-xyz"}],
                "blocked": [{"blocked": "budget"}],
            },
        ),
        ({}, POLL_DEFAULTS),
        ({"text": "only-text"}, {**POLL_DEFAULTS, "text": "only-text"}),
        (
            {"clarification": "only-clarification"},
            {**POLL_DEFAULTS, "clarification": "only-clarification"},
        ),
        ({"commits": None, "blocked": None}, POLL_DEFAULTS),
        ({"commits": [], "blocked": []}, POLL_DEFAULTS),
        (
            {"text": "", "clarification": "", "commits": [], "blocked": []},
            {"text": "", "clarification": "", "commits": [], "blocked": []},
        ),
        (
            {"commits": [{"a": 1}, {"b": 2}]},
            {**POLL_DEFAULTS, "commits": [{"a": 1}, {"b": 2}]},
        ),
        (
            {"blocked": [{"blocked": "budget"}, {"blocked": "cap"}]},
            {**POLL_DEFAULTS, "blocked": [{"blocked": "budget"}, {"blocked": "cap"}]},
        ),
        (None, POLL_DEFAULTS),
        ([], POLL_DEFAULTS),
        (["text", "clarification"], POLL_DEFAULTS),
        ("a-string-outcome", POLL_DEFAULTS),
        (42, POLL_DEFAULTS),
        (0, POLL_DEFAULTS),
    ],
)
def test_poll_outcome_direct_pins(stored, expected):
    result = _poll_outcome(stored)
    assert result == expected
    assert set(result) == {"text", "clarification", "commits", "blocked"}
    assert type(result["commits"]) is list
    assert type(result["blocked"]) is list


@pytest.mark.parametrize(
    "record,expected",
    [
        ({"spend_total_usdc": 0.04}, 0.04),
        ({"spend_total_usdc": 1}, 1.0),
        ({"spend_total_usdc": "0.07"}, 0.07),
        ({"spend_total_usdc": "2"}, 2.0),
        ({"spend_total_usdc": 0}, 0.0),
        ({"spend_total_usdc": 0.0}, 0.0),
        ({"spend_total_usdc": "0"}, 0.0),
        ({}, 0.0),
        ({"other_key": 0.5}, 0.0),
        ({"spend_total_usdc": None}, 0.0),
        ({"spend_total_usdc": "garbage"}, 0.0),
        ({"spend_total_usdc": "1,000"}, 0.0),
    ],
)
def test_poll_spend_direct_pins(record, expected):
    result = _poll_spend(record)
    assert result == expected
    assert type(result) is float


@pytest.mark.parametrize("outcome", [None, "a-string", ["x"], 42])
def test_poll_body_completed_non_dict_outcome_defaults(outcome):
    record = {
        "task_id": "t-completed",
        "session_id": "s-1",
        "status": "completed",
        "outcome": outcome,
    }
    assert _poll_body(record) == {
        "task_id": "t-completed",
        "session_id": "s-1",
        "status": "completed",
        "outcome": POLL_DEFAULTS,
        "task_status": "completed",
    }


def test_poll_body_completed_missing_outcome_defaults():
    record = {"task_id": "t-missing", "session_id": "s-1", "status": "completed"}
    assert _poll_body(record) == {
        "task_id": "t-missing",
        "session_id": "s-1",
        "status": "completed",
        "outcome": POLL_DEFAULTS,
        "task_status": "completed",
    }


@pytest.mark.parametrize("bad_status", [None, 42, ["completed"]])
def test_poll_body_completed_non_string_status_falls_back(bad_status):
    record = {
        "task_id": "t-status",
        "session_id": "s-1",
        "status": "completed",
        "outcome": {"text": "done", "status": bad_status},
    }
    body = _poll_body(record)
    assert body["status"] == "completed"
    assert body["task_status"] == "completed"
    assert body["outcome"] == {**POLL_DEFAULTS, "text": "done"}


def test_poll_body_completed_dict_outcome_status_preserved():
    record = {
        "task_id": "t-clar",
        "session_id": "s-1",
        "status": "completed",
        "outcome": {
            "text": None,
            "clarification": "qual?",
            "commits": [{"store": "libre_store"}],
            "blocked": [{"blocked": "budget"}],
            "status": "clarification",
            "extra": "leak",
        },
    }
    assert _poll_body(record) == {
        "task_id": "t-clar",
        "session_id": "s-1",
        "status": "clarification",
        "outcome": {
            "text": None,
            "clarification": "qual?",
            "commits": [{"store": "libre_store"}],
            "blocked": [{"blocked": "budget"}],
        },
        "task_status": "completed",
    }


@pytest.mark.parametrize(
    "record,expected_spend",
    [
        (
            {"task_id": "t-fail", "session_id": "s-1", "status": "failed"},
            0.0,
        ),
        (
            {
                "task_id": "t-fail",
                "session_id": "s-1",
                "status": "failed",
                "outcome": {"blocked": [{"blocked": "execution_failed"}]},
            },
            0.0,
        ),
        (
            {
                "task_id": "t-fail",
                "session_id": "s-1",
                "status": "failed",
                "outcome": {"blocked": [{"blocked": "execution_failed"}]},
                "spend_total_usdc": None,
            },
            0.0,
        ),
        (
            {
                "task_id": "t-fail",
                "session_id": "s-1",
                "status": "failed",
                "outcome": None,
                "spend_total_usdc": "garbage",
            },
            0.0,
        ),
        (
            {
                "task_id": "t-fail",
                "session_id": "s-1",
                "status": "failed",
                "outcome": {"text": "partial"},
                "spend_total_usdc": "0.03",
            },
            0.03,
        ),
        (
            {
                "task_id": "t-fail",
                "session_id": "s-1",
                "status": "failed",
                "outcome": {"text": "partial"},
                "spend_total_usdc": 2,
            },
            2.0,
        ),
    ],
)
def test_poll_body_failed_spend_pins(record, expected_spend):
    body = _poll_body(record)
    assert body["task_id"] == "t-fail"
    assert body["session_id"] == "s-1"
    assert body["status"] == "failed"
    assert body["task_status"] == "failed"
    assert body["spend_total_usdc"] == expected_spend
    assert type(body["spend_total_usdc"]) is float
    assert set(body["outcome"]) == {"text", "clarification", "commits", "blocked"}


@pytest.mark.parametrize("task_status", ["queued", "running"])
def test_poll_body_non_terminal_exact_shape(task_status):
    record = {
        "task_id": "t-live",
        "session_id": "s-1",
        "status": task_status,
        "outcome": {"text": "must-not-leak"},
        "spend_total_usdc": 9.99,
    }
    assert _poll_body(record) == {
        "task_id": "t-live",
        "session_id": "s-1",
        "task_status": task_status,
    }


# ---------------------------------------------------------------------------
# _finalize_turn pins: spend init, UTC trace stamp, fault swallowing,
# settled-spend arithmetic, release-before-remaining order.
# ---------------------------------------------------------------------------
class _OrderLedger(InMemoryLedger):
    """Real ledger recording settle/remaining calls in call order."""

    def __init__(self, events: list) -> None:
        super().__init__()
        self._events = events

    def settle(self, task_id, tool_use_id, success, was_cancelled):
        self._events.append(("settle", task_id, tool_use_id, success, was_cancelled))
        return super().settle(task_id, tool_use_id, success, was_cancelled)

    def remaining(self, task_id):
        self._events.append(("remaining", task_id))
        return super().remaining(task_id)


class _CapturingTraceStore:
    def __init__(self, error: Exception | None = None) -> None:
        self.records: list[dict] = []
        self._error = error

    def record(self, trace: dict) -> None:
        self.records.append(trace)
        if self._error is not None:
            raise self._error


def test_finalize_turn_remaining_fault_returns_none_no_trace(caplog):
    traces = _CapturingTraceStore()
    outcome = TurnOutcome(text="ok")

    def boom_remaining(task_id: str) -> float:
        raise RuntimeError("secret-remaining-boom")

    ledger = types.SimpleNamespace(remaining=boom_remaining)
    with caplog.at_level(logging.WARNING, logger="buyer_api.traces"):
        spend = _finalize_turn(
            ledger,
            traces,
            task_id="fin-fault",
            user_id="alice",
            cap_usdc=0.09,
            outcome=outcome,
        )
    assert spend is None
    assert traces.records == []
    messages = [r.getMessage() for r in caplog.records if r.name == "buyer_api.traces"]
    assert messages == ["trace record failed"]
    assert "secret-remaining-boom" not in caplog.text


def test_finalize_turn_trace_fault_still_returns_settled_spend(caplog):
    ledger = InMemoryLedger()
    ledger.set_cap("fin-tracefault", 0.09)
    ok, _left = ledger.reserve("fin-tracefault", "tu-settled", 0.03)
    assert ok
    ledger.settle("fin-tracefault", "tu-settled", True, False)
    traces = _CapturingTraceStore(error=RuntimeError("secret-trace-boom"))
    with caplog.at_level(logging.WARNING, logger="buyer_api.traces"):
        spend = _finalize_turn(
            ledger,
            traces,
            task_id="fin-tracefault",
            user_id="alice",
            cap_usdc=0.09,
            outcome=TurnOutcome(text="ok"),
        )
    assert spend == pytest.approx(0.03)
    assert len(traces.records) == 1
    assert traces.records[0]["spend_total_usdc"] == pytest.approx(0.03)
    messages = [r.getMessage() for r in caplog.records if r.name == "buyer_api.traces"]
    assert messages == ["trace record failed"]
    assert "secret-trace-boom" not in caplog.text


def test_finalize_turn_order_spend_and_utc_created_at():
    events: list = []
    ledger = _OrderLedger(events)
    ledger.set_cap("fin-order", 0.10)
    ok, _left = ledger.reserve("fin-order", "tu-held", 0.04)
    assert ok
    ok, _left = ledger.reserve("fin-order", "tu-settled", 0.02)
    assert ok
    ledger.settle("fin-order", "tu-settled", True, False)
    events.clear()
    traces = _CapturingTraceStore()
    outcome = TurnOutcome(
        text="ok",
        unsettled=[UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-held")],
    )
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="fin-order",
        user_id="alice",
        cap_usdc=0.10,
        outcome=outcome,
    )
    # Settled spend only: cap 0.10 - remaining 0.08 (held 0.04 released).
    assert spend == pytest.approx(0.02)
    assert events == [
        ("settle", "fin-order", "tu-held", False, True),
        ("remaining", "fin-order"),
    ]
    assert len(traces.records) == 1
    trace = traces.records[0]
    assert trace["task_id"] == "fin-order"
    assert trace["user_id"] == "alice"
    # No session_id passed to _finalize_turn: key stays absent.
    assert "session_id" not in trace
    assert trace["status"] == "completed"
    assert trace["cap_usdc"] == 0.10
    assert trace["spend_total_usdc"] == pytest.approx(0.02)
    created_at = trace["created_at"]
    assert created_at.endswith("+00:00")
    parsed = datetime.fromisoformat(created_at)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() is not None
    assert parsed.utcoffset().total_seconds() == 0


# ---------------------------------------------------------------------------
# _task_unavailable / _log_task_unavailable direct pins.
# ---------------------------------------------------------------------------
def test_log_task_unavailable_warns_once_and_returns_none(caplog):
    with caplog.at_level(logging.WARNING, logger="buyer_api.main"):
        result = _log_task_unavailable()
    assert result is None
    mine = [r for r in caplog.records if r.name == "buyer_api.main"]
    assert len(mine) == 1
    assert mine[0].levelno == logging.WARNING
    assert mine[0].getMessage() == "task service unavailable"


def test_task_unavailable_returns_exact_500_and_warns(caplog):
    with caplog.at_level(logging.WARNING, logger="buyer_api.main"):
        exc = _task_unavailable()
    assert isinstance(exc, HTTPException)
    assert exc.status_code == 500
    assert type(exc.status_code) is int
    assert exc.detail == "Task service unavailable"
    mine = [r for r in caplog.records if r.name == "buyer_api.main"]
    assert len(mine) == 1
    assert mine[0].levelno == logging.WARNING
    assert mine[0].getMessage() == "task service unavailable"


# ---------------------------------------------------------------------------
# Lazy boto3 branch of SqsTaskEnqueuer._sqs_client via a fake boto3 module.
# ---------------------------------------------------------------------------
class _FakeSqsClient:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"MessageId": "fake"}


def _fake_boto3_module(fake_client, calls: list):
    def fake_client_factory(*args, **kwargs):
        calls.append((args, kwargs))
        return fake_client

    module = types.ModuleType("boto3")
    module.client = fake_client_factory  # type: ignore[attr-defined]
    return module


def test_sqs_client_lazy_boto3_called_exactly_once(monkeypatch):
    fake_client = _FakeSqsClient()
    calls: list = []
    monkeypatch.setitem(sys.modules, "boto3", _fake_boto3_module(fake_client, calls))
    enqueuer = SqsTaskEnqueuer(
        "https://q.example/x.fifo", region_name="r1", endpoint_url="e1"
    )
    assert enqueuer._client is None
    assert calls == []
    enqueuer.enqueue("tid-1", session_id="sess-1")
    enqueuer.enqueue("tid-2", session_id="sess-2")
    assert calls == [(("sqs",), {"region_name": "r1", "endpoint_url": "e1"})]
    assert enqueuer._client is fake_client
    assert fake_client.sent == [
        {
            "QueueUrl": "https://q.example/x.fifo",
            "MessageBody": json.dumps({"task_id": "tid-1"}),
            "MessageGroupId": "sess-1",
            "MessageDeduplicationId": "tid-1",
        },
        {
            "QueueUrl": "https://q.example/x.fifo",
            "MessageBody": json.dumps({"task_id": "tid-2"}),
            "MessageGroupId": "sess-2",
            "MessageDeduplicationId": "tid-2",
        },
    ]


def test_sqs_client_lazy_boto3_defaults_region_endpoint_none(monkeypatch):
    fake_client = _FakeSqsClient()
    calls: list = []
    monkeypatch.setitem(sys.modules, "boto3", _fake_boto3_module(fake_client, calls))
    enqueuer = SqsTaskEnqueuer("https://q.example/x.fifo")
    assert enqueuer._client is None
    assert enqueuer._region_name is None
    assert enqueuer._endpoint_url is None
    enqueuer.enqueue("tid-default", session_id="sess-default")
    assert calls == [(("sqs",), {"region_name": None, "endpoint_url": None})]
    assert enqueuer._client is fake_client
    assert fake_client.sent == [
        {
            "QueueUrl": "https://q.example/x.fifo",
            "MessageBody": json.dumps({"task_id": "tid-default"}),
            "MessageGroupId": "sess-default",
            "MessageDeduplicationId": "tid-default",
        }
    ]


def test_sqs_client_injected_client_never_touches_boto3(monkeypatch):
    fake_client = _FakeSqsClient()
    calls: list = []
    monkeypatch.setitem(sys.modules, "boto3", _fake_boto3_module(fake_client, calls))
    injected = _FakeSqsClient()
    enqueuer = SqsTaskEnqueuer(
        "https://q.example/x.fifo",
        client=injected,
        region_name="r1",
        endpoint_url="e1",
    )
    enqueuer.enqueue("tid-injected", session_id="sess-injected")
    assert calls == []
    assert enqueuer._client is injected
    assert injected.sent == [
        {
            "QueueUrl": "https://q.example/x.fifo",
            "MessageBody": json.dumps({"task_id": "tid-injected"}),
            "MessageGroupId": "sess-injected",
            "MessageDeduplicationId": "tid-injected",
        }
    ]
    assert fake_client.sent == []


# ---------------------------------------------------------------------------
# _finalize_turn payload-selection pins (mutation hardening): the
# commits_payload/blocked_payload ternaries. Explicit payloads are used
# verbatim (same object, no recompute, no truthiness fallback); omitted
# payloads (None) are computed from the outcome via _commit_payload
# (dict -> copy, model -> model_dump) and list(outcome.blocked).
# ---------------------------------------------------------------------------
_DICT_COMMIT = {"store": "tienda_store", "product_id": "dict-sku", "coupon_code": None}
_MODEL_COMMIT = OrderCommit(
    store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
)
_MODEL_COMMIT_DUMP = {
    "store": "libre_store",
    "product_id": "fone-xyz",
    "coupon_code": "PRIMEIRA30",
}
_OUTCOME_BLOCKED = {
    "blocked": "budget",
    "tool": "shipping_quotes",
    "required": 0.02,
    "remaining": 0.0,
}


def _real_outcome(**overrides):
    fields = {
        "text": "ok",
        "commits": [dict(_DICT_COMMIT), _MODEL_COMMIT],
        "blocked": [dict(_OUTCOME_BLOCKED)],
    }
    fields.update(overrides)
    return TurnOutcome(**fields)


def _settled_ledger(task_id: str, cap: float = 0.09, settled: float = 0.03) -> InMemoryLedger:
    ledger = InMemoryLedger()
    ledger.set_cap(task_id, cap)
    ok, _left = ledger.reserve(task_id, "tu-settled", settled)
    assert ok
    ledger.settle(task_id, "tu-settled", True, False)
    return ledger


def test_finalize_turn_explicit_payloads_verbatim_with_release_order():
    events: list = []
    ledger = _OrderLedger(events)
    ledger.set_cap("fin-explicit", 0.10)
    ok, _left = ledger.reserve("fin-explicit", "tu-held", 0.04)
    assert ok
    ok, _left = ledger.reserve("fin-explicit", "tu-settled", 0.02)
    assert ok
    ledger.settle("fin-explicit", "tu-settled", True, False)
    events.clear()
    traces = _CapturingTraceStore()
    commits_payload = [{"sentinel": 1}]
    blocked_payload = [{"sentinel": "blocked"}]
    outcome = _real_outcome(
        unsettled=[UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-held")]
    )
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="fin-explicit",
        user_id="alice",
        cap_usdc=0.10,
        outcome=outcome,
        commits_payload=commits_payload,
        blocked_payload=blocked_payload,
    )
    # Release-before-remaining order and settled spend are unchanged in
    # the explicit-payload shape: held 0.04 released, settled 0.02 spent.
    assert spend == pytest.approx(0.02)
    assert events == [
        ("settle", "fin-explicit", "tu-held", False, True),
        ("remaining", "fin-explicit"),
    ]
    assert len(traces.records) == 1
    trace = traces.records[0]
    # Verbatim, not recomputed from the outcome, same objects passed in.
    assert trace["commits"] == [{"sentinel": 1}]
    assert trace["commits"] is commits_payload
    assert trace["blocked"] == [{"sentinel": "blocked"}]
    assert trace["blocked"] is blocked_payload
    assert trace["spend_total_usdc"] == pytest.approx(0.02)


def test_finalize_turn_explicit_empty_payloads_not_recomputed():
    ledger = _settled_ledger("fin-empty")
    traces = _CapturingTraceStore()
    commits_payload: list = []
    blocked_payload: list = []
    outcome = _real_outcome()
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="fin-empty",
        user_id="alice",
        cap_usdc=0.09,
        outcome=outcome,
        commits_payload=commits_payload,
        blocked_payload=blocked_payload,
    )
    assert spend == pytest.approx(0.03)
    assert len(traces.records) == 1
    trace = traces.records[0]
    # Explicit [] wins over the outcome's non-empty commits/blocked:
    # selection is `is not None`, never truthiness.
    assert trace["commits"] == []
    assert trace["commits"] is commits_payload
    assert trace["blocked"] == []
    assert trace["blocked"] is blocked_payload
    assert trace["spend_total_usdc"] == pytest.approx(0.03)


def test_finalize_turn_omitted_payloads_computed_from_outcome(caplog):
    ledger = _settled_ledger("fin-omitted")
    traces = _CapturingTraceStore()
    outcome = _real_outcome()
    dict_commit = outcome.commits[0]
    with caplog.at_level(logging.WARNING, logger="buyer_api.traces"):
        spend = _finalize_turn(
            ledger,
            traces,
            task_id="fin-omitted",
            user_id="alice",
            cap_usdc=0.09,
            outcome=outcome,
        )
    assert spend == pytest.approx(0.03)
    # A trace was recorded (the fallback mapping ran on the real
    # commits) and nothing faulted into the swallow path.
    assert len(traces.records) == 1
    trace = traces.records[0]
    assert trace["commits"] == [_DICT_COMMIT, _MODEL_COMMIT_DUMP]
    # Dict commits are copied by _commit_payload, not aliased.
    assert trace["commits"][0] == dict_commit
    assert trace["commits"][0] is not dict_commit
    assert trace["blocked"] == [_OUTCOME_BLOCKED]
    assert trace["blocked"] is not outcome.blocked
    assert trace["spend_total_usdc"] == pytest.approx(0.03)
    messages = [r.getMessage() for r in caplog.records if r.name == "buyer_api.traces"]
    assert messages == []


def test_finalize_turn_only_commits_payload_passed_blocked_computed():
    ledger = _settled_ledger("fin-mixed-c")
    traces = _CapturingTraceStore()
    commits_payload = [{"sentinel": 1}]
    outcome = _real_outcome()
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="fin-mixed-c",
        user_id="alice",
        cap_usdc=0.09,
        outcome=outcome,
        commits_payload=commits_payload,
    )
    assert spend == pytest.approx(0.03)
    assert len(traces.records) == 1
    trace = traces.records[0]
    assert trace["commits"] == [{"sentinel": 1}]
    assert trace["commits"] is commits_payload
    # Omitted blocked_payload computes from the outcome.
    assert trace["blocked"] == [_OUTCOME_BLOCKED]
    assert trace["blocked"] is not outcome.blocked
    assert trace["spend_total_usdc"] == pytest.approx(0.03)


def test_finalize_turn_only_blocked_payload_passed_commits_computed():
    ledger = _settled_ledger("fin-mixed-b")
    traces = _CapturingTraceStore()
    blocked_payload = [{"sentinel": "blocked"}]
    outcome = _real_outcome()
    dict_commit = outcome.commits[0]
    spend = _finalize_turn(
        ledger,
        traces,
        task_id="fin-mixed-b",
        user_id="alice",
        cap_usdc=0.09,
        outcome=outcome,
        blocked_payload=blocked_payload,
    )
    assert spend == pytest.approx(0.03)
    assert len(traces.records) == 1
    trace = traces.records[0]
    assert trace["blocked"] == [{"sentinel": "blocked"}]
    assert trace["blocked"] is blocked_payload
    # Omitted commits_payload computes via _commit_payload per commit.
    assert trace["commits"] == [_DICT_COMMIT, _MODEL_COMMIT_DUMP]
    assert trace["commits"][0] == dict_commit
    assert trace["commits"][0] is not dict_commit
    assert trace["spend_total_usdc"] == pytest.approx(0.03)
