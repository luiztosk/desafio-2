"""Root hardener pins for ``buyer_api.agent._hooks_for`` (mutation loop-back).

Direct composition pins: hook order (budget guard, progress, tool
trajectory), each factory's identity result appended verbatim, each
factory called with the exact object passed in (never None), and the
``is not None`` gates (falsy-but-set values still append). These kill
mutants replacing a factory call with ``None``, calling a factory
with ``None``, or dropping/reordering an append. Production code is
untouched; factories are monkeypatched on the agent module so no
strands Agent is constructed.
"""

from buyer_api import agent as agent_module


def _install_factories(monkeypatch):
    calls = []
    created = {"budget": object(), "progress": object(), "trajectory": object()}

    def make(name):
        def factory(arg):
            calls.append((name, arg))
            return created[name]

        return factory

    monkeypatch.setattr(agent_module, "create_budget_guard", make("budget"))
    monkeypatch.setattr(agent_module, "create_progress_hook", make("progress"))
    monkeypatch.setattr(agent_module, "create_tool_trajectory_hook", make("trajectory"))
    return calls, created


def test_hooks_for_budget_only_when_progress_and_trajectory_none(monkeypatch):
    calls, created = _install_factories(monkeypatch)
    ledger = object()
    hooks = agent_module._hooks_for(ledger, None, None)
    assert hooks == [created["budget"]]
    assert calls == [("budget", ledger)]


def test_hooks_for_progress_hook_appended_with_exact_emitter(monkeypatch):
    calls, created = _install_factories(monkeypatch)
    ledger, emitter = object(), object()
    hooks = agent_module._hooks_for(ledger, emitter, None)
    assert hooks == [created["budget"], created["progress"]]
    assert calls == [("budget", ledger), ("progress", emitter)]


def test_hooks_for_trajectory_hook_appended_with_exact_collector(monkeypatch):
    calls, created = _install_factories(monkeypatch)
    ledger, collector = object(), object()
    hooks = agent_module._hooks_for(ledger, None, collector)
    assert hooks == [created["budget"], created["trajectory"]]
    assert calls == [("budget", ledger), ("trajectory", collector)]


def test_hooks_for_order_is_budget_progress_trajectory(monkeypatch):
    calls, created = _install_factories(monkeypatch)
    ledger, emitter, collector = object(), object(), object()
    hooks = agent_module._hooks_for(ledger, emitter, collector)
    assert hooks == [created["budget"], created["progress"], created["trajectory"]]
    assert calls == [
        ("budget", ledger),
        ("progress", emitter),
        ("trajectory", collector),
    ]


def test_hooks_for_falsy_but_not_none_values_still_append(monkeypatch):
    calls, created = _install_factories(monkeypatch)
    ledger = object()
    hooks = agent_module._hooks_for(ledger, 0, "")
    assert hooks == [created["budget"], created["progress"], created["trajectory"]]
    assert calls == [("budget", ledger), ("progress", 0), ("trajectory", "")]
