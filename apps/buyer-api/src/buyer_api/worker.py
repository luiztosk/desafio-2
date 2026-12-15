"""Async chat-task worker: claim-once execution (Plan 63 S3, §6.3).

Consumes ``{"task_id": ...}`` queue records, claims each task exactly
once, runs the turn from the TASK record's stored snapshot (settings
are never re-read), finalizes via the shared sync helper, and writes
the session back under its version anchor. A claimed task is never
re-executed: duplicate delivery acks without touching the runner, a
crash mid-turn surfaces as ``failed`` with partial spend after the
stale window, and the worker never re-sets the ledger cap (S1 set it
at enqueue).

Deadline honesty: ``StrandsTurnRunner.run`` is one blocking call with
no interrupt/hook seam today, so the in-worker deadline is checked at
the run completion boundary (a turn finishing after the deadline is
failed and traced rather than completed). A mid-tool overrun inside
that one blocking call is bounded externally by the 600s worker
timeout / 660s visibility / 720s stale reap -- mid-tool
interruptibility is not claimed.

Importing this module is light (stdlib plus ``stores``/``traces``):
no ``strands``, boto3 resource, signer/paid/tools, or ``main`` chain
is imported at top level. Heavy seams are imported lazily inside the
methods/builders that use them (module-cached afterwards). Log lines
are generic only -- no ids, message, or secret text.
"""

import copy
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta

from .stores import AccountSettings, SessionVersionConflict, _disabled_tools_from_item
from .traces import log_trace_record_failure

logger = logging.getLogger("buyer_api.worker")

WORKER_TIMEOUT_SECONDS = 600
VISIBILITY_TIMEOUT_SECONDS = 660
STALE_AFTER_SECONDS = 720
TURN_DEADLINE_SECONDS = 240.0

_DEFAULT_WORKER = None


def _ids_from_value(value: object) -> list[str] | None:
    """Reservation ids from a mapping (keys) or iterable; else None."""
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return None


def _ids_via_method(ledger: object, task_id: str) -> list[str] | None:
    """Ids via a callable ``ledger.reservation_ids(task_id)`` seam."""
    fn = getattr(ledger, "reservation_ids", None)
    if not callable(fn):
        return None
    try:
        return _ids_from_value(fn(task_id))
    except Exception:  # noqa: BLE001  (fall through to the next seam)
        logger.warning("chat task reservation lookup failed")
        return None


def _ids_via_mapping(ledger: object, task_id: str) -> list[str] | None:
    """Ids via the in-memory ledger's ``_reservations`` mapping."""
    reservations = getattr(ledger, "_reservations", None)
    if not isinstance(reservations, dict):
        return None
    entry = reservations.get(task_id)
    ids = _ids_from_value(entry)
    return ids if ids is not None else []


def _ids_from_item(item: object) -> list[str]:
    """Reservation ids from one stored ledger item (``[]`` when absent)."""
    if not isinstance(item, dict):
        return []
    ids = _ids_from_value(item.get("reservations"))
    return ids if ids is not None else []


def _ids_via_get_item(ledger: object, task_id: str) -> list[str] | None:
    """Ids via the Dynamo ledger's ``_get_item(task_id)`` seam."""
    fn = getattr(ledger, "_get_item", None)
    if not callable(fn):
        return None
    try:
        item = fn(task_id)
    except Exception:  # noqa: BLE001  (fall through to the next seam)
        logger.warning("chat task reservation lookup failed")
        return None
    return _ids_from_item(item)


def _ids_via_table(ledger: object, task_id: str) -> list[str] | None:
    """Ids via the ledger's structural ``_table`` (LEDGER item read)."""
    table = getattr(ledger, "_table", None)
    get_item = getattr(table, "get_item", None)
    if not callable(get_item):
        return None
    try:
        response = get_item(
            Key={"pk": f"TASK#{task_id}", "sk": "LEDGER"},
            ConsistentRead=True,
        )
    except Exception:  # noqa: BLE001  (fall through; no further seam)
        logger.warning("chat task reservation lookup failed")
        return None
    item = response.get("Item") if isinstance(response, dict) else None
    return _ids_from_item(item)


