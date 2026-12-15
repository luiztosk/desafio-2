"""Async chat-task worker tests (Plan 63 S3, claim-once execution).

Package supplement only: no ``features/**`` binding is touched
(ACC-091..096 stay PROPOSED). Fake seams only — a counting runner
simulating the model loop, in-memory stores/ledger, deterministic
clocks. No live AWS, LLM, boto3 resource, or strands agent runs.
"""

import copy
import inspect
import json
import logging
import os
import subprocess
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import buyer_api.worker as worker_module
from buyer_api.main import _finalize_turn, _poll_body
from buyer_api.stores import InMemorySessionStore, SessionVersionConflict
from buyer_api.tasks import InMemoryTaskStore
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import StrandsTurnRunner, TurnOutcome, UnsettledReservation
from buyer_api.worker import (
    TURN_DEADLINE_SECONDS,
    VISIBILITY_TIMEOUT_SECONDS,
    WORKER_TIMEOUT_SECONDS,
    ChatTaskWorker,
    _build_default_worker,
    _ensure_seller_address_loaded,
    _release_all_reservations,
    _spend,
    handler,
)
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

T0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
T0_ISO = T0.isoformat()
EARLY_ISO = "2026-12-14T11:00:00+00:00"
REPO_ROOT = Path(__file__).resolve().parents[3]
WORKER_APP = REPO_ROOT / "infra" / "runtime" / "buyer-worker" / "app.py"
COMMIT_DICT = {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}
FINAL_STATE = {"product_id": "fone-xyz", "locked_store": "libre_store", "coupon_code": "PRIMEIRA30"}
BLOCKED_BUGET = {"blocked": "budget", "tool": "shipping_quotes", "required": 0.02, "remaining": 0.0}


class FakeClock:
    """Manual wall/monotonic clocks; nothing advances unless a test says so."""

    def __init__(self) -> None:
        self._now = T0
        self._mono = 1000.0

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._mono

    def set_now(self, value: datetime) -> None:
        self._now = value

    def advance_mono(self, seconds: float) -> None:
        self._mono += seconds


