"""Paid-tool seller timeout + pre-warm pins (TMO-01..14).

Offline only: fake httpx clients/transports, ``make_stack`` composition
with scripted transports raising ``SellerTimeoutError``, and a fake
``agent_factory`` for the turn runner. No network, KMS, or LLM.
"""

import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest
from conftest import TASK_ID, make_stack

from buyer_api.paid import (
    HttpxSellerTransport,
    SellerTimeoutError,
    TransportResponse,
)
from buyer_api.stores import AccountSettings
from buyer_api.tools import PaidTools
from buyer_api.turn_runner import StrandsTurnRunner, TurnRequest
from shared_python.in_memory_ledger import InMemoryLedger


# ---------------------------------------------------------------------------
# Local fakes (timeout-aware; the conftest stubs predate the timeout kwarg)
# ---------------------------------------------------------------------------
class FakeHttpResponse:
    def __init__(self, status_code=200, body=None, headers=None):
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._body


class FakeHttpClient:
    """httpx.Client double recording kwargs; may raise a scripted error."""

    def __init__(self, response=None, error=None):
        self._response = response or FakeHttpResponse(200, {"ok": True})
        self._error = error
        self.calls: list[dict] = []

    def request(self, method, path, params=None, json=None, headers=None, **kw):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": params,
                "json": json,
                "headers": headers,
                "kwargs": dict(kw),
            }
        )
        if self._error is not None:
            raise self._error
        return self._response


def _correct_402_body():
    return {
        "accepts": [
            {
                "scheme": "exact",
                "amount": "20000",
                "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                "network": "eip155:84532",
                "pay_to": "0x" + "11" * 20,
                "extra": {"name": "USDC", "version": "2"},
            }
        ]
    }


class ScriptedTransport:
    """SellerTransport double: queued responses/errors, records every call."""

    def __init__(self, script, events=None, label="warm"):
        self._script = list(script)
        self.calls: list[dict] = []
        self._events = events
        self._label = label

    def request(
        self, method, path, params=None, json_body=None, headers=None, timeout=None
    ):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": params,
                "json_body": json_body,
                "headers": headers,
                "timeout": timeout,
            }
        )
        if self._events is not None:
            self._events.append(self._label)
        outcome = self._script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _counting_settle_spy(stack):
    """Wrap ``ledger.settle`` recording (success, was_cancelled) per call."""
    records: list[tuple] = []
    original = stack.ledger.settle

    def spy(task_id=None, tool_use_id=None, success=None, was_cancelled=None):
        records.append((success, was_cancelled))
        return original(
            task_id=task_id,
            tool_use_id=tool_use_id,
            success=success,
            was_cancelled=was_cancelled,
        )

    stack.ledger.settle = spy
    return records


def _shipping(stack, tool_use_id="tu-ship"):
    from buyer_api.paid import ShippingQuoteInput

    return stack.tools.shipping_quotes(
        TASK_ID,
        tool_use_id,
        ShippingQuoteInput(store="libre_store", postal_code="01310-000", cart=[]),
    )


# ---------------------------------------------------------------------------
# TMO-01: lazy client timeouts + injected-client identity
# ---------------------------------------------------------------------------
def test_tmo01_lazy_client_has_frozen_timeouts_and_is_cached():
    transport = HttpxSellerTransport("http://seller.invalid")
    client = transport._http_client()
    assert client.timeout.connect == 5.0
    assert client.timeout.read == 25.0
    assert client.timeout.write == 10.0
    assert client.timeout.pool == 5.0
    assert transport._http_client() is client


def test_tmo01_injected_client_used_as_is():
    fake = FakeHttpClient()
    transport = HttpxSellerTransport("http://seller.invalid", client=fake)
    assert transport._http_client() is fake


