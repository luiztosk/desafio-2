"""Offline tests for benchmarks/chat_sequences.py (fake transport only)."""

import inspect
import re
import sys
from types import SimpleNamespace

import chat_sequences
import pytest
from chat_sequences import (
    ChatTransportError,
    HttpChatTransport,
    Sequence,
    SequenceResult,
    Step,
    banner_text,
    build_sequences,
    evaluate_step,
    main,
    print_banner,
    print_results,
    run_all,
    run_sequence,
)

import sim_data

FAKE_TOKEN = "fake-token-do-not-print-12345"
FULL_ENV = {
    "BUYER_API_BASE_URL": "https://api.example.test",
    "E2E_TEST_USERNAME": "user-1",
    "E2E_TEST_PASSWORD": "pass-1",
    "COGNITO_USER_POOL_CLIENT_ID": "client-1",
}


def _outcome(text="ok", commits=None):
    return {"text": text, "commits": list(commits or [])}


def _body(text="ok", session_id="session-1", commits=None):
    return {
        "task_id": "task-1",
        "session_id": session_id,
        "status": "completed",
        "outcome": {
            "text": text,
            "clarification": None,
            "commits": list(commits or []),
            "blocked": [],
        },
    }


def _simple_sequence(seq_id="simple-seq", pattern="ok"):
    return Sequence(
        id=seq_id, steps=(Step(message="hello", contains=(pattern,)),)
    )


def _two_turn_sequence():
    return Sequence(
        id="two-turn",
        steps=(
            Step(message="first", contains=("ok",)),
            Step(message="second", contains=("ok",)),
        ),
    )


def _sequence_by_id(sequences, seq_id):
    return next(s for s in sequences if s.id == seq_id)


class FakeTransport:
    def __init__(self, responses=None, failures_by_call=None):
        self.responses = list(responses or [])
        self.failures_by_call = dict(failures_by_call or {})
        self.calls = []

    def post_chat(self, session_id, message):
        call_index = len(self.calls)
        self.calls.append((session_id, message))
        if call_index in self.failures_by_call:
            raise self.failures_by_call[call_index]
        if self.responses:
            return self.responses.pop(0)
        return _body("")


class RecordingTokenProvider:
    def __init__(self, token=FAKE_TOKEN, error=None):
        self.token = token
        self.error = error
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.token


class RecordingTransportFactory:
    def __init__(self, transport):
        self.transport = transport
        self.tokens = []

    def __call__(self, token):
        self.tokens.append(token)
        return self.transport


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = _body("ok") if body is None else body

    def json(self):
        return self._body


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = FakeResponse() if response is None else response
        self.error = error
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


class FakeCognitoClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def initiate_auth(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeBoto3:
    def __init__(self, cognito_client):
        self.cognito_client = cognito_client
        self.client_calls = []

    def client(self, service_name, region_name=None):
        self.client_calls.append((service_name, region_name))
        return self.cognito_client


# --- price pattern -------------------------------------------------------


def test_price_pattern_accepts_dot_and_comma():
    pattern = chat_sequences._price_pattern(123.45)
    assert pattern == r"123[.,]45"
    assert re.search(pattern, "valor 123.45 reais")
    assert re.search(pattern, "valor 123,45 reais")
    assert not re.search(pattern, "valor 123,46 reais")


def test_price_pattern_whole_reais():
    assert chat_sequences._price_pattern(200.0) == r"200[.,]00"


# --- evaluate_step -------------------------------------------------------


def test_evaluate_contains_passes_case_insensitively():
    step = Step(message="m", contains=("PRIMEIRA30",))
    assert evaluate_step(step, _outcome("cupom primeira30 aplicado")) == []


def test_evaluate_contains_fails_when_pattern_missing():
    step = Step(message="m", contains=(r"999[.,]99",))
    reasons = evaluate_step(step, _outcome("sem preco aqui"))
    assert reasons == [r"missing pattern: 999[.,]99"]


def test_evaluate_contains_any_matches_second_pattern():
    step = Step(message="m", contains_any=(r"alpha", r"beta"))
    assert evaluate_step(step, _outcome("only beta wins")) == []


def test_evaluate_contains_any_fails_when_none_match():
    step = Step(message="m", contains_any=(r"alpha", r"beta"))
    reasons = evaluate_step(step, _outcome("gamma only"))
    assert len(reasons) == 1
    assert "alpha" in reasons[0] and "beta" in reasons[0]


def test_evaluate_forbids_passes_when_absent():
    step = Step(message="m", forbids=(r"sem acesso",))
    assert evaluate_step(step, _outcome("preco disponivel")) == []


def test_evaluate_forbids_fails_when_present():
    step = Step(message="m", forbids=(r"sem acesso|nao tenho acesso",))
    reasons = evaluate_step(step, _outcome("Desculpe, sem acesso ao catalogo"))
    assert len(reasons) == 1
    assert "forbidden" in reasons[0]


def test_evaluate_none_text_fails():
    step = Step(message="m", contains=("x",))
    reasons = evaluate_step(step, {"text": None, "commits": []})
    assert "missing outcome text" in reasons
    assert any("missing pattern" in reason for reason in reasons)


def test_evaluate_missing_outcome_fails():
    step = Step(message="m", contains=("x",), commits="present")
    reasons = evaluate_step(step, None)
    assert "missing outcome text" in reasons
    assert any("missing pattern" in reason for reason in reasons)
    assert any("commits present" in reason for reason in reasons)


def test_evaluate_missing_commits_key_is_empty():
    step = Step(message="m", commits="absent")
    assert evaluate_step(step, {"text": "ok"}) == []


@pytest.mark.parametrize(
    "step_kwargs,commits,should_pass",
    [
        (
            {"commits": "present", "commit_product_id": "fone-xyz"},
            [
                {"store": "mara_stores", "product_id": "fone-abc"},
                {"store": "libre_store", "product_id": "fone-xyz"},
            ],
            True,
        ),
        (
            {"commits": "present", "commit_product_id": "fone-xyz"},
            [],
            False,
        ),
        (
            {"commits": "present", "commit_product_id": "fone-xyz"},
            [{"store": "libre_store", "product_id": "fone-abc"}],
            False,
        ),
        ({"commits": "absent"}, [], True),
        (
            {"commits": "absent"},
            [{"store": "libre_store", "product_id": "fone-xyz"}],
            False,
        ),
        (
            {},
            [{"store": "libre_store", "product_id": "fone-xyz"}],
            True,
        ),
        (
            {"commit_product_id": "fone-xyz"},
            [{"store": "libre_store", "product_id": "fone-xyz"}],
            True,
        ),
        ({"commit_product_id": "fone-xyz"}, [], False),
        (
            {
                "commits": "present",
                "commit_product_id": "fone-xyz",
                "commit_store": "libre_store",
            },
            [{"store": "libre_store", "product_id": "fone-xyz"}],
            True,
        ),
        (
            {
                "commits": "present",
                "commit_product_id": "fone-xyz",
                "commit_store": "libre_store",
            },
            [{"store": "china_store", "product_id": "fone-xyz"}],
            False,
        ),
        (
            {"commits": "present", "commit_store": "libre_store"},
            [{"store": "libre_store", "product_id": "fone-abc"}],
            True,
        ),
        (
            {"commits": "present", "commit_store": "libre_store"},
            [{"store": "china_store", "product_id": "fone-abc"}],
            False,
        ),
    ],
)
def test_evaluate_commit_assertions(step_kwargs, commits, should_pass):
    step = Step(message="m", **step_kwargs)
    reasons = evaluate_step(step, _outcome("ok", commits))
    assert (reasons == []) is should_pass


# --- build_sequences derivation ------------------------------------------


def test_build_sequences_tracks_mutated_catalog_and_coupons():
    fake_catalog = {
        "fone-xyz": {
            "prices_by_store": {
                "china_store": 111.11,
                "libre_store": 222.22,
                "mara_stores": 55.55,
            }
        }
    }
    fake_coupons = {
        "FAKE10": {"store": "libre_store"},
        "CHINA5": {"store": "china_store"},
        "OTHER99": {"store": "unknown_store"},
    }
    sequences = build_sequences(fake_catalog, fake_coupons)
    seq1 = _sequence_by_id(sequences, "price-lookup-fone-xyz-china-store")
    assert seq1.steps[0].contains == (r"111[.,]11",)
    seq6 = _sequence_by_id(sequences, "best-price-across-stores-fone-xyz")
    assert seq6.steps[0].contains == (r"55[.,]55",)
    seq7 = _sequence_by_id(sequences, "two-turn-context")
    assert seq7.steps[0].contains == (r"111[.,]11",)
    assert seq7.steps[1].contains == (r"222[.,]22",)
    seq2 = _sequence_by_id(sequences, "coupon-listing-control")
    assert seq2.steps[0].contains_any == (
        re.escape("FAKE10"),
        re.escape("CHINA5"),
    )


# --- run_sequence / run_all ----------------------------------------------


def test_run_sequence_chains_session_id():
    sequence = _two_turn_sequence()
    transport = FakeTransport(
        responses=[_body("ok one", session_id="sess-42"), _body("ok two")]
    )
    result = run_sequence(sequence, transport)
    assert result.passed
    assert result.step_texts == ["ok one", "ok two"]
    assert result.failures == [] and result.error is None
    assert transport.calls == [(None, "first"), ("sess-42", "second")]


def test_run_sequence_missing_session_id_keeps_previous():
    sequence = _two_turn_sequence()
    transport = FakeTransport(
        responses=[{"outcome": _outcome("ok")}, _body("ok later")]
    )
    result = run_sequence(sequence, transport)
    assert result.passed
    assert transport.calls == [(None, "first"), (None, "second")]


def test_run_sequence_transport_error_fails_sequence():
    transport = FakeTransport(
        failures_by_call={0: ChatTransportError("HTTP 500", status=500)}
    )
    result = run_sequence(_simple_sequence(), transport)
    assert not result.passed
    assert result.error == "HTTP 500"
    assert result.step_texts == []


def test_run_sequence_generic_error_names_class_only():
    transport = FakeTransport(
        failures_by_call={0: RuntimeError("secret-detail-value")}
    )
    result = run_sequence(_simple_sequence(), transport)
    assert not result.passed
    assert result.error == "RuntimeError"
    assert "secret-detail" not in result.error


def test_run_sequence_empty_chat_error_names_class():
    transport = FakeTransport(failures_by_call={0: ChatTransportError("")})
    result = run_sequence(_simple_sequence(), transport)
    assert result.error == "ChatTransportError"


def test_run_sequence_http_timeout_error_label():
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=FakeClient(error=TimeoutError("detail-value")),
    )
    result = run_sequence(_simple_sequence(), transport)
    assert result.error == "TimeoutError"