class CountingLedger(InMemoryLedger):
    def __init__(self) -> None:
        super().__init__()
        self.set_cap_calls: list[tuple[str, float]] = []

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class FakeRunner:
    """Counting runner: paid-tool settle, unsettled hold, state mutation."""

    def __init__(
        self,
        *,
        clock: FakeClock | None = None,
        status: str = "completed",
        settle: float = 0.02,
        unsettled: float = 0.0,
        advance: float = 0.0,
        error: Exception | None = None,
        during=None,
        text: str | None = "assistant result",
        clarification: str | None = None,
        commits=None,
        blocked=None,
    ) -> None:
        self.clock = clock
        self.status = status
        self.settle_amount = settle
        self.unsettled_amount = unsettled
        self.advance = advance
        self.error = error
        self.during = during
        self.text = text
        self.clarification = clarification
        self.commits = (
            [OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30")]
            if commits is None
            else commits
        )
        self.blocked = [dict(BLOCKED_BUGET)] if blocked is None else blocked
        self.calls = 0
        self.requests: list = []
        self.paid_calls: list[tuple[str, str]] = []
        self.initial_agent_state: dict | None = None
        self.initial_invocation: dict | None = None
        self.initial_settings = None

    def run(self, request):
        self.calls += 1
        self.requests.append(request)
        self.initial_agent_state = copy.deepcopy(dict(request.agent_state))
        self.initial_invocation = copy.deepcopy(request.invocation_state)
        self.initial_settings = copy.deepcopy(request.settings_snapshot)
        self.paid_calls.append((request.task_id, "tu-paid-1"))
        if self.settle_amount:
            ok, _left = request.ledger.reserve(request.task_id, "tu-paid-1", self.settle_amount)
            assert ok
            request.ledger.settle(request.task_id, "tu-paid-1", True, False)
        held: list[UnsettledReservation] = []
        if self.unsettled_amount:
            ok, _left = request.ledger.reserve(
                request.task_id, "tu-held", self.unsettled_amount
            )
            assert ok
            held = [UnsettledReservation(tool="shipping_quotes", tool_use_id="tu-held")]
        request.agent_state.update(FINAL_STATE)
        if self.during is not None:
            self.during(request)
        if self.advance and self.clock is not None:
            self.clock.advance_mono(self.advance)
        if self.error is not None:
            raise self.error
        return TurnOutcome(
            status=self.status,
            text=self.text,
            clarification=self.clarification,
            commits=list(self.commits),
            blocked=list(self.blocked),
            unsettled=held,
        )


class TaskStoreWrapper:
    """Delegating task-store wrapper; subclasses break one method."""

    def __init__(self, inner: InMemoryTaskStore) -> None:
        self.inner = inner

    def create(self, record):
        return self.inner.create(record)

    def get(self, task_id):
        return self.inner.get(task_id)

    def claim(self, task_id, *, now_iso, stale_before_iso):
        return self.inner.claim(task_id, now_iso=now_iso, stale_before_iso=stale_before_iso)

    def complete(self, task_id, **kwargs):
        return self.inner.complete(task_id, **kwargs)

    def fail(self, task_id, **kwargs):
        return self.inner.fail(task_id, **kwargs)


class GetBoomTasks(TaskStoreWrapper):
    def get(self, task_id):
        raise RuntimeError("secret-get-boom")


class ClaimBoomTasks(TaskStoreWrapper):
    def __init__(self, inner: InMemoryTaskStore) -> None:
        super().__init__(inner)
        self.fail_calls = []

    def fail(self, task_id, **kwargs):
        self.fail_calls.append((task_id, kwargs))
        return self.inner.fail(task_id, **kwargs)

    def claim(self, task_id, *, now_iso, stale_before_iso):
        raise RuntimeError("secret-claim-boom")


class QueuedClaimTasks(TaskStoreWrapper):
    def claim(self, task_id, *, now_iso, stale_before_iso):
        return "queued"


class SessionStoreWrapper:
    def __init__(self, inner: InMemorySessionStore) -> None:
        self.inner = inner

    def create(self, owner_sub):
        return self.inner.create(owner_sub)

    def get(self, session_id):
        return self.inner.get(session_id)

    def save(self, record):
        return self.inner.save(record)

    def list_by_owner(self, owner_sub, *, limit):
        return self.inner.list_by_owner(owner_sub, limit=limit)


class ConflictOnceSessions(SessionStoreWrapper):
    def __init__(self, inner: InMemorySessionStore) -> None:
        super().__init__(inner)
        self.save_calls = 0

    def save(self, record):
        self.save_calls += 1
        if self.save_calls == 1:
            raise SessionVersionConflict("stale session version")
        return self.inner.save(record)


class BoomSaveSessions(SessionStoreWrapper):
    def save(self, record):
        raise RuntimeError("secret-save-boom")


class MissingClaimTasks(TaskStoreWrapper):
    def claim(self, task_id, *, now_iso, stale_before_iso):
        return "missing"


class FailBoomTasks(TaskStoreWrapper):
    def fail(self, task_id, **kwargs):
        raise RuntimeError("secret-fail-boom")


class CompleteBoomTasks(TaskStoreWrapper):
    def complete(self, task_id, **kwargs):
        raise RuntimeError("secret-complete-boom")


class GetCountTasks(TaskStoreWrapper):
    """First ``get`` delegates; later gets raise or return None."""

    def __init__(self, inner: InMemoryTaskStore, mode: str) -> None:
        super().__init__(inner)
        self.mode = mode
        self.get_calls = 0

    def get(self, task_id):
        self.get_calls += 1
        if self.get_calls == 1:
            return self.inner.get(task_id)
        if self.mode == "raise":
            raise RuntimeError("secret-reread-boom")
        return None


class DoubleConflictSessions(SessionStoreWrapper):
    def save(self, record):
        raise SessionVersionConflict("stale session version")


class ReloadFaultSessions(SessionStoreWrapper):
    """First save conflicts; the reload ``get`` then raises or is None."""

    def __init__(self, inner: InMemorySessionStore, mode: str) -> None:
        super().__init__(inner)
        self.mode = mode
        self.save_calls = 0
        self.get_calls = 0

    def save(self, record):
        self.save_calls += 1
        if self.save_calls == 1:
            raise SessionVersionConflict("stale session version")
        return self.inner.save(record)

    def get(self, session_id):
        self.get_calls += 1
        if self.get_calls == 1:
            return self.inner.get(session_id)
        if self.mode == "raise":
            raise RuntimeError("secret-reload-boom")
        return None


class ExplodingTraces:
    def record(self, trace):
        raise RuntimeError("secret-trace-boom")

    def list_traces(self, *, user_id, limit, session_id=None):
        return []


def make_stack(
    *,
    runner=None,
    clock=None,
    tasks=None,
    sessions=None,
    ledger=None,
    traces=None,
    finalize_turn=None,
):
    clock = clock or FakeClock()
    ledger = ledger or CountingLedger()
    tasks = tasks or InMemoryTaskStore()
    sessions = sessions or InMemorySessionStore()
    traces = traces or InMemoryTraceStore()
    runner = runner or FakeRunner(clock=clock)
    worker = ChatTaskWorker(
        task_store=tasks,
        session_store=sessions,
        ledger=ledger,
        trace_store=traces,
        turn_runner=runner,
        finalize_turn=finalize_turn,
        now_fn=clock.now,
        monotonic_fn=clock.monotonic,
    )
    return SimpleNamespace(
        worker=worker,
        clock=clock,
        runner=runner,
        tasks=tasks,
        sessions=sessions,
        ledger=ledger,
        traces=traces,
    )


def seed(
    stack,
    *,
    task_id: str = "task-1",
    owner: str = "user-a",
    session_owner: str | None = None,
    with_session: bool = True,
    cap: float = 0.10,
    message: str = "buy the phone",
):
    session = None
    if with_session:
        session = stack.sessions.create(session_owner or owner)
        session_id = session.session_id
        session_version = session.version
    else:
        session_id = "missing-session"
        session_version = 0
    initial_state = {"product_id": "initial-product", "locked_store": None, "coupon_code": None}
    invocation = {
        "user_id": owner,
        "task_id": task_id,
        "user_postal_code": "11111-111",
        "shipping_method": "express",
        "customer_profile": {"tier": ["gold"]},
        "usage_limits": {"remaining_credits": 777},
    }
    snapshot = {
        "postal_code": "11111-111",
        "shipping_method": "express",
        "customer_profile": {"tier": ["gold"]},
        "per_turn_spending_usdc": cap,
    }
    stack.tasks.create(
        {
            "task_id": task_id,
            "user_id": owner,
            "session_id": session_id,
            "created_at": T0_ISO,
            "updated_at": T0_ISO,
            "cap_usdc": cap,
            "message": message,
            "invocation_state": copy.deepcopy(invocation),
            "settings_snapshot": copy.deepcopy(snapshot),
            "agent_state": copy.deepcopy(initial_state),
            "session_version": session_version,
        }
    )
    # Simulate S1: cap is set at enqueue, never by the worker.
    stack.ledger.set_cap(task_id, cap)
    stack.ledger.set_cap_calls.clear()
    return SimpleNamespace(
        task_id=task_id,
        session_id=session_id,
        session=session,
        session_version=session_version,
        initial_state=initial_state,
        invocation=invocation,
        snapshot=snapshot,
        cap=cap,
        message=message,
    )


def evt(task_id: str) -> dict:
    return {"Records": [{"body": json.dumps({"task_id": task_id})}]}


def all_traces(stack) -> list[dict]:
    return stack.traces.list_traces(user_id=None, limit=20)


def seeded_standing(stack, seeded) -> None:
    """One settled spend (0.03) plus one standing reservation (0.02)."""
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-settled", 0.03)
    assert ok
    stack.ledger.settle(seeded.task_id, "tu-settled", True, False)
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-standing", 0.02)
    assert ok


def claim_at_t0(stack, seeded) -> None:
    result = stack.tasks.claim(
        seeded.task_id, now_iso=T0_ISO, stale_before_iso=EARLY_ISO
    )
    assert result == "claimed"


# ---------------------------------------------------------------------------
# Constants / structural pins
# ---------------------------------------------------------------------------
def test_worker_constants_pinned():
    assert WORKER_TIMEOUT_SECONDS == 600 and type(WORKER_TIMEOUT_SECONDS) is int
    assert VISIBILITY_TIMEOUT_SECONDS == 660 and type(VISIBILITY_TIMEOUT_SECONDS) is int
    assert worker_module.STALE_AFTER_SECONDS == 720
    assert TURN_DEADLINE_SECONDS == 240.0 and type(TURN_DEADLINE_SECONDS) is float


def test_worker_constructor_has_no_settings_store_dependency():
    params = inspect.signature(ChatTaskWorker.__init__).parameters
    assert "settings_store" not in params
    stack = make_stack()
    assert not hasattr(stack.worker, "settings_store")
    assert stack.worker.deadline_seconds == 240.0
    assert stack.worker.stale_after_seconds == 720


# ---------------------------------------------------------------------------
# Happy path: completed + clarification variants
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "status,clarification",
    [("completed", None), ("clarification", "Which one?")],
)
def test_happy_completes_task_trace_session_and_releases(status, clarification):
    runner = FakeRunner(status=status, clarification=clarification, unsettled=0.01)
    stack = make_stack(runner=runner)
    seeded = seed(stack)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result == {
        "status": "ok",
        "record_count": 1,
        "results": [{"task_id": seeded.task_id, "status": "completed"}],
    }
    assert runner.calls == 1
    assert runner.paid_calls == [(seeded.task_id, "tu-paid-1")]
    assert stack.ledger.set_cap_calls == []

    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "completed"
    assert task["outcome"] == {
        "text": "assistant result",
        "clarification": clarification,
        "commits": [COMMIT_DICT],
        "blocked": [BLOCKED_BUGET],
        "status": status,
    }
    assert task["agent_state_final"] == FINAL_STATE
    assert task["agent_state"] == seeded.initial_state
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert task["finished_at"] == T0_ISO

    traces = all_traces(stack)
    assert len(traces) == 1
    trace = traces[0]
    assert trace["task_id"] == seeded.task_id
    assert trace["user_id"] == "user-a"
    assert trace["status"] == status
    assert trace["cap_usdc"] == pytest.approx(0.10)
    assert trace["spend_total_usdc"] == pytest.approx(0.02)
    assert trace["commits"] == [COMMIT_DICT]
    assert trace["blocked"] == [BLOCKED_BUGET]
    assert set(trace) == {
        "task_id", "user_id", "session_id", "created_at", "status",
        "cap_usdc", "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    assert trace["session_id"] == seeded.session_id
    assert trace["tool_calls"] == []

    # Unsettled reservation released by finalize; settled spend stands.
    assert stack.ledger.remaining(seeded.task_id) == pytest.approx(0.08)
    assert stack.ledger._reservations[seeded.task_id] == {}

    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.session_version + 1
    assert session.agent_state == FINAL_STATE
    assert session.history == [
        {"role": "user", "content": "buy the phone"},
        {
            "role": "assistant",
            "content": "assistant result",
            "status": status,
            "clarification": clarification,
            "task_id": seeded.task_id,
            "commits": [COMMIT_DICT],
            "blocked": [BLOCKED_BUGET],
        },
    ]

    # S1 poll fidelity depends on the stored outcome.status carriage.
    poll = _poll_body(task)
    assert poll["status"] == status
    assert poll["task_status"] == "completed"


def test_happy_dict_body_tolerated():
    stack = make_stack()
    seeded = seed(stack)
    result = stack.worker.handle(
        {"Records": [{"body": {"task_id": seeded.task_id}}]}, None
    )
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]


