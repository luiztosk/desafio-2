"""Settings and session stores for the buyer chat front door (Plan 24 §2.2).

Protocols plus the in-memory implementation and the DynamoDB-backed
``DynamoSettingsStore`` (Plan 62 §6.1/§6.2, over the RETAIN
``user-settings`` table keyed by ``user_id`` = token ``sub``). These
seams are the only surface ``main`` depends on. Defaults are the D5
unset-settings values: no postal code, no shipping method, empty
profile, and a 0.05 USDC per-turn spending allowance for accounts with
no saved settings (an explicitly stored 0.0 disables paid tools).
"""

import copy
import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol
from uuid import uuid4

from botocore.exceptions import ClientError

from .traces import _from_dynamo_numbers, _scan_page_items, _to_dynamo_numbers


@dataclass
class AccountSettings:
    """Per-account settings keyed by the token ``sub`` in the store."""

    postal_code: str | None = None
    shipping_method: str | None = None
    customer_profile: dict = field(default_factory=dict)
    # D7 (human gate): a JSON-number float, deviating from the §6
    # Decimal-string recommendation. The ledger consumes it as float.
    per_turn_spending_usdc: float = 0.05
    # Tool ids the user disabled (Plan 80 §B.7.2); [] = all enabled.
    disabled_tools: list[str] = field(default_factory=list)


class SettingsStore(Protocol):
    """Per-account settings persistence seam."""

    def get(self, sub: str) -> AccountSettings | None: ...

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings: ...


class InMemorySettingsStore:
    """Dict + lock settings store keyed by token ``sub``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_sub: dict[str, AccountSettings] = {}

    def get(self, sub: str) -> AccountSettings | None:
        with self._lock:
            return self._by_sub.get(sub)

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings:
        with self._lock:
            self._by_sub[sub] = settings
            return settings


def _profile_from_item(item: dict) -> dict:
    """Stored ``customer_profile`` as plain values ({} when absent/null)."""
    profile = item.get("customer_profile")
    if not isinstance(profile, dict):
        return {}
    converted = _from_dynamo_numbers(profile)
    return converted if isinstance(converted, dict) else {}


def _cap_from_item(item: dict) -> float:
    """Stored cap as float; the 0.05 default when the field is absent."""
    if "per_turn_spending_usdc" not in item:
        return AccountSettings().per_turn_spending_usdc
    return float(item["per_turn_spending_usdc"])


def _disabled_tools_from_item(item: dict) -> list[str]:
    """Stored ``disabled_tools`` string list ([] when absent/non-list)."""
    raw = item.get("disabled_tools")
    if not isinstance(raw, list):
        return []
    return [entry for entry in raw if isinstance(entry, str)]


def _settings_from_item(item: dict) -> AccountSettings:
    """Settings for one stored item; defaults fill absent fields.

    Explicit ``null`` postal/shipping values are preserved (``get``
    yields ``None`` for both absent and explicit-null, which is exactly
    the unset semantics), and a stored ``0.0`` cap stays ``0.0``.
    """
    return AccountSettings(
        postal_code=item.get("postal_code"),
        shipping_method=item.get("shipping_method"),
        customer_profile=_profile_from_item(item),
        per_turn_spending_usdc=_cap_from_item(item),
        disabled_tools=_disabled_tools_from_item(item),
    )


class DynamoSettingsStore:
    """``user-settings`` table store keyed by ``user_id`` = token ``sub``.

    Structural table seam (``get_item``/``put_item`` only; no boto3
    import at module level): ``get`` is a consistent read returning
    ``None`` for a missing item and D5 defaults for absent fields of a
    partial item; ``save`` is a full-replace ``put_item`` whose item
    fields are ``user_id``, ``postal_code``, ``shipping_method``,
    ``customer_profile`` (deep-copied, numbers as ``Decimal``), and
    ``per_turn_spending_usdc`` as ``Decimal(str(float))``.
    """

    def __init__(self, table: object) -> None:
        self._table = table

    def get(self, sub: str) -> AccountSettings | None:
        response = self._table.get_item(Key={"user_id": sub}, ConsistentRead=True)
        item = response.get("Item") if isinstance(response, dict) else None
        if item is None:
            return None
        return _settings_from_item(item)

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings:
        item = {
            "user_id": sub,
            "postal_code": settings.postal_code,
            "shipping_method": settings.shipping_method,
            "customer_profile": _to_dynamo_numbers(
                copy.deepcopy(settings.customer_profile)
            ),
            "per_turn_spending_usdc": Decimal(
                str(float(settings.per_turn_spending_usdc))
            ),
            "disabled_tools": list(settings.disabled_tools or []),
        }
        self._table.put_item(Item=item)
        return settings


# Char-count proxy under DynamoDB's 400KB item ceiling (Plan 68 §3.4):
# a save whose serialized agent_state+history fragment exceeds this is
# rejected pre-write instead of hitting the service-side cliff.
SESSION_ITEM_SIZE_GUARD_CHARS = 350_000

# Owner-list bounds (Plan 69 §D-B): server-fixed page size echoed by
# GET /sessions, and the Dynamo scan budget mirroring traces.MAX_SCAN_ITEMS.
SESSION_LIST_LIMIT = 100
SESSION_LIST_MAX_SCAN_ITEMS = 10_000

_TRIO_DEFAULTS = {"product_id": None, "locked_store": None, "coupon_code": None}

# Single-sourced schema for runner sync-back (Plan 77 section 13): the
# commit trio plus the draft-lock trio, nothing else.
AGENT_STATE_SYNC_KEYS = (
    *_TRIO_DEFAULTS,
    "draft_product_id",
    "draft_store",
    "draft_product_name",
)


class SessionVersionConflict(Exception):
    """A save whose version is no longer current (incl. missing item)."""


class SessionItemTooLarge(Exception):
    """A Dynamo save rejected by the pre-write size guard (§3.4)."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class SessionRecord:
    """One chat session snapshot: identity, agent state, history, lock.

    Stores return detached copies (snapshot semantics, Plan 68 D3):
    the turn runner mutates ``agent_state`` in place on the copy and
    the mutation persists only when the caller saves the copy back.
    ``version`` is the CAS counter (0 at create, +1 per successful
    save); ``created_at``/``updated_at`` are ISO-8601 UTC strings.
    """

    owner_sub: str
    session_id: str = field(default_factory=lambda: str(uuid4()))
    agent_state: dict = field(default_factory=lambda: dict(_TRIO_DEFAULTS))
    history: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    version: int = 0
    created_at: str = ""
    updated_at: str = ""
    title: str | None = None
    starred: bool = False