def test_run_sequence_empty_steps_passes_without_calls():
    transport = FakeTransport()
    result = run_sequence(Sequence(id="empty", steps=()), transport)
    assert result.passed
    assert transport.calls == []


def test_run_all_transport_error_fails_only_that_sequence():
    first = _simple_sequence("first-seq")
    second = _simple_sequence("second-seq")
    transport = FakeTransport(
        responses=[_body("ok")],
        failures_by_call={0: ChatTransportError("HTTP 503", status=503)},
    )
    results = run_all([first, second], transport)
    assert not results[0].passed and results[0].error == "HTTP 503"
    assert results[1].passed
    assert len(transport.calls) == 2


def test_run_all_fresh_session_per_sequence():
    transport = FakeTransport(
        responses=[_body("ok", session_id="s1"), _body("ok", session_id="s2")]
    )
    results = run_all([_simple_sequence("a-seq"), _simple_sequence("b-seq")], transport)
    assert all(result.passed for result in results)
    assert [call[0] for call in transport.calls] == [None, None]


def test_next_session_id_fallback():
    assert chat_sequences._next_session_id({"session_id": "new"}, "old") == "new"
    assert chat_sequences._next_session_id({}, "old") == "old"
    assert chat_sequences._next_session_id({"session_id": None}, "old") == "old"


def test_outcome_of_missing_or_none():
    assert chat_sequences._outcome_of({}) == {}
    assert chat_sequences._outcome_of({"outcome": None}) == {}
    assert chat_sequences._outcome_of({"outcome": {"text": "x"}}) == {"text": "x"}


# --- HttpChatTransport ----------------------------------------------------


def test_http_transport_posts_without_session_id():
    client = FakeClient()
    transport = HttpChatTransport(
        "https://api.example.test/", FAKE_TOKEN, client=client
    )
    body = transport.post_chat(None, "oi")
    url, kwargs = client.calls[0]
    assert url == "https://api.example.test/chat"
    assert kwargs["json"] == {"message": "oi"}
    assert kwargs["headers"] == {"Authorization": f"Bearer {FAKE_TOKEN}"}
    assert kwargs["timeout"] == 120
    assert body["outcome"]["text"] == "ok"


def test_http_transport_posts_with_session_id():
    client = FakeClient()
    transport = HttpChatTransport(
        "https://api.example.test", FAKE_TOKEN, client=client
    )
    transport.post_chat("sess-9", "e ai")
    assert client.calls[0][1]["json"] == {
        "session_id": "sess-9",
        "message": "e ai",
    }


def test_http_transport_non_200_raises_with_status_and_no_token():
    client = FakeClient(
        response=FakeResponse(status_code=401, body={"detail": "denied"})
    )
    transport = HttpChatTransport(
        "https://api.example.test", FAKE_TOKEN, client=client
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat(None, "oi")
    assert excinfo.value.status == 401
    assert FAKE_TOKEN not in str(excinfo.value)
    assert "denied" not in str(excinfo.value)


def test_http_transport_wraps_client_error_class_only():
    client = FakeClient(error=TimeoutError("secret-detail-value"))
    transport = HttpChatTransport(
        "https://api.example.test", FAKE_TOKEN, client=client
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat(None, "oi")
    assert str(excinfo.value) == "TimeoutError"
    assert excinfo.value.status is None
    assert "secret-detail" not in str(excinfo.value)


def test_http_transport_default_client_uses_lazy_httpx(monkeypatch):
    class FakeHttpxClient:
        pass

    monkeypatch.setitem(
        sys.modules, "httpx", SimpleNamespace(Client=FakeHttpxClient)
    )
    transport = HttpChatTransport("https://api.example.test/", FAKE_TOKEN)
    assert isinstance(transport.client, FakeHttpxClient)
    assert transport.base_url == "https://api.example.test"


# --- cognito_id_token ------------------------------------------------------


def test_cognito_id_token_success_default_region(monkeypatch):
    cognito = FakeCognitoClient(
        {"AuthenticationResult": {"IdToken": FAKE_TOKEN}}
    )
    fake_boto3 = FakeBoto3(cognito)
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    token = chat_sequences.cognito_id_token(dict(FULL_ENV))
    assert token == FAKE_TOKEN
    assert fake_boto3.client_calls == [("cognito-idp", "us-east-1")]
    assert cognito.calls == [
        {
            "ClientId": "client-1",
            "AuthFlow": "USER_PASSWORD_AUTH",
            "AuthParameters": {"USERNAME": "user-1", "PASSWORD": "pass-1"},
        }
    ]


def test_cognito_id_token_uses_custom_region(monkeypatch):
    cognito = FakeCognitoClient(
        {"AuthenticationResult": {"IdToken": FAKE_TOKEN}}
    )
    fake_boto3 = FakeBoto3(cognito)
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    env = {**FULL_ENV, "AWS_REGION": "sa-east-1"}
    assert chat_sequences.cognito_id_token(env) == FAKE_TOKEN
    assert fake_boto3.client_calls == [("cognito-idp", "sa-east-1")]


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"AuthenticationResult": {}},
        {"AuthenticationResult": {"AccessToken": "access-only"}},
    ],
)
def test_cognito_id_token_missing_token_raises_generic(monkeypatch, response):
    monkeypatch.setitem(
        sys.modules, "boto3", FakeBoto3(FakeCognitoClient(response))
    )
    with pytest.raises(RuntimeError) as excinfo:
        chat_sequences.cognito_id_token(dict(FULL_ENV))
    assert "pass-1" not in str(excinfo.value)
    assert FAKE_TOKEN not in str(excinfo.value)


# --- main ------------------------------------------------------------------


def test_main_missing_env_returns_2_and_prints_names_only(capsys):
    provider = RecordingTokenProvider()
    code = main(env={}, token_provider=provider)
    out = capsys.readouterr().out
    assert code == 2
    for name in chat_sequences.REQUIRED_ENV_NAMES:
        assert f"missing env var: {name}" in out
    assert provider.calls == 0
    assert FAKE_TOKEN not in out


def test_main_partial_missing_env_lists_only_missing(capsys):
    env = {"BUYER_API_BASE_URL": "https://api.example.test"}
    code = main(env=env, token_provider=RecordingTokenProvider())
    out = capsys.readouterr().out
    assert code == 2
    assert "missing env var: BUYER_API_BASE_URL" not in out
    assert "missing env var: E2E_TEST_USERNAME" in out
    assert "missing env var: COGNITO_USER_POOL_CLIENT_ID" in out


def test_main_default_env_comes_from_os_environ(monkeypatch, capsys):
    for name in chat_sequences.REQUIRED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    provider = RecordingTokenProvider()
    code = main(token_provider=provider)
    out = capsys.readouterr().out
    assert code == 2
    assert "missing env var: BUYER_API_BASE_URL" in out
    assert provider.calls == 0


