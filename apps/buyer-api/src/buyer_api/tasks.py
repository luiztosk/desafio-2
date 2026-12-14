"""Async task-record claim layer for the buyer API (Plan 68 S0b §4).

Store layer only: a ``TaskStore`` protocol plus in-memory and DynamoDB
implementations over ``task-ledger`` items (``pk=TASK#<task_id>``,
``sk=TASK``) with claim-once conditional transitions. This module is
unused by any route until S1; it contains no queue, worker, or TRACE
writes. Importing it constructs no boto3 resource/client: the only AWS
import is ``botocore.exceptions.ClientError`` (typed conditional-failure
detection, ``stores``/``dynamo_ledger`` precedent).
"""

import copy
import threading
from decimal import Decimal
from typing import Protocol

from botocore.exceptions import ClientError

from .traces import _from_dynamo_numbers, _to_dynamo_numbers


class TaskAlreadyExists(Exception):
    """A create whose ``task_id`` already has a stored record."""


class TaskStore(Protocol):
    """Async task-record persistence seam (Plan 68 §4.2)."""

    def create(self, record: dict) -> dict:
        """Conditionally insert a queued record; duplicate raises."""
        ...

    def get(self, task_id: str) -> dict | None:
        """Consistent plain-dict read; missing returns ``None``."""
        ...

    def claim(
        self, task_id: str, *, now_iso: str, stale_before_iso: str
    ) -> str:
        """Claim a queued task once; see §4.4 for the return vocabulary."""
        ...

    def complete(
        self,
        task_id: str,
        *,
        expected_started_at: str,
        outcome: dict,
        agent_state_final: dict,
        spend_total_usdc: float,
        finished_at: str,
    ) -> bool:
        """Conditionally complete a running task held by the claim token."""
        ...

    def fail(
        self,
        task_id: str,
        *,
        blocked_entry: dict,
        spend_total_usdc: float,
        finished_at: str,
        expected_started_at: str | None = None,
    ) -> bool:
        """Fail a queued task, or reap a running one with its token."""
        ...


def _schema_version_from(item: dict) -> int:
    """Stored schema version as int; absent is 1, above 1 unsupported."""
    version = int(item.get("schema_version", 1))
    if version > 1:
        raise ValueError("unsupported task schema_version")
    return version


def _record_from_item(item: dict) -> dict:
    """Plain-dict record for one stored item (§4.3 number handling).

    All fields except ``pk``/``sk`` are returned; numbers convert to
    ``float`` (``_from_dynamo_numbers`` plus explicit ``float`` for the
    top-level money fields) and ``schema_version``/``session_version``
    read back as ``int`` — never via ``_from_dynamo_numbers``. Absent
    fields (started/terminal) stay absent.
    """
    schema_version = _schema_version_from(item)
    record: dict = {}
    for field_name, value in item.items():
        if field_name in ("pk", "sk", "schema_version", "session_version"):
            continue
        converted = _from_dynamo_numbers(value)
        if field_name in ("cap_usdc", "spend_total_usdc"):
            converted = float(converted)
        record[field_name] = converted
    record["schema_version"] = schema_version
    record["session_version"] = int(item.get("session_version", 0))
    return record


def _queued_record(record: dict) -> dict:
    """Detached plain copy of a create input, forced to queued/schema 1."""
    stored = copy.deepcopy(record)
    stored["status"] = "queued"
    stored["schema_version"] = 1
    stored["cap_usdc"] = float(stored["cap_usdc"])
    stored["session_version"] = int(stored["session_version"])
    return stored


def _wire_numbers(value: object) -> object:
    """Dynamo wire copy of a plain value (numbers as Decimal)."""
    return _to_dynamo_numbers(value)


def _money_decimal(value: float) -> Decimal:
    """Money amount as ``Decimal(str(float))`` for the wire (§4.3)."""
    return Decimal(str(float(value)))


def _item_from_record(record: dict) -> dict:
    """Dynamo wire item for a create input (§4.1 schema)."""
    plain = _queued_record(record)
    return {
        "pk": f"TASK#{plain['task_id']}",
        "sk": "TASK",
        "schema_version": Decimal(1),
        "task_id": plain["task_id"],
        "user_id": plain["user_id"],
        "session_id": plain["session_id"],
        "status": plain["status"],
        "created_at": plain["created_at"],
        "updated_at": plain["updated_at"],
        "cap_usdc": _money_decimal(plain["cap_usdc"]),
        "message": _wire_numbers(plain["message"]),
        "invocation_state": _wire_numbers(plain["invocation_state"]),
        "settings_snapshot": _wire_numbers(plain["settings_snapshot"]),
        "agent_state": _wire_numbers(plain["agent_state"]),
        "session_version": Decimal(plain["session_version"]),
    }


