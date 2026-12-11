"""Ledger composition tests (Plan 32 §7 matrix a-i).

Env-selected ledger construction at the buyer composition root: default
memory, dynamo over an injected fake client, the lazy production factory
path, unknown-backend failure, explicit-injection precedence, import
isolation, and build_agent identity. Offline only: no network, no real
AWS, no credentials; boto3 is imported only to monkeypatch its factory.
"""

import copy
import os
import subprocess
import sys
import threading
from decimal import Decimal
from typing import Any

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from buyer_api.agent import build_agent
from buyer_api.hooks import BudgetGuardCore
from buyer_api.main import _resolve_ledger, create_app
from buyer_api.tools import clear_product_lock, commit_order, get_checkout_context
from buyer_api.turn_runner import TurnOutcome, TurnRequest
from shared_python.dynamo_ledger import DynamoLedger
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.profiles import PROFILES

# FakeDynamoClient copied verbatim from
# tests/test_dynamo_ledger_hardening.py:32-193 (Plan 27 fake: PINNED-expression
# dispatch, genuine ClientErrors, Decimal asserts). No cross-package
# test-module imports (Plan 32 §7).
# Pinned wire literals (Plan 27 spec section 3). The production module must
# send these byte-exactly; the fake dispatches on them and the N1 tests
# assert the full recorded kwargs.
SET_CAP_EXPRESSION = (
    "SET cap_usdc = :cap, spent_usdc = if_not_exists(spent_usdc, :zero), "
    "reserved_usdc = if_not_exists(reserved_usdc, :zero), "
    "reservations = if_not_exists(reservations, :empty)"
)
RESERVE_EXPRESSION = (
    "SET reserved_usdc = reserved_usdc + :amt, reservations.#tid = :amt"
)
RESERVE_CONDITION = (
    "attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid) "
    "AND spent_usdc + reserved_usdc + :amt <= cap_usdc"
)
SETTLE_SUCCESS_EXPRESSION = (
    "SET spent_usdc = spent_usdc + :amt, reserved_usdc = reserved_usdc - :amt "
    "REMOVE reservations.#tid"
)
SETTLE_FAILURE_EXPRESSION = (
    "SET reserved_usdc = reserved_usdc - :amt REMOVE reservations.#tid"
)
SETTLE_CONDITION = "attribute_exists(reservations.#tid) AND reservations.#tid = :amt"


def conditional_failure():
    return ClientError(
        {
            "Error": {
                "Code": "ConditionalCheckFailedException",
                "Message": "fake conditional failure",
            }
        },
        "UpdateItem",
    )


class FakeDynamoClient:
    """Stateful offline fake of the pinned low-level DynamoDB client surface.

    Stores one item per (pk, sk), serializes every operation under a lock
    (modeling DynamoDB per-item atomic updates), deep-copies returns, and
    records every call's kwargs. ``update_item`` asserts Decimal wire
    values, dispatches on the four pinned update expressions, evaluates
    the pinned conditions, and applies effects with no mutation on
    conditional failure. Fault injection: ``fail_next_updates(n)`` queues
    n conditional failures raised without applying; ``fail_next_update_with``
    queues an arbitrary exception. ``on_injected_failure`` (callable taking
    this fake) runs just before an injected error is raised.
    """

    def __init__(self):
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
        del self._items[(f"TASK#{task_id}", "LEDGER")]["reservations"][tool_use_id]

    def _force_remove_item(self, task_id):
        del self._items[(f"TASK#{task_id}", "LEDGER")]

    @staticmethod
    def _store_key(kwargs):
        key = kwargs["Key"]
        return (key["pk"], key["sk"])

    def get_item(self, **kwargs):
        with self._lock:
            self.get_calls.append(copy.deepcopy(kwargs))
            assert kwargs.get("ConsistentRead") is True
            item = self._items.get(self._store_key(kwargs))
            if item is None:
                return {}
            return {"Item": copy.deepcopy(item)}

    def update_item(self, **kwargs):
        with self._lock:
            self.update_calls.append(copy.deepcopy(kwargs))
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
        assert "ConditionExpression" not in kwargs
        values = kwargs["ExpressionAttributeValues"]
        store_key = self._store_key(kwargs)
        item = self._items.get(store_key)
        if item is None:
            item = {
                "pk": store_key[0],
                "sk": store_key[1],
                "spent_usdc": values[":zero"],
                "reserved_usdc": values[":zero"],
                "reservations": dict(values[":empty"]),
            }
            self._items[store_key] = item
        item["cap_usdc"] = values[":cap"]
        item.setdefault("spent_usdc", values[":zero"])
        item.setdefault("reserved_usdc", values[":zero"])
        item.setdefault("reservations", dict(values[":empty"]))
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
            and tool_use_id not in item.get("reservations", {})
            and item["spent_usdc"] + item["reserved_usdc"] + amt <= item["cap_usdc"]
        ):
            raise conditional_failure()
        item["reserved_usdc"] = item["reserved_usdc"] + amt
        item["reservations"][tool_use_id] = amt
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
        item["reserved_usdc"] = item["reserved_usdc"] - amt
        del item["reservations"][tool_use_id]
        return item