def test_snapshot_carriage_comes_from_task_record_only(monkeypatch):
    monkeypatch.setenv("POSTAL_CODE", "99999-999")
    monkeypatch.setenv("SELLER_API_URL", "http://unexpected.example")
    stack = make_stack()
    seeded = seed(stack)

    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"][0]["status"] == "completed"

    runner = stack.runner
    assert runner.initial_invocation == seeded.invocation
    assert runner.initial_agent_state == seeded.initial_state
    settings = runner.initial_settings
    assert settings.postal_code == "11111-111"
    assert settings.shipping_method == "express"
    assert settings.customer_profile == {"tier": ["gold"]}
    assert settings.per_turn_spending_usdc == pytest.approx(seeded.cap)

    request = runner.requests[0]
    assert request.task_id == seeded.task_id
    assert request.session_id == seeded.session_id
    assert request.user_id == "user-a"
    assert request.message == seeded.message
    assert request.ledger is stack.ledger
    # Cap came from the task (0.10), not any default: spend math anchored there.
    assert all_traces(stack)[0]["cap_usdc"] == pytest.approx(0.10)


def test_finalize_returning_none_recomputes_spend():
    stack = make_stack(finalize_turn=lambda *a, **k: None)
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    task = stack.tasks.get(seeded.task_id)
    assert task["spend_total_usdc"] == pytest.approx(0.02)


