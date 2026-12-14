"""S0b task-store claim-layer tests (Plan 68 §4/§7): parity + dialect pins.

The store is unused by any route in S0b; these tests pin the claim
protocol (create/get/claim/complete/fail), the exact Dynamo conditional
dialect (§4.4) via a pinned-expression fake table, number/schema
handling (§4.3), snapshot carriage (§5), and the composition resolver.
"""

import copy
import re
import subprocess
import sys
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from buyer_api.main import _resolve_task_store, create_app
from buyer_api.stores import InMemorySettingsStore
from buyer_api.tasks import (
    DynamoTaskStore,
    InMemoryTaskStore,
    TaskAlreadyExists,
)
from buyer_api.turn_runner import TurnOutcome
from shared_python.in_memory_ledger import InMemoryLedger

CLAIM_UPDATE = "SET #status = :running, started_at = :now, updated_at = :now"
COMPLETE_UPDATE = (
    "SET #status = :completed, outcome = :outcome, agent_state_final = :asf, "
    "spend_total_usdc = :spend, finished_at = :fin, updated_at = :fin"
)
FAIL_UPDATE = (
    "SET #status = :failed, outcome = :outcome, spend_total_usdc = :spend, "
    "finished_at = :fin, updated_at = :fin"
)
CREATE_CONDITION = "attribute_not_exists(pk) AND attribute_not_exists(sk)"
CLAIM_CONDITION = "#status = :queued"
RUNNING_CONDITION = "#status = :running AND started_at = :exp"
STATUS_NAMES = {"#status": "status"}

STARTED = "2026-12-14T10:00:00+00:00"
SECOND = "2026-12-14T10:05:00+00:00"
FINISHED = "2026-12-14T10:10:00+00:00"
EARLY = "2026-12-14T09:00:00+00:00"
ONE_SECOND_BEFORE_STARTED = "2026-12-14T09:59:59+00:00"
WRONG_TOKEN = "2026-12-14T23:59:59+00:00"

TOKENS = {"token-a": {"sub": "user-a", "token_use": "id"}}
AUTH_A = {"Authorization": "Bearer token-a"}


def _conditional(op="UpdateItem"):
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "nope"}},
        op,
    )


def _validation_error(op="UpdateItem"):
    return ClientError(
        {"Error": {"Code": "ValidationException", "Message": "bad wire"}},
        op,
    )