def _reservation_ids(ledger: object, task_id: str) -> list[str]:
    """Standing reservation ids for a task, from existing ledger seams.

    The ``Ledger`` protocol has no enumeration method; these are the
    read-only seams the implementations already expose (a public
    ``reservation_ids`` callable, the in-memory ``_reservations``
    mapping, ``DynamoLedger._get_item``, or its structural table).
    ``settle`` remains the only mutation performed with the result.
    """
    extractors = (_ids_via_method, _ids_via_mapping, _ids_via_get_item, _ids_via_table)
    for extractor in extractors:
        ids = extractor(ledger, task_id)
        if ids is not None:
            return ids
    return []


def _release_all_reservations(ledger: object, task_id: str) -> None:
    """Release every standing reservation for a task (cancelled settle)."""
    for tool_use_id in _reservation_ids(ledger, task_id):
        try:
            ledger.settle(task_id, tool_use_id, False, True)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001  (keep releasing the rest)
            logger.warning("chat task reservation release failed")


def _spend(cap_usdc: float, ledger: object, task_id: str) -> float:
    """Settled spend as ``cap - remaining``; ``0.0`` when unreadable."""
    try:
        return float(cap_usdc) - float(ledger.remaining(task_id))  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001  (generic fallback; never leak text)
        logger.warning("chat task spend unavailable")
        return 0.0


def _cap_usdc(record: dict) -> float:
    """Stored task cap as float; ``0.0`` when absent/unusable."""
    try:
        return float(record.get("cap_usdc"))
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _settings_from_record(record: dict, cap_usdc: float) -> AccountSettings:
    """Settings snapshot rebuilt only from the stored TASK fields."""
    snapshot = record.get("settings_snapshot") if isinstance(record, dict) else None
    if not isinstance(snapshot, dict):
        snapshot = {}
    raw_cap = snapshot.get("per_turn_spending_usdc")
    try:
        spend = float(raw_cap)
    except (TypeError, ValueError):
        spend = float(cap_usdc)
    profile = snapshot.get("customer_profile")
    return AccountSettings(
        postal_code=snapshot.get("postal_code"),
        shipping_method=snapshot.get("shipping_method"),
        customer_profile=copy.deepcopy(profile) if isinstance(profile, dict) else {},
        per_turn_spending_usdc=spend,
        disabled_tools=_disabled_tools_from_item(snapshot),
    )


def _task_id_from_record(record: object) -> str | None:
    """Task id from an SQS-shaped record body (JSON string or dict)."""
    if not isinstance(record, dict):
        return None
    body: object = record.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except Exception:  # noqa: BLE001  (malformed body -> skip)
            return None
    if not isinstance(body, dict):
        return None
    task_id = body.get("task_id")
    return task_id if isinstance(task_id, str) and task_id else None