# ---------------------------------------------------------------------------
# Claim-once: double delivery, defensive queued, stale boundaries
# ---------------------------------------------------------------------------
def test_double_delivery_executes_exactly_once():
    stack = make_stack(runner=FakeRunner(unsettled=0.01))
    seeded = seed(stack)
    first = stack.worker.handle(evt(seeded.task_id), None)
    assert first["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    session_after_first = stack.sessions.get(seeded.session_id)
    assert session_after_first.version == seeded.session_version + 1

    second = stack.worker.handle(evt(seeded.task_id), None)
    assert second["results"] == [{"task_id": seeded.task_id, "status": "terminal"}]
    assert stack.runner.calls == 1
    assert stack.runner.paid_calls == [(seeded.task_id, "tu-paid-1")]
    assert len(all_traces(stack)) == 1
    session_after_second = stack.sessions.get(seeded.session_id)
    assert session_after_second.version == session_after_first.version
    assert session_after_second.history == session_after_first.history
    assert session_after_second.agent_state == session_after_first.agent_state


def test_claim_returning_queued_is_defensive_ack():
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=QueuedClaimTasks(inner))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [
        {"task_id": seeded.task_id, "status": "already_running"}
    ]
    assert stack.runner.calls == 0
    assert all_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "queued"


def test_stale_reap_at_exactly_720_seconds():
    stack = make_stack()
    seeded = seed(stack)
    seeded_standing(stack, seeded)
    claim_at_t0(stack, seeded)
    stack.clock.set_now(T0 + timedelta(seconds=720))

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert stack.runner.calls == 0
    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "failed"
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["outcome"]["text"] is None
    assert task["spend_total_usdc"] == pytest.approx(0.03)
    assert stack.ledger._reservations[seeded.task_id] == {}
    assert stack.ledger.remaining(seeded.task_id) == pytest.approx(0.07)
    traces = all_traces(stack)
    assert len(traces) == 1
    assert traces[0]["status"] == "failed"
    assert traces[0]["blocked"] == [{"blocked": "execution_failed"}]
    assert traces[0]["spend_total_usdc"] == pytest.approx(0.03)
    assert traces[0]["cap_usdc"] == pytest.approx(0.10)
    assert traces[0]["session_id"] == seeded.session_id
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


def test_fresh_running_at_719_seconds_is_not_reaped():
    stack = make_stack()
    seeded = seed(stack)
    seeded_standing(stack, seeded)
    claim_at_t0(stack, seeded)
    stack.clock.set_now(T0 + timedelta(seconds=719))

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [
        {"task_id": seeded.task_id, "status": "already_running"}
    ]
    assert stack.runner.calls == 0
    assert all_traces(stack) == []
    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "running"
    assert "tu-standing" in stack.ledger._reservations[seeded.task_id]
    assert stack.ledger.remaining(seeded.task_id) == pytest.approx(0.05)


# ---------------------------------------------------------------------------
# Terminal / missing / malformed / empty
# ---------------------------------------------------------------------------
def test_terminal_completed_redelivery_ack_no_run():
    stack = make_stack()
    seeded = seed(stack)
    claim_at_t0(stack, seeded)
    assert stack.tasks.complete(
        seeded.task_id,
        expected_started_at=T0_ISO,
        outcome={"text": "done", "clarification": None, "commits": [], "blocked": [], "status": "completed"},
        agent_state_final=dict(seeded.initial_state),
        spend_total_usdc=0.0,
        finished_at=T0_ISO,
    )
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "terminal"}]
    assert stack.runner.calls == 0
    assert all_traces(stack) == []


def test_unknown_task_missing_ack_no_run():
    stack = make_stack()
    result = stack.worker.handle(evt("no-such-task"), None)
    assert result == {
        "status": "ok",
        "record_count": 1,
        "results": [{"task_id": "no-such-task", "status": "missing"}],
    }
    assert stack.runner.calls == 0
    assert all_traces(stack) == []


@pytest.mark.parametrize(
    "record",
    [
        {"body": "not-json"},
        {"body": json.dumps({"other": 1})},
        {"body": json.dumps({"task_id": ""})},
        {"body": {"task_id": 42}},
        {"no_body": True},
        "a-string-record",
    ],
)
def test_malformed_record_skipped(record):
    stack = make_stack()
    result = stack.worker.handle({"Records": [record]}, None)
    assert result == {
        "status": "ok",
        "record_count": 1,
        "results": [{"task_id": None, "status": "skipped"}],
    }
    assert stack.runner.calls == 0


@pytest.mark.parametrize("event", [{}, {"Records": []}, {"Records": None}, None, []])
def test_empty_event_ok_zero(event):
    stack = make_stack()
    assert stack.worker.handle(event, None) == {
        "status": "ok",
        "record_count": 0,
        "results": [],
    }


def test_get_fault_task_unavailable_no_raise_no_leak():
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=GetBoomTasks(inner))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [
        {"task_id": seeded.task_id, "status": "task_unavailable"}
    ]
    assert "secret-get-boom" not in repr(result)
    assert stack.runner.calls == 0
    assert all_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "queued"


