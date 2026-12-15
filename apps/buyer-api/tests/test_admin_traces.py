"""Admin trace endpoint + chat trace recording tests (Plan 59 §D-B/§D-C/§D-E).

Fake ``verify_fn`` token map (test_admin_invites.py pattern) plus fake
trace stores / fake Dynamo table. No AWS, network, or LLM is contacted.
Covers the absent-settings 0.05 default (§D-A), endpoint shape/order/
filter/limit and denials with store-not-read, chat integration of the
trace record, and the in-memory/Dynamo store units.
"""

import hashlib
import logging
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from buyer_api.hooks import BudgetGuardCore
from buyer_api.main import create_app
from buyer_api.stores import AccountSettings, InMemorySettingsStore
from buyer_api.traces import (
    MAX_SCAN_ITEMS,
    DynamoTraceStore,
    InMemoryTraceStore,
)
from buyer_api.turn_runner import TurnOutcome
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

TOKENS = {
    "admin-token": {
        "sub": "admin-sub",
        "token_use": "id",
        "cognito:groups": ["Admins"],
    },
    "user-token": {"sub": "user-sub", "token_use": "id"},
    "user-a-token": {"sub": "user-a", "token_use": "id"},
    "token-nosub": {"email": "a@example.com", "token_use": "id"},
    "token-empty-sub": {"sub": "", "token_use": "id"},
    "access-token": {
        "sub": "admin-sub",
        "token_use": "access",
        "cognito:groups": ["Admins"],
    },
}
ADMIN_AUTH = {"Authorization": "Bearer admin-token"}
USER_AUTH = {"Authorization": "Bearer user-token"}
AUTH_A = {"Authorization": "Bearer user-a-token"}

COMMIT = OrderCommit(
    store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
)
COMMIT_PAYLOAD = {
    "store": "libre_store",
    "product_id": "fone-xyz",
    "coupon_code": "PRIMEIRA30",
}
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


def make_trace(
    task_id: str,
    user_id: str = "user-a",
    created_at: str = "2026-12-13T10:00:00+00:00",
    status: str = "completed",
    cap_usdc: float = 0.05,
    spend_total_usdc: float = 0.0,
    commits: list | None = None,
    blocked: list | None = None,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "user_id": user_id,
        "created_at": created_at,
        "status": status,
        "cap_usdc": cap_usdc,
        "spend_total_usdc": spend_total_usdc,
        "commits": [dict(COMMIT_PAYLOAD)] if commits is None else commits,
        "blocked": [dict(BLOCKED)] if blocked is None else blocked,
    }


class CountingTraceStore(InMemoryTraceStore):
    """Real in-memory store counting reads and recording writes."""

    def __init__(self) -> None:
        super().__init__()
        self.list_calls = 0
        self.record_calls = 0
        self.recorded: list[dict[str, Any]] = []

    def record(self, trace: dict) -> None:
        self.record_calls += 1
        self.recorded.append(trace)
        super().record(trace)

    def list_traces(self, *, user_id: str | None, limit: int, session_id: str | None = None) -> list[dict]:
        self.list_calls += 1
        return super().list_traces(user_id=user_id, limit=limit, session_id=session_id)


class ExplodingListStore:
    def __init__(self) -> None:
        self.list_calls = 0

    def record(self, trace: dict) -> None:
        pass

    def list_traces(self, *, user_id: str | None, limit: int, session_id: str | None = None) -> list[dict]:
        self.list_calls += 1
        raise RuntimeError("trace-store-boom-secret")


class ExplodingRecordStore:
    def __init__(self) -> None:
        self.record_calls = 0

    def record(self, trace: dict) -> None:
        self.record_calls += 1
        raise RuntimeError("record-boom-secret")

    def list_traces(self, *, user_id: str | None, limit: int, session_id: str | None = None) -> list[dict]:
        return []


