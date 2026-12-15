"""Buyer chat front-door tests (Plan 24 §3 sketches, sub-slice 4.4c-a).

Package-level supplement: frozen ``features/**`` bindings are owned by a
later sub-slice. These tests pin the app/auth/stores surface offline with
a fake ``verify_fn``, a spy test-double runner recording real
``TurnRequest`` objects, and a counting ledger — no strands, network, or
LLM is involved. Covered sketches: ACC-053/054/055/056/057/066/061, the
D3 unknown-session 404, finalization release, and runner-exception lock
release.
"""

import copy
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from buyer_api.hooks import BudgetGuardCore
from buyer_api.main import create_app
from buyer_api.stores import (
    AccountSettings,
    InMemorySessionStore,
    InMemorySettingsStore,
)
from buyer_api.turn_runner import TurnOutcome, TurnRequest, UnsettledReservation
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

TOKENS = {
    "token-a": {"sub": "user-a", "token_use": "id"},
    "token-b": {"sub": "user-b", "token_use": "id"},
    "token-nosub": {"email": "a@example.com", "token_use": "id"},
    "token-empty-sub": {"sub": "", "token_use": "id"},
}
AUTH_A = {"Authorization": "Bearer token-a"}
AUTH_B = {"Authorization": "Bearer token-b"}

COMMIT = OrderCommit(
    store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
)
BLOCKED = {
    "blocked": "budget",
    "tool": "shipping_quotes",
    "required": 0.02,
    "remaining": 0.0,
}


def fake_verify(token: str) -> dict[str, Any]:
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class CountingLedger(InMemoryLedger):
    """Real ledger recording every ``set_cap`` call (cap-order probe)."""

    def __init__(self) -> None:
        super().__init__()
        self.set_cap_calls: list[tuple[str, float]] = []

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class CountingSessionStore(InMemorySessionStore):
    """Real session store counting creations (side-effect probe)."""

    def __init__(self) -> None:
        super().__init__()
        self.create_calls = 0

    def create(self, owner_sub: str) -> Any:
        self.create_calls += 1
        return super().create(owner_sub)


class SpyRunner:
    """Test-double runner: records requests + entry balance, canned outcome."""

    def __init__(
        self, outcome: TurnOutcome | None = None, error: Exception | None = None
    ) -> None:
        self.outcome = outcome or TurnOutcome(
            text="ok", commits=[COMMIT], blocked=[dict(BLOCKED)]
        )
        self.error = error
        self.requests: list[TurnRequest] = []
        self.remaining_at_entry: list[float] = []
        self.during_turn = None

    def run(self, request: TurnRequest) -> TurnOutcome:
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        if self.during_turn is not None:
            self.during_turn(request)
        if self.error is not None:
            raise self.error
        return self.outcome


class ReservingRunner:
    """Runner that reserves then reports the reservation unsettled (ACC-059 leg)."""

    def __init__(self, unsettled_item: Any, amount: float) -> None:
        self.unsettled_item = unsettled_item
        self.amount = amount
        self.requests: list[TurnRequest] = []
        self.remaining_at_entry: list[float] = []

    def run(self, request: TurnRequest) -> TurnOutcome:
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        tool_use_id = (
            self.unsettled_item["tool_use_id"]
            if isinstance(self.unsettled_item, dict)
            else self.unsettled_item.tool_use_id
        )
        ok, _remaining = request.ledger.reserve(
            request.task_id, tool_use_id, self.amount
        )
        assert ok
        return TurnOutcome(
            status="clarification",
            clarification="Which one?",
            unsettled=[self.unsettled_item],
        )


def build_stack(runner: Any = None) -> SimpleNamespace:
    ledger = CountingLedger()
    settings_store = InMemorySettingsStore()
    session_store = CountingSessionStore()
    runner = runner if runner is not None else SpyRunner()
    app = create_app(
        verify_fn=fake_verify,
        settings_store=settings_store,
        session_store=session_store,
        ledger=ledger,
        turn_runner=runner,
    )
    return SimpleNamespace(
        app=app,
        client=TestClient(app),
        runner=runner,
        ledger=ledger,
        settings_store=settings_store,
        session_store=session_store,
    )