# ---------------------------------------------------------------------------
# TMO-02: httpx timeout translation; non-timeout errors propagate
# ---------------------------------------------------------------------------
def _httpx_request():
    return httpx.Request("GET", "http://seller.invalid/offers")


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("connect slow", request=_httpx_request()),
        httpx.ReadTimeout("read slow", request=_httpx_request()),
        httpx.WriteTimeout("write slow", request=_httpx_request()),
        httpx.PoolTimeout("pool slow", request=_httpx_request()),
    ],
)
def test_tmo02_each_httpx_timeout_becomes_seller_timeout(error):
    transport = HttpxSellerTransport(
        "http://seller.invalid", client=FakeHttpClient(error=error)
    )
    with pytest.raises(SellerTimeoutError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value.__cause__ is error
    assert str(excinfo.value) == str(error)


def test_tmo02_timeout_without_request_attr_still_translates():
    # httpx.ReadTimeout("slow") raises RuntimeError on `.request` access;
    # translation must use str(exc) only and never touch `.request`.
    error = httpx.ReadTimeout("slow")
    transport = HttpxSellerTransport(
        "http://seller.invalid", client=FakeHttpClient(error=error)
    )
    with pytest.raises(SellerTimeoutError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value.__cause__ is error
    assert str(excinfo.value) == "slow"


def test_tmo02_connect_error_propagates_unchanged():
    error = httpx.ConnectError("refused", request=_httpx_request())
    transport = HttpxSellerTransport(
        "http://seller.invalid", client=FakeHttpClient(error=error)
    )
    with pytest.raises(httpx.ConnectError) as excinfo:
        transport.request("GET", "/offers")
    assert excinfo.value is error


# ---------------------------------------------------------------------------
# TMO-03: lazy httpx import + timeout kwarg forwarding shape
# ---------------------------------------------------------------------------
def test_tmo03_importing_paid_does_not_import_httpx():
    code = (
        "import sys, buyer_api.paid;"
        "assert 'httpx' not in sys.modules, 'httpx leaked'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


def test_tmo03_timeout_omitted_when_none_forwarded_when_given():
    fake = FakeHttpClient()
    transport = HttpxSellerTransport("http://seller.invalid", client=fake)
    transport.request("GET", "/x")
    transport.request("GET", "/offers", timeout=2.0)
    assert fake.calls[0]["kwargs"] == {}
    assert fake.calls[1]["kwargs"] == {"timeout": 2.0}


# ---------------------------------------------------------------------------
# TMO-04/05/06/14: executor timeout results (exact dict, one settle)
# ---------------------------------------------------------------------------
def test_tmo04_unsigned_timeout_exact_dict_and_single_release_settle():
    stub = ScriptedTransport([SellerTimeoutError("slow")])
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    result = _shipping(stack, "tu-tmo04")

    assert result == {"blocked": "timeout", "tool": "shipping_quotes"}
    assert set(result) == {"blocked", "tool"}
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert len(stub.calls) == 1
    assert [c["path"] for c in stub.calls] == ["/entregas/cotacoes"]
    assert "/offers" not in [c["path"] for c in stub.calls]
    assert settles == [(False, False)]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_tmo05_retry_timeout_exact_dict_after_one_sign():
    stub = ScriptedTransport(
        [
            TransportResponse(402, _correct_402_body(), {}),
            SellerTimeoutError("slow retry"),
        ]
    )
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    result = _shipping(stack, "tu-tmo05")

    assert result == {"blocked": "timeout", "tool": "shipping_quotes"}
    assert set(result) == {"blocked", "tool"}
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0
    assert len(stub.calls) == 2
    assert [c["path"] for c in stub.calls] == [
        "/entregas/cotacoes",
        "/entregas/cotacoes",
    ]
    assert "/offers" not in [c["path"] for c in stub.calls]
    assert settles == [(False, False)]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


# ---------------------------------------------------------------------------
# TMO-08/09: warm_seller shape + swallow-everything
# ---------------------------------------------------------------------------
def test_tmo08_warm_seller_issues_one_offers_get_with_2s_timeout():
    stub = ScriptedTransport([TransportResponse(200, {"routes": []}, {})])
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    assert stack.executor.warm_seller() is None

    assert stub.calls == [
        {
            "method": "GET",
            "path": "/offers",
            "params": None,
            "json_body": None,
            "headers": None,
            "timeout": 2.0,
        }
    ]
    assert settles == []
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


@pytest.mark.parametrize(
    "outcome",
    [
        SellerTimeoutError("slow"),
        RuntimeError("boom"),
        TypeError("bad type"),
        TransportResponse(500, {"detail": "broken"}, {}),
    ],
)
def test_tmo09_warm_seller_swallows_every_transport_failure(outcome):
    stub = ScriptedTransport([outcome])
    stack = make_stack(cap=1.00, transport=stub)

    assert stack.executor.warm_seller() is None

    assert len(stub.calls) == 1
    assert stub.calls[0]["path"] == "/offers"
    assert stub.calls[0]["timeout"] == 2.0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


# ---------------------------------------------------------------------------
# TMO-07/10/11/12/13: turn-runner pre-warm wiring
# ---------------------------------------------------------------------------
class FakeResult:
    def __str__(self):
        return "assistant reply"


class FakeAgent:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return FakeResult()


class RecordingAgentFactory:
    def __init__(self, events):
        self._events = events
        self.agent = FakeAgent()
        self.calls: list[dict] = []

    def __call__(self, **kwargs):
        self._events.append("agent_factory")
        self.calls.append(kwargs)
        return self.agent


def make_turn_request(**overrides):
    fields = {
        "message": "buy a phone",
        "task_id": TASK_ID,
        "session_id": "session-1",
        "user_id": "user-1",
        "invocation_state": {
            "user_id": "user-1",
            "task_id": TASK_ID,
            "user_postal_code": None,
            "shipping_method": "standard",
            "customer_profile": {},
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
            customer_profile={},
            per_turn_spending_usdc=0.05,
        ),
    }
    fields.update(overrides)
    return TurnRequest(**fields)


def _bound_paid_tools(stack):
    return [
        stack.tools.aggregator_coupons,
        stack.tools.store_applicable_coupons,
        stack.tools.shipping_quotes,
    ]


def _run_with_tools(tools, events, **runner_kwargs):
    factory = RecordingAgentFactory(events)
    tools_factory = (lambda request: tools) if tools is not None else None
    runner_kwargs.setdefault("agent_factory", factory)
    if tools_factory is not None:
        runner_kwargs.setdefault("tools_factory", tools_factory)
    runner = StrandsTurnRunner(**runner_kwargs)
    outcome = runner.run(make_turn_request())
    return outcome, factory


def test_tmo10_one_owner_three_bound_tools_warm_once_before_agent():
    events: list[str] = []
    stub = ScriptedTransport(
        [TransportResponse(200, {}, {})], events=events, label="warm"
    )
    stack = make_stack(cap=1.00, transport=stub)

    outcome, factory = _run_with_tools(_bound_paid_tools(stack), events)

    assert events == ["warm", "agent_factory"]
    assert stub.calls == [
        {
            "method": "GET",
            "path": "/offers",
            "params": None,
            "json_body": None,
            "headers": None,
            "timeout": 2.0,
        }
    ]
    assert factory.calls[0]["paid_tools"] == _bound_paid_tools(stack)
    assert outcome.status == "completed"
    assert outcome.text == "assistant reply"
    assert outcome.blocked == []


def test_tmo10_two_distinct_owners_warm_once_each_before_agent():
    events: list[str] = []
    stub_a = ScriptedTransport(
        [TransportResponse(200, {}, {})], events=events, label="warm-a"
    )
    stub_b = ScriptedTransport(
        [TransportResponse(200, {}, {})], events=events, label="warm-b"
    )
    stack_a = make_stack(cap=1.00, transport=stub_a)
    stack_b = make_stack(cap=1.00, transport=stub_b)
    tools = [
        stack_a.tools.aggregator_coupons,
        stack_b.tools.shipping_quotes,
        stack_a.tools.store_applicable_coupons,
    ]

    outcome, _factory = _run_with_tools(tools, events)

    assert events == ["warm-a", "warm-b", "agent_factory"]
    assert len(stub_a.calls) == 1 and stub_a.calls[0]["path"] == "/offers"
    assert len(stub_b.calls) == 1 and stub_b.calls[0]["path"] == "/offers"
    assert outcome.blocked == []


def test_tmo11_real_executor_transport_runtime_error_never_fails_turn():
    events: list[str] = []
    stub = ScriptedTransport([RuntimeError("offers boom")], events=events)
    stack = make_stack(cap=1.00, transport=stub)

    outcome, factory = _run_with_tools(_bound_paid_tools(stack), events)

    assert outcome.status == "completed"
    assert outcome.blocked == []
    assert len(stub.calls) == 1
    assert len(factory.agent.calls) == 1
    assert events == ["warm", "agent_factory"]


def test_tmo11_fake_executor_warm_seller_raising_never_fails_turn():
    events: list[str] = []
    stub = ScriptedTransport([TransportResponse(200, {}, {})])
    stack = make_stack(cap=1.00, transport=stub)
    tools = PaidTools(stack.executor)

    class ExplodingExecutor:
        def __init__(self):
            self.warm_calls = 0

        def warm_seller(self):
            self.warm_calls += 1
            events.append("warm")
            raise RuntimeError("warm boom")

    fake_executor = ExplodingExecutor()
    tools.executor = fake_executor

    outcome, factory = _run_with_tools([tools.aggregator_coupons], events)

    assert outcome.status == "completed"
    assert outcome.blocked == []
    assert fake_executor.warm_calls == 1
    assert len(factory.agent.calls) == 1
    assert events == ["warm", "agent_factory"]


def test_tmo11_fake_executor_missing_warm_seller_never_fails_turn():
    events: list[str] = []
    stub = ScriptedTransport([TransportResponse(200, {}, {})])
    stack = make_stack(cap=1.00, transport=stub)
    tools = PaidTools(stack.executor)
    tools.executor = SimpleNamespace()

    outcome, factory = _run_with_tools([tools.shipping_quotes], events)

    assert outcome.status == "completed"
    assert outcome.blocked == []
    assert stub.calls == []
    assert len(factory.agent.calls) == 1


def test_tmo12_no_tools_factory_means_zero_transport_calls():
    events: list[str] = []
    stub = ScriptedTransport([], events=events)
    make_stack(cap=1.00, transport=stub)

    outcome, factory = _run_with_tools(None, events)

    assert outcome.status == "completed"
    assert outcome.blocked == []
    assert stub.calls == []
    assert factory.calls[0]["paid_tools"] == []


def test_tmo12_empty_and_sentinel_tools_mean_zero_warm_calls():
    stub = ScriptedTransport([])
    make_stack(cap=1.00, transport=stub)
    for tools in ([], [object()]):
        events: list[str] = []
        outcome, factory = _run_with_tools(list(tools), events)
        assert outcome.status == "completed"
        assert outcome.blocked == []
        assert stub.calls == []
        assert len(factory.agent.calls) == 1


def test_tmo13_public_only_profile_still_warms_paid_inventory_once():
    events: list[str] = []
    stub = ScriptedTransport(
        [TransportResponse(200, {}, {})], events=events, label="warm"
    )
    stack = make_stack(cap=1.00, transport=stub)

    outcome, factory = _run_with_tools(
        _bound_paid_tools(stack), events, profile="public_only"
    )

    assert events == ["warm", "agent_factory"]
    assert len(stub.calls) == 1
    assert factory.calls[0]["profile"] == "public_only"
    assert outcome.status == "completed"
    assert outcome.blocked == []


# ---------------------------------------------------------------------------
# Hardening pins: survivor closures (forwarding edges, per-tool timeout
# dicts, non-timeout propagation, BaseException scope, None inventory)
# ---------------------------------------------------------------------------
def test_tmo02_seller_timeout_error_direct_exception_subclass():
    assert SellerTimeoutError.__bases__ == (Exception,)


def test_tmo01_injected_client_left_untouched():
    fake = FakeHttpClient()
    fake.timeout = "sentinel"
    transport = HttpxSellerTransport("http://seller.invalid", client=fake)
    assert transport._http_client() is fake
    assert fake.timeout == "sentinel"
    transport.request("GET", "/x")
    assert transport._http_client() is fake
    assert fake.timeout == "sentinel"


def test_tmo03_zero_timeout_forwarded_with_params_json_headers():
    fake = FakeHttpClient()
    transport = HttpxSellerTransport("http://seller.invalid", client=fake)
    transport.request(
        "POST",
        "/x",
        params={"a": 1},
        json_body={"b": 2},
        headers={"X": "y"},
        timeout=0.0,
    )
    assert fake.calls == [
        {
            "method": "POST",
            "path": "/x",
            "params": {"a": 1},
            "json": {"b": 2},
            "headers": {"X": "y"},
            "kwargs": {"timeout": 0.0},
        }
    ]


def test_tmo04_unsigned_timeout_dict_uses_actual_tool_name():
    from buyer_api.paid import AggregatorCouponsInput

    stub = ScriptedTransport([SellerTimeoutError("slow")])
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    result = stack.tools.aggregator_coupons(
        TASK_ID, "tu-tmo04-agg", AggregatorCouponsInput(product_id="fone-xyz")
    )

    assert result == {"blocked": "timeout", "tool": "aggregator_coupons"}
    assert settles == [(False, False)]
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert [c["path"] for c in stub.calls] == ["/agregador/cupons"]
    assert [c["timeout"] for c in stub.calls] == [None]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_tmo05_retry_timeout_dict_uses_actual_tool_name():
    from buyer_api.paid import AggregatorCouponsInput

    body_402 = _correct_402_body()
    body_402["accepts"][0]["amount"] = "10000"  # aggregator_coupons price
    stub = ScriptedTransport(
        [
            TransportResponse(402, body_402, {}),
            SellerTimeoutError("slow retry"),
        ]
    )
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    result = stack.tools.aggregator_coupons(
        TASK_ID,
        "tu-tmo05-agg",
        AggregatorCouponsInput(product_id="fone-xyz"),
    )

    assert result == {"blocked": "timeout", "tool": "aggregator_coupons"}
    assert settles == [(False, False)]
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0
    assert [c["path"] for c in stub.calls] == [
        "/agregador/cupons",
        "/agregador/cupons",
    ]
    assert [c["timeout"] for c in stub.calls] == [None, None]
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_tmo04_unsigned_non_timeout_error_propagates_unchanged():
    error = RuntimeError("seller boom")
    stub = ScriptedTransport([error])
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    with pytest.raises(RuntimeError) as excinfo:
        _shipping(stack, "tu-tmo04-err")

    assert excinfo.value is error
    assert settles == []
    assert stack.kms.calls == 0
    assert stack.recorder.count == 0
    assert len(stub.calls) == 1


def test_tmo05_retry_non_timeout_error_propagates_unchanged():
    error = RuntimeError("retry boom")
    stub = ScriptedTransport(
        [TransportResponse(402, _correct_402_body(), {}), error]
    )
    stack = make_stack(cap=1.00, transport=stub)
    settles = _counting_settle_spy(stack)

    with pytest.raises(RuntimeError) as excinfo:
        _shipping(stack, "tu-tmo05-err")

    assert excinfo.value is error
    assert settles == []
    assert stack.kms.calls == 1
    assert stack.recorder.count == 0
    assert len(stub.calls) == 2


def test_tmo09_warm_seller_base_exception_propagates():
    stub = ScriptedTransport([KeyboardInterrupt()])
    stack = make_stack(cap=1.00, transport=stub)

    with pytest.raises(KeyboardInterrupt):
        stack.executor.warm_seller()

    assert len(stub.calls) == 1
    assert stub.calls[0]["path"] == "/offers"
    assert stub.calls[0]["timeout"] == 2.0


def test_tmo11_runner_base_exception_from_warm_seller_propagates():
    events: list[str] = []
    stub = ScriptedTransport([TransportResponse(200, {}, {})])
    stack = make_stack(cap=1.00, transport=stub)
    tools = PaidTools(stack.executor)

    class InterruptingExecutor:
        def warm_seller(self):
            events.append("warm")
            raise KeyboardInterrupt()

    tools.executor = InterruptingExecutor()
    factory = RecordingAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: [tools.aggregator_coupons],
        agent_factory=factory,
    )

    with pytest.raises(KeyboardInterrupt):
        runner.run(make_turn_request())

    assert events == ["warm"]
    assert factory.calls == []
    assert stub.calls == []


def test_tmo12_none_tools_inventory_never_warms_and_turn_completes():
    events: list[str] = []
    stub = ScriptedTransport([])
    make_stack(cap=1.00, transport=stub)
    factory = RecordingAgentFactory(events)
    runner = StrandsTurnRunner(
        tools_factory=lambda request: None, agent_factory=factory
    )

    outcome = runner.run(make_turn_request())

    assert outcome.status == "completed"
    assert outcome.blocked == []
    assert stub.calls == []
    assert events == ["agent_factory"]
    assert factory.calls[0]["paid_tools"] is None
