"""A2 context lock-on-read, context line, budget prompts, session naming.

Plan 77 §12 (A2-01..A2-17): detail success locks draft keys in agent
state (never the commit trio), every no-lock payload class leaves a
prior draft untouched, search never locks, commit/clear semantics,
the per-turn context line formats, the two budget prompt bullets,
and stored session titles syncing on ``save()`` with stored-wins
read precedence (Plan 69 derived fallback preserved).
"""

import copy
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest
from conftest import TASK_ID, make_stack
from driver import FakeAgentState
from fastapi.testclient import TestClient
from test_chat import AUTH_A, fake_verify

from buyer_api.agent import build_agent
from buyer_api.hooks import TOOL_PRICES_USDC
from buyer_api.main import _session_summary, create_app
from buyer_api.paid import SellerTimeoutError
from buyer_api.stores import (
    DynamoSessionStore,
    InMemorySessionStore,
    InMemorySettingsStore,
    SessionRecord,
    _session_copy,
)
from buyer_api.tools import PaidTools, clear_product_lock, commit_offer
from buyer_api.turn_runner import TurnOutcome, _commits_from_agent_state
from buyer_api.worker import ChatTaskWorker
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import OrderCommit

BODY = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "prices_by_store": {"china_store": 175.14, "libre_store": 182.01},
    "weight_kg": 0.3,
    "category": "electronics",
}
SENTINEL_DRAFT = {
    "draft_product_id": "old-id",
    "draft_store": "old_store",
    "draft_product_name": "Old Name",
}
TRIO_SENTINEL = {
    "product_id": "keep-pid",
    "locked_store": "keep_store",
    "coupon_code": "KEEP",
}
PT_LINE = "- Always answer the user in Portuguese, never in English."
SESSION_UPDATE = (
    "SET agent_state = :as, history = :hist, title = :title, starred = :starred, "
    "version = :newv, updated_at = :ts"
)


class _Transport:
    """Scripted transport: one canned response per call, or always raises."""

    def __init__(self, responses=None, exc=None):
        self._responses = list(responses or [])
        self._exc = exc
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self._exc is not None:
            raise self._exc
        return self._responses.pop(0)


class _RecordingExecutor:
    def __init__(self, transport="__missing__"):
        self.execute_calls = []
        if transport != "__missing__":
            self.transport = transport

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


def _paid(transport):
    executor = _RecordingExecutor(transport)
    return PaidTools(executor), executor


def _wrapper(paid):
    return paid.model_tools()["product_catalog"]


def _ok(body=None):
    return SimpleNamespace(
        status_code=200, json_body=copy.deepcopy(BODY) if body is None else body
    )


def _ctx(state):
    return SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-a2"},
        agent=SimpleNamespace(state=state),
    )


def _seeded_state():
    return FakeAgentState({**SENTINEL_DRAFT, **TRIO_SENTINEL})


def _assert_draft(state, product_id, store, name):
    assert state.get("draft_product_id") == product_id
    assert state.get("draft_store") == store
    assert state.get("draft_product_name") == name


def _assert_draft_sentinel(state):
    _assert_draft(state, "old-id", "old_store", "Old Name")
    assert state.get("product_id") == "keep-pid"
    assert state.get("locked_store") == "keep_store"
    assert state.get("coupon_code") == "KEEP"


# ---------------------------------------------------------------------------
# A2-01..A2-06: lock-on-read branches
# ---------------------------------------------------------------------------
def test_detail_success_unfiltered_locks_draft_trio_untouched_no_spend():
    transport = _Transport(responses=[_ok()])
    paid, executor = _paid(transport)
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz")

    assert result == BODY
    _assert_draft(state, "fone-xyz", None, "Fone XYZ")
    assert state.get("product_id") == "keep-pid"
    assert state.get("locked_store") == "keep_store"
    assert state.get("coupon_code") == "KEEP"
    assert executor.execute_calls == []
    assert "product_catalog" not in TOOL_PRICES_USDC


