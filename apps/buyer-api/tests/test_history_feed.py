"""History-feed tests (HF-01..HF-11).

Stored-shape prior-turn history is fed to the Strands Agent as initial
``messages``: the runner passes stored entries through unchanged, the
agent factory flattens them (last 50 stored entries, verbatim text),
and the sync/worker producers snapshot history before the current
message is appended. Harnesses are reused from ``test_turn_runner``,
``test_chat``, and ``test_worker``; the real-Agent probe follows the
``test_state_syncback`` ``_ScriptedModel``.
"""

import copy
from collections import UserDict
from dataclasses import fields
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_chat import AUTH_A, BLOCKED, COMMIT, build_stack
from test_state_syncback import _ScriptedModel
from test_turn_runner import FakeAgent, FakeAgentFactory, make_request, make_runner
from test_worker import BLOCKED_BUGET, COMMIT_DICT, FakeRunner
from test_worker import evt as worker_evt
from test_worker import make_stack as make_worker_stack
from test_worker import seed as seed_worker_task

from buyer_api.agent import _HISTORY_FEED_LIMIT, _PT_BULLET, build_agent
from buyer_api.stores import AccountSettings
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.prompts import SYSTEM_PROMPT

_MODEL_SENTINEL = object()


def _role_texts(messages):
    return [
        (
            message["role"],
            [
                block.get("text")
                for block in message["content"]
                if isinstance(block, dict) and "text" in block
            ],
        )
        for message in messages
    ]


def _real_request(message, history):
    request = make_request(
        message=message,
        history=history,
        agent_state={
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
    )
    request.ledger.set_cap(request.task_id, 0.05)
    return request


def _install_capture(monkeypatch):
    import strands

    constructed = []

    class _CapturingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)
            self.kwargs = kwargs

    monkeypatch.setattr(strands, "Agent", _CapturingAgent)
    return constructed


def _build_captured(monkeypatch, **overrides):
    constructed = _install_capture(monkeypatch)
    params = {
        "ledger": object(),
        "model": _MODEL_SENTINEL,
        "profile": "public_only",
    }
    params.update(overrides)
    build_agent(**params)
    assert len(constructed) == 1
    return constructed[0]


def _valid_entry(index):
    role = "user" if index % 2 == 0 else "assistant"
    return {"role": role, "content": f"entry-{index}", "extra": index}


# ---------------------------------------------------------------------------
# HF-01: real-Agent two-turn probe
# ---------------------------------------------------------------------------
def test_hf01_real_agent_two_turn_history_feed():
    model = _ScriptedModel(final_text="done")
    runner = StrandsTurnRunner(model=model, profile="public_only")

    runner.run(_real_request("M1", []))
    assert _role_texts(model.captured_messages[0]) == [("user", ["M1"])]

    stored = [
        {"role": "user", "content": "M1"},
        {
            "role": "assistant",
            "content": "A1",
            "status": "completed",
            "clarification": None,
            "task_id": "task-prev",
            "commits": [{"store": "libre_store"}],
            "blocked": [],
        },
    ]
    runner.run(_real_request("M2", stored))
    assert _role_texts(model.captured_messages[1]) == [
        ("user", ["M1"]),
        ("assistant", ["A1"]),
        ("user", ["M2"]),
    ]
    assert len(model.captured_messages) == 2


# ---------------------------------------------------------------------------
# HF-02: empty invariance
# ---------------------------------------------------------------------------
def test_hf02_default_history_is_fresh_empty_list_per_instance():
    request1 = make_request()
    request2 = make_request()
    assert request1.history == []
    assert request2.history == []
    assert request1.history is not request2.history
    request1.history.append({"role": "user", "content": "x"})
    assert request2.history == []
    names = [item.name for item in fields(TurnRequest)]
    assert names[-2:] == ["tool_trajectory", "history"]