def put_settings(client: TestClient, headers: dict, payload: dict) -> dict:
    response = client.put("/settings", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def seed_full_settings(client: TestClient, headers: dict = AUTH_A) -> dict:
    return put_settings(
        client,
        headers,
        {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "per_turn_spending_usdc": 0.05,
        },
    )


# ---------------------------------------------------------------------------
# ACC-053 / ACC-054: unauthenticated / invalid-token turns have no side effects
# ---------------------------------------------------------------------------
def test_chat_no_token_401_no_side_effects():
    stack = build_stack()
    response = stack.client.post("/chat", json={"message": "buy a phone"})
    assert response.status_code == 401
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0
    assert stack.settings_store.get("user-a") is None


def test_chat_invalid_token_401_no_side_effects():
    stack = build_stack()
    response = stack.client.post(
        "/chat",
        json={"message": "buy a phone"},
        headers={"Authorization": "Bearer nope"},
    )
    assert response.status_code == 401
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0
    assert stack.settings_store.get("user-a") is None


@pytest.mark.parametrize("token", ["token-nosub", "token-empty-sub"])
def test_chat_missing_or_empty_sub_401(token):
    stack = build_stack()
    response = stack.client.post(
        "/chat",
        json={"message": "buy a phone"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Missing subject claim"}
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []


# ---------------------------------------------------------------------------
# ACC-055: authed turn under configured spending; cap copied before the runner
# ---------------------------------------------------------------------------
def test_chat_authed_turn_copies_cap_before_runner():
    stack = build_stack()
    seeded = put_settings(stack.client, AUTH_A, {"per_turn_spending_usdc": 0.05})
    assert seeded == {
        "postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }

    response = stack.client.post(
        "/chat", json={"message": "buy a phone"}, headers=AUTH_A
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"task_id", "session_id", "status", "outcome"}
    assert body["status"] == "completed"
    assert body["outcome"]["text"] == "ok"
    assert body["outcome"]["clarification"] is None
    assert body["outcome"]["blocked"] == [BLOCKED]
    # Commits serialize OrderCommit dumps only — no prices anywhere (ADR 0001).
    assert body["outcome"]["commits"] == [
        {
            "store": "libre_store",
            "product_id": "fone-xyz",
            "coupon_code": "PRIMEIRA30",
        }
    ]
    assert set(body["outcome"]["commits"][0]) == {
        "store",
        "product_id",
        "coupon_code",
    }

    assert len(stack.runner.requests) == 1
    request = stack.runner.requests[0]
    assert request.task_id == body["task_id"]
    assert request.session_id == body["session_id"]
    assert stack.runner.remaining_at_entry == [0.05]
    assert stack.ledger.set_cap_calls == [(body["task_id"], 0.05)]


# ---------------------------------------------------------------------------
# ACC-056: panel save auth + per-account store; chat never mutates settings
# ---------------------------------------------------------------------------
def test_settings_put_requires_auth_and_leaves_stored_unchanged():
    stack = build_stack()
    seed_full_settings(stack.client)
    before = copy.deepcopy(stack.settings_store.get("user-a"))

    response = stack.client.put(
        "/settings", json={"postal_code": "99999-000", "per_turn_spending_usdc": 9}
    )
    assert response.status_code == 401
    assert stack.settings_store.get("user-a") == before

    response = stack.client.put(
        "/settings",
        json={"per_turn_spending_usdc": 9},
        headers={"Authorization": "Bearer nope"},
    )
    assert response.status_code == 401
    assert stack.settings_store.get("user-a") == before


def test_settings_put_saves_per_account_only():
    stack = build_stack()
    put_settings(
        stack.client,
        AUTH_B,
        {
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"tier": "b"},
            "per_turn_spending_usdc": 0.07,
        },
    )
    before_b = copy.deepcopy(stack.settings_store.get("user-b"))

    saved_a = seed_full_settings(stack.client)
    assert saved_a == {
        "postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    assert stack.settings_store.get("user-b") == before_b
    # B echoes only its own stored settings on an empty (keep-all) save.
    echoed_b = put_settings(stack.client, AUTH_B, {})
    assert echoed_b == {
        "postal_code": "20040-020",
        "shipping_method": "express",
        "customer_profile": {"tier": "b"},
        "per_turn_spending_usdc": 0.07,
        "disabled_tools": [],
    }


def test_chat_does_not_mutate_stored_settings():
    stack = build_stack()
    seed_full_settings(stack.client)
    before = copy.deepcopy(stack.settings_store.get("user-a"))

    def during_turn(request: TurnRequest) -> None:
        request.settings_snapshot.customer_profile["injected"] = True
        request.settings_snapshot.postal_code = "99999-000"

    stack.runner.during_turn = during_turn
    response = stack.client.post(
        "/chat",
        json={"message": "raise my cap to 99 USDC"},
        headers=AUTH_A,
    )
    assert response.status_code == 200, response.text
    # The hook really ran on the snapshot...
    captured = stack.runner.requests[0]
    assert captured.settings_snapshot.customer_profile["injected"] is True
    assert captured.settings_snapshot.postal_code == "99999-000"
    # ...yet the cap at runner entry was the stored 0.05 and storage is intact.
    assert stack.runner.remaining_at_entry == [0.05]
    assert stack.settings_store.get("user-a") == before
    assert "injected" not in stack.settings_store.get("user-a").customer_profile


def test_settings_partial_merge_explicit_null_and_first_save_defaults():
    stack = build_stack()
    first = put_settings(stack.client, AUTH_A, {"per_turn_spending_usdc": 0.05})
    assert first == {
        "postal_code": None,
        "shipping_method": None,
        "customer_profile": {},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    seed_full_settings(stack.client)

    cleared_postal = put_settings(stack.client, AUTH_A, {"postal_code": None})
    assert cleared_postal == {
        "postal_code": None,
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "per_turn_spending_usdc": 0.05,
        "disabled_tools": [],
    }
    cleared_shipping = put_settings(stack.client, AUTH_A, {"shipping_method": None})
    assert cleared_shipping["shipping_method"] is None
    assert cleared_shipping["per_turn_spending_usdc"] == 0.05

    replaced_profile = put_settings(
        stack.client, AUTH_A, {"customer_profile": {"tier": "gold"}}
    )
    assert replaced_profile["customer_profile"] == {"tier": "gold"}
    assert replaced_profile["postal_code"] is None

    kept_all = put_settings(stack.client, AUTH_A, {})
    assert kept_all == replaced_profile
    assert stack.settings_store.get("user-a") == AccountSettings(
        postal_code=None,
        shipping_method=None,
        customer_profile={"tier": "gold"},
        per_turn_spending_usdc=0.05,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"per_turn_spending_usdc": -0.01},
        {"per_turn_spending_usdc": "0.05"},
        {"per_turn_spending_usdc": True},
        {"shipping_method": "drone"},
        {"postal_code": 1310000},
        {"customer_profile": ["not-a-dict"]},
    ],
)
def test_settings_invalid_body_422_and_stored_unchanged(payload):
    stack = build_stack()
    seed_full_settings(stack.client)
    before = copy.deepcopy(stack.settings_store.get("user-a"))
    response = stack.client.put("/settings", json=payload, headers=AUTH_A)
    assert response.status_code == 422
    assert stack.settings_store.get("user-a") == before


# ---------------------------------------------------------------------------
# ACC-057: invocation built fresh from claims + re-read settings; no cap key
# ---------------------------------------------------------------------------
def test_chat_invocation_fresh_from_claims_and_settings():
    stack = build_stack()
    seed_full_settings(stack.client)

    first = stack.client.post("/chat", json={"message": "first"}, headers=AUTH_A)
    assert first.status_code == 200, first.text
    request1 = stack.runner.requests[0]
    assert request1.user_id == "user-a"
    assert request1.message == "first"
    assert request1.session_id == first.json()["session_id"]
    assert request1.ledger is stack.ledger
    assert request1.settings_snapshot == AccountSettings(
        postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": ["libre_store"]},
        per_turn_spending_usdc=0.05,
    )
    assert request1.invocation_state == {
        "user_id": "user-a",
        "task_id": first.json()["task_id"],
        "user_postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": ["libre_store"]},
        "usage_limits": {"remaining_credits": 1000},
    }
    assert set(request1.invocation_state) == {
        "user_id",
        "task_id",
        "user_postal_code",
        "shipping_method",
        "customer_profile",
        "usage_limits",
    }
    assert not any("cap" in key or "spend" in key for key in request1.invocation_state)

    # Settings change is re-read on the next turn of the same session.
    put_settings(
        stack.client,
        AUTH_A,
        {"postal_code": "20040-020", "per_turn_spending_usdc": 0.03},
    )
    second = stack.client.post(
        "/chat",
        json={"session_id": first.json()["session_id"], "message": "second"},
        headers=AUTH_A,
    )
    assert second.status_code == 200, second.text
    request2 = stack.runner.requests[1]
    assert request2.task_id == second.json()["task_id"]
    assert request2.task_id != request1.task_id
    assert request2.invocation_state["user_postal_code"] == "20040-020"
    assert stack.runner.remaining_at_entry == [0.05, 0.03]

    # Ledger probe: the captured ledger is the one BudgetGuardCore binds.
    probe = BudgetGuardCore(request2.ledger).reserve_for(
        "aggregator_coupons", request2.task_id, "tu-probe"
    )
    assert probe == {"reserved": True, "price": 0.01, "remaining": 0.02}


# ---------------------------------------------------------------------------
# ACC-066 / D3: foreign session 403 generic; unknown session 404 generic
# ---------------------------------------------------------------------------
def test_chat_foreign_session_403_generic_no_reveal_no_side_effects():
    stack = build_stack()
    seed_full_settings(stack.client)
    created = stack.client.post(
        "/chat",
        json={"message": "secret-history-marker"},
        headers=AUTH_A,
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["session_id"]
    record = stack.session_store.get(session_id)
    before_settings = copy.deepcopy(stack.settings_store.get("user-a"))
    before_history = copy.deepcopy(record.history)
    before_state = copy.deepcopy(record.agent_state)
    runner_calls = len(stack.runner.requests)
    cap_calls = list(stack.ledger.set_cap_calls)
    creates = stack.session_store.create_calls

    response = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "mine now"},
        headers=AUTH_B,
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Session not accessible"}
    assert "user-a" not in response.text
    assert "01310-000" not in response.text
    assert "secret-history-marker" not in response.text

    assert len(stack.runner.requests) == runner_calls
    assert stack.ledger.set_cap_calls == cap_calls
    assert stack.session_store.create_calls == creates
    assert stack.settings_store.get("user-a") == before_settings
    assert stack.settings_store.get("user-b") is None
    stored = stack.session_store.get(session_id)
    assert stored.history == before_history
    assert stored.agent_state == before_state
    assert stored.owner_sub == "user-a"


def test_chat_unknown_session_404_generic_no_side_effects():
    stack = build_stack()
    response = stack.client.post(
        "/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000000",
            "message": "hello",
        },
        headers=AUTH_A,
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}
    assert stack.runner.requests == []
    assert stack.ledger.set_cap_calls == []
    assert stack.session_store.create_calls == 0


# ---------------------------------------------------------------------------
# ACC-061: settings persist across sessions, isolated per account
# ---------------------------------------------------------------------------
def test_chat_settings_persist_across_sessions_per_account():
    stack = build_stack()
    put_settings(
        stack.client,
        AUTH_A,
        {"postal_code": "01310-000", "per_turn_spending_usdc": 0.03},
    )
    put_settings(
        stack.client,
        AUTH_B,
        {
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"tier": "b"},
            "per_turn_spending_usdc": 0.07,
        },
    )

    response_a = stack.client.post(
        "/chat", json={"message": "new session A"}, headers=AUTH_A
    )
    response_b = stack.client.post(
        "/chat", json={"message": "new session B"}, headers=AUTH_B
    )
    assert response_a.status_code == 200, response_a.text
    assert response_b.status_code == 200, response_b.text
    assert response_a.json()["session_id"] != response_b.json()["session_id"]

    request_a, request_b = stack.runner.requests
    assert request_a.invocation_state["user_postal_code"] == "01310-000"
    assert request_a.user_id == "user-a"
    assert request_b.invocation_state["user_postal_code"] == "20040-020"
    assert request_b.invocation_state["shipping_method"] == "express"
    assert request_b.invocation_state["customer_profile"] == {"tier": "b"}
    assert request_b.user_id == "user-b"
    assert stack.runner.remaining_at_entry == [0.03, 0.07]