class ChatTaskWorker:
    """Claim-once chat-task executor over injected store/runner seams.

    No settings-store dependency exists by construction: the turn is
    built exclusively from the TASK record (its ``settings_snapshot``,
    ``invocation_state``, and ``agent_state`` carriage), exactly as
    frozen at enqueue.
    """

    def __init__(
        self,
        task_store,
        session_store,
        ledger,
        trace_store,
        turn_runner,
        finalize_turn=None,
        now_fn=None,
        monotonic_fn=None,
        deadline_seconds: float = TURN_DEADLINE_SECONDS,
        stale_after_seconds: float = STALE_AFTER_SECONDS,
        progress_emitter=None,
    ) -> None:
        self.task_store = task_store
        self.session_store = session_store
        self.ledger = ledger
        self.trace_store = trace_store
        self.turn_runner = turn_runner
        self.finalize_turn = finalize_turn
        self.now_fn = now_fn if now_fn is not None else (lambda: datetime.now(UTC))
        self.monotonic_fn = monotonic_fn if monotonic_fn is not None else time.monotonic
        self.deadline_seconds = float(deadline_seconds)
        self.stale_after_seconds = stale_after_seconds
        self.progress_emitter = progress_emitter

    def handle(self, event, context=None) -> dict:
        """Handle one queue event; claim faults raise for SQS
        redelivery/DLQ, other outcomes ack per record."""
        records: list = []
        if isinstance(event, dict):
            raw = event.get("Records")
            if isinstance(raw, list):
                records = raw
        results = [self.handle_record(record) for record in records]
        return {"status": "ok", "record_count": len(results), "results": results}

    def handle_record(self, record) -> dict:
        """Execute (or ack-skip) the single task named by one record."""
        task_id = _task_id_from_record(record)
        if task_id is None:
            logger.warning("chat task record skipped")
            return {"task_id": None, "status": "skipped"}
        try:
            pre_read = self.task_store.get(task_id)
        except Exception:  # noqa: BLE001  (ack; never leak store text)
            logger.warning("chat task unavailable")
            return {"task_id": task_id, "status": "task_unavailable"}
        if pre_read is None:
            return {"task_id": task_id, "status": "missing"}
        now_dt = self.now_fn()
        now_iso = now_dt.isoformat()
        stale_before_iso = (
            now_dt - timedelta(seconds=self.stale_after_seconds)
        ).isoformat()
        try:
            claim = self.task_store.claim(
                task_id, now_iso=now_iso, stale_before_iso=stale_before_iso
            )
        except Exception:  # (raise: SQS redelivers/DLQs; no leak)
            logger.warning("chat task claim failed")
            raise
        return self._dispatch_claim(claim, task_id, pre_read, now_iso)

    def _dispatch_claim(
        self, claim: str, task_id: str, pre_read: dict, now_iso: str
    ) -> dict:
        """Route one claim classification to its handler or ack status."""
        if claim == "claimed":
            return self._run_claimed(task_id, pre_read, now_iso)
        if claim == "stale_running":
            return self._reap_stale(task_id)
        if claim == "missing":
            return {"task_id": task_id, "status": "missing"}
        if claim == "terminal":
            return {"task_id": task_id, "status": "terminal"}
        # "already_running", plus a defensive ack for the internal-only
        # "queued" classification (it must never escape into execution).
        return {"task_id": task_id, "status": "already_running"}

    def _reap_stale(self, task_id: str) -> dict:
        """Fail a stale-running task without executing it (reap path)."""
        try:
            fresh = self.task_store.get(task_id)
        except Exception:  # noqa: BLE001  (ack as unavailable; never leak)
            logger.warning("chat task unavailable")
            return {"task_id": task_id, "status": "task_unavailable"}
        if fresh is None:
            logger.warning("chat task unavailable")
            return {"task_id": task_id, "status": "task_unavailable"}
        self._fail_task(
            task_id=task_id,
            user_id=fresh.get("user_id"),
            cap_usdc=_cap_usdc(fresh),
            blocked_entry={"blocked": "execution_failed"},
            expected_started_at=fresh.get("started_at"),
            session_id=fresh.get("session_id"),
        )
        return {"task_id": task_id, "status": "failed"}

    def _restore_owned_session(self, session_id, user_id):
        """Fresh session copy when present and owned; else ``None``."""
        try:
            fresh = self.session_store.get(session_id)
        except Exception:  # noqa: BLE001  (caller maps to execution failure)
            return None
        if fresh is None or getattr(fresh, "owner_sub", None) != user_id:
            return None
        return fresh

    @staticmethod
    def _anchor_ok(fresh, record: dict) -> bool:
        """True when the fresh session version matches the enqueue anchor."""
        try:
            ok = int(fresh.version) == int(record.get("session_version"))
        except (TypeError, ValueError):
            ok = False
        if not ok:
            logger.warning("chat task session anchor mismatch")
        return ok

    def _run_claimed(self, task_id: str, record: dict, token: str) -> dict:
        """Run one claimed task from its stored snapshot, then finalize."""
        cap_usdc = _cap_usdc(record)
        user_id = record.get("user_id")
        session_id = record.get("session_id")
        fresh = self._restore_owned_session(session_id, user_id)
        if fresh is None:
            logger.warning("chat task session unavailable")
            self._fail_task(
                task_id=task_id,
                user_id=user_id,
                cap_usdc=cap_usdc,
                blocked_entry={"blocked": "execution_failed"},
                expected_started_at=token,
                session_id=session_id,
            )
            return {"task_id": task_id, "status": "failed"}
        anchor_ok = self._anchor_ok(fresh, record)
        from .tool_trajectory import ToolTrajectoryCollector
        from .turn_runner import TurnRequest

        agent_state = copy.deepcopy(record.get("agent_state") or {})
        tool_collector = ToolTrajectoryCollector()
        request = TurnRequest(
            message=record.get("message"),
            task_id=task_id,
            session_id=session_id,
            user_id=user_id,
            invocation_state=copy.deepcopy(record.get("invocation_state") or {}),
            ledger=self.ledger,
            agent_state=agent_state,
            settings_snapshot=_settings_from_record(record, cap_usdc),
            progress_emitter=self.progress_emitter,
            tool_trajectory=tool_collector,
            history=copy.deepcopy(fresh.history),
        )
        started = self.monotonic_fn()
        try:
            outcome = self.turn_runner.run(request)
        except Exception:  # noqa: BLE001  (reap-style fail; no text leaks)
            logger.warning("chat task execution failed")
            self._fail_task(
                task_id=task_id,
                user_id=user_id,
                cap_usdc=cap_usdc,
                blocked_entry={"blocked": "execution_failed"},
                expected_started_at=token,
                tool_calls=tool_collector.entries(),
                session_id=session_id,
            )
            return {"task_id": task_id, "status": "failed"}
        if self.monotonic_fn() - started > self.deadline_seconds:
            logger.warning("chat task deadline exceeded")
            self._fail_task(
                task_id=task_id,
                user_id=user_id,
                cap_usdc=cap_usdc,
                blocked_entry={"blocked": "deadline"},
                expected_started_at=token,
                tool_calls=tool_collector.entries(),
                session_id=session_id,
            )
            return {"task_id": task_id, "status": "failed"}
        return self._complete_claimed(
            task_id=task_id,
            token=token,
            cap_usdc=cap_usdc,
            user_id=user_id,
            fresh=fresh,
            anchor_ok=anchor_ok,
            agent_state=agent_state,
            outcome=outcome,
            message=record.get("message"),
            session_id=session_id,
        )

    def _complete_claimed(
        self, *, task_id, token, cap_usdc, user_id, fresh, anchor_ok,
        agent_state, outcome, message, session_id=None,
    ) -> dict:
        """Finalize a successful run and conditionally complete the task."""
        from .main import _commit_payload

        commits_payload = [_commit_payload(commit) for commit in outcome.commits]
        blocked_payload = list(outcome.blocked)
        finalize = self.finalize_turn
        if finalize is None:
            from .main import _finalize_turn

            finalize = _finalize_turn
        try:
            spend = finalize(
                self.ledger,
                self.trace_store,
                task_id=task_id,
                user_id=user_id,
                cap_usdc=cap_usdc,
                outcome=outcome,
                commits_payload=commits_payload,
                blocked_payload=blocked_payload,
                tool_calls_payload=list(
                    getattr(outcome, "tool_calls", None) or []
                ),
                comparison_payload=getattr(outcome, "comparison", None),
                session_id=session_id,
            )
        except Exception:  # noqa: BLE001  (recompute spend below; no leak)
            logger.warning("chat task finalize failed")
            spend = None
        if spend is None:
            spend = _spend(cap_usdc, self.ledger, task_id)
        outcome_dict = {
            "text": outcome.text,
            "clarification": outcome.clarification,
            "commits": commits_payload,
            "blocked": blocked_payload,
            "status": outcome.status,
        }
        agent_state_final = copy.deepcopy(dict(agent_state))
        try:
            ok = self.task_store.complete(
                task_id,
                expected_started_at=token,
                outcome=outcome_dict,
                agent_state_final=agent_state_final,
                spend_total_usdc=float(spend),
                finished_at=self.now_fn().isoformat(),
            )
        except Exception:  # noqa: BLE001  (discarded directly; never leak)
            logger.warning("chat task completion discarded")
            return {"task_id": task_id, "status": "discarded"}
        if not ok:
            logger.warning("chat task completion discarded")
            return {"task_id": task_id, "status": "discarded"}
        if anchor_ok:
            self._write_back_session(
                fresh,
                agent_state_final,
                message,
                outcome,
                commits_payload,
                blocked_payload,
                task_id,
            )
        return {"task_id": task_id, "status": "completed"}

    @staticmethod
    def _apply_to_session(session_record, agent_state_final, user_entry, assistant_entry):
        """Wholesale agent_state plus both history entries, in place."""
        session_record.agent_state = copy.deepcopy(agent_state_final)
        session_record.history = list(session_record.history) + [
            copy.deepcopy(user_entry),
            copy.deepcopy(assistant_entry),
        ]
        return session_record

    def _write_back_session(
        self, fresh, agent_state_final, message, outcome,
        commits_payload, blocked_payload, task_id,
    ) -> None:
        """Persist session write-back; any fault discards it (task is truth)."""
        user_entry = {"role": "user", "content": message}
        assistant_entry = {
            "role": "assistant",
            "content": outcome.text,
            "status": outcome.status,
            "clarification": outcome.clarification,
            "task_id": task_id,
            "commits": commits_payload,
            "blocked": blocked_payload,
        }
        candidate = self._apply_to_session(
            fresh, agent_state_final, user_entry, assistant_entry
        )
        try:
            self.session_store.save(candidate)
            return
        except SessionVersionConflict:
            pass
        except Exception:  # noqa: BLE001  (discard write-back; task is truth)
            logger.warning("chat session write-back discarded")
            return
        try:
            fresh2 = self.session_store.get(fresh.session_id)
        except Exception:  # noqa: BLE001  (discard write-back; task is truth)
            fresh2 = None
        if fresh2 is None:
            logger.warning("chat session write-back discarded")
            return
        self._apply_to_session(fresh2, agent_state_final, user_entry, assistant_entry)
        try:
            self.session_store.save(fresh2)
        except Exception:  # noqa: BLE001  (second fault: discard write-back)
            logger.warning("chat session write-back discarded")

    def _record_failed_trace(
        self, *, task_id, user_id, cap_usdc, spend_total_usdc, blocked_entry,
        tool_calls=None, session_id=None,
    ) -> None:
        """One failed TRACE (Plan 59 fields plus additive tool_calls)."""
        trace = {
            "task_id": task_id,
            "user_id": user_id,
            "created_at": self.now_fn().isoformat(),
            "status": "failed",
            "cap_usdc": float(cap_usdc),
            "spend_total_usdc": float(spend_total_usdc),
            "commits": [],
            "blocked": [copy.deepcopy(blocked_entry)],
            "tool_calls": list(tool_calls) if tool_calls is not None else [],
        }
        if session_id is not None:
            trace["session_id"] = session_id
        try:
            self.trace_store.record(trace)
        except Exception:  # noqa: BLE001  (swallow via the shared generic line)
            log_trace_record_failure()

    def _fail_task(
        self, *, task_id, user_id, cap_usdc, blocked_entry, expected_started_at,
        tool_calls=None, session_id=None,
    ) -> float:
        """Release reservations, surface spend, trace, and fail the task."""
        _release_all_reservations(self.ledger, task_id)
        spend = _spend(cap_usdc, self.ledger, task_id)
        self._record_failed_trace(
            task_id=task_id,
            user_id=user_id,
            cap_usdc=cap_usdc,
            spend_total_usdc=spend,
            blocked_entry=blocked_entry,
            tool_calls=tool_calls,
            session_id=session_id,
        )
        try:
            self.task_store.fail(
                task_id,
                blocked_entry=copy.deepcopy(blocked_entry),
                spend_total_usdc=float(spend),
                finished_at=self.now_fn().isoformat(),
                expected_started_at=expected_started_at,
            )
        except Exception:  # noqa: BLE001  (result stays failed; never leak)
            logger.warning("chat task failure write failed")
        return spend