# ---------------------------------------------------------------------------
# Runner exception, claim fault, session restore failures
# ---------------------------------------------------------------------------
def test_runner_exception_after_settle_and_reserve_fails_clean():
    runner = FakeRunner(
        unsettled=0.01, error=RuntimeError("secret-runner-boom")
    )
    stack = make_stack(runner=runner)
    seeded = seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["status"] == "ok"
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert "secret-runner-boom" not in repr(result)
    assert runner.calls == 1
    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "failed"
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert stack.ledger._reservations[seeded.task_id] == {}
    assert stack.ledger.remaining(seeded.task_id) == pytest.approx(0.08)
    traces = all_traces(stack)
    assert len(traces) == 1
    assert traces[0]["status"] == "failed"
    assert traces[0]["blocked"] == [{"blocked": "execution_failed"}]
    assert traces[0]["spend_total_usdc"] == pytest.approx(0.02)
    assert traces[0]["commits"] == []
    after = stack.sessions.get(seeded.session_id)
    assert after.version == before.version
    assert after.history == before.history
    assert after.agent_state == before.agent_state


def test_claim_fault_from_queued_raises_without_leak_or_fail(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    tasks = ClaimBoomTasks(inner)
    stack = make_stack(tasks=tasks)
    seeded = seed(stack)
    seeded_standing(stack, seeded)

    with pytest.raises(RuntimeError, match="secret-claim-boom"):
        stack.worker.handle(evt(seeded.task_id), None)

    assert [r.getMessage() for r in caplog.records] == ["chat task claim failed"]
    assert "secret-claim-boom" not in caplog.text
    assert stack.runner.calls == 0
    assert tasks.fail_calls == []
    task = inner.get(seeded.task_id)
    assert task["status"] == "queued"
    assert set(stack.ledger._reservations[seeded.task_id]) == {"tu-standing"}
    assert all_traces(stack) == []


def test_claim_fault_from_fresh_running_raises_without_fail(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    tasks = ClaimBoomTasks(inner)
    stack = make_stack(tasks=tasks)
    seeded = seed(stack)
    seeded_standing(stack, seeded)
    assert (
        inner.claim(seeded.task_id, now_iso=T0_ISO, stale_before_iso=EARLY_ISO)
        == "claimed"
    )
    # Clock stays at T0: the pre-read running task is fresh.
    with pytest.raises(RuntimeError, match="secret-claim-boom"):
        stack.worker.handle(evt(seeded.task_id), None)

    assert [r.getMessage() for r in caplog.records] == ["chat task claim failed"]
    assert "secret-claim-boom" not in caplog.text
    assert stack.runner.calls == 0
    assert tasks.fail_calls == []
    task = inner.get(seeded.task_id)
    assert task["status"] == "running"
    assert task["started_at"] == T0_ISO
    assert "tu-standing" in stack.ledger._reservations[seeded.task_id]
    assert all_traces(stack) == []


def test_session_missing_fails_execution_without_runner():
    stack = make_stack()
    seeded = seed(stack, with_session=False)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert stack.runner.calls == 0
    task = stack.tasks.get(seeded.task_id)
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["spend_total_usdc"] == pytest.approx(0.0)
    traces = all_traces(stack)
    assert len(traces) == 1 and traces[0]["status"] == "failed"
    assert traces[0]["session_id"] == seeded.session_id == "missing-session"


def test_session_foreign_owner_fails_execution_without_runner():
    stack = make_stack()
    seeded = seed(stack, session_owner="user-b")
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert stack.runner.calls == 0
    assert stack.tasks.get(seeded.task_id)["status"] == "failed"
    assert len(all_traces(stack)) == 1
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


def test_session_get_fault_fails_execution_without_runner():
    class GetBoomSessions(SessionStoreWrapper):
        def get(self, session_id):
            raise RuntimeError("secret-session-get")

    inner_sessions = InMemorySessionStore()
    stack = make_stack(sessions=GetBoomSessions(inner_sessions))
    # Seed through the inner store so creation does not hit the boom get.
    stack.sessions = stack.sessions  # wrapper kept; seed uses create only
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert "secret-session-get" not in repr(result)
    assert stack.runner.calls == 0
    assert stack.tasks.get(seeded.task_id)["status"] == "failed"


# ---------------------------------------------------------------------------
# Deadline boundaries
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("advance,expected_status,blocked", [(241, "failed", [{"blocked": "deadline"}]), (240, "completed", None)])
def test_deadline_boundary(advance, expected_status, blocked):
    clock = FakeClock()
    runner = FakeRunner(clock=clock, unsettled=0.01, advance=advance)
    stack = make_stack(runner=runner, clock=clock)
    seeded = seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": expected_status}]
    assert runner.calls == 1
    task = stack.tasks.get(seeded.task_id)
    traces = all_traces(stack)
    assert stack.ledger._reservations[seeded.task_id] == {}
    if expected_status == "failed":
        assert task["status"] == "failed"
        assert task["outcome"]["blocked"] == blocked
        assert task["spend_total_usdc"] == pytest.approx(0.02)
        assert len(traces) == 1
        assert traces[0]["status"] == "failed"
        assert traces[0]["blocked"] == blocked
        assert traces[0]["spend_total_usdc"] == pytest.approx(0.02)
        after = stack.sessions.get(seeded.session_id)
        assert after.version == before.version
        assert after.history == before.history
        assert after.agent_state == before.agent_state
    else:
        assert task["status"] == "completed"
        assert traces[0]["status"] == "completed"


# ---------------------------------------------------------------------------
# Wrong-token discard, anchor mismatch, session-save retry/discard
# ---------------------------------------------------------------------------
def test_wrong_token_complete_discarded_session_not_saved():
    reaper_outcome = {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [{"blocked": "reaped"}],
    }

    def reap(request):
        fresh = stack.tasks.get(request.task_id)
        assert stack.tasks.fail(
            request.task_id,
            blocked_entry={"blocked": "reaped"},
            spend_total_usdc=0.007,
            finished_at=T0_ISO,
            expected_started_at=fresh["started_at"],
        )

    runner = FakeRunner(during=reap)
    stack = make_stack(runner=runner)
    seeded = seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "discarded"}]
    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "failed"
    assert task["outcome"] == reaper_outcome
    assert task["spend_total_usdc"] == pytest.approx(0.007)
    assert "agent_state_final" not in task
    after = stack.sessions.get(seeded.session_id)
    assert after.version == before.version
    assert after.history == before.history
    assert after.agent_state == before.agent_state


