"""DynamoDB-backed ledger implementing the shared `Ledger` protocol.

One item per task in the `task-ledger` table (Plan 27): partition key
`pk = TASK#<task_id>`, sort key `sk = LEDGER`, with `cap_usdc` /
`spent_usdc` / `reserved_usdc` Decimal numbers and a `reservations` map
from `tool_use_id` to the reserved Decimal amount. Every write is a
single-item conditional `UpdateItem`; decision reads use
`ConsistentRead=True`. Observably identical to `InMemoryLedger`.

The Table is injected (a boto3 resource `Table` satisfies
`DynamoTable` structurally); this module never constructs a Table,
resource, session, or credential lookup. Its only AWS import is
`botocore.exceptions.ClientError`, caught only for
`ConditionalCheckFailedException`.
"""

from decimal import Decimal
from typing import Protocol

from botocore.exceptions import ClientError

from shared_python.ledger import Ledger


class DynamoTable(Protocol):
    def get_item(self, *, Key: dict, ConsistentRead: bool) -> dict: ...
    def update_item(
        self,
        *,
        Key: dict,
        UpdateExpression: str,
        ConditionExpression: str | None = None,
        ExpressionAttributeNames: dict | None = None,
        ExpressionAttributeValues: dict | None = None,
        ReturnValues: str | None = None,
    ) -> dict: ...


class DynamoLedger(Ledger):
    def __init__(self, table: DynamoTable) -> None:
        self._table = table

    @staticmethod
    def _key(task_id: str) -> dict:
        return {"pk": f"TASK#{task_id}", "sk": "LEDGER"}

    def _get_item(self, task_id: str) -> dict | None:
        response = self._table.get_item(
            Key=self._key(task_id),
            ConsistentRead=True,
        )
        return response.get("Item")

    @staticmethod
    def _remaining_from_item(item: dict) -> float:
        return float(item["cap_usdc"] - item["spent_usdc"] - item["reserved_usdc"])

    @staticmethod
    def _is_conditional_failure(exc: ClientError) -> bool:
        return exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        cap = Decimal(str(cap_usdc))
        for _attempt in range(3):
            item = self._get_item(task_id)
            spent = Decimal(0) if item is None else item.get("spent_usdc", Decimal(0))
            reserved = Decimal(0) if item is None else item.get("reserved_usdc", Decimal(0))
            remaining = cap - spent - reserved
            values: dict = {
                ":cap": cap,
                ":zero": Decimal(0),
                ":empty": {},
                ":remaining": remaining,
            }
            if item is None or "cap_usdc" not in item:
                condition = "attribute_not_exists(cap_usdc)"
            else:
                condition = "cap_usdc = :oldcap AND spent_usdc = :oldspent AND reserved_usdc = :oldreserved"
                values[":oldcap"] = item["cap_usdc"]
                values[":oldspent"] = spent
                values[":oldreserved"] = reserved
            try:
                self._table.update_item(
                    Key=self._key(task_id),
                    UpdateExpression="SET cap_usdc = :cap, spent_usdc = if_not_exists(spent_usdc, :zero), reserved_usdc = if_not_exists(reserved_usdc, :zero), reservations = if_not_exists(reservations, :empty), remaining_usdc = :remaining",
                    ConditionExpression=condition,
                    ExpressionAttributeValues=values,
                    ReturnValues="ALL_NEW",
                )
            except ClientError as exc:
                if not self._is_conditional_failure(exc):
                    raise
            else:
                return
        raise RuntimeError("set_cap contention")

    def reserve(self, task_id: str, tool_use_id: str, amount: float) -> tuple[bool, float]:
        amt = Decimal(str(amount))
        item: dict | None
        for _attempt in range(3):
            try:
                response = self._table.update_item(
                    Key=self._key(task_id),
                    UpdateExpression="SET reserved_usdc = reserved_usdc + :amt, reservations.#tid = :amt, remaining_usdc = remaining_usdc - :amt",
                    ConditionExpression="attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid) AND remaining_usdc >= :amt",
                    ExpressionAttributeNames={"#tid": tool_use_id},
                    ExpressionAttributeValues={":amt": amt},
                    ReturnValues="ALL_NEW",
                )
            except ClientError as exc:
                if not self._is_conditional_failure(exc):
                    raise
                item = self._get_item(task_id)
                if item is None:
                    raise KeyError(task_id)
                if tool_use_id in item["reservations"]:
                    # Idempotent re-reserve: the existing reservation stands.
                    return True, self._remaining_from_item(item)
            else:
                return True, self._remaining_from_item(response["Attributes"])
        return False, self._remaining_from_item(item)  # type: ignore[arg-type]

    @staticmethod
    def _settle_update(
        item: dict | None, tool_use_id: str, success: bool
    ) -> tuple[str, Decimal] | None:
        if item is None:
            return None
        if tool_use_id not in item["reservations"]:
            return None
        amt = item["reservations"][tool_use_id]
        update_expression = (
            "SET spent_usdc = spent_usdc + :amt, reserved_usdc = reserved_usdc - :amt "
            "REMOVE reservations.#tid"
            if success
            else "SET reserved_usdc = reserved_usdc - :amt, remaining_usdc = remaining_usdc + :amt REMOVE reservations.#tid"
        )
        return update_expression, amt

    def settle(
        self,
        task_id: str,
        tool_use_id: str,
        success: bool,
        was_cancelled: bool,
    ) -> None:
        for _attempt in range(3):
            plan = self._settle_update(self._get_item(task_id), tool_use_id, success)
            if plan is None:
                return
            update_expression, amt = plan
            try:
                self._table.update_item(
                    Key=self._key(task_id),
                    UpdateExpression=update_expression,
                    ConditionExpression=(
                        "attribute_exists(reservations.#tid) "
                        "AND reservations.#tid = :amt"
                    ),
                    ExpressionAttributeNames={"#tid": tool_use_id},
                    ExpressionAttributeValues={":amt": amt},
                    ReturnValues="ALL_NEW",
                )
            except ClientError as exc:
                if not self._is_conditional_failure(exc):
                    raise
            else:
                return
        item = self._get_item(task_id)
        if item is None or tool_use_id not in item["reservations"]:
            return
        raise RuntimeError(
            f"settle contention: reservation {tool_use_id!r} for task {task_id!r} "
            "still present after 3 attempts"
        )

    def remaining(self, task_id: str) -> float:
        item = self._get_item(task_id)
        if item is None:
            return 0.0
        return self._remaining_from_item(item)
