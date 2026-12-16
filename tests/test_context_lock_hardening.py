"""Root mirror for Plan 77 §12 A2 context lock + naming (mutant killers).

Compact companions to ``apps/buyer-api/tests/test_context_lock_naming.py``
over the same public seams: detail-success draft lock branches and the
no-lock payload classes, search never locking, commit/clear clearing
draft keys, the per-turn context-line formats, budget prompt substrings
with unchanged tool prices, and stored session-title save sync with
stored-wins read precedence.
"""

import copy
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest

import buyer_api.agent as agent_module
from buyer_api.agent import _system_prompt_for, build_agent
from buyer_api.hooks import TOOL_PRICES_USDC
from buyer_api.main import _session_summary
from buyer_api.paid import SellerTimeoutError
from buyer_api.stores import (
    DynamoSessionStore,
    InMemorySessionStore,
    SessionRecord,
    _session_copy,
    _sync_title_from_draft,
)
from buyer_api.tools import PaidTools, clear_product_lock, commit_offer
from buyer_api.turn_runner import _commits_from_agent_state
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import OrderCommit

BODY = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "prices_by_store": {"china_store": 175.14, "libre_store": 182.01},
}
SENTINEL = {
    "draft_product_id": "old-id",
    "draft_store": "old_store",
    "draft_product_name": "Old Name",
    "product_id": "keep-pid",
    "locked_store": "keep_store",
    "coupon_code": "KEEP",
}
PT_LINE = "- Always answer the user in Portuguese, never in English."
TASK_ID = "task-hardening-a2"
SESSION_UPDATE = (
    "SET agent_state = :as, history = :hist, title = :title, starred = :starred, "
    "version = :newv, updated_at = :ts"
)


class _State:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def set(self, key, value):
        self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)


class _Transport:
    def __init__(self, responses=None, exc=None):
        self._responses = list(responses or [])
        self._exc = exc
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self._exc is not None:
            raise self._exc
        return self._responses.pop(0)


class _Executor:
    def __init__(self, transport="__missing__"):
        self.execute_calls = []
        if transport != "__missing__":
            self.transport = transport

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


def _paid(transport):
    executor = _Executor(transport)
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
        tool_use={"toolUseId": "tu-hard"},
        agent=SimpleNamespace(state=state),
    )


def _assert_sentinel(state):
    assert state.get("draft_product_id") == "old-id"
    assert state.get("draft_store") == "old_store"
    assert state.get("draft_product_name") == "Old Name"
    assert state.get("product_id") == "keep-pid"
    assert state.get("locked_store") == "keep_store"
    assert state.get("coupon_code") == "KEEP"


def test_lock_unfiltered_and_filtered_then_unfiltered_clears_store():
    transport = _Transport(responses=[_ok(), _ok()])
    paid, executor = _paid(transport)
    state = _State(SENTINEL)
    wrapper = _wrapper(paid)

    wrapper(tool_context=_ctx(state), product_id="fone-xyz", store="libre_store")
    assert state.get("draft_product_id") == "fone-xyz"
    assert state.get("draft_store") == "libre_store"
    assert state.get("draft_product_name") == "Fone XYZ"
    assert state.get("product_id") == "keep-pid"
    assert _commits_from_agent_state(state.data) == [
        OrderCommit(store="keep_store", product_id="keep-pid", coupon_code="KEEP")
    ]

    wrapper(tool_context=_ctx(state), product_id="fone-xyz")
    assert state.get("draft_store") is None
    assert executor.execute_calls == []


def test_relock_replaces_wholesale_including_none_name_and_strips():
    transport = _Transport(
        responses=[_ok({**BODY, "name": "  Fone XYZ  "}), _ok({"prices_by_store": {"m": 1.0}})]
    )
    paid, _executor = _paid(transport)
    state = _State()
    wrapper = _wrapper(paid)

    wrapper(tool_context=_ctx(state), product_id="fone-xyz")
    assert state.get("draft_product_name") == "Fone XYZ"

    wrapper(tool_context=_ctx(state), product_id="fone-abc")
    assert state.get("draft_product_id") == "fone-abc"
    assert state.get("draft_product_name") is None


