"""Tests for ``DynamoLedger`` over a hand-written offline fake (Plan 27).

Ports the Plan 20 in-memory matrix (cap boundaries, idempotent reserve,
settle outcomes, unknown-task behavior, cap overwrite, exact
``Decimal(str(x))`` arithmetic, task independence, concurrency) with the
spec adaptations: exotic-id carve-out (A1), instance-independence split
(A2), fake-backed concurrency (A3), ACC-015..019 exact cases (A4), plus
Dynamo-only wire pins, table-name pins, import isolation, fault-injection
classification, and non-conditional error propagation (N1-N5).

No ``boto3``, no ``moto``, no network in the fake matrix: the fake implements
the pinned resource ``Table`` surface and raises genuine ``botocore``
``ClientError``s. Stubber legs at the end exercise a real resource ``Table``.
"""

import copy
import os
import subprocess
import sys
import textwrap
import threading
from decimal import Decimal

import pytest
from botocore.exceptions import ClientError

from shared_python.dynamo_ledger import DynamoLedger
from shared_python.ledger import Ledger

TASK = "task-1"
OTHER_TASK = "task-2"

# Pinned wire literals (Plan 37 D5 G6 guard). The production module must
# send these byte-exactly; the fake dispatches on them and the N1 tests
# assert the full recorded kwargs.
SET_CAP_EXPRESSION = "SET cap_usdc = :cap, spent_usdc = if_not_exists(spent_usdc, :zero), reserved_usdc = if_not_exists(reserved_usdc, :zero), reservations = if_not_exists(reservations, :empty), remaining_usdc = :remaining"
SET_CAP_NEW_CONDITION = "attribute_not_exists(cap_usdc)"
SET_CAP_EXISTING_CONDITION = "cap_usdc = :oldcap AND spent_usdc = :oldspent AND reserved_usdc = :oldreserved"
RESERVE_EXPRESSION = "SET reserved_usdc = reserved_usdc + :amt, reservations.#tid = :amt, remaining_usdc = remaining_usdc - :amt"
RESERVE_CONDITION = "attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid) AND remaining_usdc >= :amt"
SETTLE_SUCCESS_EXPRESSION = (
    "SET spent_usdc = spent_usdc + :amt, reserved_usdc = reserved_usdc - :amt "
    "REMOVE reservations.#tid"
)
SETTLE_FAILURE_EXPRESSION = "SET reserved_usdc = reserved_usdc - :amt, remaining_usdc = remaining_usdc + :amt REMOVE reservations.#tid"
SETTLE_CONDITION = "attribute_exists(reservations.#tid) AND reservations.#tid = :amt"


def conditional_failure():
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "fake conditional failure"}},
        "UpdateItem",
    )


class FakeDynamoTable:
    """Stateful offline fake of the pinned resource DynamoDB Table surface.

    Bound to one table ``name`` (a resource ``Table`` carries its name);
    there is no ``TableName`` kwarg at this boundary. Stores one item per
    (bound name, pk, sk), serializes every operation under a lock
    (modeling DynamoDB per-item atomic updates), deep-copies returns, and
    records every call's kwargs. ``update_item`` asserts Decimal wire
    values, dispatches on the four pinned update expressions, evaluates
    the pinned conditions, and applies effects with no mutation on
    conditional failure. Fault injection: ``fail_next_updates(n)`` queues
    n conditional failures raised without applying; ``fail_next_update_with``
    queues an arbitrary exception. ``on_injected_failure`` (callable taking
    this fake) runs just before an injected error is raised.
    """

    def __init__(self, name="task-ledger"):
        self.name = name
        self._lock = threading.Lock()
        self._items = {}
        self.get_calls = []
        self.update_calls = []
        self._injected_errors = []
        self.on_injected_failure = None

    def fail_next_updates(self, count):
        for _ in range(count):
            self._injected_errors.append(conditional_failure())

    def fail_next_update_with(self, error):
        self._injected_errors.append(error)

    def _force_remove_reservation(self, task_id, tool_use_id):
        # Test-hook aid: called from on_injected_failure while the fake lock
        # is held by update_item; must not call back into the fake.
        del self._items[(self.name, f"TASK#{task_id}", "LEDGER")]["reservations"][tool_use_id]

    def _force_remove_item(self, task_id):
        del self._items[(self.name, f"TASK#{task_id}", "LEDGER")]

    def _store_key(self, kwargs):
        key = kwargs["Key"]
        return (self.name, key["pk"], key["sk"])

    def get_item(self, **kwargs):
        with self._lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert "TableName" not in kwargs
            assert kwargs.get("ConsistentRead") is True
            item = self._items.get(self._store_key(kwargs))
            if item is None:
                return {}
            return {"Item": copy.deepcopy(item)}

    def update_item(self, **kwargs):
        with self._lock:
            self.update_calls.append(copy.deepcopy(kwargs))
            assert "TableName" not in kwargs
            for value in kwargs.get("ExpressionAttributeValues", {}).values():
                if isinstance(value, dict):
                    assert value == {}
                else:
                    assert isinstance(value, Decimal), (
                        f"expected Decimal wire value, got {type(value).__name__}"
                    )
            assert kwargs.get("ReturnValues") == "ALL_NEW"
            if self._injected_errors:
                error = self._injected_errors.pop(0)
                if self.on_injected_failure is not None:
                    self.on_injected_failure(self)
                raise error
            expression = kwargs.get("UpdateExpression")
            if expression == SET_CAP_EXPRESSION:
                return {"Attributes": copy.deepcopy(self._apply_set_cap(kwargs))}
            if expression == RESERVE_EXPRESSION:
                return {"Attributes": copy.deepcopy(self._apply_reserve(kwargs))}
            if expression == SETTLE_SUCCESS_EXPRESSION:
                return {"Attributes": copy.deepcopy(self._apply_settle(kwargs, True))}
            if expression == SETTLE_FAILURE_EXPRESSION:
                return {"Attributes": copy.deepcopy(self._apply_settle(kwargs, False))}
            raise AssertionError(f"unexpected UpdateExpression: {expression!r}")

    def _apply_set_cap(self, kwargs):
        values = kwargs["ExpressionAttributeValues"]
        store_key = self._store_key(kwargs)
        item = self._items.get(store_key)
        condition = kwargs.get("ConditionExpression")
        if condition == SET_CAP_NEW_CONDITION:
            passed = item is None or "cap_usdc" not in item
        elif condition == SET_CAP_EXISTING_CONDITION:
            passed = (
                item is not None
                and "cap_usdc" in item
                and "spent_usdc" in item
                and "reserved_usdc" in item
                and item["cap_usdc"] == values[":oldcap"]
                and item["spent_usdc"] == values[":oldspent"]
                and item["reserved_usdc"] == values[":oldreserved"]
            )
        else:
            raise AssertionError(f"unexpected set_cap ConditionExpression: {condition!r}")
        if not passed:
            raise conditional_failure()
        if item is None:
            item = {
                "pk": store_key[1],
                "sk": store_key[2],
                "spent_usdc": values[":zero"],
                "reserved_usdc": values[":zero"],
                "reservations": dict(values[":empty"]),
            }
            self._items[store_key] = item
        item["cap_usdc"] = values[":cap"]
        item.setdefault("spent_usdc", values[":zero"])
        item.setdefault("reserved_usdc", values[":zero"])
        item.setdefault("reservations", dict(values[":empty"]))
        item["remaining_usdc"] = values[":remaining"]
        return item

    def _apply_reserve(self, kwargs):
        assert kwargs.get("ConditionExpression") == RESERVE_CONDITION
        names = kwargs["ExpressionAttributeNames"]
        assert set(names) == {"#tid"}
        tool_use_id = names["#tid"]
        amt = kwargs["ExpressionAttributeValues"][":amt"]
        item = self._items.get(self._store_key(kwargs))
        if not (
            item is not None
            and "cap_usdc" in item
            and "remaining_usdc" in item
            and tool_use_id not in item.get("reservations", {})
            and item["remaining_usdc"] >= amt
        ):
            raise conditional_failure()
        item["reserved_usdc"] = item["reserved_usdc"] + amt
        item["reservations"][tool_use_id] = amt
        item["remaining_usdc"] = item["remaining_usdc"] - amt
        return item

    def _apply_settle(self, kwargs, success):
        assert kwargs.get("ConditionExpression") == SETTLE_CONDITION
        names = kwargs["ExpressionAttributeNames"]
        assert set(names) == {"#tid"}
        tool_use_id = names["#tid"]
        amt = kwargs["ExpressionAttributeValues"][":amt"]
        item = self._items.get(self._store_key(kwargs))
        if not (
            item is not None
            and tool_use_id in item.get("reservations", {})
            and item["reservations"][tool_use_id] == amt
        ):
            raise conditional_failure()
        if success:
            item["spent_usdc"] = item["spent_usdc"] + amt
        else:
            item["remaining_usdc"] = item["remaining_usdc"] + amt
        item["reserved_usdc"] = item["reserved_usdc"] - amt
        del item["reservations"][tool_use_id]
        return item