class SessionStore(Protocol):
    """Chat session persistence seam (snapshot semantics, Plan 68 §3.2)."""

    def create(self, owner_sub: str) -> SessionRecord: ...

    def get(self, session_id: str) -> SessionRecord | None: ...

    def save(self, record: SessionRecord) -> SessionRecord:
        """CAS-persist record iff its version is still current.

        Returns the stored copy with the version incremented. Raises
        SessionVersionConflict on mismatch; the Dynamo implementation
        additionally raises SessionItemTooLarge pre-write (§3.4).
        """
        ...

    def list_by_owner(
        self, owner_sub: str, *, limit: int
    ) -> list[SessionRecord]:
        """Detached copies owned by owner_sub, starred first then
        (updated_at, session_id) desc, at most limit records.
        limit <= 0 -> []. Server-internal bound only."""
        ...


def _session_copy(
    record: SessionRecord,
    lock: threading.Lock,
    *,
    version: int | None = None,
    updated_at: str | None = None,
) -> SessionRecord:
    """Detached copy: deepcopy state/history only, never the lock."""
    return SessionRecord(
        owner_sub=record.owner_sub,
        session_id=record.session_id,
        agent_state=copy.deepcopy(record.agent_state),
        history=copy.deepcopy(record.history),
        lock=lock,
        version=record.version if version is None else version,
        created_at=record.created_at,
        updated_at=record.updated_at if updated_at is None else updated_at,
        title=record.title,
        starred=record.starred,
    )


def _sort_sessions_desc(records: list[SessionRecord]) -> list[SessionRecord]:
    """Owner-list order: starred first, then updated_at desc, session_id desc tiebreak."""
    return sorted(
        records,
        key=lambda record: (record.starred, record.updated_at, record.session_id),
        reverse=True,
    )