def test_detail_success_filtered_locks_store_then_unfiltered_clears_it():
    transport = _Transport(responses=[_ok(), _ok()])
    paid, _executor = _paid(transport)
    state = _seeded_state()
    wrapper = _wrapper(paid)

    filtered = wrapper(
        tool_context=_ctx(state), product_id="fone-xyz", store="libre_store"
    )
    assert filtered["prices_by_store"] == {"libre_store": 182.01}
    _assert_draft(state, "fone-xyz", "libre_store", "Fone XYZ")

    unfiltered = wrapper(tool_context=_ctx(state), product_id="fone-xyz")
    assert unfiltered == BODY
    _assert_draft(state, "fone-xyz", None, "Fone XYZ")
    assert state.get("product_id") == "keep-pid"


def test_detail_relock_replaces_wholesale_without_clear_first():
    second_body = {
        "product_id": "fone-abc",
        "prices_by_store": {"mara_stores": 10.0},
    }
    transport = _Transport(responses=[_ok(), _ok(second_body)])
    paid, _executor = _paid(transport)
    state = FakeAgentState()
    wrapper = _wrapper(paid)

    wrapper(tool_context=_ctx(state), product_id="fone-xyz", store="libre_store")
    _assert_draft(state, "fone-xyz", "libre_store", "Fone XYZ")

    wrapper(tool_context=_ctx(state), product_id="fone-abc", store="mara_stores")
    _assert_draft(state, "fone-abc", "mara_stores", None)


def test_detail_lock_strips_product_name():
    body = {**BODY, "name": "  Fone XYZ  "}
    transport = _Transport(responses=[_ok(body)])
    paid, _executor = _paid(transport)
    state = FakeAgentState()

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz")

    assert result["name"] == "  Fone XYZ  "
    _assert_draft(state, "fone-xyz", None, "Fone XYZ")


@pytest.mark.parametrize(
    "name_value",
    ["__missing__", "", "   ", None, 123, ["Fone XYZ"]],
)
def test_detail_success_without_usable_name_locks_with_none_name(name_value):
    body = {
        "product_id": "fone-xyz",
        "prices_by_store": {"libre_store": 182.01},
    }
    if name_value != "__missing__":
        body["name"] = name_value
    transport = _Transport(responses=[_ok(body)])
    paid, _executor = _paid(transport)
    state = _seeded_state()

    _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz")

    assert state.get("draft_product_id") == "fone-xyz"
    assert state.get("draft_store") is None
    assert "draft_product_name" in state.as_dict()
    assert state.get("draft_product_name") is None