TOKENS = {"token-a": {"sub": "user-a"}}
AUTH_A = {"Authorization": "Bearer token-a"}


def fake_verify(token: str) -> dict[str, Any]:
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class CountingLedger(InMemoryLedger):
    """Real ledger recording every ``set_cap`` call."""

    def __init__(self) -> None:
        super().__init__()
        self.set_cap_calls: list[tuple[str, float]] = []

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class CapturingRunner:
    """Scripted runner recording requests and entry remaining balance."""

    def __init__(self, during_turn=None) -> None:
        self.during_turn = during_turn
        self.requests: list[TurnRequest] = []
        self.remaining_at_entry: list[float] = []

    def run(self, request: TurnRequest) -> TurnOutcome:
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        if self.during_turn is not None:
            self.during_turn(request)
        return TurnOutcome(text="ok")


def _chat_client(app: Any, runner: CapturingRunner) -> TestClient:
    client = TestClient(app)
    response = client.put(
        "/settings", json={"per_turn_spending_usdc": 0.03}, headers=AUTH_A
    )
    assert response.status_code == 200, response.text
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    return client


def _stripped_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("LEDGER_", "AWS_", "DYNAMODB_"))
    }


def test_a_default_unset_environ_is_memory_and_set_cap_before_runner(monkeypatch):
    for name in (
        "LEDGER_BACKEND",
        "DYNAMODB_TASK_LEDGER_TABLE",
        "AWS_REGION",
        "DYNAMODB_ENDPOINT_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    runner = CapturingRunner()
    app = create_app(verify_fn=fake_verify, turn_runner=runner)
    _chat_client(app, runner)
    request = runner.requests[0]
    assert isinstance(request.ledger, InMemoryLedger)
    assert not isinstance(request.ledger, DynamoLedger)
    # set_cap ran before the runner: the full cap is visible at entry.
    assert runner.remaining_at_entry == [pytest.approx(0.03)]


def test_a_helper_empty_environ_is_memory():
    ledger = _resolve_ledger(environ={})
    assert isinstance(ledger, InMemoryLedger)


@pytest.mark.parametrize(
    "environ", [{"LEDGER_BACKEND": "memory"}, {"LEDGER_BACKEND": ""}]
)
def test_b_memory_and_empty_backend_are_memory(environ):
    ledger = _resolve_ledger(environ=environ)
    assert isinstance(ledger, InMemoryLedger)
    assert not isinstance(ledger, DynamoLedger)


def test_c_dynamo_end_to_end_via_fake(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    fake = FakeDynamoClient()
    seen: dict[str, Any] = {}

    def during_turn(request: TurnRequest) -> None:
        # The fake must already have recorded the set_cap update.
        seen["updates_at_entry"] = len(fake.update_calls)
        seen["first_expression"] = fake.update_calls[0].get("UpdateExpression")
        core = BudgetGuardCore(request.ledger)
        seen["first"] = core.reserve_for("shipping_quotes", request.task_id, "tu-a")
        seen["second"] = core.reserve_for("shipping_quotes", request.task_id, "tu-b")
        core.settle_for("shipping_quotes", request.task_id, "tu-a", success=True)
        seen["remaining"] = request.ledger.remaining(request.task_id)

    runner = CapturingRunner(during_turn=during_turn)
    app = create_app(verify_fn=fake_verify, turn_runner=runner, dynamo_client=fake)
    _chat_client(app, runner)
    request = runner.requests[0]
    assert isinstance(request.ledger, DynamoLedger)
    assert seen["updates_at_entry"] == 1
    assert seen["first_expression"] == SET_CAP_EXPRESSION
    assert seen["first"] == {
        "reserved": True,
        "price": 0.02,
        "remaining": pytest.approx(0.01),
    }
    assert seen["second"] == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": pytest.approx(0.01),
    }
    assert seen["remaining"] == pytest.approx(0.01)
    assert request.ledger.remaining(request.task_id) == pytest.approx(0.01)


@pytest.mark.parametrize(
    "environ,expected_table",
    [
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "DYNAMODB_TASK_LEDGER_TABLE": "custom-ledger",
            },
            "custom-ledger",
        ),
        ({"LEDGER_BACKEND": "dynamo"}, "task-ledger"),
        (
            {"LEDGER_BACKEND": "dynamo", "DYNAMODB_TASK_LEDGER_TABLE": ""},
            "task-ledger",
        ),
    ],
)
def test_d_table_name_selection(environ, expected_table):
    fake = FakeDynamoClient()
    ledger = _resolve_ledger(environ=environ, dynamo_client=fake)
    assert isinstance(ledger, DynamoLedger)
    ledger.set_cap("task-d", 0.05)
    assert fake.update_calls
    assert {call["TableName"] for call in fake.update_calls} == {expected_table}


