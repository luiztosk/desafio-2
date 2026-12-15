"""Buyer-api-owned turn trace store (Plan 59 §D-B/§D-C).

One record per completed ``/chat`` turn (task, user, timestamp,
status, cap, settled spend, commits, blocked — never message or
assistant text — plus the additive bounded ``tool_calls`` enrichment
of Plan 80), written at turn finalize and read back by admins only
via ``GET /admin/traces``. Legacy records without ``session_id`` are
returned unfiltered and excluded when a session filter is supplied.
The in-memory store serves the ``memory``
ledger backend; ``DynamoTraceStore`` writes ``sk=TRACE`` items onto
the same ``task-ledger`` table and lists them by bounded sequential
scan. Importing this module never imports boto3.

Audit lines carry only SHA-256 fingerprint prefixes of the actor and
filter subs — never a raw ``sub``, message text, or commits content.
"""

import copy
import hashlib
import json
import logging
import threading
from decimal import Decimal
from typing import Any, Protocol

logger = logging.getLogger("buyer_api.traces")

MAX_SCAN_ITEMS = 10_000
TRACE_TOOL_CALLS_MAX_CHARS = 60_000

_RECORD_FIELDS = (
    "task_id",
    "user_id",
    "session_id",
    "created_at",
    "status",
    "cap_usdc",
    "spend_total_usdc",
    "commits",
    "blocked",
    "tool_calls",
    "comparison",
)

_COMPACT_DUMPS_KWARGS: dict[str, Any] = {
    "ensure_ascii": False,
    "separators": (",", ":"),
}


def _bounded_tool_calls(value: object) -> list:
    """Serialized-bounded copy of a ``tool_calls`` fragment.

    Non-list values degrade to ``[]``; an oversize list drops tail
    entries until the compact serialization fits the fragment bound;
    a serialization failure degrades to ``[]``.
    """
    if not isinstance(value, list):
        return []
    bounded = list(value)
    try:
        while bounded and (
            len(json.dumps(bounded, **_COMPACT_DUMPS_KWARGS))
            > TRACE_TOOL_CALLS_MAX_CHARS
        ):
            bounded.pop()
    except Exception:  # noqa: BLE001  (enrichment degrades, record writes)
        return []
    return bounded


def _matches_scope(record: dict, user_id: str | None, session_id: str | None) -> bool:
    return (user_id is None or record.get("user_id") == user_id) and (
        session_id is None or record.get("session_id") == session_id
    )


class TraceStore(Protocol):
    """Completed-turn trace persistence seam (structural)."""

    def record(self, trace: dict) -> None:
        """Persist one completed-turn trace record."""
        ...

    def list_traces(
        self, *, user_id: str | None, limit: int, session_id: str | None = None
    ) -> list[dict]:
        """Return traces newest-first, already truncated to ``limit``."""
        ...


def fingerprint(value: str) -> str:
    """Correlatable fingerprint: ``sha256(value)[:12]`` hex."""
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def log_trace_access(
    actor_sub: str, filter_user_id: str | None, outcome: str, count: int
) -> None:
    """Emit one structured audit line (fingerprints only, never raw subs)."""
    filter_print = (
        fingerprint(filter_user_id) if filter_user_id is not None else "none"
    )
    logger.info(
        "trace access actor=%s filter=%s outcome=%s count=%s",
        fingerprint(actor_sub),
        filter_print,
        outcome,
        count,
    )


def log_trace_record_failure() -> None:
    """Emit one generic line for a swallowed trace-record failure."""
    logger.warning("trace record failed")


def _sort_newest_first(traces: list[dict]) -> list[dict]:
    """Sort by ``created_at`` desc; ties break by ``task_id`` desc."""
    return sorted(
        traces,
        key=lambda trace: (trace.get("created_at", ""), trace.get("task_id", "")),
        reverse=True,
    )


class InMemoryTraceStore:
    """Dict + lock trace store keyed by ``task_id``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_task_id: dict[str, dict] = {}

    def record(self, trace: dict) -> None:
        with self._lock:
            stored = copy.deepcopy(trace)
            if "tool_calls" in stored:
                stored["tool_calls"] = _bounded_tool_calls(stored["tool_calls"])
            self._by_task_id[trace["task_id"]] = stored

    def list_traces(
        self, *, user_id: str | None, limit: int, session_id: str | None = None
    ) -> list[dict]:
        with self._lock:
            traces = [
                copy.deepcopy(trace)
                for trace in self._by_task_id.values()
                if _matches_scope(trace, user_id, session_id)
            ]
        return _sort_newest_first(traces)[:limit]


def _to_dynamo_numbers(value: object) -> object:
    """Recursively convert numbers to ``Decimal(str(...))`` for DynamoDB."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _to_dynamo_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_to_dynamo_numbers(item) for item in value]
    return value


def _from_dynamo_numbers(value: object) -> object:
    """Recursively convert ``Decimal`` read-back values to ``float``."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _from_dynamo_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_from_dynamo_numbers(item) for item in value]
    return value


def _scan_page_items(response: object) -> list:
    """Items of one scan response (empty for a non-dict response)."""
    if isinstance(response, dict):
        return response.get("Items", [])
    return []


def _trace_from_dynamo_item(
    item: dict, user_id: str | None, session_id: str | None = None
) -> dict | None:
    """Trace record for one scanned item, or None when filtered out."""
    if item.get("sk") != "TRACE":
        return None
    if not _matches_scope(item, user_id, session_id):
        return None
    return {
        field_name: _from_dynamo_numbers(item[field_name])
        for field_name in _RECORD_FIELDS
        if field_name in item
    }


def _collect_scan_page(
    items: list, user_id: str | None, scanned: int, session_id: str | None = None
) -> tuple[list[dict], int]:
    """Collect one page's traces within the scan budget.

    ``scanned`` counts every item examined (TRACE or not); collection
    stops as soon as the budget is exhausted, mid-page included.
    """
    collected: list[dict] = []
    for item in items:
        if scanned >= MAX_SCAN_ITEMS:
            break
        scanned += 1
        trace = _trace_from_dynamo_item(item, user_id, session_id)
        if trace is not None:
            collected.append(trace)
    return collected, scanned


class DynamoTraceStore:
    """``sk=TRACE`` trace records on the shared ``task-ledger`` table."""

    def __init__(self, table: object) -> None:
        self._table = table

    def record(self, trace: dict) -> None:
        item: dict[str, object] = {
            "pk": f"TASK#{trace['task_id']}",
            "sk": "TRACE",
        }
        for field_name in _RECORD_FIELDS:
            if field_name in trace:
                value = trace[field_name]
                if field_name == "tool_calls":
                    value = _bounded_tool_calls(value)
                item[field_name] = _to_dynamo_numbers(value)
        self._table.put_item(Item=item)

    def list_traces(
        self, *, user_id: str | None, limit: int, session_id: str | None = None
    ) -> list[dict]:
        collected: list[dict] = []
        scanned = 0
        start_key = None
        while True:
            scan_kwargs: dict[str, object] = {}
            if start_key is not None:
                scan_kwargs["ExclusiveStartKey"] = start_key
            response = self._table.scan(**scan_kwargs)
            page, scanned = _collect_scan_page(
                _scan_page_items(response), user_id, scanned, session_id
            )
            collected.extend(page)
            if scanned >= MAX_SCAN_ITEMS:
                break
            start_key = (
                response.get("LastEvaluatedKey")
                if isinstance(response, dict)
                else None
            )
            if not start_key:
                break
        return _sort_newest_first(collected)[:limit]