def _no_lock_cases():
    def with_transport(response=None, exc=None):
        return _paid(_Transport(responses=[response] if response else [], exc=exc))

    return {
        "not_found": (
            lambda: with_transport(
                SimpleNamespace(status_code=404, json_body={"detail": "nope"})
            ),
            {"product_id": "nope"},
            {"error": "not_found", "product_id": "nope", "status": 404},
        ),
        "not_found_with_store": (
            lambda: with_transport(
                SimpleNamespace(status_code=404, json_body={"detail": "nope"})
            ),
            {"product_id": "nope", "store": "libre_store"},
            {"error": "not_found", "product_id": "nope", "status": 404},
        ),
        "store_not_found": (
            lambda: with_transport(_ok()),
            {"product_id": "fone-xyz", "store": "unknown_store"},
            {
                "error": "store_not_found",
                "product_id": "fone-xyz",
                "store": "unknown_store",
                "available_stores": ["china_store", "libre_store"],
            },
        ),
        "store_not_found_empty_prices": (
            lambda: with_transport(_ok({**BODY, "prices_by_store": {}})),
            {"product_id": "fone-xyz", "store": "libre_store"},
            {
                "error": "store_not_found",
                "product_id": "fone-xyz",
                "store": "libre_store",
                "available_stores": [],
            },
        ),
        "validation_product_id": (
            lambda: with_transport(_ok()),
            {"product_id": "   "},
            {"error": "validation_error", "field": "product_id"},
        ),
        "validation_store": (
            lambda: with_transport(_ok()),
            {"product_id": "fone-xyz", "store": " "},
            {"error": "validation_error", "field": "store"},
        ),
        "catalog_unavailable": (
            lambda: _paid("__missing__"),
            {"product_id": "fone-xyz"},
            {"error": "catalog_unavailable", "product_id": "fone-xyz"},
        ),
        "timeout": (
            lambda: with_transport(exc=SellerTimeoutError("slow")),
            {"product_id": "fone-xyz", "store": "libre_store"},
            {
                "blocked": "timeout",
                "tool": "product_catalog",
                "product_id": "fone-xyz",
            },
        ),
        "unexpected_status_500": (
            lambda: with_transport(
                SimpleNamespace(status_code=500, json_body={"x": 1})
            ),
            {"product_id": "fone-abc"},
            {
                "error": "unexpected_status_500",
                "product_id": "fone-abc",
                "status": 500,
            },
        ),
        "unexpected_status_500_with_store": (
            lambda: with_transport(
                SimpleNamespace(status_code=500, json_body={"x": 1})
            ),
            {"product_id": "fone-abc", "store": "libre_store"},
            {
                "error": "unexpected_status_500",
                "product_id": "fone-abc",
                "status": 500,
            },
        ),
        "non_dict_result": (
            lambda: with_transport(_ok(["unexpected"])),
            {"product_id": "fone-xyz", "store": "libre_store"},
            ["unexpected"],
        ),
        "store_with_non_dict_prices": (
            lambda: with_transport(_ok({**BODY, "prices_by_store": "n/a"})),
            {"product_id": "fone-xyz", "store": "libre_store"},
            {**BODY, "prices_by_store": "n/a"},
        ),
        "store_with_missing_prices": (
            lambda: with_transport(
                _ok({"product_id": "fone-xyz", "name": "Fone XYZ"})
            ),
            {"product_id": "fone-xyz", "store": "libre_store"},
            {"product_id": "fone-xyz", "name": "Fone XYZ"},
        ),
        "no_store_no_prices_no_name": (
            lambda: with_transport(_ok({})),
            {"product_id": "fone-xyz"},
            {},
        ),
        "no_store_no_prices_blank_name": (
            lambda: with_transport(_ok({"name": "   "})),
            {"product_id": "fone-xyz"},
            {"name": "   "},
        ),
        "no_store_non_dict_prices_nonstring_name": (
            lambda: with_transport(_ok({"name": 123, "prices_by_store": "n/a"})),
            {"product_id": "fone-xyz"},
            {"name": 123, "prices_by_store": "n/a"},
        ),
    }


@pytest.mark.parametrize("case", sorted(_no_lock_cases()))
def test_no_lock_payloads_leave_prior_draft_unchanged(case):
    build, kwargs, expected = _no_lock_cases()[case]
    paid, executor = build()
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), **kwargs)

    assert result == expected
    _assert_draft_sentinel(state)
    assert executor.execute_calls == []


def test_no_store_missing_prices_with_name_locks_by_name_clause():
    body = {"product_id": "fone-xyz", "name": "Fone XYZ"}
    transport = _Transport(responses=[_ok(body)])
    paid, _executor = _paid(transport)
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz")

    assert result == body
    _assert_draft(state, "fone-xyz", None, "Fone XYZ")


@pytest.mark.parametrize(
    ("extra", "kwargs"),
    [
        ({"error": "weird"}, {}),
        ({"error": "weird"}, {"store": "libre_store"}),
        ({"blocked": "timeout"}, {}),
        ({"blocked": "timeout"}, {"store": "libre_store"}),
    ],
)
def test_error_or_blocked_lockable_body_never_locks(extra, kwargs):
    # Hardender killers: a 200 body that would lock by prices/name but
    # carries the error/blocked guard key must leave the draft intact.
    body = {**BODY, **extra}
    transport = _Transport(responses=[_ok(body)])
    paid, executor = _paid(transport)
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz", **kwargs)

    if kwargs:
        assert result["prices_by_store"] == {"libre_store": 182.01}
    else:
        assert result == body
    _assert_draft_sentinel(state)
    assert executor.execute_calls == []