def make_ledger(name="task-ledger"):
    fake = FakeDynamoTable(name=name)
    return DynamoLedger(fake), fake


@pytest.fixture
def ledger():
    return DynamoLedger(FakeDynamoTable())


def assert_remaining(ledger, task_id, expected):
    result = ledger.remaining(task_id)
    assert isinstance(result, float)
    assert result == expected


def assert_reserve(result, expected_success, expected_remaining):
    assert isinstance(result, tuple)
    assert result[0] is expected_success
    assert isinstance(result[1], float)
    assert result == (expected_success, expected_remaining)


# --- 1. Fresh ledger and initial cap ---


def test_remaining_unknown_task_is_zero_on_fresh_ledger(ledger):
    assert_remaining(ledger, "never-seen", 0.0)


def test_set_cap_sets_remaining_exactly(ledger):
    assert ledger.set_cap(TASK, 10.0) is None
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, "never-seen", 0.0)


def test_set_cap_is_per_task(ledger):
    ledger.set_cap(TASK, 10.0)
    ledger.set_cap(OTHER_TASK, 2.5)
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, OTHER_TASK, 2.5)


def test_two_ledgers_over_separate_fakes_are_independent():
    first = DynamoLedger(FakeDynamoTable())
    second = DynamoLedger(FakeDynamoTable())
    first.set_cap(TASK, 10.0)
    assert_reserve(first.reserve(TASK, "tool-a", 4.0), True, 6.0)
    assert_remaining(second, TASK, 0.0)
    with pytest.raises(KeyError):
        second.reserve(TASK, "tool-a", 1.0)
    assert second.settle(TASK, "tool-a", True, False) is None
    assert_remaining(second, TASK, 0.0)
    assert_remaining(first, TASK, 6.0)


def test_two_ledgers_over_same_fake_share_state():
    fake = FakeDynamoTable()
    first = DynamoLedger(fake)
    second = DynamoLedger(fake)
    first.set_cap(TASK, 10.0)
    assert_reserve(first.reserve(TASK, "tool-a", 4.0), True, 6.0)
    assert_remaining(second, TASK, 6.0)
    assert_reserve(second.reserve(TASK, "tool-a", 999.0), True, 6.0)
    second.settle(TASK, "tool-a", True, False)
    assert_remaining(first, TASK, 6.0)
    assert_reserve(second.reserve(TASK, "tool-b", 6.0), True, 0.0)
    assert_remaining(first, TASK, 0.0)


# --- 2. Cap boundary ---


def test_reserve_exactly_at_cap_succeeds(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


@pytest.mark.parametrize(
    ("cap", "expected_after_half"),
    [(10.0, 5.0), (2.5, 1.25), (0.3, 0.15)],
)
def test_reserve_exactly_at_fractional_cap_succeeds(ledger, cap, expected_after_half):
    ledger.set_cap(TASK, cap)
    assert_reserve(ledger.reserve(TASK, "tool-a", cap / 2), True, expected_after_half)
    assert_reserve(ledger.reserve(TASK, "tool-b", cap / 2), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_reserve_just_over_cap_on_fresh_ledger_is_rejected(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.01), False, 10.0)
    assert_remaining(ledger, TASK, 10.0)


def test_reserve_over_remaining_after_partial_is_rejected_and_unchanged(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 4.0), True, 3.0)
    # spent (3) + reserved (4) + 3.01 > cap (10): rejected, nothing changes.
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.01), False, 3.0)
    assert_remaining(ledger, TASK, 3.0)
    # Exactly the remaining amount fits: spent+reserved+amount == cap.
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 3. Accumulation ---


def test_reserves_accumulate_until_cap_exhausted(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 4.0), True, 3.0)
    assert_remaining(ledger, TASK, 3.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.01), False, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 4. Over-cap rejection creates no reservation ---


def test_rejected_reserve_creates_no_reservation(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-x", 11.0), False, 10.0)
    assert_remaining(ledger, TASK, 10.0)
    # Settling the rejected id is a no-op in both outcomes.
    ledger.settle(TASK, "tool-x", True, False)
    assert_remaining(ledger, TASK, 10.0)
    ledger.settle(TASK, "tool-x", False, False)
    assert_remaining(ledger, TASK, 10.0)
    # The same id can now be reserved for real: it counts exactly once.
    assert_reserve(ledger.reserve(TASK, "tool-x", 4.0), True, 6.0)
    assert_remaining(ledger, TASK, 6.0)


# --- 5. Idempotent reserve ---


def test_idempotent_reserve_same_amount(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)


@pytest.mark.parametrize("second_amount", [3.0, 0.01, 0.0, 999.0])
def test_idempotent_reserve_ignores_second_amount(ledger, second_amount):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", second_amount), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)


def test_idempotent_reserve_with_spent_and_other_reserved(ledger):
    # cap (20) - spent (4) - reserved (3) == 13, all operands distinct.
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 16.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 999.0), True, 13.0)
    assert_remaining(ledger, TASK, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 13.0)
    assert_remaining(ledger, TASK, 13.0)


# --- 6. Settle success / failure ---