def _ensure_seller_address_loaded(environ=None) -> None:
    """Load ``SELLER_ADDRESS`` before any signer-touching import.

    Mirrors ``infra/runtime/buyer-api/app.py`` exactly: returns when
    set, raises the pinned messages when neither env var is usable,
    else fetches the secret lazily and writes it back to the given
    ``environ`` mapping (or ``os.environ`` when none is given).
    """
    env = os.environ if environ is None else environ
    if env.get("SELLER_ADDRESS"):
        return
    if not env.get("SELLER_ADDRESS_SECRET_ARN"):
        raise RuntimeError(
            "SELLER_ADDRESS unset and SELLER_ADDRESS_SECRET_ARN unset"
        )
    import boto3

    try:
        value = boto3.client("secretsmanager").get_secret_value(
            SecretId=env["SELLER_ADDRESS_SECRET_ARN"]
        ).get("SecretString")
    except Exception as exc:
        raise RuntimeError(
            "fetch SELLER_ADDRESS from SELLER_ADDRESS_SECRET_ARN failed"
        ) from exc
    if not value:
        raise RuntimeError(
            "no SecretString for SELLER_ADDRESS from "
            "SELLER_ADDRESS_SECRET_ARN"
        )
    env["SELLER_ADDRESS"] = value


def _production_tools_factory(request):
    """Production paid-tools factory (mirrors buyer-api/app.py exactly)."""
    from .hooks import BudgetGuardCore
    from .paid import HttpxSellerTransport, InMemoryMismatchRecorder, PaidCallExecutor
    from .signer import Signer, derive_payer_address
    from .tools import PaidTools

    signer = Signer()
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(request.ledger),
        signer=signer,
        transport=HttpxSellerTransport(os.environ["SELLER_API_URL"]),
        recorder=InMemoryMismatchRecorder(),
        payer=derive_payer_address(key_id=signer.key_id),
    )
    tools = PaidTools(executor)
    return [
        tools.aggregator_coupons,
        tools.store_applicable_coupons,
        tools.shipping_quotes,
    ]