@pytest.mark.parametrize("history", [[], None])
def test_hf02_runner_empty_history_omitted_from_factory_kwargs(history):
    runner, factory, _tools = make_runner(FakeAgent())
    request = make_request(history=history)
    runner.run(request)
    kwargs = factory.calls[0]
    assert "history" not in kwargs
    assert set(kwargs) == {"ledger", "model", "profile", "state", "paid_tools"}


def test_hf02_runner_missing_history_attribute_omitted():
    factory = FakeAgentFactory(FakeAgent())
    runner = StrandsTurnRunner(model="fake-model", agent_factory=factory)
    request = SimpleNamespace(
        message="m",
        task_id="t",
        session_id="s",
        user_id="u",
        invocation_state={},
        ledger=InMemoryLedger(),
        agent_state={},
        settings_snapshot=AccountSettings(),
    )
    runner.run(request)
    kwargs = factory.calls[0]
    assert "history" not in kwargs
    assert set(kwargs) == {"ledger", "model", "profile", "state", "paid_tools"}
    assert kwargs["paid_tools"] == []


@pytest.mark.parametrize(
    "history",
    [
        None,
        [],
        "not-a-list",
        {"role": "user", "content": "hi"},
        42,
        [None, "bad", {"role": "system", "content": "hi"}, {"role": "user", "content": ""}],
    ],
)
def test_hf02_build_agent_empty_or_invalid_history_omits_messages(monkeypatch, history):
    kwargs = _build_captured(monkeypatch, history=history)
    assert "messages" not in kwargs
    assert set(kwargs) == {"model", "tools", "system_prompt", "hooks", "state"}


# ---------------------------------------------------------------------------
# HF-03: runner pass-through (whole/unflattened, as-is)
# ---------------------------------------------------------------------------
def test_hf03_runner_passes_60_entry_history_through_as_is():
    stored = [
        {"role": "user", "content": f"c-{i}", "extra": {"i": i}} for i in range(60)
    ]
    runner, factory, _tools = make_runner(FakeAgent())
    runner.run(make_request(history=stored))
    passed = factory.calls[0]["history"]
    assert passed is stored
    assert len(passed) == 60
    assert set(passed[0]) == {"role", "content", "extra"}


# ---------------------------------------------------------------------------
# HF-04: flatten rules via captured Agent kwargs
# ---------------------------------------------------------------------------
def test_hf04_flatten_rules_and_extra_keys_dropped(monkeypatch):
    history = [
        "not-a-dict",
        42,
        None,
        ["user", "hi"],
        {"content": "missing role"},
        {"role": "system", "content": "sys"},
        {"role": "User", "content": "caps"},
        {"role": "USER", "content": "caps2"},
        {"role": "user ", "content": "trailing"},
        {"role": "user", "content": None},
        {"role": "user", "content": 123},
        {"role": "user", "content": ["hi"]},
        {"role": "user", "content": {"text": "hi"}},
        {"role": "user", "content": ""},
        {"role": "user", "content": "  \n\t  "},
        {"role": "user"},
        {"role": "assistant"},
        {
            "role": "user",
            "content": "valid user",
            "extra": 1,
            "commits": [{"store": "x"}],
        },
        {
            "role": "assistant",
            "content": "valid assistant",
            "status": "completed",
            "clarification": None,
            "task_id": "t",
            "commits": [],
            "blocked": [],
        },
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"text": "valid user"}]},
        {"role": "assistant", "content": [{"text": "valid assistant"}]},
    ]


@pytest.mark.parametrize(
    "bad_content", [None, 123, ["hi"], {"text": "hi"}, "", "  \n\t  "]
)
def test_hf04_bad_content_types_skipped_between_valid(monkeypatch, bad_content):
    history = [
        {"role": "user", "content": "before"},
        {"role": "assistant", "content": bad_content},
        {"role": "user", "content": "after"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"text": "before"}]},
        {"role": "user", "content": [{"text": "after"}]},
    ]


@pytest.mark.parametrize("bad_role", ["User", "USER", "system", "tool", None, 123, ""])
def test_hf04_bad_roles_skipped(monkeypatch, bad_role):
    history = [
        {"role": bad_role, "content": "bad"},
        {"role": "assistant", "content": "kept"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "assistant", "content": [{"text": "kept"}]},
    ]