def test_settle_success_leaves_remaining_and_constrains_further_reserves(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)
    # Spent (4) still counts: exactly 6 more fits, 6.01 would not.
    assert_reserve(ledger.reserve(TASK, "tool-b", 6.01), False, 6.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 6.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_settle_success_with_multiple_pending(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.0), True, 18.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 18.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 7.0), True, 11.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 11.0)
    # Spent is now 9: exactly 11 more fits.
    assert_reserve(ledger.reserve(TASK, "tool-c", 11.0), True, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.01), False, 0.0)


def test_settle_failure_releases_reservation_without_charging(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)
    # Spent untouched (0): the full cap fits again under a new id.
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_settle_failure_with_existing_spent_and_other_pending(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 5.0), True, 15.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 7.0), True, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 5.0)
    ledger.settle(TASK, "tool-b", False, False)
    # cap (20) - spent (5) - reserved (3) == 12.
    assert_remaining(ledger, TASK, 12.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 12.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 7. was_cancelled is currently ignored (pinned current behavior) ---


@pytest.mark.parametrize(
    ("success", "was_cancelled", "remaining_after_settle"),
    [
        (True, False, 6.0),
        (True, True, 6.0),
        (False, False, 10.0),
        (False, True, 10.0),
    ],
)
def test_settle_outcome_depends_only_on_success(
    ledger, success, was_cancelled, remaining_after_settle
):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", success, was_cancelled)
    assert_remaining(ledger, TASK, remaining_after_settle)
    # Exactly the post-settle remaining fits under a new id and exhausts it.
    assert_reserve(ledger.reserve(TASK, "tool-b", remaining_after_settle), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 8. Double settle ---


@pytest.mark.parametrize(
    ("first_success", "second_success", "remaining_after_first"),
    [
        (True, True, 6.0),
        (False, False, 10.0),
        (True, False, 6.0),
        (False, True, 10.0),
    ],
)
def test_double_settle_second_is_noop(
    ledger, first_success, second_success, remaining_after_first
):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", first_success, False)
    assert_remaining(ledger, TASK, remaining_after_first)
    ledger.settle(TASK, "tool-a", second_success, False)
    assert_remaining(ledger, TASK, remaining_after_first)
    ledger.settle(TASK, "tool-a", second_success, True)
    assert_remaining(ledger, TASK, remaining_after_first)
    # Neither a second charge nor a second release happened: exactly the
    # post-first-settle remaining still fits.
    assert_reserve(ledger.reserve(TASK, "tool-b", remaining_after_first), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 9. Settle unknown task / unknown tool id ---


@pytest.mark.parametrize(
    ("success", "was_cancelled"),
    [(True, False), (False, False), (True, True), (False, True)],
)
def test_settle_unknown_task_is_noop(ledger, success, was_cancelled):
    assert ledger.settle("unknown-task", "tool-x", success, was_cancelled) is None
    assert_remaining(ledger, "unknown-task", 0.0)
    # No hidden state was created for the unknown task.
    ledger.set_cap("unknown-task", 5.0)
    assert_remaining(ledger, "unknown-task", 5.0)


@pytest.mark.parametrize("success", [True, False])
def test_settle_known_task_unknown_tool_id_is_noop(ledger, success):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    ledger.settle(TASK, "tool-unknown", success, False)
    assert_remaining(ledger, TASK, 7.0)
    # The real reservation is untouched and still releases on failure.
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


def test_settle_unknown_task_does_not_touch_known_task(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    ledger.settle("ghost-task", "tool-a", True, False)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, "ghost-task", 0.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


# --- 10. Unknown-task reserve raises, remaining does not ---


@pytest.mark.parametrize("amount", [0.0, 0.01, 5.0])
def test_reserve_unknown_task_raises_key_error(ledger, amount):
    with pytest.raises(KeyError):
        ledger.reserve("unknown-task", "tool-a", amount)
    assert_remaining(ledger, "unknown-task", 0.0)


def test_reserve_unknown_task_key_error_carries_task_id(ledger):
    with pytest.raises(KeyError) as excinfo:
        ledger.reserve("unknown-task", "tool-a", 1.0)
    assert excinfo.value.args == ("unknown-task",)


def test_reserve_unknown_task_raises_even_with_other_known_task(ledger):
    ledger.set_cap(TASK, 10.0)
    with pytest.raises(KeyError):
        ledger.reserve(OTHER_TASK, "tool-a", 1.0)
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)


# --- 11. Re-reserve after settle ---


def test_re_reserve_same_id_after_settle_success(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)
    # Fresh reservation under the same id: counts as a new 4.
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 2.0)
    assert_remaining(ledger, TASK, 2.0)
    ledger.settle(TASK, "tool-a", False, False)
    # The second reservation (4) was released; spent (4) remains.
    assert_remaining(ledger, TASK, 6.0)


def test_re_reserve_same_id_after_settle_failure(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 9.0), True, 1.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 1.0)
    # And again after that settle.
    assert_reserve(ledger.reserve(TASK, "tool-a", 1.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 12. set_cap overwrite ---


def test_set_cap_overwrite_preserves_spent(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    ledger.set_cap(TASK, 20.0)
    assert_remaining(ledger, TASK, 16.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 16.0), True, 0.0)


def test_set_cap_overwrite_preserves_reserved_and_pending_reservation(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.set_cap(TASK, 20.0)
    assert_remaining(ledger, TASK, 16.0)
    # The pending reservation survives the overwrite: still idempotent...
    assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 16.0)
    assert_remaining(ledger, TASK, 16.0)
    # ...and still settles for its original amount (failure releases 4).
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 20.0), True, 0.0)


def test_set_cap_overwrite_same_value_preserves_totals(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.set_cap(TASK, 10.0)
    assert_remaining(ledger, TASK, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)


def test_set_cap_below_total_gives_negative_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 3.0)
    ledger.set_cap(TASK, 6.0)
    # 6 - spent (4) - reserved (3) == -1, exactly.
    assert_remaining(ledger, TASK, -1.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 0.01), False, -1.0)
    assert_remaining(ledger, TASK, -1.0)
    ledger.set_cap(TASK, 2.0)
    assert_remaining(ledger, TASK, -5.0)
    ledger.set_cap(TASK, 7.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.0), True, 0.0)


def test_set_cap_to_zero_with_spent_gives_negative_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    ledger.set_cap(TASK, 0.0)
    assert_remaining(ledger, TASK, -4.0)


# --- 13. Zero cap / zero amount ---


def test_zero_cap_reserve_zero_succeeds_and_positive_fails(ledger):
    ledger.set_cap(TASK, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.01), False, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 1.0), False, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.0), True, 0.0)


def test_zero_amount_reserve_on_positive_cap(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 10.0)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)


@pytest.mark.parametrize("success", [True, False])
def test_zero_amount_reserve_is_idempotent_and_settles(ledger, success):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 10.0)
    # The zero reservation exists: a huge second amount is idempotent.
    assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 10.0)
    ledger.settle(TASK, "tool-a", success, False)
    assert_remaining(ledger, TASK, 10.0)
    # After settling the zero reservation the id is free again.
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)


# --- 14. Negative amount (pinned current behavior) ---


def test_negative_amount_reserve_increases_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    assert_remaining(ledger, TASK, 15.0)


