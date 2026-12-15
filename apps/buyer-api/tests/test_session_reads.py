"""Own-session reads + own-traces endpoint tests (Plan 69 §D-A/§D-D/§D-I).

Fake ``verify_fn`` token map plus real in-memory stores and exploding
fakes. No AWS, network, or LLM is contacted. Covers list isolation /
order / bounds / title derivation, detail own/foreign/unknown/faults,
the §D-C finalize enrichment (history entry == TRACE payload), and
own-traces scoping with client params ignored. Store-level
``list_by_owner`` parity lives in test_session_store.py.
"""

import hashlib
import logging
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_admin_traces import COMMIT_PAYLOAD, make_trace
from test_chat import AUTH_A, AUTH_B, BLOCKED, COMMIT, fake_verify

from buyer_api.main import create_app
from buyer_api.stores import (
    InMemorySessionStore,
    InMemorySettingsStore,
    SessionRecord,
)
from buyer_api.traces import InMemoryTraceStore
from buyer_api.turn_runner import TurnOutcome
from shared_python.in_memory_ledger import InMemoryLedger

AUTH_NOSUB = {"Authorization": "Bearer token-nosub"}
AUTH_EMPTY_SUB = {"Authorization": "Bearer token-empty-sub"}


class StubRunner:
    def __init__(self, outcome: TurnOutcome | None = None) -> None:
        self.outcome = outcome or TurnOutcome(text="ok")
        self.requests: list = []

    def run(self, request: Any) -> TurnOutcome:
        self.requests.append(request)
        return self.outcome


class ExplodingSessionStore:
    """Every read faults with a secret-bearing message (leak probe)."""

    def create(self, owner_sub: str):
        raise RuntimeError("session-boom-secret")

    def get(self, session_id: str):
        raise RuntimeError("session-boom-secret")

    def save(self, record):
        raise RuntimeError("session-boom-secret")

    def list_by_owner(self, owner_sub: str, *, limit: int):
        raise RuntimeError("session-boom-secret")


class ValueErrorSessionStore(ExplodingSessionStore):
    """Unsupported-schema style fault (ValueError with secret text)."""

    def get(self, session_id: str):
        raise ValueError("schema-boom-secret")

    def list_by_owner(self, owner_sub: str, *, limit: int):
        raise ValueError("schema-boom-secret")


class ExplodingTraceStore:
    def record(self, trace: dict) -> None:
        pass

    def list_traces(self, *, user_id: str | None, limit: int, session_id: str | None = None) -> list[dict]:
        raise RuntimeError("trace-boom-secret")


def build_client(
    session_store: Any = None,
    trace_store: Any = None,
    runner: StubRunner | None = None,
    verify_fn: Any = fake_verify,
):
    session_store = (
        InMemorySessionStore() if session_store is None else session_store
    )
    trace_store = InMemoryTraceStore() if trace_store is None else trace_store
    runner = StubRunner() if runner is None else runner
    app = create_app(
        verify_fn=verify_fn,
        settings_store=InMemorySettingsStore(),
        session_store=session_store,
        ledger=InMemoryLedger(),
        turn_runner=runner,
        trace_store=trace_store,
    )
    client = TestClient(app, raise_server_exceptions=False)
    return client, session_store, trace_store, runner


def seed_session(
    store: InMemorySessionStore,
    owner: str,
    session_id: str,
    history: list,
    created_at: str = "2026-12-14T09:00:00+00:00",
    updated_at: str = "2026-12-14T10:00:00+00:00",
    agent_state: dict | None = None,
) -> SessionRecord:
    record = SessionRecord(
        owner_sub=owner,
        session_id=session_id,
        agent_state=agent_state
        or {"product_id": None, "locked_store": None, "coupon_code": None},
        history=history,
        created_at=created_at,
        updated_at=updated_at,
    )
    store._by_id[session_id] = record
    return record