class SpyRunner:
    """Records requests; optionally settles one paid shipping call."""

    def __init__(
        self,
        outcome: TurnOutcome | None = None,
        error: Exception | None = None,
        settle_shipping: bool = False,
    ) -> None:
        self.outcome = outcome or TurnOutcome(
            text="ok", commits=[COMMIT], blocked=[dict(BLOCKED)]
        )
        self.error = error
        self.settle_shipping = settle_shipping
        self.requests: list = []
        self.remaining_at_entry: list[float] = []

    def run(self, request: Any) -> TurnOutcome:
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        if self.settle_shipping:
            core = BudgetGuardCore(request.ledger)
            reserved = core.reserve_for(
                "shipping_quotes", request.task_id, "tu-ship"
            )
            assert reserved.get("reserved") is True
            core.settle_for(
                "shipping_quotes", request.task_id, "tu-ship", success=True
            )
        if self.error is not None:
            raise self.error
        return self.outcome


class CountingLedger(InMemoryLedger):
    def __init__(self) -> None:
        super().__init__()
        self.set_cap_calls: list[tuple[str, float]] = []

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


def build_client(
    trace_store: Any = None,
    runner: SpyRunner | None = None,
    settings_store: Any = None,
    ledger: Any = None,
):
    runner = runner if runner is not None else SpyRunner()
    trace_store = CountingTraceStore() if trace_store is None else trace_store
    ledger = CountingLedger() if ledger is None else ledger
    settings_store = (
        InMemorySettingsStore() if settings_store is None else settings_store
    )
    app = create_app(
        verify_fn=fake_verify,
        settings_store=settings_store,
        ledger=ledger,
        turn_runner=runner,
        trace_store=trace_store,
    )
    return TestClient(app, raise_server_exceptions=False), trace_store, runner, ledger, settings_store


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# §D-A: absent-settings default cap 0.05; stored values win
# ---------------------------------------------------------------------------
def test_account_settings_default_is_float_005():
    settings = AccountSettings()
    assert settings.per_turn_spending_usdc == 0.05
    assert isinstance(settings.per_turn_spending_usdc, float)


def test_chat_absent_settings_set_cap_005_before_runner():
    client, store, runner, ledger, _ = build_client(
        runner=SpyRunner(settle_shipping=False)
    )
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    request = runner.requests[0]
    assert request.settings_snapshot.per_turn_spending_usdc == 0.05
    assert runner.remaining_at_entry == [0.05]
    assert ledger.set_cap_calls == [(body["task_id"], 0.05)]
    assert store.recorded[0]["cap_usdc"] == 0.05


def test_chat_stored_zero_cap_wins_over_default():
    settings_store = InMemorySettingsStore()
    settings_store.save(
        "user-a", AccountSettings(per_turn_spending_usdc=0.0)
    )
    client, store, runner, ledger, _ = build_client(settings_store=settings_store)
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert runner.remaining_at_entry == [0.0]
    assert ledger.set_cap_calls == [(response.json()["task_id"], 0.0)]
    assert store.recorded[0]["cap_usdc"] == 0.0


def test_chat_stored_custom_cap_wins_over_default():
    settings_store = InMemorySettingsStore()
    settings_store.save(
        "user-a", AccountSettings(per_turn_spending_usdc=0.07)
    )
    client, store, runner, ledger, _ = build_client(settings_store=settings_store)
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert runner.remaining_at_entry == [0.07]
    assert ledger.set_cap_calls == [(response.json()["task_id"], 0.07)]
    assert store.recorded[0]["cap_usdc"] == 0.07