def _search_ok(items):
    return SimpleNamespace(
        status_code=200, json_body={"products": items, "count": 999}
    )


SEARCH_BODY_ITEM = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "stores": ["libre_store", "china_store"],
    "prices_by_store": {"china_store": 175.14},
}


def test_search_success_never_locks_or_clears_existing_draft():
    transport = _Transport(responses=[_search_ok([dict(SEARCH_BODY_ITEM)])])
    paid, executor = _paid(transport)
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), name="fone")

    assert result["count"] == 1
    _assert_draft_sentinel(state)
    assert executor.execute_calls == []


def test_search_without_draft_adds_no_draft_keys():
    transport = _Transport(responses=[_search_ok([dict(SEARCH_BODY_ITEM)])])
    paid, _executor = _paid(transport)
    state = FakeAgentState()

    _wrapper(paid)(tool_context=_ctx(state), brand="XYZ")

    assert state.as_dict() == {}


def test_search_timeout_never_clears_existing_draft():
    transport = _Transport(exc=SellerTimeoutError("slow"))
    paid, _executor = _paid(transport)
    state = _seeded_state()

    result = _wrapper(paid)(tool_context=_ctx(state), name="fone")

    assert result == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "name": "fone",
        "brand": None,
        "category": None,
    }
    _assert_draft_sentinel(state)


# ---------------------------------------------------------------------------
# A2-07: commit clears draft; clear clears draft+trio
# ---------------------------------------------------------------------------
def test_commit_overwrites_trio_and_clears_all_draft_keys():
    state = _seeded_state()
    commit_offer(
        _ctx(state),
        OrderCommit(
            store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
        ),
    )
    assert state.get("product_id") == "fone-xyz"
    assert state.get("locked_store") == "libre_store"
    assert state.get("coupon_code") == "PRIMEIRA30"
    _assert_draft(state, None, None, None)


def test_clear_clears_draft_and_trio_but_keeps_other_state():
    state = FakeAgentState(
        {**SENTINEL_DRAFT, **TRIO_SENTINEL, "history": ["turn-1"]}
    )
    clear_product_lock(_ctx(state))
    _assert_draft(state, None, None, None)
    assert state.get("product_id") is None
    assert state.get("locked_store") is None
    assert state.get("coupon_code") is None
    assert state.get("history") == ["turn-1"]


# ---------------------------------------------------------------------------
# Bare contexts + mapping fallback + real-stack zero spend
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "ctx",
    [
        SimpleNamespace(
            invocation_state={"task_id": TASK_ID}, tool_use={"toolUseId": "tu"}
        ),
        SimpleNamespace(
            invocation_state={"task_id": TASK_ID},
            tool_use={"toolUseId": "tu"},
            agent=None,
        ),
        SimpleNamespace(
            invocation_state={"task_id": TASK_ID},
            tool_use={"toolUseId": "tu"},
            agent=SimpleNamespace(),
        ),
        SimpleNamespace(
            invocation_state={"task_id": TASK_ID},
            tool_use={"toolUseId": "tu"},
            agent=SimpleNamespace(state=None),
        ),
    ],
)
def test_detail_lock_skipped_silently_without_agent_state(ctx):
    transport = _Transport(responses=[_ok()])
    paid, _executor = _paid(transport)

    result = _wrapper(paid)(tool_context=ctx, product_id="fone-xyz")

    assert result == BODY


def test_detail_lock_uses_mapping_assignment_for_plain_dict_state():
    transport = _Transport(responses=[_ok()])
    paid, _executor = _paid(transport)
    backing = dict(TRIO_SENTINEL)

    result = _wrapper(paid)(
        tool_context=_ctx(backing), product_id="fone-xyz", store="china_store"
    )

    assert result["prices_by_store"] == {"china_store": 175.14}
    assert backing["draft_product_id"] == "fone-xyz"
    assert backing["draft_store"] == "china_store"
    assert backing["draft_product_name"] == "Fone XYZ"
    assert backing["product_id"] == "keep-pid"
    assert backing["locked_store"] == "keep_store"


