"""Real-Agent state sync-back tests (Plan 77 section 13, SS-01...SS-12).

SS-01...SS-03 run a real Strands Agent through ``StrandsTurnRunner.run``
with a scripted fake model emitting a real ``toolUse`` block, so the
Strands deepcopy boundary is genuinely exercised. Assertions read
``request.agent_state`` after ``run`` returns -- never ``agent.state``
and never a dict the test mutated mid-call.
"""

import ast
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from strands.agent.state import AgentState
from strands.models.model import Model

from buyer_api import tools as tools_module
from buyer_api.stores import AccountSettings, InMemorySessionStore
from buyer_api.tools import PaidTools
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

BODY = {
    "product_id": "fone-xyz",
    "name": "Fone XYZ",
    "brand": "XYZ",
    "prices_by_store": {"china_store": 175.14, "libre_store": 182.01},
}

SIX_KEYS = (
    "product_id",
    "locked_store",
    "coupon_code",
    "draft_product_id",
    "draft_store",
    "draft_product_name",
)

_DRAFT_KEYS = ("draft_product_id", "draft_store", "draft_product_name")


class _Transport:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self._responses.pop(0)


class _Executor:
    def __init__(self, transport):
        self.transport = transport
        self.execute_calls = []

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


def _detail_response():
    return SimpleNamespace(status_code=200, json_body=copy.deepcopy(BODY))


class _ScriptedModel(Model):
    """Scripted model: one toolUse turn, then a final text turn."""

    def __init__(self, tool_name=None, tool_input=None, final_text="done"):
        super().__init__()
        self._tool_name = tool_name
        self._tool_input = tool_input or {}
        self._final_text = final_text
        self.calls = 0
        self.system_prompts = []
        self.captured_messages = []

    def get_config(self):
        return {"model_id": "scripted-fake"}

    def update_config(self, **kwargs):
        pass

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        self.captured_messages.append(copy.deepcopy(messages))
        self.system_prompts.append(system_prompt)
        metadata = {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }
        if self.calls == 1 and self._tool_name is not None:
            yield {"messageStart": {"role": "assistant"}}
            yield {
                "contentBlockStart": {
                    "contentBlockIndex": 0,
                    "start": {
                        "toolUse": {"toolUseId": "tu-1", "name": self._tool_name}
                    },
                }
            }
            yield {
                "contentBlockDelta": {
                    "contentBlockIndex": 0,
                    "delta": {"toolUse": {"input": json.dumps(self._tool_input)}},
                }
            }
            yield {"contentBlockStop": {"contentBlockIndex": 0}}
            yield {"messageStop": {"stopReason": "tool_use"}}
            yield metadata
            return
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"contentBlockIndex": 0, "start": {"text": ""}}}
        yield {
            "contentBlockDelta": {
                "contentBlockIndex": 0,
                "delta": {"text": self._final_text},
            }
        }
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield metadata

    async def structured_output(self, *args, **kwargs):
        if False:
            yield {}


def _make_request(agent_state):
    ledger = InMemoryLedger()
    ledger.set_cap("task-1", 0.05)
    return TurnRequest(
        message="buy",
        task_id="task-1",
        session_id="session-1",
        user_id="user-1",
        invocation_state={
            "user_id": "user-1",
            "task_id": "task-1",
            "user_postal_code": None,
            "shipping_method": "standard",
            "customer_profile": {},
            "usage_limits": {"remaining_credits": 1000},
        },
        ledger=ledger,
        agent_state=agent_state,
        settings_snapshot=AccountSettings(
            postal_code=None,
            shipping_method="standard",
            customer_profile={},
            per_turn_spending_usdc=0.05,
        ),
    )


def _paid_tools():
    executor = _Executor(_Transport([_detail_response()]))
    paid = PaidTools(executor)
    inventory = [
        paid.aggregator_coupons,
        paid.store_applicable_coupons,
        paid.shipping_quotes,
    ]
    return paid, executor, inventory


