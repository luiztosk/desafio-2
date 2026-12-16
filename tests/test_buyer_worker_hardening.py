"""Root mirror mutation-hardening tests for Plan 63 S3 worker.

The mutmut runner collects root ``tests/`` only, so this file re-pins
the killing predicates of ``apps/buyer-api/tests/test_worker.py``
over the same public seams with its own minimal doubles: constants,
claim-once/double delivery, stale 719/720 and deadline 240/241
boundaries, ``outcome.status`` carriage into the S1 poll shape,
runner-failure and wrong-token fences, anchor/conflict write-back,
claim/get faults, reservation enumeration sources, the production
builder + seller loader, handler injection/caching, import-light
hygiene, and the ``buyer-worker`` stub narrowing (absent module
swallowed, transitive import failure re-raised). Offline only.
"""

import copy
import importlib.util
import json
import logging
import subprocess
import sys
import time
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import buyer_api.main as main_module
import buyer_api.worker as worker_module
from buyer_api.main import _poll_body
from buyer_api.stores import InMemorySessionStore, SessionVersionConflict
from buyer_api.tasks import InMemoryTaskStore
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import StrandsTurnRunner, TurnOutcome, UnsettledReservation
from buyer_api.worker import (
    STALE_AFTER_SECONDS,
    TURN_DEADLINE_SECONDS,
    VISIBILITY_TIMEOUT_SECONDS,
    WORKER_TIMEOUT_SECONDS,
    ChatTaskWorker,
    _build_default_worker,
    _cap_usdc,
    _ensure_seller_address_loaded,
    _ids_from_item,
    _ids_from_value,
    _ids_via_mapping,
    _production_tools_factory,
    _release_all_reservations,
    _reservation_ids,
    _settings_from_record,
    _spend,
    _task_id_from_record,
    handler,
)
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

START = datetime(2026, 12, 14, 9, 0, 0, tzinfo=UTC)
START_ISO = START.isoformat()
EARLY_ISO = "2026-12-14T08:00:00+00:00"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _find_stub_app() -> Path:
    # Root resolution must survive the mutmut copy (tests/ mirrored under
    # mutants/, where infra/ does not exist): walk up from this file to
    # the directory holding the production entrypoint (precedent:
    # tests/test_buyer_hardening.py::_kms_composition_run).
    for candidate in Path(__file__).resolve().parents:
        app = candidate / "infra" / "runtime" / "buyer-worker" / "app.py"
        if app.is_file():
            return app
    return REPO_ROOT / "infra" / "runtime" / "buyer-worker" / "app.py"


STUB_APP = _find_stub_app()
FINAL = {"product_id": "mirror-sku", "locked_store": "mirror_store", "coupon_code": "MIRROR10"}


class MirrorClock:
    def __init__(self) -> None:
        self._wall = START
        self._mono = 50.0

    def now(self) -> datetime:
        return self._wall

    def monotonic(self) -> float:
        return self._mono

    def set_wall(self, value: datetime) -> None:
        self._wall = value

    def advance_mono(self, seconds: float) -> None:
        self._mono += seconds


class MirrorLedger(InMemoryLedger):
    def __init__(self) -> None:
        super().__init__()
        self.cap_calls: list[tuple[str, float]] = []

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class MirrorRunner:
    """One paid settle (0.02), optional held unsettled, trio mutation."""

    def __init__(self, *, clock=None, status="completed", advance=0.0, held=0.0,
                 error=None, during=None) -> None:
        self.clock = clock
        self.status = status
        self.advance = advance
        self.held = held
        self.error = error
        self.during = during
        self.calls = 0
        self.paid: list[tuple[str, str]] = []

    def run(self, request):
        self.calls += 1
        self.paid.append((request.task_id, "tu-mirror-paid"))
        ok, _left = request.ledger.reserve(request.task_id, "tu-mirror-paid", 0.02)
        assert ok
        request.ledger.settle(request.task_id, "tu-mirror-paid", True, False)
        unsettled: list[UnsettledReservation] = []
        if self.held:
            ok, _left = request.ledger.reserve(request.task_id, "tu-mirror-held", self.held)
            assert ok
            unsettled = [UnsettledReservation(tool="shipping_quotes", tool_use_id="tu-mirror-held")]
        request.agent_state.update(FINAL)
        if self.during is not None:
            self.during(request)
        if self.advance and self.clock is not None:
            self.clock.advance_mono(self.advance)
        if self.error is not None:
            raise self.error
        return TurnOutcome(
            status=self.status,
            text="mirror text",
            clarification="Which one?" if self.status == "clarification" else None,
            commits=[OrderCommit(store="mirror_store", product_id="mirror-sku", coupon_code="MIRROR10")],
            blocked=[{"blocked": "budget", "tool": "shipping_quotes"}],
            unsettled=unsettled,
        )


def mirror_stack(*, runner=None, clock=None, tasks=None, sessions=None, finalize_turn=None):
    clock = clock or MirrorClock()
    inner = InMemoryTaskStore()
    ledger = MirrorLedger()
    traces = InMemoryTraceStore()
    sessions = sessions or InMemorySessionStore()
    runner = runner or MirrorRunner(clock=clock)
    worker = ChatTaskWorker(
        task_store=tasks if tasks is not None else inner,
        session_store=sessions,
        ledger=ledger,
        trace_store=traces,
        turn_runner=runner,
        finalize_turn=finalize_turn,
        now_fn=clock.now,
        monotonic_fn=clock.monotonic,
    )
    return SimpleNamespace(
        worker=worker, clock=clock, inner=inner, ledger=ledger,
        traces=traces, sessions=sessions, runner=runner,
    )


def mirror_seed(stack, task_id="mirror-task", *, with_session=True, owner="mirror-user"):
    if with_session:
        session = stack.sessions.create(owner)
        session_id, version = session.session_id, session.version
    else:
        session_id, version = "mirror-missing-session", 0
    initial = {"product_id": None, "locked_store": None, "coupon_code": None}
    stack.inner.create(
        {
            "task_id": task_id,
            "user_id": owner,
            "session_id": session_id,
            "created_at": START_ISO,
            "updated_at": START_ISO,
            "cap_usdc": 0.08,
            "message": "mirror please",
            "invocation_state": {
                "user_id": owner,
                "task_id": task_id,
                "user_postal_code": "22222-222",
                "usage_limits": {"remaining_credits": 5},
            },
            "settings_snapshot": {
                "postal_code": "22222-222",
                "shipping_method": "standard",
                "customer_profile": {"tier": ["silver"]},
                "per_turn_spending_usdc": 0.08,
            },
            "agent_state": dict(initial),
            "session_version": version,
        }
    )
    stack.ledger.set_cap(task_id, 0.08)
    stack.ledger.cap_calls.clear()
    return SimpleNamespace(task_id=task_id, session_id=session_id, version=version, initial=initial)


def mirror_event(task_id: str) -> dict:
    return {"Records": [{"body": json.dumps({"task_id": task_id})}]}


def mirror_traces(stack) -> list[dict]:
    return stack.traces.list_traces(user_id=None, limit=10)


def test_mirror_constants_pinned():
    assert WORKER_TIMEOUT_SECONDS == 600 and type(WORKER_TIMEOUT_SECONDS) is int
    assert VISIBILITY_TIMEOUT_SECONDS == 660 and type(VISIBILITY_TIMEOUT_SECONDS) is int
    assert STALE_AFTER_SECONDS == 720 and type(STALE_AFTER_SECONDS) is int
    assert TURN_DEADLINE_SECONDS == 240.0 and type(TURN_DEADLINE_SECONDS) is float