def test_negative_reservation_settle_success_keeps_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    ledger.settle(TASK, "tool-neg", True, False)
    assert_remaining(ledger, TASK, 15.0)
    # Spent is now -5: exactly 15 more fits.
    assert_reserve(ledger.reserve(TASK, "tool-b", 15.0), True, 0.0)


def test_negative_reservation_settle_failure_releases_it(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    ledger.settle(TASK, "tool-neg", False, False)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)


# --- 15. Decimal(str(x)) exact arithmetic ---


def test_tenth_reserves_sum_to_exact_zero(ledger):
    ledger.set_cap(TASK, 0.3)
    assert_remaining(ledger, TASK, 0.3)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.1), True, 0.2)
    assert_remaining(ledger, TASK, 0.2)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.1), True, 0.1)
    assert_remaining(ledger, TASK, 0.1)
    result = ledger.reserve(TASK, "tool-c", 0.1)
    assert result == (True, 0.0)
    assert ledger.remaining(TASK) == 0.0
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.1), False, 0.0)


def test_tenths_settle_to_exact_remaining(ledger):
    ledger.set_cap(TASK, 0.3)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.1), True, 0.2)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.1), True, 0.1)
    assert_reserve(ledger.reserve(TASK, "tool-c", 0.1), True, 0.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert ledger.remaining(TASK) == 0.0
    ledger.settle(TASK, "tool-b", False, False)
    assert ledger.remaining(TASK) == 0.1
    ledger.settle(TASK, "tool-c", True, False)
    assert ledger.remaining(TASK) == 0.1


def test_half_amounts_are_exact(ledger):
    ledger.set_cap(TASK, 5.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.5), True, 2.5)
    assert_reserve(ledger.reserve(TASK, "tool-b", 2.5), True, 0.0)
    assert ledger.remaining(TASK) == 0.0


def test_hundredths_are_exact(ledger):
    ledger.set_cap(TASK, 0.1)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.07), True, 0.03)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.03), True, 0.0)
    assert ledger.remaining(TASK) == 0.0


# --- 16. Multiple tasks are independent ---


def test_multiple_tasks_are_independent(ledger):
    ledger.set_cap(TASK, 10.0)
    ledger.set_cap(OTHER_TASK, 20.0)
    # Same tool_use_id on both tasks: reservations are per task.
    assert_reserve(ledger.reserve(TASK, "shared", 3.0), True, 7.0)
    assert_remaining(ledger, OTHER_TASK, 20.0)
    assert_reserve(ledger.reserve(OTHER_TASK, "shared", 9.0), True, 11.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, OTHER_TASK, 11.0)
    # Idempotent on each task independently.
    assert_reserve(ledger.reserve(TASK, "shared", 999.0), True, 7.0)
    assert_reserve(ledger.reserve(OTHER_TASK, "shared", 1.0), True, 11.0)
    # Settling one task leaves the other untouched.
    ledger.settle(TASK, "shared", True, False)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, OTHER_TASK, 11.0)
    ledger.settle(OTHER_TASK, "shared", False, False)
    assert_remaining(ledger, OTHER_TASK, 20.0)
    assert_remaining(ledger, TASK, 7.0)
    # Exhausting each task does not bleed into the other.
    assert_reserve(ledger.reserve(OTHER_TASK, "tool-b", 20.0), True, 0.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 7.0), True, 0.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)
    # Overwriting one cap leaves the other task exactly as it was.
    ledger.set_cap(TASK, 6.0)
    assert_remaining(ledger, TASK, -4.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)


# --- 17. Multiple reservations settle out of order ---


def test_multiple_reservations_settle_out_of_order(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.0), True, 18.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 5.0), True, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 7.0), True, 6.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 8.0), True, 0.0)
    ledger.settle(TASK, "tool-c", True, False)
    assert_remaining(ledger, TASK, 0.0)
    ledger.settle(TASK, "tool-d", False, False)
    assert_remaining(ledger, TASK, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-e", 8.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 18. Concurrency invariant ---


def test_concurrent_reserves_and_settles_are_consistent(ledger):
    ledger.set_cap(TASK, 10.0)
    thread_count = 20
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        barrier = threading.Barrier(thread_count)
        results = [None] * thread_count
        errors = []

        def reserve_worker(index):
            try:
                barrier.wait(timeout=30)
                results[index] = ledger.reserve(TASK, f"tool-{index}", 1.0)
            except (KeyError, RuntimeError) as exc:  # asserted below
                errors.append(exc)

        threads = [
            threading.Thread(target=reserve_worker, args=(index,))
            for index in range(thread_count)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert all(result is not None for result in results)
        succeeded = [index for index, result in enumerate(results) if result[0]]
        rejected = [result for result in results if not result[0]]
        # Exactly floor(cap / amount) == 10 reservations succeed.
        assert len(succeeded) == 10
        assert len(rejected) == 10
        assert sorted(results[index][1] for index in succeeded) == [
            float(value) for value in range(10)
        ]
        for result in rejected:
            assert result == (False, 0.0)
        assert_remaining(ledger, TASK, 0.0)

        settle_barrier = threading.Barrier(len(succeeded))
        settle_errors = []

        def settle_worker(tool_index):
            try:
                settle_barrier.wait(timeout=30)
                ledger.settle(TASK, f"tool-{tool_index}", True, False)
            except (KeyError, RuntimeError) as exc:  # asserted below
                settle_errors.append(exc)

        settle_threads = [
            threading.Thread(target=settle_worker, args=(index,)) for index in succeeded
        ]
        for thread in settle_threads:
            thread.start()
        for thread in settle_threads:
            thread.join(timeout=30)

        assert settle_errors == []
        # All 10 units are now spent: remaining unchanged, nothing fits.
        assert_remaining(ledger, TASK, 0.0)
        assert_reserve(ledger.reserve(TASK, "tool-extra", 0.01), False, 0.0)
        assert_reserve(ledger.reserve(TASK, "tool-extra-2", 1.0), False, 0.0)
    finally:
        sys.setswitchinterval(old_interval)


# --- 19. Exotic-but-lawful ids and ordering races (adapted per Plan 27 A1) ---
# None / unhashable ids are excluded from the Dynamo matrix (typed-contract
# carve-out); empty, unicode, padded, and str-subclass ids are kept.


class TaskIdStr(str):
    """A str-typed task id with plain-str hash/equality."""


@pytest.mark.parametrize(
    "exotic_task_id",
    ["", "task-ü-🔥", "  padded  ", TaskIdStr("sub-1")],
)
def test_exotic_task_id_full_lifecycle(ledger, exotic_task_id):
    assert_remaining(ledger, exotic_task_id, 0.0)
    assert ledger.settle(exotic_task_id, "t1", True, False) is None
    with pytest.raises(KeyError):
        ledger.reserve(exotic_task_id, "t1", 1.0)
    assert ledger.set_cap(exotic_task_id, 10.0) is None
    assert_remaining(ledger, exotic_task_id, 10.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 999.0), True, 7.0)
    ledger.settle(exotic_task_id, "t1", False, False)
    assert_remaining(ledger, exotic_task_id, 10.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 4.0), True, 6.0)
    ledger.set_cap(exotic_task_id, 20.0)
    assert_remaining(ledger, exotic_task_id, 16.0)
    # Pending reservation survives the re-cap: still idempotent.
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 999.0), True, 16.0)
    ledger.settle(exotic_task_id, "t1", True, False)
    assert_remaining(ledger, exotic_task_id, 16.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t2", 16.0), True, 0.0)
    assert_remaining(ledger, exotic_task_id, 0.0)


def test_str_subclass_and_plain_str_ids_name_the_same_task(ledger):
    ledger.set_cap(TaskIdStr("xc"), 10.0)
    assert_remaining(ledger, "xc", 10.0)
    assert_reserve(ledger.reserve("xc", "t", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TaskIdStr("xc"), "t", 999.0), True, 7.0)
    ledger.settle(TaskIdStr("xc"), "t", True, False)
    assert_remaining(ledger, TaskIdStr("xc"), 7.0)
    ledger.set_cap("yc", 10.0)
    assert_reserve(ledger.reserve(TaskIdStr("yc"), "t", 3.0), True, 7.0)
    ledger.settle("yc", "t", False, False)
    assert_remaining(ledger, "yc", 10.0)


def test_settle_and_failed_reserve_before_cap_leave_no_phantom_reservation(ledger):
    assert ledger.settle("s1", "t", True, False) is None
    with pytest.raises(KeyError):
        ledger.reserve("s1", "t", 5.0)
    ledger.set_cap("s1", 10.0)
    # No phantom reservation: the same tool id reserves fresh, exactly once.
    assert_reserve(ledger.reserve("s1", "t", 5.0), True, 5.0)
    ledger.settle("s1", "t", False, False)
    assert_remaining(ledger, "s1", 10.0)
    ledger.settle("s1", "t", True, False)
    assert_remaining(ledger, "s1", 10.0)
    assert_reserve(ledger.reserve("s1", "t", 10.0), True, 0.0)


def test_concurrent_set_cap_and_reserve_race_has_only_legal_outcomes():
    def run_one_trial():
        raced = DynamoLedger(FakeDynamoTable())
        barrier = threading.Barrier(3)
        outcomes = {}

        def do_set_cap():
            barrier.wait()
            raced.set_cap("race", 10.0)

        def do_reserve():
            barrier.wait()
            try:
                outcomes["reserve"] = raced.reserve("race", "t", 3.0)
            except KeyError:
                outcomes["reserve"] = "KeyError"

        def do_remaining():
            barrier.wait()
            outcomes["remaining"] = raced.remaining("race")

        threads = [
            threading.Thread(target=worker)
            for worker in (do_set_cap, do_reserve, do_remaining)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return raced, outcomes

    for _trial in range(50):
        raced, outcomes = run_one_trial()

        # Reserve either lost the race (KeyError, before the cap existed)
        # or won it (exactly (True, 7.0)); never a partial/None-cap outcome.
        assert outcomes["reserve"] in ("KeyError", (True, 7.0))
        assert outcomes["remaining"] in (0.0, 10.0, 7.0)
        expected_final = 7.0 if outcomes["reserve"] == (True, 7.0) else 10.0
        assert_remaining(raced, "race", expected_final)
        if outcomes["reserve"] == (True, 7.0):
            assert_reserve(raced.reserve("race", "t", 999.0), True, 7.0)
            raced.settle("race", "t", False, False)
            assert_remaining(raced, "race", 10.0)


# --- ACC-015..019 exact cases (Plan 27 A4) ---


def test_acc015_reserve_and_settle_within_cap_accounts_spend_once(ledger):
    ledger.set_cap(TASK, 0.06)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.03), True, 0.03)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 0.03)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 0.03)