def test_hf04_tuple_history_accepted(monkeypatch):
    history = (
        {"role": "user", "content": "tuple one"},
        {"role": "assistant", "content": "tuple two"},
    )
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"text": "tuple one"}]},
        {"role": "assistant", "content": [{"text": "tuple two"}]},
    ]


# ---------------------------------------------------------------------------
# HF-05: verbatim text (strip is admissibility only)
# ---------------------------------------------------------------------------
def test_hf05_content_emitted_verbatim_unstripped(monkeypatch):
    text = "  Olá,\n\nquero 130 chars?  "
    kwargs = _build_captured(
        monkeypatch, history=[{"role": "user", "content": text}]
    )
    assert kwargs["messages"] == [{"role": "user", "content": [{"text": text}]}]


# ---------------------------------------------------------------------------
# HF-06: cap on last 50 stored entries, pre-flatten
# ---------------------------------------------------------------------------
def test_hf06_history_feed_limit_is_50():
    assert _HISTORY_FEED_LIMIT == 50


def test_hf06_exactly_50_valid_entries_all_emitted(monkeypatch):
    kwargs = _build_captured(
        monkeypatch, history=[_valid_entry(i) for i in range(50)]
    )
    messages = kwargs["messages"]
    assert len(messages) == 50
    assert messages[0] == {"role": "user", "content": [{"text": "entry-0"}]}
    assert messages[-1] == {"role": "assistant", "content": [{"text": "entry-49"}]}


def test_hf06_51_valid_entries_drops_first(monkeypatch):
    kwargs = _build_captured(
        monkeypatch, history=[_valid_entry(i) for i in range(51)]
    )
    messages = kwargs["messages"]
    assert len(messages) == 50
    assert messages[0] == {"role": "assistant", "content": [{"text": "entry-1"}]}
    assert messages[-1] == {"role": "user", "content": [{"text": "entry-50"}]}


def test_hf06_invalid_entries_burn_window_slots_pre_flatten(monkeypatch):
    history = [{"role": "user", "content": "OLD"}]
    history += [{"role": "system", "content": f"bad-{i}"} for i in range(49)]
    history.append({"role": "user", "content": "NEW"})
    assert len(history) == 51
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [{"role": "user", "content": [{"text": "NEW"}]}]


# ---------------------------------------------------------------------------
# HF-07: sync plumbing through POST /chat
# ---------------------------------------------------------------------------
def _expected_assistant(task_id):
    return {
        "role": "assistant",
        "content": "ok",
        "status": "completed",
        "clarification": None,
        "task_id": task_id,
        "commits": [
            {
                "store": COMMIT.store,
                "product_id": COMMIT.product_id,
                "coupon_code": COMMIT.coupon_code,
            }
        ],
        "blocked": [dict(BLOCKED)],
    }


def _first_turn(client):
    first = client.post("/chat", json={"message": "M1"}, headers=AUTH_A)
    assert first.status_code == 200, first.text
    return first.json()["session_id"], first.json()["task_id"]


def _expected_prior(task1):
    return [{"role": "user", "content": "M1"}, _expected_assistant(task1)]


def test_hf07_sync_chat_history_snapshot_and_appends_unchanged():
    stack = build_stack()
    session_id, task1 = _first_turn(stack.client)
    assert stack.runner.requests[0].history == []

    second = stack.client.post(
        "/chat", json={"session_id": session_id, "message": "M2"}, headers=AUTH_A
    )
    assert second.status_code == 200, second.text
    expected_prior = _expected_prior(task1)
    assert stack.runner.requests[1].history == expected_prior
    assert all(entry.get("content") != "M2" for entry in stack.runner.requests[1].history)

    record = stack.session_store.get(session_id)
    assert record.history == expected_prior + [
        {"role": "user", "content": "M2"},
        _expected_assistant(second.json()["task_id"]),
    ]