def test_e_unknown_backend_exact_message_via_helper():
    with pytest.raises(ValueError) as excinfo:
        _resolve_ledger(environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )


@pytest.mark.parametrize("backend", ["postgres", "Dynamo"])
def test_e_unknown_backend_raises_from_create_app_no_app(monkeypatch, backend):
    monkeypatch.setenv("LEDGER_BACKEND", backend)
    runner = CapturingRunner()
    with pytest.raises(ValueError) as excinfo:
        create_app(verify_fn=fake_verify, turn_runner=runner)
    message = str(excinfo.value)
    assert "unknown LEDGER_BACKEND" in message
    assert repr(backend) in message
    assert "expected 'memory' or 'dynamo'" in message
    if backend == "postgres":
        assert message == (
            "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
        )
    assert runner.requests == []


def test_f_explicit_ledger_wins_over_dynamo_env_and_fake(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    fake = FakeDynamoClient()
    stub = CountingLedger()
    runner = CapturingRunner()
    app = create_app(
        verify_fn=fake_verify,
        turn_runner=runner,
        ledger=stub,
        dynamo_client=fake,
    )
    _chat_client(app, runner)
    assert runner.requests[0].ledger is stub
    assert runner.remaining_at_entry == [pytest.approx(0.03)]
    assert stub.set_cap_calls == [(runner.requests[0].task_id, 0.03)]
    assert fake.get_calls == []
    assert fake.update_calls == []


def test_f_explicit_ledger_wins_even_with_garbage_backend(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "garbage")
    fake = FakeDynamoClient()
    stub = CountingLedger()
    runner = CapturingRunner()
    app = create_app(
        verify_fn=fake_verify,
        turn_runner=runner,
        ledger=stub,
        dynamo_client=fake,
    )
    _chat_client(app, runner)
    assert runner.requests[0].ledger is stub
    assert fake.get_calls == []
    assert fake.update_calls == []


def test_f_memory_env_ignores_injected_client(monkeypatch):
    monkeypatch.setenv("LEDGER_BACKEND", "memory")
    fake = FakeDynamoClient()
    runner = CapturingRunner()
    app = create_app(verify_fn=fake_verify, turn_runner=runner, dynamo_client=fake)
    _chat_client(app, runner)
    ledger = runner.requests[0].ledger
    assert isinstance(ledger, InMemoryLedger)
    assert not isinstance(ledger, DynamoLedger)
    assert fake.get_calls == []
    assert fake.update_calls == []


@pytest.mark.parametrize(
    "environ,expected_kwargs",
    [
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "AWS_REGION": "eu-west-1",
                "DYNAMODB_ENDPOINT_URL": "http://localhost:8000",
            },
            {"region_name": "eu-west-1", "endpoint_url": "http://localhost:8000"},
        ),
        ({"LEDGER_BACKEND": "dynamo"}, {"region_name": None, "endpoint_url": None}),
        (
            {
                "LEDGER_BACKEND": "dynamo",
                "AWS_REGION": "",
                "DYNAMODB_ENDPOINT_URL": "",
            },
            {"region_name": None, "endpoint_url": None},
        ),
    ],
)
def test_g_factory_path_kwargs(monkeypatch, environ, expected_kwargs):
    import boto3

    fake = FakeDynamoClient()
    calls: list[tuple[tuple, dict]] = []

    def recording_factory(*args, **kwargs):
        calls.append((args, kwargs))
        return fake

    monkeypatch.setattr(boto3, "client", recording_factory)
    ledger = _resolve_ledger(environ=environ)
    assert calls == [(("dynamodb",), expected_kwargs)]
    assert isinstance(ledger, DynamoLedger)
    ledger.set_cap("task-g", 0.05)
    assert fake.update_calls


