"""``StrandsTurnRunner`` construction-conformance tests (Plan 24 §2.5, 4.4c-b).

Offline only: a fake ``agent_factory`` records its kwargs and returns a
fake agent callable returning a fake result in the real shape used by
``benchmarks/run.py`` (called as ``agent(message, invocation_state=...)``,
output read as ``str(response)``). No real strands, LLM, network, or KMS
is involved — importing the runner/test module never imports ``strands``.
The frozen ACC-008/012/013/058/059/060 bindings are a later step; these
tests pin only the production runner's construction and outcome mapping.
"""

import subprocess
import sys
from typing import Any

import pytest

from buyer_api.agent import build_agent
from buyer_api.stores import AccountSettings
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

PROFILE = {"first_purchase": ["libre_store"]}


class FakeResult:
    """Agent result double: only ``str()`` carries the reply text."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __str__(self) -> str:
        return self._text


class FakeAgent:
    """Callable agent double recording calls; may mutate state mid-call."""

    def __init__(self, text: str = "assistant reply", on_call: Any = None) -> None:
        self.text = text
        self.on_call = on_call
        self.calls: list[tuple[tuple, dict]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> FakeResult:
        self.calls.append((args, kwargs))
        if self.on_call is not None:
            self.on_call()
        return FakeResult(self.text)


class FakeAgentFactory:
    """``agent_factory`` double recording the construction kwargs."""

    def __init__(self, agent: FakeAgent) -> None:
        self.agent = agent
        self.calls: list[dict] = []

    def __call__(self, **kwargs: Any) -> FakeAgent:
        self.calls.append(kwargs)
        return self.agent


class RecordingToolsFactory:
    """``tools_factory`` double returning a fixed list, recording requests."""

    def __init__(self, tools: list) -> None:
        self.tools = tools
        self.requests: list[TurnRequest] = []

    def __call__(self, request: TurnRequest) -> list:
        self.requests.append(request)
        return self.tools


def make_request(**overrides: Any) -> TurnRequest:
    fields: dict[str, Any] = {
        "message": "buy a phone",
        "task_id": "task-1",
        "session_id": "session-1",
        "user_id": "user-1",
        "invocation_state": {
            "user_id": "user-1",
            "task_id": "task-1",
            "user_postal_code": None,
            "shipping_method": "standard",
            "customer_profile": dict(PROFILE),
            "usage_limits": {"remaining_credits": 1000},
        },
        "ledger": InMemoryLedger(),
        "agent_state": {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
        "settings_snapshot": AccountSettings(
            postal_code=None,
            shipping_method="standard",
            customer_profile=dict(PROFILE),
            per_turn_spending_usdc=0.05,
        ),
    }
    fields.update(overrides)
    return TurnRequest(**fields)


def make_runner(agent: FakeAgent, tools: list | None = None, model: Any = "fake-model"):
    factory = FakeAgentFactory(agent)
    tools_factory = RecordingToolsFactory(tools if tools is not None else [object()])
    runner = StrandsTurnRunner(
        model=model, tools_factory=tools_factory, agent_factory=factory
    )
    return runner, factory, tools_factory


# ---------------------------------------------------------------------------
# Construction: request seams flow into the agent factory call verbatim
# ---------------------------------------------------------------------------
def test_run_constructs_agent_from_request_and_maps_outcome():
    agent = FakeAgent(text="here is your phone")
    sentinel_tools = [object(), object()]
    runner, factory, tools_factory = make_runner(agent, tools=sentinel_tools)
    request = make_request()

    outcome = runner.run(request)

    assert len(tools_factory.requests) == 1
    assert tools_factory.requests[0] is request
    assert len(factory.calls) == 1
    kwargs = factory.calls[0]
    assert set(kwargs) == {"ledger", "model", "profile", "state", "paid_tools"}
    assert kwargs["ledger"] is request.ledger
    assert kwargs["model"] == "fake-model"
    # ``profile`` is build_agent's tool-profile name (default "all") —
    # never the customer-profile dict, which travels in invocation_state.
    assert kwargs["profile"] == "all"
    assert isinstance(kwargs["profile"], str)
    assert kwargs["state"] is request.agent_state
    assert kwargs["paid_tools"] is sentinel_tools

    assert len(agent.calls) == 1
    args, call_kwargs = agent.calls[0]
    assert args == (request.message,)
    assert set(call_kwargs) == {"invocation_state"}
    assert call_kwargs["invocation_state"] is request.invocation_state

    assert outcome.status == "completed"
    assert outcome.text == "here is your phone"
    assert isinstance(outcome.text, str)
    assert outcome.clarification is None
    assert outcome.commits == []
    assert outcome.blocked == []
    assert outcome.unsettled == []


def test_run_default_model_omitted_and_defaults_are_wired():
    request = make_request()
    agent = FakeAgent()
    factory = FakeAgentFactory(agent)
    runner = StrandsTurnRunner(agent_factory=factory)

    runner.run(request)

    kwargs = factory.calls[0]
    # model=None is a sentinel: the kwarg is omitted entirely so
    # build_agent's own default model applies (never explicit None).
    assert "model" not in kwargs
    assert set(kwargs) == {"ledger", "profile", "state", "paid_tools"}
    assert kwargs["profile"] == "all"
    # No tools_factory injected: build_agent owns the free trio, so the
    # paid-tools list passed through is empty.
    assert kwargs["paid_tools"] == []
    assert kwargs["ledger"] is request.ledger
    assert kwargs["state"] is request.agent_state
    # Default agent factory is the real (lazy-strands) build_agent.
    assert StrandsTurnRunner()._agent_factory is build_agent


def test_run_custom_profile_and_model_pass_through():
    request = make_request()
    agent = FakeAgent()
    factory = FakeAgentFactory(agent)
    runner = StrandsTurnRunner(
        model="fake-model-x", profile="plus_shipping", agent_factory=factory
    )

    runner.run(request)

    kwargs = factory.calls[0]
    assert kwargs["model"] == "fake-model-x"
    assert kwargs["profile"] == "plus_shipping"
    assert kwargs["paid_tools"] == []


# ---------------------------------------------------------------------------
# Commits: read back from agent state after the call
# ---------------------------------------------------------------------------
def test_run_derives_commit_when_agent_locks_order_during_call():
    request = make_request()

    def lock_order() -> None:
        request.agent_state.update(
            {
                "product_id": "fone-xyz",
                "locked_store": "libre_store",
                "coupon_code": "PRIMEIRA30",
            }
        )

    runner, _factory, _tools = make_runner(FakeAgent(on_call=lock_order))
    outcome = runner.run(request)

    assert outcome.commits == [
        OrderCommit(
            store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
        )
    ]


def test_run_derives_commit_with_coupon_none():
    request = make_request()

    def lock_order() -> None:
        request.agent_state.update(
            {"product_id": "fone-xyz", "locked_store": "mara_stores"}
        )

    runner, _factory, _tools = make_runner(FakeAgent(on_call=lock_order))
    outcome = runner.run(request)

    assert len(outcome.commits) == 1
    assert outcome.commits[0].store == "mara_stores"
    assert outcome.commits[0].product_id == "fone-xyz"
    assert outcome.commits[0].coupon_code is None


@pytest.mark.parametrize(
    "locked",
    [
        {"product_id": "fone-xyz", "locked_store": None, "coupon_code": "X1"},
        {"product_id": None, "locked_store": "libre_store", "coupon_code": "X1"},
        {"product_id": None, "locked_store": None, "coupon_code": None},
    ],
)
def test_run_no_commit_when_lock_incomplete(locked):
    request = make_request(agent_state=dict(locked))
    runner, _factory, _tools = make_runner(FakeAgent())

    outcome = runner.run(request)

    assert outcome.commits == []


def test_turn_runner_imports_without_strands():
    code = (
        "import sys, buyer_api.turn_runner;"
        "assert 'strands' not in sys.modules, 'strands leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