def test_hf07_sync_chat_runner_raising_history_excludes_current_and_saves_user_only():
    stack = build_stack()
    client = TestClient(stack.app, raise_server_exceptions=False)
    session_id, task1 = _first_turn(client)
    expected_prior = _expected_prior(task1)

    stack.runner.error = RuntimeError("boom")
    failed = client.post(
        "/chat", json={"session_id": session_id, "message": "M2"}, headers=AUTH_A
    )
    assert failed.status_code == 500
    assert stack.runner.requests[1].history == expected_prior
    record = stack.session_store.get(session_id)
    assert record.history == expected_prior + [{"role": "user", "content": "M2"}]


# ---------------------------------------------------------------------------
# HF-08: worker plumbing
# ---------------------------------------------------------------------------
def _seed_worker_history(stack, seeded, history):
    # Arrange pre-enqueue history on the stored record (version anchor
    # stays the enqueue version, exactly as a prior completed turn left it).
    stack.sessions._by_id[seeded.session_id].history = copy.deepcopy(history)


_U1 = {"role": "user", "content": "M1"}
_A1 = {
    "role": "assistant",
    "content": "A1",
    "status": "completed",
    "clarification": None,
    "task_id": "prev-task",
    "commits": [],
    "blocked": [],
}


def _handled_worker_turn(runner=None):
    stack = make_worker_stack(runner=runner)
    seeded = seed_worker_task(stack, message="M2")
    _seed_worker_history(stack, seeded, [_U1, _A1])
    result = stack.worker.handle(worker_evt(seeded.task_id), None)
    return stack, seeded, result


def test_hf08_worker_history_from_fresh_and_write_back_appends_once():
    stack, seeded, result = _handled_worker_turn()

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert len(stack.runner.requests) == 1
    assert stack.runner.requests[0].history == [_U1, _A1]

    session = stack.sessions.get(seeded.session_id)
    assert session.history == [
        _U1,
        _A1,
        {"role": "user", "content": "M2"},
        {
            "role": "assistant",
            "content": "assistant result",
            "status": "completed",
            "clarification": None,
            "task_id": seeded.task_id,
            "commits": [COMMIT_DICT],
            "blocked": [BLOCKED_BUGET],
        },
    ]


def test_hf08_worker_missing_fresh_fails_without_runner():
    stack = make_worker_stack()
    seeded = seed_worker_task(stack, with_session=False, message="M2")
    result = stack.worker.handle(worker_evt(seeded.task_id), None)
    assert result["results"] == [{"task_id": seeded.task_id, "status": "failed"}]
    assert stack.runner.calls == 0
    assert stack.runner.requests == []


# ---------------------------------------------------------------------------
# HF-09: isolation -- runner mutation of request.history leaks nothing
# ---------------------------------------------------------------------------
def _mutate_history(request):
    request.history.append({"role": "user", "content": "EVIL-APPEND"})
    request.history[0]["content"] = "EVIL-NESTED"


def _assert_mutation_captured(history):
    assert history[0]["content"] == "EVIL-NESTED"
    assert history[-1] == {"role": "user", "content": "EVIL-APPEND"}


def test_hf09_sync_runner_mutating_history_leaks_nothing_to_record():
    stack = build_stack()
    session_id, task1 = _first_turn(stack.client)

    stack.runner.during_turn = _mutate_history
    second = stack.client.post(
        "/chat", json={"session_id": session_id, "message": "M2"}, headers=AUTH_A
    )
    assert second.status_code == 200, second.text
    # The mutation really ran on the request snapshot...
    _assert_mutation_captured(stack.runner.requests[1].history)
    # ...yet the stored record is untouched by it.
    record = stack.session_store.get(session_id)
    assert record.history == _expected_prior(task1) + [
        {"role": "user", "content": "M2"},
        _expected_assistant(second.json()["task_id"]),
    ]


def test_hf09_worker_runner_mutating_history_leaks_nothing_to_session():
    runner = FakeRunner(during=_mutate_history)
    stack, seeded, result = _handled_worker_turn(runner=runner)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    _assert_mutation_captured(runner.requests[0].history)
    session = stack.sessions.get(seeded.session_id)
    assert session.history[:2] == [_U1, _A1]
    assert len(session.history) == 4
    assert all("EVIL" not in str(entry) for entry in session.history)


