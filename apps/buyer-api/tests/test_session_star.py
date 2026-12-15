"""Session star/favorite tests (Plan 80 §B.7.8).

Reuses the test_session_reads client/seed helpers and the
test_session_store Dynamo fake; no new harness. PATCH own-scope,
foreign==nonexistent 404, strict-bool 422s, starred-first order,
and Dynamo roundtrip incl. a turn-style second save preserving the
toggle.
"""

import threading
from decimal import Decimal

import pytest
from test_chat import AUTH_A, AUTH_B
from test_session_reads import AUTH_NOSUB, build_client, seed_session
from test_session_store import FakeSessionTable, ScriptedSaveStore

from buyer_api.stores import (
    DynamoSessionStore,
    InMemorySessionStore,
    SessionRecord,
    SessionVersionConflict,
    _session_copy,
    _session_from_item,
)


def _base_item(**overrides):
    item = {
        "pk": "SESSION#sess-1",
        "sk": "SESSION",
        "schema_version": Decimal(1),
        "session_id": "sess-1",
        "owner_sub": "user-a",
        "version": Decimal(0),
        "created_at": "2026-12-14T09:00:00+00:00",
        "updated_at": "2026-12-14T10:00:00+00:00",
    }
    item.update(overrides)
    return item


def test_record_default_starred_false():
    assert SessionRecord(owner_sub="user-a").starred is False


@pytest.mark.parametrize(
    "stored,expected",
    [
        (None, False),  # sentinel below: key absent
        (True, True),
        (False, False),
        (1, False),
        (Decimal(1), False),
        ("yes", False),
    ],
)
def test_session_from_item_starred_coercion(stored, expected):
    item = _base_item()
    if stored is not None or expected is True:
        item["starred"] = stored
    # Absent key (first param) must read False, never raise.
    assert _session_from_item(item, "sess-1").starred is expected


@pytest.mark.parametrize("starred", [True, False])
def test_session_copy_starred_exact(starred):
    lock = threading.Lock()
    source = SessionRecord(
        owner_sub="user-a",
        session_id="sess-1",
        agent_state={"product_id": None, "locked_store": None, "coupon_code": None},
        history=[{"role": "user", "content": "oi"}],
        version=4,
        created_at="2026-12-14T09:00:00+00:00",
        updated_at="2026-12-14T10:00:00+00:00",
        title="star-title",
        starred=starred,
    )
    copied = _session_copy(source, lock)
    assert copied.starred is starred
    assert type(copied.starred) is bool
    assert copied.owner_sub == "user-a"
    assert copied.session_id == "sess-1"
    assert copied.version == 4
    assert copied.created_at == "2026-12-14T09:00:00+00:00"
    assert copied.updated_at == "2026-12-14T10:00:00+00:00"
    assert copied.title == "star-title"
    assert copied.lock is lock
    # Version/updated_at overrides must not disturb the copied flag.
    overridden = _session_copy(source, lock, version=9, updated_at="2027-01-01T00:00:00+00:00")
    assert overridden.starred is starred
    assert overridden.version == 9
    assert overridden.updated_at == "2027-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "stored,expected",
    [
        (0, False),
        ("true", False),
        ("", False),
        ([True], False),
        ({"v": True}, False),
    ],
)
def test_session_from_item_starred_nonbool_variants(stored, expected):
    item = _base_item(starred=stored)
    record = _session_from_item(item, "sess-1")
    assert record.starred is expected
    assert type(record.starred) is bool


def test_session_from_item_starred_explicit_none_is_false():
    item = _base_item(starred=None)
    record = _session_from_item(item, "sess-1")
    assert record.starred is False
    assert type(record.starred) is bool


def test_inmemory_roundtrip_toggle_and_copy_carries_starred():
    store = InMemorySessionStore()
    record = store.create("user-a")
    assert record.starred is False
    record.starred = True
    store.save(record)
    assert store.get(record.session_id).starred is True
    listed = store.list_by_owner("user-a", limit=10)
    assert listed[0].starred is True


def test_dynamo_roundtrip_turn_writeback_preserves_starred():
    table = FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    assert record.starred is False
    assert store.get(record.session_id).starred is False
    item = table.items[(f"SESSION#{record.session_id}", "SESSION")]
    assert item["starred"] is False

    fetched = store.get(record.session_id)
    fetched.starred = True
    store.save(fetched)
    assert store.get(record.session_id).starred is True

    # Turn-style write-back: fresh copy, append history, save again.
    again = store.get(record.session_id)
    again.history.append({"role": "user", "content": "oi"})
    store.save(again)
    assert store.get(record.session_id).starred is True
    item = table.items[(f"SESSION#{record.session_id}", "SESSION")]
    assert item["starred"] is True