# ---------------------------------------------------------------------------
# SS-01: draft lock syncs back; commit trio untouched; no commits
# ---------------------------------------------------------------------------
def test_ss01_draft_lock_syncs_back_and_trio_untouched():
    _paid, executor, inventory = _paid_tools()
    model = _ScriptedModel("product_catalog", {"product_id": "fone-xyz"})
    runner = StrandsTurnRunner(
        model=model, tools_factory=lambda request: list(inventory)
    )
    state = {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
        "extra_key": "sentinel",
    }
    state_ref = state
    request = _make_request(state)

    outcome = runner.run(request)

    assert request.agent_state is state_ref
    assert state_ref["draft_product_id"] == "fone-xyz"
    assert "draft_store" in state_ref
    assert state_ref["draft_store"] is None
    assert state_ref["draft_product_name"] == "Fone XYZ"
    assert state_ref["product_id"] is None
    assert state_ref["locked_store"] is None
    assert state_ref["coupon_code"] is None
    assert state_ref["extra_key"] == "sentinel"
    assert outcome.commits == []
    assert outcome.text.strip() == "done"
    assert executor.execute_calls == []


# ---------------------------------------------------------------------------
# SS-02: commit syncs back and drives outcome.commits
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("coupon_code", ["PRIMEIRA30", None])
def test_ss02_commit_syncs_back_and_populates_commits(coupon_code):
    model = _ScriptedModel(
        "commit_order",
        {
            "commit": {
                "store": "libre_store",
                "product_id": "fone-xyz",
                "coupon_code": coupon_code,
            }
        },
    )
    runner = StrandsTurnRunner(model=model, profile="public_only")
    state = {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
        "draft_product_id": "old-id",
        "draft_store": "old_store",
        "draft_product_name": "Old Name",
        "extra_key": "sentinel",
    }
    state_ref = state
    request = _make_request(state)

    outcome = runner.run(request)

    assert request.agent_state is state_ref
    assert state_ref["product_id"] == "fone-xyz"
    assert state_ref["locked_store"] == "libre_store"
    assert "coupon_code" in state_ref
    assert state_ref["coupon_code"] == coupon_code
    for key in _DRAFT_KEYS:
        assert key in state_ref
        assert state_ref[key] is None
    assert state_ref["extra_key"] == "sentinel"
    assert outcome.commits == [
        OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code=coupon_code)
    ]


# ---------------------------------------------------------------------------
# SS-03: clear_product_lock -> all six present-None, no commits
# ---------------------------------------------------------------------------
def test_ss03_clear_product_lock_syncs_all_six_present_none():
    model = _ScriptedModel("clear_product_lock", {})
    runner = StrandsTurnRunner(model=model, profile="public_only")
    state = {
        "product_id": "old-pid",
        "locked_store": "old_store",
        "coupon_code": "OLD",
        "draft_product_id": "old-id",
        "draft_store": "old_store",
        "draft_product_name": "Old Name",
    }
    request = _make_request(state)

    outcome = runner.run(request)

    for key in SIX_KEYS:
        assert key in state
        assert state[key] is None
    assert outcome.commits == []


# ---------------------------------------------------------------------------
# SS-04: real AgentState deletion vs present-None, per schema key
# ---------------------------------------------------------------------------
def _sync_back(request_state, agent_state):
    from buyer_api.turn_runner import _sync_agent_state_back

    _sync_agent_state_back(request_state, SimpleNamespace(state=agent_state))


@pytest.mark.parametrize("key", SIX_KEYS)
def test_ss04_value_copied_per_key(key):
    request_state = {key: "old", "extra_key": "keep"}
    _sync_back(request_state, AgentState({key: f"v-{key}"}))
    assert request_state[key] == f"v-{key}"
    assert request_state["extra_key"] == "keep"


@pytest.mark.parametrize("key", SIX_KEYS)
def test_ss04_present_none_set_not_removed_per_key(key):
    request_state = {key: "old"}
    _sync_back(request_state, AgentState({key: None}))
    assert key in request_state
    assert request_state[key] is None


@pytest.mark.parametrize("key", SIX_KEYS)
def test_ss04_deleted_key_removed_per_key(key):
    agent_state = AgentState({key: "present-then-deleted"})
    agent_state.delete(key)
    request_state = {key: "old", "extra_key": "keep"}
    _sync_back(request_state, agent_state)
    assert key not in request_state
    assert request_state["extra_key"] == "keep"