def test_detail_lock_real_stack_never_spends_and_yields_no_commit():
    stack = make_stack()
    execute_calls = []
    original = stack.executor.execute

    def spy(*args, **kwargs):
        execute_calls.append((args, kwargs))
        return original(*args, **kwargs)

    stack.executor.execute = spy
    state = FakeAgentState()

    result = _wrapper(stack.tools)(
        tool_context=_ctx(state), product_id="fone-xyz", store="libre_store"
    )

    assert result["prices_by_store"] == {"libre_store": 182.01}
    _assert_draft(state, "fone-xyz", "libre_store", "Fone XYZ")
    assert _commits_from_agent_state(state.as_dict()) == []
    assert execute_calls == []
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0


# ---------------------------------------------------------------------------
# A2-08: per-turn context line in build_agent
# ---------------------------------------------------------------------------
def _captured_prompt(monkeypatch, state):
    import strands

    captured = {}

    class _CapturingAgent:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    build_agent(
        object(),
        model=object(),
        profile="public_only",
        paid_tools=None,
        state=state,
    )
    return captured["system_prompt"]


@pytest.mark.parametrize(
    "state",
    [
        None,
        {},
        dict(TRIO_SENTINEL),
        {"draft_product_id": None},
        {"draft_product_id": ""},
        {"draft_product_id": "   "},
        {"draft_product_id": 123},
        {"draft_product_id": ["fone-xyz"]},
    ],
)
def test_context_line_absent_prompt_equals_system_prompt(monkeypatch, state):
    prompt = _captured_prompt(monkeypatch, state)
    assert prompt == SYSTEM_PROMPT


@pytest.mark.parametrize(
    ("state", "expected_line"),
    [
        ({"draft_product_id": "fone-xyz"}, "produto atual: fone-xyz"),
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": "Fone XYZ"},
            "produto atual: fone-xyz (Fone XYZ)",
        ),
        (
            {"draft_product_id": "fone-xyz", "draft_store": "libre_store"},
            "produto atual: fone-xyz — loja libre_store",
        ),
        (
            {
                "draft_product_id": "fone-xyz",
                "draft_product_name": "Fone XYZ",
                "draft_store": "libre_store",
            },
            "produto atual: fone-xyz (Fone XYZ) — loja libre_store",
        ),
    ],
)
def test_context_line_four_formats_before_portuguese_bullet(
    monkeypatch, state, expected_line
):
    prompt = _captured_prompt(monkeypatch, state)
    lines = [line for line in prompt.splitlines() if line.strip()]
    assert lines[-2] == expected_line
    assert lines[-1] == PT_LINE
    assert prompt.count("produto atual:") == 1
    head = SYSTEM_PROMPT.split(PT_LINE)[0]
    assert prompt.startswith(head)
    assert prompt.endswith(PT_LINE + "\n")


@pytest.mark.parametrize(
    ("state", "expected_line"),
    [
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": "", "draft_store": None},
            "produto atual: fone-xyz",
        ),
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": "   ", "draft_store": 123},
            "produto atual: fone-xyz",
        ),
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": 123, "draft_store": "libre_store"},
            "produto atual: fone-xyz — loja libre_store",
        ),
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": "Fone XYZ", "draft_store": ""},
            "produto atual: fone-xyz (Fone XYZ)",
        ),
    ],
)
def test_context_line_omits_empty_or_nonstring_segments(
    monkeypatch, state, expected_line
):
    prompt = _captured_prompt(monkeypatch, state)
    lines = [line for line in prompt.splitlines() if line.strip()]
    assert lines[-2] == expected_line
    assert "None" not in expected_line