@pytest.mark.parametrize("status", ["completed", "clarification"])
def test_mirror_happy_status_carriage_and_session(status):
    stack = mirror_stack(runner=MirrorRunner(status=status, held=0.01))
    seeded = mirror_seed(stack)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result == {
        "status": "ok",
        "record_count": 1,
        "results": [{"task_id": seeded.task_id, "status": "completed"}],
    }
    assert stack.runner.calls == 1
    assert stack.runner.paid == [(seeded.task_id, "tu-mirror-paid")]
    assert stack.ledger.cap_calls == []
    task = stack.inner.get(seeded.task_id)
    assert task["status"] == "completed"
    assert task["outcome"]["status"] == status
    assert task["outcome"]["text"] == "mirror text"
    assert task["outcome"]["commits"] == [
        {"store": "mirror_store", "product_id": "mirror-sku", "coupon_code": "MIRROR10"}
    ]
    assert task["agent_state_final"] == FINAL
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert task["finished_at"] == START_ISO
    assert task["outcome"] == {
        "text": "mirror text",
        "clarification": "Which one?" if status == "clarification" else None,
        "commits": [
            {"store": "mirror_store", "product_id": "mirror-sku", "coupon_code": "MIRROR10"}
        ],
        "blocked": [{"blocked": "budget", "tool": "shipping_quotes"}],
        "status": status,
    }
    assert _poll_body(task)["status"] == status
    traces = mirror_traces(stack)
    assert len(traces) == 1
    assert traces[0]["status"] == status
    assert traces[0]["spend_total_usdc"] == pytest.approx(0.02)
    assert set(traces[0]) == {
        "task_id", "user_id", "session_id", "created_at", "status",
        "cap_usdc", "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    assert traces[0]["tool_calls"] == []
    assert traces[0]["task_id"] == seeded.task_id
    assert traces[0]["user_id"] == "mirror-user"
    assert traces[0]["session_id"] == seeded.session_id
    # created_at key pinned by the set equality above; its value comes
    # from _finalize_turn's own wall clock, not the worker clock.
    assert traces[0]["cap_usdc"] == pytest.approx(0.08)
    assert traces[0]["commits"] == [
        {"store": "mirror_store", "product_id": "mirror-sku", "coupon_code": "MIRROR10"}
    ]
    assert traces[0]["blocked"] == [{"blocked": "budget", "tool": "shipping_quotes"}]
    assert stack.ledger._reservations[seeded.task_id] == {}
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.version + 1
    assert session.agent_state == FINAL
    assert session.history == [
        {"role": "user", "content": "mirror please"},
        {
            "role": "assistant",
            "content": "mirror text",
            "status": status,
            "clarification": "Which one?" if status == "clarification" else None,
            "task_id": seeded.task_id,
            "commits": [
                {"store": "mirror_store", "product_id": "mirror-sku", "coupon_code": "MIRROR10"}
            ],
            "blocked": [{"blocked": "budget", "tool": "shipping_quotes"}],
        },
    ]


def test_mirror_double_delivery_runs_once():
    stack = mirror_stack()
    seeded = mirror_seed(stack)
    first = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert first["results"][0]["status"] == "completed"
    after_first = stack.sessions.get(seeded.session_id)

    second = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert second["results"] == [{"task_id": seeded.task_id, "status": "terminal"}]
    assert stack.runner.calls == 1
    assert len(mirror_traces(stack)) == 1
    after_second = stack.sessions.get(seeded.session_id)
    assert after_second.version == after_first.version
    assert after_second.history == after_first.history


def _seeded_running(stack, seeded) -> None:
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-mirror-settled", 0.03)
    assert ok
    stack.ledger.settle(seeded.task_id, "tu-mirror-settled", True, False)
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-mirror-standing", 0.01)
    assert ok
    assert stack.inner.claim(
        seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO
    ) == "claimed"


def test_mirror_stale_boundary_719_fresh_720_reaped():
    fresh_stack = mirror_stack()
    fresh = mirror_seed(fresh_stack)
    _seeded_running(fresh_stack, fresh)
    fresh_stack.clock.set_wall(START + timedelta(seconds=719))
    got = fresh_stack.worker.handle(mirror_event(fresh.task_id), None)
    assert got["results"] == [{"task_id": fresh.task_id, "status": "already_running"}]
    assert fresh_stack.runner.calls == 0
    assert mirror_traces(fresh_stack) == []
    assert "tu-mirror-standing" in fresh_stack.ledger._reservations[fresh.task_id]

    stale_stack = mirror_stack()
    stale = mirror_seed(stale_stack)
    _seeded_running(stale_stack, stale)
    stale_stack.clock.set_wall(START + timedelta(seconds=720))
    got = stale_stack.worker.handle(mirror_event(stale.task_id), None)
    assert got["results"] == [{"task_id": stale.task_id, "status": "failed"}]
    assert stale_stack.runner.calls == 0
    task = stale_stack.inner.get(stale.task_id)
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["spend_total_usdc"] == pytest.approx(0.03)
    assert stale_stack.ledger._reservations[stale.task_id] == {}
    traces = mirror_traces(stale_stack)
    assert len(traces) == 1
    assert traces[0]["status"] == "failed"
    assert traces[0]["blocked"] == [{"blocked": "execution_failed"}]
    assert traces[0]["spend_total_usdc"] == pytest.approx(0.03)
    assert traces[0]["task_id"] == stale.task_id
    assert traces[0]["user_id"] == "mirror-user"
    assert traces[0]["session_id"] == stale.session_id
    assert traces[0]["created_at"] == (START + timedelta(seconds=720)).isoformat()
    assert traces[0]["cap_usdc"] == pytest.approx(0.08)
    assert traces[0]["commits"] == []
    assert task["finished_at"] == (START + timedelta(seconds=720)).isoformat()


@pytest.mark.parametrize(
    "advance,expected",
    [(240, "completed"), (241, "failed")],
)
def test_mirror_deadline_boundary(advance, expected, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    clock = MirrorClock()
    runner = MirrorRunner(clock=clock, advance=advance, held=0.01)
    stack = mirror_stack(runner=runner, clock=clock)
    seeded = mirror_seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": expected}]
    assert runner.calls == 1
    assert stack.ledger._reservations[seeded.task_id] == {}
    task = stack.inner.get(seeded.task_id)
    traces = mirror_traces(stack)
    if expected == "failed":
        assert task["outcome"]["blocked"] == [{"blocked": "deadline"}]
        assert task["spend_total_usdc"] == pytest.approx(0.02)
        assert task["finished_at"] == START_ISO
        assert traces[0]["status"] == "failed"
        assert traces[0]["blocked"] == [{"blocked": "deadline"}]
        assert traces[0]["task_id"] == seeded.task_id
        assert traces[0]["user_id"] == "mirror-user"
        assert traces[0]["session_id"] == seeded.session_id
        assert traces[0]["created_at"] == START_ISO
        assert traces[0]["cap_usdc"] == pytest.approx(0.08)
        assert traces[0]["commits"] == []
        assert [r.getMessage() for r in caplog.records] == ["chat task deadline exceeded"]
        after = stack.sessions.get(seeded.session_id)
        assert after.version == before.version
        assert after.history == before.history
    else:
        assert task["status"] == "completed"
        assert traces[0]["status"] == "completed"


def test_mirror_runner_exception_releases_and_hides_secret(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    runner = MirrorRunner(held=0.01, error=RuntimeError("mirror-secret-boom"))
    stack = mirror_stack(runner=runner)
    seeded = mirror_seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert "mirror-secret-boom" not in repr(result)
    task = stack.inner.get(seeded.task_id)
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert stack.ledger._reservations[seeded.task_id] == {}
    traces = mirror_traces(stack)
    assert traces[0]["status"] == "failed"
    assert traces[0]["spend_total_usdc"] == pytest.approx(0.02)
    assert traces[0]["task_id"] == seeded.task_id
    assert traces[0]["user_id"] == "mirror-user"
    assert traces[0]["session_id"] == seeded.session_id
    assert traces[0]["created_at"] == START_ISO
    assert traces[0]["cap_usdc"] == pytest.approx(0.08)
    assert traces[0]["commits"] == []
    assert task["finished_at"] == START_ISO
    assert [r.getMessage() for r in caplog.records] == ["chat task execution failed"]
    after = stack.sessions.get(seeded.session_id)
    assert after.version == before.version
    assert after.history == before.history


def test_mirror_wrong_token_complete_discarded(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")

    def reap(request):
        fresh = stack.inner.get(request.task_id)
        assert stack.inner.fail(
            request.task_id,
            blocked_entry={"blocked": "mirror-reaped"},
            spend_total_usdc=0.005,
            finished_at=START_ISO,
            expected_started_at=fresh["started_at"],
        )

    stack = mirror_stack(runner=MirrorRunner(during=reap))
    seeded = mirror_seed(stack)
    before = stack.sessions.get(seeded.session_id)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "discarded"}]
    task = stack.inner.get(seeded.task_id)
    assert task["outcome"]["blocked"] == [{"blocked": "mirror-reaped"}]
    assert task["spend_total_usdc"] == pytest.approx(0.005)
    assert "agent_state_final" not in task
    assert [r.getMessage() for r in caplog.records] == ["chat task completion discarded"]
    after = stack.sessions.get(seeded.session_id)
    assert after.version == before.version
    assert after.history == before.history


def test_mirror_anchor_mismatch_skips_session_save(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    stack = mirror_stack()
    seeded = mirror_seed(stack)
    stack.sessions.save(stack.sessions.get(seeded.session_id))

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    session = stack.sessions.get(seeded.session_id)
    assert session.version == seeded.version + 1
    assert session.history == []
    assert session.agent_state == seeded.initial
    assert [r.getMessage() for r in caplog.records] == ["chat task session anchor mismatch"]


class MirrorConflictSessions:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.saves = 0

    def create(self, owner_sub):
        return self.inner.create(owner_sub)

    def get(self, session_id):
        return self.inner.get(session_id)

    def save(self, record):
        self.saves += 1
        if self.saves == 1:
            raise SessionVersionConflict("stale session version")
        return self.inner.save(record)

    def list_by_owner(self, owner_sub, *, limit):
        return self.inner.list_by_owner(owner_sub, limit=limit)


def test_mirror_conflict_once_reload_retry_saves():
    inner_sessions = InMemorySessionStore()
    conflict = MirrorConflictSessions(inner_sessions)
    stack = mirror_stack(sessions=conflict)
    seeded = mirror_seed(stack)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert conflict.saves == 2
    session = inner_sessions.get(seeded.session_id)
    assert session.version == seeded.version + 1
    assert session.agent_state == FINAL
    assert [entry["role"] for entry in session.history] == ["user", "assistant"]


class BoomMirrorTasks:
    def __init__(self, inner, method: str) -> None:
        self.inner = inner
        self.method = method
        self.fail_calls = []

    def create(self, record):
        return self.inner.create(record)

    def get(self, task_id):
        if self.method == "get":
            raise RuntimeError("mirror-get-secret")
        return self.inner.get(task_id)

    def claim(self, task_id, *, now_iso, stale_before_iso):
        if self.method == "claim":
            raise RuntimeError("mirror-claim-secret")
        return self.inner.claim(task_id, now_iso=now_iso, stale_before_iso=stale_before_iso)

    def complete(self, task_id, **kwargs):
        return self.inner.complete(task_id, **kwargs)

    def fail(self, task_id, **kwargs):
        self.fail_calls.append((task_id, kwargs))
        return self.inner.fail(task_id, **kwargs)


def test_mirror_claim_fault_raises_from_queued_without_leak_or_fail(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    tasks = BoomMirrorTasks(inner, "claim")
    baseline = mirror_stack(tasks=tasks)
    baseline.inner = inner
    seeded = mirror_seed(baseline)
    ok, _left = baseline.ledger.reserve(seeded.task_id, "tu-mirror-standing", 0.01)
    assert ok

    with pytest.raises(RuntimeError, match="mirror-claim-secret"):
        baseline.worker.handle(mirror_event(seeded.task_id), None)

    assert "mirror-claim-secret" not in caplog.text
    assert baseline.runner.calls == 0
    assert tasks.fail_calls == []
    task = inner.get(seeded.task_id)
    assert task["status"] == "queued"
    assert set(baseline.ledger._reservations[seeded.task_id]) == {"tu-mirror-standing"}
    assert mirror_traces(baseline) == []
    assert [r.getMessage() for r in caplog.records] == ["chat task claim failed"]


def test_mirror_get_fault_is_task_unavailable(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    stack = mirror_stack(tasks=BoomMirrorTasks(inner, "get"))
    stack.inner = inner
    seeded = mirror_seed(stack)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [
        {"task_id": seeded.task_id, "status": "task_unavailable"}
    ]
    assert "mirror-get-secret" not in repr(result)
    assert stack.runner.calls == 0
    assert mirror_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "queued"
    assert [r.getMessage() for r in caplog.records] == ["chat task unavailable"]


@pytest.mark.parametrize(
    "event,expected",
    [
        ({"Records": [{"body": "not-json"}]}, [{"task_id": None, "status": "skipped"}]),
        ({"Records": [{"body": json.dumps({})}]}, [{"task_id": None, "status": "skipped"}]),
        (
            {"Records": [{"body": json.dumps({"task_id": "ghost"})}]},
            [{"task_id": "ghost", "status": "missing"}],
        ),
        ({}, []),
        ({"Records": []}, []),
    ],
)
def test_mirror_malformed_missing_and_empty(event, expected, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    stack = mirror_stack()
    result = stack.worker.handle(event, None)
    assert result["status"] == "ok"
    assert result["record_count"] == len(expected)
    assert result["results"] == expected
    assert stack.runner.calls == 0
    skipped = bool(expected) and expected[0]["status"] == "skipped"
    assert [r.getMessage() for r in caplog.records] == (
        ["chat task record skipped"] if skipped else []
    )


def test_mirror_reservation_sources_and_spend_fallback(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    calls: list[tuple] = []
    via_method = SimpleNamespace(
        reservation_ids=lambda tid: ["tu-m1"],
        settle=lambda *args: calls.append(args),
    )
    _release_all_reservations(via_method, "mirror-t")
    assert calls == [("mirror-t", "tu-m1", False, True)]

    calls.clear()
    via_get_item = SimpleNamespace(
        _get_item=lambda tid: {"reservations": {"tu-g1": 0.01}},
        settle=lambda *args: calls.append(args),
    )
    _release_all_reservations(via_get_item, "mirror-t")
    assert calls == [("mirror-t", "tu-g1", False, True)]

    calls.clear()
    seen_keys: list[dict] = []

    class MirrorTable:
        def get_item(self, *, Key, ConsistentRead):
            seen_keys.append(Key)
            assert ConsistentRead is True
            return {"Item": {"reservations": {"tu-t1": 0.01}}}

    _release_all_reservations(
        SimpleNamespace(_table=MirrorTable(), settle=lambda *args: calls.append(args)),
        "mirror-t",
    )
    assert seen_keys == [{"pk": "TASK#mirror-t", "sk": "LEDGER"}]
    assert calls == [("mirror-t", "tu-t1", False, True)]

    def boom_remaining(task_id):
        raise RuntimeError("mirror-remaining-secret")

    assert _spend(0.08, SimpleNamespace(remaining=boom_remaining), "mirror-t") == 0.0
    assert [r.getMessage() for r in caplog.records] == ["chat task spend unavailable"]


def test_mirror_builder_memory_and_loader_pins(monkeypatch):
    worker = _build_default_worker(environ={"SELLER_ADDRESS": "0xmirror"})
    assert isinstance(worker, ChatTaskWorker)
    assert isinstance(worker.task_store, InMemoryTaskStore)
    assert isinstance(worker.session_store, InMemorySessionStore)
    assert isinstance(worker.ledger, InMemoryLedger)
    assert isinstance(worker.trace_store, InMemoryTraceStore)
    assert isinstance(worker.turn_runner, StrandsTurnRunner)

    with pytest.raises(RuntimeError) as caught:
        _build_default_worker(environ={})
    assert str(caught.value) == "SELLER_ADDRESS unset and SELLER_ADDRESS_SECRET_ARN unset"

    secret_calls: list[str] = []

    class MirrorSecretClient:
        def get_secret_value(self, *, SecretId):
            secret_calls.append(SecretId)
            return {"SecretString": "0xfrom-mirror-secret"}

    boto3_fake = types.ModuleType("boto3")
    boto3_fake.client = lambda *a, **k: MirrorSecretClient()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", boto3_fake)
    environ = {"SELLER_ADDRESS_SECRET_ARN": "arn:mirror:secret"}
    built = _build_default_worker(environ=environ)
    assert isinstance(built, ChatTaskWorker)
    assert environ["SELLER_ADDRESS"] == "0xfrom-mirror-secret"
    assert secret_calls == ["arn:mirror:secret"]


class MirrorHandleWorker:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def handle(self, event, context=None):
        self.calls.append((event, context))
        return {"status": "mirror-sentinel", "count": len(self.calls)}


def test_mirror_handler_injection_never_builds_and_cache_builds_once(monkeypatch):
    builds: list[int] = []

    def counting_builder(environ=None):
        builds.append(1)
        raise AssertionError("builder must not run for injected worker")

    monkeypatch.setattr(worker_module, "_build_default_worker", counting_builder)
    fake = MirrorHandleWorker()
    event = mirror_event("mirror-any")
    assert handler(event, {"ctx": 7}, worker=fake) == {
        "status": "mirror-sentinel",
        "count": 1,
    }
    assert fake.calls == [(event, {"ctx": 7})]
    assert builds == []

    cached_fake = MirrorHandleWorker()

    def once_builder(environ=None):
        builds.append(1)
        return cached_fake

    monkeypatch.setattr(worker_module, "_build_default_worker", once_builder)
    monkeypatch.setattr(worker_module, "_DEFAULT_WORKER", None)
    assert handler(mirror_event("mirror-1"))["count"] == 1
    assert handler(mirror_event("mirror-2"))["count"] == 2
    assert builds == [1]


def test_mirror_import_light_subprocess():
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


def _load_stub_app():
    spec = importlib.util.spec_from_file_location("mirror_worker_app", STUB_APP)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_mirror_stub_narrowing_absent_broken_and_sentinel(monkeypatch, tmp_path):
    app = _load_stub_app()
    real_pkg = sys.modules.get("buyer_api")
    event = {"Records": [{"body": "a"}, {"body": "b"}, {"body": "c"}]}

    # Absent buyer_api.worker (empty package path): swallowed exactly.
    empty_pkg = types.ModuleType("buyer_api")
    empty_pkg.__path__ = []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "buyer_api", empty_pkg)
    monkeypatch.delitem(sys.modules, "buyer_api.worker", raising=False)
    assert app.worker_handler(event, None) == {
        "status": "not_implemented",
        "record_count": 3,
    }

    # Transitive broken import inside worker.py: re-raised, never acked.
    pkg_dir = tmp_path / "buyer_api"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "worker.py").write_text(
        "import definitely_missing_dep_mirror_xyz\n", encoding="utf-8"
    )
    broken_pkg = types.ModuleType("buyer_api")
    broken_pkg.__path__ = [str(pkg_dir)]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "buyer_api", broken_pkg)
    monkeypatch.delitem(sys.modules, "buyer_api.worker", raising=False)
    with pytest.raises(ImportError) as caught:
        app.worker_handler(event, None)
    assert caught.value.name == "definitely_missing_dep_mirror_xyz"

    # Importable sentinel worker: delegation passes event + context.
    sentinel = types.ModuleType("buyer_api.worker")
    sentinel.handler = (  # type: ignore[attr-defined]
        lambda ev, context=None: {"sentinel": "mirror", "event": ev, "context": context}
    )
    monkeypatch.setitem(sys.modules, "buyer_api.worker", sentinel)
    if real_pkg is not None:
        monkeypatch.setitem(sys.modules, "buyer_api", real_pkg)
    result = app.worker_handler(event, {"ctx": 3})
    assert result == {"sentinel": "mirror", "event": event, "context": {"ctx": 3}}
    assert copy.deepcopy(result["event"]) == event


def test_mirror_stub_handler_absent_is_swallowed_as_not_implemented(monkeypatch, tmp_path):
    """Pin today's predicate edge: ``buyer_api.worker`` present but its
    ``handler`` attribute absent raises ``ImportError`` with
    ``name == 'buyer_api.worker'`` (``cannot import name 'handler'``),
    which ``app.py`` therefore swallows as ``not_implemented``.
    """
    app = _load_stub_app()
    pkg_dir = tmp_path / "buyer_api"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "worker.py").write_text(
        "def other_handler(event, context=None):\n    return {}\n",
        encoding="utf-8",
    )
    fake_pkg = types.ModuleType("buyer_api")
    fake_pkg.__path__ = [str(pkg_dir)]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "buyer_api", fake_pkg)
    monkeypatch.delitem(sys.modules, "buyer_api.worker", raising=False)

    event = {"Records": [{"body": "a"}, {"body": "b"}]}
    assert app.worker_handler(event, None) == {
        "status": "not_implemented",
        "record_count": 2,
    }
    # Non-dict / Records-less events still ack with a zero count.
    assert app.worker_handler(None, None) == {
        "status": "not_implemented",
        "record_count": 0,
    }
    assert app.worker_handler({"Records": None}, None) == {
        "status": "not_implemented",
        "record_count": 0,
    }


# ---------------------------------------------------------------------------
# Mutation loop 1: direct helper pins + branches the mirror lacked
# ---------------------------------------------------------------------------
def _messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records]


@pytest.mark.parametrize(
    "record,expected",
    [
        (None, None),
        ("a-string", None),
        ([], None),
        ({}, None),
        ({"body": None}, None),
        ({"body": 42}, None),
        ({"body": {"task_id": 42}}, None),
        ({"body": {"task_id": 0}}, None),
        ({"body": {"task_id": ""}}, None),
        ({"body": json.dumps({"task_id": 3.5})}, None),
        ({"body": json.dumps(["x"])}, None),
        ({"body": "{bad json"}, None),
        ({"body": json.dumps({"task_id": "abc"})}, "abc"),
        ({"body": {"task_id": "abc"}}, "abc"),
    ],
)
def test_mirror_task_id_from_record_edges(record, expected):
    assert _task_id_from_record(record) == expected


@pytest.mark.parametrize(
    "record,expected",
    [
        ({}, 0.0),
        ({"cap_usdc": None}, 0.0),
        ({"cap_usdc": "bad"}, 0.0),
        ({"cap_usdc": {"x": 1}}, 0.0),
        ({"cap_usdc": [1]}, 0.0),
        (None, 0.0),
        ({"cap_usdc": "0.25"}, 0.25),
        ({"cap_usdc": 1}, 1.0),
        ({"cap_usdc": 0.5}, 0.5),
    ],
)
def test_mirror_cap_usdc_edges(record, expected):
    result = _cap_usdc(record)
    assert result == expected and type(result) is float


def test_mirror_settings_from_record_full_snapshot_and_isolation():
    profile = {"tier": ["gold"], "nested": {"n": [1]}}
    record = {
        "settings_snapshot": {
            "postal_code": "P1",
            "shipping_method": "express",
            "customer_profile": profile,
            "per_turn_spending_usdc": 0.33,
            "disabled_tools": ["commit_offer", 7, None, "shipping_quotes"],
        }
    }
    settings = _settings_from_record(record, 0.08)
    assert settings.postal_code == "P1"
    assert settings.shipping_method == "express"
    assert settings.customer_profile == {"tier": ["gold"], "nested": {"n": [1]}}
    assert settings.per_turn_spending_usdc == 0.33
    assert settings.disabled_tools == ["commit_offer", "shipping_quotes"]
    profile["tier"].append("mutated")
    profile["nested"]["n"].append(99)
    assert settings.customer_profile == {"tier": ["gold"], "nested": {"n": [1]}}


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"settings_snapshot": "junk"},
        {"settings_snapshot": None},
        {"settings_snapshot": ["x"]},
        "junk-record",
        None,
        42,
    ],
)
def test_mirror_settings_from_record_defaults(record):
    settings = _settings_from_record(record, 0.08)
    assert settings.postal_code is None
    assert settings.shipping_method is None
    assert settings.customer_profile == {}
    assert settings.per_turn_spending_usdc == 0.08


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, 0.08),
        ("bad", 0.08),
        ({"x": 1}, 0.08),
        (["x"], 0.08),
        ("0.5", 0.5),
        (0.25, 0.25),
        (0, 0.0),
    ],
)
def test_mirror_settings_from_record_cap_variants(raw, expected):
    record = {"settings_snapshot": {"per_turn_spending_usdc": raw}}
    assert _settings_from_record(record, 0.08).per_turn_spending_usdc == expected
    missing = _settings_from_record({"settings_snapshot": {}}, 0.08)
    assert missing.per_turn_spending_usdc == 0.08