# ---------------------------------------------------------------------------
# HF-10: prompt untouched by history
# ---------------------------------------------------------------------------
def test_hf10_history_with_draft_prompt_keeps_draft_line_before_pt_bullet(monkeypatch):
    constructed = _install_capture(monkeypatch)
    state = {
        "draft_product_id": "fone-xyz",
        "draft_product_name": "Fone XYZ",
        "draft_store": "libre_store",
    }
    build_agent(
        object(),
        model=_MODEL_SENTINEL,
        profile="public_only",
        state=state,
        history=[{"role": "user", "content": "HISTORY-MARKER-XYZ"}],
    )
    prompt = constructed[0]["system_prompt"]
    draft_line = "produto atual: fone-xyz (Fone XYZ) — loja libre_store"
    assert draft_line in prompt
    assert prompt.index(draft_line) < prompt.index(_PT_BULLET)
    non_empty = [line for line in prompt.splitlines() if line.strip()]
    assert non_empty[-1] == _PT_BULLET
    assert "HISTORY-MARKER-XYZ" not in prompt
    assert constructed[0]["messages"] == [
        {"role": "user", "content": [{"text": "HISTORY-MARKER-XYZ"}]}
    ]


def test_hf10_history_without_draft_prompt_is_system_prompt_byte_identical(monkeypatch):
    constructed = _install_capture(monkeypatch)
    build_agent(
        object(),
        model=_MODEL_SENTINEL,
        profile="public_only",
        state=None,
        history=[{"role": "user", "content": "HISTORY-MARKER-XYZ"}],
    )
    assert constructed[0]["system_prompt"] == SYSTEM_PROMPT
    assert "HISTORY-MARKER-XYZ" not in constructed[0]["system_prompt"]
    assert constructed[0]["messages"] == [
        {"role": "user", "content": [{"text": "HISTORY-MARKER-XYZ"}]}
    ]


# ---------------------------------------------------------------------------
# HF-11: no fabrication
# ---------------------------------------------------------------------------
def test_hf11_no_tool_or_clarification_fabrication_and_no_merging(monkeypatch):
    history = [
        {
            "role": "assistant",
            "content": "A1",
            "status": "completed",
            "clarification": "SHOULD-NOT-APPEAR",
            "task_id": "t1",
            "commits": [{"store": "libre_store", "product_id": "p"}],
            "blocked": [{"blocked": "budget"}],
        },
        {
            "role": "assistant",
            "content": None,
            "status": "clarification",
            "clarification": "Which one?",
            "commits": [{"store": "x"}],
        },
        {"role": "user", "content": "one", "extra": 1},
        {"role": "user", "content": "two"},
        {"role": "assistant", "content": "a2"},
        {"role": "assistant", "content": "a3"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "assistant", "content": [{"text": "A1"}]},
        {"role": "user", "content": [{"text": "one"}]},
        {"role": "user", "content": [{"text": "two"}]},
        {"role": "assistant", "content": [{"text": "a2"}]},
        {"role": "assistant", "content": [{"text": "a3"}]},
    ]
    for message in kwargs["messages"]:
        assert set(message) == {"role", "content"}
        for block in message["content"]:
            assert set(block) == {"text"}
    rendered = repr(kwargs["messages"])
    assert "SHOULD-NOT-APPEAR" not in rendered
    assert "Which one?" not in rendered
    assert "toolUse" not in rendered