# ---------------------------------------------------------------------------
# §D-A: GET /sessions — isolation, order, bound, ignored params, titles
# ---------------------------------------------------------------------------
def test_sessions_list_own_only_summaries_only_and_echoes():
    client, store, _, _ = build_client()
    seed_session(
        store,
        "user-a",
        "sess-a1",
        [{"role": "user", "content": "primeira conversa"}],
        updated_at="2026-12-14T10:00:00+00:00",
    )
    seed_session(
        store,
        "user-a",
        "sess-a2",
        [{"role": "user", "content": "segunda conversa"}],
        updated_at="2026-12-14T11:00:00+00:00",
    )
    seed_session(
        store,
        "user-b",
        "sess-b1",
        [{"role": "user", "content": "conversa do b"}],
        updated_at="2026-12-14T12:00:00+00:00",
    )
    response = client.get("/sessions", headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limit"] == 100
    assert body["count"] == 2
    assert [s["session_id"] for s in body["sessions"]] == ["sess-a2", "sess-a1"]
    for summary in body["sessions"]:
        assert set(summary) == {"session_id", "title", "created_at", "updated_at", "starred"}
    assert body["sessions"][0]["title"] == "segunda conversa"
    assert body["sessions"][0]["created_at"] == "2026-12-14T09:00:00+00:00"
    assert body["sessions"][0]["updated_at"] == "2026-12-14T11:00:00+00:00"
    assert "sess-b1" not in response.text
    assert "conversa do b" not in response.text

    other = client.get("/sessions", headers=AUTH_B)
    assert [s["session_id"] for s in other.json()["sessions"]] == ["sess-b1"]


def test_sessions_list_order_updated_desc_session_id_tiebreak():
    client, store, _, _ = build_client()
    stamp = "2026-12-14T10:00:00+00:00"
    for session_id in ("sess-a", "sess-c", "sess-b"):
        seed_session(store, "user-a", session_id, [], updated_at=stamp)
    seed_session(
        store, "user-a", "sess-old", [], updated_at="2026-12-14T09:00:00+00:00"
    )
    response = client.get("/sessions", headers=AUTH_A)
    assert [s["session_id"] for s in response.json()["sessions"]] == [
        "sess-c",
        "sess-b",
        "sess-a",
        "sess-old",
    ]


def test_sessions_list_bound_100_truncates_newest_first():
    client, store, _, _ = build_client()
    for index in range(105):
        seed_session(
            store,
            "user-a",
            f"sess-{index:03d}",
            [],
            updated_at=f"2026-12-14T10:{index:02d}:00+00:00"
            if index < 60
            else f"2026-12-14T11:{index - 60:02d}:00+00:00",
        )
    response = client.get("/sessions", headers=AUTH_A)
    body = response.json()
    assert body["limit"] == 100
    assert body["count"] == 100
    assert len(body["sessions"]) == 100
    assert body["sessions"][0]["session_id"] == "sess-104"
    assert body["sessions"][-1]["session_id"] == "sess-005"


def test_sessions_list_client_params_have_no_effect():
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-a1", [])
    seed_session(store, "user-a", "sess-a2", [])
    seed_session(store, "user-b", "sess-b1", [])
    response = client.get(
        "/sessions",
        params={"user_id": "user-b", "limit": 1},
        headers=AUTH_A,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limit"] == 100
    assert body["count"] == 2
    assert {s["session_id"] for s in body["sessions"]} == {"sess-a1", "sess-a2"}


def test_sessions_list_no_auth_401_and_default_verify_closed():
    client, _, _, _ = build_client()
    assert client.get("/sessions").status_code == 401
    closed_client, _, _, _ = build_client(verify_fn=None)
    assert closed_client.get("/sessions", headers=AUTH_A).status_code == 401


@pytest.mark.parametrize("headers", [AUTH_NOSUB, AUTH_EMPTY_SUB])
def test_sessions_list_missing_sub_401_store_not_read(headers):
    # Exploding store would 500 if read; 401 proves sub gate comes first.
    client, _, _, _ = build_client(session_store=ExplodingSessionStore())
    response = client.get("/sessions", headers=headers)
    assert response.status_code == 401


def test_sessions_list_exploding_store_generic_500_no_leak():
    client, _, _, _ = build_client(session_store=ExplodingSessionStore())
    response = client.get("/sessions", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "session-boom-secret" not in response.text


def test_sessions_list_value_error_store_generic_500_no_leak():
    client, _, _, _ = build_client(session_store=ValueErrorSessionStore())
    response = client.get("/sessions", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "schema-boom-secret" not in response.text


@pytest.mark.parametrize(
    "history,title",
    [
        ([], "Nova conversa"),
        ([{"role": "assistant", "content": "só resposta"}], "Nova conversa"),
        (
            [{"role": "user", "content": "  olá,\n\tquero   comprar  "}],
            "olá, quero comprar",
        ),
        (
            [
                {"role": "assistant", "content": "oi"},
                {"role": "user", "content": "minha pergunta"},
                {"role": "user", "content": "segunda pergunta"},
            ],
            "minha pergunta",
        ),
        (
            [
                {"role": "user", "content": 123},
                {"role": "user", "content": "depois do número"},
            ],
            "depois do número",
        ),
        ([{"role": "user", "content": "   \n\t  "}], "Nova conversa"),
        ([{"role": "user", "content": None}], "Nova conversa"),
        ([{"role": "user"}], "Nova conversa"),
        (["junk", 123, {"role": "user", "content": "depois do junk"}], "depois do junk"),
        (["junk", 123, None], "Nova conversa"),
        (
            [
                {"role": "User", "content": "cap"},
                {"role": "user", "content": "real"},
            ],
            "real",
        ),
        ([{"role": "User", "content": "cap"}], "Nova conversa"),
        (
            [
                {"role": "user", "content": ["lista"]},
                {"role": "user", "content": "depois da lista"},
            ],
            "depois da lista",
        ),
        ([{"role": "user", "content": "x" * 79}], "x" * 79),
        ([{"role": "user", "content": "x" * 80}], "x" * 80),
        ([{"role": "user", "content": "x" * 81}], "x" * 79 + "…"),
    ],
)
def test_session_title_derivation(history, title):
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-title", history)
    response = client.get("/sessions", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["sessions"][0]["title"] == title


def test_session_title_truncation_rstrips_at_boundary():
    client, store, _, _ = build_client()
    # Flattened length 82; chars 78-79 are spaces, so [:79].rstrip() shortens.
    content = "a" * 78 + "   bcdef"
    seed_session(store, "user-a", "sess-title", [{"role": "user", "content": content}])
    response = client.get("/sessions", headers=AUTH_A)
    title = response.json()["sessions"][0]["title"]
    assert title == "a" * 78 + "…"
    assert len(title) <= 80


def test_session_detail_title_truncates_81_char_first_message():
    client, store, _, _ = build_client()
    seed_session(
        store,
        "user-a",
        "sess-long",
        [{"role": "user", "content": "x" * 81}],
    )
    response = client.get("/sessions/sess-long", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "x" * 79 + "…"


# ---------------------------------------------------------------------------
# §D-A: GET /sessions/{session_id} — own shape, foreign/unknown, faults
# ---------------------------------------------------------------------------
def test_session_detail_own_shape_verbatim_and_no_owner_fields():
    client, store, _, _ = build_client()
    history = [
        {"role": "user", "content": "quero um fone"},
        {"role": "assistant", "content": "resposta antiga"},
    ]
    agent_state = {"product_id": "fone-xyz", "locked_store": None, "coupon_code": None}
    seed_session(
        store,
        "user-a",
        "sess-own",
        history,
        agent_state=agent_state,
        created_at="2026-12-14T08:00:00+00:00",
        updated_at="2026-12-14T10:30:00+00:00",
    )
    response = client.get("/sessions/sess-own", headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "session_id",
        "title",
        "created_at",
        "updated_at",
        "agent_state",
        "history",
    }
    assert body["session_id"] == "sess-own"
    assert body["title"] == "quero um fone"
    assert body["created_at"] == "2026-12-14T08:00:00+00:00"
    assert body["updated_at"] == "2026-12-14T10:30:00+00:00"
    assert body["agent_state"] == agent_state
    # Legacy pre-enrichment entries are echoed verbatim (no invented fields).
    assert body["history"] == history
    assert "owner_sub" not in body
    assert "version" not in body


def test_session_detail_foreign_403_generic_unknown_404_generic():
    client, store, _, _ = build_client()
    seed_session(
        store,
        "user-a",
        "sess-own",
        [{"role": "user", "content": "segredo-historico"}],
    )
    foreign = client.get("/sessions/sess-own", headers=AUTH_B)
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": "Session not accessible"}
    assert "segredo-historico" not in foreign.text
    assert "user-a" not in foreign.text

    unknown = client.get(
        "/sessions/00000000-0000-4000-8000-000000000000", headers=AUTH_A
    )
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Session not found"}


def test_session_detail_no_auth_401_and_missing_sub_401_store_not_read():
    client, _, _, _ = build_client()
    assert client.get("/sessions/sess-x").status_code == 401
    closed_client, _, _, _ = build_client(verify_fn=None)
    assert closed_client.get("/sessions/sess-x", headers=AUTH_A).status_code == 401
    exploding, _, _, _ = build_client(session_store=ExplodingSessionStore())
    assert exploding.get("/sessions/sess-x", headers=AUTH_NOSUB).status_code == 401
    assert exploding.get("/sessions/sess-x", headers=AUTH_EMPTY_SUB).status_code == 401


def test_session_detail_exploding_store_generic_500_no_leak():
    client, _, _, _ = build_client(session_store=ExplodingSessionStore())
    response = client.get("/sessions/sess-x", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "session-boom-secret" not in response.text


def test_session_detail_value_error_store_generic_500_no_leak():
    client, _, _, _ = build_client(session_store=ValueErrorSessionStore())
    response = client.get("/sessions/sess-x", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "schema-boom-secret" not in response.text


def test_session_detail_unsupported_schema_dynamo_generic_500_no_leak():
    class SchemaTable:
        def get_item(self, **kwargs):
            return {
                "Item": {
                    "pk": "SESSION#sess-x",
                    "sk": "SESSION",
                    "schema_version": Decimal(2),
                    "session_id": "sess-x",
                    "owner_sub": "user-a",
                }
            }

    from buyer_api.stores import DynamoSessionStore

    client, _, _, _ = build_client(session_store=DynamoSessionStore(SchemaTable()))
    response = client.get("/sessions/sess-x", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Session unavailable"}
    assert "unsupported" not in response.text


# ---------------------------------------------------------------------------
# §D-C: /chat finalize enrichment — history entry equals TRACE payload
# ---------------------------------------------------------------------------
def test_chat_assistant_entry_enriched_and_matches_trace():
    runner = StubRunner(
        TurnOutcome(text="feito", commits=[COMMIT], blocked=[dict(BLOCKED)])
    )
    client, store, trace_store, _ = build_client(runner=runner)
    created = client.post(
        "/chat", json={"message": "quero comprar"}, headers=AUTH_A
    )
    assert created.status_code == 200, created.text
    body = created.json()
    session_id = body["session_id"]
    task_id = body["task_id"]

    record = store.get(session_id)
    assert record.history[0] == {"role": "user", "content": "quero comprar"}
    assistant = record.history[1]
    assert assistant == {
        "role": "assistant",
        "content": "feito",
        "status": "completed",
        "clarification": None,
        "task_id": task_id,
        "commits": [COMMIT_PAYLOAD],
        "blocked": [BLOCKED],
    }

    detail = client.get(f"/sessions/{session_id}", headers=AUTH_A)
    assert detail.status_code == 200, detail.text
    assert detail.json()["history"] == record.history

    traces = trace_store.list_traces(user_id="user-a", limit=20)
    assert len(traces) == 1
    assert traces[0]["task_id"] == task_id
    assert traces[0]["session_id"] == session_id
    assert traces[0]["commits"] == assistant["commits"]
    assert traces[0]["blocked"] == assistant["blocked"]


def test_chat_assistant_entry_enrichment_defaults_empty_lists():
    client, store, _, _ = build_client()
    created = client.post("/chat", json={"message": "oi"}, headers=AUTH_A)
    assert created.status_code == 200, created.text
    record = store.get(created.json()["session_id"])
    assistant = record.history[1]
    assert assistant["task_id"] == created.json()["task_id"]
    assert assistant["commits"] == []
    assert assistant["blocked"] == []


# ---------------------------------------------------------------------------
# §D-D: GET /traces — own scope from sub, params ignored, audit, faults
# ---------------------------------------------------------------------------
def test_own_traces_isolation_shape_and_limit_echo():
    client, _, trace_store, _ = build_client()
    trace_store.record(make_trace("task-a1", user_id="user-a"))
    trace_store.record(make_trace("task-a2", user_id="user-a"))
    trace_store.record(make_trace("task-b1", user_id="user-b"))
    response = client.get("/traces", headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["limit"] == 20
    assert body["count"] == 2
    assert {t["task_id"] for t in body["traces"]} == {"task-a1", "task-a2"}
    assert all(t["user_id"] == "user-a" for t in body["traces"])


def test_own_traces_client_params_ignored():
    client, _, trace_store, _ = build_client()
    trace_store.record(make_trace("task-a1", user_id="user-a"))
    trace_store.record(make_trace("task-b1", user_id="user-b"))
    response = client.get(
        "/traces", params={"user_id": "user-b", "limit": 1}, headers=AUTH_A
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["limit"] == 20
    assert body["count"] == 1
    assert body["traces"][0]["task_id"] == "task-a1"


def test_own_traces_truncates_at_20():
    client, _, trace_store, _ = build_client()
    for index in range(25):
        trace_store.record(
            make_trace(
                f"task-{index:02d}",
                user_id="user-a",
                created_at=f"2026-12-13T10:{index:02d}:00+00:00",
            )
        )
    response = client.get("/traces", headers=AUTH_A)
    body = response.json()
    assert body["limit"] == 20
    assert body["count"] == 20
    assert body["traces"][0]["task_id"] == "task-24"


def test_own_traces_no_auth_and_missing_sub_401_store_not_read():
    client, _, _, _ = build_client(trace_store=ExplodingTraceStore())
    assert client.get("/traces").status_code == 401
    assert client.get("/traces", headers=AUTH_NOSUB).status_code == 401
    assert client.get("/traces", headers=AUTH_EMPTY_SUB).status_code == 401
    closed_client, _, _, _ = build_client(
        trace_store=ExplodingTraceStore(), verify_fn=None
    )
    assert closed_client.get("/traces", headers=AUTH_A).status_code == 401


def test_own_traces_exploding_store_generic_500_no_leak_and_audit(caplog):
    client, _, _, _ = build_client(trace_store=ExplodingTraceStore())
    with caplog.at_level(logging.INFO, logger="buyer_api.traces"):
        response = client.get("/traces", headers=AUTH_A)
    assert response.status_code == 500
    assert response.json() == {"detail": "Trace service unavailable"}
    assert "trace-boom-secret" not in response.text
    assert "trace-boom-secret" not in caplog.text
    assert "user-a" not in caplog.text
    assert "failed" in caplog.text


def test_own_traces_ok_audit_actor_equals_filter(caplog):
    client, _, trace_store, _ = build_client()
    trace_store.record(make_trace("task-a1", user_id="user-a"))
    with caplog.at_level(logging.INFO, logger="buyer_api.traces"):
        response = client.get("/traces", headers=AUTH_A)
    assert response.status_code == 200, response.text
    print_a = hashlib.sha256(b"user-a").hexdigest()[:12]
    assert (
        f"trace access actor={print_a} filter={print_a} outcome=ok count=1"
        in caplog.text
    )
    assert "user-a" not in caplog.text


def test_own_traces_non_admin_200():
    client, _, trace_store, _ = build_client()
    trace_store.record(make_trace("task-a1", user_id="user-a"))
    # user-a carries no Admins group; own route has no admin gate.
    response = client.get("/traces", headers=AUTH_A)
    assert response.status_code == 200, response.text


# ---------------------------------------------------------------------------
# §D-D session filter: GET /traces?session_id= — owner AND exact session;
# legacy (no session_id key) included unfiltered, excluded filtered.
# ---------------------------------------------------------------------------
def _session_trace(task_id, user_id, session_id, created_at):
    trace = make_trace(task_id, user_id=user_id, created_at=created_at)
    if session_id is not None:
        trace["session_id"] = session_id
    return trace


def _seed_session_filter_matrix(trace_store):
    trace_store.record(
        _session_trace("task-s1-old", "user-a", "sess-1", "2026-12-13T10:00:00+00:00")
    )
    trace_store.record(
        _session_trace("task-s1-new", "user-a", "sess-1", "2026-12-13T11:00:00+00:00")
    )
    trace_store.record(
        _session_trace("task-s2", "user-a", "sess-2", "2026-12-13T12:00:00+00:00")
    )
    trace_store.record(
        _session_trace("task-legacy", "user-a", None, "2026-12-13T13:00:00+00:00")
    )
    # Other owner carrying the same session_id string must never leak.
    trace_store.record(
        _session_trace("task-other-s1", "user-b", "sess-1", "2026-12-13T14:00:00+00:00")
    )
    trace_store.record(
        _session_trace("task-b-own", "user-b", "sess-b1", "2026-12-13T15:00:00+00:00")
    )


def test_own_traces_session_filter_exact_session_newest_first():
    client, _, trace_store, _ = build_client()
    _seed_session_filter_matrix(trace_store)
    response = client.get("/traces", params={"session_id": "sess-1"}, headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["limit"] == 20
    assert body["count"] == 2
    assert [t["task_id"] for t in body["traces"]] == ["task-s1-new", "task-s1-old"]
    assert all(t["session_id"] == "sess-1" for t in body["traces"])
    assert all(t["user_id"] == "user-a" for t in body["traces"])


def test_own_traces_unfiltered_includes_legacy_excludes_other_owner():
    client, _, trace_store, _ = build_client()
    _seed_session_filter_matrix(trace_store)
    response = client.get("/traces", headers=AUTH_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 4
    assert [t["task_id"] for t in body["traces"]] == [
        "task-legacy",
        "task-s2",
        "task-s1-new",
        "task-s1-old",
    ]
    assert all(t["user_id"] == "user-a" for t in body["traces"])


def test_own_traces_session_filter_other_owner_and_unknown_are_empty_200():
    client, _, trace_store, _ = build_client()
    _seed_session_filter_matrix(trace_store)
    foreign = client.get("/traces", params={"session_id": "sess-b1"}, headers=AUTH_A)
    assert foreign.status_code == 200, foreign.text
    assert foreign.json()["count"] == 0
    assert foreign.json()["traces"] == []
    assert foreign.json()["user_id"] == "user-a"
    assert foreign.json()["limit"] == 20

    unknown = client.get(
        "/traces", params={"session_id": "sess-nope"}, headers=AUTH_A
    )
    assert unknown.status_code == 200, unknown.text
    assert unknown.json()["traces"] == []
    assert unknown.json()["count"] == 0


@pytest.mark.parametrize("blank", ["", "   "])
def test_own_traces_session_filter_blank_is_422(blank):
    client, _, trace_store, _ = build_client()
    _seed_session_filter_matrix(trace_store)
    response = client.get("/traces", params={"session_id": blank}, headers=AUTH_A)
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": "Invalid session_id"}


def test_own_traces_session_filter_ignores_client_user_id_and_limit():
    client, _, trace_store, _ = build_client()
    _seed_session_filter_matrix(trace_store)
    response = client.get(
        "/traces",
        params={"session_id": "sess-1", "user_id": "user-b", "limit": 1},
        headers=AUTH_A,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user_id"] == "user-a"
    assert body["limit"] == 20
    assert body["count"] == 2
    assert [t["task_id"] for t in body["traces"]] == ["task-s1-new", "task-s1-old"]