@pytest.mark.parametrize("key", SIX_KEYS)
def test_ss04_absent_on_both_sides_stays_absent(key):
    request_state = {}
    _sync_back(request_state, AgentState({}))
    assert key not in request_state


def test_ss04_non_schema_agent_key_ignored():
    request_state = {"product_id": "old", "non_schema": "req-val"}
    _sync_back(
        request_state,
        AgentState({"product_id": "new", "non_schema": "agent-val"}),
    )
    assert request_state["product_id"] == "new"
    assert request_state["non_schema"] == "req-val"


def test_sync_back_dict_like_fake_uses_sentinel_fallback():
    class _DictLikeState:
        def __init__(self, data):
            self.local = dict(data)

        def get(self, key, default=None):
            return self.local.get(key, default)

    request_state = {"product_id": "old", "locked_store": "old-shop"}
    _sync_back(
        request_state,
        _DictLikeState({"product_id": "new-pid", "locked_store": None}),
    )
    assert request_state["product_id"] == "new-pid"
    assert "locked_store" in request_state
    assert request_state["locked_store"] is None


# ---------------------------------------------------------------------------
# No-state no-op (fake factories stay green)
# ---------------------------------------------------------------------------
class _CallableAgent:
    def __init__(self, state_marker):
        self.calls = []
        if state_marker != "missing":
            self.state = state_marker

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return "fake reply"


@pytest.mark.parametrize("agent_state_marker", ["missing", None, object(), 42])
def test_no_state_or_no_get_is_silent_noop(agent_state_marker):
    agent = _CallableAgent(agent_state_marker)
    state = {"product_id": "keep-pid", "extra_key": "keep"}
    request = _make_request(state)
    runner = StrandsTurnRunner(
        agent_factory=lambda **kwargs: agent, profile="public_only"
    )

    outcome = runner.run(request)

    assert state == {"product_id": "keep-pid", "extra_key": "keep"}
    assert outcome.text == "fake reply"


# ---------------------------------------------------------------------------
# SS-05: single-sourced schema constant + writer-key enumeration
# ---------------------------------------------------------------------------
def test_ss05_constant_equals_trio_union_draft_exactly():
    from buyer_api.stores import _TRIO_DEFAULTS, AGENT_STATE_SYNC_KEYS

    assert set(AGENT_STATE_SYNC_KEYS) == set(_TRIO_DEFAULTS) | set(_DRAFT_KEYS)
    assert set(AGENT_STATE_SYNC_KEYS) == set(SIX_KEYS)
    assert len(AGENT_STATE_SYNC_KEYS) == 6
    assert len(set(AGENT_STATE_SYNC_KEYS)) == len(AGENT_STATE_SYNC_KEYS)


def _written_keys_in_function(tree, func_name):
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Call):
                    continue
                func = sub.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "set"
                    and len(sub.args) >= 1
                    and isinstance(sub.args[0], ast.Constant)
                    and isinstance(sub.args[0].value, str)
                ):
                    keys.add(sub.args[0].value)
                elif (
                    isinstance(func, ast.Name)
                    and func.id == "_state_set"
                    and len(sub.args) >= 2
                    and isinstance(sub.args[1], ast.Constant)
                    and isinstance(sub.args[1].value, str)
                ):
                    keys.add(sub.args[1].value)
    return keys


