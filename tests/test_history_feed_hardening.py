"""Root mirror for the history-feed slice (mutmut-collected).

The mutmut sandbox collects only root ``tests/``, so this file re-pins
the killing predicates of ``apps/buyer-api/tests/test_history_feed.py``
(HF-01..HF-11) over the same seams with compact in-file doubles: the
flatten rules, the 50-entry pre-flatten window, and verbatim text via
captured ``Agent`` kwargs; ``messages`` omission in ``build_agent``;
the runner's conditional ``history`` kwarg (list and tuple); and the
worker ``_run_claimed`` history plumbing (value carriage plus
deep-copy isolation against nested mutation).
"""

import copy
from collections import UserDict
from types import SimpleNamespace

from test_buyer_worker_hardening import (
    MirrorRunner,
    mirror_event,
    mirror_seed,
    mirror_stack,
)

from buyer_api.agent import _HISTORY_FEED_LIMIT, build_agent
from buyer_api.stores import AccountSettings
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger


def _captured_kwargs(monkeypatch, history):
    import strands

    made = []

    class _StandInAgent:
        def __init__(self, **kwargs):
            made.append(kwargs)

    monkeypatch.setattr(strands, "Agent", _StandInAgent)
    build_agent(object(), model=object(), profile="public_only", history=history)
    assert len(made) == 1
    return made[0]


def test_flatten_rules_skip_and_verbatim(monkeypatch):
    padded = "  alpha padded  "
    history = [
        "junk-entry",
        UserDict(role="user", content="mapping-entry"),
        {"role": "system", "content": "sys-text"},
        {"role": "user", "content": 123},
        {"role": "assistant", "content": "   "},
        {"role": "assistant", "clarification": "pick one"},
        {"role": "user", "text": "text-key"},
        {"role": "user", "content": padded, "extra": {"k": 1}},
        {"role": "assistant", "content": "beta reply", "status": "completed"},
        {"role": "user", "content": padded},
    ]
    kwargs = _captured_kwargs(monkeypatch, history)
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"text": padded}]},
        {"role": "assistant", "content": [{"text": "beta reply"}]},
        {"role": "user", "content": [{"text": padded}]},
    ]


def test_cap_keeps_last_50_stored_entries_pre_flatten(monkeypatch):
    assert _HISTORY_FEED_LIMIT == 50
    many = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"turn-{i}"}
        for i in range(51)
    ]
    messages = _captured_kwargs(monkeypatch, many)["messages"]
    assert len(messages) == 50
    assert messages[0] == {"role": "assistant", "content": [{"text": "turn-1"}]}
    assert messages[-1] == {"role": "user", "content": [{"text": "turn-50"}]}

    burned = [{"role": "user", "content": "stale"}]
    burned += [{"role": "system", "content": f"noise-{i}"} for i in range(49)]
    burned.append({"role": "user", "content": "fresh"})
    assert _captured_kwargs(monkeypatch, burned)["messages"] == [
        {"role": "user", "content": [{"text": "fresh"}]}
    ]


def test_build_agent_omits_messages_for_empty_or_invalid_history(monkeypatch):
    for history in (None, [], "junk", {"role": "user", "content": "x"}, 42):
        kwargs = _captured_kwargs(monkeypatch, history)
        assert "messages" not in kwargs
        assert set(kwargs) == {"model", "tools", "system_prompt", "hooks", "state"}


class _FakeAgent:
    def __call__(self, message, invocation_state=None):
        return "fake-answer"


class _FakeFactory:
    def __init__(self):
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeAgent()


_MISSING = object()


def _request(history=_MISSING):
    request = TurnRequest(
        message="next please",
        task_id="t-1",
        session_id="s-1",
        user_id="u-1",
        invocation_state={},
        ledger=InMemoryLedger(),
        agent_state={},
        settings_snapshot=AccountSettings(),
    )
    if history is not _MISSING:
        request.history = history
    return request


def _run_with(request):
    factory = _FakeFactory()
    runner = StrandsTurnRunner(model="fake-model", agent_factory=factory)
    runner.run(request)
    return factory.calls[0]


def test_runner_forwards_history_verbatim():
    stored = [
        {"role": "user", "content": "earlier q", "extra": [1, 2]},
        {"role": "assistant", "content": "earlier a", "commits": [{"store": "s"}]},
    ]
    kwargs = _run_with(_request(history=stored))
    assert kwargs["history"] is stored


def test_runner_forwards_tuple_history():
    stored = ({"role": "user", "content": "tuple q"},)
    kwargs = _run_with(_request(history=stored))
    assert kwargs["history"] is stored


def test_runner_omits_history_when_empty_none_or_absent():
    assert "history" not in _run_with(_request(history=[]))
    assert "history" not in _run_with(_request(history=None))
    bare = SimpleNamespace(
        message="m",
        task_id="t",
        session_id="s",
        user_id="u",
        invocation_state={},
        ledger=InMemoryLedger(),
        agent_state={},
        settings_snapshot=AccountSettings(),
    )
    assert "history" not in _run_with(bare)


_PRIOR = [
    {"role": "user", "content": "earlier question"},
    {
        "role": "assistant",
        "content": "earlier answer",
        "commits": [{"store": "mirror_store"}],
    },
]


def _seeded_worker_stack(runner):
    stack = mirror_stack(runner=runner)
    seeded = mirror_seed(stack)
    stack.sessions._by_id[seeded.session_id].history = copy.deepcopy(_PRIOR)
    return stack, seeded


def test_worker_request_history_carries_prior_entries():
    seen = []
    runner = MirrorRunner(during=lambda request: seen.append(request.history))
    stack, seeded = _seeded_worker_stack(runner)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert seen == [_PRIOR]


def test_worker_history_copy_isolated_from_nested_mutation():
    seen = []

    def tamper(request):
        seen.append(request.history)
        request.history[0]["content"] = "tampered"
        request.history[1]["commits"][0]["store"] = "tampered-store"

    runner = MirrorRunner(during=tamper)
    stack, seeded = _seeded_worker_stack(runner)

    result = stack.worker.handle(mirror_event(seeded.task_id), None)

    assert result["results"] == [{"task_id": seeded.task_id, "status": "completed"}]
    assert seen[0][1]["commits"][0]["store"] == "tampered-store"
    session = stack.sessions.get(seeded.session_id)
    assert session.history[:2] == _PRIOR