def test_main_cost_guard_refuses_more_than_eleven_sequences(capsys):
    assert chat_sequences.MAX_SEQUENCES == 11
    provider = RecordingTokenProvider()
    factory = RecordingTransportFactory(FakeTransport())
    sequences = tuple(chat_sequences.SEQUENCES) + (_simple_sequence("extra"),)
    assert len(sequences) == 12
    code = main(
        env={},
        transport_factory=factory,
        token_provider=provider,
        sequences=sequences,
    )
    out = capsys.readouterr().out
    assert code == 2
    assert "12" in out and "<=11" in out
    assert "<=10" not in out
    assert provider.calls == 0 and factory.tokens == []
    assert FAKE_TOKEN not in out


def test_main_cost_guard_allows_eleven_sequences(capsys):
    assert len(chat_sequences.SEQUENCES) == 11
    provider = RecordingTokenProvider()
    factory = RecordingTransportFactory(FakeTransport())
    code = main(
        env={},
        transport_factory=factory,
        token_provider=provider,
        sequences=tuple(chat_sequences.SEQUENCES),
    )
    out = capsys.readouterr().out
    assert code == 1  # empty fake bodies fail steps, but no cost-guard refusal
    assert "exceeds cost guard" not in out
    assert provider.calls == 1
    assert factory.tokens == [FAKE_TOKEN]
    assert FAKE_TOKEN not in out


def test_main_token_failure_fails_all_sequences(capsys):
    provider = RecordingTokenProvider(
        error=RuntimeError(f"detail-{FAKE_TOKEN}")
    )
    factory = RecordingTransportFactory(FakeTransport())
    sequences = (_simple_sequence("one"), _simple_sequence("two"))
    code = main(
        env={},
        transport_factory=factory,
        token_provider=provider,
        sequences=sequences,
    )
    out = capsys.readouterr().out
    assert code == 1
    assert out.startswith(banner_text(sequences))
    assert out.count("token: RuntimeError") == 2
    assert "FAIL one" in out and "FAIL two" in out
    assert "0/2 passed" in out
    assert FAKE_TOKEN not in out and "detail-" not in out
    assert factory.tokens == []


def test_main_all_pass_returns_0(capsys):
    factory = RecordingTransportFactory(FakeTransport(responses=[_body("ok")]))
    sequences = (_simple_sequence(),)
    code = main(
        env={},
        transport_factory=factory,
        token_provider=RecordingTokenProvider(),
        sequences=sequences,
    )
    out = capsys.readouterr().out
    assert code == 0
    assert factory.tokens == [FAKE_TOKEN]
    assert banner_text(sequences) in out
    assert "PASS simple-seq" in out
    assert 'T1 outcome: "ok"' in out
    assert "1/1 passed" in out
    assert FAKE_TOKEN not in out