def test_acc016_insufficient_cap_blocks_next_paid_call(ledger):
    ledger.set_cap(TASK, 0.03)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.03), True, 0.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.02), False, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_acc017_reserving_is_idempotent_per_tool_use_id(ledger):
    ledger.set_cap(TASK, 0.05)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.02), True, 0.03)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.02), True, 0.03)
    assert_remaining(ledger, TASK, 0.03)


def test_acc018_concurrent_reservations_cannot_both_pass():
    ledger = DynamoLedger(FakeDynamoTable())
    ledger.set_cap(TASK, 0.03)
    barrier = threading.Barrier(2)
    results = [None] * 2
    errors = []

    def worker(index):
        try:
            barrier.wait(timeout=30)
            results[index] = ledger.reserve(TASK, f"tool-{index}", 0.02)
        except Exception as exc:  # noqa: BLE001 (collect any worker failure; asserted below)
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert sorted(results) == [(False, 0.01), (True, 0.01)]
    assert_remaining(ledger, TASK, 0.01)


def test_acc019_cancelled_call_releases_reservation_without_charging(ledger):
    ledger.set_cap(TASK, 0.05)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.02), True, 0.03)
    ledger.settle(TASK, "tool-a", False, True)
    assert_remaining(ledger, TASK, 0.05)
    ledger.settle(TASK, "tool-a", False, True)
    assert_remaining(ledger, TASK, 0.05)


# --- N1. Wire pins ---


def test_dynamo_ledger_satisfies_ledger_runtime_protocol():
    assert isinstance(DynamoLedger(FakeDynamoTable()), Ledger)


def test_set_cap_wire_kwargs_are_pinned():
    ledger, fake = make_ledger()
    assert ledger.set_cap(TASK, 0.1) is None
    # OCC happy path on a fresh item: 1 consistent get + 1 conditional update.
    assert fake.get_calls == [
        {"Key": {"pk": "TASK#task-1", "sk": "LEDGER"}, "ConsistentRead": True}
    ]
    assert fake.update_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "UpdateExpression": SET_CAP_EXPRESSION,
            "ConditionExpression": SET_CAP_NEW_CONDITION,
            "ExpressionAttributeValues": {
                ":cap": Decimal("0.1"),
                ":zero": Decimal(0),
                ":empty": {},
                ":remaining": Decimal("0.1"),
            },
            "ReturnValues": "ALL_NEW",
        }
    ]
    values = fake.update_calls[0]["ExpressionAttributeValues"]
    assert isinstance(values[":cap"], Decimal)
    assert str(values[":cap"]) == "0.1"
    assert isinstance(values[":zero"], Decimal)
    assert isinstance(values[":remaining"], Decimal)
    # Existing-item branch: re-cap pins the OCC equality condition + olds.
    fake.get_calls.clear()
    fake.update_calls.clear()
    assert ledger.set_cap(TASK, 0.2) is None
    assert fake.get_calls == [
        {"Key": {"pk": "TASK#task-1", "sk": "LEDGER"}, "ConsistentRead": True}
    ]
    assert fake.update_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "UpdateExpression": SET_CAP_EXPRESSION,
            "ConditionExpression": SET_CAP_EXISTING_CONDITION,
            "ExpressionAttributeValues": {
                ":cap": Decimal("0.2"),
                ":zero": Decimal(0),
                ":empty": {},
                ":remaining": Decimal("0.2"),
                ":oldcap": Decimal("0.1"),
                ":oldspent": Decimal(0),
                ":oldreserved": Decimal(0),
            },
            "ReturnValues": "ALL_NEW",
        }
    ]