class InMemorySessionStore:
    """Dict + lock session store keyed by ``session_id``.

    Copies share the stored record's lock object so the in-process
    per-session ``with record.lock`` in ``main`` keeps serializing
    turns; correctness across processes rests on the version CAS.
    Applies no size guard (no physical ceiling; §3.4 parity exemption).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_id: dict[str, SessionRecord] = {}

    def create(self, owner_sub: str) -> SessionRecord:
        now = _now_iso()
        record = SessionRecord(owner_sub=owner_sub, created_at=now, updated_at=now)
        with self._lock:
            self._by_id[record.session_id] = record
        return _session_copy(record, record.lock)

    def get(self, session_id: str) -> SessionRecord | None:
        with self._lock:
            stored = self._by_id.get(session_id)
            if stored is None:
                return None
            return _session_copy(stored, stored.lock)

    def save(self, record: SessionRecord) -> SessionRecord:
        with self._lock:
            stored = self._by_id.get(record.session_id)
            if stored is None or stored.version != record.version:
                raise SessionVersionConflict("stale session version")
            _sync_title_from_draft(record)
            candidate = _session_copy(
                record,
                stored.lock,
                version=record.version + 1,
                updated_at=_now_iso(),
            )
            self._by_id[record.session_id] = candidate
            return _session_copy(candidate, candidate.lock)

    def list_by_owner(
        self, owner_sub: str, *, limit: int
    ) -> list[SessionRecord]:
        limit = max(limit, 0)
        with self._lock:
            copies = [
                _session_copy(stored, stored.lock)
                for stored in self._by_id.values()
                if stored.owner_sub == owner_sub
            ]
        return _sort_sessions_desc(copies)[:limit]


def _agent_state_from_item(item: dict) -> dict:
    """Stored agent_state as plain values; trio defaults fill gaps."""
    raw = item.get("agent_state")
    if not isinstance(raw, dict):
        return dict(_TRIO_DEFAULTS)
    converted = _from_dynamo_numbers(raw)
    state = dict(_TRIO_DEFAULTS)
    if isinstance(converted, dict):
        state.update(converted)
    return state


def _history_from_item(item: dict) -> list:
    """Stored history as plain values ([] when missing/non-list)."""
    raw = item.get("history")
    if not isinstance(raw, list):
        return []
    return _from_dynamo_numbers(raw)


def _sync_title_from_draft(record: SessionRecord) -> None:
    state = record.agent_state
    raw = state.get("draft_product_name") if isinstance(state, dict) else None
    if isinstance(raw, str) and raw.strip():
        record.title = raw.strip()


def _version_from_item(item: dict) -> int:
    """Stored CAS version as int (never via _from_dynamo_numbers)."""
    raw = item.get("version")
    return int(raw) if raw is not None else 0


def _session_from_item(item: dict, session_id: str) -> SessionRecord:
    """SessionRecord for one stored item; §3.5 schema gate applies."""
    schema_version = item.get("schema_version", Decimal(1))
    if int(schema_version) > 1:
        raise ValueError("unsupported session schema_version")
    stored_title = item.get("title")
    return SessionRecord(
        owner_sub=item.get("owner_sub") or "",
        session_id=item.get("session_id") or session_id,
        agent_state=_agent_state_from_item(item),
        history=_history_from_item(item),
        # lock from the dataclass default_factory: a fresh placeholder,
        # NOT a cross-environment sync primitive (version CAS + FIFO
        # are; Plan 68 §3.2).
        version=_version_from_item(item),
        created_at=item.get("created_at") or "",
        updated_at=item.get("updated_at") or "",
        title=stored_title if isinstance(stored_title, str) else None,
        starred=item.get("starred") is True,
    )


def _collect_session_scan_page(
    items: list, owner_sub: str, scanned: int
) -> tuple[list[SessionRecord], int]:
    """Collect one page's own sessions within the scan budget.

    ``scanned`` counts every item examined (any ``sk``/owner); sk and
    raw owner filtering happen BEFORE conversion, so another owner's
    future-schema item cannot poison this caller's list (Plan 69 §D-B).
    An own future-schema item raises ValueError out of conversion.
    """
    collected: list[SessionRecord] = []
    for item in items:
        if scanned >= SESSION_LIST_MAX_SCAN_ITEMS:
            break
        scanned += 1
        if item.get("sk") != "SESSION" or item.get("owner_sub") != owner_sub:
            continue
        collected.append(_session_from_item(item, ""))
    return collected, scanned


class DynamoSessionStore:
    """``task-ledger`` SESSION-item store (Plan 68 §3.3, D1/D3/D4).

    Structural table seam (``get_item``/``put_item``/``update_item``
    only; importing this module constructs no boto3 resource — the
    only AWS import is ``botocore.exceptions.ClientError``, following
    the ``dynamo_ledger`` precedent for typed conditional detection).
    """

    def __init__(self, table: object) -> None:
        self._table = table

    @staticmethod
    def _key(session_id: str) -> dict:
        return {"pk": f"SESSION#{session_id}", "sk": "SESSION"}

    @staticmethod
    def _is_conditional_failure(exc: ClientError) -> bool:
        return exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    def create(self, owner_sub: str) -> SessionRecord:
        for _attempt in range(3):
            now = _now_iso()
            record = SessionRecord(
                owner_sub=owner_sub, created_at=now, updated_at=now
            )
            item = {
                "pk": f"SESSION#{record.session_id}",
                "sk": "SESSION",
                "schema_version": Decimal(1),
                "session_id": record.session_id,
                "owner_sub": record.owner_sub,
                "agent_state": _to_dynamo_numbers(record.agent_state),
                "history": _to_dynamo_numbers(record.history),
                "title": record.title,
                "starred": record.starred,
                "version": Decimal(0),
                "created_at": record.created_at,
                "updated_at": record.updated_at,
            }
            try:
                self._table.put_item(
                    Item=item, ConditionExpression="attribute_not_exists(pk)"
                )
            except ClientError as exc:
                if not self._is_conditional_failure(exc):
                    raise
            else:
                # Fresh placeholder lock (see _session_from_item note).
                return _session_copy(record, threading.Lock())
        raise RuntimeError("session create contention")

    def get(self, session_id: str) -> SessionRecord | None:
        response = self._table.get_item(
            Key=self._key(session_id), ConsistentRead=True
        )
        item = response.get("Item") if isinstance(response, dict) else None
        if item is None:
            return None
        return _session_from_item(item, session_id)

    def list_by_owner(
        self, owner_sub: str, *, limit: int
    ) -> list[SessionRecord]:
        if limit <= 0:
            return []
        collected: list[SessionRecord] = []
        scanned = 0
        start_key = None
        while True:
            scan_kwargs: dict[str, object] = {}
            if start_key is not None:
                scan_kwargs["ExclusiveStartKey"] = start_key
            response = self._table.scan(**scan_kwargs)
            page, scanned = _collect_session_scan_page(
                _scan_page_items(response), owner_sub, scanned
            )
            collected.extend(page)
            if scanned >= SESSION_LIST_MAX_SCAN_ITEMS:
                break
            start_key = (
                response.get("LastEvaluatedKey")
                if isinstance(response, dict)
                else None
            )
            if not start_key:
                break
        return _sort_sessions_desc(collected)[:limit]

    def save(self, record: SessionRecord) -> SessionRecord:
        # Length-only internal fragment (keys unobservable); the guard
        # stays a conservative proxy under Dynamo's 400KB ceiling (§3.4).
        serialized = json.dumps(
            [record.agent_state, record.history],
            default=str,
        )
        if len(serialized) > SESSION_ITEM_SIZE_GUARD_CHARS:
            raise SessionItemTooLarge("session item too large")
        _sync_title_from_draft(record)
        updated_at = _now_iso()
        try:
            self._table.update_item(
                Key=self._key(record.session_id),
                UpdateExpression=(
                    "SET agent_state = :as, history = :hist, "
                    "title = :title, starred = :starred, "
                    "version = :newv, updated_at = :ts"
                ),
                ConditionExpression="version = :oldv",
                ExpressionAttributeValues={
                    ":as": _to_dynamo_numbers(copy.deepcopy(record.agent_state)),
                    ":hist": _to_dynamo_numbers(copy.deepcopy(record.history)),
                    ":title": record.title,
                    ":starred": record.starred,
                    ":newv": Decimal(record.version + 1),
                    ":oldv": Decimal(record.version),
                    ":ts": updated_at,
                },
            )
        except ClientError as exc:
            if not self._is_conditional_failure(exc):
                raise
            raise SessionVersionConflict("stale session version") from None
        return _session_copy(
            record,
            threading.Lock(),
            version=record.version + 1,
            updated_at=updated_at,
        )