def test_anchor_mismatch_completes_task_without_session_save():
    stack = make_stack()
    seeded = seed(stack)
    bumped = stack.sessions.get(seeded.session_id)
    stack.sessions.save(bumped)
    assert stack.sessions.get(seeded.session_id).version == seeded.session_version + 1

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert stack.runner.calls == 1
    assert stack.tasks.get(seeded.task_id)["status"] == "completed"
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.session_version + 1
    assert session.history == []
    assert session.agent_state == seeded.session.agent_state


def test_session_save_conflict_reloads_and_retries_once():
    inner = InMemorySessionStore()
    wrapper = ConflictOnceSessions(inner)
    stack = make_stack(sessions=wrapper)
    seeded = seed(stack)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert wrapper.save_calls == 2
    session = inner.get(seeded.session_id)
    assert session.version == seeded.session_version + 1
    assert session.agent_state == FINAL_STATE
    assert [entry["role"] for entry in session.history] == ["user", "assistant"]
    assert session.history[1]["task_id"] == seeded.task_id


def test_session_save_other_fault_discards_writeback_only():
    inner = InMemorySessionStore()
    stack = make_stack(sessions=BoomSaveSessions(inner))
    seeded = seed(stack)

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert "secret-save-boom" not in repr(result)
    assert stack.tasks.get(seeded.task_id)["status"] == "completed"
    session = inner.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


def test_failed_trace_fault_swallowed_on_runner_exception():
    runner = FakeRunner(error=RuntimeError("secret-runner-boom"))
    stack = make_stack(runner=runner, traces=ExplodingTraces())
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert stack.tasks.get(seeded.task_id)["status"] == "failed"


# ---------------------------------------------------------------------------
# Reservation enumeration helpers (all documented sources)
# ---------------------------------------------------------------------------
def test_release_via_reservation_ids_method():
    settled: list[tuple] = []
    ledger = SimpleNamespace(
        reservation_ids=lambda tid: ["tu-a", "tu-b"],
        settle=lambda *args: settled.append(args),
    )
    _release_all_reservations(ledger, "task-x")
    assert settled == [
        ("task-x", "tu-a", False, True),
        ("task-x", "tu-b", False, True),
    ]


def test_release_via_get_item_seam():
    settled: list[tuple] = []
    ledger = SimpleNamespace(
        _get_item=lambda tid: {"reservations": {"tu-d1": 0.01, "tu-d2": 0.02}},
        settle=lambda *args: settled.append(args),
    )
    _release_all_reservations(ledger, "task-d")
    assert settled == [
        ("task-d", "tu-d1", False, True),
        ("task-d", "tu-d2", False, True),
    ]


def test_release_via_table_seam():
    settled: list[tuple] = []
    seen: list[dict] = []

    class FakeTable:
        def get_item(self, *, Key, ConsistentRead):
            seen.append(Key)
            assert ConsistentRead is True
            return {"Item": {"reservations": {"tu-t1": 0.03}}}

    ledger = SimpleNamespace(
        _table=FakeTable(), settle=lambda *args: settled.append(args)
    )
    _release_all_reservations(ledger, "task-t")
    assert seen == [{"pk": "TASK#task-t", "sk": "LEDGER"}]
    assert settled == [("task-t", "tu-t1", False, True)]


def test_release_no_source_no_calls_and_spend_fallback():
    settled: list[tuple] = []
    ledger = SimpleNamespace(settle=lambda *args: settled.append(args))
    _release_all_reservations(ledger, "task-none")
    assert settled == []

    def boom_remaining(task_id):
        raise RuntimeError("secret-remaining")

    assert _spend(0.10, SimpleNamespace(remaining=boom_remaining), "task-x") == 0.0
    memory = InMemoryLedger()
    memory.set_cap("task-s", 0.10)
    memory.reserve("task-s", "tu-1", 0.04)
    memory.settle("task-s", "tu-1", True, False)
    assert _spend(0.10, memory, "task-s") == pytest.approx(0.04)


