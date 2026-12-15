"""Root mirror pins for the traces session filter (slice-traces-session-filter).

Store-level killers for the ``_matches_scope`` session mutants and the
session_id forwarding drops in ``InMemoryTraceStore.list_traces``,
``_trace_from_dynamo_item``, ``_collect_scan_page``, and
``DynamoTraceStore.list_traces``. The buyer-api HTTP-level legs live in
apps/buyer-api/tests/test_session_reads.py / test_admin_traces.py; the
mutmut runner collects root ``tests/`` only, so the deterministic
store listings are mirrored here over the same public seams. Fake
Dynamo table only; no AWS, network, or LLM.
"""

from decimal import Decimal

from buyer_api.traces import DynamoTraceStore, InMemoryTraceStore

OWN = "user-own"
OTHER = "user-other"
SESS_1 = "sess-1"
SESS_2 = "sess-2"


def make_record(task_id, user_id, session_id, created_at):
    """One trace record; ``session_id=None`` seeds the legacy no-key shape."""
    record = {
        "task_id": task_id,
        "user_id": user_id,
        "created_at": created_at,
        "status": "completed",
        "cap_usdc": 0.05,
        "spend_total_usdc": 0.01,
        "commits": [],
        "blocked": [],
        "tool_calls": [],
    }
    if session_id is not None:
        record["session_id"] = session_id
    return record


def seed_matrix():
    """(task_id, user_id, session_id-or-None, created_at) rows, oldest first."""
    return [
        ("task-own-s1", OWN, SESS_1, "2026-12-13T10:00:00+00:00"),
        ("task-own-s2", OWN, SESS_2, "2026-12-13T11:00:00+00:00"),
        ("task-own-legacy", OWN, None, "2026-12-13T12:00:00+00:00"),
        ("task-other-s1", OTHER, SESS_1, "2026-12-13T13:00:00+00:00"),
    ]


def task_ids(traces):
    return [trace["task_id"] for trace in traces]


def assert_session_listings(list_traces):
    """The three exact listings every store backend must agree on."""
    filtered = list_traces(user_id=OWN, limit=20, session_id=SESS_1)
    assert task_ids(filtered) == ["task-own-s1"]
    assert filtered[0]["session_id"] == SESS_1
    assert filtered[0]["user_id"] == OWN

    unfiltered = list_traces(user_id=OWN, limit=20)
    assert task_ids(unfiltered) == [
        "task-own-legacy",
        "task-own-s2",
        "task-own-s1",
    ]
    assert all(trace["user_id"] == OWN for trace in unfiltered)
    # Legacy row: present unfiltered, and still keyless.
    assert "session_id" not in unfiltered[0]
    assert unfiltered[1]["session_id"] == SESS_2
    assert unfiltered[2]["session_id"] == SESS_1

    session_only = list_traces(user_id=None, limit=20, session_id=SESS_1)
    assert task_ids(session_only) == ["task-other-s1", "task-own-s1"]
    assert all(trace["session_id"] == SESS_1 for trace in session_only)


def test_inmemory_session_filter_listings_exact():
    store = InMemoryTraceStore()
    for task_id, user_id, session_id, created_at in seed_matrix():
        store.record(make_record(task_id, user_id, session_id, created_at))
    assert_session_listings(store.list_traces)


# ---------------------------------------------------------------------------
# DynamoTraceStore against a scripted fake table (one scan page).
# ---------------------------------------------------------------------------
class FakeTable:
    """Scripted scan pages; records put/scan calls."""

    def __init__(self, pages=None):
        self.put_calls = []
        self.scan_calls = []
        self.pages = list(pages or [])

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        return {}

    def scan(self, **kwargs):
        self.scan_calls.append(kwargs)
        if self.pages:
            return self.pages.pop(0)
        return {"Items": []}


def make_item(task_id, user_id, session_id, created_at):
    item = {
        "pk": f"TASK#{task_id}",
        "sk": "TRACE",
        "task_id": task_id,
        "user_id": user_id,
        "created_at": created_at,
        "status": "completed",
        "cap_usdc": Decimal("0.05"),
        "spend_total_usdc": Decimal("0.01"),
        "commits": [],
        "blocked": [],
        "tool_calls": [],
    }
    if session_id is not None:
        item["session_id"] = session_id
    return item


def make_dynamo_store():
    items = [
        make_item(task_id, user_id, session_id, created_at)
        for task_id, user_id, session_id, created_at in seed_matrix()
    ]
    # Non-TRACE row (ledger shape) must be filtered out by the read path.
    items.append(
        {"pk": "TASK#task-ledger", "sk": "LEDGER", "cap_usdc": Decimal(1)}
    )
    table = FakeTable(pages=[{"Items": items}])
    return DynamoTraceStore(table), table


def test_dynamo_session_filter_listings_exact():
    # Fresh store per listing: the fake table serves one scripted page.
    filtered_store, filtered_table = make_dynamo_store()
    filtered = filtered_store.list_traces(
        user_id=OWN, limit=20, session_id=SESS_1
    )
    assert task_ids(filtered) == ["task-own-s1"]
    assert filtered[0]["session_id"] == SESS_1
    assert filtered[0]["user_id"] == OWN
    assert filtered_table.scan_calls == [{}]

    unfiltered_store, _ = make_dynamo_store()
    unfiltered = unfiltered_store.list_traces(user_id=OWN, limit=20)
    assert task_ids(unfiltered) == [
        "task-own-legacy",
        "task-own-s2",
        "task-own-s1",
    ]
    assert all(trace["user_id"] == OWN for trace in unfiltered)
    assert "session_id" not in unfiltered[0]
    assert unfiltered[1]["session_id"] == SESS_2
    assert unfiltered[2]["session_id"] == SESS_1

    session_only_store, _ = make_dynamo_store()
    session_only = session_only_store.list_traces(
        user_id=None, limit=20, session_id=SESS_1
    )
    assert task_ids(session_only) == ["task-other-s1", "task-own-s1"]
    assert all(trace["session_id"] == SESS_1 for trace in session_only)