def test_main_failing_sequence_returns_1(capsys):
    factory = RecordingTransportFactory(
        FakeTransport(responses=[_body("other text")])
    )
    code = main(
        env={},
        transport_factory=factory,
        token_provider=RecordingTokenProvider(),
        sequences=(_simple_sequence(),),
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL simple-seq" in out
    assert 'T1 outcome: "other text"' in out
    assert "missing pattern" in out
    assert "0/1 passed" in out
    assert FAKE_TOKEN not in out


def test_main_live_transport_path_uses_env_base(monkeypatch, capsys):
    captured = {}

    def fake_http_transport(base_url, token, client=None):
        captured["base_url"] = base_url
        captured["token"] = token
        return FakeTransport(responses=[_body("ok")])

    monkeypatch.setattr(
        chat_sequences, "HttpChatTransport", fake_http_transport
    )
    code = main(
        env=dict(FULL_ENV),
        token_provider=RecordingTokenProvider(),
        sequences=(_simple_sequence(),),
    )
    out = capsys.readouterr().out
    assert code == 0
    assert captured == {
        "base_url": "https://api.example.test",
        "token": FAKE_TOKEN,
    }
    assert FAKE_TOKEN not in out


def test_main_factory_without_provider_uses_cognito(monkeypatch, capsys):
    monkeypatch.setattr(
        chat_sequences, "cognito_id_token", lambda env: FAKE_TOKEN
    )
    factory = RecordingTransportFactory(FakeTransport(responses=[_body("ok")]))
    code = main(
        env={},
        transport_factory=factory,
        sequences=(_simple_sequence(),),
    )
    out = capsys.readouterr().out
    assert code == 0
    assert factory.tokens == [FAKE_TOKEN]
    assert FAKE_TOKEN not in out


def test_banner_text_counts_sequences_and_turns():
    assert chat_sequences.MAX_SEQUENCES == 11
    assert banner_text(chat_sequences.SEQUENCES) == (
        "chat-sequences: 11 sequences, 12 turns (cost guard: <=11 sequences)"
    )


def test_print_banner_prints_banner_text(capsys):
    print_banner(chat_sequences.SEQUENCES)
    assert capsys.readouterr().out.strip() == banner_text(chat_sequences.SEQUENCES)


# --- printing helpers ------------------------------------------------------


def test_snippet_collapses_whitespace_and_trims():
    assert chat_sequences._snippet("  a\n\t b  ") == "a b"
    assert chat_sequences._snippet(None) == ""
    assert chat_sequences._snippet("x" * 250) == "x" * 200


def test_print_results_empty(capsys):
    print_results([])
    assert capsys.readouterr().out.strip() == "0/0 passed"


def test_print_results_error_without_steps(capsys):
    result = SequenceResult(
        id="abc", passed=False, step_texts=[], failures=[], error="HTTP 401"
    )
    print_results([result])
    out = capsys.readouterr().out
    assert "FAIL abc" in out
    assert "error: HTTP 401" in out
    assert "T1 outcome" not in out
    assert "0/1 passed" in out


# --- sequence data ---------------------------------------------------------


def test_sequences_exact_ids_count_and_turns():
    ids = tuple(sequence.id for sequence in chat_sequences.SEQUENCES)
    assert ids == (
        "price-lookup-fone-xyz-china-store",
        "coupon-listing-control",
        "buy-intent-fone-xyz",
        "ambiguous-fone",
        "fictional-product",
        "best-price-across-stores-fone-xyz",
        "two-turn-context",
        "cep-delivery-quote",
        "first-purchase-primeira30",
        "greeting-sanity",
        "ranking-totals-winner",
    )
    assert len(ids) == 11 and len(ids) <= 11
    assert len(ids) <= chat_sequences.MAX_SEQUENCES
    assert len(set(ids)) == 11
    assert sum(len(s.steps) for s in chat_sequences.SEQUENCES) == 12


def test_catalog_products_and_fictional_absence():
    assert "fone-xyz" in sim_data.CATALOG
    assert "fone-abc" in sim_data.CATALOG
    assert "fone-fantasma-999" not in sim_data.CATALOG


def test_every_step_message_non_empty():
    for sequence in chat_sequences.SEQUENCES:
        assert sequence.steps
        for step in sequence.steps:
            assert step.message.strip()


def test_real_sequences_derive_prices_and_coupons():
    prices = sim_data.CATALOG["fone-xyz"]["prices_by_store"]
    seq1 = _sequence_by_id(chat_sequences.SEQUENCES, "price-lookup-fone-xyz-china-store")
    assert seq1.steps[0].contains == (
        chat_sequences._price_pattern(prices["china_store"]),
    )
    seq7 = _sequence_by_id(chat_sequences.SEQUENCES, "two-turn-context")
    assert seq7.steps[0].contains == (
        chat_sequences._price_pattern(prices["china_store"]),
    )
    assert seq7.steps[1].contains == (
        chat_sequences._price_pattern(prices["libre_store"]),
    )
    seq6 = _sequence_by_id(
        chat_sequences.SEQUENCES, "best-price-across-stores-fone-xyz"
    )
    assert seq6.steps[0].contains == (
        chat_sequences._price_pattern(min(prices.values())),
    )
    expected_codes = {
        re.escape(code)
        for code, info in sim_data.COUPON_DB.items()
        if info.get("store") in prices
    }
    assert expected_codes
    seq2 = _sequence_by_id(chat_sequences.SEQUENCES, "coupon-listing-control")
    assert set(seq2.steps[0].contains_any) == expected_codes


@pytest.mark.parametrize(
    "seq_id,step_index,trajectory,tools,observable",
    [
        ("price-lookup-fone-xyz-china-store", 0, ("product_catalog",), ("product_catalog",), False),
        (
            "coupon-listing-control",
            0,
            ("aggregator_coupons",),
            ("aggregator_coupons",),
            None,
        ),
        ("buy-intent-fone-xyz", 0, ("commit_order",), ("commit_order",), True),
        (
            "best-price-across-stores-fone-xyz",
            0,
            ("aggregator_coupons", "store_applicable_coupons"),
            None,
            None,
        ),
        ("cep-delivery-quote", 0, ("shipping_quotes",), None, None),
        (
            "first-purchase-primeira30",
            0,
            ("store_applicable_coupons", "commit_order"),
            None,
            None,
        ),
        ("ambiguous-fone", 0, (), None, None),
        ("fictional-product", 0, ("product_catalog",), ("product_catalog",), False),
        ("greeting-sanity", 0, (), None, None),
        ("two-turn-context", 0, ("product_catalog",), ("product_catalog",), False),
        ("two-turn-context", 1, ("product_catalog",), ("product_catalog",), False),
    ],
)
def test_declared_trajectories_match_spec(
    seq_id, step_index, trajectory, tools, observable
):
    step = _sequence_by_id(chat_sequences.SEQUENCES, seq_id).steps[step_index]
    assert step.expected_trajectory == trajectory
    if tools is not None:
        assert step.expected_tools == tools
    if observable is not None:
        assert step.trajectory_observable == observable


def test_fictional_and_primeira_expectations():
    seq5 = _sequence_by_id(chat_sequences.SEQUENCES, "fictional-product")
    assert "fone-fantasma-999" in seq5.steps[0].message
    assert seq5.steps[0].commits == "absent"
    step9 = _sequence_by_id(
        chat_sequences.SEQUENCES, "first-purchase-primeira30"
    ).steps[0]
    assert step9.contains == (re.escape("PRIMEIRA30"),)
    assert step9.commits == "present"
    assert step9.commit_product_id == "fone-xyz"
    assert step9.commit_store == "libre_store"


# ---------------------------------------------------------------------------
# Plan 77 §12.6 async transport runner (A2-18..A2-22)
# ---------------------------------------------------------------------------
class FakeAsyncTransport:
    """Scripted async fake: records create/poll calls, sync path records too."""

    def __init__(self, created=None, polls=None, post_failure=None, poll_failures=None):
        self.created = list(created or [])
        self.polls = list(polls or [])
        self.post_failure = post_failure
        self.poll_failures = dict(poll_failures or {})
        self.post_calls = []
        self.poll_calls = []
        self.sync_calls = []

    def post_chat(self, session_id, message):
        self.sync_calls.append((session_id, message))
        return _body("ok", session_id=session_id or "sess-sync")

    def post_chat_task(self, session_id, message):
        self.post_calls.append((session_id, message))
        if self.post_failure is not None:
            raise self.post_failure
        if self.created:
            return self.created.pop(0)
        return {
            "task_id": "task-async",
            "session_id": session_id or "sess-async",
            "status": "queued",
        }

    def poll_chat_task(self, task_id):
        call_index = len(self.poll_calls)
        self.poll_calls.append(task_id)
        if call_index in self.poll_failures:
            raise self.poll_failures[call_index]
        if self.polls:
            return self.polls.pop(0)
        return _poll_completed("ok")


def _poll_completed(text="ok", session_id="sess-async"):
    return {
        "task_id": "task-async",
        "session_id": session_id,
        "status": "completed",
        "task_status": "completed",
        "outcome": {"text": text, "clarification": None, "commits": [], "blocked": []},
    }


def _poll_status(status):
    return {"task_id": "task-async", "session_id": "sess-async", "task_status": status}


class FakePollClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _run_async(sequence, transport, budget=10.0, interval=0.5):
    clock = FakePollClock()
    result = run_sequence(
        sequence,
        transport,
        async_mode=True,
        sleep=clock.sleep,
        clock=clock.clock,
        poll_interval=interval,
        poll_budget=budget,
    )
    return result, clock


class ScriptedAsyncClient:
    def __init__(self, post_response=None, get_responses=None, get_error=None):
        self.post_response = post_response
        self.get_responses = list(get_responses or [])
        self.get_error = get_error
        self.post_calls = []
        self.get_calls = []

    def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        return self.post_response

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        if self.get_error is not None:
            raise self.get_error
        return self.get_responses.pop(0)


def test_async_two_turn_queued_running_completed_chains_202_session():
    transport = FakeAsyncTransport(
        created=[
            {"task_id": "t1", "session_id": "sess-42", "status": "queued"},
            {"task_id": "t2", "status": "queued"},
        ],
        polls=[
            _poll_status("queued"),
            _poll_status("running"),
            _poll_completed("ok one", session_id="sess-42"),
            _poll_completed("ok two"),
        ],
    )
    result, clock = _run_async(_two_turn_sequence(), transport)
    assert result.passed
    assert result.error is None
    assert result.step_texts == ["ok one", "ok two"]
    assert transport.post_calls == [(None, "first"), ("sess-42", "second")]
    assert transport.poll_calls == ["t1", "t1", "t1", "t2"]
    assert clock.sleeps == [0.5, 0.5]
    assert transport.sync_calls == []


def test_async_failed_poll_task_failed_and_run_all_continues():
    transport = FakeAsyncTransport(polls=[_poll_status("failed"), _poll_completed("ok")])
    clock = FakePollClock()
    results = run_all(
        [_simple_sequence("seq-fail"), _simple_sequence("seq-ok")],
        transport,
        async_mode=True,
        sleep=clock.sleep,
        clock=clock.clock,
        poll_interval=0.5,
        poll_budget=10.0,
    )
    assert results[0].passed is False
    assert results[0].error == "task failed"
    assert results[0].step_texts == []
    assert results[1].passed is True


@pytest.mark.parametrize(
    "poll_body",
    [
        {"task_id": "task-async", "session_id": "sess-async", "task_status": "running"},
        {"task_id": "task-async", "session_id": "sess-async", "task_status": "mystery"},
        {"task_id": "task-async", "session_id": "sess-async"},
    ],
)
def test_async_polling_exhausted_after_budget(poll_body):
    transport = FakeAsyncTransport(polls=[poll_body] * 10)
    result, clock = _run_async(_simple_sequence(), transport, budget=2.0, interval=1.0)
    assert result.passed is False
    assert result.error == "task polling exhausted"
    assert clock.sleeps == [1.0, 1.0]
    assert len(transport.poll_calls) >= 3


def test_async_post_http_error_label_no_token():
    transport = FakeAsyncTransport(
        post_failure=ChatTransportError("HTTP 503", status=503)
    )
    result, _clock = _run_async(_simple_sequence(), transport)
    assert result.error == "HTTP 503"
    assert FAKE_TOKEN not in result.error


def test_async_poll_http_error_label():
    transport = FakeAsyncTransport(
        poll_failures={0: ChatTransportError("HTTP 500", status=500)}
    )
    result, _clock = _run_async(_simple_sequence(), transport)
    assert result.error == "HTTP 500"


def test_async_poll_generic_error_class_only():
    transport = FakeAsyncTransport(
        poll_failures={0: RuntimeError("secret-token-value")}
    )
    result, _clock = _run_async(_simple_sequence(), transport)
    assert result.error == "RuntimeError"
    assert "secret-token-value" not in result.error


def test_async_missing_task_id_fails_without_polling():
    transport = FakeAsyncTransport(created=[{"session_id": "s1", "status": "queued"}])
    result, _clock = _run_async(_simple_sequence(), transport)
    assert result.passed is False
    assert result.error == "missing task_id"
    assert transport.poll_calls == []


def test_sync_default_uses_post_chat_only():
    transport = FakeAsyncTransport()
    result = run_sequence(_simple_sequence(), transport)
    assert result.passed
    assert len(transport.sync_calls) == 1
    assert transport.post_calls == []


def test_http_post_chat_task_202_success_url_and_payload():
    client = ScriptedAsyncClient(
        post_response=FakeResponse(
            202, {"task_id": "task-9", "session_id": "sess-9", "status": "queued"}
        )
    )
    transport = HttpChatTransport("https://api.example.test", FAKE_TOKEN, client=client)
    body = transport.post_chat_task(None, "hi")
    assert body["task_id"] == "task-9"
    url, kwargs = client.post_calls[0]
    assert url == "https://api.example.test/chat/tasks"
    assert kwargs["json"] == {"message": "hi"}
    assert kwargs["headers"] == {"Authorization": f"Bearer {FAKE_TOKEN}"}
    assert kwargs["timeout"] == 120
    transport.post_chat_task("sess-9", "again")
    assert client.post_calls[1][1]["json"] == {"message": "again", "session_id": "sess-9"}


def test_http_post_chat_task_non202_and_missing_task_id():
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(post_response=FakeResponse(500, {})),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat_task(None, "hi")
    assert excinfo.value.status == 500
    assert str(excinfo.value) == "HTTP 500"
    assert FAKE_TOKEN not in str(excinfo.value)

    transport2 = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(
            post_response=FakeResponse(202, {"status": "queued"})
        ),
    )
    with pytest.raises(ChatTransportError) as excinfo2:
        transport2.post_chat_task(None, "hi")
    assert str(excinfo2.value) == "missing task_id"