def test_reserve_wire_kwargs_are_pinned():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.update_calls.clear()
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.1), True, 9.9)
    assert fake.update_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "UpdateExpression": RESERVE_EXPRESSION,
            "ConditionExpression": RESERVE_CONDITION,
            "ExpressionAttributeNames": {"#tid": "tool-a"},
            "ExpressionAttributeValues": {":amt": Decimal("0.1")},
            "ReturnValues": "ALL_NEW",
        }
    ]
    amt = fake.update_calls[0]["ExpressionAttributeValues"][":amt"]
    assert isinstance(amt, Decimal)
    assert str(amt) == "0.1"


def test_settle_success_wire_kwargs_are_pinned():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.update_calls.clear()
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert fake.update_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "UpdateExpression": SETTLE_SUCCESS_EXPRESSION,
            "ConditionExpression": SETTLE_CONDITION,
            "ExpressionAttributeNames": {"#tid": "tool-a"},
            "ExpressionAttributeValues": {":amt": Decimal("4.0")},
            "ReturnValues": "ALL_NEW",
        }
    ]
    amt = fake.update_calls[0]["ExpressionAttributeValues"][":amt"]
    assert isinstance(amt, Decimal)
    assert str(amt) == "4.0"


def test_settle_failure_wire_kwargs_are_pinned():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.update_calls.clear()
    assert ledger.settle(TASK, "tool-a", False, True) is None
    assert fake.update_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "UpdateExpression": SETTLE_FAILURE_EXPRESSION,
            "ConditionExpression": SETTLE_CONDITION,
            "ExpressionAttributeNames": {"#tid": "tool-a"},
            "ExpressionAttributeValues": {":amt": Decimal("4.0")},
            "ReturnValues": "ALL_NEW",
        }
    ]


def test_remaining_wire_kwargs_are_pinned():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.get_calls.clear()
    assert_remaining(ledger, TASK, 10.0)
    assert fake.get_calls == [
        {
            "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
            "ConsistentRead": True,
        }
    ]
    assert fake.get_calls[0]["ConsistentRead"] is True


# --- N2. Bound table name default and override ---


def test_default_table_name_is_task_ledger():
    fake = FakeDynamoTable()
    ledger = DynamoLedger(fake)
    ledger.set_cap(TASK, 10.0)
    ledger.remaining(TASK)
    assert fake.name == "task-ledger"
    assert fake.update_calls
    assert fake.get_calls
    assert all("TableName" not in call for call in fake.update_calls)
    assert all("TableName" not in call for call in fake.get_calls)


def test_custom_table_name_is_used_on_every_call():
    ledger, fake = make_ledger(name="custom-ledger-table")
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    ledger.settle(TASK, "tool-a", True, False)
    ledger.remaining(TASK)
    assert fake.name == "custom-ledger-table"
    assert fake.update_calls
    assert fake.get_calls
    assert all("TableName" not in call for call in fake.update_calls)
    assert all("TableName" not in call for call in fake.get_calls)
    # The bound name keys the store: the lifecycle above landed on this
    # fake (remaining reflects cap 10 - spent 4), not on any default table.
    assert_remaining(ledger, TASK, 6.0)


# --- N3. Import / construction isolation (subprocess, AWS env stripped) ---


def test_import_and_construction_need_no_aws_environment():
    script = textwrap.dedent(
        """\
        import sys
        from decimal import Decimal

        from shared_python.dynamo_ledger import DynamoLedger

        ITEM = {
            "cap_usdc": Decimal("10"),
            "spent_usdc": Decimal("0"),
            "reserved_usdc": Decimal("3"),
            "reservations": {"tool-a": Decimal("3")},
        }

        class CannedTable:
            name = "task-ledger"

            def get_item(self, *, Key, ConsistentRead):
                assert ConsistentRead is True
                assert set(Key) == {"pk", "sk"}
                return {"Item": dict(ITEM)}

            def update_item(
                self,
                *,
                Key,
                UpdateExpression,
                ConditionExpression=None,
                ExpressionAttributeNames=None,
                ExpressionAttributeValues=None,
                ReturnValues=None,
            ):
                assert set(Key) == {"pk", "sk"}
                assert ReturnValues == "ALL_NEW"
                return {"Attributes": dict(ITEM)}

        ledger = DynamoLedger(CannedTable())
        ledger.set_cap("t", 10.0)
        assert ledger.reserve("t", "tool-a", 3.0) == (True, 7.0)
        assert ledger.remaining("t") == 7.0
        ledger.settle("t", "tool-a", True, False)
        assert "boto3" not in sys.modules
        assert "moto" not in sys.modules
        assert "botocore" in sys.modules
        print("isolation-ok")
        """
    )
    env = {key: value for key, value in os.environ.items() if not key.startswith("AWS_")}
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "isolation-ok" in result.stdout


# --- N4. Conditional-failure classification via fault injection ---


def test_reserve_injected_failure_then_reservation_present_returns_true():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    fake.update_calls.clear()
    fake.fail_next_updates(1)
    assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 7.0)
    assert len(fake.update_calls) == 1
    assert_remaining(ledger, TASK, 7.0)


def test_reserve_injected_failures_then_success_on_third_attempt():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.fail_next_updates(2)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert len(fake.update_calls) == 4  # 1 set_cap + 3 reserve attempts
    assert_remaining(ledger, TASK, 7.0)


def test_reserve_injected_failures_exhausted_returns_false_when_capacity_gone():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)
    fake.update_calls.clear()
    fake.fail_next_updates(3)
    assert_reserve(ledger.reserve(TASK, "tool-b", 1.0), False, 0.0)
    assert len(fake.update_calls) == 3
    assert_remaining(ledger, TASK, 0.0)


def test_settle_injected_failures_then_success_on_third_attempt():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.update_calls.clear()
    fake.fail_next_updates(2)
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert len(fake.update_calls) == 3
    assert_remaining(ledger, TASK, 6.0)
    # The charge really landed exactly once: exactly 6 more fits.
    assert_reserve(ledger.reserve(TASK, "tool-b", 6.0), True, 0.0)