def test_g_factory_via_create_app(monkeypatch):
    import boto3

    fake = FakeDynamoClient()
    calls: list[tuple[tuple, dict]] = []

    def recording_factory(*args, **kwargs):
        calls.append((args, kwargs))
        return fake

    monkeypatch.setattr(boto3, "client", recording_factory)
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    monkeypatch.setenv("AWS_REGION", "sa-east-1")
    monkeypatch.setenv("DYNAMODB_ENDPOINT_URL", "http://127.0.0.1:8000")
    runner = CapturingRunner()
    app = create_app(verify_fn=fake_verify, turn_runner=runner)
    assert calls == [
        (
            ("dynamodb",),
            {
                "region_name": "sa-east-1",
                "endpoint_url": "http://127.0.0.1:8000",
            },
        )
    ]
    _chat_client(app, runner)
    assert isinstance(runner.requests[0].ledger, DynamoLedger)
    assert fake.update_calls


def test_g_factory_raising_propagates_no_fallback(monkeypatch):
    import boto3

    def raising_factory(*args, **kwargs):
        raise RuntimeError("factory boom")

    monkeypatch.setattr(boto3, "client", raising_factory)
    with pytest.raises(RuntimeError, match="factory boom"):
        _resolve_ledger(environ={"LEDGER_BACKEND": "dynamo"})
    monkeypatch.setenv("LEDGER_BACKEND", "dynamo")
    runner = CapturingRunner()
    with pytest.raises(RuntimeError, match="factory boom"):
        create_app(verify_fn=fake_verify, turn_runner=runner)
    assert runner.requests == []


def test_create_app_requires_turn_runner_still_type_error():
    with pytest.raises(TypeError):
        create_app(verify_fn=fake_verify)  # type: ignore[call-arg]


def test_h_main_imports_without_aws_surface():
    code = (
        "import sys, buyer_api.main;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked';"
        "assert 'botocore' not in sys.modules, 'botocore leaked';"
        "assert 'shared_python.dynamo_ledger' not in sys.modules, 'dynamo_ledger leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
        env=_stripped_env(),
    )
    assert completed.returncode == 0, completed.stderr


def test_h_default_create_app_composition_imports_no_aws_surface():
    code = (
        "import sys\n"
        "from buyer_api.main import create_app\n"
        "from buyer_api.turn_runner import TurnOutcome\n"
        "class Runner:\n"
        "    def run(self, request):\n"
        "        return TurnOutcome(text='ok')\n"
        "app = create_app(verify_fn=lambda t: {'sub': 'u'}, turn_runner=Runner())\n"
        "assert app is not None\n"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'\n"
        "assert 'botocore' not in sys.modules, 'botocore leaked'\n"
        "assert 'shared_python.dynamo_ledger' not in sys.modules, 'dynamo_ledger leaked'\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
        env=_stripped_env(),
    )
    assert completed.returncode == 0, completed.stderr


def test_i_build_agent_identity_with_dynamo_ledger(monkeypatch):
    import strands

    constructed: list[dict] = []

    class _CapturingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)
            self.kwargs = kwargs

    def fake_paid_tool():
        return {}

    fake = FakeDynamoClient()
    ledger = _resolve_ledger(environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=fake)
    assert isinstance(ledger, DynamoLedger)
    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    monkeypatch.setitem(PROFILES, "ledger_comp_profile", ["fake_paid_tool"])
    build_agent(ledger, profile="ledger_comp_profile", paid_tools=[fake_paid_tool])
    assert len(constructed) == 1
    kwargs = constructed[0]
    assert kwargs["hooks"][0].ledger is ledger
    assert kwargs["tools"] == [
        get_checkout_context,
        commit_order,
        clear_product_lock,
        fake_paid_tool,
    ]
    assert all(not isinstance(tool, str) for tool in kwargs["tools"])