def _no_lock_cases():
    def with_transport(response=None, exc=None):
        return _paid(_Transport(responses=[response] if response else [], exc=exc))

    return {
        "not_found": (
            lambda: with_transport(SimpleNamespace(status_code=404, json_body={})),
            {"product_id": "nope"},
        ),
        "store_not_found": (
            lambda: with_transport(_ok()),
            {"product_id": "fone-xyz", "store": "unknown_store"},
        ),
        "validation": (
            lambda: with_transport(_ok()),
            {"product_id": " "},
        ),
        "unavailable": (
            lambda: _paid("__missing__"),
            {"product_id": "fone-xyz"},
        ),
        "timeout": (
            lambda: with_transport(exc=SellerTimeoutError("slow")),
            {"product_id": "fone-xyz", "store": "libre_store"},
        ),
        "unexpected_500": (
            lambda: with_transport(SimpleNamespace(status_code=500, json_body={})),
            {"product_id": "fone-xyz"},
        ),
        "non_dict": (
            lambda: with_transport(_ok(["x"])),
            {"product_id": "fone-xyz", "store": "libre_store"},
        ),
        "store_non_dict_prices": (
            lambda: with_transport(_ok({**BODY, "prices_by_store": "n/a"})),
            {"product_id": "fone-xyz", "store": "libre_store"},
        ),
        "no_store_no_prices_no_name": (
            lambda: with_transport(_ok({})),
            {"product_id": "fone-xyz"},
        ),
    }


@pytest.mark.parametrize("case", sorted(_no_lock_cases()))
def test_no_lock_cases_leave_prior_draft_unchanged(case):
    build, kwargs = _no_lock_cases()[case]
    paid, executor = build()
    state = _State(SENTINEL)

    _wrapper(paid)(tool_context=_ctx(state), **kwargs)

    _assert_sentinel(state)
    assert executor.execute_calls == []


def test_search_never_locks_or_clears():
    transport = _Transport(
        responses=[
            SimpleNamespace(
                status_code=200,
                json_body={
                    "products": [
                        {
                            "product_id": "fone-xyz",
                            "name": "Fone XYZ",
                            "brand": "XYZ",
                            "stores": ["libre_store"],
                            "prices_by_store": {"libre_store": 1.0},
                        }
                    ],
                    "count": 99,
                },
            )
        ]
    )
    paid, _executor = _paid(transport)
    state = _State(SENTINEL)

    result = _wrapper(paid)(tool_context=_ctx(state), name="fone")

    assert result["count"] == 1
    _assert_sentinel(state)


def test_bare_context_skips_lock_and_mapping_state_locks():
    transport = _Transport(responses=[_ok(), _ok()])
    paid, _executor = _paid(transport)
    bare = SimpleNamespace(
        invocation_state={"task_id": TASK_ID}, tool_use={"toolUseId": "tu"}
    )
    assert _wrapper(paid)(tool_context=bare, product_id="fone-xyz") == BODY

    backing = dict(SENTINEL)
    _wrapper(paid)(tool_context=_ctx(backing), product_id="fone-xyz")
    assert backing["draft_product_id"] == "fone-xyz"
    assert backing["draft_product_name"] == "Fone XYZ"
    assert backing["product_id"] == "keep-pid"


def test_commit_and_clear_clear_all_draft_keys():
    state = _State(SENTINEL)
    commit_offer(
        _ctx(state),
        OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code=None),
    )
    assert state.get("product_id") == "fone-xyz"
    assert state.get("locked_store") == "libre_store"
    assert state.get("draft_product_id") is None
    assert state.get("draft_store") is None
    assert state.get("draft_product_name") is None

    state2 = _State(SENTINEL)
    clear_product_lock(_ctx(state2))
    assert state2.get("product_id") is None
    assert state2.get("locked_store") is None
    assert state2.get("coupon_code") is None
    assert state2.get("draft_product_id") is None
    assert state2.get("draft_product_name") is None


def _captured_prompt(monkeypatch, state):
    import strands

    captured = {}

    class _Cap:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(strands, "Agent", _Cap)
    build_agent(
        object(), model=object(), profile="public_only", paid_tools=None, state=state
    )
    return captured["system_prompt"]


@pytest.mark.parametrize(
    ("state", "expected"),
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
        (
            {"draft_product_id": "fone-xyz", "draft_product_name": "", "draft_store": 7},
            "produto atual: fone-xyz",
        ),
    ],
)
def test_context_line_formats(monkeypatch, state, expected):
    prompt = _captured_prompt(monkeypatch, state)
    lines = [line for line in prompt.splitlines() if line.strip()]
    assert lines[-2] == expected
    assert lines[-1] == PT_LINE


@pytest.mark.parametrize(
    "state", [None, {}, {"draft_product_id": None}, {"draft_product_id": "  "}, {"draft_product_id": 9}]
)
def test_context_line_absent_is_byte_identical(monkeypatch, state):
    assert _captured_prompt(monkeypatch, state) == SYSTEM_PROMPT