def test_settle_contention_after_three_failures_raises_runtime_error():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.update_calls.clear()
    fake.fail_next_updates(3)
    with pytest.raises(RuntimeError, match="contention"):
        ledger.settle(TASK, "tool-a", True, False)
    assert len(fake.update_calls) == 3
    # Entry intact: reserved 4 still held, and a later settle releases it.
    assert_remaining(ledger, TASK, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


def test_settle_contention_final_reread_entry_gone_returns_none():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    failures = {"count": 0}

    def remove_entry_on_third_failure(client):
        failures["count"] += 1
        if failures["count"] == 3:
            client._force_remove_reservation(TASK, "tool-a")

    fake.on_injected_failure = remove_entry_on_third_failure
    fake.update_calls.clear()
    fake.fail_next_updates(3)
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert failures["count"] == 3
    assert len(fake.update_calls) == 3
    assert_remaining(ledger, TASK, 6.0)


def test_settle_contention_final_reread_item_gone_returns_none():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    failures = {"count": 0}

    def remove_item_on_third_failure(client):
        failures["count"] += 1
        if failures["count"] == 3:
            client._force_remove_item(TASK)

    fake.on_injected_failure = remove_item_on_third_failure
    fake.update_calls.clear()
    fake.fail_next_updates(3)
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert failures["count"] == 3
    assert len(fake.update_calls) == 3
    assert_remaining(ledger, TASK, 0.0)


# --- N5. Non-conditional failures propagate unchanged ---


def _other_client_error():
    return ClientError(
        {"Error": {"Code": "ValidationException", "Message": "boom"}}, "UpdateItem"
    )


def test_nonconditional_client_error_propagates_from_set_cap():
    ledger, fake = make_ledger()
    error = _other_client_error()
    fake.fail_next_update_with(error)
    with pytest.raises(ClientError) as excinfo:
        ledger.set_cap(TASK, 10.0)
    assert excinfo.value is error
    assert_remaining(ledger, TASK, 0.0)


def test_nonconditional_client_error_propagates_from_reserve_without_retry():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.update_calls.clear()
    error = _other_client_error()
    fake.fail_next_update_with(error)
    with pytest.raises(ClientError) as excinfo:
        ledger.reserve(TASK, "tool-a", 3.0)
    assert excinfo.value is error
    assert len(fake.update_calls) == 1
    assert_remaining(ledger, TASK, 10.0)


def test_nonconditional_client_error_propagates_from_settle():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    error = _other_client_error()
    fake.fail_next_update_with(error)
    with pytest.raises(ClientError) as excinfo:
        ledger.settle(TASK, "tool-a", True, False)
    assert excinfo.value is error
    # Entry intact: a later failure-settle releases the full 4.
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


def test_non_client_error_propagates_from_set_cap():
    ledger, fake = make_ledger()
    error = RuntimeError("fake boom")
    fake.fail_next_update_with(error)
    with pytest.raises(RuntimeError) as excinfo:
        ledger.set_cap(TASK, 10.0)
    assert excinfo.value is error
    assert_remaining(ledger, TASK, 0.0)


def test_non_client_error_propagates_from_reserve_without_retry():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.update_calls.clear()
    error = RuntimeError("fake boom")
    fake.fail_next_update_with(error)
    with pytest.raises(RuntimeError) as excinfo:
        ledger.reserve(TASK, "tool-a", 3.0)
    assert excinfo.value is error
    assert len(fake.update_calls) == 1
    assert_remaining(ledger, TASK, 10.0)


def test_non_client_error_propagates_from_settle():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    error = RuntimeError("fake boom")
    fake.fail_next_update_with(error)
    with pytest.raises(RuntimeError) as excinfo:
        ledger.settle(TASK, "tool-a", True, False)
    assert excinfo.value is error
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


# --- Mutation hardening: _is_conditional_failure default and settle message ---
# A ClientError whose response has no "Error" key at all is not a
# conditional failure: classification must fall back to the {} default
# (Code is None) and the original error must propagate unchanged, rather
# than dereferencing a None default.


@pytest.mark.parametrize(
    "response",
    [{}, {"ResponseMetadata": {"HTTPStatusCode": 400, "RequestId": "req-1"}}],
)
def test_client_error_without_error_key_propagates_from_reserve(response):
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    fake.update_calls.clear()
    error = ClientError(response, "UpdateItem")
    fake.fail_next_update_with(error)
    with pytest.raises(ClientError) as excinfo:
        ledger.reserve(TASK, "tool-a", 3.0)
    assert excinfo.value is error
    assert len(fake.update_calls) == 1
    assert_remaining(ledger, TASK, 10.0)


@pytest.mark.parametrize(
    "response",
    [{}, {"ResponseMetadata": {"HTTPStatusCode": 400, "RequestId": "req-1"}}],
)
def test_client_error_without_error_key_propagates_from_settle(response):
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.update_calls.clear()
    error = ClientError(response, "UpdateItem")
    fake.fail_next_update_with(error)
    with pytest.raises(ClientError) as excinfo:
        ledger.settle(TASK, "tool-a", True, False)
    assert excinfo.value is error
    assert len(fake.update_calls) == 1
    # Entry intact: a later failure-settle releases the full 4.
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


def test_settle_contention_error_message_is_exact():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 10.0)
    ledger.reserve(TASK, "tool-a", 4.0)
    fake.fail_next_updates(3)
    with pytest.raises(RuntimeError) as excinfo:
        ledger.settle(TASK, "tool-a", True, False)
    assert str(excinfo.value) == (
        "settle contention: reservation 'tool-a' for task 'task-1' "
        "still present after 3 attempts"
    )


# --- Mutation hardening: settle amount selection after _settle_update split ---
# With two pending reservations of different amounts, settle must send the
# selected tool_use_id's amount as :amt (not the other reservation's) and
# apply only that reservation's effect.


def test_settle_uses_selected_reservation_amount_with_multiple_pending():
    ledger, fake = make_ledger()
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.0), True, 18.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 7.0), True, 11.0)
    fake.update_calls.clear()
    ledger.settle(TASK, "tool-b", False, False)
    assert len(fake.update_calls) == 1
    call = fake.update_calls[0]
    assert call["ExpressionAttributeNames"] == {"#tid": "tool-b"}
    assert call["ExpressionAttributeValues"] == {":amt": Decimal("7.0")}
    # Failure releases only tool-b's 7: cap 20 - spent 0 - reserved 2 == 18.
    assert_remaining(ledger, TASK, 18.0)
    fake.update_calls.clear()
    ledger.settle(TASK, "tool-a", True, False)
    assert len(fake.update_calls) == 1
    call = fake.update_calls[0]
    assert call["ExpressionAttributeNames"] == {"#tid": "tool-a"}
    assert call["ExpressionAttributeValues"] == {":amt": Decimal("2.0")}
    # Success charges only tool-a's 2: cap 20 - spent 2 - reserved 0 == 18.
    assert_remaining(ledger, TASK, 18.0)


# --- Stubber legs: real resource Table (Plan 37 section 6) ---
# Stubber hooks the client below the resource Table. Empirically (coder
# probe) the resource layer inserts TableName into the client params while
# Key / ExpressionAttributeValues arrive plain (Decimal, {}); there is no
# TableName at the Table boundary our code calls. Expected params below
# therefore pin the plain boundary plus that resource-inserted TableName.


def _real_resource_table():
    import boto3

    resource = boto3.resource(
        "dynamodb",
        region_name="us-east-1",
        aws_access_key_id="x",
        aws_secret_access_key="y",
    )
    return resource.Table("task-ledger")


def _wire_item(task_id, cap, spent, reserved, reservations):
    remaining = Decimal(cap) - Decimal(spent) - Decimal(reserved)
    return {
        "pk": {"S": f"TASK#{task_id}"},
        "sk": {"S": "LEDGER"},
        "cap_usdc": {"N": str(cap)},
        "spent_usdc": {"N": str(spent)},
        "reserved_usdc": {"N": str(reserved)},
        "remaining_usdc": {"N": str(remaining)},
        "reservations": {
            "M": {tid: {"N": str(amount)} for tid, amount in reservations.items()}
        },
    }