def _failed_outcome(blocked_entry: dict) -> dict:
    """The failed outcome shape written by ``fail`` (§4.1)."""
    return {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [copy.deepcopy(blocked_entry)],
    }


def _classify_claim_read(record: dict | None, stale_before_iso: str) -> str:
    """Classify a claim re-read (§4.4); ``queued`` is the retry signal."""
    if record is None:
        return "missing"
    if record.get("status") == "running":
        started_at = record.get("started_at", "")
        if started_at <= stale_before_iso:
            return "stale_running"
        return "already_running"
    if record.get("status") in ("completed", "failed"):
        return "terminal"
    return "queued"


def _is_complete_allowed(stored: dict, expected_started_at: str) -> bool:
    """True when a stored record is running under the claim token."""
    return (
        stored.get("status") == "running"
        and stored.get("started_at") == expected_started_at
    )


def _is_fail_allowed(stored: dict, expected_started_at: str | None) -> bool:
    """Queued fail needs no token; running reap needs the claim token."""
    if expected_started_at is None:
        return stored.get("status") == "queued"
    return _is_complete_allowed(stored, expected_started_at)


class InMemoryTaskStore:
    """Dict + lock task store keyed by ``task_id`` (parity with Dynamo)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_task_id: dict[str, dict] = {}

    def create(self, record: dict) -> dict:
        with self._lock:
            task_id = record["task_id"]
            if task_id in self._by_task_id:
                raise TaskAlreadyExists("task already exists")
            stored = _queued_record(record)
            self._by_task_id[task_id] = stored
            return _record_from_item(stored)

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            stored = self._by_task_id.get(task_id)
            if stored is None:
                return None
            return _record_from_item(stored)

    def claim(
        self, task_id: str, *, now_iso: str, stale_before_iso: str
    ) -> str:
        with self._lock:
            stored = self._by_task_id.get(task_id)
            if stored is None:
                return "missing"
            _schema_version_from(stored)
            if stored.get("status") == "queued":
                stored["status"] = "running"
                stored["started_at"] = now_iso
                stored["updated_at"] = now_iso
                return "claimed"
            return _classify_claim_read(stored, stale_before_iso)

    def complete(
        self,
        task_id: str,
        *,
        expected_started_at: str,
        outcome: dict,
        agent_state_final: dict,
        spend_total_usdc: float,
        finished_at: str,
    ) -> bool:
        with self._lock:
            stored = self._by_task_id.get(task_id)
            if stored is None or not _is_complete_allowed(
                stored, expected_started_at
            ):
                return False
            stored["status"] = "completed"
            stored["outcome"] = copy.deepcopy(outcome)
            stored["agent_state_final"] = copy.deepcopy(agent_state_final)
            stored["spend_total_usdc"] = float(spend_total_usdc)
            stored["finished_at"] = finished_at
            stored["updated_at"] = finished_at
            return True

    def fail(
        self,
        task_id: str,
        *,
        blocked_entry: dict,
        spend_total_usdc: float,
        finished_at: str,
        expected_started_at: str | None = None,
    ) -> bool:
        with self._lock:
            stored = self._by_task_id.get(task_id)
            if stored is None or not _is_fail_allowed(
                stored, expected_started_at
            ):
                return False
            stored["status"] = "failed"
            stored["outcome"] = _failed_outcome(blocked_entry)
            stored["spend_total_usdc"] = float(spend_total_usdc)
            stored["finished_at"] = finished_at
            stored["updated_at"] = finished_at
            return True


class DynamoTaskStore:
    """``task-ledger`` TASK-item store (Plan 68 §4, structural Table seam).

    Only ``get_item``/``put_item``/``update_item`` are used; conditional
    detection is the typed ``ClientError`` check from ``stores``.
    """

    def __init__(self, table: object) -> None:
        self._table = table

    @staticmethod
    def _key(task_id: str) -> dict:
        return {"pk": f"TASK#{task_id}", "sk": "TASK"}

    @staticmethod
    def _is_conditional_failure(exc: ClientError) -> bool:
        code = exc.response.get("Error", {}).get("Code")
        return code == "ConditionalCheckFailedException"

    def create(self, record: dict) -> dict:
        item = _item_from_record(record)
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(pk) AND "
                "attribute_not_exists(sk)",
            )
        except ClientError as exc:
            if not self._is_conditional_failure(exc):
                raise
            raise TaskAlreadyExists("task already exists") from None
        return _record_from_item(item)

    def get(self, task_id: str) -> dict | None:
        response = self._table.get_item(
            Key=self._key(task_id), ConsistentRead=True
        )
        item = response.get("Item") if isinstance(response, dict) else None
        if item is None:
            return None
        return _record_from_item(item)

    def claim(
        self, task_id: str, *, now_iso: str, stale_before_iso: str
    ) -> str:
        # Schema gate before any transition (§4.3 parity with the
        # in-memory claim): a queued item above schema 1 would satisfy
        # the claim condition below, so the classification re-read alone
        # would never reach the gate. Absent item falls through to the
        # loop, which still classifies it "missing".
        response = self._table.get_item(
            Key=self._key(task_id), ConsistentRead=True
        )
        item = response.get("Item") if isinstance(response, dict) else None
        if item is not None:
            _schema_version_from(item)
        # A queued classification re-read after a conditional failure is
        # unreachable with serialized writers; retry the conditional
        # update a bounded number of times (ledger 3-attempt precedent)
        # instead of inventing a return value outside the vocabulary.
        for _attempt in range(3):
            try:
                self._table.update_item(
                    Key=self._key(task_id),
                    UpdateExpression=(
                        "SET #status = :running, started_at = :now, "
                        "updated_at = :now"
                    ),
                    ConditionExpression="#status = :queued",
                    ExpressionAttributeNames={"#status": "status"},
                    ExpressionAttributeValues={
                        ":running": "running",
                        ":queued": "queued",
                        ":now": now_iso,
                    },
                )
            except ClientError as exc:
                if not self._is_conditional_failure(exc):
                    raise
            else:
                return "claimed"
            classification = _classify_claim_read(
                self.get(task_id), stale_before_iso
            )
            if classification != "queued":
                return classification
        raise RuntimeError("task claim contention")

    def complete(
        self,
        task_id: str,
        *,
        expected_started_at: str,
        outcome: dict,
        agent_state_final: dict,
        spend_total_usdc: float,
        finished_at: str,
    ) -> bool:
        try:
            self._table.update_item(
                Key=self._key(task_id),
                UpdateExpression=(
                    "SET #status = :completed, outcome = :outcome, "
                    "agent_state_final = :asf, spend_total_usdc = :spend, "
                    "finished_at = :fin, updated_at = :fin"
                ),
                ConditionExpression="#status = :running AND started_at = :exp",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":completed": "completed",
                    ":running": "running",
                    ":outcome": _wire_numbers(outcome),
                    ":asf": _wire_numbers(agent_state_final),
                    ":spend": _money_decimal(spend_total_usdc),
                    ":fin": finished_at,
                    ":exp": expected_started_at,
                },
            )
        except ClientError as exc:
            if not self._is_conditional_failure(exc):
                raise
            return False
        return True

    def fail(
        self,
        task_id: str,
        *,
        blocked_entry: dict,
        spend_total_usdc: float,
        finished_at: str,
        expected_started_at: str | None = None,
    ) -> bool:
        values: dict = {
            ":failed": "failed",
            ":outcome": _wire_numbers(_failed_outcome(blocked_entry)),
            ":spend": _money_decimal(spend_total_usdc),
            ":fin": finished_at,
        }
        if expected_started_at is None:
            condition = "#status = :queued"
            values[":queued"] = "queued"
        else:
            condition = "#status = :running AND started_at = :exp"
            values[":running"] = "running"
            values[":exp"] = expected_started_at
        try:
            self._table.update_item(
                Key=self._key(task_id),
                UpdateExpression=(
                    "SET #status = :failed, outcome = :outcome, "
                    "spend_total_usdc = :spend, finished_at = :fin, "
                    "updated_at = :fin"
                ),
                ConditionExpression=condition,
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues=values,
            )
        except ClientError as exc:
            if not self._is_conditional_failure(exc):
                raise
            return False
        return True