# ---------------------------------------------------------------------------
# Mutation-hardening additions: survivors of the manual mutant enumeration
# ---------------------------------------------------------------------------
def test_hf04_missing_content_key_never_falls_back_to_clarification_or_text(
    monkeypatch,
):
    # HF-11 covers content=None + clarification ("or"-fallback). This pins
    # the missing-content-key shape, which a ``.get("content", <fallback>)``
    # mutant would pass HF-11 with, and any "text"-key fallback.
    history = [
        {
            "role": "assistant",
            "status": "clarification",
            "clarification": "Which one?",
            "commits": [{"store": "x"}],
        },
        {"role": "user", "text": "text-key-value"},
        {"role": "assistant", "text": "text-key-assistant"},
        {"role": "user", "clarification": "clarification-user"},
        {"role": "user", "content": "kept"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [{"role": "user", "content": [{"text": "kept"}]}]


def test_hf11_duplicate_identical_entries_emitted_twice_no_dedup(monkeypatch):
    # A dedup-by-(role, content) mutant collapses these; a merge-consecutive
    # mutant joins them. Both must stay separate, in order.
    history = [
        {"role": "user", "content": "same"},
        {"role": "user", "content": "same"},
        {"role": "assistant", "content": "same"},
        {"role": "assistant", "content": "same"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"text": "same"}]},
        {"role": "user", "content": [{"text": "same"}]},
        {"role": "assistant", "content": [{"text": "same"}]},
        {"role": "assistant", "content": [{"text": "same"}]},
    ]


def test_hf04_non_dict_mapping_entry_skipped(monkeypatch):
    # Pins ``isinstance(entry, dict)`` exactly: a Mapping-tolerant mutant
    # would admit this UserDict (a Mapping, but not a dict).
    history = [
        UserDict(role="user", content="mapping-not-dict"),
        {"role": "user", "content": "kept"},
    ]
    kwargs = _build_captured(monkeypatch, history=history)
    assert kwargs["messages"] == [{"role": "user", "content": [{"text": "kept"}]}]


def test_hf03_runner_passes_tuple_history_through_as_is():
    # Pins the runner's bare truthiness gate: a list-only ``isinstance``
    # mutant at the runner layer would silently drop tuple history
    # (HF-04's tuple case only exercises build_agent directly).
    stored = (
        {"role": "user", "content": "t1"},
        {"role": "assistant", "content": "t2"},
    )
    runner, factory, _tools = make_runner(FakeAgent())
    runner.run(make_request(history=stored))
    assert factory.calls[0]["history"] is stored


def _mutate_history_nested_sync(request):
    request.history[1]["commits"].append({"store": "EVIL-LIST"})
    request.history[1]["commits"][0]["store"] = "EVIL-NESTED"


def test_hf09_sync_runner_mutating_nested_history_leaks_nothing_to_record():
    # HF-09's top-level content reassignment kills list()/alias copies but
    # not a per-entry ``dict(entry)`` copy, which still shares the nested
    # commits list. Only deepcopy isolates this mutation.
    stack = build_stack()
    session_id, task1 = _first_turn(stack.client)

    stack.runner.during_turn = _mutate_history_nested_sync
    second = stack.client.post(
        "/chat", json={"session_id": session_id, "message": "M2"}, headers=AUTH_A
    )
    assert second.status_code == 200, second.text
    captured = stack.runner.requests[1].history
    assert captured[1]["commits"][0]["store"] == "EVIL-NESTED"
    assert captured[1]["commits"][-1] == {"store": "EVIL-LIST"}
    record = stack.session_store.get(session_id)
    assert record.history == _expected_prior(task1) + [
        {"role": "user", "content": "M2"},
        _expected_assistant(second.json()["task_id"]),
    ]


def _mutate_history_nested_worker(request):
    request.history[1]["commits"].append({"store": "EVIL-LIST"})


def test_hf09_worker_runner_mutating_nested_history_leaks_nothing_to_session():
    # Worker twin of the sync nested-mutation case: a per-entry
    # ``dict(entry)`` copy of fresh.history would share _A1's commits list.
    runner = FakeRunner(during=_mutate_history_nested_worker)
    stack, seeded, result = _handled_worker_turn(runner=runner)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert runner.requests[0].history[1]["commits"] == [{"store": "EVIL-LIST"}]
    session = stack.sessions.get(seeded.session_id)
    assert session.history[:2] == [_U1, _A1]
    assert len(session.history) == 4