@pytest.mark.parametrize("profile", ["junk", ["x"], None, 42])
def test_mirror_settings_from_record_non_dict_profile(profile):
    record = {"settings_snapshot": {"customer_profile": profile}}
    assert _settings_from_record(record, 0.08).customer_profile == {}


def test_mirror_settings_from_record_float_key_snapshot():
    # snapshot.get(0.08) must NOT be the cap lookup: the stored key is
    # the string name; a float key holding a poison value stays unused.
    record = {"settings_snapshot": {0.08: 0.99}}
    assert _settings_from_record(record, 0.08).per_turn_spending_usdc == 0.08


def test_mirror_ids_from_value_edges():
    assert _ids_from_value({"a": 1, "b": 2}) == ["a", "b"]
    assert _ids_from_value(["a", "b"]) == ["a", "b"]
    assert _ids_from_value(("a", "b")) == ["a", "b"]
    assert sorted(_ids_from_value({"a", "b"})) == ["a", "b"]
    assert _ids_from_value("abc") is None
    assert _ids_from_value(42) is None
    assert _ids_from_value(None) is None


@pytest.mark.parametrize(
    "item,expected",
    [
        (None, []),
        ("junk", []),
        ({}, []),
        ({"reservations": None}, []),
        ({"reservations": "str"}, []),
        ({"reservations": {"t1": 1, "t2": 2}}, ["t1", "t2"]),
        ({"reservations": ["t1"]}, ["t1"]),
        ({"reservations": ("t1",)}, ["t1"]),
    ],
)
def test_mirror_ids_from_item_edges(item, expected):
    assert _ids_from_item(item) == expected