def test_budget_prompt_pins_and_prices_unchanged():
    text = " ".join(SYSTEM_PROMPT.split())
    assert "never call aggregator_coupons on that path" in text
    assert "store_applicable_coupons for that store plus shipping_quotes only" in text
    assert "call aggregator_coupons first" in text
    assert "reserve 0.02 USDC per finalist for shipping_quotes" in text
    assert "label any ranking with an unverified or blocked term as partial, never as full" in text
    non_empty = [line for line in SYSTEM_PROMPT.splitlines() if line.strip()]
    assert non_empty[-1] == PT_LINE
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }
    assert "product_catalog" not in TOOL_PRICES_USDC


def test_title_default_copy_and_inmemory_save_sync():
    store = InMemorySessionStore()
    record = store.create("user-a")
    assert record.title is None
    record.title = "Keep Me"
    copied = _session_copy(record, threading.Lock())
    assert copied.title == "Keep Me"

    record.agent_state["draft_product_name"] = "  Fone XYZ  "
    saved = store.save(record)
    assert saved.title == "Fone XYZ"
    assert store.get(record.session_id).title == "Fone XYZ"

    current = store.get(record.session_id)
    current.agent_state["draft_product_name"] = None
    store.save(current)
    assert store.get(record.session_id).title == "Fone XYZ"


class _FakeTable:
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


def test_dynamo_title_create_update_roundtrip_and_absent_tolerant():
    table = _FakeTable()
    store = DynamoSessionStore(table)
    record = store.create("user-a")
    assert table.put_calls[0]["Item"]["title"] is None
    assert table.put_calls[0]["Item"]["schema_version"] == Decimal(1)

    record.agent_state["draft_product_name"] = "Fone XYZ"
    store.save(record)
    assert table.update_calls[0]["ExpressionAttributeValues"][":title"] == "Fone XYZ"
    assert store.get(record.session_id).title == "Fone XYZ"

    table.seed(
        {
            "pk": "SESSION#old-1",
            "sk": "SESSION",
            "session_id": "old-1",
            "owner_sub": "user-a",
        }
    )
    assert store.get("old-1").title is None


def test_summary_precedence_stored_wins_else_derived():
    history = [{"role": "user", "content": "quero um fone"}]
    stored = SessionRecord(
        owner_sub="u", session_id="s", title="Fone XYZ", history=history
    )
    assert _session_summary(stored)["title"] == "Fone XYZ"

    derived = SessionRecord(
        owner_sub="u", session_id="s", title="   ", history=history
    )
    assert _session_summary(derived)["title"] == "quero um fone"

    empty = SessionRecord(owner_sub="u", session_id="s")
    assert _session_summary(empty)["title"] == "Nova conversa"


# ---------------------------------------------------------------------------
# Hardender round: killers for mutmut survivors in A2 prod (scoped run).
# ``_should_lock_draft`` error/blocked guards (or->and, "error"/"blocked"
# string mutants), the ``_stripped_name(result)`` name-clause argument,
# ``_maybe_lock_draft`` missing-default getattr on a state-less agent,
# ``_system_prompt_for`` find-vs-rfind and idx<0 boundary, the
# ``_sync_title_from_draft`` isinstance-or-True mutant, and the
# ``_session_from_item`` title isinstance-or-True mutant. The real error
# payloads carry no name/prices, so only a lockable body carrying the
# guard key distinguishes the mutants — hence the synthetic 200 bodies.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("extra", "kwargs"),
    [
        ({"error": "weird"}, {}),
        ({"error": "weird"}, {"store": "libre_store"}),
        ({"blocked": "timeout"}, {}),
        ({"blocked": "timeout"}, {"store": "libre_store"}),
        ({"error": "weird", "blocked": "timeout"}, {}),
    ],
)
def test_error_or_blocked_lockable_body_never_locks(extra, kwargs):
    body = {**BODY, **extra}
    transport = _Transport(responses=[_ok(body)])
    paid, executor = _paid(transport)
    state = _State(SENTINEL)

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz", **kwargs)

    if kwargs:
        assert result["prices_by_store"] == {"libre_store": 182.01}
        for key, value in extra.items():
            assert result[key] == value
    else:
        assert result == body
    _assert_sentinel(state)
    assert executor.execute_calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"product_id": "fone-xyz", "name": "Fone XYZ"},
        {"product_id": "fone-xyz", "name": "Fone XYZ", "prices_by_store": "n/a"},
        {"product_id": "fone-xyz", "name": "  Fone XYZ  ", "prices_by_store": None},
    ],
)
def test_no_store_name_clause_locks_even_without_prices_dict(body):
    # Kills _should_lock_draft mutant replacing _stripped_name(result)
    # with _stripped_name(None): without the clause this never locks.
    transport = _Transport(responses=[_ok(body)])
    paid, _executor = _paid(transport)
    state = _State(SENTINEL)

    result = _wrapper(paid)(tool_context=_ctx(state), product_id="fone-xyz")

    assert result == body
    assert state.get("draft_product_id") == "fone-xyz"
    assert state.get("draft_store") is None
    assert state.get("draft_product_name") == "Fone XYZ"
    assert state.get("product_id") == "keep-pid"


