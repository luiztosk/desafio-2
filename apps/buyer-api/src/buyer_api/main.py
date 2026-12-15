"""Buyer chat front door (Plan 24 §2, sub-slice 4.4c-a).

App factory + ``POST /chat`` + ``GET /settings`` + ``PUT /settings``
+ ``POST /admin/invites`` + ``GET /admin/traces`` (admin-only turn
traces, Plan 59). Settings load on login reads via ``GET /settings``
(Plan 62 §6); settings persistence is the injected ``SettingsStore``
(in production the DynamoDB-backed store over ``user-settings``).
The auth dependency is
built inside the factory from the injected ``verify_fn`` (never the
module-level dummy ``require_auth``); production default ``verify_fn=None``
fails closed with 401. Auth runs before any store/ledger/runner touch.

Turn flow per ``POST /chat`` (order is normative, §2.3): resolve/create
the session (foreign ⇒ 403 generic, unknown ⇒ 404 generic, D3), take the
per-session lock, re-read settings fresh, mint a ``task_id``, copy the
cap into the ledger **before** the runner, build the invocation state
(no cap key, ever), append the user message, run the injected
``TurnRunner`` with the session record's own ``agent_state`` dict, then
finalize: release each reported unsettled reservation via
``BudgetGuardCore.settle_for(..., was_cancelled=True)``, append the
assistant outcome, and release the lock (``with`` — also on runner
exception, which propagates as 500).

Importing this module never imports ``strands``: the production runner
is injected by composition and lands in sub-slice 4.4c-b.
"""

import copy
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from shared_python.in_memory_ledger import InMemoryLedger

from .agent import invocation_state_for
from .auth import CognitoAuthorizer
from .enqueue import FailClosedTaskEnqueuer, SqsTaskEnqueuer, TaskEnqueuer
from .hooks import TOOL_CATALOG, TOOL_CATALOG_IDS, BudgetGuardCore
from .invites import (
    ADMIN_GROUP,
    CognitoAdmin,
    InviteInvalidParameter,
    is_valid_invite_email,
    log_invite_attempt,
)
from .stores import (
    SESSION_LIST_LIMIT,
    AccountSettings,
    DynamoSessionStore,
    DynamoSettingsStore,
    InMemorySessionStore,
    InMemorySettingsStore,
    SessionRecord,
    SessionStore,
    SessionVersionConflict,
    SettingsStore,
)
from .tasks import DynamoTaskStore, InMemoryTaskStore, TaskStore
from .tool_trajectory import ToolTrajectoryCollector
from .traces import (
    DynamoTraceStore,
    InMemoryTraceStore,
    TraceStore,
    log_trace_access,
    log_trace_record_failure,
)
from .turn_runner import TurnRequest, TurnRunner

logger = logging.getLogger("buyer_api.main")


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str


class SettingsRequest(BaseModel):
    """Partial-merge settings body: present fields replace, absent keep.

    Strict types: ``per_turn_spending_usdc`` is a JSON-number float ≥ 0
    (D7) — a numeric string, bool, or negative value is a 422 with the
    stored settings unchanged. ``postal_code``/``shipping_method`` may be
    explicitly ``null`` to clear. ``customer_profile`` is a dict replace.
    """

    model_config = ConfigDict(strict=True)

    postal_code: str | None = None
    shipping_method: Literal["pickup", "standard", "express"] | None = None
    customer_profile: dict[str, Any] = Field(default_factory=dict)
    per_turn_spending_usdc: float = Field(default=0.0, ge=0)
    # Plan 80 §B.7.3: entries are handler-validated (unknown/non-string
    # ids are named via str() in a 422 detail), so the field accepts any
    # JSON list here while every other field keeps strict typing.
    disabled_tools: list[Any] = Field(default_factory=list)


class SessionStarRequest(BaseModel):
    """Star toggle body (Plan 80 §B.7.8): required strict JSON bool."""

    model_config = ConfigDict(strict=True)

    starred: bool