class FakeTaskTable:
    """Offline task-ledger fake pinned to the S0b TASK dialect (§4.4)."""

    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()
        self.get_calls = []
        self.put_calls = []
        self.update_calls = []
        self._put_errors = []
        self._update_errors = []

    def fail_put_with(self, error):
        self._put_errors.append(error)

    def fail_next_updates(self, count):
        for _ in range(count):
            self._update_errors.append(_conditional())

    def fail_next_update_with(self, error):
        self._update_errors.append(error)

    def seed(self, item):
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        with self.lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert "TableName" not in kwargs
            assert kwargs.get("ConsistentRead") is True
            key = kwargs["Key"]
            assert set(key) == {"pk", "sk"}
            assert key["sk"] == "TASK"
            assert key["pk"].startswith("TASK#")
            item = self.items.get((key["pk"], key["sk"]))
            return {} if item is None else {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        with self.lock:
            self.put_calls.append(copy.deepcopy(kwargs))
            assert "TableName" not in kwargs
            assert kwargs.get("ConditionExpression") == CREATE_CONDITION
            if self._put_errors:
                raise self._put_errors.pop(0)
            item = kwargs["Item"]
            assert item["sk"] == "TASK"
            assert item["pk"] == f"TASK#{item['task_id']}"
            key = (item["pk"], item["sk"])
            if key in self.items:
                raise _conditional("PutItem")
            self.items[key] = copy.deepcopy(item)
            return {}

    def update_item(self, **kwargs):
        with self.lock:
            self.update_calls.append(copy.deepcopy(kwargs))
            assert "TableName" not in kwargs
            assert kwargs.get("UpdateExpression") in (
                CLAIM_UPDATE,
                COMPLETE_UPDATE,
                FAIL_UPDATE,
            )
            assert kwargs.get("ExpressionAttributeNames") == STATUS_NAMES
            if self._update_errors:
                raise self._update_errors.pop(0)
            values = kwargs["ExpressionAttributeValues"]
            key = (kwargs["Key"]["pk"], kwargs["Key"]["sk"])
            item = self.items.get(key)
            expression = kwargs["UpdateExpression"]
            condition = kwargs.get("ConditionExpression")
            if expression == CLAIM_UPDATE:
                assert condition == CLAIM_CONDITION
                assert values[":running"] == "running"
                assert values[":queued"] == "queued"
                passed = item is not None and item.get("status") == "queued"
                if not passed:
                    raise _conditional()
                item["status"] = values[":running"]
                item["started_at"] = values[":now"]
                item["updated_at"] = values[":now"]
            elif expression == COMPLETE_UPDATE:
                assert condition == RUNNING_CONDITION
                assert values[":completed"] == "completed"
                assert values[":running"] == "running"
                assert isinstance(values[":spend"], Decimal)
                passed = (
                    item is not None
                    and item.get("status") == "running"
                    and item.get("started_at") == values[":exp"]
                )
                if not passed:
                    raise _conditional()
                item["status"] = values[":completed"]
                item["outcome"] = copy.deepcopy(values[":outcome"])
                item["agent_state_final"] = copy.deepcopy(values[":asf"])
                item["spend_total_usdc"] = values[":spend"]
                item["finished_at"] = values[":fin"]
                item["updated_at"] = values[":fin"]
            else:
                assert values[":failed"] == "failed"
                assert isinstance(values[":spend"], Decimal)
                if condition == CLAIM_CONDITION:
                    assert values[":queued"] == "queued"
                    passed = item is not None and item.get("status") == "queued"
                else:
                    assert condition == RUNNING_CONDITION
                    assert values[":running"] == "running"
                    passed = (
                        item is not None
                        and item.get("status") == "running"
                        and item.get("started_at") == values[":exp"]
                    )
                if not passed:
                    raise _conditional()
                item["status"] = values[":failed"]
                item["outcome"] = copy.deepcopy(values[":outcome"])
                item["spend_total_usdc"] = values[":spend"]
                item["finished_at"] = values[":fin"]
                item["updated_at"] = values[":fin"]
            return {"Attributes": copy.deepcopy(item)}


@pytest.fixture(params=["memory", "dynamo"])
def parity(request):
    if request.param == "memory":
        return SimpleNamespace(store=InMemoryTaskStore(), table=None)
    table = FakeTaskTable()
    return SimpleNamespace(store=DynamoTaskStore(table), table=table)


def make_record(task_id="task-1", **overrides):
    record = {
        "task_id": task_id,
        "user_id": "user-a",
        "session_id": "session-1",
        "created_at": "2026-12-14T10:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
        "cap_usdc": 0.5,
        "message": "olá, quero comprar um fone — ação",
        "invocation_state": {
            "user_id": "user-a",
            "task_id": task_id,
            "user_postal_code": "01310-100",
            "shipping_method": "express",
            "customer_profile": {
                "score": 1.5,
                "age": 30,
                "preferences": {"budget": 12.25},
            },
            "usage_limits": {"remaining_credits": 1000},
        },
        "settings_snapshot": {
            "postal_code": "01310-100",
            "shipping_method": "express",
            "customer_profile": {"score": 1.5, "tier": "gold"},
            "per_turn_spending_usdc": 0.5,
        },
        "agent_state": {
            "product_id": "fone-xyz",
            "locked_store": None,
            "coupon_code": None,
        },
        "session_version": 3,
    }
    record.update(overrides)
    return record


def expected_queued(record):
    expected = copy.deepcopy(record)
    expected["status"] = "queued"
    expected["schema_version"] = 1
    return expected


def make_seed_item(task_id="task-seed", **overrides):
    item = {
        "pk": f"TASK#{task_id}",
        "sk": "TASK",
        "schema_version": Decimal(1),
        "task_id": task_id,
        "user_id": "user-a",
        "session_id": "session-1",
        "status": "queued",
        "created_at": "2026-12-14T10:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
        "cap_usdc": Decimal("0.5"),
        "message": "seeded",
        "invocation_state": {"customer_profile": {"score": Decimal("1.5")}},
        "settings_snapshot": {
            "postal_code": "01310-100",
            "shipping_method": "express",
            "customer_profile": {"score": Decimal("1.5")},
            "per_turn_spending_usdc": Decimal("0.5"),
        },
        "agent_state": {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
        "session_version": Decimal(3),
    }
    item.update(overrides)
    return item


def outcome_fixture():
    return {
        "text": "done",
        "clarification": None,
        "commits": [
            {
                "store": "libre_store",
                "product_id": "fone-xyz",
                "coupon_code": "PRIMEIRA30",
            }
        ],
        "blocked": [{"blocked": "timeout", "tool": "shipping_quotes"}],
    }


def final_state_fixture():
    return {
        "product_id": "fone-xyz",
        "locked_store": "libre_store",
        "coupon_code": "PRIMEIRA30",
    }


def claim_task(store, task_id="task-1", now=STARTED):
    assert (
        store.claim(task_id, now_iso=now, stale_before_iso=EARLY) == "claimed"
    )


def complete_task(store, task_id="task-1", token=STARTED):
    return store.complete(
        task_id,
        expected_started_at=token,
        outcome=outcome_fixture(),
        agent_state_final=final_state_fixture(),
        spend_total_usdc=0.25,
        finished_at=FINISHED,
    )


# --- 1. create/get round-trip, duplicate, unknown --------------------------


def test_create_get_round_trip_all_fields(parity):
    record = make_record()
    created = parity.store.create(record)
    expected = expected_queued(record)
    assert created == expected
    fetched = parity.store.get("task-1")
    assert fetched == expected
    assert type(created["cap_usdc"]) is float
    assert created["cap_usdc"] == 0.5
    assert type(created["schema_version"]) is int
    assert created["schema_version"] == 1
    assert type(created["session_version"]) is int
    assert created["session_version"] == 3
    assert type(created["settings_snapshot"]["per_turn_spending_usdc"]) is float
    assert created["status"] == "queued"
    for absent in (
        "pk",
        "sk",
        "started_at",
        "finished_at",
        "outcome",
        "agent_state_final",
        "spend_total_usdc",
    ):
        assert absent not in created, absent
    assert not hasattr(parity.store, "record")


def test_duplicate_create_raises_and_original_unchanged(parity):
    created = parity.store.create(make_record())
    duplicate = make_record(message="other text", cap_usdc=9.99, session_version=9)
    with pytest.raises(TaskAlreadyExists):
        parity.store.create(duplicate)
    assert parity.store.get("task-1") == created


def test_unknown_get_is_none(parity):
    assert parity.store.get("no-such-task") is None


# --- 2. Snapshot carriage + isolation --------------------------------------


def test_snapshot_carriage_verbatim(parity):
    record = make_record("task-snap", session_version=7)
    parity.store.create(record)
    fetched = parity.store.get("task-snap")
    assert fetched["message"] == "olá, quero comprar um fone — ação"
    assert fetched["settings_snapshot"] == record["settings_snapshot"]
    assert fetched["invocation_state"] == record["invocation_state"]
    assert fetched["agent_state"] == {
        "product_id": "fone-xyz",
        "locked_store": None,
        "coupon_code": None,
    }
    assert fetched["session_version"] == 7
    assert type(fetched["session_version"]) is int
    profile = fetched["settings_snapshot"]["customer_profile"]
    assert profile["score"] == 1.5
    assert type(profile["score"]) is float
    invoked_profile = fetched["invocation_state"]["customer_profile"]
    assert invoked_profile["score"] == 1.5
    assert type(invoked_profile["score"]) is float


def test_create_snapshot_isolation_both_directions(parity):
    record = make_record("task-iso")
    expected = expected_queued(record)
    created = parity.store.create(record)
    record["message"] = "mutated-input"
    record["settings_snapshot"]["customer_profile"]["score"] = 999.0
    record["invocation_state"]["customer_profile"]["score"] = 999.0
    record["agent_state"]["product_id"] = "mutated-input"
    created["message"] = "mutated-returned"
    created["settings_snapshot"]["per_turn_spending_usdc"] = 999.0
    created["invocation_state"]["customer_profile"]["score"] = 999.0
    created["agent_state"]["product_id"] = "mutated-returned"
    assert parity.store.get("task-iso") == expected


# --- 3. Claim race ----------------------------------------------------------


def test_claim_once_sequential(parity):
    parity.store.create(make_record())
    assert parity.store.claim("task-1", now_iso=STARTED, stale_before_iso=EARLY) == (
        "claimed"
    )
    assert parity.store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY) == (
        "already_running"
    )
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "running"
    assert fetched["started_at"] == STARTED
    assert fetched["updated_at"] == STARTED


def test_dynamo_interleaved_two_claimants_exactly_one_wins():
    table = FakeTaskTable()
    store_a = DynamoTaskStore(table)
    store_b = DynamoTaskStore(table)
    store_a.create(make_record("task-race"))
    barrier = threading.Barrier(2)
    results = []
    errors = []
    results_lock = threading.Lock()

    def claimant(store, now):
        try:
            barrier.wait(timeout=5)
            outcome = store.claim(
                "task-race", now_iso=now, stale_before_iso=EARLY
            )
            with results_lock:
                results.append(outcome)
        except Exception as exc:  # noqa: BLE001  (collected and asserted below)
            with results_lock:
                errors.append(exc)

    threads = [
        threading.Thread(target=claimant, args=(store_a, STARTED)),
        threading.Thread(target=claimant, args=(store_b, SECOND)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert errors == []
    assert sorted(results) == ["already_running", "claimed"]
    fetched = store_a.get("task-race")
    assert fetched["status"] == "running"
    assert fetched["started_at"] in (STARTED, SECOND)


# --- 4. Claim classification -------------------------------------------------


def test_claim_missing(parity):
    assert parity.store.claim("ghost", now_iso=STARTED, stale_before_iso=EARLY) == (
        "missing"
    )


def test_claim_on_completed_is_terminal(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    assert complete_task(parity.store) is True
    assert parity.store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY) == (
        "terminal"
    )


def test_claim_on_failed_is_terminal(parity):
    parity.store.create(make_record())
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry={"blocked": "enqueue_failed"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    assert parity.store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY) == (
        "terminal"
    )


def test_stale_boundary_inclusive(parity):
    parity.store.create(make_record())
    claim_task(parity.store, now=STARTED)
    assert parity.store.claim(
        "task-1", now_iso=SECOND, stale_before_iso=STARTED
    ) == "stale_running"
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "running"
    assert fetched["started_at"] == STARTED


def test_one_second_fresher_is_not_stale(parity):
    parity.store.create(make_record())
    claim_task(parity.store, now=STARTED)
    assert parity.store.claim(
        "task-1", now_iso=SECOND, stale_before_iso=ONE_SECOND_BEFORE_STARTED
    ) == "already_running"


# --- 5. complete --------------------------------------------------------------


def test_complete_correct_token_sets_fields_verbatim(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    outcome = outcome_fixture()
    agent_state_final = final_state_fixture()
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=STARTED,
            outcome=outcome,
            agent_state_final=agent_state_final,
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is True
    )
    outcome["commits"][0]["coupon_code"] = "MUTATED"
    agent_state_final["product_id"] = "mutated"
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "completed"
    assert fetched["outcome"] == outcome_fixture()
    assert fetched["agent_state_final"] == final_state_fixture()
    assert fetched["spend_total_usdc"] == 0.25
    assert type(fetched["spend_total_usdc"]) is float
    assert fetched["finished_at"] == FINISHED
    assert fetched["updated_at"] == FINISHED
    assert fetched["started_at"] == STARTED


def test_complete_wrong_token_false_unchanged(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    before = parity.store.get("task-1")
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=WRONG_TOKEN,
            outcome=outcome_fixture(),
            agent_state_final=final_state_fixture(),
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is False
    )
    assert parity.store.get("task-1") == before


def test_complete_on_queued_false_unchanged(parity):
    created = parity.store.create(make_record())
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=STARTED,
            outcome=outcome_fixture(),
            agent_state_final=final_state_fixture(),
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is False
    )
    assert parity.store.get("task-1") == created


def test_complete_twice_second_false_unchanged(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    assert complete_task(parity.store) is True
    before = parity.store.get("task-1")
    assert complete_task(parity.store) is False
    assert parity.store.get("task-1") == before


def test_complete_missing_false(parity):
    assert (
        parity.store.complete(
            "ghost",
            expected_started_at=STARTED,
            outcome=outcome_fixture(),
            agent_state_final=final_state_fixture(),
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is False
    )


# --- 6. fail ------------------------------------------------------------------


def test_fail_from_queued_writes_failed_outcome_shape(parity):
    parity.store.create(make_record())
    entry = {"blocked": "enqueue_failed", "reason": "queue_down"}
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry=entry,
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "failed"
    assert fetched["outcome"] == {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [entry],
    }
    assert fetched["spend_total_usdc"] == 0.0
    assert type(fetched["spend_total_usdc"]) is float
    assert fetched["finished_at"] == FINISHED
    assert fetched["updated_at"] == FINISHED
    assert "started_at" not in fetched
    assert "agent_state_final" not in fetched


def test_fail_reap_from_running_with_token(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    entry = {"blocked": "execution_failed"}
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry=entry,
            spend_total_usdc=0.125,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
        is True
    )
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "failed"
    assert fetched["outcome"] == {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [entry],
    }
    assert fetched["spend_total_usdc"] == 0.125
    assert fetched["started_at"] == STARTED
    assert fetched["finished_at"] == FINISHED
    assert "agent_state_final" not in fetched


def test_fail_wrong_token_false_unchanged(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    before = parity.store.get("task-1")
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.125,
            finished_at=FINISHED,
            expected_started_at=WRONG_TOKEN,
        )
        is False
    )
    assert parity.store.get("task-1") == before


def test_fail_on_completed_false_unchanged(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    assert complete_task(parity.store) is True
    before = parity.store.get("task-1")
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry={"blocked": "late"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is False
    )
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry={"blocked": "late"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
        is False
    )
    assert parity.store.get("task-1") == before


def test_fail_missing_false(parity):
    assert (
        parity.store.fail(
            "ghost",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is False
    )


# --- 7. No-TRACE proof --------------------------------------------------------


def test_dynamo_no_trace_items_after_lifecycle():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record("task-a"))
    claim_task(store, "task-a")
    assert complete_task(store, "task-a") is True
    store.create(make_record("task-b"))
    claim_task(store, "task-b")
    assert (
        store.fail(
            "task-b",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.1,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
        is True
    )
    store.create(make_record("task-c"))
    assert (
        store.fail(
            "task-c",
            blocked_entry={"blocked": "enqueue_failed"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    assert len(table.items) == 3
    assert {sk for _pk, sk in table.items} == {"TASK"}


def test_memory_no_trace_fields_after_lifecycle():
    store = InMemoryTaskStore()
    store.create(make_record("task-a"))
    claim_task(store, "task-a")
    assert complete_task(store, "task-a") is True
    fetched = store.get("task-a")
    assert not any("trace" in key.lower() for key in fetched)
    assert not hasattr(store, "record")


# --- 8. session_version anchor (claim token is started_at in this layer) -----


def test_session_version_anchor_and_claim_token_rejection(parity):
    # The anchor enforced at this layer is the started_at claim token
    # (Plan 68 D7); the session write-back CAS on session_version is
    # S3 (§5) and is deliberately not coupled to this store here.
    parity.store.create(make_record(session_version=11))
    fetched = parity.store.get("task-1")
    assert fetched["session_version"] == 11
    assert type(fetched["session_version"]) is int
    claim_task(parity.store)
    before = parity.store.get("task-1")
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=WRONG_TOKEN,
            outcome=outcome_fixture(),
            agent_state_final=final_state_fixture(),
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is False
    )
    assert (
        parity.store.fail(
            "task-1",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.25,
            finished_at=FINISHED,
            expected_started_at=WRONG_TOKEN,
        )
        is False
    )
    after = parity.store.get("task-1")
    assert after == before
    assert after["session_version"] == 11


# --- 9. Dynamo-only dialect / schema / error propagation ---------------------


def test_dynamo_create_exact_wire_item_shape():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record("task-wire"))
    assert len(table.put_calls) == 1
    call = table.put_calls[0]
    assert set(call) == {"Item", "ConditionExpression"}
    assert call["ConditionExpression"] == CREATE_CONDITION
    expected_item = {
        "pk": "TASK#task-wire",
        "sk": "TASK",
        "schema_version": Decimal(1),
        "task_id": "task-wire",
        "user_id": "user-a",
        "session_id": "session-1",
        "status": "queued",
        "created_at": "2026-12-14T10:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
        "cap_usdc": Decimal("0.5"),
        "message": "olá, quero comprar um fone — ação",
        "invocation_state": {
            "user_id": "user-a",
            "task_id": "task-wire",
            "user_postal_code": "01310-100",
            "shipping_method": "express",
            "customer_profile": {
                "score": Decimal("1.5"),
                "age": Decimal(30),
                "preferences": {"budget": Decimal("12.25")},
            },
            "usage_limits": {"remaining_credits": Decimal(1000)},
        },
        "settings_snapshot": {
            "postal_code": "01310-100",
            "shipping_method": "express",
            "customer_profile": {"score": Decimal("1.5"), "tier": "gold"},
            "per_turn_spending_usdc": Decimal("0.5"),
        },
        "agent_state": {
            "product_id": "fone-xyz",
            "locked_store": None,
            "coupon_code": None,
        },
        "session_version": Decimal(3),
    }
    assert call["Item"] == expected_item
    assert type(call["Item"]["cap_usdc"]) is Decimal
    assert call["Item"]["cap_usdc"] == Decimal(str(0.5))


def test_dynamo_schema_version_absent_tolerated():
    table = FakeTaskTable()
    item = make_seed_item("task-absent")
    del item["schema_version"]
    del item["session_version"]
    table.seed(item)
    store = DynamoTaskStore(table)
    fetched = store.get("task-absent")
    assert fetched is not None
    assert fetched["schema_version"] == 1
    assert type(fetched["schema_version"]) is int
    assert fetched["session_version"] == 0
    assert type(fetched["session_version"]) is int
    assert fetched["cap_usdc"] == 0.5
    assert type(fetched["cap_usdc"]) is float


def test_dynamo_schema_absent_claim_classification_tolerated():
    table = FakeTaskTable()
    item = make_seed_item(
        "task-absent-run",
        status="running",
        started_at=STARTED,
    )
    del item["schema_version"]
    table.seed(item)
    store = DynamoTaskStore(table)
    assert store.claim("task-absent-run", now_iso=SECOND, stale_before_iso=EARLY) == (
        "already_running"
    )


def test_dynamo_schema_above_one_raises_on_get_and_claim():
    table = FakeTaskTable()
    seeded_queued = make_seed_item("task-v2-queued", schema_version=Decimal(2))
    table.seed(seeded_queued)
    table.seed(
        make_seed_item(
            "task-v2-running",
            schema_version=Decimal(2),
            status="running",
            started_at=STARTED,
            updated_at=STARTED,
        )
    )
    store = DynamoTaskStore(table)
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.get("task-v2-queued")
    # Queued >1 must raise before any transition (parity with memory):
    # the stored item stays byte-unchanged and no update is attempted.
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.claim("task-v2-queued", now_iso=STARTED, stale_before_iso=EARLY)
    stored = table.items[("TASK#task-v2-queued", "TASK")]
    assert stored == seeded_queued
    assert stored["status"] == "queued"
    assert "started_at" not in stored
    assert table.update_calls == []
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.claim("task-v2-running", now_iso=SECOND, stale_before_iso=EARLY)


def test_memory_schema_above_one_raises_on_get_and_claim():
    store = InMemoryTaskStore()
    store.create(make_record())
    store._by_task_id["task-1"]["schema_version"] = 2
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.get("task-1")
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY)


def test_dynamo_claim_queued_reread_retries_once_then_claims():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record())
    table.fail_next_updates(1)
    assert store.claim("task-1", now_iso=STARTED, stale_before_iso=EARLY) == "claimed"
    assert len(table.update_calls) == 2
    assert table.get_calls[-1] == {
        "Key": {"pk": "TASK#task-1", "sk": "TASK"},
        "ConsistentRead": True,
    }
    fetched = store.get("task-1")
    assert fetched["started_at"] == STARTED


def test_dynamo_claim_queued_reread_exhaustion_raises_contention():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    created = store.create(make_record())
    table.fail_next_updates(3)
    with pytest.raises(RuntimeError, match="task claim contention"):
        store.claim("task-1", now_iso=STARTED, stale_before_iso=EARLY)
    assert len(table.update_calls) == 3
    assert store.get("task-1") == created


def test_dynamo_nonconditional_update_errors_propagate():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record("task-claim"))
    table.fail_next_update_with(_validation_error())
    with pytest.raises(ClientError) as claim_info:
        store.claim("task-claim", now_iso=STARTED, stale_before_iso=EARLY)
    assert claim_info.value.response["Error"]["Code"] == "ValidationException"
    assert store.get("task-claim")["status"] == "queued"

    store.create(make_record("task-complete"))
    claim_task(store, "task-complete")
    before = store.get("task-complete")
    table.fail_next_update_with(_validation_error())
    with pytest.raises(ClientError):
        store.complete(
            "task-complete",
            expected_started_at=STARTED,
            outcome=outcome_fixture(),
            agent_state_final=final_state_fixture(),
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
    assert store.get("task-complete") == before

    store.create(make_record("task-fail"))
    claim_task(store, "task-fail")
    before = store.get("task-fail")
    table.fail_next_update_with(_validation_error())
    with pytest.raises(ClientError):
        store.fail(
            "task-fail",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.1,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
    assert store.get("task-fail") == before


def assert_status_alias(call):
    """Reserved-word pin: ``status`` only ever appears behind ``#status``.

    Kills an alias-removal mutant: real DynamoDB rejects a bare
    ``status`` expression attribute name (reserved keyword), while the
    fake table alone cannot validate that.
    """
    assert call["ExpressionAttributeNames"] == STATUS_NAMES
    for key in ("UpdateExpression", "ConditionExpression"):
        assert "#status" in call[key], key
        assert re.search(r"(?<![#\w])status\b", call[key], re.IGNORECASE) is None, key
    assert "SET status" not in call["UpdateExpression"]


def test_dynamo_claim_uses_status_alias():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record())
    claim_task(store)
    assert_status_alias(table.update_calls[-1])
    assert table.update_calls[-1]["UpdateExpression"] == CLAIM_UPDATE
    assert table.update_calls[-1]["ConditionExpression"] == CLAIM_CONDITION


def test_dynamo_complete_uses_status_alias():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record())
    claim_task(store)
    assert complete_task(store) is True
    assert_status_alias(table.update_calls[-1])
    assert table.update_calls[-1]["UpdateExpression"] == COMPLETE_UPDATE
    assert table.update_calls[-1]["ConditionExpression"] == RUNNING_CONDITION


def test_dynamo_fail_from_queued_uses_status_alias():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record())
    assert (
        store.fail(
            "task-1",
            blocked_entry={"blocked": "enqueue_failed"},
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    assert_status_alias(table.update_calls[-1])
    assert table.update_calls[-1]["UpdateExpression"] == FAIL_UPDATE
    assert table.update_calls[-1]["ConditionExpression"] == CLAIM_CONDITION


def test_dynamo_fail_from_running_uses_status_alias():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record())
    claim_task(store)
    assert (
        store.fail(
            "task-1",
            blocked_entry={"blocked": "execution_failed"},
            spend_total_usdc=0.1,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
        is True
    )
    assert_status_alias(table.update_calls[-1])
    assert table.update_calls[-1]["UpdateExpression"] == FAIL_UPDATE
    assert table.update_calls[-1]["ConditionExpression"] == RUNNING_CONDITION


def test_dynamo_create_nonconditional_error_propagates():
    table = FakeTaskTable()
    table.fail_put_with(_validation_error("PutItem"))
    store = DynamoTaskStore(table)
    with pytest.raises(ClientError):
        store.create(make_record())
    assert store.get("task-1") is None


# --- 10. Composition ----------------------------------------------------------


def _capture_factory(monkeypatch):
    calls = []
    sentinel = object()

    def fake_factory(env, dynamo_client, table_name):
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    return calls, sentinel


def test_resolve_task_store_all_branches(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    client_table = object()
    via_client = _resolve_task_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=client_table
    )
    assert isinstance(via_client, DynamoTaskStore)
    assert via_client._table is client_table
    calls, sentinel = _capture_factory(monkeypatch)
    injected = object()
    assert (
        _resolve_task_store(
            injected, ledger=object(), environ={"LEDGER_BACKEND": "bogus"}
        )
        is injected
    )
    assert isinstance(
        _resolve_task_store(
            None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}
        ),
        InMemoryTaskStore,
    )
    for environ in [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}]:
        assert isinstance(
            _resolve_task_store(None, environ=environ), InMemoryTaskStore
        )
    assert calls == []
    table = object()
    shared = _resolve_task_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(shared, DynamoTaskStore)
    assert shared._table is table
    assert calls == []
    environ = {"LEDGER_BACKEND": "dynamo", "DYNAMODB_TASK_LEDGER_TABLE": "custom-ledger"}
    fallback = _resolve_task_store(None, environ=environ)
    assert isinstance(fallback, DynamoTaskStore)
    assert fallback._table is sentinel
    assert calls == [(environ, None, "custom-ledger")]
    with pytest.raises(ValueError) as excinfo:
        _resolve_task_store(None, environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )


def test_resolve_task_store_environ_argument_wins(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    assert isinstance(
        _resolve_task_store(None, environ={"LEDGER_BACKEND": "memory"}),
        InMemoryTaskStore,
    )


def fake_verify(token):
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class StubRunner:
    def run(self, request):
        return TurnOutcome(text="ok")


def test_create_app_dynamo_reuses_shared_table_exactly_once(monkeypatch):
    calls, sentinel = _capture_factory(monkeypatch)
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        turn_runner=StubRunner(),
    )
    assert [call[2] for call in calls] == ["task-ledger"]
    assert isinstance(app.state.task_store, DynamoTaskStore)
    assert app.state.task_store._table is sentinel


def test_create_app_memory_env_builds_inmemory_task_store(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        ledger=InMemoryLedger(),
        turn_runner=StubRunner(),
    )
    assert isinstance(app.state.task_store, InMemoryTaskStore)


def test_create_app_injected_task_store_wins(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    injected = InMemoryTaskStore()
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        ledger=InMemoryLedger(),
        task_store=injected,
        turn_runner=StubRunner(),
    )
    assert app.state.task_store is injected


def test_chat_turn_still_200_with_unused_task_store(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        ledger=InMemoryLedger(),
        turn_runner=StubRunner(),
    )
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    assert isinstance(app.state.task_store, InMemoryTaskStore)


# --- 11. Import isolation ------------------------------------------------------


def test_tasks_import_constructs_no_boto3_resource():
    code = (
        "import sys, buyer_api.tasks;"
        "assert 'boto3' not in sys.modules, 'boto3 leaked';"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'shared_python.dynamo_ledger' not in sys.modules, 'ledger leaked';"
        "assert hasattr(buyer_api.tasks, 'DynamoTaskStore')"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