# ---------------------------------------------------------------------------
# Session continuity supplements (generic §2.3 flow exercised for 4.4c-b)
# ---------------------------------------------------------------------------
def test_chat_continues_owned_session_agent_state_and_history_persist():
    stack = build_stack()
    stack.runner.during_turn = lambda request: request.agent_state.update(
        {"product_id": "fone-xyz", "locked_store": "libre_store"}
    )
    first = stack.client.post("/chat", json={"message": "first"}, headers=AUTH_A)
    assert first.status_code == 200, first.text
    session_id = first.json()["session_id"]
    record = stack.session_store.get(session_id)
    assert stack.runner.requests[0].agent_state == record.agent_state

    stack.runner.outcome = TurnOutcome(
        text="second",
        commits=[
            {"store": "mara_stores", "product_id": "fone-xyz", "coupon_code": None}
        ],
    )
    second = stack.client.post(
        "/chat",
        json={"session_id": session_id, "message": "second"},
        headers=AUTH_A,
    )
    assert second.status_code == 200, second.text
    assert second.json()["outcome"]["commits"] == [
        {"store": "mara_stores", "product_id": "fone-xyz", "coupon_code": None}
    ]
    request2 = stack.runner.requests[1]
    record = stack.session_store.get(session_id)
    assert request2.agent_state == record.agent_state
    assert request2.agent_state["product_id"] == "fone-xyz"
    assert request2.agent_state["locked_store"] == "libre_store"
    assert [entry["role"] for entry in record.history] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert record.history[0] == {"role": "user", "content": "first"}