class InviteRequest(BaseModel):
    """Admin-invite body (Plan 55 §D5.1): strict types, no extra keys.

    ``email`` format is validated handler-side (generic 422); group
    membership is read only from validated claims, never from this body.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    email: str
    admin: bool = False


def _require_sub(claims: dict[str, Any]) -> str:
    """Return the token ``sub`` or raise 401 (missing/empty/non-string)."""
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing subject claim",
        )
    return sub


def _is_admin_claims(claims: dict[str, Any]) -> bool:
    """True only when validated claims carry the ``Admins`` group."""
    groups = claims.get("cognito:groups")
    return isinstance(groups, list) and ADMIN_GROUP in groups


def _invite_response(code: int, status_text: str, payload: InviteRequest) -> JSONResponse:
    return JSONResponse(
        status_code=code,
        content={
            "status": status_text,
            "email": payload.email,
            "admin": payload.admin,
        },
    )


def _run_invite(seam: CognitoAdmin, payload: InviteRequest, sub: str) -> JSONResponse:
    """Drive the invite seam; map typed faults to generic HTTP errors.

    ``InviteInvalidParameter`` → generic 422; any other seam exception
    (or an unrecognized create result) → generic 500. Exception text is
    never echoed into the response or the audit line.
    """
    action = "invites.create"
    try:
        result = seam.create_user(payload.email)
        if result == "created":
            if payload.admin:
                seam.add_to_group(payload.email, ADMIN_GROUP)
            log_invite_attempt(sub, action, "invited", payload.email)
            return _invite_response(201, "invited", payload)
        if result == "exists":
            action = "invites.resend"
            seam.reset_password(payload.email)
            if payload.admin:
                seam.add_to_group(payload.email, ADMIN_GROUP)
            log_invite_attempt(sub, action, "invite_resent", payload.email)
            return _invite_response(200, "invite_resent", payload)
        log_invite_attempt(sub, action, "failed", payload.email)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Invite service unavailable",
        )
    except InviteInvalidParameter:
        log_invite_attempt(sub, action, "invalid_parameter", payload.email)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid email",
        ) from None
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001  (generic 500; never leak seam text)
        log_invite_attempt(sub, action, "failed", payload.email)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Invite service unavailable",
        ) from None


def _resolve_session(
    session_store: SessionStore, session_id: str | None, owner_sub: str
) -> SessionRecord:
    """Create (absent/null id), continue (owned), or reject (403/404).

    Both rejection bodies are generic: no owner, settings, or history
    field is ever revealed (ACC-066).
    """
    if session_id is None:
        return session_store.create(owner_sub)
    record = session_store.get(session_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
        )
    if record.owner_sub != owner_sub:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Session not accessible"
        )
    return record


def _settings_snapshot(settings_store: SettingsStore, sub: str) -> AccountSettings:
    """Fresh per-turn settings copy; defaults when unset (Plan 59: 0.05 USDC).

    The ``customer_profile`` dict and ``disabled_tools`` list are copied
    (normalized to known catalog ids, Plan 80 §B.7.3 read rule) so a
    runner mutating the snapshot can never mutate the stored settings.
    """
    stored = settings_store.get(sub)
    if stored is None:
        return AccountSettings()
    return AccountSettings(
        postal_code=stored.postal_code,
        shipping_method=stored.shipping_method,
        customer_profile=dict(stored.customer_profile),
        per_turn_spending_usdc=float(stored.per_turn_spending_usdc),
        disabled_tools=_catalog_ordered_disabled(stored.disabled_tools),
    )


_CATALOG_ID_SET = frozenset(TOOL_CATALOG_IDS)


def _catalog_ordered_disabled(values: Any) -> list[str]:
    """Known catalog ids from ``values``, deduped, in catalog order.

    Read/write normalization (Plan 80 §B.7.3): non-string entries and ids
    outside the catalog are dropped; repetition/order collapse to the
    catalog order. Always a fresh list.
    """
    known = {
        entry
        for entry in (values or [])
        if isinstance(entry, str) and entry in _CATALOG_ID_SET
    }
    return [tool_id for tool_id in TOOL_CATALOG_IDS if tool_id in known]


def _unknown_disabled_labels(values: Any) -> list[str]:
    """``str(entry)`` for every supplied entry that is not a known id."""
    return [
        str(entry)
        for entry in (values or [])
        if not isinstance(entry, str) or entry not in _CATALOG_ID_SET
    ]


def _present_or(fields: set[str], name: str, value: Any, fallback: Any) -> Any:
    """``value`` when ``name`` was present in the request, else ``fallback``."""
    return value if name in fields else fallback


def _merged_settings(
    stored: AccountSettings | None, payload: SettingsRequest
) -> AccountSettings:
    """Partial merge from the stored settings (or D5 defaults) + payload."""
    base = stored if stored is not None else AccountSettings()
    fields = payload.model_fields_set
    return AccountSettings(
        postal_code=_present_or(
            fields, "postal_code", payload.postal_code, base.postal_code
        ),
        shipping_method=_present_or(
            fields, "shipping_method", payload.shipping_method, base.shipping_method
        ),
        customer_profile=_present_or(
            fields,
            "customer_profile",
            dict(payload.customer_profile),
            dict(base.customer_profile),
        ),
        per_turn_spending_usdc=_present_or(
            fields,
            "per_turn_spending_usdc",
            float(payload.per_turn_spending_usdc),
            float(base.per_turn_spending_usdc),
        ),
        disabled_tools=_present_or(
            fields,
            "disabled_tools",
            _catalog_ordered_disabled(payload.disabled_tools),
            _catalog_ordered_disabled(base.disabled_tools),
        ),
    )


def _settings_payload(settings: AccountSettings) -> dict[str, Any]:
    return {
        "postal_code": settings.postal_code,
        "shipping_method": settings.shipping_method,
        "customer_profile": dict(settings.customer_profile),
        "per_turn_spending_usdc": float(settings.per_turn_spending_usdc),
        "disabled_tools": _catalog_ordered_disabled(settings.disabled_tools),
    }


def _session_title(history: list) -> str:
    """Read-side title (Plan 69 §D-A): first user string content, flattened.

    Whitespace collapses via ``" ".join(content.split())``; empty or
    missing falls back to ``"Nova conversa"``; longer than 80 chars is
    cut to ``flattened[:79].rstrip() + "…"``. Derived, never stored.
    """
    for entry in history or []:
        if not isinstance(entry, dict) or entry.get("role") != "user":
            continue
        content = entry.get("content")
        if not isinstance(content, str):
            continue
        flattened = " ".join(content.split())
        if not flattened:
            return "Nova conversa"
        if len(flattened) > 80:
            return flattened[:79].rstrip() + "…"
        return flattened
    return "Nova conversa"


def _session_display_title(record: SessionRecord) -> str:
    stored = record.title
    if isinstance(stored, str) and stored.strip():
        return stored.strip()
    return _session_title(record.history)


def _session_summary(record: SessionRecord) -> dict[str, Any]:
    return {
        "session_id": record.session_id,
        "title": _session_display_title(record),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "starred": record.starred,
    }


def _unsettled_parts(item: Any) -> tuple[str, str]:
    """``(tool, tool_use_id)`` from a reservation mapping or object."""
    if isinstance(item, dict):
        return item["tool"], item["tool_use_id"]
    return item.tool, item.tool_use_id


def _release_unsettled(ledger: Any, task_id: str, unsettled: list) -> None:
    """Finalization release: settle each reported reservation cancelled."""
    core = BudgetGuardCore(ledger)
    for item in unsettled:
        tool, tool_use_id = _unsettled_parts(item)
        core.settle_for(tool, task_id, tool_use_id, success=False, was_cancelled=True)


def _commit_payload(commit: Any) -> dict[str, Any]:
    if isinstance(commit, dict):
        return dict(commit)
    return commit.model_dump()


def _chat_response(task_id: str, session_id: str, outcome: Any) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "session_id": session_id,
        "status": outcome.status,
        "outcome": {
            "text": outcome.text,
            "clarification": outcome.clarification,
            "commits": [_commit_payload(commit) for commit in outcome.commits],
            "blocked": list(outcome.blocked),
        },
    }


def _comparison_value(outcome: Any, comparison_payload: Any) -> Any:
    """Explicit comparison payload verbatim, else outcome dict, else None."""
    if comparison_payload is not None:
        return comparison_payload
    value = getattr(outcome, "comparison", None)
    return value if isinstance(value, dict) else None


def _finalize_turn(
    ledger: Any,
    trace_store: Any,
    *,
    task_id: str,
    user_id: str,
    cap_usdc: float,
    outcome: Any,
    commits_payload: list[dict[str, Any]] | None = None,
    blocked_payload: list[Any] | None = None,
    tool_calls_payload: list | None = None,
    comparison_payload: Any = None,
    session_id: str | None = None,
) -> float | None:
    """Shared turn finalize (Plan 63 §6.3 step 5).

    Used by the sync ``POST /chat`` now and by the S3 worker finalize
    later. Order is normative: release every reported unsettled
    reservation first, then the metadata-only trace attempt (any fault
    swallowed with one generic log, never breaking the caller).
    Returns the settled spend; ``None`` when the remaining/trace
    computation faulted before spend could be computed.

    ``commits_payload``/``blocked_payload``/``tool_calls_payload``/
    ``comparison_payload`` are optional precomputed payloads (Plan 69
    §D-C; Plan 80 BE-1): when given, the trace uses them verbatim;
    when ``None`` (default), they are computed here from ``outcome``
    (comparison attaches only when the resolved value is not ``None``).
    """
    _release_unsettled(ledger, task_id, outcome.unsettled)
    spend: float | None = None
    try:
        spend = cap_usdc - float(ledger.remaining(task_id))
        trace = {
            "task_id": task_id,
            "user_id": user_id,
            "created_at": datetime.now(UTC).isoformat(),
            "status": outcome.status,
            "cap_usdc": cap_usdc,
            "spend_total_usdc": spend,
            "commits": commits_payload
            if commits_payload is not None
            else [_commit_payload(c) for c in outcome.commits],
            "blocked": blocked_payload
            if blocked_payload is not None
            else list(outcome.blocked),
            "tool_calls": tool_calls_payload
            if tool_calls_payload is not None
            else list(getattr(outcome, "tool_calls", None) or []),
        }
        comparison = _comparison_value(outcome, comparison_payload)
        if comparison is not None:
            trace["comparison"] = comparison
        if session_id is not None:
            trace["session_id"] = session_id
        trace_store.record(trace)
    except Exception:  # noqa: BLE001  (swallow; generic log only)
        log_trace_record_failure()
    return spend


def _poll_outcome(stored_outcome: Any) -> dict[str, Any]:
    """The exact four-key poll outcome subdict from a stored outcome."""
    outcome = stored_outcome if isinstance(stored_outcome, dict) else {}
    return {
        "text": outcome.get("text"),
        "clarification": outcome.get("clarification"),
        "commits": outcome.get("commits") or [],
        "blocked": outcome.get("blocked") or [],
    }


def _poll_spend(record: dict) -> float:
    """Stored terminal spend as float; absent/unusable reads as ``0.0``."""
    try:
        return float(record.get("spend_total_usdc"))
    except (TypeError, ValueError):
        return 0.0


def _poll_body(record: dict) -> dict[str, Any]:
    """Owner poll body for one stored task record (Plan 63 §6.2 shapes)."""
    task_status = record.get("status")
    base = {"task_id": record["task_id"], "session_id": record["session_id"]}
    if task_status == "completed":
        stored_outcome = record.get("outcome")
        stored = stored_outcome if isinstance(stored_outcome, dict) else {}
        outcome_status = stored.get("status")
        if not isinstance(outcome_status, str):
            outcome_status = "completed"
        return {
            **base,
            "status": outcome_status,
            "outcome": _poll_outcome(stored),
            "task_status": "completed",
        }
    if task_status == "failed":
        return {
            **base,
            "status": "failed",
            "task_status": "failed",
            "outcome": _poll_outcome(record.get("outcome")),
            "spend_total_usdc": _poll_spend(record),
        }
    return {**base, "task_status": task_status}


def _dynamo_client_for(env, dynamo_client, table_name):
    """Injected Table when given, else the lazy production resource factory."""
    if dynamo_client is not None:
        return dynamo_client
    import boto3  # lazy: production dynamo path only (signer.py precedent)

    resource = boto3.resource(
        "dynamodb",
        region_name=env.get("AWS_REGION") or None,
        endpoint_url=env.get("DYNAMODB_ENDPOINT_URL") or None,
    )
    return resource.Table(table_name)


def _ledger_backend(environ):
    """Shared ``(env, backend)`` resolution for ledger/trace stores.

    Validates ``LEDGER_BACKEND`` exactly as the ledger resolver always
    has: unset/empty means ``memory``; anything but ``memory``/``dynamo``
    fails at factory build with the pinned ``ValueError`` message.
    """
    env = os.environ if environ is None else environ
    backend = env.get("LEDGER_BACKEND") or "memory"
    if backend not in ("memory", "dynamo"):
        raise ValueError(
            f"unknown LEDGER_BACKEND {backend!r}: expected 'memory' or 'dynamo'"
        )
    return env, backend


def _task_ledger_table(env, dynamo_client):
    """Shared ``task-ledger`` Table via the lazy dynamo client factory."""
    table_name = env.get("DYNAMODB_TASK_LEDGER_TABLE") or "task-ledger"
    return _dynamo_client_for(env, dynamo_client, table_name)


def _resolve_ledger_and_table(ledger=None, *, dynamo_client=None, environ=None):
    """Resolve the ledger and (for the dynamo backend) its shared Table.

    Returns ``(ledger, table_or_None)``; the table is the exact object
    the ledger wraps so the trace store can share it without a second
    boto3 resource-factory call.
    """
    if ledger is not None:
        return ledger, None
    env, backend = _ledger_backend(environ)
    if backend == "memory":
        return InMemoryLedger(), None
    client = _task_ledger_table(env, dynamo_client)
    from shared_python.dynamo_ledger import DynamoLedger  # lazy, dynamo branch only

    return DynamoLedger(client), client


def _resolve_ledger(ledger=None, *, dynamo_client=None, environ=None):
    resolved, _table = _resolve_ledger_and_table(
        ledger, dynamo_client=dynamo_client, environ=environ
    )
    return resolved


def _resolve_trace_store(
    trace_store=None, *, ledger=None, table=None, dynamo_client=None, environ=None
):
    """Resolve the trace store (Plan 59 §D-B), mirroring ledger env logic.

    Injected store wins; an injected ledger (tests) keeps traces
    in-memory so no boto3 resource is constructed; the dynamo backend
    reuses the ledger's already-resolved Table when given.
    """
    if trace_store is not None:
        return trace_store
    if ledger is not None:
        return InMemoryTraceStore()
    env, backend = _ledger_backend(environ)
    if backend == "memory":
        return InMemoryTraceStore()
    if table is not None:
        return DynamoTraceStore(table)
    return DynamoTraceStore(_task_ledger_table(env, dynamo_client))


def _user_settings_table(env):
    """Own ``user-settings`` Table via the lazy dynamo client factory.

    The ledger client is never reused here: settings resolution passes
    ``None`` so the factory builds the settings table under its own
    ``DYNAMODB_USER_SETTINGS_TABLE`` name (Plan 62 §6.3).
    """
    table_name = env.get("DYNAMODB_USER_SETTINGS_TABLE") or "user-settings"
    return _dynamo_client_for(env, None, table_name)


def _resolve_settings_store(
    settings_store=None, *, ledger=None, settings_table=None, environ=None
):
    """Resolve the settings store (Plan 62 §6.3 pinned precedence).

    1. An injected store wins. 2. An injected ``settings_table`` yields
    a ``DynamoSettingsStore`` over it. 3. An injected ledger (test
    precedent) keeps settings in-memory. 4. The memory backend keeps
    settings in-memory. 5. The dynamo backend yields a
    ``DynamoSettingsStore`` over its **own** ``user-settings`` Table.
    """
    if settings_store is not None:
        return settings_store
    if settings_table is not None:
        return DynamoSettingsStore(settings_table)
    if ledger is not None:
        return InMemorySettingsStore()
    env, backend = _ledger_backend(environ)
    if backend == "memory":
        return InMemorySettingsStore()
    return DynamoSettingsStore(_user_settings_table(env))


def _resolve_session_store(
    session_store=None, *, ledger=None, table=None, dynamo_client=None, environ=None
):
    """Resolve the session store (Plan 68 §3.6), mirroring traces.

    Injected store wins; an injected ledger (tests) keeps sessions
    in-memory; the dynamo backend reuses the ledger's already-resolved
    shared Table when given (no second factory lookup), else builds it
    via the lazy ``_task_ledger_table`` fallback.
    """
    if session_store is not None:
        return session_store
    if ledger is not None:
        return InMemorySessionStore()
    env, backend = _ledger_backend(environ)
    if backend == "memory":
        return InMemorySessionStore()
    if table is not None:
        return DynamoSessionStore(table)
    return DynamoSessionStore(_task_ledger_table(env, dynamo_client))


def _resolve_task_store(
    task_store=None, *, ledger=None, table=None, dynamo_client=None, environ=None
):
    """Resolve the task store (Plan 68 S0b §4), mirroring traces.

    Injected store wins; an injected ledger (tests) keeps tasks
    in-memory; the dynamo backend reuses the ledger's already-resolved
    shared Table when given (no second factory lookup), else builds it
    via the lazy ``_task_ledger_table`` fallback.
    """
    if task_store is not None:
        return task_store
    if ledger is not None:
        return InMemoryTaskStore()
    env, backend = _ledger_backend(environ)
    if backend == "memory":
        return InMemoryTaskStore()
    if table is not None:
        return DynamoTaskStore(table)
    return DynamoTaskStore(_task_ledger_table(env, dynamo_client))


def _resolve_task_enqueuer(task_enqueuer: TaskEnqueuer | None = None, *, environ=None):
    """Resolve the async enqueue seam (Plan 63 S1 §6.2).

    An injected enqueuer wins. Otherwise ``CHAT_TASK_QUEUE_URL`` (the
    pinned literal S2 sets per stack) selects the lazy SQS enqueuer —
    no client is constructed at resolve time. Unset/empty fails closed
    (see ``enqueue`` module docstring: a silent no-op would orphan).
    """
    if task_enqueuer is not None:
        return task_enqueuer
    env = os.environ if environ is None else environ
    queue_url = env.get("CHAT_TASK_QUEUE_URL") or ""
    if queue_url:
        return SqsTaskEnqueuer(
            queue_url,
            region_name=env.get("AWS_REGION") or None,
            endpoint_url=env.get("SQS_ENDPOINT_URL") or None,
        )
    return FailClosedTaskEnqueuer()


def _log_task_unavailable() -> None:
    """One generic line for a swallowed/mapped task-store or queue fault."""
    logger.warning("task service unavailable")


def _task_unavailable() -> HTTPException:
    _log_task_unavailable()
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Task service unavailable",
    )


def _log_session_unavailable() -> None:
    """One generic line for a swallowed/mapped session-store fault."""
    logger.warning("session unavailable")


def _session_unavailable() -> HTTPException:
    _log_session_unavailable()
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Session unavailable",
    )


def _persist_session(
    session_store: SessionStore,
    record: SessionRecord,
    user_entry: dict,
    assistant_entry: dict,
) -> None:
    """Success-finalize save with reload-retry-once (Plan 68 §3.6).

    A version conflict reloads fresh state, replaces ``agent_state``
    wholesale with this turn's final trio, appends this turn's two
    entries after the fresh history, and saves once more. Any second
    fault (conflict, too-large, schema, missing, other) maps to the
    generic 500 — exception text never leaks.
    """
    try:
        session_store.save(record)
        return
    except SessionVersionConflict:
        pass
    except Exception:  # noqa: BLE001  (generic 500; never leak store text)
        raise _session_unavailable() from None
    try:
        fresh = session_store.get(record.session_id)
    except Exception:  # noqa: BLE001  (incl. unsupported-schema ValueError)
        raise _session_unavailable() from None
    if fresh is None:
        raise _session_unavailable()
    fresh.agent_state = copy.deepcopy(record.agent_state)
    fresh.history = fresh.history + [
        copy.deepcopy(user_entry),
        copy.deepcopy(assistant_entry),
    ]
    try:
        session_store.save(fresh)
    except Exception:  # noqa: BLE001  (second fault -> generic 500)
        raise _session_unavailable() from None


def create_app(
    *,
    verify_fn: Callable[[str], dict[str, Any]] | None = None,
    settings_store: SettingsStore | None = None,
    session_store: SessionStore | None = None,
    ledger: Any = None,
    dynamo_client: Any = None,
    trace_store: TraceStore | None = None,
    task_store: TaskStore | None = None,
    task_enqueuer: TaskEnqueuer | None = None,
    settings_table: Any = None,
    turn_runner: TurnRunner,
    remaining_credits: int = 1000,
    cognito_admin: CognitoAdmin | None = None,
) -> FastAPI:
    """Build the buyer chat app around injected seams (no implicit LLM)."""
    # Ledger resolves BEFORE settings (Plan 62 §6.3): unknown-backend
    # ValueError and lazy-factory boom surface exactly as before.
    resolved_ledger, resolved_table = _resolve_ledger_and_table(
        ledger, dynamo_client=dynamo_client
    )
    resolved_settings: SettingsStore = _resolve_settings_store(
        settings_store, ledger=ledger, settings_table=settings_table
    )
    resolved_sessions: SessionStore = _resolve_session_store(
        session_store, ledger=ledger, table=resolved_table
    )
    # Table already resolved above; the dynamo_client fallback in
    # _resolve_trace_store is unreachable from here.
    resolved_traces = _resolve_trace_store(
        trace_store,
        ledger=ledger,
        table=resolved_table,
    )
    resolved_tasks = _resolve_task_store(
        task_store,
        ledger=ledger,
        table=resolved_table,
    )
    resolved_enqueuer = _resolve_task_enqueuer(task_enqueuer)
    authorizer = CognitoAuthorizer("", "", "", verify_fn=verify_fn)
    # Factory-local dependency singleton (ruff B008), never module-level.
    auth_dependency = Depends(authorizer)

    app = FastAPI(title="desafio-2 buyer-api")
    # S0b: resolved for S1 consumption; S1 wires the async task routes
    # below to the same held instances (no second resolution).
    app.state.task_store = resolved_tasks
    app.state.task_enqueuer = resolved_enqueuer

    @app.post("/chat")
    def chat(
        payload: ChatRequest, claims: dict[str, Any] = auth_dependency
    ) -> dict[str, Any]:
        sub = _require_sub(claims)
        try:
            record = _resolve_session(resolved_sessions, payload.session_id, sub)
        except ValueError:  # unsupported session schema_version (Plan 68 §3.5)
            raise _session_unavailable() from None
        with record.lock:
            snapshot = _settings_snapshot(resolved_settings, sub)
            task_id = str(uuid4())
            resolved_ledger.set_cap(task_id, float(snapshot.per_turn_spending_usdc))
            invocation_state = invocation_state_for(
                user_id=sub,
                task_id=task_id,
                user_postal_code=snapshot.postal_code,
                shipping_method=snapshot.shipping_method,
                customer_profile=dict(snapshot.customer_profile),
                remaining_credits=remaining_credits,
            )
            user_entry = {"role": "user", "content": payload.message}
            history_snapshot = copy.deepcopy(record.history)
            record.history.append(user_entry)
            tool_collector = ToolTrajectoryCollector()
            request = TurnRequest(
                message=payload.message,
                task_id=task_id,
                session_id=record.session_id,
                user_id=sub,
                invocation_state=invocation_state,
                ledger=resolved_ledger,
                agent_state=record.agent_state,
                settings_snapshot=snapshot,
                tool_trajectory=tool_collector,
                history=history_snapshot,
            )
            try:
                outcome = turn_runner.run(request)
            except Exception:
                # Best-effort single save (Plan 68 §3.6): preserves the
                # user append + pre-crash agent_state mutations exactly
                # as live-object persistence did; any store fault is
                # swallowed with one generic log, original error wins.
                try:
                    resolved_sessions.save(record)
                except Exception:  # noqa: BLE001  (swallow; generic log only)
                    _log_session_unavailable()
                raise
            # Plan 69 §D-C: compute the outcome payloads once; the TRACE
            # record (via _finalize_turn) and the assistant history entry
            # share them verbatim.
            commits_payload = [_commit_payload(c) for c in outcome.commits]
            blocked_payload = list(outcome.blocked)
            _finalize_turn(
                resolved_ledger,
                resolved_traces,
                task_id=task_id,
                user_id=sub,
                cap_usdc=float(snapshot.per_turn_spending_usdc),
                outcome=outcome,
                commits_payload=commits_payload,
                blocked_payload=blocked_payload,
                tool_calls_payload=list(
                    getattr(outcome, "tool_calls", None) or []
                ),
                comparison_payload=getattr(outcome, "comparison", None),
                session_id=record.session_id,
            )
            assistant_entry = {
                "role": "assistant",
                "content": outcome.text,
                "status": outcome.status,
                "clarification": outcome.clarification,
                "task_id": task_id,
                "commits": commits_payload,
                "blocked": blocked_payload,
            }
            record.history.append(assistant_entry)
            _persist_session(
                resolved_sessions, record, user_entry, assistant_entry
            )
            return _chat_response(task_id, record.session_id, outcome)

    @app.post("/chat/tasks", status_code=status.HTTP_202_ACCEPTED)
    def create_chat_task(
        payload: ChatRequest, claims: dict[str, Any] = auth_dependency
    ) -> dict[str, Any]:
        # Order (Plan 63 §6.2): auth dep 401 -> sub 401 -> session
        # resolve (403/404 generic; unsupported schema -> generic 500)
        # -> settings snapshot -> mint -> TASK create -> ledger cap ->
        # enqueue -> 202. No session lock is taken (FIFO + session
        # version carry ordering; the worker never re-reads settings).
        sub = _require_sub(claims)
        try:
            record = _resolve_session(resolved_sessions, payload.session_id, sub)
        except ValueError:  # unsupported session schema_version (Plan 68 §3.5)
            raise _session_unavailable() from None
        snapshot = _settings_snapshot(resolved_settings, sub)
        task_id = str(uuid4())
        now = datetime.now(UTC).isoformat()
        cap_usdc = float(snapshot.per_turn_spending_usdc)
        task_record = {
            "task_id": task_id,
            "user_id": sub,
            "session_id": record.session_id,
            "created_at": now,
            "updated_at": now,
            "cap_usdc": cap_usdc,
            "message": payload.message,
            "invocation_state": invocation_state_for(
                user_id=sub,
                task_id=task_id,
                user_postal_code=snapshot.postal_code,
                shipping_method=snapshot.shipping_method,
                customer_profile=copy.deepcopy(dict(snapshot.customer_profile)),
                remaining_credits=remaining_credits,
            ),
            "settings_snapshot": {
                "postal_code": snapshot.postal_code,
                "shipping_method": snapshot.shipping_method,
                "customer_profile": copy.deepcopy(dict(snapshot.customer_profile)),
                "per_turn_spending_usdc": cap_usdc,
                "disabled_tools": list(snapshot.disabled_tools),
            },
            "agent_state": copy.deepcopy(record.agent_state),
            "session_version": int(record.version),
        }
        try:
            resolved_tasks.create(task_record)
        except Exception:  # noqa: BLE001  (generic 500; nothing enqueued/capped)
            raise _task_unavailable() from None
        try:
            resolved_ledger.set_cap(task_id, cap_usdc)
            resolved_enqueuer.enqueue(task_id, session_id=record.session_id)
        except Exception:  # noqa: BLE001  (fail the task; never leak seam text)
            try:
                resolved_tasks.fail(
                    task_id,
                    blocked_entry={"blocked": "enqueue_failed"},
                    spend_total_usdc=0.0,
                    finished_at=datetime.now(UTC).isoformat(),
                )
            except Exception:  # noqa: BLE001  (swallow; generic log only)
                _log_task_unavailable()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Task service unavailable",
            ) from None
        return {"task_id": task_id, "session_id": record.session_id, "status": "queued"}

    @app.get("/chat/tasks/{task_id}")
    def get_chat_task(
        task_id: str, claims: dict[str, Any] = auth_dependency
    ) -> dict[str, Any]:
        # Owner-only poll (Plan 63 §6.2): unknown and foreign ids share
        # ONE generic 404 (existence-oracle-free); any store fault
        # (incl. unsupported task schema) is a generic 500.
        sub = _require_sub(claims)
        try:
            record = resolved_tasks.get(task_id)
        except Exception:  # noqa: BLE001  (generic 500; never leak store text)
            raise _task_unavailable() from None
        if record is None or record.get("user_id") != sub:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Task not found"
            )
        return _poll_body(record)

    @app.get("/settings")
    def get_settings(
        claims: dict[str, Any] = auth_dependency,
    ) -> dict[str, Any]:
        # Plan 62 §6.2: same auth dep + sub as PUT (401 before any store
        # read); own-user only — the sub comes from validated claims,
        # never from the request. Stored values, else D5 defaults.
        sub = _require_sub(claims)
        return _settings_payload(_settings_snapshot(resolved_settings, sub))

    @app.put("/settings")
    def put_settings(
        payload: SettingsRequest, claims: dict[str, Any] = auth_dependency
    ) -> dict[str, Any]:
        sub = _require_sub(claims)
        # Plan 80 §B.7.3: validate disabled_tools BEFORE any store read
        # write — unknown/non-string ids 422 naming every unknown via
        # str(), stored settings unchanged (no partial write).
        if "disabled_tools" in payload.model_fields_set:
            unknown = _unknown_disabled_labels(payload.disabled_tools)
            if unknown:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Unknown disabled_tools: {', '.join(unknown)}",
                )
        stored = resolved_settings.get(sub)
        saved = resolved_settings.save(sub, _merged_settings(stored, payload))
        return _settings_payload(saved)

    @app.get("/tools")
    def get_tools(
        claims: dict[str, Any] = auth_dependency,
    ) -> list[dict[str, Any]]:
        # Plan 80 §B.7.4: same auth dep + sub as /settings (401 before
        # any store read); bare array in catalog order, enabled tracked
        # against the caller's normalized disabled_tools.
        sub = _require_sub(claims)
        disabled = set(_settings_snapshot(resolved_settings, sub).disabled_tools)
        return [
            {
                "id": tool_id,
                "kind": kind,
                "price_usdc": price,
                "enabled": tool_id not in disabled,
            }
            for tool_id, kind, price in TOOL_CATALOG
        ]

    @app.post("/admin/invites")
    def post_invite(
        payload: InviteRequest, claims: dict[str, Any] = auth_dependency
    ) -> JSONResponse:
        # Order (Plan 55 §D5.1): auth dep 401 -> sub -> Admins group 403
        # (groups only from validated claims) -> email format 422 ->
        # seam (None fails closed generic 500) -> Cognito calls.
        sub = _require_sub(claims)
        if not _is_admin_claims(claims):
            log_invite_attempt(sub, "invites.create", "forbidden", payload.email)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        if not is_valid_invite_email(payload.email):
            log_invite_attempt(sub, "invites.create", "invalid_email", payload.email)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid email",
            )
        if cognito_admin is None:
            log_invite_attempt(sub, "invites.create", "unavailable", payload.email)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Invite service unavailable",
            )
        return _run_invite(cognito_admin, payload, sub)

    @app.get("/admin/traces")
    def get_traces(
        user_id: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=100),
        claims: dict[str, Any] = auth_dependency,
    ) -> dict[str, Any]:
        # Order (Plan 59 §D-C): auth dep 401 -> sub 401 -> Admins group
        # 403 (store not read) -> blank user_id 422 -> store read.
        # Framework limit validation 422 precedes this handler (R6).
        sub = _require_sub(claims)
        if not _is_admin_claims(claims):
            log_trace_access(sub, user_id, "forbidden", 0)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        if user_id is not None and not user_id.strip():
            log_trace_access(sub, user_id, "invalid", 0)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid user_id",
            )
        try:
            traces = resolved_traces.list_traces(user_id=user_id, limit=limit)
        except Exception:  # noqa: BLE001  (generic 500; never leak store text)
            log_trace_access(sub, user_id, "failed", 0)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Trace service unavailable",
            ) from None
        log_trace_access(sub, user_id, "ok", len(traces))
        return {
            "traces": traces,
            "count": len(traces),
            "limit": limit,
            "user_id": user_id,
        }

    @app.get("/sessions")
    def list_sessions(
        claims: dict[str, Any] = auth_dependency,
    ) -> dict[str, Any]:
        # Plan 69 §D-A: own summaries only, from the token sub; no
        # client params are declared (undeclared ones are ignored).
        sub = _require_sub(claims)
        try:
            records = resolved_sessions.list_by_owner(
                sub, limit=SESSION_LIST_LIMIT
            )
        except Exception:  # noqa: BLE001  (generic 500; never leak store text)
            raise _session_unavailable() from None
        sessions = [_session_summary(record) for record in records]
        return {
            "sessions": sessions,
            "count": len(sessions),
            "limit": SESSION_LIST_LIMIT,
        }

    @app.get("/sessions/{session_id}")
    def get_session(
        session_id: str, claims: dict[str, Any] = auth_dependency
    ) -> dict[str, Any]:
        # Plan 69 §D-A: _resolve_session without the create branch —
        # unknown 404 / foreign 403 generics; faults generic 500.
        sub = _require_sub(claims)
        try:
            record = _resolve_session(resolved_sessions, session_id, sub)
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001  (incl. ValueError; generic 500)
            raise _session_unavailable() from None
        return {
            "session_id": record.session_id,
            "title": _session_display_title(record),
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "agent_state": copy.deepcopy(record.agent_state),
            "history": copy.deepcopy(record.history),
        }

    @app.patch("/sessions/{session_id}")
    def patch_session_star(
        session_id: str,
        payload: SessionStarRequest,
        claims: dict[str, Any] = auth_dependency,
    ) -> dict[str, Any]:
        # Plan 80 §B.7.8: own-scope star toggle. Nonexistent AND
        # foreign both 404 with identical bodies (no existence
        # oracle; deliberately not _resolve_session's foreign-403).
        sub = _require_sub(claims)
        saved: SessionRecord | None = None
        for _attempt in range(3):
            try:
                record = resolved_sessions.get(session_id)
            except Exception:  # noqa: BLE001  (generic 500; never leak store text)
                raise _session_unavailable() from None
            if record is None or record.owner_sub != sub:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Session not found",
                )
            record.starred = payload.starred
            try:
                saved = resolved_sessions.save(record)
                break
            except SessionVersionConflict:
                continue
            except Exception:  # noqa: BLE001  (generic 500; never leak store text)
                raise _session_unavailable() from None
        if saved is None:
            raise _session_unavailable()
        return _session_summary(saved)

    @app.get("/traces")
    def get_own_traces(
        session_id: str | None = Query(default=None),
        claims: dict[str, Any] = auth_dependency,
    ) -> dict[str, Any]:
        # Plan 69 §D-D: own traces from the token sub, fixed limit 20,
        # admin response shape; no 403 path; audit mirrors §D-C.
        sub = _require_sub(claims)
        if session_id is not None and not session_id.strip():
            log_trace_access(sub, sub, "invalid", 0)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid session_id",
            )
        try:
            traces = resolved_traces.list_traces(
                user_id=sub, limit=20, session_id=session_id
            )
        except Exception:  # noqa: BLE001  (generic 500; never leak store text)
            log_trace_access(sub, sub, "failed", 0)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Trace service unavailable",
            ) from None
        log_trace_access(sub, sub, "ok", len(traces))
        return {
            "traces": traces,
            "count": len(traces),
            "limit": 20,
            "user_id": sub,
        }

    return app
