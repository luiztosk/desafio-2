"""Root mirror mutation-hardening tests for Plan 68 S0b TaskStore.

The mutmut runner collects root ``tests/`` only, so this file mirrors
the killing predicates of ``apps/buyer-api/tests/test_task_store.py``
over the same public seams, with its own pinned-dialect fake table:
create/get number types, duplicate rejection, claim race (exactly
one winner), the inclusive stale boundary, complete wrong-token
rejection, schema>1 get/claim gate, fail shapes from queued/running,
verbatim pt-BR snapshot
carriage, and the composition resolver branches.
"""

import copy
import re
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from buyer_api.main import _resolve_task_store, create_app
from buyer_api.stores import InMemorySettingsStore
from buyer_api.tasks import DynamoTaskStore, InMemoryTaskStore, TaskAlreadyExists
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
CLAIM_NOW = "2026-12-14T11:00:00+00:00"


def _conditional(op="UpdateItem"):
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "nope"}},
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
        self._update_errors = []

    def fail_next_updates(self, count):
        for _ in range(count):
            self._update_errors.append(_conditional())

    def seed(self, item):
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        with self.lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConsistentRead") is True
            key = kwargs["Key"]
            assert set(key) == {"pk", "sk"} and key["sk"] == "TASK"
            assert key["pk"].startswith("TASK#")
            item = self.items.get((key["pk"], key["sk"]))
            return {} if item is None else {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        with self.lock:
            self.put_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConditionExpression") == CREATE_CONDITION
            item = kwargs["Item"]
            assert item["sk"] == "TASK"
            key = (item["pk"], item["sk"])
            if key in self.items:
                raise _conditional("PutItem")
            self.items[key] = copy.deepcopy(item)
            return {}

    def update_item(self, **kwargs):
        with self.lock:
            self.update_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("UpdateExpression") in (
                CLAIM_UPDATE,
                COMPLETE_UPDATE,
                FAIL_UPDATE,
            )
            assert kwargs.get("ExpressionAttributeNames") == STATUS_NAMES
            if self._update_errors:
                raise self._update_errors.pop(0)
            values = kwargs["ExpressionAttributeValues"]
            item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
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
            "customer_profile": {"score": 1.5},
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


def claim_task(store, task_id="task-1"):
    assert store.claim(task_id, now_iso=STARTED, stale_before_iso=EARLY) == "claimed"


def test_round_trip_number_types_and_duplicate(parity):
    created = parity.store.create(make_record())
    fetched = parity.store.get("task-1")
    assert fetched == created
    assert fetched["status"] == "queued"
    assert type(fetched["cap_usdc"]) is float and fetched["cap_usdc"] == 0.5
    assert type(fetched["schema_version"]) is int
    assert fetched["schema_version"] == 1
    assert type(fetched["session_version"]) is int
    assert fetched["session_version"] == 3
    assert type(fetched["settings_snapshot"]["per_turn_spending_usdc"]) is float
    for absent_field in ("started_at", "outcome", "spend_total_usdc", "pk", "sk"):
        assert absent_field not in fetched
    with pytest.raises(TaskAlreadyExists) as excinfo:
        parity.store.create(make_record(message="changed", cap_usdc=9.99))
    assert str(excinfo.value) == "task already exists"
    assert parity.store.get("task-1") == created
    assert parity.store.get("ghost") is None


def test_snapshot_pt_br_carriage_and_isolation(parity):
    record = make_record()
    parity.store.create(record)
    record["settings_snapshot"]["customer_profile"]["score"] = 999.0
    record["agent_state"]["product_id"] = "mutated"
    fetched = parity.store.get("task-1")
    returned = parity.store.get("task-1")
    returned["message"] = "mutated"
    assert fetched["message"] == "olá, quero comprar um fone — ação"
    assert parity.store.get("task-1")["message"] == (
        "olá, quero comprar um fone — ação"
    )
    profile = fetched["settings_snapshot"]["customer_profile"]
    assert profile == {"score": 1.5, "tier": "gold"}
    assert type(profile["score"]) is float
    assert fetched["invocation_state"]["customer_profile"] == {"score": 1.5}
    assert fetched["agent_state"]["product_id"] == "fone-xyz"


def test_claim_sequential_exactly_one_winner(parity):
    parity.store.create(make_record())
    assert parity.store.claim("task-1", now_iso=STARTED, stale_before_iso=EARLY) == (
        "claimed"
    )
    assert parity.store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY) == (
        "already_running"
    )
    assert parity.store.claim("ghost", now_iso=STARTED, stale_before_iso=EARLY) == (
        "missing"
    )
    assert parity.store.get("task-1")["started_at"] == STARTED