def _build_default_worker(environ=None) -> ChatTaskWorker:
    """Build the production worker; seller loader runs before heavy imports."""
    _ensure_seller_address_loaded(environ)
    from .main import (
        _finalize_turn,
        _resolve_ledger_and_table,
        _resolve_session_store,
        _resolve_task_store,
        _resolve_trace_store,
    )
    from .progress import resolve_progress_emitter
    from .turn_runner import StrandsTurnRunner

    ledger, table = _resolve_ledger_and_table(environ=environ)
    sessions = _resolve_session_store(table=table, environ=environ)
    tasks = _resolve_task_store(table=table, environ=environ)
    traces = _resolve_trace_store(table=table, environ=environ)
    runner = StrandsTurnRunner(tools_factory=_production_tools_factory)
    return ChatTaskWorker(
        task_store=tasks,
        session_store=sessions,
        ledger=ledger,
        trace_store=traces,
        turn_runner=runner,
        finalize_turn=_finalize_turn,
        progress_emitter=resolve_progress_emitter(environ),
    )


def handler(event, context=None, worker=None) -> dict:
    """Lambda entrypoint: delegate, building the default worker once."""
    global _DEFAULT_WORKER
    if worker is None:
        if _DEFAULT_WORKER is None:
            _DEFAULT_WORKER = _build_default_worker()
        worker = _DEFAULT_WORKER
    return worker.handle(event, context)