def test_ss05_every_tools_writer_key_in_constant():
    from buyer_api.stores import AGENT_STATE_SYNC_KEYS

    source = Path(tools_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    expected = {
        "commit_order": {"product_id", "locked_store", "coupon_code"},
        "clear_product_lock": {"product_id", "locked_store", "coupon_code"},
        "_clear_draft": set(_DRAFT_KEYS),
        "_maybe_lock_draft": set(_DRAFT_KEYS),
    }
    union = set()
    for func_name, func_expected in expected.items():
        written = _written_keys_in_function(tree, func_name)
        assert written == func_expected
        union |= written
    assert union == set(SIX_KEYS)
    assert union <= set(AGENT_STATE_SYNC_KEYS)


# ---------------------------------------------------------------------------
# SS-06: no private-state access in sync-back production files
# ---------------------------------------------------------------------------
def test_ss06_no_private_state_access_in_prod_files():
    import buyer_api.stores as stores_module
    import buyer_api.turn_runner as turn_runner_module

    needles = ["_" + "data", "__dic" + "t__", "va" + "rs("]
    for module in (turn_runner_module, stores_module):
        text = Path(module.__file__).read_text(encoding="utf-8")
        for needle in needles:
            assert needle not in text


# ---------------------------------------------------------------------------
# SS-08: pre-turn draft drives the prompt; sync-back does not move that read
# ---------------------------------------------------------------------------
def test_ss08_pre_turn_draft_visible_in_built_prompt():
    model = _ScriptedModel()
    runner = StrandsTurnRunner(model=model, profile="public_only")
    state = {
        "draft_product_id": "fone-xyz",
        "draft_product_name": "Fone XYZ",
        "draft_store": "libre_store",
    }
    request = _make_request(state)

    runner.run(request)

    prompt = model.system_prompts[0]
    assert "produto atual: fone-xyz (Fone XYZ) — loja libre_store" in prompt
    non_empty = [line for line in prompt.splitlines() if line.strip()]
    assert non_empty[-1] == "- Always answer the user in Portuguese, never in English."
    assert state["draft_product_id"] == "fone-xyz"


# ---------------------------------------------------------------------------
# SS-09: synced draft feeds save() title promotion
# ---------------------------------------------------------------------------
def test_ss09_synced_draft_promotes_title_on_save():
    _paid, _executor, inventory = _paid_tools()
    model = _ScriptedModel("product_catalog", {"product_id": "fone-xyz"})
    runner = StrandsTurnRunner(
        model=model, tools_factory=lambda request: list(inventory)
    )
    request = _make_request({})
    runner.run(request)

    store = InMemorySessionStore()
    record = store.create("user-1")
    record.agent_state = request.agent_state
    saved = store.save(record)

    assert saved.title == "Fone XYZ"
    stored = store.get(record.session_id)
    assert stored.agent_state["draft_product_id"] == "fone-xyz"
    assert stored.agent_state["draft_product_name"] == "Fone XYZ"
    assert stored.title == "Fone XYZ"


# ---------------------------------------------------------------------------
# Mutation hardening: per-key fallback path, snapshot routing, exceptions
# (survivors: _state_snapshot or-True; _apply_per_key None-default,
# missing-default, pop(None) -- plus SS-04/SS-05 blind-spot probes)
# ---------------------------------------------------------------------------
class _StrictPerKeyState:
    """Dict-like state: ``get(key, default)`` both required, so the
    no-arg snapshot call raises ``TypeError`` and sync-back falls back
    to the per-key sentinel read."""

    def __init__(self, data):
        self.local = dict(data)

    def get(self, key, default):
        return self.local.get(key, default)


class _RecordingState:
    """Dict-like state recording every ``get`` call.

    No-arg calls replay ``snapshot_error``/``snapshot_value``; per-key
    calls read ``data`` dict-style, exploding on ``explode_on``.
    """

    def __init__(self, data, snapshot_value=None, snapshot_error=None, explode_on=None):
        self.local = dict(data)
        self.calls = []
        self._snapshot_value = snapshot_value
        self._snapshot_error = snapshot_error
        self._explode_on = explode_on

    def get(self, *args):
        self.calls.append(args)
        if not args:
            if self._snapshot_error is not None:
                raise self._snapshot_error
            return self._snapshot_value
        key = args[0]
        if key == self._explode_on:
            raise RuntimeError(f"explode on {key}")
        default = args[1] if len(args) > 1 else None
        return self.local.get(key, default)


def _full_request_state():
    return {
        "product_id": "old",
        "locked_store": "old-shop",
        "coupon_code": "OLD",
        "draft_product_id": "old-id",
        "draft_store": "old_store",
        "draft_product_name": "Old Name",
        "extra_key": "keep",
    }


@pytest.mark.parametrize("key", SIX_KEYS)
def test_per_key_fallback_value_copied_per_key(key):
    request_state = {key: "old", "extra_key": "keep"}
    _sync_back(request_state, _StrictPerKeyState({key: f"v-{key}"}))
    assert request_state == {key: f"v-{key}", "extra_key": "keep"}


@pytest.mark.parametrize("key", SIX_KEYS)
def test_per_key_fallback_present_none_set_not_removed_per_key(key):
    request_state = {key: "old"}
    _sync_back(request_state, _StrictPerKeyState({key: None}))
    assert key in request_state
    assert request_state == {key: None}


@pytest.mark.parametrize("key", SIX_KEYS)
def test_per_key_fallback_absent_removed_per_key(key):
    request_state = {key: "old", "extra_key": "keep"}
    _sync_back(request_state, _StrictPerKeyState({}))
    assert key not in request_state
    assert request_state == {"extra_key": "keep"}


def test_per_key_fallback_empty_string_copied_not_removed():
    request_state = {"product_id": "old"}
    _sync_back(request_state, _StrictPerKeyState({"product_id": ""}))
    assert request_state == {"product_id": ""}


def test_snapshot_path_empty_string_copied_not_removed():
    request_state = {"product_id": "old"}
    _sync_back(request_state, AgentState({"product_id": ""}))
    assert request_state == {"product_id": ""}


def test_per_key_fallback_passes_sentinel_default_in_schema_order():
    from buyer_api.turn_runner import _MISSING

    state = _RecordingState(
        {"product_id": "new-pid", "non_schema": "agent-val"},
        snapshot_error=TypeError("no-arg snapshot unsupported"),
    )
    request_state = {
        "product_id": "old",
        "locked_store": "old-shop",
        "non_schema": "req-val",
    }
    state_ref = request_state
    _sync_back(request_state, state)

    assert request_state is state_ref
    assert request_state == {"product_id": "new-pid", "non_schema": "req-val"}
    assert state.calls[0] == ()
    per_key_calls = state.calls[1:]
    assert [call[0] for call in per_key_calls] == list(SIX_KEYS)
    assert all(len(call) == 2 and call[1] is _MISSING for call in per_key_calls)


def test_dict_snapshot_routing_never_calls_per_key():
    state = _RecordingState(
        {
            "product_id": "per-key-val",
            "locked_store": "per-key-shop",
            "coupon_code": "per-key-code",
        },
        snapshot_value={"product_id": "snap-val", "locked_store": None},
    )
    request_state = {
        "product_id": "old",
        "locked_store": "old-shop",
        "coupon_code": "OLD",
        "extra_key": "keep",
    }
    _sync_back(request_state, state)

    assert request_state == {
        "product_id": "snap-val",
        "locked_store": None,
        "extra_key": "keep",
    }
    assert state.calls == [()]


@pytest.mark.parametrize("snapshot_value", [None, [], 42, "non-dict-snapshot", ()])
def test_non_dict_snapshot_falls_back_to_per_key(snapshot_value):
    state = _RecordingState(
        {"product_id": "new-pid", "locked_store": None},
        snapshot_value=snapshot_value,
    )
    request_state = _full_request_state()
    _sync_back(request_state, state)

    assert request_state == {
        "product_id": "new-pid",
        "locked_store": None,
        "extra_key": "keep",
    }
    assert len(state.calls) == 1 + len(SIX_KEYS)


@pytest.mark.parametrize("error_type", [TypeError, RuntimeError, ValueError])
def test_snapshot_exception_falls_back_to_per_key(error_type):
    state = _RecordingState(
        {"product_id": "new-pid", "locked_store": None},
        snapshot_error=error_type("snapshot boom"),
    )
    request_state = {"product_id": "old", "locked_store": "old-shop"}
    _sync_back(request_state, state)

    assert request_state == {"product_id": "new-pid", "locked_store": None}
    assert len(state.calls) == 1 + len(SIX_KEYS)


def test_state_snapshot_returns_the_dict_itself():
    from buyer_api.turn_runner import _state_snapshot

    snapshot = {"product_id": "x"}
    assert _state_snapshot(lambda: snapshot) is snapshot


@pytest.mark.parametrize("value", [None, [], 42, "snap", (), object()])
def test_state_snapshot_non_dict_returns_no_snapshot(value):
    from buyer_api.turn_runner import _NO_SNAPSHOT, _state_snapshot

    assert _state_snapshot(lambda: value) is _NO_SNAPSHOT


@pytest.mark.parametrize("error_type", [TypeError, RuntimeError, ValueError])
def test_state_snapshot_exception_returns_no_snapshot(error_type):
    from buyer_api.turn_runner import _NO_SNAPSHOT, _state_snapshot

    def getter():
        raise error_type("boom")

    assert _state_snapshot(getter) is _NO_SNAPSHOT


def test_per_key_exception_mid_loop_applies_prior_keys_and_stops():
    # Implemented semantics, pinned as-is: keys before the exploding
    # key are already applied; the exploding and later keys keep their
    # stale target values; nothing propagates.
    state = _RecordingState(
        {
            "product_id": "new-pid",
            "locked_store": "new-shop",
            "coupon_code": "NEW",
            "draft_product_id": "new-id",
        },
        snapshot_error=TypeError("no-arg snapshot unsupported"),
        explode_on="coupon_code",
    )
    request_state = _full_request_state()
    _sync_back(request_state, state)

    assert request_state == {
        "product_id": "new-pid",
        "locked_store": "new-shop",
        "coupon_code": "OLD",
        "draft_product_id": "old-id",
        "draft_store": "old_store",
        "draft_product_name": "Old Name",
        "extra_key": "keep",
    }
    visited = [call[0] for call in state.calls[1:]]
    assert visited == ["product_id", "locked_store", "coupon_code"]


def test_per_key_exception_on_first_key_leaves_target_unchanged():
    state = _RecordingState(
        {"product_id": "new-pid"},
        snapshot_error=TypeError("no-arg snapshot unsupported"),
        explode_on="product_id",
    )
    request_state = {"product_id": "old", "locked_store": "old-shop"}
    _sync_back(request_state, state)

    assert request_state == {"product_id": "old", "locked_store": "old-shop"}
    assert len(state.calls) == 2


def test_apply_per_key_exception_mid_loop_returns_without_raising():
    from buyer_api.turn_runner import _apply_per_key

    def getter(key, default=None):
        if key == "locked_store":
            raise RuntimeError("mid-loop boom")
        return {"product_id": "np"}.get(key, default)

    target = {"product_id": "o", "locked_store": "o", "coupon_code": "o"}
    _apply_per_key(target, getter)
    assert target == {"product_id": "np", "locked_store": "o", "coupon_code": "o"}


class _ExplodingMidLoopAgent:
    def __init__(self):
        self.state = _RecordingState(
            {"product_id": "new-pid", "locked_store": "new-shop"},
            snapshot_error=TypeError("no-arg snapshot unsupported"),
            explode_on="locked_store",
        )

    def __call__(self, *args, **kwargs):
        return "fake reply"


def test_runner_run_survives_per_key_exception_mid_loop():
    agent = _ExplodingMidLoopAgent()
    state = {"product_id": "old", "locked_store": "old-shop", "coupon_code": "OLD"}
    request = _make_request(state)
    runner = StrandsTurnRunner(
        agent_factory=lambda **kwargs: agent, profile="public_only"
    )

    outcome = runner.run(request)

    assert outcome.text == "fake reply"
    assert state == {
        "product_id": "new-pid",
        "locked_store": "old-shop",
        "coupon_code": "OLD",
    }


@pytest.mark.parametrize(
    "state",
    [
        SimpleNamespace(get=None),
        SimpleNamespace(get=42),
        SimpleNamespace(get="nope"),
    ],
)
def test_state_with_non_callable_get_is_silent_noop(state):
    request_state = {"product_id": "keep-pid", "extra_key": "keep"}
    _sync_back(request_state, state)
    assert request_state == {"product_id": "keep-pid", "extra_key": "keep"}


def test_agent_without_state_attribute_is_silent_noop():
    from buyer_api.turn_runner import _sync_agent_state_back

    request_state = {"product_id": "keep-pid", "extra_key": "keep"}
    _sync_agent_state_back(request_state, SimpleNamespace())
    assert request_state == {"product_id": "keep-pid", "extra_key": "keep"}


def test_ss05_sync_keys_exact_tuple_including_order():
    from buyer_api.stores import AGENT_STATE_SYNC_KEYS

    assert AGENT_STATE_SYNC_KEYS == SIX_KEYS