def test_dynamo_interleaved_claim_exactly_one_winner():
    table = FakeTaskTable()
    store_a = DynamoTaskStore(table)
    store_b = DynamoTaskStore(table)
    store_a.create(make_record("task-race"))
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def claimant(store, now):
        try:
            barrier.wait(timeout=5)
            results.append(
                store.claim("task-race", now_iso=now, stale_before_iso=EARLY)
            )
        except Exception as exc:  # noqa: BLE001  (asserted below)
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
    assert {sk for _pk, sk in table.items} == {"TASK"}


def test_stale_boundary_inclusive_and_one_second_fresher(parity):
    parity.store.create(make_record("task-stale"))
    claim_task(parity.store, "task-stale")
    assert parity.store.claim(
        "task-stale", now_iso=SECOND, stale_before_iso=STARTED
    ) == "stale_running"
    parity.store.create(make_record("task-fresh"))
    claim_task(parity.store, "task-fresh")
    assert parity.store.claim(
        "task-fresh",
        now_iso=SECOND,
        stale_before_iso=ONE_SECOND_BEFORE_STARTED,
    ) == "already_running"
    assert parity.store.get("task-fresh")["started_at"] == STARTED


def test_complete_correct_then_wrong_token_unchanged(parity):
    parity.store.create(make_record())
    claim_task(parity.store)
    before = parity.store.get("task-1")
    outcome = {
        "text": "done",
        "clarification": None,
        "commits": [
            {
                "store": "libre_store",
                "product_id": "fone-xyz",
                "coupon_code": "PRIMEIRA30",
            }
        ],
        "blocked": [],
    }
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=WRONG_TOKEN,
            outcome=outcome,
            agent_state_final=make_record()["agent_state"],
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is False
    )
    assert parity.store.get("task-1") == before
    assert (
        parity.store.complete(
            "task-1",
            expected_started_at=STARTED,
            outcome=outcome,
            agent_state_final=make_record()["agent_state"],
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is True
    )
    fetched = parity.store.get("task-1")
    assert fetched["status"] == "completed"
    assert fetched["outcome"] == outcome
    assert fetched["agent_state_final"] == make_record()["agent_state"]
    assert fetched["spend_total_usdc"] == 0.25
    assert type(fetched["spend_total_usdc"]) is float
    assert fetched["finished_at"] == FINISHED
    assert fetched["updated_at"] == FINISHED
    assert parity.store.claim("task-1", now_iso=SECOND, stale_before_iso=EARLY) == (
        "terminal"
    )


def test_fail_from_queued_and_reap_shapes(parity):
    parity.store.create(make_record("task-q"))
    entry = {"blocked": "enqueue_failed"}
    assert (
        parity.store.fail(
            "task-q",
            blocked_entry=entry,
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    fetched = parity.store.get("task-q")
    assert fetched["outcome"] == {
        "text": None,
        "clarification": None,
        "commits": [],
        "blocked": [entry],
    }
    assert fetched["status"] == "failed"
    assert "started_at" not in fetched
    assert fetched["spend_total_usdc"] == 0.0
    assert type(fetched["spend_total_usdc"]) is float
    assert fetched["finished_at"] == FINISHED
    assert fetched["updated_at"] == FINISHED
    assert parity.store.claim("task-q", now_iso=SECOND, stale_before_iso=EARLY) == (
        "terminal"
    )

    parity.store.create(make_record("task-r"))
    claim_task(parity.store, "task-r")
    before = parity.store.get("task-r")
    assert (
        parity.store.fail(
            "task-r",
            blocked_entry=entry,
            spend_total_usdc=0.1,
            finished_at=FINISHED,
            expected_started_at=WRONG_TOKEN,
        )
        is False
    )
    assert parity.store.get("task-r") == before
    assert (
        parity.store.fail(
            "task-r",
            blocked_entry=entry,
            spend_total_usdc=0.1,
            finished_at=FINISHED,
            expected_started_at=STARTED,
        )
        is True
    )
    reaped = parity.store.get("task-r")
    assert reaped["outcome"]["blocked"] == [entry]
    assert reaped["outcome"]["text"] is None
    assert reaped["started_at"] == STARTED
    assert reaped["spend_total_usdc"] == 0.1
    assert type(reaped["spend_total_usdc"]) is float
    assert reaped["finished_at"] == FINISHED
    assert reaped["updated_at"] == FINISHED


def test_schema_above_one_get_and_claim_raise_unchanged():
    table = FakeTaskTable()
    seeded_queued = make_seed_item("task-v2-q", schema_version=Decimal(2))
    table.seed(seeded_queued)
    table.seed(
        make_seed_item(
            "task-v2-r",
            schema_version=Decimal(2),
            status="running",
            started_at=STARTED,
            updated_at=STARTED,
        )
    )
    store = DynamoTaskStore(table)
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.get("task-v2-q")
    # Queued >1 raises before any transition: item byte-unchanged, no
    # update attempted (a gate-free claim would return "claimed").
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.claim("task-v2-q", now_iso=STARTED, stale_before_iso=EARLY)
    stored = table.items[("TASK#task-v2-q", "TASK")]
    assert stored == seeded_queued
    assert stored["status"] == "queued"
    assert "started_at" not in stored
    assert table.update_calls == []
    with pytest.raises(ValueError, match="unsupported task schema_version"):
        store.claim("task-v2-r", now_iso=SECOND, stale_before_iso=EARLY)


def test_resolve_task_store_branches(monkeypatch):
    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    injected = object()
    assert (
        _resolve_task_store(
            injected, ledger=object(), environ={"LEDGER_BACKEND": "bogus"}
        )
        is injected
    )
    assert isinstance(
        _resolve_task_store(None, ledger=object(), environ={"LEDGER_BACKEND": "dynamo"}),
        InMemoryTaskStore,
    )
    for environ in [{}, {"LEDGER_BACKEND": ""}, {"LEDGER_BACKEND": "memory"}]:
        assert isinstance(
            _resolve_task_store(None, environ=environ), InMemoryTaskStore
        )
    table = object()
    shared = _resolve_task_store(
        None, environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(shared, DynamoTaskStore)
    assert shared._table is table
    with pytest.raises(ValueError) as excinfo:
        _resolve_task_store(None, environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    assert isinstance(
        _resolve_task_store(None, environ={"LEDGER_BACKEND": "memory"}),
        InMemoryTaskStore,
    )


def test_claim_updates_started_and_updated_at(parity):
    parity.store.create(make_record("task-claim-times"))
    assert parity.store.claim(
        "task-claim-times", now_iso=CLAIM_NOW, stale_before_iso=EARLY
    ) == "claimed"
    fetched = parity.store.get("task-claim-times")
    assert fetched["status"] == "running"
    assert fetched["started_at"] == CLAIM_NOW
    assert fetched["updated_at"] == CLAIM_NOW


def test_create_returns_exact_record_and_key_order(parity):
    created = parity.store.create(make_record())
    expected = {
        "task_id": "task-1",
        "user_id": "user-a",
        "session_id": "session-1",
        "status": "queued",
        "created_at": "2026-12-14T10:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
        "cap_usdc": 0.5,
        "message": "olá, quero comprar um fone — ação",
        "invocation_state": {
            "user_id": "user-a",
            "task_id": "task-1",
            "customer_profile": {"score": 1.5},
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
        "schema_version": 1,
        "session_version": 3,
    }
    assert created == expected
    assert parity.store.get("task-1") == expected
    if parity.table is None:
        expected_order = [
            "task_id",
            "user_id",
            "session_id",
            "created_at",
            "updated_at",
            "cap_usdc",
            "message",
            "invocation_state",
            "settings_snapshot",
            "agent_state",
            "status",
            "schema_version",
            "session_version",
        ]
    else:
        expected_order = [
            "task_id",
            "user_id",
            "session_id",
            "status",
            "created_at",
            "updated_at",
            "cap_usdc",
            "message",
            "invocation_state",
            "settings_snapshot",
            "agent_state",
            "schema_version",
            "session_version",
        ]
    assert list(created.keys()) == expected_order


def test_create_forces_schema_version_one(parity):
    created = parity.store.create(make_record("task-force", schema_version=2))
    assert created["schema_version"] == 1
    assert type(created["schema_version"]) is int
    assert "XXschema_versionXX" not in created
    assert "SCHEMA_VERSION" not in created
    assert parity.store.get("task-force")["schema_version"] == 1


def test_dynamo_create_exact_wire_item():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record("task-wire"))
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
            "customer_profile": {"score": Decimal("1.5")},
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
    assert table.put_calls == [
        {"Item": expected_item, "ConditionExpression": CREATE_CONDITION}
    ]


def test_absent_schema_and_session_version_default():
    table = FakeTaskTable()
    item = make_seed_item("task-absent")
    del item["schema_version"]
    del item["session_version"]
    table.seed(item)
    fetched = DynamoTaskStore(table).get("task-absent")
    assert fetched["schema_version"] == 1
    assert type(fetched["schema_version"]) is int
    assert fetched["session_version"] == 0
    assert type(fetched["session_version"]) is int


def test_get_int_stored_money_fields_read_back_float():
    table = FakeTaskTable()
    table.seed(
        make_seed_item(
            "task-int-money",
            cap_usdc=1,
            spend_total_usdc=2,
            status="completed",
            started_at=STARTED,
            finished_at=FINISHED,
        )
    )
    fetched = DynamoTaskStore(table).get("task-int-money")
    assert type(fetched["cap_usdc"]) is float
    assert fetched["cap_usdc"] == 1.0
    assert type(fetched["spend_total_usdc"]) is float
    assert fetched["spend_total_usdc"] == 2.0


def test_schema_gate_exact_message():
    table = FakeTaskTable()
    table.seed(make_seed_item("task-v2-msg", schema_version=Decimal(2)))
    store = DynamoTaskStore(table)
    with pytest.raises(ValueError) as get_info:
        store.get("task-v2-msg")
    assert str(get_info.value) == "unsupported task schema_version"
    with pytest.raises(ValueError) as claim_info:
        store.claim("task-v2-msg", now_iso=STARTED, stale_before_iso=EARLY)
    assert str(claim_info.value) == "unsupported task schema_version"


def test_memory_complete_deep_isolation():
    store = InMemoryTaskStore()
    store.create(make_record("task-complete-iso"))
    claim_task(store, "task-complete-iso")
    outcome = {
        "text": "done",
        "clarification": None,
        "commits": [{"coupon_code": "PRIMEIRA30"}],
        "blocked": [],
    }
    final_state = {"product_id": "fone-xyz", "nested": {"x": 1}}
    assert (
        store.complete(
            "task-complete-iso",
            expected_started_at=STARTED,
            outcome=outcome,
            agent_state_final=final_state,
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is True
    )
    outcome["commits"][0]["coupon_code"] = "MUTATED"
    final_state["nested"]["x"] = 999
    fetched = store.get("task-complete-iso")
    assert fetched["outcome"]["commits"][0]["coupon_code"] == "PRIMEIRA30"
    assert fetched["agent_state_final"] == {
        "product_id": "fone-xyz",
        "nested": {"x": 1},
    }


def test_memory_fail_blocked_entry_deep_isolation():
    store = InMemoryTaskStore()
    store.create(make_record("task-fail-iso"))
    entry = {"blocked": "enqueue_failed", "detail": {"code": 1, "tags": ["a"]}}
    assert (
        store.fail(
            "task-fail-iso",
            blocked_entry=entry,
            spend_total_usdc=0.0,
            finished_at=FINISHED,
        )
        is True
    )
    entry["detail"]["code"] = 999
    entry["detail"]["tags"].append("b")
    fetched = store.get("task-fail-iso")
    assert fetched["outcome"]["blocked"] == [
        {"blocked": "enqueue_failed", "detail": {"code": 1, "tags": ["a"]}}
    ]


def test_dynamo_claim_retries_once_then_claims():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    store.create(make_record("task-retry"))
    table.fail_next_updates(1)
    assert store.claim("task-retry", now_iso=STARTED, stale_before_iso=EARLY) == (
        "claimed"
    )
    assert len(table.update_calls) == 2
    assert store.get("task-retry")["started_at"] == STARTED


def test_dynamo_claim_contention_exhaustion_exact():
    table = FakeTaskTable()
    store = DynamoTaskStore(table)
    created = store.create(make_record("task-contention"))
    table.fail_next_updates(10)
    with pytest.raises(RuntimeError) as excinfo:
        store.claim("task-contention", now_iso=STARTED, stale_before_iso=EARLY)
    assert str(excinfo.value) == "task claim contention"
    assert len(table.update_calls) == 3
    assert store.get("task-contention") == created


def test_claim_running_without_started_at_is_stale():
    table = FakeTaskTable()
    table.seed(make_seed_item("task-no-start", status="running"))
    store = DynamoTaskStore(table)
    assert store.claim("task-no-start", now_iso=SECOND, stale_before_iso=EARLY) == (
        "stale_running"
    )


class _NonDictTable:
    """Table double whose reads return a non-dict response."""

    def __init__(self):
        self.update_calls = []

    def get_item(self, **kwargs):
        return None

    def update_item(self, **kwargs):
        self.update_calls.append(copy.deepcopy(kwargs))
        return {}


def test_dynamo_get_non_dict_response_is_none():
    assert DynamoTaskStore(_NonDictTable()).get("task-1") is None


def test_dynamo_claim_non_dict_preread_falls_through():
    table = _NonDictTable()
    store = DynamoTaskStore(table)
    assert store.claim("task-1", now_iso=STARTED, stale_before_iso=EARLY) == "claimed"
    assert len(table.update_calls) == 1
    assert table.update_calls[0]["UpdateExpression"] == CLAIM_UPDATE
    assert table.update_calls[0]["ConditionExpression"] == CLAIM_CONDITION
    assert table.update_calls[0]["ExpressionAttributeNames"] == STATUS_NAMES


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
    assert (
        store.complete(
            "task-1",
            expected_started_at=STARTED,
            outcome={"text": "done", "clarification": None, "commits": [], "blocked": []},
            agent_state_final=make_record()["agent_state"],
            spend_total_usdc=0.25,
            finished_at=FINISHED,
        )
        is True
    )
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


class _BareErrorTable:
    """Table double whose put raises a ClientError without an Error body."""

    def put_item(self, **kwargs):
        raise ClientError({}, "PutItem")


def test_create_bare_client_error_propagates():
    store = DynamoTaskStore(_BareErrorTable())
    with pytest.raises(ClientError):
        store.create(make_record("task-bare"))


def test_resolve_task_store_dynamo_fallback_factory_args(monkeypatch):
    calls = []
    sentinel_table = object()
    client = object()

    def fake_factory(env, dynamo_client):
        calls.append((env, dynamo_client))
        return sentinel_table

    monkeypatch.setattr("buyer_api.main._task_ledger_table", fake_factory)
    environ = {"LEDGER_BACKEND": "dynamo"}
    resolved = _resolve_task_store(None, environ=environ, dynamo_client=client)
    assert isinstance(resolved, DynamoTaskStore)
    assert resolved._table is sentinel_table
    assert calls == [(environ, client)]


def _fake_verify(token):
    if token != "token-a":
        raise ValueError("invalid token")
    return {"sub": "user-a", "token_use": "id"}


class _StubRunner:
    def run(self, request):
        return TurnOutcome(text="ok")


def test_create_app_injected_task_store_held_on_state(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    injected = InMemoryTaskStore()
    app = create_app(
        verify_fn=_fake_verify,
        settings_store=InMemorySettingsStore(),
        ledger=InMemoryLedger(),
        task_store=injected,
        turn_runner=_StubRunner(),
    )
    assert app.state.task_store is injected


def test_create_app_dynamo_reuses_shared_table_for_task_store(monkeypatch):
    calls = []
    sentinel = object()

    def fake_factory(env, dynamo_client, table_name):
        calls.append((env, dynamo_client, table_name))
        return sentinel

    monkeypatch.setattr("buyer_api.main._dynamo_client_for", fake_factory)
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    app = create_app(
        verify_fn=_fake_verify,
        settings_store=InMemorySettingsStore(),
        turn_runner=_StubRunner(),
    )
    assert [call[2] for call in calls] == ["task-ledger"]
    assert isinstance(app.state.task_store, DynamoTaskStore)
    assert app.state.task_store._table is sentinel