def test_mirror_ids_via_mapping_edges():
    ledger = SimpleNamespace(_reservations={"tid": {"a": 1, "b": 2}})
    assert _ids_via_mapping(ledger, "tid") == ["a", "b"]
    assert _ids_via_mapping(ledger, "absent") == []
    none_entry = SimpleNamespace(_reservations={"tid": None})
    assert _ids_via_mapping(none_entry, "tid") == []
    assert _reservation_ids(none_entry, "tid") == []
    list_entry = SimpleNamespace(_reservations={"tid": ["x"]})
    assert _ids_via_mapping(list_entry, "tid") == ["x"]
    assert _ids_via_mapping(SimpleNamespace(), "tid") is None
    assert _ids_via_mapping(SimpleNamespace(_reservations=["no"]), "tid") is None


def test_mirror_ids_via_method_arg_and_fallthrough(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    seen: list[str] = []

    def recording_ids(tid):
        seen.append(tid)
        return ["tu-1"]

    ledger = SimpleNamespace(reservation_ids=recording_ids)
    assert _reservation_ids(ledger, "tid-9") == ["tu-1"]
    assert seen == ["tid-9"]

    def boom_ids(tid):
        raise RuntimeError("mirror-method-secret")

    fell = SimpleNamespace(
        reservation_ids=boom_ids, _reservations={"tid-9": {"tu-m": 1}}
    )
    assert _reservation_ids(fell, "tid-9") == ["tu-m"]
    assert _messages(caplog) == ["chat task reservation lookup failed"]

    scalar = SimpleNamespace(
        reservation_ids=lambda tid: 42, _reservations={"tid-9": {"tu-s": 1}}
    )
    assert _reservation_ids(scalar, "tid-9") == ["tu-s"]

    noncallable = SimpleNamespace(
        reservation_ids="nope", _reservations={"tid-9": {"tu-n": 1}}
    )
    assert _reservation_ids(noncallable, "tid-9") == ["tu-n"]


def test_mirror_ids_via_get_item_arg_and_fallthrough_to_table(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    seen: list[str] = []

    def recording_get_item(tid):
        seen.append(tid)
        return {"reservations": {"tu-g": 1}}

    ledger = SimpleNamespace(_get_item=recording_get_item)
    assert _reservation_ids(ledger, "tid-7") == ["tu-g"]
    assert seen == ["tid-7"]

    class MirrorItemTable:
        def get_item(self, *, Key, ConsistentRead):
            return {"Item": {"reservations": {"tu-t": 1}}}

    def boom_get_item(tid):
        raise RuntimeError("mirror-get-item-secret")

    fell = SimpleNamespace(_get_item=boom_get_item, _table=MirrorItemTable())
    assert _reservation_ids(fell, "tid-7") == ["tu-t"]
    assert _messages(caplog) == ["chat task reservation lookup failed"]


def test_mirror_ids_via_table_edges(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    assert _reservation_ids(SimpleNamespace(), "tid-1") == []
    assert _reservation_ids(SimpleNamespace(_table=SimpleNamespace()), "tid-1") == []
    assert _reservation_ids(SimpleNamespace(_table=None), "tid-1") == []

    class ListResponseTable:
        def get_item(self, *, Key, ConsistentRead):
            return ["not-a-dict"]

    assert _reservation_ids(SimpleNamespace(_table=ListResponseTable()), "tid-1") == []

    class NoneResponseTable:
        def get_item(self, *, Key, ConsistentRead):
            return None

    assert _reservation_ids(SimpleNamespace(_table=NoneResponseTable()), "tid-1") == []

    class EmptyResponseTable:
        def get_item(self, *, Key, ConsistentRead):
            return {}

    assert _reservation_ids(SimpleNamespace(_table=EmptyResponseTable()), "tid-1") == []

    class BoomTable:
        def get_item(self, *, Key, ConsistentRead):
            raise RuntimeError("mirror-table-secret")

    assert _reservation_ids(SimpleNamespace(_table=BoomTable()), "tid-1") == []
    assert _messages(caplog) == ["chat task reservation lookup failed"]


def test_mirror_release_settle_fault_continues_and_logs(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    settled: list[tuple] = []

    def settle(task_id, tool_use_id, succeeded, cancelled):
        if tool_use_id == "tu-a":
            raise RuntimeError("mirror-settle-secret")
        settled.append((task_id, tool_use_id, succeeded, cancelled))

    ledger = SimpleNamespace(
        reservation_ids=lambda tid: ["tu-a", "tu-b", "tu-c"], settle=settle
    )
    _release_all_reservations(ledger, "tid-r")
    assert settled == [
        ("tid-r", "tu-b", False, True),
        ("tid-r", "tu-c", False, True),
    ]
    assert _messages(caplog) == ["chat task reservation release failed"]


def test_mirror_spend_success_and_remaining_arg():
    memory = InMemoryLedger()
    memory.set_cap("tid-s", 0.10)
    memory.reserve("tid-s", "tu-1", 0.04)
    memory.settle("tid-s", "tu-1", True, False)
    assert _spend(0.10, memory, "tid-s") == pytest.approx(0.04)
    seen: list[str] = []
    fake = SimpleNamespace(remaining=lambda tid: seen.append(tid) or 0.06)
    assert _spend(0.10, fake, "tid-z") == pytest.approx(0.04)
    assert seen == ["tid-z"]


def test_mirror_anchor_ok_direct(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    fresh = SimpleNamespace(version=3)
    assert ChatTaskWorker._anchor_ok(fresh, {"session_version": 3}) is True
    assert _messages(caplog) == []
    assert ChatTaskWorker._anchor_ok(fresh, {"session_version": 4}) is False
    assert ChatTaskWorker._anchor_ok(fresh, {"session_version": "bad"}) is False
    assert ChatTaskWorker._anchor_ok(fresh, {}) is False
    assert ChatTaskWorker._anchor_ok(SimpleNamespace(version="bad"), {"session_version": 3}) is False
    assert _messages(caplog) == ["chat task session anchor mismatch"] * 4


def test_mirror_restore_owned_session_direct():
    stack = mirror_stack()
    worker = stack.worker
    owned = SimpleNamespace(owner_sub="mirror-user", version=1)
    worker.session_store = SimpleNamespace(get=lambda sid: owned)
    assert worker._restore_owned_session("s1", "mirror-user") is owned
    assert worker._restore_owned_session("s1", "other-user") is None
    worker.session_store = SimpleNamespace(get=lambda sid: None)
    assert worker._restore_owned_session("s1", "mirror-user") is None
    assert worker._restore_owned_session("s1", None) is None
    worker.session_store = SimpleNamespace(get=lambda sid: SimpleNamespace(version=1))
    assert worker._restore_owned_session("s1", "mirror-user") is None

    def boom_get(sid):
        raise RuntimeError("mirror-session-secret")

    worker.session_store = SimpleNamespace(get=boom_get)
    assert worker._restore_owned_session("s1", "mirror-user") is None


def test_mirror_apply_to_session_deepcopy_isolation():
    record = SimpleNamespace(
        agent_state={"old": 1}, history=[{"role": "user", "content": "hi"}]
    )
    final_state = {"nested": {"n": [1]}}
    user_entry = {"role": "user", "content": {"deep": [1]}}
    assistant_entry = {
        "role": "assistant",
        "content": {"deep": [2]},
        "commits": [{"x": [3]}],
    }
    returned = ChatTaskWorker._apply_to_session(
        record, final_state, user_entry, assistant_entry
    )
    assert returned is record
    final_state["nested"]["n"].append(99)
    user_entry["content"]["deep"].append(99)
    assistant_entry["commits"][0]["x"].append(99)
    assistant_entry["content"]["deep"].append(99)
    assert record.agent_state == {"nested": {"n": [1]}}
    assert record.history == [
        {"role": "user", "content": "hi"},
        {"role": "user", "content": {"deep": [1]}},
        {"role": "assistant", "content": {"deep": [2]}, "commits": [{"x": [3]}]},
    ]


def test_mirror_record_failed_trace_exact_isolation_and_fault():
    captured: list[dict] = []

    class CaptureTraces:
        def record(self, trace):
            captured.append(trace)

    stack = mirror_stack()
    stack.worker.trace_store = CaptureTraces()
    blocked = {"blocked": "execution_failed", "nested": {"n": [1]}}
    stack.worker._record_failed_trace(
        task_id="tid-t",
        user_id="user-t",
        cap_usdc=0.08,
        spend_total_usdc=0.03,
        blocked_entry=blocked,
    )
    blocked["nested"]["n"].append(99)
    assert captured == [
        {
            "task_id": "tid-t",
            "user_id": "user-t",
            "created_at": START_ISO,
            "status": "failed",
            "cap_usdc": 0.08,
            "spend_total_usdc": 0.03,
            "commits": [],
            "blocked": [{"blocked": "execution_failed", "nested": {"n": [1]}}],
            "tool_calls": [],
        }
    ]

    class BoomTraces:
        def record(self, trace):
            raise RuntimeError("mirror-trace-secret")

    stack.worker.trace_store = BoomTraces()
    stack.worker._record_failed_trace(
        task_id="tid-t",
        user_id="user-t",
        cap_usdc=0.08,
        spend_total_usdc=0.0,
        blocked_entry={"blocked": "deadline"},
    )


def test_mirror_worker_ctor_injected_and_default_clocks():
    sentinel_finalize = object()
    fake_now = lambda: START
    worker = ChatTaskWorker(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
        SimpleNamespace(), SimpleNamespace(),
        finalize_turn=sentinel_finalize, now_fn=fake_now,
    )
    assert worker.finalize_turn is sentinel_finalize
    assert worker.now_fn is fake_now
    default_worker = ChatTaskWorker(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
        SimpleNamespace(), SimpleNamespace(),
    )
    assert default_worker.finalize_turn is None
    now_value = default_worker.now_fn()
    assert isinstance(now_value, datetime) and now_value.tzinfo is not None
    assert default_worker.monotonic_fn is time.monotonic
    assert isinstance(default_worker.monotonic_fn(), float)
    scaled = ChatTaskWorker(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
        SimpleNamespace(), SimpleNamespace(), deadline_seconds=5,
        stale_after_seconds=99,
    )
    assert scaled.deadline_seconds == 5.0 and type(scaled.deadline_seconds) is float
    assert scaled.stale_after_seconds == 99


class ClaimReturnMirrorTasks:
    def __init__(self, inner, claim_value: str) -> None:
        self.inner = inner
        self.claim_value = claim_value

    def create(self, record):
        return self.inner.create(record)

    def get(self, task_id):
        return self.inner.get(task_id)

    def claim(self, task_id, *, now_iso, stale_before_iso):
        return self.claim_value

    def complete(self, task_id, **kwargs):
        return self.inner.complete(task_id, **kwargs)

    def fail(self, task_id, **kwargs):
        return self.inner.fail(task_id, **kwargs)


class RereadMirrorTasks(ClaimReturnMirrorTasks):
    """First get delegates; later gets raise or return None by mode."""

    def __init__(self, inner, mode: str) -> None:
        super().__init__(inner, "")
        self.mode = mode
        self.get_calls = 0

    def get(self, task_id):
        self.get_calls += 1
        if self.get_calls == 1:
            return self.inner.get(task_id)
        if self.mode == "raise":
            raise RuntimeError("mirror-reread-secret")
        return None

    def claim(self, task_id, *, now_iso, stale_before_iso):
        return self.inner.claim(task_id, now_iso=now_iso, stale_before_iso=stale_before_iso)


class FaultMirrorTasks(ClaimReturnMirrorTasks):
    """Delegating wrapper raising on one chosen method."""

    def __init__(self, inner, method: str) -> None:
        super().__init__(inner, "")
        self.method = method
        self.fail_kwargs: dict | None = None
        self.complete_kwargs: dict | None = None

    def claim(self, task_id, *, now_iso, stale_before_iso):
        return self.inner.claim(task_id, now_iso=now_iso, stale_before_iso=stale_before_iso)

    def complete(self, task_id, **kwargs):
        self.complete_kwargs = kwargs
        if self.method == "complete":
            raise RuntimeError("mirror-complete-secret")
        return self.inner.complete(task_id, **kwargs)

    def fail(self, task_id, **kwargs):
        self.fail_kwargs = kwargs
        if self.method == "fail":
            raise RuntimeError("mirror-fail-secret")
        return self.inner.fail(task_id, **kwargs)


def _assert_failed_trace_exact(traces, *, task_id, user_id, cap, spend, blocked, created_at, session_id):
    assert len(traces) == 1
    trace = traces[0]
    assert set(trace) == {
        "task_id", "user_id", "session_id", "created_at", "status",
        "cap_usdc", "spend_total_usdc", "commits", "blocked", "tool_calls",
    }
    assert trace["tool_calls"] == []
    assert trace["task_id"] == task_id
    assert trace["user_id"] == user_id
    assert trace["session_id"] == session_id
    assert trace["created_at"] == created_at
    assert trace["status"] == "failed"
    assert trace["cap_usdc"] == pytest.approx(cap)
    assert trace["spend_total_usdc"] == pytest.approx(spend)
    assert trace["commits"] == []
    assert trace["blocked"] == blocked


def test_mirror_session_missing_fails_with_exact_trace_and_log(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    stack = mirror_stack()
    seeded = mirror_seed(stack, with_session=False)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert _messages(caplog) == ["chat task session unavailable"]
    assert stack.runner.calls == 0
    task = stack.inner.get(seeded.task_id)
    assert task["status"] == "failed"
    assert task["outcome"]["blocked"] == [{"blocked": "execution_failed"}]
    assert task["finished_at"] == START_ISO
    _assert_failed_trace_exact(
        mirror_traces(stack), task_id=seeded.task_id, user_id="mirror-user",
        cap=0.08, spend=0.0, blocked=[{"blocked": "execution_failed"}],
        created_at=START_ISO, session_id=seeded.session_id,
    )


def test_mirror_dispatch_missing_claim_acks_missing():
    inner = InMemoryTaskStore()
    stack = mirror_stack(tasks=ClaimReturnMirrorTasks(inner, "missing"))
    stack.inner = inner
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "missing"}]
    assert result["record_count"] == 1 and result["status"] == "ok"
    assert stack.runner.calls == 0
    assert mirror_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "queued"


def test_mirror_claim_fault_raises_from_running_without_fail(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    tasks = BoomMirrorTasks(inner, "claim")
    stack = mirror_stack(tasks=tasks)
    stack.inner = inner
    seeded = mirror_seed(stack)
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-mirror-settled", 0.03)
    assert ok
    stack.ledger.settle(seeded.task_id, "tu-mirror-settled", True, False)
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-mirror-standing", 0.01)
    assert ok
    assert inner.claim(seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO) == "claimed"

    with pytest.raises(RuntimeError, match="mirror-claim-secret"):
        stack.worker.handle(mirror_event(seeded.task_id), None)

    assert "mirror-claim-secret" not in caplog.text
    assert _messages(caplog) == ["chat task claim failed"]
    assert stack.runner.calls == 0
    assert tasks.fail_calls == []
    task = inner.get(seeded.task_id)
    assert task["status"] == "running"
    assert task["started_at"] == START_ISO
    assert set(stack.ledger._reservations[seeded.task_id]) == {"tu-mirror-standing"}
    assert mirror_traces(stack) == []


class CapturingMirrorRunner(MirrorRunner):
    def run(self, request):
        self.request = request
        self.initial_agent_state = copy.deepcopy(dict(request.agent_state))
        self.initial_invocation = copy.deepcopy(request.invocation_state)
        self.initial_settings = copy.deepcopy(request.settings_snapshot)
        return super().run(request)


def test_mirror_request_built_from_record_fields_exact():
    runner = CapturingMirrorRunner()
    stack = mirror_stack(runner=runner)
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    request = runner.request
    assert request.task_id == seeded.task_id
    assert request.session_id == seeded.session_id
    assert request.user_id == "mirror-user"
    assert request.message == "mirror please"
    assert request.ledger is stack.ledger
    assert runner.initial_invocation == {
        "user_id": "mirror-user",
        "task_id": seeded.task_id,
        "user_postal_code": "22222-222",
        "usage_limits": {"remaining_credits": 5},
    }
    assert runner.initial_agent_state == seeded.initial
    settings = runner.initial_settings
    assert settings.postal_code == "22222-222"
    assert settings.shipping_method == "standard"
    assert settings.customer_profile == {"tier": ["silver"]}
    assert settings.per_turn_spending_usdc == pytest.approx(0.08)


class MutatingMirrorRunner(MirrorRunner):
    def run(self, request):
        self.request = request
        request.agent_state["nested"]["mark"] = "runner"
        request.invocation_state["usage_limits"]["remaining_credits"] = 0
        return super().run(request)


def test_mirror_run_claimed_deepcopy_isolation():
    inner = InMemoryTaskStore()
    capture_tasks = FaultMirrorTasks(inner, "")
    runner = MutatingMirrorRunner()
    stack = mirror_stack(runner=runner, tasks=capture_tasks)
    stack.inner = inner
    seeded = mirror_seed(stack)
    assert inner.claim(seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO) == "claimed"
    record = inner.get(seeded.task_id)
    record["agent_state"] = {"nested": {"mark": "orig"}, "product_id": "p0"}
    record["invocation_state"] = {
        "user_id": "mirror-user",
        "usage_limits": {"remaining_credits": 5},
    }

    result = stack.worker._run_claimed(seeded.task_id, record, START_ISO)

    assert result == {"task_id": seeded.task_id, "status": "completed"}
    assert record["agent_state"] == {"nested": {"mark": "orig"}, "product_id": "p0"}
    assert record["invocation_state"]["usage_limits"] == {"remaining_credits": 5}
    captured_final = capture_tasks.complete_kwargs["agent_state_final"]
    assert captured_final["nested"] == {"mark": "runner"}
    runner.request.agent_state["nested"]["mark"] = "post"
    assert captured_final["nested"] == {"mark": "runner"}


def test_mirror_run_claimed_settings_cap_from_record_cap():
    # Snapshot without per_turn_spending_usdc: the request settings cap
    # must come from the record's cap_usdc argument, not the snapshot.
    runner = CapturingMirrorRunner()
    stack = mirror_stack(runner=runner)
    seeded = mirror_seed(stack)
    assert stack.inner.claim(
        seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO
    ) == "claimed"
    record = stack.inner.get(seeded.task_id)
    record["settings_snapshot"] = {"postal_code": "22222-222"}

    result = stack.worker._run_claimed(seeded.task_id, record, START_ISO)

    assert result == {"task_id": seeded.task_id, "status": "completed"}
    assert runner.initial_settings.per_turn_spending_usdc == pytest.approx(0.08)
    assert runner.initial_settings.postal_code == "22222-222"


class SaveModeMirrorSessions:
    """Save/get fault injector for write-back scenarios."""

    def __init__(self, inner, mode: str) -> None:
        self.inner = inner
        self.mode = mode
        self.save_calls = 0
        self.get_calls = 0

    def create(self, owner_sub):
        return self.inner.create(owner_sub)

    def get(self, session_id):
        self.get_calls += 1
        if self.mode == "reload_raise" and self.get_calls > 1:
            raise RuntimeError("mirror-reload-secret")
        if self.mode == "reload_none" and self.get_calls > 1:
            return None
        return self.inner.get(session_id)

    def save(self, record):
        self.save_calls += 1
        if self.mode == "save_runtime":
            raise RuntimeError("mirror-save-secret")
        if self.save_calls == 1:
            raise SessionVersionConflict("stale session version")
        if self.mode == "second_conflict":
            raise SessionVersionConflict("stale session version")
        if self.mode == "second_runtime":
            raise RuntimeError("mirror-second-save-secret")
        return self.inner.save(record)

    def list_by_owner(self, owner_sub, *, limit):
        return self.inner.list_by_owner(owner_sub, limit=limit)


@pytest.mark.parametrize(
    "mode", ["save_runtime", "reload_raise", "reload_none", "second_conflict", "second_runtime"]
)
def test_mirror_writeback_faults_discard_session_only(mode, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner_sessions = InMemorySessionStore()
    wrapper = SaveModeMirrorSessions(inner_sessions, mode)
    stack = mirror_stack(sessions=wrapper)
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    for secret in ("mirror-save-secret", "mirror-reload-secret", "mirror-second-save-secret"):
        assert secret not in repr(result)
    assert _messages(caplog) == ["chat session write-back discarded"]
    assert stack.inner.get(seeded.task_id)["status"] == "completed"
    session = inner_sessions.get(seeded.session_id)
    assert session.version == seeded.version
    assert session.history == []


def test_mirror_fail_task_blocked_entry_deepcopy_isolation():
    inner = InMemoryTaskStore()
    capture_tasks = FaultMirrorTasks(inner, "")
    stack = mirror_stack(tasks=capture_tasks)
    stack.inner = inner
    seeded = mirror_seed(stack)
    assert inner.claim(seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO) == "claimed"
    blocked = {"blocked": "execution_failed", "nested": {"n": [1]}}
    spend = stack.worker._fail_task(
        task_id=seeded.task_id,
        user_id="mirror-user",
        cap_usdc=0.08,
        blocked_entry=blocked,
        expected_started_at=START_ISO,
    )
    assert spend == pytest.approx(0.0)
    blocked["nested"]["n"].append(99)
    assert capture_tasks.fail_kwargs["blocked_entry"] == {
        "blocked": "execution_failed", "nested": {"n": [1]},
    }
    stored = inner.get(seeded.task_id)
    assert stored["status"] == "failed"
    assert stored["outcome"]["blocked"] == [
        {"blocked": "execution_failed", "nested": {"n": [1]}}
    ]


def test_mirror_fail_after_claim_error_removed_claim_raise_propagates(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    # The old ack-drop helper is gone: a claim exception must propagate
    # so the Lambda fails and SQS redelivers/DLQs (never fail-and-ack).
    inner = InMemoryTaskStore()
    tasks = BoomMirrorTasks(inner, "claim")
    stack = mirror_stack(tasks=tasks)
    stack.inner = inner
    assert not hasattr(stack.worker, "_fail_after_claim_error")
    seeded = mirror_seed(stack)
    with pytest.raises(RuntimeError, match="mirror-claim-secret"):
        stack.worker.handle(mirror_event(seeded.task_id), None)
    assert inner.get(seeded.task_id)["status"] == "queued"
    assert stack.runner.calls == 0
    assert tasks.fail_calls == []
    assert mirror_traces(stack) == []

    inner2 = InMemoryTaskStore()
    tasks2 = BoomMirrorTasks(inner2, "claim")
    stack2 = mirror_stack(tasks=tasks2)
    stack2.inner = inner2
    seeded2 = mirror_seed(stack2, task_id="mirror-task-2")
    assert inner2.claim(
        seeded2.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO
    ) == "claimed"
    with pytest.raises(RuntimeError, match="mirror-claim-secret"):
        stack2.worker.handle(mirror_event(seeded2.task_id), None)
    assert inner2.get(seeded2.task_id)["status"] == "running"
    assert stack2.runner.calls == 0
    assert tasks2.fail_calls == []
    assert mirror_traces(stack2) == []
    assert "mirror-claim-secret" not in caplog.text
    assert _messages(caplog) == ["chat task claim failed"] * 2


@pytest.mark.parametrize("mode", ["raise", "none"])
def test_mirror_reap_reread_faults_are_task_unavailable(mode, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    stack = mirror_stack(tasks=RereadMirrorTasks(inner, mode))
    stack.inner = inner
    seeded = mirror_seed(stack)
    ok, _left = stack.ledger.reserve(seeded.task_id, "tu-mirror-standing", 0.01)
    assert ok
    assert inner.claim(seeded.task_id, now_iso=START_ISO, stale_before_iso=EARLY_ISO) == "claimed"
    stack.clock.set_wall(START + timedelta(seconds=720))

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "task_unavailable"}]
    assert "mirror-reread-secret" not in repr(result)
    assert _messages(caplog) == ["chat task unavailable"]
    assert stack.runner.calls == 0
    assert mirror_traces(stack) == []
    assert inner.get(seeded.task_id)["status"] == "running"
    assert "tu-mirror-standing" in stack.ledger._reservations[seeded.task_id]


def test_mirror_finalize_returning_none_recomputes_spend():
    stack = mirror_stack(finalize_turn=lambda *a, **k: None)
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    task = stack.inner.get(seeded.task_id)
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert stack.sessions.get(seeded.session_id).version == seeded.version + 1


def test_mirror_finalize_raise_recomputes_spend_and_logs(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")

    def boom_finalize(*args, **kwargs):
        raise RuntimeError("mirror-finalize-secret")

    stack = mirror_stack(finalize_turn=boom_finalize)
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert "mirror-finalize-secret" not in repr(result)
    assert _messages(caplog) == ["chat task finalize failed"]
    task = stack.inner.get(seeded.task_id)
    assert task["status"] == "completed"
    assert task["spend_total_usdc"] == pytest.approx(0.02)
    assert stack.sessions.get(seeded.session_id).version == seeded.version + 1


def test_mirror_finalize_capture_kwargs_exact_and_spend_sentinel():
    captured: dict = {}

    def capturing_finalize(ledger, trace_store, **kwargs):
        captured["ledger"] = ledger
        captured["trace_store"] = trace_store
        captured["kwargs"] = kwargs
        return 0.077

    stack = mirror_stack(finalize_turn=capturing_finalize)
    seeded = mirror_seed(stack)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert captured["ledger"] is stack.ledger
    assert captured["trace_store"] is stack.traces
    kwargs = captured["kwargs"]
    assert set(kwargs) == {
        "task_id", "user_id", "cap_usdc", "outcome", "commits_payload", "blocked_payload",
        "tool_calls_payload", "comparison_payload", "session_id",
    }
    assert kwargs["tool_calls_payload"] == []
    assert kwargs["comparison_payload"] is None
    assert kwargs["session_id"] == seeded.session_id
    assert kwargs["task_id"] == seeded.task_id
    assert kwargs["user_id"] == "mirror-user"
    assert kwargs["cap_usdc"] == pytest.approx(0.08)
    outcome = kwargs["outcome"]
    assert outcome.status == "completed"
    assert outcome.text == "mirror text"
    assert kwargs["commits_payload"] == [
        {"store": "mirror_store", "product_id": "mirror-sku", "coupon_code": "MIRROR10"}
    ]
    assert kwargs["blocked_payload"] == [{"blocked": "budget", "tool": "shipping_quotes"}]
    task = stack.inner.get(seeded.task_id)
    assert task["spend_total_usdc"] == pytest.approx(0.077)


def test_mirror_complete_raise_is_discarded_and_logs(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    stack = mirror_stack(tasks=FaultMirrorTasks(inner, "complete"))
    stack.inner = inner
    seeded = mirror_seed(stack)
    before = stack.sessions.get(seeded.session_id)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "discarded"}]
    assert "mirror-complete-secret" not in repr(result)
    assert _messages(caplog) == ["chat task completion discarded"]
    assert inner.get(seeded.task_id)["status"] == "running"
    after = stack.sessions.get(seeded.session_id)
    assert after.version == before.version
    assert after.history == before.history


def test_mirror_fail_write_fault_still_failed_and_logs(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.worker")
    inner = InMemoryTaskStore()
    stack = mirror_stack(tasks=FaultMirrorTasks(inner, "fail"))
    stack.inner = inner
    seeded = mirror_seed(stack, with_session=False)
    result = stack.worker.handle(mirror_event(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert "mirror-fail-secret" not in repr(result)
    assert _messages(caplog) == [
        "chat task session unavailable",
        "chat task failure write failed",
    ]
    _assert_failed_trace_exact(
        mirror_traces(stack), task_id=seeded.task_id, user_id="mirror-user",
        cap=0.08, spend=0.0, blocked=[{"blocked": "execution_failed"}],
        created_at=START_ISO, session_id=seeded.session_id,
    )


def test_mirror_build_default_worker_wiring_with_fakes(monkeypatch):
    env = {"SELLER_ADDRESS": "0xabc"}
    calls: list[tuple] = []
    ledger_sentinel, table_sentinel = object(), object()
    sessions_sentinel, tasks_sentinel = object(), object()
    traces_sentinel, finalize_sentinel = object(), object()

    def fake_resolve_ledger(environ=None):
        calls.append(("ledger", {"environ": environ}))
        return ledger_sentinel, table_sentinel

    def make_fake(name, sentinel):
        def fake_resolve(table=None, environ=None):
            calls.append((name, {"table": table, "environ": environ}))
            return sentinel

        return fake_resolve

    runner_instances: list = []

    class FakeRunnerCtor:
        def __init__(self, tools_factory=None):
            self.tools_factory = tools_factory
            runner_instances.append(self)

    monkeypatch.setattr(main_module, "_resolve_ledger_and_table", fake_resolve_ledger)
    monkeypatch.setattr(main_module, "_resolve_session_store", make_fake("sessions", sessions_sentinel))
    monkeypatch.setattr(main_module, "_resolve_task_store", make_fake("tasks", tasks_sentinel))
    monkeypatch.setattr(main_module, "_resolve_trace_store", make_fake("traces", traces_sentinel))
    monkeypatch.setattr(main_module, "_finalize_turn", finalize_sentinel)
    monkeypatch.setattr("buyer_api.turn_runner.StrandsTurnRunner", FakeRunnerCtor)

    worker = _build_default_worker(environ=env)

    assert calls == [
        ("ledger", {"environ": env}),
        ("sessions", {"table": table_sentinel, "environ": env}),
        ("tasks", {"table": table_sentinel, "environ": env}),
        ("traces", {"table": table_sentinel, "environ": env}),
    ]
    assert calls[0][1]["environ"] is env
    assert worker.ledger is ledger_sentinel
    assert worker.session_store is sessions_sentinel
    assert worker.task_store is tasks_sentinel
    assert worker.trace_store is traces_sentinel
    assert worker.finalize_turn is finalize_sentinel
    assert len(runner_instances) == 1
    assert runner_instances[0].tools_factory is worker_module._production_tools_factory


def test_mirror_production_tools_factory_wiring(monkeypatch):
    ledger_sentinel = object()
    signer_instances: list = []
    core_instances: list = []
    transport_instances: list = []
    recorder_instances: list = []
    executor_instances: list = []
    tools_instances: list = []
    derive_calls: list = []
    tool_sentinels = [object(), object(), object()]

    class FakeSigner:
        def __init__(self):
            self.key_id = "key-123"
            signer_instances.append(self)

    class FakeBudgetGuardCore:
        def __init__(self, ledger):
            self.ledger = ledger
            core_instances.append(self)

    class FakeTransport:
        def __init__(self, url):
            self.url = url
            transport_instances.append(self)

    class FakeRecorder:
        def __init__(self):
            recorder_instances.append(self)

    class FakeExecutor:
        def __init__(self, *, guard_core, signer, transport, recorder, payer):
            self.guard_core = guard_core
            self.signer = signer
            self.transport = transport
            self.recorder = recorder
            self.payer = payer
            executor_instances.append(self)

    class FakePaidTools:
        def __init__(self, executor):
            self.executor = executor
            self.aggregator_coupons = tool_sentinels[0]
            self.store_applicable_coupons = tool_sentinels[1]
            self.shipping_quotes = tool_sentinels[2]
            tools_instances.append(self)

    def fake_derive(*, key_id):
        derive_calls.append(key_id)
        return f"payer:{key_id}"

    hooks_mod = types.ModuleType("buyer_api.hooks")
    hooks_mod.BudgetGuardCore = FakeBudgetGuardCore  # type: ignore[attr-defined]
    paid_mod = types.ModuleType("buyer_api.paid")
    paid_mod.HttpxSellerTransport = FakeTransport  # type: ignore[attr-defined]
    paid_mod.InMemoryMismatchRecorder = FakeRecorder  # type: ignore[attr-defined]
    paid_mod.PaidCallExecutor = FakeExecutor  # type: ignore[attr-defined]
    signer_mod = types.ModuleType("buyer_api.signer")
    signer_mod.Signer = FakeSigner  # type: ignore[attr-defined]
    signer_mod.derive_payer_address = fake_derive  # type: ignore[attr-defined]
    tools_mod = types.ModuleType("buyer_api.tools")
    tools_mod.PaidTools = FakePaidTools  # type: ignore[attr-defined]
    for name, module in (
        ("buyer_api.hooks", hooks_mod),
        ("buyer_api.paid", paid_mod),
        ("buyer_api.signer", signer_mod),
        ("buyer_api.tools", tools_mod),
    ):
        monkeypatch.setitem(sys.modules, name, module)
        # Also pin the parent-package attribute: `from buyer_api import
        # hooks` style lookups read the attribute, not sys.modules, and
        # an unrestored fake attribute would leak into later tests.
        monkeypatch.setattr(name, module, raising=False)
    monkeypatch.setenv("SELLER_API_URL", "http://seller.test-url")

    result = _production_tools_factory(SimpleNamespace(ledger=ledger_sentinel))

    assert result == tool_sentinels
    assert len(signer_instances) == 1
    assert len(core_instances) == 1 and core_instances[0].ledger is ledger_sentinel
    assert len(transport_instances) == 1
    assert transport_instances[0].url == "http://seller.test-url"
    assert len(recorder_instances) == 1
    assert derive_calls == ["key-123"]
    assert len(executor_instances) == 1
    executor = executor_instances[0]
    assert executor.guard_core is core_instances[0]
    assert executor.signer is signer_instances[0]
    assert executor.transport is transport_instances[0]
    assert executor.recorder is recorder_instances[0]
    assert executor.payer == "payer:key-123"
    assert len(tools_instances) == 1 and tools_instances[0].executor is executor

    monkeypatch.delenv("SELLER_API_URL", raising=False)
    with pytest.raises(KeyError) as excinfo:
        _production_tools_factory(SimpleNamespace(ledger=ledger_sentinel))
    assert excinfo.value.args == ("SELLER_API_URL",)


class _MirrorSecretClient:
    def __init__(self, payload=None, error=None) -> None:
        self.payload = payload
        self.error = error

    def get_secret_value(self, SecretId):
        if self.error is not None:
            raise self.error
        return self.payload


def _install_fake_boto3(monkeypatch, client):
    calls: list[tuple] = []
    fake_boto3 = types.ModuleType("boto3")
    fake_boto3.client = lambda *a, **k: calls.append((a, k)) or client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    return calls


def test_mirror_seller_loader_fetch_failure_exact(monkeypatch):
    client = _MirrorSecretClient(error=RuntimeError("mirror-secret-fetch"))
    calls = _install_fake_boto3(monkeypatch, client)
    environ = {"SELLER_ADDRESS_SECRET_ARN": "arn:mirror"}
    with pytest.raises(RuntimeError) as excinfo:
        _ensure_seller_address_loaded(environ)
    assert str(excinfo.value) == "fetch SELLER_ADDRESS from SELLER_ADDRESS_SECRET_ARN failed"
    assert isinstance(excinfo.value.__cause__, RuntimeError)
    assert calls == [(("secretsmanager",), {})]
    assert "SELLER_ADDRESS" not in environ


@pytest.mark.parametrize("secret_string", ["", None])
def test_mirror_seller_loader_empty_secret_exact(monkeypatch, secret_string):
    client = _MirrorSecretClient(payload={"SecretString": secret_string})
    calls = _install_fake_boto3(monkeypatch, client)
    environ = {"SELLER_ADDRESS_SECRET_ARN": "arn:mirror"}
    with pytest.raises(RuntimeError) as excinfo:
        _ensure_seller_address_loaded(environ)
    assert str(excinfo.value) == (
        "no SecretString for SELLER_ADDRESS from SELLER_ADDRESS_SECRET_ARN"
    )
    assert calls == [(("secretsmanager",), {})]
    assert "SELLER_ADDRESS" not in environ


def test_mirror_seller_loader_default_environ(monkeypatch):
    client = _MirrorSecretClient(payload={"SecretString": "0xfromsecret"})
    calls = _install_fake_boto3(monkeypatch, client)
    import os

    had_seller = "SELLER_ADDRESS" in os.environ
    old_seller = os.environ.get("SELLER_ADDRESS")
    # Tracked setenv (not delenv): the loader writes os.environ directly,
    # and only a tracked key is reliably restored at teardown.
    monkeypatch.setenv("SELLER_ADDRESS", "")
    monkeypatch.setenv("SELLER_ADDRESS_SECRET_ARN", "arn:mirror")
    try:
        _ensure_seller_address_loaded()
        assert os.environ["SELLER_ADDRESS"] == "0xfromsecret"
        assert calls == [(("secretsmanager",), {})]
    finally:
        if had_seller:
            os.environ["SELLER_ADDRESS"] = old_seller or ""
        else:
            os.environ.pop("SELLER_ADDRESS", None)