def test_in_turn_draft_visible_in_next_turn_prompt(monkeypatch):
    backing: dict = {}
    before = _captured_prompt(monkeypatch, backing)
    assert before == SYSTEM_PROMPT

    transport = _Transport(responses=[_ok()])
    paid, _executor = _paid(transport)
    _wrapper(paid)(tool_context=_ctx(backing), product_id="fone-xyz")
    assert backing["draft_product_id"] == "fone-xyz"

    after = _captured_prompt(monkeypatch, backing)
    lines = [line for line in after.splitlines() if line.strip()]
    assert lines[-2] == "produto atual: fone-xyz (Fone XYZ)"
    assert lines[-1] == PT_LINE


# ---------------------------------------------------------------------------
# A2-09..A2-11: budget prompt bullets + unchanged prices
# ---------------------------------------------------------------------------
def _prompt_text():
    return " ".join(SYSTEM_PROMPT.split())


def test_budget_bullets_pinned_substrings():
    text = _prompt_text()
    assert "never call aggregator_coupons on that path" in text
    assert (
        "store_applicable_coupons for that store plus shipping_quotes only" in text
    )
    assert "call aggregator_coupons first" in text
    assert "reserve 0.02 USDC per finalist for shipping_quotes" in text
    assert (
        "label any ranking with an unverified or blocked term as partial, "
        "never as full" in text
    )


def test_budget_bullets_sit_before_portuguese_bullet_which_stays_last():
    text = _prompt_text()
    assert text.index("Spend the per-turn budget") < text.index(
        "Always answer the user in Portuguese"
    )
    assert (
        text.index("call aggregator_coupons first")
        < text.index("Always answer the user in Portuguese")
    )
    non_empty = [line for line in SYSTEM_PROMPT.splitlines() if line.strip()]
    assert non_empty[-1] == PT_LINE
    # CAT-18 pins survive the insertion untouched.
    assert "present ALL tied offers flagged as tied" in text
    assert "NEVER present a partial ranking as full" in text
    assert "Never include shipping or prices." in text
    assert "search first with name and/or brand" in text


def test_tool_prices_unchanged_exactly():
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }


# ---------------------------------------------------------------------------
# A2-12..A2-17: stored session title sync + precedence
# ---------------------------------------------------------------------------
def test_title_defaults_none_and_copy_carries_it():
    store = InMemorySessionStore()
    record = store.create("user-a")
    assert record.title is None
    assert SessionRecord(owner_sub="user-a").title is None

    record.title = "Fone XYZ"
    copied = _session_copy(record, threading.Lock())
    assert copied.title == "Fone XYZ"
    assert copied is not record
    drafted = store.get(record.session_id)
    assert drafted.title is None  # unsaved mutation never reaches the store


def test_save_sync_promotes_stripped_draft_name_inmemory():
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.agent_state["draft_product_name"] = "  Fone XYZ  "

    saved = store.save(record)

    assert saved.title == "Fone XYZ"
    assert record.title == "Fone XYZ"
    assert store.get(record.session_id).title == "Fone XYZ"


@pytest.mark.parametrize(
    "draft_name", ["__missing__", None, "", "   ", 123, ["Fone XYZ"]]
)
def test_save_sync_never_erases_title_without_usable_draft_name(draft_name):
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.title = "Keep Me"
    if draft_name != "__missing__":
        record.agent_state["draft_product_name"] = draft_name

    saved = store.save(record)

    assert saved.title == "Keep Me"
    assert store.get(record.session_id).title == "Keep Me"


def test_save_sync_relock_replaces_title_and_clear_keeps_it():
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.agent_state["draft_product_name"] = "Fone XYZ"
    store.save(record)
    assert store.get(record.session_id).title == "Fone XYZ"

    current = store.get(record.session_id)
    current.agent_state["draft_product_name"] = "Fone ABC"
    store.save(current)
    assert store.get(record.session_id).title == "Fone ABC"

    after_relock = store.get(record.session_id)
    fake = FakeAgentState(dict(after_relock.agent_state))
    clear_product_lock(_ctx(fake))
    after_relock.agent_state = fake.as_dict()
    store.save(after_relock)

    fetched = store.get(record.session_id)
    assert fetched.title == "Fone ABC"
    assert fetched.agent_state["draft_product_name"] is None