@pytest.mark.parametrize(
    "agent",
    [
        SimpleNamespace(),  # no .state attribute at all (getattr default)
        SimpleNamespace(state=None),
        None,
    ],
)
def test_detail_lock_skipped_when_agent_lacks_state_attribute(agent):
    # Kills _maybe_lock_draft mutant dropping the getattr default:
    # a state-less agent must skip silently, never raise AttributeError.
    transport = _Transport(responses=[_ok()])
    paid, _executor = _paid(transport)
    ctx = SimpleNamespace(
        invocation_state={"task_id": TASK_ID},
        tool_use={"toolUseId": "tu-hard"},
        agent=agent,
    )

    result = _wrapper(paid)(tool_context=ctx, product_id="fone-xyz")

    assert result == BODY


def test_system_prompt_for_inserts_before_last_portuguese_bullet(monkeypatch):
    # Kills find-vs-rfind mutant: splice must target the LAST bullet.
    prompt = f"head\n{PT_LINE}\nmiddle\n{PT_LINE}\n"
    monkeypatch.setattr(agent_module, "SYSTEM_PROMPT", prompt)

    result = _system_prompt_for({"draft_product_id": "fone-xyz"})

    assert result == (
        f"head\n{PT_LINE}\nmiddle\nproduto atual: fone-xyz\n{PT_LINE}\n"
    )


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        # idx == 0: kills idx<0 -> idx<=0 / idx<1 mutants.
        (PT_LINE + "\n", f"produto atual: fone-xyz\n{PT_LINE}\n"),
        (PT_LINE, f"produto atual: fone-xyz\n{PT_LINE}"),
        # Bullet absent (idx == -1): prompt returned unchanged.
        ("no bullet here\n", "no bullet here\n"),
    ],
)
def test_system_prompt_for_bullet_at_offset_zero_and_absent(monkeypatch, prompt, expected):
    monkeypatch.setattr(agent_module, "SYSTEM_PROMPT", prompt)

    assert _system_prompt_for({"draft_product_id": "fone-xyz"}) == expected
    # No draft: unchanged regardless of bullet position.
    assert _system_prompt_for({}) == prompt


class _GetOnlyState:
    """Non-dict state exposing .get('draft_product_name') -> a name."""

    def get(self, key, default=None):
        return "Fone XYZ" if key == "draft_product_name" else default


@pytest.mark.parametrize("state", [_GetOnlyState(), None, ["draft_product_name"]])
def test_sync_title_from_draft_ignores_non_dict_state(state):
    # Kills isinstance(state, dict) -> "... or True" mutant: a non-dict
    # state must never promote a title (and must never raise via .get).
    record = SessionRecord(
        owner_sub="u", session_id="s", title="Keep Me", agent_state=state
    )
    _sync_title_from_draft(record)
    assert record.title == "Keep Me"


@pytest.mark.parametrize("state", [_GetOnlyState(), None])
def test_save_sync_ignores_non_dict_agent_state(state):
    store = InMemorySessionStore()
    record = store.create("user-a")
    record.title = "Keep Me"
    record.agent_state = state

    saved = store.save(record)

    assert saved.title == "Keep Me"
    assert store.get(record.session_id).title == "Keep Me"


@pytest.mark.parametrize("stored_title", [123, Decimal(5), ["Fone XYZ"], {"n": 1}])
def test_dynamo_from_item_nonstring_title_becomes_none(stored_title):
    # Kills title isinstance-or-True mutant in _session_from_item.
    table = _FakeTable()
    table.seed(
        {
            "pk": "SESSION#odd-1",
            "sk": "SESSION",
            "schema_version": Decimal(1),
            "session_id": "odd-1",
            "owner_sub": "user-a",
            "title": stored_title,
            "version": Decimal(2),
        }
    )
    store = DynamoSessionStore(table)

    record = store.get("odd-1")

    assert record.title is None
    assert record.version == 2