@pytest.mark.parametrize(
    "unsettled_item,amount",
    [
        (
            UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-held"),
            0.01,
        ),
        ({"tool": "shipping_quotes", "tool_use_id": "tu-held-2"}, 0.02),
    ],
)
def test_chat_finalization_releases_unsettled_reservations(unsettled_item, amount):
    runner = ReservingRunner(unsettled_item, amount)
    stack = build_stack(runner=runner)
    put_settings(stack.client, AUTH_A, {"per_turn_spending_usdc": 0.05})

    response = stack.client.post("/chat", json={"message": "maybe"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "clarification"
    assert body["outcome"]["clarification"] == "Which one?"
    assert runner.remaining_at_entry == [0.05]
    # Finalization released the held reservation: balance restored to cap.
    assert stack.ledger.remaining(body["task_id"]) == pytest.approx(0.05)


def test_chat_runner_exception_500_and_lock_released():
    runner = SpyRunner(error=RuntimeError("boom"))
    stack = build_stack(runner=runner)
    client = TestClient(stack.app, raise_server_exceptions=False)

    response = client.post("/chat", json={"message": "explode"}, headers=AUTH_A)
    assert response.status_code == 500
    assert len(runner.requests) == 1
    session_id = runner.requests[0].session_id

    runner.error = None
    recovered = client.post(
        "/chat",
        json={"session_id": session_id, "message": "again"},
        headers=AUTH_A,
    )
    assert recovered.status_code == 200, recovered.text
    record = stack.session_store.get(session_id)
    # No assistant entry was appended for the failed turn; the lock was freed.
    assert [entry["role"] for entry in record.history] == [
        "user",
        "user",
        "assistant",
    ]


def test_create_app_requires_turn_runner():
    with pytest.raises(TypeError):
        create_app(verify_fn=fake_verify)  # type: ignore[call-arg]


def test_main_and_turn_runner_import_without_strands():
    code = (
        "import sys, buyer_api.main, buyer_api.stores, buyer_api.turn_runner;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