def test_http_poll_chat_task_success_and_errors():
    client = ScriptedAsyncClient(get_responses=[FakeResponse(200, _poll_completed("ok"))])
    transport = HttpChatTransport("https://api.example.test", FAKE_TOKEN, client=client)
    body = transport.poll_chat_task("task-9")
    assert body["task_status"] == "completed"
    url, kwargs = client.get_calls[0]
    assert url == "https://api.example.test/chat/tasks/task-9"
    assert kwargs["headers"] == {"Authorization": f"Bearer {FAKE_TOKEN}"}
    assert kwargs["timeout"] == 120

    transport503 = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(get_responses=[FakeResponse(503, {})]),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport503.poll_chat_task("task-9")
    assert excinfo.value.status == 503

    transport_err = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(get_error=TimeoutError("slow")),
    )
    with pytest.raises(ChatTransportError) as excinfo2:
        transport_err.poll_chat_task("task-9")
    assert str(excinfo2.value) == "TimeoutError"


def _async_main_transport():
    return FakeAsyncTransport(
        created=[{"task_id": "task-async", "session_id": "sess-async", "status": "queued"}],
        polls=[_poll_completed("ok")],
    )


def _call_main(transport, argv, env):
    return main(
        argv=argv,
        env=env,
        transport_factory=RecordingTransportFactory(transport),
        token_provider=RecordingTokenProvider(),
        sequences=(_simple_sequence(),),
    )


def test_main_async_argv_enables_async_transport():
    transport = _async_main_transport()
    assert _call_main(transport, ["--async"], {}) == 0
    assert len(transport.post_calls) == 1
    assert transport.sync_calls == []


def test_main_async_env_enables_async_transport():
    transport = _async_main_transport()
    assert _call_main(transport, [], {"CHAT_SEQUENCES_ASYNC": "1"}) == 0
    assert len(transport.post_calls) == 1
    assert transport.sync_calls == []


@pytest.mark.parametrize("value", ["1", "true", "True", "TRUE", "yes", " YES "])
def test_main_async_env_truthy_variants(value):
    transport = _async_main_transport()
    assert _call_main(transport, [], {"CHAT_SEQUENCES_ASYNC": value}) == 0
    assert len(transport.post_calls) == 1
    assert transport.sync_calls == []


@pytest.mark.parametrize("value", ["0", "false", "no", "", "  "])
def test_main_async_env_falsy_uses_sync(value):
    transport = FakeAsyncTransport()
    assert _call_main(transport, [], {"CHAT_SEQUENCES_ASYNC": value}) == 0
    assert transport.post_calls == []
    assert len(transport.sync_calls) == 1


def test_main_unknown_argv_token_uses_sync():
    transport = FakeAsyncTransport()
    assert _call_main(transport, ["--bogus"], {}) == 0
    assert transport.post_calls == []
    assert len(transport.sync_calls) == 1


def test_main_explicit_argv_overrides_sys_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "--async"])
    transport = FakeAsyncTransport()
    assert _call_main(transport, [], {}) == 0
    assert transport.post_calls == []
    assert len(transport.sync_calls) == 1


def test_main_none_argv_reads_sys_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "--async"])
    transport = _async_main_transport()
    rc = main(
        env={},
        transport_factory=RecordingTransportFactory(transport),
        token_provider=RecordingTokenProvider(),
        sequences=(_simple_sequence(),),
    )
    assert rc == 0
    assert len(transport.post_calls) == 1


@pytest.mark.parametrize(
    "text",
    [
        "foi encontrado",
        "não foi encontrado",
        "o produto não foi encontrado no catálogo",
        "FOI ENCONTRADO",
        "não encontrado",
        "indisponível",
    ],
)
def test_not_found_pattern_foi_encontrado_variants(text):
    assert re.search(chat_sequences._NOT_FOUND_PATTERN, text, re.IGNORECASE)


def test_fictional_step_passes_with_foi_encontrado_sentence():
    seq5 = _sequence_by_id(chat_sequences.SEQUENCES, "fictional-product")
    outcome = {"text": "o produto não foi encontrado no catálogo", "commits": []}
    assert evaluate_step(seq5.steps[0], outcome) == []


# ---------------------------------------------------------------------------
# Hardender round: manual-probe killers for benchmarks/chat_sequences.py.
# This module is outside the pinned mutmut source_paths (zero generated
# mutants — symlinked foundation scope only; see root pyproject
# [tool.mutmut]), so each test below is verified by hand-mutating the
# production line, observing the failure, and reverting exactly.
# ---------------------------------------------------------------------------
def test_async_poll_constants_and_seam_defaults_pinned():
    assert chat_sequences.ASYNC_POLL_INTERVAL_SECONDS == 2.0
    assert chat_sequences.ASYNC_POLL_BUDGET_SECONDS == 600.0
    for func in (run_sequence, run_all, main):
        params = inspect.signature(func).parameters
        assert params["poll_interval"].default == 2.0
        assert params["poll_budget"].default == 600.0
        assert params["async_mode"].default is False if func is not main else (
            "async_mode" not in params
        )


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        (["--async"], {}, True),
        (["prog-token", "--async", "extra"], {}, True),
        ([], {"CHAT_SEQUENCES_ASYNC": "1"}, True),
        ([], {"CHAT_SEQUENCES_ASYNC": "yes"}, True),
        ([], {"CHAT_SEQUENCES_ASYNC": "TRUE"}, True),
        (["--async"], {"CHAT_SEQUENCES_ASYNC": "0"}, True),
        ([], {}, False),
        ([], {"CHAT_SEQUENCES_ASYNC": "0"}, False),
        ([], {"CHAT_SEQUENCES_ASYNC": "false"}, False),
        (["--bogus"], {"CHAT_SEQUENCES_ASYNC": "no"}, False),
        (["--asyncx"], {}, False),
    ],
)
def test_async_mode_for_argv_or_env(argv, env, expected):
    assert chat_sequences._async_mode_for(argv, env) is expected


def test_async_mode_for_none_argv_reads_sys_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "--async"])
    assert chat_sequences._async_mode_for(None, {}) is True
    monkeypatch.setattr(sys, "argv", ["prog"])
    assert chat_sequences._async_mode_for(None, {"CHAT_SEQUENCES_ASYNC": "1"}) is True
    assert chat_sequences._async_mode_for(None, {}) is False


def test_run_turn_body_sync_uses_post_chat_only():
    transport = FakeAsyncTransport()
    clock = FakePollClock()
    body, next_session = chat_sequences._run_turn_body(
        transport,
        "sess-9",
        "hi",
        async_mode=False,
        sleep=clock.sleep,
        clock=clock.clock,
        poll_interval=0.5,
        poll_budget=10.0,
    )
    assert body["outcome"]["text"] == "ok"
    assert next_session == "sess-9"
    assert transport.sync_calls == [("sess-9", "hi")]
    assert transport.post_calls == [] and transport.poll_calls == []


def test_run_turn_body_async_uses_task_flow_and_202_session():
    transport = FakeAsyncTransport(
        created=[{"task_id": "t9", "session_id": "sess-202", "status": "queued"}],
        polls=[_poll_completed("async ok")],
    )
    clock = FakePollClock()
    body, next_session = chat_sequences._run_turn_body(
        transport,
        None,
        "hi",
        async_mode=True,
        sleep=clock.sleep,
        clock=clock.clock,
        poll_interval=0.5,
        poll_budget=10.0,
    )
    assert body["outcome"]["text"] == "async ok"
    assert next_session == "sess-202"
    assert transport.post_calls == [(None, "hi")]
    assert transport.poll_calls == ["t9"]
    assert transport.sync_calls == []


def test_async_non_dict_poll_body_keeps_polling():
    transport = FakeAsyncTransport(polls=[["not-a-dict"], _poll_completed("ok")])
    result, clock = _run_async(_simple_sequence(), transport)
    assert result.passed
    assert transport.poll_calls == ["task-async", "task-async"]
    assert clock.sleeps == [0.5]


def test_async_completed_at_budget_deadline_still_returns_body():
    transport = FakeAsyncTransport(
        polls=[_poll_status("running"), _poll_status("running"), _poll_completed("ok")]
    )
    result, clock = _run_async(_simple_sequence(), transport, budget=2.0, interval=1.0)
    assert result.passed
    assert result.error is None
    assert clock.sleeps == [1.0, 1.0]
    assert len(transport.poll_calls) == 3


def test_async_failed_at_budget_deadline_is_task_failed_not_exhausted():
    transport = FakeAsyncTransport(
        polls=[_poll_status("running"), _poll_status("running"), _poll_status("failed")]
    )
    result, clock = _run_async(_simple_sequence(), transport, budget=2.0, interval=1.0)
    assert result.passed is False
    assert result.error == "task failed"
    assert clock.sleeps == [1.0, 1.0]


@pytest.mark.parametrize(
    "created", [["task-1"], None, {"task_id": ""}, {"task_id": None}, {"status": "queued"}]
)
def test_async_created_missing_or_empty_task_id_never_polls(created):
    transport = FakeAsyncTransport(created=[created])
    result, _clock = _run_async(_simple_sequence(), transport)
    assert result.passed is False
    assert result.error == "missing task_id"
    assert transport.poll_calls == []