def test_commit_clearing_draft_does_not_erase_promoted_title():
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.agent_state["draft_product_name"] = "Fone XYZ"
    store.save(record)

    current = store.get(record.session_id)
    fake = FakeAgentState(dict(current.agent_state))
    commit_offer(
        _ctx(fake),
        OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code=None),
    )
    current.agent_state = fake.as_dict()
    store.save(current)

    fetched = store.get(record.session_id)
    assert fetched.title == "Fone XYZ"
    assert fetched.agent_state["product_id"] == "fone-xyz"
    assert fetched.agent_state["draft_product_name"] is None


class _FakeSessionTable:
    """Minimal task-ledger fake pinned to the A2 SESSION dialect."""

    def __init__(self):
        self.items = {}
        self.put_calls = []
        self.update_calls = []

    def seed(self, item):
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
        return {} if item is None else {"Item": copy.deepcopy(item)}

    def put_item(self, **kwargs):
        self.put_calls.append(copy.deepcopy(kwargs))
        item = kwargs["Item"]
        self.items[(item["pk"], item["sk"])] = copy.deepcopy(item)
        return {}

    def update_item(self, **kwargs):
        self.update_calls.append(copy.deepcopy(kwargs))
        assert kwargs.get("UpdateExpression") == SESSION_UPDATE
        assert kwargs.get("ConditionExpression") == "version = :oldv"
        values = kwargs["ExpressionAttributeValues"]
        item = self.items.get((kwargs["Key"]["pk"], kwargs["Key"]["sk"]))
        assert item is not None and item.get("version") == values[":oldv"]
        item["agent_state"] = copy.deepcopy(values[":as"])
        item["history"] = copy.deepcopy(values[":hist"])
        item["title"] = copy.deepcopy(values[":title"])
        item["starred"] = copy.deepcopy(values[":starred"])
        item["version"] = values[":newv"]
        item["updated_at"] = values[":ts"]
        return {"Attributes": copy.deepcopy(item)}


def test_dynamo_create_item_carries_title_schema_v1():
    table = _FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")

    item = table.put_calls[0]["Item"]
    assert "title" in item
    assert item["title"] is None
    assert item["schema_version"] == Decimal(1)
    assert record.title is None


def test_dynamo_save_update_carries_synced_title_roundtrip():
    table = _FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    record.agent_state["draft_product_name"] = "Fone XYZ"

    saved = store.save(record)

    update = table.update_calls[0]
    assert set(update["ExpressionAttributeValues"]) == {
        ":as",
        ":hist",
        ":title",
        ":starred",
        ":newv",
        ":oldv",
        ":ts",
    }
    assert update["ExpressionAttributeValues"][":title"] == "Fone XYZ"
    assert saved.title == "Fone XYZ"
    fetched = store.get(record.session_id)
    assert fetched.title == "Fone XYZ"
    assert fetched.version == 1


def test_dynamo_save_without_draft_name_keeps_existing_title():
    table = _FakeSessionTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    record.agent_state["draft_product_name"] = "Fone XYZ"
    store.save(record)

    current = store.get(record.session_id)
    current.agent_state["draft_product_name"] = None
    store.save(current)

    assert table.update_calls[-1]["ExpressionAttributeValues"][":title"] == "Fone XYZ"
    assert store.get(record.session_id).title == "Fone XYZ"


def test_dynamo_absent_title_old_items_tolerated():
    table = _FakeSessionTable()
    table.seed(
        {
            "pk": "SESSION#old-1",
            "sk": "SESSION",
            "session_id": "old-1",
            "owner_sub": "user-a",
        }
    )
    table.seed(
        {
            "pk": "SESSION#titled-1",
            "sk": "SESSION",
            "schema_version": Decimal(1),
            "session_id": "titled-1",
            "owner_sub": "user-a",
            "title": "Stored Name",
            "version": Decimal(3),
        }
    )
    store = DynamoSessionStore(table)

    assert store.get("old-1").title is None
    titled = store.get("titled-1")
    assert titled.title == "Stored Name"
    assert titled.version == 3