# ---------------------------------------------------------------------------
# Import-light pin (fresh interpreter)
# ---------------------------------------------------------------------------
def test_worker_import_is_light_in_fresh_interpreter():
    code = (
        "import sys, buyer_api.worker as w;"
        "assert 'strands' not in sys.modules;"
        "assert 'buyer_api.main' not in sys.modules;"
        "assert 'buyer_api.signer' not in sys.modules;"
        "assert 'buyer_api.paid' not in sys.modules;"
        "assert 'buyer_api.tools' not in sys.modules;"
        "assert 'buyer_api.turn_runner' not in sys.modules;"
        "assert 'boto3' not in sys.modules;"
        "assert w._DEFAULT_WORKER is None"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr


# ---------------------------------------------------------------------------
# Production default builder + seller loader
# ---------------------------------------------------------------------------
def test_build_default_worker_memory_with_seller_set():
    worker = _build_default_worker(environ={"SELLER_ADDRESS": "0xabc"})
    assert isinstance(worker, ChatTaskWorker)
    assert isinstance(worker.task_store, InMemoryTaskStore)
    assert isinstance(worker.session_store, InMemorySessionStore)
    assert isinstance(worker.ledger, InMemoryLedger)
    assert isinstance(worker.trace_store, InMemoryTraceStore)
    assert isinstance(worker.turn_runner, StrandsTurnRunner)
    assert worker.finalize_turn is _finalize_turn


def test_build_default_worker_without_seller_env_raises_pinned():
    with pytest.raises(RuntimeError) as caught:
        _build_default_worker(environ={})
    assert str(caught.value) == (
        "SELLER_ADDRESS unset and SELLER_ADDRESS_SECRET_ARN unset"
    )


class FakeSecretClient:
    def __init__(self) -> None:
        self.secret_ids: list[str] = []

    def get_secret_value(self, *, SecretId):
        self.secret_ids.append(SecretId)
        return {"SecretString": "0xfromsecret"}


def install_fake_boto3(monkeypatch, client_calls: list):
    client = FakeSecretClient()
    module = types.ModuleType("boto3")

    def fake_client(*args, **kwargs):
        client_calls.append((args, kwargs))
        return client

    module.client = fake_client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", module)
    return client


def test_seller_loader_arn_fetch_sets_environ_dict(monkeypatch):
    client_calls: list = []
    client = install_fake_boto3(monkeypatch, client_calls)
    environ = {"SELLER_ADDRESS_SECRET_ARN": "arn:secret:1"}
    worker = _build_default_worker(environ=environ)
    assert isinstance(worker, ChatTaskWorker)
    assert environ["SELLER_ADDRESS"] == "0xfromsecret"
    assert client_calls == [(("secretsmanager",), {})]
    assert client.secret_ids == ["arn:secret:1"]


def test_seller_loader_defaults_to_os_environ(monkeypatch):
    client_calls: list = []
    install_fake_boto3(monkeypatch, client_calls)
    # monkeypatch.delenv(raising=False) on an absent key records no
    # undo entry, so the key the loader itself sets would leak into
    # later tests; save/restore explicitly (absence included).
    had_address = "SELLER_ADDRESS" in os.environ
    saved_address = os.environ.get("SELLER_ADDRESS")
    monkeypatch.delenv("SELLER_ADDRESS", raising=False)
    monkeypatch.setenv("SELLER_ADDRESS_SECRET_ARN", "arn:secret:2")
    try:
        _ensure_seller_address_loaded()
        assert os.environ["SELLER_ADDRESS"] == "0xfromsecret"
        assert client_calls == [(("secretsmanager",), {})]
    finally:
        if had_address:
            os.environ["SELLER_ADDRESS"] = str(saved_address)
        else:
            os.environ.pop("SELLER_ADDRESS", None)


def test_seller_loader_short_circuits_when_address_set(monkeypatch):
    client_calls: list = []
    install_fake_boto3(monkeypatch, client_calls)
    _ensure_seller_address_loaded({"SELLER_ADDRESS": "0xalready"})
    assert client_calls == []


def test_seller_loader_empty_secret_string_raises(monkeypatch):
    class EmptyClient:
        def get_secret_value(self, *, SecretId):
            return {"SecretString": ""}

    module = types.ModuleType("boto3")
    module.client = lambda *a, **k: EmptyClient()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", module)
    with pytest.raises(RuntimeError) as caught:
        _ensure_seller_address_loaded(
            {"SELLER_ADDRESS_SECRET_ARN": "arn:secret:empty"}
        )
    assert "no SecretString" in str(caught.value)


# ---------------------------------------------------------------------------
# Module handler: injection path and default-worker cache path
# ---------------------------------------------------------------------------
class FakeHandleWorker:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def handle(self, event, context=None):
        self.calls.append((event, context))
        return {"status": "sentinel", "count": len(self.calls)}


def test_module_handler_injected_worker_never_builds_default(monkeypatch):
    builds: list[int] = []

    def counting_builder(environ=None):
        builds.append(1)
        raise AssertionError("default builder must not run")

    monkeypatch.setattr(worker_module, "_build_default_worker", counting_builder)
    fake = FakeHandleWorker()
    event = evt("task-any")
    result = handler(event, {"ctx": 1}, worker=fake)
    assert result == {"status": "sentinel", "count": 1}
    assert fake.calls == [(event, {"ctx": 1})]
    assert builds == []


def test_module_handler_builds_default_once_and_caches(monkeypatch):
    builds: list[int] = []
    fake = FakeHandleWorker()

    def counting_builder(environ=None):
        builds.append(1)
        return fake

    monkeypatch.setattr(worker_module, "_build_default_worker", counting_builder)
    monkeypatch.setattr(worker_module, "_DEFAULT_WORKER", None)
    first = handler(evt("task-1"))
    second = handler(evt("task-2"), None)
    assert first == {"status": "sentinel", "count": 1}
    assert second == {"status": "sentinel", "count": 2}
    assert builds == [1]
    assert worker_module._DEFAULT_WORKER is fake


# ---------------------------------------------------------------------------
# Fault branches: claim/fail/complete/finalize/reservation-write surfaces
# ---------------------------------------------------------------------------
def test_claim_returning_missing_acks_missing():
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=MissingClaimTasks(inner))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "missing"}]
    assert stack.runner.calls == 0
    assert all_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "queued"