def _reserve_expected_params(task_id, tool_use_id, amount):
    return {
        "TableName": "task-ledger",
        "Key": {"pk": f"TASK#{task_id}", "sk": "LEDGER"},
        "UpdateExpression": RESERVE_EXPRESSION,
        "ConditionExpression": RESERVE_CONDITION,
        "ExpressionAttributeNames": {"#tid": tool_use_id},
        "ExpressionAttributeValues": {":amt": Decimal(str(amount))},
        "ReturnValues": "ALL_NEW",
    }


def _get_expected_params(task_id):
    return {
        "TableName": "task-ledger",
        "Key": {"pk": f"TASK#{task_id}", "sk": "LEDGER"},
        "ConsistentRead": True,
    }


def test_stubber_resource_table_set_cap_plain_boundary():
    from botocore.stub import Stubber

    table = _real_resource_table()
    assert table.name == "task-ledger"
    ledger = DynamoLedger(table)
    stubber = Stubber(table.meta.client)
    stubber.activate()
    try:
        stubber.add_response(
            "get_item",
            {},
            expected_params=_get_expected_params(TASK),
        )
        stubber.add_response(
            "update_item",
            {"Attributes": _wire_item(TASK, "10.0", "0", "0", {})},
            expected_params={
                "TableName": "task-ledger",
                "Key": {"pk": "TASK#task-1", "sk": "LEDGER"},
                "UpdateExpression": SET_CAP_EXPRESSION,
                "ConditionExpression": SET_CAP_NEW_CONDITION,
                "ExpressionAttributeValues": {
                    ":cap": Decimal("10.0"),
                    ":zero": Decimal(0),
                    ":empty": {},
                    ":remaining": Decimal("10.0"),
                },
                "ReturnValues": "ALL_NEW",
            },
        )
        assert ledger.set_cap(TASK, 10.0) is None
        stubber.assert_no_pending_responses()
    finally:
        stubber.deactivate()


def test_stubber_resource_reserve_conditional_is_idempotent():
    from botocore.stub import Stubber

    table = _real_resource_table()
    ledger = DynamoLedger(table)
    stubber = Stubber(table.meta.client)
    stubber.activate()
    try:
        stubber.add_client_error(
            "update_item",
            http_status_code=400,
            service_error_code="ConditionalCheckFailedException",
            service_message="conditional failure",
            expected_params=_reserve_expected_params(TASK, "tool-a", 999.0),
        )
        stubber.add_response(
            "get_item",
            {"Item": _wire_item(TASK, "10.0", "0", "3.0", {"tool-a": "3.0"})},
            expected_params=_get_expected_params(TASK),
        )
        assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 7.0)
        stubber.assert_no_pending_responses()
    finally:
        stubber.deactivate()


def test_stubber_resource_reserve_conditional_insufficient_after_retries():
    from botocore.stub import Stubber

    table = _real_resource_table()
    ledger = DynamoLedger(table)
    stubber = Stubber(table.meta.client)
    stubber.activate()
    try:
        for _attempt in range(3):
            stubber.add_client_error(
                "update_item",
                http_status_code=400,
                service_error_code="ConditionalCheckFailedException",
                service_message="conditional failure",
                expected_params=_reserve_expected_params(TASK, "tool-a", 1.0),
            )
            stubber.add_response(
                "get_item",
                {"Item": _wire_item(TASK, "10.0", "0", "3.0", {"tool-b": "3.0"})},
                expected_params=_get_expected_params(TASK),
            )
        assert_reserve(ledger.reserve(TASK, "tool-a", 1.0), False, 7.0)
        stubber.assert_no_pending_responses()
    finally:
        stubber.deactivate()


def test_stubber_resource_nonconditional_error_propagates_from_reserve():
    from botocore.stub import Stubber

    table = _real_resource_table()
    ledger = DynamoLedger(table)
    stubber = Stubber(table.meta.client)
    stubber.activate()
    try:
        stubber.add_client_error(
            "update_item",
            http_status_code=400,
            service_error_code="ValidationException",
            service_message="boom",
            expected_params=_reserve_expected_params(TASK, "tool-a", 3.0),
        )
        with pytest.raises(ClientError) as excinfo:
            ledger.reserve(TASK, "tool-a", 3.0)
        assert excinfo.value.response["Error"]["Code"] == "ValidationException"
        stubber.assert_no_pending_responses()
    finally:
        stubber.deactivate()


# --- G6 OCC set_cap legs (Plan 37 D5) ---


def test_set_cap_occ_conditional_failure_then_retry_succeeds():
    ledger, fake = make_ledger()
    fake.fail_next_updates(1)
    ledger.set_cap(TASK, 10.0)
    # One failed attempt (get+update) then a successful retry (get+update).
    assert len(fake.get_calls) == 2
    assert len(fake.update_calls) == 2
    assert_remaining(ledger, TASK, 10.0)


def test_set_cap_occ_exhaust_raises_contention_no_partial_write():
    ledger, fake = make_ledger()
    fake.fail_next_updates(3)
    with pytest.raises(RuntimeError) as excinfo:
        ledger.set_cap(TASK, 10.0)
    assert str(excinfo.value) == "set_cap contention"
    assert fake._items == {}
    assert len(fake.update_calls) == 3
    assert_remaining(ledger, TASK, 0.0)


def test_legacy_item_without_remaining_heals_on_set_cap():
    ledger, fake = make_ledger()
    fake._items[(fake.name, "TASK#task-1", "LEDGER")] = {
        "pk": "TASK#task-1",
        "sk": "LEDGER",
        "cap_usdc": Decimal("10.0"),
        "spent_usdc": Decimal(0),
        "reserved_usdc": Decimal("3.0"),
        "reservations": {"tool-b": Decimal("3.0")},
    }
    # Missing remaining_usdc: guard comparison is false -> (False, computed).
    assert_reserve(ledger.reserve(TASK, "tool-a", 1.0), False, 7.0)
    ledger.set_cap(TASK, 10.0)
    stored = fake._items[(fake.name, "TASK#task-1", "LEDGER")]
    assert stored["remaining_usdc"] == Decimal("7.0")
    assert_reserve(ledger.reserve(TASK, "tool-a", 1.0), True, 6.0)


def test_exotic_partial_item_set_cap_raises_contention():
    ledger, fake = make_ledger()
    fake._items[(fake.name, "TASK#task-1", "LEDGER")] = {
        "pk": "TASK#task-1",
        "sk": "LEDGER",
        "cap_usdc": Decimal("5.0"),
    }
    with pytest.raises(RuntimeError) as excinfo:
        ledger.set_cap(TASK, 10.0)
    assert str(excinfo.value) == "set_cap contention"
    # Missing spent/reserved totals default to Decimal(0) in the OCC
    # computation: every attempt must send :remaining 10.0 - 0 - 0 and
    # :oldspent/:oldreserved of 0 (a Decimal(1) default would show here
    # even though the outcome — contention — is unchanged).
    assert len(fake.update_calls) == 3
    for call in fake.update_calls:
        assert call["ExpressionAttributeValues"] == {
            ":cap": Decimal("10.0"),
            ":zero": Decimal(0),
            ":empty": {},
            ":remaining": Decimal("10.0"),
            ":oldcap": Decimal("5.0"),
            ":oldspent": Decimal(0),
            ":oldreserved": Decimal(0),
        }