# ---------------------------------------------------------------------------
# §D-C: endpoint 200 shape, order, filter, limit
# ---------------------------------------------------------------------------
def test_admin_traces_200_shape_newest_first_and_echoes():
    store = CountingTraceStore()
    store.record(make_trace("task-old", created_at="2026-12-13T09:00:00+00:00"))
    store.record(make_trace("task-new", created_at="2026-12-13T11:00:00+00:00"))
    store.record(make_trace("task-mid", created_at="2026-12-13T10:00:00+00:00"))
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get("/admin/traces", headers=ADMIN_AUTH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 3
    assert body["limit"] == 20
    assert body["user_id"] is None
    assert [t["task_id"] for t in body["traces"]] == [
        "task-new",
        "task-mid",
        "task-old",
    ]
    assert body["traces"][0] == {
        "task_id": "task-new",
        "user_id": "user-a",
        "created_at": "2026-12-13T11:00:00+00:00",
        "status": "completed",
        "cap_usdc": 0.05,
        "spend_total_usdc": 0.0,
        "commits": [COMMIT_PAYLOAD],
        "blocked": [BLOCKED],
    }
    assert set(body["traces"][0]) == {
        "task_id",
        "user_id",
        "created_at",
        "status",
        "cap_usdc",
        "spend_total_usdc",
        "commits",
        "blocked",
    }
    assert store.list_calls == 1


def test_admin_traces_user_id_filter_exact_match():
    store = CountingTraceStore()
    store.record(make_trace("task-a", user_id="user-a"))
    store.record(make_trace("task-b", user_id="user-b"))
    store.record(make_trace("task-a2", user_id="user-a"))
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get(
        "/admin/traces", params={"user_id": "user-a"}, headers=ADMIN_AUTH
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["count"] == 2
    assert {t["task_id"] for t in body["traces"]} == {"task-a", "task-a2"}
    assert all(t["user_id"] == "user-a" for t in body["traces"])


def test_admin_traces_limit_truncates_and_default_20():
    store = CountingTraceStore()
    for index in range(25):
        store.record(
            make_trace(
                f"task-{index:02d}",
                created_at=f"2026-12-13T10:{index:02d}:00+00:00",
            )
        )
    client, _, _, _, _ = build_client(trace_store=store)
    default = client.get("/admin/traces", headers=ADMIN_AUTH)
    assert default.status_code == 200, default.text
    assert default.json()["count"] == 20
    assert default.json()["limit"] == 20
    limited = client.get(
        "/admin/traces", params={"limit": 2}, headers=ADMIN_AUTH
    )
    assert limited.status_code == 200, limited.text
    assert limited.json()["count"] == 2
    assert limited.json()["limit"] == 2
    assert [t["task_id"] for t in limited.json()["traces"]] == [
        "task-24",
        "task-23",
    ]


# ---------------------------------------------------------------------------
# §D-C: endpoint denials — store must not be read
# ---------------------------------------------------------------------------
def test_admin_traces_non_admin_403_store_not_read(caplog):
    store = CountingTraceStore()
    store.record(make_trace("task-a"))
    client, _, _, _, _ = build_client(trace_store=store)
    with caplog.at_level(logging.INFO, logger="buyer_api.traces"):
        response = client.get("/admin/traces", headers=USER_AUTH)
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert store.list_calls == 0
    assert "user-a" not in response.text
    # Audit: fingerprints only, outcome=forbidden.
    assert fingerprint("user-sub") in caplog.text
    assert "forbidden" in caplog.text
    assert "user-sub" not in caplog.text


def test_admin_traces_no_token_401_store_not_read():
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get("/admin/traces")
    assert response.status_code == 401
    assert store.list_calls == 0


@pytest.mark.parametrize(
    "headers", [
        {"Authorization": "Bearer token-nosub"},
        {"Authorization": "Bearer token-empty-sub"},
    ],
)
def test_admin_traces_missing_or_empty_sub_401_store_not_read(headers):
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get("/admin/traces", headers=headers)
    assert response.status_code == 401
    assert store.list_calls == 0


def test_admin_traces_access_token_use_401_store_not_read():
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get("/admin/traces", headers={"Authorization": "Bearer access-token"})
    assert response.status_code == 401
    assert store.list_calls == 0


# ---------------------------------------------------------------------------
# §D-C: endpoint validation and fault
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("limit", ["0", "101", "abc"])
def test_admin_traces_invalid_limit_422(limit):
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get(
        "/admin/traces", params={"limit": limit}, headers=ADMIN_AUTH
    )
    assert response.status_code == 422
    assert store.list_calls == 0


@pytest.mark.parametrize("user_id", ["", "   ", "\t"])
def test_admin_traces_blank_user_id_422_admin(user_id):
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get(
        "/admin/traces", params={"user_id": user_id}, headers=ADMIN_AUTH
    )
    assert response.status_code == 422
    assert store.list_calls == 0


def test_admin_traces_non_admin_blank_user_id_403_before_blank_check():
    # Handler order (§D-C): admin 403 precedes the blank-user_id 422,
    # which is handler-side; framework limit 422s are separate.
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    response = client.get(
        "/admin/traces", params={"user_id": "  "}, headers=USER_AUTH
    )
    assert response.status_code == 403
    assert store.list_calls == 0


def test_admin_traces_exploding_store_500_generic_no_leak(caplog):
    store = ExplodingListStore()
    client, _, _, _, _ = build_client(trace_store=store)
    with caplog.at_level(logging.INFO, logger="buyer_api.traces"):
        response = client.get("/admin/traces", headers=ADMIN_AUTH)
    assert response.status_code == 500
    assert response.json() == {"detail": "Trace service unavailable"}
    assert "trace-store-boom-secret" not in response.text
    assert "trace-store-boom-secret" not in caplog.text
    assert "failed" in caplog.text
    assert "admin-sub" not in caplog.text
    assert fingerprint("admin-sub") in caplog.text


def test_admin_traces_ok_audit_fingerprint_only(caplog):
    store = CountingTraceStore()
    store.record(make_trace("task-a", user_id="user-a"))
    client, _, _, _, _ = build_client(trace_store=store)
    with caplog.at_level(logging.INFO, logger="buyer_api.traces"):
        response = client.get(
            "/admin/traces", params={"user_id": "user-a"}, headers=ADMIN_AUTH
        )
    assert response.status_code == 200, response.text
    assert fingerprint("admin-sub") in caplog.text
    assert fingerprint("user-a") in caplog.text
    assert "admin-sub" not in caplog.text
    assert "user-a" not in caplog.text
    assert "outcome=ok" in caplog.text
    assert "count=1" in caplog.text
    # Exact audit line (fingerprints are exactly the first 12 hex chars).
    assert (
        f"trace access actor={fingerprint('admin-sub')} "
        f"filter={fingerprint('user-a')} outcome=ok count=1" in caplog.text
    )


# ---------------------------------------------------------------------------
# §D-B: chat integration — commits/blocked/spend, no text, failure swallowed
# ---------------------------------------------------------------------------
def test_chat_records_trace_commits_blocked_spend_no_text_keys():
    runner = SpyRunner(settle_shipping=True)
    client, store, _, _, _ = build_client(runner=runner)
    response = client.post(
        "/chat", json={"message": "secret user message"}, headers=AUTH_A
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert store.record_calls == 1
    trace = store.recorded[0]
    assert set(trace) == {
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
    }
    assert trace["tool_calls"] == []
    assert trace["task_id"] == body["task_id"]
    assert trace["session_id"] == body["session_id"]
    assert trace["user_id"] == "user-a"
    assert trace["status"] == "completed"
    assert trace["cap_usdc"] == 0.05
    # shipping_quotes settled 0.02 -> spend = cap - remaining(0.03).
    assert trace["spend_total_usdc"] == pytest.approx(0.02)
    assert trace["commits"] == [COMMIT_PAYLOAD]
    assert trace["blocked"] == [BLOCKED]
    assert "message" not in trace
    assert "text" not in trace
    assert "secret user message" not in repr(trace)
    assert trace["created_at"]


def test_chat_exploding_record_store_still_200(caplog):
    store = ExplodingRecordStore()
    client, _, _runner, _, _ = build_client(trace_store=store)
    with caplog.at_level(logging.WARNING, logger="buyer_api.traces"):
        response = client.post(
            "/chat", json={"message": "hi"}, headers=AUTH_A
        )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"]["text"] == "ok"
    assert store.record_calls == 1
    assert "record-boom-secret" not in caplog.text
    assert "user-a" not in caplog.text
    warning_records = [
        record for record in caplog.records if record.name == "buyer_api.traces"
    ]
    assert [r.getMessage() for r in warning_records] == ["trace record failed"]


def test_chat_runner_exception_records_no_trace():
    store = CountingTraceStore()
    runner = SpyRunner(error=RuntimeError("runner boom"))
    client, _, _, _, _ = build_client(trace_store=store, runner=runner)
    response = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert response.status_code == 500
    assert store.record_calls == 0


def test_chat_recorded_trace_visible_via_admin_endpoint():
    store = CountingTraceStore()
    client, _, _, _, _ = build_client(trace_store=store)
    chat = client.post("/chat", json={"message": "hi"}, headers=AUTH_A)
    assert chat.status_code == 200, chat.text
    response = client.get(
        "/admin/traces", params={"user_id": "user-a"}, headers=ADMIN_AUTH
    )
    assert response.status_code == 200, response.text
    traces = response.json()["traces"]
    assert len(traces) == 1
    assert traces[0]["task_id"] == chat.json()["task_id"]


# ---------------------------------------------------------------------------
# Store units: InMemory ordering / tie-break / filter / truncate
# ---------------------------------------------------------------------------
def test_inmemory_ordering_tie_break_filter_truncate():
    store = InMemoryTraceStore()
    store.record(make_trace("task-b", created_at="2026-12-13T10:00:00+00:00"))
    store.record(make_trace("task-a", created_at="2026-12-13T10:00:00+00:00"))
    store.record(
        make_trace(
            "task-c",
            user_id="user-b",
            created_at="2026-12-13T12:00:00+00:00",
        )
    )
    store.record(make_trace("task-d", created_at="2026-12-13T11:00:00+00:00"))
    all_traces = store.list_traces(user_id=None, limit=10)
    # Newest first; same-timestamp ties break by task_id descending.
    assert [t["task_id"] for t in all_traces] == [
        "task-c",
        "task-d",
        "task-b",
        "task-a",
    ]
    filtered = store.list_traces(user_id="user-a", limit=10)
    assert [t["task_id"] for t in filtered] == ["task-d", "task-b", "task-a"]
    truncated = store.list_traces(user_id=None, limit=2)
    assert [t["task_id"] for t in truncated] == ["task-c", "task-d"]
    assert store.list_traces(user_id="nobody", limit=10) == []


def test_inmemory_record_overwrites_same_task_id():
    store = InMemoryTraceStore()
    store.record(make_trace("task-a", status="completed"))
    store.record(make_trace("task-a", status="clarification"))
    traces = store.list_traces(user_id=None, limit=10)
    assert len(traces) == 1
    assert traces[0]["status"] == "clarification"


# ---------------------------------------------------------------------------
# Store units: DynamoTraceStore against a fake Table
# ---------------------------------------------------------------------------
class FakeTable:
    """Scripted scan pages; records put/scan calls."""

    def __init__(self, pages: list[dict] | None = None) -> None:
        self.put_calls: list[dict] = []
        self.scan_calls: list[dict] = []
        self.pages = list(pages or [])

    def put_item(self, **kwargs: Any) -> dict:
        self.put_calls.append(kwargs)
        return {}

    def scan(self, **kwargs: Any) -> dict:
        self.scan_calls.append(kwargs)
        if self.pages:
            return self.pages.pop(0)
        return {"Items": []}


def dynamo_item(task_id: str, **overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "pk": f"TASK#{task_id}",
        "sk": "TRACE",
        "task_id": task_id,
        "user_id": "user-a",
        "created_at": "2026-12-13T10:00:00+00:00",
        "status": "completed",
        "cap_usdc": Decimal("0.05"),
        "spend_total_usdc": Decimal("0.02"),
        "commits": [dict(COMMIT_PAYLOAD)],
        "blocked": [
            {
                "blocked": "budget",
                "tool": "shipping_quotes",
                "required": Decimal("0.02"),
                "remaining": Decimal(0),
            }
        ],
    }
    item.update(overrides)
    return item


def test_dynamo_record_put_item_key_and_decimal_conversion():
    table = FakeTable()
    store = DynamoTraceStore(table)
    store.record(make_trace("task-1", spend_total_usdc=0.02))
    assert len(table.put_calls) == 1
    item = table.put_calls[0]["Item"]
    assert item["pk"] == "TASK#task-1"
    assert item["sk"] == "TRACE"
    assert item["task_id"] == "task-1"
    assert item["user_id"] == "user-a"
    assert item["cap_usdc"] == Decimal("0.05")
    assert isinstance(item["cap_usdc"], Decimal)
    assert item["spend_total_usdc"] == Decimal("0.02")
    # Numbers nested in blocked are converted too.
    assert item["blocked"][0]["required"] == Decimal("0.02")
    assert isinstance(item["blocked"][0]["required"], Decimal)
    assert item["blocked"][0]["remaining"] == Decimal("0.0")
    assert item["commits"] == [COMMIT_PAYLOAD]


def test_dynamo_record_bool_stays_bool_int_becomes_decimal():
    table = FakeTable()
    store = DynamoTraceStore(table)
    trace = make_trace("task-bool", blocked=[{"flag": True, "n": 1, "off": False}])
    store.record(trace)
    blocked = table.put_calls[0]["Item"]["blocked"][0]
    assert blocked["flag"] is True
    assert blocked["off"] is False
    assert blocked["n"] == Decimal(1)
    assert isinstance(blocked["n"], Decimal)


def test_dynamo_list_scan_pagination_filter_sort_and_float_readback():
    page1 = {
        "Items": [
            dynamo_item("task-old", created_at="2026-12-13T09:00:00+00:00"),
            # Non-TRACE row (ledger shape) must be filtered out.
            {"pk": "TASK#task-ledger", "sk": "LEDGER", "cap_usdc": Decimal(1)},
            dynamo_item(
                "task-other-user",
                user_id="user-b",
                created_at="2026-12-13T13:00:00+00:00",
            ),
        ],
        "LastEvaluatedKey": {"pk": "TASK#task-old", "sk": "TRACE"},
    }
    page2 = {
        "Items": [
            dynamo_item(
                "task-new",
                created_at="2026-12-13T11:00:00+00:00",
                extra_attr="must-be-stripped",
            ),
        ]
    }
    table = FakeTable(pages=[page1, page2])
    store = DynamoTraceStore(table)
    traces = store.list_traces(user_id="user-a", limit=10)
    assert [t["task_id"] for t in traces] == ["task-new", "task-old"]
    assert table.scan_calls[0] == {}
    assert table.scan_calls[1] == {
        "ExclusiveStartKey": {"pk": "TASK#task-old", "sk": "TRACE"}
    }
    newest = traces[0]
    assert set(newest) == {
        "task_id",
        "user_id",
        "created_at",
        "status",
        "cap_usdc",
        "spend_total_usdc",
        "commits",
        "blocked",
    }
    assert "pk" not in newest and "sk" not in newest
    assert "extra_attr" not in newest
    assert newest["cap_usdc"] == 0.05
    assert isinstance(newest["cap_usdc"], float)
    assert newest["blocked"][0]["required"] == 0.02
    assert isinstance(newest["blocked"][0]["required"], float)
    assert newest["blocked"][0]["remaining"] == 0.0


def test_dynamo_list_session_filter_owner_and_exact_session():
    def fresh_store() -> DynamoTraceStore:
        table = FakeTable(
            pages=[
                {
                    "Items": [
                        dynamo_item(
                            "task-s1-old",
                            session_id="sess-1",
                            created_at="2026-12-13T09:00:00+00:00",
                        ),
                        dynamo_item(
                            "task-s2",
                            session_id="sess-2",
                            created_at="2026-12-13T10:00:00+00:00",
                        ),
                        # Legacy record: no session_id key at all.
                        dynamo_item(
                            "task-legacy",
                            created_at="2026-12-13T11:00:00+00:00",
                        ),
                        dynamo_item(
                            "task-other-s1",
                            user_id="user-b",
                            session_id="sess-1",
                            created_at="2026-12-13T12:00:00+00:00",
                        ),
                        dynamo_item(
                            "task-s1-new",
                            session_id="sess-1",
                            created_at="2026-12-13T13:00:00+00:00",
                        ),
                    ]
                }
            ]
        )
        return DynamoTraceStore(table)

    filtered = fresh_store().list_traces(user_id="user-a", limit=10, session_id="sess-1")
    assert [t["task_id"] for t in filtered] == ["task-s1-new", "task-s1-old"]
    assert all(t["session_id"] == "sess-1" for t in filtered)
    assert all(t["user_id"] == "user-a" for t in filtered)

    unfiltered = fresh_store().list_traces(user_id="user-a", limit=10)
    assert [t["task_id"] for t in unfiltered] == [
        "task-s1-new",
        "task-legacy",
        "task-s2",
        "task-s1-old",
    ]

    # session_id alone (no user scope) still matches exactly.
    session_only = fresh_store().list_traces(user_id=None, limit=10, session_id="sess-1")
    assert [t["task_id"] for t in session_only] == [
        "task-s1-new",
        "task-other-s1",
        "task-s1-old",
    ]


def test_dynamo_record_carries_session_id_field():
    table = FakeTable()
    store = DynamoTraceStore(table)
    trace = make_trace("task-sess", spend_total_usdc=0.02)
    trace["session_id"] = "sess-1"
    store.record(trace)
    assert len(table.put_calls) == 1
    assert table.put_calls[0]["Item"]["session_id"] == "sess-1"


def test_dynamo_list_truncates_to_limit_after_sort():
    table = FakeTable(
        pages=[
            {
                "Items": [
                    dynamo_item("task-1", created_at="2026-12-13T09:00:00+00:00"),
                    dynamo_item("task-2", created_at="2026-12-13T11:00:00+00:00"),
                    dynamo_item("task-3", created_at="2026-12-13T10:00:00+00:00"),
                ]
            }
        ]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=2)
    assert [t["task_id"] for t in traces] == ["task-2", "task-3"]


def test_dynamo_budget_stop_returns_collected_without_raising(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 3)
    lek = {"pk": "TASK#task-1", "sk": "TRACE"}
    table = FakeTable(
        pages=[
            {
                "Items": [
                    dynamo_item("task-1", created_at="2026-12-13T09:00:00+00:00"),
                    dynamo_item("task-2", created_at="2026-12-13T11:00:00+00:00"),
                    dynamo_item("task-3", created_at="2026-12-13T10:00:00+00:00"),
                ],
                "LastEvaluatedKey": lek,
            },
            {"Items": [dynamo_item("task-4")]},
        ]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
    # Budget (3 scanned) exhausted on page 1: never scans page 2, no raise.
    assert len(table.scan_calls) == 1
    assert [t["task_id"] for t in traces] == ["task-2", "task-3", "task-1"]


def test_dynamo_budget_constant_is_10000():
    assert MAX_SCAN_ITEMS == 10_000


def test_traces_module_import_never_imports_boto3():
    import subprocess
    import sys

    code = (
        "import sys, buyer_api.traces;"
        "assert 'boto3' not in sys.modules, 'boto3 leaked';"
        "assert 'botocore' not in sys.modules, 'botocore leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


# ---------------------------------------------------------------------------
# §D-F hardening pins: copy isolation, exact put_item, scan robustness,
# resolver precedence (mirrored in tests/test_buyer_hardening.py).
# ---------------------------------------------------------------------------
def test_inmemory_copy_isolation_both_directions():
    store = InMemoryTraceStore()
    original = make_trace("task-copy", user_id="copy-user")
    store.record(original)
    original["status"] = "mutated-after-record"
    original["commits"].append({"store": "evil"})
    listed = store.list_traces(user_id="copy-user", limit=10)
    assert listed[0]["status"] == "completed"
    assert listed[0]["commits"] == [COMMIT_PAYLOAD]
    listed[0]["status"] = "mutated-after-list"
    listed[0]["blocked"].append({"blocked": "evil"})
    relisted = store.list_traces(user_id="copy-user", limit=10)
    assert relisted[0]["status"] == "completed"
    assert relisted[0]["blocked"] == [BLOCKED]


def test_dynamo_record_exact_put_item_and_field_selection():
    table = FakeTable()
    store = DynamoTraceStore(table)
    store.record(make_trace("task-1", spend_total_usdc=0.02))
    assert table.put_calls == [
        {
            "Item": {
                "pk": "TASK#task-1",
                "sk": "TRACE",
                "task_id": "task-1",
                "user_id": "user-a",
                "created_at": "2026-12-13T10:00:00+00:00",
                "status": "completed",
                "cap_usdc": Decimal("0.05"),
                "spend_total_usdc": Decimal("0.02"),
                "commits": [COMMIT_PAYLOAD],
                "blocked": [
                    {
                        "blocked": "budget",
                        "tool": "shipping_quotes",
                        "required": Decimal("0.02"),
                        "remaining": Decimal("0.0"),
                    }
                ],
            }
        }
    ]
    sparse_table = FakeTable()
    DynamoTraceStore(sparse_table).record(
        {
            "task_id": "task-2",
            "status": "ok",
            "surprise": 5,
            "blocked": [{"flag": True, "off": False, "n": 1}],
        }
    )
    item = sparse_table.put_calls[0]["Item"]
    assert item == {
        "pk": "TASK#task-2",
        "sk": "TRACE",
        "task_id": "task-2",
        "status": "ok",
        "blocked": [{"flag": True, "off": False, "n": Decimal(1)}],
    }
    assert item["blocked"][0]["flag"] is True
    assert item["blocked"][0]["off"] is False
    assert isinstance(item["blocked"][0]["n"], Decimal)


def test_dynamo_list_non_dict_and_itemless_responses_stop():
    for payload in (None, [{"sk": "TRACE"}], "junk", 0, {}):
        table = FakeTable(pages=[payload])
        traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
        assert traces == []
        assert len(table.scan_calls) == 1
    table = FakeTable(
        pages=[
            {"Items": [dynamo_item("task-1")], "LastEvaluatedKey": {}},
            {"Items": [dynamo_item("task-2")]},
        ]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
    assert [t["task_id"] for t in traces] == ["task-1"]
    assert len(table.scan_calls) == 1


def test_dynamo_budget_stops_mid_page(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 3)
    items = [
        dynamo_item(f"task-{i}", created_at=f"2026-12-13T1{i}:00:00+00:00")
        for i in range(5)
    ]
    table = FakeTable(
        pages=[
            {
                "Items": items,
                "LastEvaluatedKey": {"pk": "TASK#task-0", "sk": "TRACE"},
            },
            {"Items": [dynamo_item("task-later")]},
        ]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
    assert len(table.scan_calls) == 1
    assert {t["task_id"] for t in traces} == {"task-0", "task-1", "task-2"}


def test_dynamo_budget_counts_non_trace_items(monkeypatch):
    monkeypatch.setattr("buyer_api.traces.MAX_SCAN_ITEMS", 3)
    table = FakeTable(
        pages=[
            {
                "Items": [
                    {"pk": "TASK#ledger", "sk": "LEDGER"},
                    dynamo_item("task-1"),
                    dynamo_item("task-2"),
                    dynamo_item("task-3"),
                ]
            }
        ]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
    assert {t["task_id"] for t in traces} == {"task-1", "task-2"}


def test_dynamo_list_missing_fields_sort_defaults():
    when = "2026-12-13T10:00:00+00:00"
    with_task = dynamo_item("0-task", created_at=when)
    without_task = {
        k: v for k, v in dynamo_item("task-x").items() if k != "task_id"
    }
    without_task["created_at"] = when
    without_created = {
        k: v for k, v in dynamo_item("task-c").items() if k != "created_at"
    }
    table = FakeTable(
        pages=[{"Items": [without_created, without_task, with_task]}]
    )
    traces = DynamoTraceStore(table).list_traces(user_id=None, limit=10)
    assert [t.get("task_id") for t in traces] == ["0-task", None, "task-c"]


def test_admin_traces_limit_boundaries_accepted():
    store = CountingTraceStore()
    store.record(make_trace("task-a"))
    client, _, _, _, _ = build_client(trace_store=store)
    for limit in (1, 20, 100):
        response = client.get(
            "/admin/traces", params={"limit": limit}, headers=ADMIN_AUTH
        )
        assert response.status_code == 200, response.text
        assert response.json()["limit"] == limit
        assert response.json()["count"] == 1


def test_resolve_trace_store_precedence(monkeypatch):
    from buyer_api.main import _resolve_trace_store
    from buyer_api.traces import (
        DynamoTraceStore as ResolvedDynamoStore,
    )

    monkeypatch.delenv("LEDGER_BACKEND", raising=False)
    sentinel = object()
    # Injected store wins outright.
    assert (
        _resolve_trace_store(sentinel, environ={"LEDGER_BACKEND": "dynamo"})
        is sentinel
    )
    # Injected ledger keeps traces in-memory even under a dynamo env.
    assert isinstance(
        _resolve_trace_store(
            ledger=object(),
            environ={"LEDGER_BACKEND": "dynamo"},
            dynamo_client=FakeTable(),
        ),
        InMemoryTraceStore,
    )
    # Passed environ is honoured; a given table wins over the factory.
    table = FakeTable()
    store = _resolve_trace_store(
        environ={"LEDGER_BACKEND": "dynamo"}, table=table
    )
    assert isinstance(store, ResolvedDynamoStore)
    assert store._table is table
    with pytest.raises(ValueError) as excinfo:
        _resolve_trace_store(environ={"LEDGER_BACKEND": "postgres"})
    assert str(excinfo.value) == (
        "unknown LEDGER_BACKEND 'postgres': expected 'memory' or 'dynamo'"
    )
    # Without a table, the injected dynamo client becomes the store table.
    fallback = _resolve_trace_store(
        environ={"LEDGER_BACKEND": "dynamo"}, dynamo_client=table
    )
    assert isinstance(fallback, ResolvedDynamoStore)
    assert fallback._table is table