@pytest.mark.parametrize("mode", ["raise", "none"])
def test_stale_reread_fault_is_task_unavailable(mode):
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=GetCountTasks(inner, mode))
    seeded = seed(stack)
    seeded_standing(stack, seeded)
    assert inner.claim(seeded.task_id, now_iso=T0_ISO, stale_before_iso=EARLY_ISO) == "claimed"
    stack.clock.set_now(T0 + timedelta(seconds=720))

    result = stack.worker.handle(evt(seeded.task_id), None)

    assert result["results"] == [
        {"task_id": seeded.task_id, "status": "task_unavailable"}
    ]
    assert "secret-reread-boom" not in repr(result)
    assert stack.runner.calls == 0
    assert all_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "running"
    assert "tu-standing" in stack.ledger._reservations[seeded.task_id]


def test_finalize_raise_recomputes_spend_and_completes():
    def boom_finalize(*args, **kwargs):
        raise RuntimeError("secret-finalize-boom")

    stack = make_stack(finalize_turn=boom_finalize)
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert "secret-finalize-boom" not in repr(result)
    task = stack.tasks.get(seeded.task_id)
    assert task["status"] == "completed"
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert stack.sessions.get(seeded.session_id).version == seeded.session_version + 1


def test_complete_raise_is_discarded_without_session_save():
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=CompleteBoomTasks(inner))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "discarded"}]
    assert "secret-complete-boom" not in repr(result)
    assert inner.get(seeded.task_id)["status"] == "running"
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


def test_fail_write_fault_still_returns_failed():
    inner = InMemoryTaskStore()
    stack = make_stack(tasks=FailBoomTasks(inner))
    seeded = seed(stack, with_session=False)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert "secret-fail-boom" not in repr(result)
    traces = all_traces(stack)
    assert len(traces) == 1 and traces[0]["status"] == "failed"


def test_session_double_conflict_discards_writeback_only():
    inner = InMemorySessionStore()
    stack = make_stack(sessions=DoubleConflictSessions(inner))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert stack.tasks.get(seeded.task_id)["status"] == "completed"
    session = inner.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


@pytest.mark.parametrize("mode", ["raise", "none"])
def test_session_reload_fault_discards_writeback_only(mode):
    inner = InMemorySessionStore()
    stack = make_stack(sessions=ReloadFaultSessions(inner, mode))
    seeded = seed(stack)
    result = stack.worker.handle(evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert "secret-reload-boom" not in repr(result)
    assert stack.tasks.get(seeded.task_id)["status"] == "completed"
    session = inner.get(seeded.session_id)
    assert session.version == seeded.session_version
    assert session.history == []


def test_seller_loader_fetch_failure_pinned_message(monkeypatch):
    class BoomClient:
        def get_secret_value(self, *, SecretId):
            raise RuntimeError("secret-fetch-boom")

    module = types.ModuleType("boto3")
    module.client = lambda *a, **k: BoomClient()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", module)
    environ = {"SELLER_ADDRESS_SECRET_ARN": "arn:secret:boom"}
    with pytest.raises(RuntimeError) as caught:
        _ensure_seller_address_loaded(environ)
    assert str(caught.value) == (
        "fetch SELLER_ADDRESS from SELLER_ADDRESS_SECRET_ARN failed"
    )
    assert "secret-fetch-boom" not in str(caught.value)
    assert "SELLER_ADDRESS" not in environ


# ---------------------------------------------------------------------------
# buyer-worker stub narrowing (subprocess, tmp packages, app.py by path)
# ---------------------------------------------------------------------------
def run_stub_case(base: Path, worker_source: str | None):
    pkg = base / "buyer_api"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    if worker_source is not None:
        (pkg / "worker.py").write_text(worker_source, encoding="utf-8")
    script = "\n".join(
        [
            "import importlib.util, json, sys",
            f"sys.path.insert(0, {str(base)!r})",
            f"spec = importlib.util.spec_from_file_location('worker_app', {str(WORKER_APP)!r})",
            "mod = importlib.util.module_from_spec(spec)",
            "spec.loader.exec_module(mod)",
            "event = {'Records': [{'body': 'x'}, {'body': 'y'}]}",
            "print(json.dumps(mod.worker_handler(event, {'ctx': 1})))",
        ]
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(base),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_stub_absent_worker_returns_not_implemented(tmp_path):
    done = run_stub_case(tmp_path / "absent", None)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"status": "not_implemented", "record_count": 2}


def test_stub_broken_worker_import_reraises(tmp_path):
    done = run_stub_case(tmp_path / "broken", "import definitely_missing_dep_worker_xyz\n")
    assert done.returncode != 0
    assert "definitely_missing_dep_worker_xyz" in done.stderr
    assert "not_implemented" not in done.stdout


def test_stub_handler_absent_is_swallowed_as_not_implemented(tmp_path):
    # Pin today's predicate edge: buyer_api.worker present but its
    # ``handler`` attribute absent raises ImportError with
    # name == "buyer_api.worker", which app.py swallows as
    # not_implemented (do not change app.py to "fix" this here).
    source = (
        "def other_handler(event, context=None):\n"
        "    return {}\n"
    )
    done = run_stub_case(tmp_path / "no-handler", source)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"status": "not_implemented", "record_count": 2}


def test_stub_delegates_with_event_and_context(tmp_path):
    source = (
        "def handler(event, context=None):\n"
        "    return {'sentinel': 'ok', 'event': event, 'context': context}\n"
    )
    done = run_stub_case(tmp_path / "sentinel", source)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "sentinel": "ok",
        "event": {"Records": [{"body": "x"}, {"body": "y"}]},
        "context": {"ctx": 1},
    }