def test_patch_own_true_then_false_and_list_exposes_starred():
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-1", [])
    seed_session(
        store, "user-a", "sess-2", [], updated_at="2026-12-14T11:00:00+00:00"
    )

    starred = client.patch(
        "/sessions/sess-1", json={"starred": True}, headers=AUTH_A
    )
    assert starred.status_code == 200, starred.text
    assert starred.json()["starred"] is True
    assert starred.json()["session_id"] == "sess-1"

    listing = client.get("/sessions", headers=AUTH_A)
    assert [s["session_id"] for s in listing.json()["sessions"]] == [
        "sess-1",
        "sess-2",
    ]
    assert listing.json()["sessions"][0]["starred"] is True
    assert listing.json()["sessions"][1]["starred"] is False

    unstarred = client.patch(
        "/sessions/sess-1", json={"starred": False}, headers=AUTH_A
    )
    assert unstarred.status_code == 200, unstarred.text
    assert unstarred.json()["starred"] is False
    listing = client.get("/sessions", headers=AUTH_A)
    # Unstarred again; the save bumped sess-1's updated_at (documented
    # §B.7.8 side effect), so it stays first within the unstarred group.
    assert [s["session_id"] for s in listing.json()["sessions"]] == [
        "sess-1",
        "sess-2",
    ]
    assert [s["starred"] for s in listing.json()["sessions"]] == [False, False]


def test_patch_foreign_and_nonexistent_identical_404():
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-own", [])
    foreign = client.patch(
        "/sessions/sess-own", json={"starred": True}, headers=AUTH_B
    )
    nonexistent = client.patch(
        "/sessions/sess-nope", json={"starred": True}, headers=AUTH_A
    )
    assert foreign.status_code == 404
    assert nonexistent.status_code == 404
    assert foreign.json() == nonexistent.json()
    assert foreign.json() == {"detail": "Session not found"}
    # Foreign toggle must not have persisted.
    assert store.get("sess-own").starred is False


def test_patch_no_auth_and_missing_sub_401():
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-1", [])
    assert (
        client.patch("/sessions/sess-1", json={"starred": True}).status_code
        == 401
    )
    assert (
        client.patch(
            "/sessions/sess-1", json={"starred": True}, headers=AUTH_NOSUB
        ).status_code
        == 401
    )
    assert store.get("sess-1").starred is False


@pytest.mark.parametrize(
    "body", [{}, {"starred": "yes"}, {"starred": 1}, {"starred": "true"}]
)
def test_patch_missing_or_nonbool_starred_422(body):
    client, store, _, _ = build_client()
    seed_session(store, "user-a", "sess-1", [])
    response = client.patch("/sessions/sess-1", json=body, headers=AUTH_A)
    assert response.status_code == 422, response.text
    assert store.get("sess-1").starred is False


def test_sessions_order_starred_first_updated_desc_id_tiebreak():
    client, store, _, _ = build_client()
    tie = "2026-12-14T10:00:00+00:00"
    star_a = seed_session(store, "user-a", "sess-star-a", [], updated_at=tie)
    star_b = seed_session(store, "user-a", "sess-star-b", [], updated_at=tie)
    star_c = seed_session(
        store, "user-a", "sess-star-c", [], updated_at="2026-12-14T09:00:00+00:00"
    )
    seed_session(
        store, "user-a", "sess-new-unstarred", [], updated_at="2026-12-14T12:00:00+00:00"
    )
    for record in (star_a, star_b, star_c):
        record.starred = True
    response = client.get("/sessions", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert [s["session_id"] for s in response.json()["sessions"]] == [
        "sess-star-b",
        "sess-star-a",
        "sess-star-c",
        "sess-new-unstarred",
    ]
    assert [s["starred"] for s in response.json()["sessions"]] == [
        True,
        True,
        True,
        False,
    ]


def test_session_detail_has_no_starred_key():
    client, store, _, _ = build_client()
    record = seed_session(store, "user-a", "sess-1", [])
    record.starred = True
    response = client.get("/sessions/sess-1", headers=AUTH_A)
    assert response.status_code == 200, response.text
    assert "starred" not in response.json()


def test_patch_conflict_retry_succeeds_within_three_attempts():
    inner = InMemorySessionStore()
    seed_session(inner, "user-a", "sess-1", [])
    flaky = ScriptedSaveStore(
        inner,
        [SessionVersionConflict("conflict-secret") for _ in range(2)],
    )
    client, _, _, _ = build_client(session_store=flaky)
    response = client.patch(
        "/sessions/sess-1", json={"starred": True}, headers=AUTH_A
    )
    assert response.status_code == 200, response.text
    assert response.json()["starred"] is True
    assert flaky.save_calls == 3
    assert inner.get("sess-1").starred is True


def test_patch_conflict_exhausted_generic_500_no_leak():
    inner = InMemorySessionStore()
    seed_session(inner, "user-a", "sess-1", [])
    flaky = ScriptedSaveStore(
        inner,
        [SessionVersionConflict("conflict-secret") for _ in range(99)],
    )
    client, _, _, _ = build_client(session_store=flaky)
    response = client.patch(
        "/sessions/sess-1", json={"starred": True}, headers=AUTH_A
    )
    assert response.status_code == 500, response.text
    assert response.json() == {"detail": "Session unavailable"}
    assert "conflict-secret" not in response.text
    assert flaky.save_calls == 3