class _StubRunner:
    def __init__(self, during=None):
        self.during = during
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        if self.during is not None:
            self.during(request)
        return TurnOutcome(text="ok")


def _seeded_client(title, history, runner=None):
    store = InMemorySessionStore()
    record = SessionRecord(
        owner_sub="user-a",
        session_id="sess-title",
        title=title,
        history=history,
        created_at="2026-12-14T09:00:00+00:00",
        updated_at="2026-12-14T10:00:00+00:00",
    )
    store._by_id[record.session_id] = record
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        session_store=store,
        ledger=InMemoryLedger(),
        turn_runner=runner or _StubRunner(),
    )
    return TestClient(app, raise_server_exceptions=False), store


def test_summary_and_detail_stored_title_wins_over_derived():
    history = [{"role": "user", "content": "quero um fone"}]
    record = SessionRecord(
        owner_sub="user-a", session_id="s1", title="Fone XYZ", history=history
    )
    assert _session_summary(record)["title"] == "Fone XYZ"

    client, _store = _seeded_client("Fone XYZ", history)
    listed = client.get("/sessions", headers=AUTH_A)
    assert listed.status_code == 200, listed.text
    assert listed.json()["sessions"][0]["title"] == "Fone XYZ"
    detail = client.get("/sessions/sess-title", headers=AUTH_A)
    assert detail.status_code == 200, detail.text
    assert detail.json()["title"] == "Fone XYZ"


@pytest.mark.parametrize("stored", [None, "", "   "])
def test_summary_and_detail_fall_back_to_derived_title(stored):
    history = [{"role": "user", "content": "quero um fone"}]
    record = SessionRecord(
        owner_sub="user-a", session_id="s1", title=stored, history=history
    )
    assert _session_summary(record)["title"] == "quero um fone"

    client, _store = _seeded_client(stored, history)
    listed = client.get("/sessions", headers=AUTH_A)
    assert listed.json()["sessions"][0]["title"] == "quero um fone"
    detail = client.get("/sessions/sess-title", headers=AUTH_A)
    assert detail.json()["title"] == "quero um fone"


def test_new_session_summary_falls_back_to_nova_conversa():
    store = InMemorySessionStore()
    record = store.create("user-a")
    assert record.title is None
    assert _session_summary(record)["title"] == "Nova conversa"


def test_sync_turn_draft_name_becomes_session_title():
    def during(request):
        request.agent_state["draft_product_id"] = "fone-xyz"
        request.agent_state["draft_store"] = None
        request.agent_state["draft_product_name"] = "Fone XYZ"

    store = InMemorySessionStore()
    app = create_app(
        verify_fn=fake_verify,
        settings_store=InMemorySettingsStore(),
        session_store=store,
        ledger=InMemoryLedger(),
        turn_runner=_StubRunner(during=during),
    )
    client = TestClient(app, raise_server_exceptions=False)
    created = client.post(
        "/chat", json={"message": "qual o preco do fone xyz?"}, headers=AUTH_A
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["session_id"]

    listed = client.get("/sessions", headers=AUTH_A)
    assert listed.json()["sessions"][0]["title"] == "Fone XYZ"
    detail = client.get(f"/sessions/{session_id}", headers=AUTH_A)
    assert detail.json()["title"] == "Fone XYZ"
    assert detail.json()["agent_state"]["draft_product_name"] == "Fone XYZ"


def test_worker_writeback_path_promotes_title():
    store = InMemorySessionStore()
    record = store.create("user-a")
    final_state = {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
        "draft_product_id": "fone-xyz",
        "draft_store": None,
        "draft_product_name": "Fone XYZ",
    }
    candidate = ChatTaskWorker._apply_to_session(
        store.get(record.session_id),
        final_state,
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "ok"},
    )
    store.save(candidate)

    fetched = store.get(record.session_id)
    assert fetched.title == "Fone XYZ"
    assert [entry["role"] for entry in fetched.history] == ["user", "assistant"]