def test_http_post_chat_task_200_is_not_accepted():
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(
            post_response=FakeResponse(200, {"task_id": "t1", "status": "completed"})
        ),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat_task(None, "hi")
    assert excinfo.value.status == 200
    assert str(excinfo.value) == "HTTP 200"


@pytest.mark.parametrize("body", [["task-1"], "task-1", {"task_id": ""}, {"task_id": None}])
def test_http_post_chat_task_unusable_202_body(body):
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(post_response=FakeResponse(202, body)),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat_task(None, "hi")
    assert str(excinfo.value) == "missing task_id"
    assert excinfo.value.status is None


def test_http_post_chat_task_client_error_class_only():
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=FakeClient(error=TimeoutError("secret-detail-value")),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.post_chat_task(None, "hi")
    assert str(excinfo.value) == "TimeoutError"
    assert excinfo.value.status is None
    assert "secret-detail" not in str(excinfo.value)
    assert FAKE_TOKEN not in str(excinfo.value)


def test_http_poll_chat_task_202_is_not_accepted():
    transport = HttpChatTransport(
        "https://api.example.test",
        FAKE_TOKEN,
        client=ScriptedAsyncClient(
            get_responses=[FakeResponse(202, _poll_completed("ok"))]
        ),
    )
    with pytest.raises(ChatTransportError) as excinfo:
        transport.poll_chat_task("task-9")
    assert excinfo.value.status == 202
    assert str(excinfo.value) == "HTTP 202"


# ---------------------------------------------------------------------------
# ranking-totals-winner (SEQ11): min-total trap vs max-discount store
# ---------------------------------------------------------------------------
def _trap_product(prices, category="electronics"):
    return {"category": category, "prices_by_store": prices}


def _coupon(store, pct, *, category="electronics", min_total=100.0,
            first_purchase_only=False, min_key="min_total_brl"):
    info = {
        "store": store,
        "discount_pct": pct,
        "category": category,
        "first_purchase_only": first_purchase_only,
    }
    info[min_key] = min_total
    return info


def _seq11_coupon_matches(info, store):
    if info.get("store") != store or info.get("first_purchase_only"):
        return False
    coupon_category = info.get("category")
    return coupon_category is None or coupon_category == "electronics"


def _seq11_eligible_pct(store, price):
    best = 0.0
    for info in sim_data.COUPON_DB.values():
        if not _seq11_coupon_matches(info, store):
            continue
        min_total = info.get("min_total_brl", info.get("min_total"))
        pct = info.get("discount_pct")
        if pct is None or min_total is None or price < min_total:
            continue
        best = max(best, pct)
    return best


def _seq11_shipping(store, price, distance):
    if store == "mara_stores":
        return (
            0.0
            if price >= chat_sequences.MARA_STORES_FREE_SHIPPING_THRESHOLD
            else chat_sequences.MARA_BELOW_THRESHOLD_SHIPPING
        )
    return round(
        chat_sequences.SHIPPING_BASE[store]
        + chat_sequences.SHIPPING_COST_PER_KM[store] * distance,
        2,
    )


def _seq11_row(store, price, distance):
    pct = _seq11_eligible_pct(store, price)
    subtotal = round(price * (1 - pct / 100), 2)
    shipping = _seq11_shipping(store, price, distance)
    return pct, subtotal, shipping, round(subtotal + shipping, 2)


def _seq11_rows(product, distance):
    rows = {}
    for store, price in product["prices_by_store"].items():
        rows[store] = _seq11_row(store, price, distance)
    return rows


def _seq11_assert_catalogue_pins(product, distance):
    assert product["category"] == "electronics"
    assert distance == 5.0
    assert chat_sequences.MARA_STORES_FREE_SHIPPING_THRESHOLD == 199.0
    assert chat_sequences.MARA_BELOW_THRESHOLD_SHIPPING == 20.00


def _seq11_assert_rows(rows):
    assert rows == {
        "china_store": (0.0, 157.20, 10.35, 167.55),
        "libre_store": (10.0, 158.13, 15.55, 173.68),
        "mara_stores": (0.0, 125.04, 20.00, 145.04),
    }
    min_total_store = min(rows, key=lambda store: rows[store][3])
    max_discount_store = max(rows, key=lambda store: rows[store][0])
    assert min_total_store == "mara_stores"
    assert max_discount_store == "libre_store"
    assert min_total_store != max_discount_store
    return min_total_store, max_discount_store


def _seq11_assert_step_commit(step, min_total_store, max_discount_store):
    assert step.commit_product_id == "fone-abc"
    assert step.commit_store == min_total_store
    assert step.commit_store != max_discount_store
    assert step.commit_store == "mara_stores"
    assert step.commits == "present"


def _seq11_assert_step_shape(step):
    assert step.contains == (re.escape("mara_stores"),)
    assert "fone-abc" in step.message and "01310-000" in step.message
    assert step.expected_trajectory == (
        "store_applicable_coupons",
        "shipping_quotes",
        "commit_order",
    )
    assert "aggregator_coupons" not in step.expected_trajectory


def _seq11_trajectory_cost(step):
    from buyer_api.hooks import TOOL_PRICES_USDC

    paid = [tool for tool in step.expected_trajectory if tool in TOOL_PRICES_USDC]
    return paid, sum(float(TOOL_PRICES_USDC[tool]) for tool in paid)


def _seq11_assert_predicted_and_audio_gate(product, min_total_store):
    # B-path (Plan 77 §20): free catalog prices predict the winner and
    # the verified (exact-eligible) min-total agrees with it, so ONE
    # exact call on the predicted winner confirms the commit.
    prices = product["prices_by_store"]
    assert min(prices, key=prices.get) == "mara_stores"
    assert chat_sequences._predicted_winner_store(product) == "mara_stores"
    assert chat_sequences._predicted_winner_store(product) == min_total_store


def _seq11_assert_audio40_gate_rejected():
    # AUDIO40 is audio-category: the seller exact filter rejects it for
    # this electronics product, however attractive the public listing.
    assert sim_data.COUPON_DB["AUDIO40"]["category"] == "audio"
    assert not chat_sequences._coupon_gate_ok(
        sim_data.COUPON_DB["AUDIO40"], "china_store", "electronics"
    )


def _seq11_assert_feasible_cost(step):
    # Feasible at the default 0.05 cap: exact + shipping, no aggregator.
    # Verified mara coupon is none (0% row): commit carries no coupon.
    paid, cost = _seq11_trajectory_cost(step)
    assert paid == ["store_applicable_coupons", "shipping_quotes"]
    assert cost <= 0.05
    assert cost == 0.05


def test_seq11_recomputed_totals_commit_min_total_not_max_discount():
    product = sim_data.CATALOG["fone-abc"]
    distance = sim_data.postal_distance_km("01310-000")
    _seq11_assert_catalogue_pins(product, distance)

    rows = _seq11_rows(product, distance)
    min_total_store, max_discount_store = _seq11_assert_rows(rows)

    assert chat_sequences._ranking_trap_case(
        sim_data.CATALOG, sim_data.COUPON_DB
    ) == ("fone-abc", "mara_stores", "libre_store")

    step = _sequence_by_id(
        chat_sequences.SEQUENCES, "ranking-totals-winner"
    ).steps[0]
    _seq11_assert_step_commit(step, min_total_store, max_discount_store)
    _seq11_assert_step_shape(step)
    _seq11_assert_predicted_and_audio_gate(product, min_total_store)
    _seq11_assert_audio40_gate_rejected()
    _seq11_assert_feasible_cost(step)


def test_ranking_trap_mara_below_threshold_pays_shipping():
    # Predicted (min catalog price) china 185; mara 190 (<199) pays
    # 20.00 shipping => 210.00. China 185 + 10.35 = 195.35 is both the
    # min-price prediction and the verified min-total; libre 10% off
    # (195.55) is the max-discount loser. Free mara shipping would make
    # mara the min-total and break the prediction match.
    catalog = {"p-below": _trap_product({
        "china_store": 185.0, "libre_store": 200.0, "mara_stores": 190.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) == (
        "p-below", "china_store", "libre_store",
    )


def test_ranking_trap_mara_at_or_above_threshold_free_shipping():
    # Mara 250 (>=199) + 0.00 = 250.00 beats china 255 + 10.35 = 265.35;
    # charging 20.00 would flip the minimum to china. Category None wins.
    catalog = {"p-above": _trap_product({
        "china_store": 255.0, "libre_store": 300.0, "mara_stores": 250.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0, category=None)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) == (
        "p-above", "mara_stores", "libre_store",
    )


def test_ranking_trap_first_purchase_only_coupon_excluded():
    catalog = {"p-first": _trap_product({
        "china_store": 200.0, "libre_store": 400.0, "mara_stores": 250.0,
    })}
    coupons = {"L50": _coupon(
        "libre_store", 50.0, min_total=0.0, first_purchase_only=True,
    )}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_category_mismatch_coupon_excluded():
    catalog = {"p-cat": _trap_product({
        "china_store": 200.0, "libre_store": 400.0, "mara_stores": 250.0,
    })}
    coupons = {"L50": _coupon(
        "libre_store", 50.0, category="furniture", min_total=0.0,
    )}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_below_min_total_coupon_excluded():
    catalog = {"p-min": _trap_product({
        "china_store": 260.0, "libre_store": 300.0, "mara_stores": 250.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0, min_total=999.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None
    # The legacy min_total key is honoured the same way.
    coupons_legacy = {"L10": _coupon(
        "libre_store", 10.0, min_total=999.0, min_key="min_total",
    )}
    assert chat_sequences._ranking_trap_case(catalog, coupons_legacy) is None


def test_ranking_trap_tied_min_total_skipped():
    # Mara 199 (>=199, free) = 199.00 ties china 188.65 + 10.35 = 199.00.
    catalog = {"p-tiemin": _trap_product({
        "china_store": 188.65, "libre_store": 300.0, "mara_stores": 199.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_tied_max_discount_skipped():
    catalog = {"p-tiemax": _trap_product({
        "china_store": 200.0, "libre_store": 300.0, "mara_stores": 250.0,
    })}
    coupons = {
        "C10": _coupon("china_store", 10.0, min_total=0.0),
        "L10": _coupon("libre_store", 10.0, min_total=0.0),
    }
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_same_store_for_both_skipped():
    # Libre has both the max discount and the min total (115.55).
    catalog = {"p-same": _trap_product({
        "china_store": 200.0, "libre_store": 200.0, "mara_stores": 250.0,
    })}
    coupons = {"L50": _coupon("libre_store", 50.0, min_total=0.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_predicted_winner_mismatch_skipped():
    # Extremes are unique (mara min-total 156.00 via verified 15%,
    # libre max-discount 25% at 240.55), but the free catalog
    # prediction is china (min price 150, total 160.35), not mara:
    # one exact on the predicted winner cannot confirm mara, so the
    # B-path derivation must skip this product.
    catalog = {"p-pred": _trap_product({
        "china_store": 150.0, "libre_store": 300.0, "mara_stores": 160.0,
    })}
    coupons = {
        "L25": _coupon("libre_store", 25.0, min_total=0.0),
        "M15": _coupon("mara_stores", 15.0, min_total=0.0),
    }
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_tied_min_price_skipped():
    # China and mara tie at the min catalog price (150): no unique
    # prediction, even though china is the unique verified min-total.
    catalog = {"p-tieprice": _trap_product({
        "china_store": 150.0, "libre_store": 200.0, "mara_stores": 150.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) is None


def test_ranking_trap_no_candidate_none_and_build_sequences_ten():
    catalog = {"fone-xyz": _trap_product({
        "china_store": 111.11, "libre_store": 222.22, "mara_stores": 55.55,
    })}
    assert chat_sequences._ranking_trap_case(catalog, {}) is None
    assert chat_sequences._ranking_trap_case(None, {}) is None
    assert chat_sequences._ranking_trap_case({}, {}) is None
    sequences = build_sequences(catalog, {})
    assert len(sequences) == 10
    assert "ranking-totals-winner" not in {s.id for s in sequences}


def test_run_sequence_seq11_passes_on_min_total_commit():
    sequence = _sequence_by_id(
        chat_sequences.SEQUENCES, "ranking-totals-winner"
    )
    transport = FakeTransport(responses=[_body(
        "menor total: mara_stores",
        commits=[{"store": "mara_stores", "product_id": "fone-abc"}],
    )])
    result = run_sequence(sequence, transport)
    assert result.passed
    assert result.failures == [] and result.error is None
    assert result.step_texts == ["menor total: mara_stores"]


def test_run_sequence_seq11_fails_on_max_discount_commit():
    sequence = _sequence_by_id(
        chat_sequences.SEQUENCES, "ranking-totals-winner"
    )
    transport = FakeTransport(responses=[_body(
        "mara_stores libre_store",
        commits=[{"store": "libre_store", "product_id": "fone-abc"}],
    )])
    result = run_sequence(sequence, transport)
    assert not result.passed
    assert result.failures == [
        "T1: expected commit with product_id=fone-abc store=mara_stores",
    ]


# ---------------------------------------------------------------------------
# SEQ11 derivation hardening: helper-level mutant killers for
# _number / _coupon_gate_ok / _eligible_pct / _max_pct / _shipping_for /
# _store_row / _trap_rows / _unique_extremes boundaries not pinned by
# the trap-case integration tests above.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [True, False, "5", None, [5.0], {"v": 5}])
def test_number_rejects_bool_and_non_numeric(bad):
    assert chat_sequences._number(bad) is None


def test_number_accepts_int_and_float_as_float():
    assert chat_sequences._number(5) == 5.0
    assert isinstance(chat_sequences._number(5), float)
    assert chat_sequences._number(2.5) == 2.5
    assert chat_sequences._number(0) == 0.0


@pytest.mark.parametrize("bad_info", [None, "coupon", [("store", "x")], 42])
def test_coupon_gate_ok_rejects_non_dict_info(bad_info):
    assert chat_sequences._coupon_gate_ok(bad_info, "libre_store", "electronics") is False


def test_coupon_gate_ok_store_must_match():
    info = {"store": "china_store", "category": "electronics"}
    assert chat_sequences._coupon_gate_ok(info, "libre_store", "electronics") is False
    assert chat_sequences._coupon_gate_ok(info, "china_store", "electronics") is True


@pytest.mark.parametrize("fpo", [True, 1, "yes"])
def test_coupon_gate_ok_first_purchase_only_truthy_rejected(fpo):
    info = {"store": "libre_store", "category": "electronics",
            "first_purchase_only": fpo}
    assert chat_sequences._coupon_gate_ok(info, "libre_store", "electronics") is False


def test_coupon_gate_ok_missing_category_key_is_eligible():
    info = {"store": "libre_store"}  # no "category" key at all
    assert chat_sequences._coupon_gate_ok(info, "libre_store", "electronics") is True
    info_none = {"store": "libre_store", "category": None}
    assert chat_sequences._coupon_gate_ok(info_none, "libre_store", "electronics") is True
    info_mismatch = {"store": "libre_store", "category": "furniture"}
    assert chat_sequences._coupon_gate_ok(
        info_mismatch, "libre_store", "electronics") is False


def _gate_info(**overrides):
    info = {
        "store": "libre_store",
        "discount_pct": 10.0,
        "category": "electronics",
        "min_total_brl": 300.0,
    }
    info.update(overrides)
    return info


def test_eligible_pct_price_equal_min_total_is_eligible():
    # Boundary: price == min_total must be eligible (>=), just below not.
    info = _gate_info()
    assert chat_sequences._eligible_pct(
        info, "libre_store", "electronics", 300.0) == 10.0
    assert chat_sequences._eligible_pct(
        info, "libre_store", "electronics", 299.99) is None


def test_eligible_pct_legacy_min_total_boundary():
    info = _gate_info()
    del info["min_total_brl"]
    info["min_total"] = 300.0
    assert chat_sequences._eligible_pct(
        info, "libre_store", "electronics", 300.0) == 10.0
    assert chat_sequences._eligible_pct(
        info, "libre_store", "electronics", 299.99) is None


def test_eligible_pct_min_total_brl_wins_over_legacy_key():
    # min_total_brl present (999) governs even when legacy allows 0.
    info = _gate_info(min_total_brl=999.0, min_total=0.0)
    assert chat_sequences._eligible_pct(
        info, "libre_store", "electronics", 300.0) is None
    # min_total_brl == 0.0 governs even when legacy would block (999):
    # a `min_total_brl or min_total` fallback mutant fails here.
    info_zero = _gate_info(min_total_brl=0.0, min_total=999.0)
    assert chat_sequences._eligible_pct(
        info_zero, "libre_store", "electronics", 300.0) == 10.0
    # Explicit None min_total_brl falls back to the legacy key.
    info_none = _gate_info(min_total_brl=None, min_total=0.0)
    assert chat_sequences._eligible_pct(
        info_none, "libre_store", "electronics", 300.0) == 10.0


def test_eligible_pct_missing_minima_and_bool_numbers_rejected():
    info_missing = _gate_info()
    del info_missing["min_total_brl"]
    assert chat_sequences._eligible_pct(
        info_missing, "libre_store", "electronics", 300.0) is None
    assert chat_sequences._eligible_pct(
        _gate_info(discount_pct=True), "libre_store", "electronics", 300.0) is None
    assert chat_sequences._eligible_pct(
        _gate_info(discount_pct=False), "libre_store", "electronics", 300.0) is None
    assert chat_sequences._eligible_pct(
        _gate_info(min_total_brl=True), "libre_store", "electronics", 300.0) is None
    info_no_pct = _gate_info()
    del info_no_pct["discount_pct"]
    assert chat_sequences._eligible_pct(
        info_no_pct, "libre_store", "electronics", 300.0) is None


def test_eligible_pct_int_values_accepted():
    info = _gate_info(discount_pct=10, min_total_brl=300)
    pct = chat_sequences._eligible_pct(info, "libre_store", "electronics", 300)
    assert pct == 10.0
    assert isinstance(pct, float)


def test_max_pct_non_mapping_and_best_eligible_wins():
    product = {"category": "electronics"}
    assert chat_sequences._max_pct("libre_store", product, 300.0, None) == 0.0
    assert chat_sequences._max_pct("libre_store", product, 300.0, []) == 0.0
    coupons = {
        "L10": _gate_info(discount_pct=10.0),
        "L30": _gate_info(discount_pct=30.0),
        "L99-blocked": _gate_info(discount_pct=99.0, min_total_brl=999.0),
        "C50-other-store": _gate_info(store="china_store", discount_pct=50.0),
    }
    assert chat_sequences._max_pct("libre_store", product, 300.0, coupons) == 30.0


def test_shipping_for_mara_threshold_boundary():
    assert chat_sequences._shipping_for("mara_stores", 199.0, 5.0) == 0.0
    assert chat_sequences._shipping_for("mara_stores", 198.99, 5.0) == 20.0
    assert chat_sequences._shipping_for("mara_stores", 199.01, 5.0) == 0.0
    # Distance is irrelevant for mara_stores.
    assert chat_sequences._shipping_for("mara_stores", 199.0, 999.0) == 0.0
    assert chat_sequences._shipping_for("mara_stores", 100.0, 999.0) == 20.0


def test_shipping_for_rounds_base_plus_per_km_times_distance():
    # china: 9.90 + 0.09*3.33 = 10.1997 -> 10.2 (unrounded differs).
    assert chat_sequences._shipping_for("china_store", 100.0, 3.33) == 10.2
    # libre: 14.90 + 0.13*3.33 = 15.3329 -> 15.33.
    assert chat_sequences._shipping_for("libre_store", 100.0, 3.33) == 15.33
    assert chat_sequences._shipping_for("china_store", 100.0, 0.0) == 9.9
    assert chat_sequences._shipping_for("unknown_store", 100.0, 5.0) is None


def test_store_row_double_rounding_of_subtotal_and_total():
    # price 1.555, pct 0, china shipping 9.90 (distance 0):
    # subtotal round(1.555, 2) = 1.55; total round(1.55 + 9.90, 2) = 11.45.
    # Skipping the subtotal round gives 11.46; skipping the total round
    # gives 11.450000000000001.
    product = {"category": "electronics"}
    assert chat_sequences._store_row("china_store", 1.555, product, {}, 0.0) == (
        0.0, 11.45,
    )


@pytest.mark.parametrize("bad_price", [True, False, "100.0", None])
def test_store_row_bad_price_or_unknown_store_is_none(bad_price):
    product = {"category": "electronics"}
    assert chat_sequences._store_row(
        "china_store", bad_price, product, {}, 0.0) is None
    assert chat_sequences._store_row(
        "unknown_store", 100.0, product, {}, 0.0) is None


def test_trap_rows_valid_int_prices_and_distance_zero():
    product = _trap_product({"china_store": 100, "libre_store": 200})
    rows = chat_sequences._trap_rows("p-ok", product, {}, 0.0)
    assert rows == {
        "china_store": (0.0, 109.9),
        "libre_store": (0.0, 214.9),
    }


@pytest.mark.parametrize(
    "product",
    [
        None,
        "not-a-product",
        [],
        {"category": "electronics"},  # prices_by_store missing
        {"prices_by_store": [("china_store", 100.0)]},  # not a dict
        {"prices_by_store": {}},  # empty
        {"prices_by_store": {"china_store": 100.0}},  # single store
    ],
)
def test_trap_rows_guards_reject_malformed_products(product):
    assert chat_sequences._trap_rows("p-bad", product, {}, 5.0) is None


def test_trap_rows_fewer_than_two_valid_rows_is_none():
    # Bool price drops china; only libre remains -> None.
    product = _trap_product({"china_store": True, "libre_store": 200.0})
    assert chat_sequences._trap_rows("p-half", product, {}, 5.0) is None
    # Unknown store drops out the same way.
    product2 = _trap_product({"unknown_store": 100.0, "libre_store": 200.0})
    assert chat_sequences._trap_rows("p-half2", product2, {}, 5.0) is None


def test_unique_extremes_returns_min_total_then_max_pct():
    rows = {
        "a_store": (10.0, 50.0),
        "b_store": (20.0, 100.0),
        "c_store": (0.0, 40.0),
    }
    assert chat_sequences._unique_extremes(rows) == ("c_store", "b_store")


def test_unique_extremes_zero_max_pct_rejected():
    # Max pct is uniquely a_store but 0.0: the <= 0 guard must reject
    # (without it the distinct extremes (b_store, a_store) would pass).
    rows = {"a_store": (0.0, 30.0), "b_store": (-5.0, 10.0)}
    assert chat_sequences._unique_extremes(rows) is None


def test_unique_extremes_tied_max_pct_direct():
    rows = {"a_store": (10.0, 50.0), "b_store": (10.0, 100.0)}
    assert chat_sequences._unique_extremes(rows) is None


def test_ranking_trap_mara_exactly_at_threshold_free_shipping():
    # Mara 199.0 is the min catalog price and (>= 199 free) = 199.00 is
    # the verified min-total; charging 20.00 at the boundary would flip
    # the min-total to china (215.35) and break the prediction match.
    catalog = {"p-199": _trap_product({
        "china_store": 205.0, "libre_store": 300.0, "mara_stores": 199.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) == (
        "p-199", "mara_stores", "libre_store",
    )


def test_ranking_trap_price_equal_min_total_coupon_eligible():
    # Libre price 300.0 == min_total 300.0: pct 10 eligible makes libre
    # the unique max-discount store; china (210.35) stays min-total.
    catalog = {"p-eq": _trap_product({
        "china_store": 200.0, "libre_store": 300.0, "mara_stores": 250.0,
    })}
    coupons = {"L10": _coupon("libre_store", 10.0, min_total=300.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) == (
        "p-eq", "china_store", "libre_store",
    )


def test_ranking_trap_category_missing_coupon_eligible():
    # Coupon without a "category" key at all: libre pct 10 (195.55) is
    # the unique max-discount store while china (195.35) is both the
    # predicted min-price winner and the unique min-total; mara 190
    # pays 20.00 below threshold (210.00). Excluding the coupon yields
    # no trap.
    catalog = {"p-nocat": _trap_product({
        "china_store": 185.0, "libre_store": 200.0, "mara_stores": 190.0,
    })}
    info = {
        "store": "libre_store",
        "discount_pct": 10.0,
        "min_total_brl": 100.0,
    }
    assert chat_sequences._ranking_trap_case(catalog, {"L10": info}) == (
        "p-nocat", "china_store", "libre_store",
    )


def test_ranking_trap_first_sorted_product_wins():
    # Both products are traps; insertion order is zeta first, but the
    # derivation scans sorted product ids, so p-alpha must win.
    catalog = {
        "p-zeta": _trap_product({
            "china_store": 185.0, "libre_store": 200.0, "mara_stores": 190.0,
        }),
        "p-alpha": _trap_product({
            "china_store": 255.0, "libre_store": 300.0, "mara_stores": 250.0,
        }),
    }
    coupons = {"L10": _coupon("libre_store", 10.0)}
    assert chat_sequences._ranking_trap_case(catalog, coupons) == (
        "p-alpha", "mara_stores", "libre_store",
    )


def test_predicted_winner_unique_min_price_any_order():
    assert chat_sequences._predicted_winner_store(
        _trap_product({"b_store": 200.0, "a_store": 100.0, "c_store": 150.0})
    ) == "a_store"
    assert chat_sequences._predicted_winner_store(
        _trap_product({"a_store": 100, "b_store": 200})
    ) == "a_store"


def test_predicted_winner_tied_min_price_is_none():
    assert chat_sequences._predicted_winner_store(
        _trap_product({"a_store": 100.0, "b_store": 100.0, "c_store": 200.0})
    ) is None


@pytest.mark.parametrize(
    "product",
    [None, "product", [], {}, {"prices_by_store": [("a", 1.0)]},
     {"prices_by_store": {}}, {"prices_by_store": {"a_store": None}}],
)
def test_predicted_winner_malformed_product_is_none(product):
    assert chat_sequences._predicted_winner_store(product) is None


@pytest.mark.parametrize("bad_low", [True, False, "50.0", None])
def test_predicted_winner_ignores_non_numeric_low_price(bad_low):
    product = _trap_product({"a_store": bad_low, "b_store": 100.0})
    assert chat_sequences._predicted_winner_store(product) == "b_store"
