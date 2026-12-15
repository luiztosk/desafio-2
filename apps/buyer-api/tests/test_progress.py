"""WS progress emitter tests (Plan 67 S5b, §14).

Fake-only: recording sink, fake DynamoDB table / API-Gateway management
client, fake hook events, fake agent factory. No live AWS, LLM, real
boto3 calls, or strands Agent construction. Expected pt-BR copy below is
written independently from the §14.2 table — never imported from the
implementation map.
"""

import copy
import json
import logging
import subprocess
import sys
import types
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from buyer_api.progress import (
    GENERIC_PROGRESS_COPY,
    PROGRESS_COPY,
    DisabledProgressEmitter,
    ProgressCore,
    WsProgressEmitter,
    create_progress_hook,
    resolve_progress_emitter,
)

FIXED = datetime(2026, 12, 14, 20, 17, 39, tzinfo=UTC)
FIXED_TS = "2026-12-14T20:17:39+00:00"
SECRET = "sentinel-secret-text"
USER_TEXT = "SENTINEL-USER-UTTERANCE"
EMAIL = "sentinel@example.invalid"
TOKEN = "SENTINEL-TOKEN"
AMOUNT = "9999-amount"

EXPECTED_COPY = {
    "aggregator_coupons": {
        "start": "Buscando cupons em todas as lojas...",
        "done": "Cupons encontrados.",
        "blocked": "Não foi possível buscar os cupons.",
    },
    "store_applicable_coupons": {
        "start": "Verificando cupons aplicáveis...",
        "done": "Cupons aplicáveis verificados.",
        "blocked": "Não foi possível verificar os cupons aplicáveis.",
    },
    "shipping_quotes": {
        "start": "Consultando as opções de entrega...",
        "done": "Opções de entrega consultadas.",
        "blocked": "Não foi possível consultar as opções de entrega.",
    },
    "get_checkout_context": {
        "start": "Consultando seu contexto de compra...",
        "done": "Contexto de compra consultado.",
        "blocked": "Não foi possível consultar seu contexto de compra.",
    },
    "commit_order": {
        "start": "Confirmando sua escolha...",
        "done": "Escolha confirmada.",
        "blocked": "Não foi possível confirmar sua escolha.",
    },
    "clear_product_lock": {
        "start": "Limpando a seleção atual...",
        "done": "Seleção limpa.",
        "blocked": "Não foi possível limpar a seleção atual.",
    },
}
EXPECTED_GENERIC = {
    "start": "Processando...",
    "done": "Etapa concluída.",
    "blocked": "Não foi possível concluir esta etapa.",
}
FRAME_KEYS = {"type", "seq", "task_id", "tool", "phase", "message", "ts"}


class RecordingEmitter:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def emit(self, *, user_id, frame):
        self.calls.append((user_id, copy.deepcopy(frame)))
        if self.error is not None:
            raise self.error


class FakeEvent:
    """Strands-shaped hook event double; ``result`` records any access."""

    def __init__(
        self,
        tool="shipping_quotes",
        *,
        task_id="task-9",
        user_id="user-secret-9",
        cancel_tool=False,
        exception=None,
        duration=1.25,
        extra_state=None,
        drop=(),
    ):
        self.tool_use = {
            "name": tool,
            "toolUseId": "tu-9",
            "input": {"utterance": USER_TEXT, "email": EMAIL, "amount": AMOUNT},
        }
        self.invocation_state = {
            "task_id": task_id,
            "user_id": user_id,
            "utterance": USER_TEXT,
            "email": EMAIL,
            "token": TOKEN,
            "amount": AMOUNT,
        }
        if extra_state:
            self.invocation_state.update(extra_state)
        self.cancel_tool = cancel_tool
        self.exception = exception
        self.duration = duration
        for name in drop:
            delattr(self, name)
        self.result_accesses = 0
        self._result = {"blocked": "budget", "text": SECRET, "amount": AMOUNT}

    @property
    def result(self):
        self.result_accesses += 1
        return self._result


def registry_callbacks(hook):
    registered = {}

    class Registry:
        def add_callback(self, event_type, callback):
            registered[event_type] = callback

    hook.register_hooks(Registry())
    return registered


def drive_before(hook, event):
    from strands.hooks.events import BeforeToolCallEvent

    return registry_callbacks(hook)[BeforeToolCallEvent](event)


def drive_after(hook, event):
    from strands.hooks.events import AfterToolCallEvent

    return registry_callbacks(hook)[AfterToolCallEvent](event)


def fixed_hook(sink=None):
    sink = sink or RecordingEmitter()
    hook = create_progress_hook(sink, now_fn=lambda: FIXED)
    return hook, sink


def frame_of(sink, index=0):
    return sink.calls[index][1]


# ---------------------------------------------------------------------------
# Copy map + exact frames through the adapter mapping (§14.6 items 1-2)
# ---------------------------------------------------------------------------
def test_copy_maps_exact_structure_and_ellipsis_style():
    assert set(PROGRESS_COPY) == set(EXPECTED_COPY)
    assert len(PROGRESS_COPY) == 6
    assert set(GENERIC_PROGRESS_COPY) == {"start", "done", "blocked"}
    for table in (PROGRESS_COPY, GENERIC_PROGRESS_COPY):
        for phase_map in ([table] if table is GENERIC_PROGRESS_COPY else table.values()):
            assert set(phase_map) == {"start", "done", "blocked"}
            assert phase_map["start"].endswith("...")
            assert not phase_map["start"].endswith("....")
            assert phase_map["done"].endswith(".")
            assert not phase_map["done"].endswith("..")
            assert phase_map["blocked"].endswith(".")
            assert not phase_map["blocked"].endswith("..")
            for text in phase_map.values():
                assert "…" not in text
                assert text == text.strip()


@pytest.mark.parametrize("tool, phases", sorted(EXPECTED_COPY.items()))
def test_exact_copy_every_tool_every_phase(tool, phases):
    hook, sink = fixed_hook()
    base = {"tool": tool, "task_id": "task-9", "user_id": "user-secret-9"}
    drive_before(hook, FakeEvent(tool=tool))
    assert frame_of(sink) == {
        "type": "progress", "seq": 1, "task_id": "task-9", "tool": tool,
        "phase": "start", "message": phases["start"], "ts": FIXED_TS,
    }
    drive_after(hook, FakeEvent(tool=tool))
    assert frame_of(sink, 1) == {
        "type": "progress", "seq": 2, "task_id": "task-9", "tool": tool,
        "phase": "done", "message": phases["done"], "ts": FIXED_TS,
    }
    hook2, sink2 = fixed_hook()
    drive_before(hook2, FakeEvent(tool=tool, cancel_tool="budget blocked"))
    assert sink2.calls == [
        (
            "user-secret-9",
            {
                "type": "progress", "seq": 1, "task_id": "task-9", "tool": tool,
                "phase": "blocked", "message": phases["blocked"], "ts": FIXED_TS,
            },
        )
    ]
    drive_after(hook2, FakeEvent(tool=tool, exception=RuntimeError(SECRET)))
    assert frame_of(sink2, 1)["phase"] == "blocked"
    assert frame_of(sink2, 1)["message"] == phases["blocked"]
    assert base["task_id"] == "task-9"


@pytest.mark.parametrize("phase", ["start", "done", "blocked"])
def test_generic_fallback_for_unknown_tool_keeps_tool_name(phase):
    hook, sink = fixed_hook()
    if phase == "start":
        drive_before(hook, FakeEvent(tool="product_catalog"))
    elif phase == "done":
        drive_after(hook, FakeEvent(tool="weird_unknown_tool"))
    else:
        drive_before(hook, FakeEvent(tool="weird_unknown_tool", cancel_tool=True))
    user_id, frame = sink.calls[0]
    assert user_id == "user-secret-9"
    assert frame["message"] == EXPECTED_GENERIC[phase]
    assert frame["tool"] == ("product_catalog" if phase == "start" else "weird_unknown_tool")
    assert frame["phase"] == phase
    assert set(frame) == FRAME_KEYS


# ---------------------------------------------------------------------------
# Hook mapping truth table (§14.6 item 11)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cancelled,phase", [(False, "start"), ("", "start"), (0, "start"), (None, "start"), (True, "blocked"), ("{\"blocked\": 1}", "blocked"), (1, "blocked")])
def test_before_cancel_tool_truthiness(cancelled, phase):
    hook, sink = fixed_hook()
    drive_before(hook, FakeEvent(cancel_tool=cancelled))
    assert [call[1]["phase"] for call in sink.calls] == [phase]
    assert len(sink.calls) == 1


@pytest.mark.parametrize(
    "exception,duration,phase",
    [
        (None, 1.25, "done"),
        (None, 0.0, "done"),
        (None, None, "blocked"),
        (RuntimeError(SECRET), 1.25, "blocked"),
        (RuntimeError(SECRET), None, "blocked"),
        (ValueError("x"), 0.0, "blocked"),
    ],
)
def test_after_done_iff_exception_none_and_duration_set(exception, duration, phase):
    hook, sink = fixed_hook()
    event = FakeEvent(exception=exception, duration=duration)
    drive_after(hook, event)
    assert len(sink.calls) == 1
    assert sink.calls[0][1]["phase"] == phase
    assert event.result_accesses == 0


def test_after_blocked_result_dict_still_done_and_result_never_read():
    hook, sink = fixed_hook()
    event = FakeEvent(exception=None, duration=2.0)
    drive_after(hook, event)
    assert sink.calls[0][1]["phase"] == "done"
    assert sink.calls[0][1]["message"] == "Opções de entrega consultadas."
    assert event.result_accesses == 0
    serialized = json.dumps(sink.calls[0][1], ensure_ascii=False)
    assert SECRET not in serialized and AMOUNT not in serialized


def test_after_missing_duration_attr_is_blocked():
    hook, sink = fixed_hook()
    drive_after(hook, FakeEvent(drop=("duration",)))
    assert sink.calls[0][1]["phase"] == "blocked"


def test_registered_callbacks_are_before_and_after_only():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    hook, _sink = fixed_hook()
    registered = registry_callbacks(hook)
    assert set(registered) == {BeforeToolCallEvent, AfterToolCallEvent}
    assert registered[BeforeToolCallEvent].__self__ is hook
    assert registered[AfterToolCallEvent].__self__ is hook


@pytest.mark.parametrize(
    "overrides",
    [
        {"task_id": None}, {"task_id": ""}, {"task_id": 42},
        {"user_id": None}, {"user_id": ""}, {"user_id": 42},
        {"tool": None}, {"tool": ""}, {"tool": 42},
    ],
)
def test_missing_or_bad_ids_skip_without_seq_consumption(overrides):
    hook, sink = fixed_hook()
    drive_before(hook, FakeEvent(**overrides))
    drive_after(hook, FakeEvent(**overrides))
    assert sink.calls == []
    drive_before(hook, FakeEvent())
    assert sink.calls[0][1]["seq"] == 1


def test_missing_invocation_state_and_tool_use_skip_silently():
    hook, sink = fixed_hook()
    event = FakeEvent()
    event.invocation_state = None
    drive_before(hook, event)
    event2 = FakeEvent()
    event2.tool_use = "junk"
    drive_after(hook, event2)
    event3 = FakeEvent()
    event3.tool_use = {"toolUseId": "tu-only"}
    drive_before(hook, event3)
    assert sink.calls == []


def test_exploding_event_and_raising_emitter_never_raise():
    hook, sink = fixed_hook()

    class ExplodingEvent:
        cancel_tool = False

        def __init__(self):
            self.invocation_state = {"task_id": "task-9", "user_id": "user-secret-9"}

        @property
        def tool_use(self):
            raise RuntimeError(SECRET)

    assert drive_before(hook, ExplodingEvent()) is None
    assert sink.calls == []

    hook2, sink2 = fixed_hook(RecordingEmitter(error=RuntimeError(SECRET)))
    assert drive_before(hook2, FakeEvent()) is None
    assert len(sink2.calls) == 1
    assert len(sink2.calls[0][1]) == 7


# ---------------------------------------------------------------------------
# Core: seq, defaults, forbidden content (§14.6 items 3-4)
# ---------------------------------------------------------------------------
def test_seq_increments_and_fresh_core_resets():
    sink = RecordingEmitter()
    core = ProgressCore(sink, now_fn=lambda: FIXED)
    core.before_tool_call("shipping_quotes", "t-1", "u-1")
    core.after_tool_call("shipping_quotes", "t-1", "u-1", exception=None, duration=0.5)
    core.before_tool_call("commit_order", "t-1", "u-1", cancelled=True)
    assert [call[1]["seq"] for call in sink.calls] == [1, 2, 3]
    fresh = ProgressCore(sink, now_fn=lambda: FIXED)
    fresh.before_tool_call("shipping_quotes", "t-2", "u-2")
    assert sink.calls[3][1]["seq"] == 1
    assert sink.calls[3][0] == "u-2"


def test_core_default_now_fn_iso_utc_and_seq_type():
    sink = RecordingEmitter()
    ProgressCore(sink).before_tool_call("commit_order", "t", "u")
    frame = sink.calls[0][1]
    assert type(frame["seq"]) is int and frame["seq"] == 1
    parsed = datetime.fromisoformat(frame["ts"])
    assert frame["ts"].endswith("+00:00") and parsed.tzinfo is not None


def test_core_now_fn_failure_consumes_no_seq():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError(SECRET)
        return FIXED

    sink = RecordingEmitter()
    core = ProgressCore(sink, now_fn=flaky)
    core.before_tool_call("commit_order", "t", "u")
    assert sink.calls == []
    core.before_tool_call("commit_order", "t", "u")
    assert sink.calls[0][1]["seq"] == 1


def test_frame_exact_keys_and_no_forbidden_content():
    hook, sink = fixed_hook()
    event = FakeEvent(extra_state={"session": "SENTINEL-SESSION", "cap_usdc": AMOUNT})
    drive_before(hook, event)
    drive_after(hook, event)
    for user_id, frame in sink.calls:
        assert user_id == "user-secret-9"
        assert set(frame) == FRAME_KEYS
        assert "user_id" not in frame
        serialized = json.dumps(frame, ensure_ascii=False)
        for forbidden in (USER_TEXT, SECRET, EMAIL, TOKEN, AMOUNT, "user-secret-9", "SENTINEL-SESSION"):
            assert forbidden not in serialized


# ---------------------------------------------------------------------------
# Production sink fakes (§14.6 items 5-10)
# ---------------------------------------------------------------------------
class GoneStatus(Exception):
    def __init__(self, code=410):
        super().__init__(SECRET)
        self.status_code = code


class GoneCode(Exception):
    def __init__(self):
        super().__init__(SECRET)
        self.response = {"Error": {"Code": "GoneException", "Message": SECRET}}


class GoneHttp(Exception):
    def __init__(self, code=410):
        super().__init__(SECRET)
        self.response = {"ResponseMetadata": {"HTTPStatusCode": code}}


class FakeTable:
    def __init__(self, items=None, query_error=None, delete_error=None):
        self.items = items if items is not None else []
        self.query_error = query_error
        self.delete_error = delete_error
        self.queries = []
        self.deletes = []

    def query(self, *, IndexName, KeyConditionExpression):
        self.queries.append((IndexName, KeyConditionExpression))
        if self.query_error is not None:
            raise self.query_error
        return {"Items": self.items}

    def delete_item(self, *, Key):
        self.deletes.append(Key)
        if self.delete_error is not None:
            raise self.delete_error
        return {}


class FakeManagement:
    def __init__(self, errors=None):
        self.errors = errors or {}
        self.posts = []

    def post_to_connection(self, *, ConnectionId, Data):
        self.posts.append((ConnectionId, Data))
        if ConnectionId in self.errors:
            raise self.errors[ConnectionId]
        return {}


def sample_frame():
    return {
        "type": "progress", "seq": 1, "task_id": "task-9", "tool": "shipping_quotes",
        "phase": "start", "message": "Consultando as opções de entrega...", "ts": FIXED_TS,
    }


SAMPLE_BYTES = (
    b'{"type": "progress", "seq": 1, "task_id": "task-9", '
    b'"tool": "shipping_quotes", "phase": "start", '
    b'"message": "Consultando as op\xc3\xa7\xc3\xb5es de entrega...", '
    b'"ts": "2026-12-14T20:17:39+00:00"}'
)


def ws_emitter(table, management, endpoint="api123.execute-api.us-east-1.amazonaws.com/prod"):
    return WsProgressEmitter(endpoint, "ws-connections", table=table, management_client=management)


def test_delivery_posts_same_utf8_bytes_in_order_one_query_per_frame():
    table = FakeTable([{"connection_id": "c-1"}, {"connection_id": "c-2"}])
    management = FakeManagement()
    emitter = ws_emitter(table, management)
    assert emitter.emit(user_id="user-9", frame=sample_frame()) is None
    assert management.posts == [("c-1", SAMPLE_BYTES), ("c-2", SAMPLE_BYTES)]
    assert SAMPLE_BYTES == json.dumps(sample_frame(), ensure_ascii=False).encode("utf-8")
    assert b"\\u00e7" not in SAMPLE_BYTES
    assert table.deletes == []
    index_name, condition = table.queries[0]
    assert index_name == "user_id-index"
    key_obj, value = condition._values
    assert key_obj.name == "user_id"
    assert value == "user-9"
    emitter.emit(user_id="user-9", frame=sample_frame())
    assert len(table.queries) == 2
    assert len(management.posts) == 4


def test_delivery_skips_items_without_nonempty_string_connection_id():
    items = [
        {"connection_id": "c-1"}, {"other": 1}, {"connection_id": ""},
        {"connection_id": 123}, {"connection_id": None}, "junk-row",
        {"connection_id": "c-2"},
    ]
    table = FakeTable(items)
    management = FakeManagement()
    ws_emitter(table, management).emit(user_id="u", frame=sample_frame())
    assert [post[0] for post in management.posts] == ["c-1", "c-2"]
    assert table.deletes == []


@pytest.mark.parametrize("make_error", [lambda: GoneStatus(), GoneCode, lambda: GoneHttp(), lambda: GoneStatus(410)])
def test_gone_410_deletes_only_that_connection_and_continues(make_error):
    table = FakeTable([{"connection_id": "c-1"}, {"connection_id": "c-2"}, {"connection_id": "c-3"}])
    management = FakeManagement({"c-2": make_error()})
    emitter = ws_emitter(table, management)
    assert emitter.emit(user_id="u", frame=sample_frame()) is None
    assert [p[0] for p in management.posts] == ["c-1", "c-2", "c-3"]
    assert table.deletes == [{"connection_id": "c-2"}]


def test_gone_uppercase_status_plus_gone_code_combo():
    class Combo(Exception):
        status_code = 500

        def __init__(self):
            self.response = {"Error": {"Code": "GoneException"}}

    table = FakeTable([{"connection_id": "c-1"}])
    management = FakeManagement({"c-1": Combo()})
    ws_emitter(table, management).emit(user_id="u", frame=sample_frame())
    assert table.deletes == [{"connection_id": "c-1"}]


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError(SECRET),
        GoneStatus(411),
        GoneHttp(500),
        SimpleNamespace(response="junk"),
        SimpleNamespace(response={"Error": "junk"}),
        SimpleNamespace(response={"Error": {"Code": "goneexception"}}),
        SimpleNamespace(response={"ResponseMetadata": "junk"}),
        SimpleNamespace(response={"ResponseMetadata": {"HTTPStatusCode": "410"}}),
        SimpleNamespace(status_code="410"),
        object(),
    ],
)
def test_non_gone_post_failure_swallowed_generic_log_continues(error, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = FakeTable([{"connection_id": "c-1"}, {"connection_id": "c-2"}])
    management = FakeManagement({"c-1": error})
    emitter = ws_emitter(table, management)
    assert emitter.emit(user_id="user-9", frame=sample_frame()) is None
    assert [p[0] for p in management.posts] == ["c-1", "c-2"]
    assert table.deletes == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert SECRET not in caplog.text
    assert "user-9" not in caplog.text and "c-1" not in caplog.text


def test_delete_failure_after_gone_swallowed_and_continues(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = FakeTable(
        [{"connection_id": "c-1"}, {"connection_id": "c-2"}],
        delete_error=RuntimeError(SECRET),
    )
    management = FakeManagement({"c-1": GoneStatus()})
    ws_emitter(table, management).emit(user_id="u", frame=sample_frame())
    assert [p[0] for p in management.posts] == ["c-1", "c-2"]
    assert table.deletes == [{"connection_id": "c-1"}]
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert SECRET not in caplog.text


def test_lookup_failure_swallowed_zero_posts_one_log(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = FakeTable(query_error=RuntimeError(SECRET))
    management = FakeManagement()
    assert ws_emitter(table, management).emit(user_id="u", frame=sample_frame()) is None
    assert management.posts == [] and table.deletes == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert SECRET not in caplog.text


def test_zero_connections_zero_posts_no_log_and_no_management_build(caplog, monkeypatch):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    calls = install_fake_boto3(monkeypatch)
    table = FakeTable([])
    emitter = WsProgressEmitter("api.execute-api.r.amazonaws.com/prod", "tbl-x", table=table)
    assert emitter.emit(user_id="u", frame=sample_frame()) is None
    assert caplog.records == []
    assert calls["client"] == []


def install_fake_boto3(monkeypatch, *, table_obj=None, client_obj=None, resource_error=None, client_error=None):
    calls = {"client": [], "resource": [], "table_names": []}
    module = types.ModuleType("boto3")

    class FakeResource:
        def Table(self, name):
            calls["table_names"].append(name)
            return table_obj

    def fake_resource(service, **kwargs):
        calls["resource"].append((service, kwargs))
        if resource_error is not None:
            raise resource_error
        return FakeResource()

    def fake_client(service, **kwargs):
        calls["client"].append((service, kwargs))
        if client_error is not None:
            raise client_error
        return client_obj

    module.resource = fake_resource  # type: ignore[attr-defined]
    module.client = fake_client  # type: ignore[attr-defined]
    conditions = types.ModuleType("boto3.dynamodb.conditions")

    class FakeKey:
        def __init__(self, name):
            self.name = name

        def eq(self, value):
            return ("eq", self.name, value)

    conditions.Key = FakeKey  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", module)
    monkeypatch.setitem(sys.modules, "boto3.dynamodb", types.ModuleType("boto3.dynamodb"))
    monkeypatch.setitem(sys.modules, "boto3.dynamodb.conditions", conditions)
    return calls


def test_lazy_build_failure_table_swallowed_one_log(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    calls = install_fake_boto3(monkeypatch, resource_error=RuntimeError(SECRET))
    emitter = WsProgressEmitter("api.execute-api.r.amazonaws.com/prod", "tbl-x", region_name="eu-1")
    assert emitter.emit(user_id="u", frame=sample_frame()) is None
    assert calls["resource"] == [("dynamodb", {"region_name": "eu-1"})]
    assert calls["client"] == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]


def test_lazy_build_failure_management_swallowed_one_log(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = FakeTable([{"connection_id": "c-1"}, {"connection_id": "c-2"}])
    calls = install_fake_boto3(monkeypatch, client_error=RuntimeError(SECRET))
    emitter = WsProgressEmitter(
        "api.execute-api.r.amazonaws.com/prod", "tbl-x", table=table, region_name="eu-2"
    )
    assert emitter.emit(user_id="u", frame=sample_frame()) is None
    assert calls["client"] == [
        ("apigatewaymanagementapi", {"endpoint_url": "https://api.execute-api.r.amazonaws.com/prod", "region_name": "eu-2"})
    ]
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert len(table.queries) == 1


def test_lazy_builds_cached_and_injected_bypass_boto3(monkeypatch):
    table = FakeTable([{"connection_id": "c-1"}])
    management = FakeManagement()
    calls = install_fake_boto3(monkeypatch, table_obj=table, client_obj=management)
    emitter = WsProgressEmitter(
        "api9.execute-api.us-west-2.amazonaws.com/prod", "tbl-lazy", region_name="us-west-2"
    )
    emitter.emit(user_id="u-1", frame=sample_frame())
    emitter.emit(user_id="u-1", frame=sample_frame())
    assert calls["resource"] == [("dynamodb", {"region_name": "us-west-2"})]
    assert calls["table_names"] == ["tbl-lazy"]
    assert calls["client"] == [
        ("apigatewaymanagementapi", {"endpoint_url": "https://api9.execute-api.us-west-2.amazonaws.com/prod", "region_name": "us-west-2"})
    ]
    assert len(management.posts) == 2
    assert table.queries[0][1] == ("eq", "user_id", "u-1")

    calls2 = install_fake_boto3(
        monkeypatch,
        resource_error=AssertionError("must not build"),
        client_error=AssertionError("must not build"),
    )
    injected = ws_emitter(table, management)
    injected.emit(user_id="u-2", frame=sample_frame())
    assert calls2["resource"] == [] and calls2["client"] == []


@pytest.mark.parametrize(
    "raw",
    [
        "api123.execute-api.us-east-1.amazonaws.com/prod",
        "https://api123.execute-api.us-east-1.amazonaws.com/prod",
        "http://api123.execute-api.us-east-1.amazonaws.com/prod",
        "HTTPS://api123.execute-api.us-east-1.amazonaws.com/prod/",
        "Http://api123.execute-api.us-east-1.amazonaws.com/prod///",
        "  https://api123.execute-api.us-east-1.amazonaws.com/prod  ",
    ],
)
def test_endpoint_normalization(raw, monkeypatch):
    table = FakeTable([{"connection_id": "c-1"}])
    management = FakeManagement()
    calls = install_fake_boto3(monkeypatch, client_obj=management)
    emitter = WsProgressEmitter(raw, "tbl-x", table=table)
    emitter.emit(user_id="u", frame=sample_frame())
    assert calls["client"] == [
        ("apigatewaymanagementapi", {"endpoint_url": "https://api123.execute-api.us-east-1.amazonaws.com/prod", "region_name": None})
    ]
    assert management.posts == [("c-1", SAMPLE_BYTES)]


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"WS_API_ENDPOINT": "api.example/prod"},
        {"DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-x"},
        {"WS_API_ENDPOINT": "", "DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-x"},
        {"WS_API_ENDPOINT": "api.example/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": ""},
        {"WS_API_ENDPOINT": "   ", "DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-x"},
        {"WS_API_ENDPOINT": "api.example/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": "  "},
        {"WS_API_ENDPOINT": 123, "DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-x"},
        {"WS_API_ENDPOINT": "api.example/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": None},
        {"WS_API_ENDPOINT": ["x"], "DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-x"},
    ],
)
def test_resolver_env_unset_disabled_no_boto3_construction(environ, monkeypatch):
    calls = install_fake_boto3(monkeypatch)
    emitter = resolve_progress_emitter(environ)
    assert isinstance(emitter, DisabledProgressEmitter)
    assert emitter.emit(user_id="u", frame=sample_frame()) is None
    assert calls["client"] == [] and calls["resource"] == []


def test_resolver_both_set_ws_and_stripped_table(monkeypatch):
    calls = install_fake_boto3(monkeypatch)
    emitter = resolve_progress_emitter(
        {"WS_API_ENDPOINT": "  api.example/prod ", "DYNAMODB_WS_CONNECTIONS_TABLE": "  tbl-pad  "}
    )
    assert isinstance(emitter, WsProgressEmitter)
    assert emitter.table_name == "tbl-pad"
    assert emitter.endpoint_url == "https://api.example/prod"
    assert calls["client"] == [] and calls["resource"] == []


def test_resolver_none_reads_os_environ(monkeypatch):
    monkeypatch.setenv("WS_API_ENDPOINT", "api.osenv/prod")
    monkeypatch.setenv("DYNAMODB_WS_CONNECTIONS_TABLE", "tbl-os")
    emitter = resolve_progress_emitter()
    assert isinstance(emitter, WsProgressEmitter)
    assert emitter.table_name == "tbl-os"
    monkeypatch.delenv("WS_API_ENDPOINT")
    assert isinstance(resolve_progress_emitter(), DisabledProgressEmitter)
    monkeypatch.delenv("DYNAMODB_WS_CONNECTIONS_TABLE")
    monkeypatch.setenv("WS_API_ENDPOINT", "api.osenv/prod")
    assert isinstance(resolve_progress_emitter(), DisabledProgressEmitter)


def test_disabled_emitter_emit_is_noop_none():
    assert DisabledProgressEmitter().emit(user_id="u", frame={"x": 1}) is None


# ---------------------------------------------------------------------------
# Wiring: build_agent / runner / worker (§14.6 items 12-14)
# ---------------------------------------------------------------------------
def test_build_agent_hooks_budget_first_progress_second_and_factory_args(monkeypatch):
    import strands

    from buyer_api.agent import build_agent
    from buyer_api.hooks import BudgetGuard as BudgetGuardCls
    from buyer_api.progress import ProgressHook

    constructed = []

    class CountingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    monkeypatch.setattr(strands, "Agent", CountingAgent)
    factory_calls = []
    real_factory = None

    import buyer_api.agent as agent_module
    import buyer_api.progress as progress_module

    real_factory = progress_module.create_progress_hook

    def counting_factory(emitter):
        factory_calls.append(emitter)
        return real_factory(emitter)

    monkeypatch.setattr(agent_module, "create_progress_hook", counting_factory)
    sink = RecordingEmitter()
    build_agent(object(), model=object(), profile="public_only", paid_tools=None, progress=sink)
    assert len(constructed) == 1
    hooks = constructed[0]["hooks"]
    assert len(hooks) == 2
    assert isinstance(hooks[0], BudgetGuardCls)
    assert isinstance(hooks[1], ProgressHook)
    assert hooks[1].emitter is sink
    assert hooks[1].core.emitter is sink
    assert factory_calls == [sink]

    constructed.clear()
    factory_calls.clear()
    build_agent(object(), model=object(), profile="public_only", paid_tools=None)
    assert len(constructed[0]["hooks"]) == 1
    assert isinstance(constructed[0]["hooks"][0], BudgetGuardCls)
    assert factory_calls == []


def make_turn_request(**overrides):
    from buyer_api.stores import AccountSettings
    from buyer_api.turn_runner import TurnRequest
    from shared_python.in_memory_ledger import InMemoryLedger

    fields = {
        "message": "buy a phone",
        "task_id": "task-1",
        "session_id": "session-1",
        "user_id": "user-1",
        "invocation_state": {"user_id": "user-1", "task_id": "task-1"},
        "ledger": InMemoryLedger(),
        "agent_state": {"product_id": None, "locked_store": None, "coupon_code": None},
        "settings_snapshot": AccountSettings(
            postal_code=None, shipping_method="standard",
            customer_profile={}, per_turn_spending_usdc=0.05,
        ),
    }
    fields.update(overrides)
    return TurnRequest(**fields)


class FakeFactoryAgent:
    def __call__(self, *args, **kwargs):
        return "fake-result"


def test_runner_passes_progress_only_when_set(monkeypatch):
    from buyer_api.turn_runner import StrandsTurnRunner

    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return FakeFactoryAgent()

    runner = StrandsTurnRunner(agent_factory=factory)
    sink = RecordingEmitter()
    runner.run(make_turn_request(progress_emitter=sink))
    assert calls[0]["progress"] is sink
    assert set(calls[0]) == {"ledger", "profile", "state", "paid_tools", "progress"}

    calls.clear()
    runner.run(make_turn_request())
    assert "progress" not in calls[0]
    assert set(calls[0]) == {"ledger", "profile", "state", "paid_tools"}

    calls.clear()
    runner.run(make_turn_request(progress_emitter=None))
    assert "progress" not in calls[0]

    calls.clear()
    duck = SimpleNamespace(
        message="m", invocation_state={"user_id": "u"},
        ledger=object(), agent_state={},
    )
    runner.run(duck)
    assert "progress" not in calls[0]
    assert set(calls[0]) == {"ledger", "profile", "state", "paid_tools"}


def test_turn_request_default_progress_is_none():
    request = make_turn_request()
    assert request.progress_emitter is None


class CaptureRunner:
    def __init__(self):
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        from buyer_api.turn_runner import TurnOutcome

        return TurnOutcome(status="completed", text="ok")


def worker_stack(sink_marker):
    from buyer_api.stores import InMemorySessionStore
    from buyer_api.tasks import InMemoryTaskStore
    from buyer_api.traces import InMemoryTraceStore
    from buyer_api.worker import ChatTaskWorker
    from shared_python.in_memory_ledger import InMemoryLedger

    clock_now = lambda: FIXED
    ledger = InMemoryLedger()
    ledger.set_cap("task-w", 0.10)
    sessions = InMemorySessionStore()
    session = sessions.create("owner-w")
    tasks = InMemoryTaskStore()
    tasks.create(
        {
            "task_id": "task-w",
            "user_id": "owner-w",
            "session_id": session.session_id,
            "created_at": FIXED_TS,
            "updated_at": FIXED_TS,
            "cap_usdc": 0.10,
            "message": "worker progress please",
            "invocation_state": {"user_id": "owner-w", "task_id": "task-w"},
            "settings_snapshot": {
                "postal_code": "11111-111", "shipping_method": "express",
                "customer_profile": {}, "per_turn_spending_usdc": 0.10,
            },
            "agent_state": {"product_id": None, "locked_store": None, "coupon_code": None},
            "session_version": session.version,
        }
    )
    runner = CaptureRunner()
    worker = ChatTaskWorker(
        task_store=tasks, session_store=sessions, ledger=ledger,
        trace_store=InMemoryTraceStore(), turn_runner=runner,
        finalize_turn=lambda *a, **k: 0.0,
        now_fn=clock_now, monotonic_fn=lambda: 10.0,
        progress_emitter=sink_marker,
    )
    return worker, runner, session


def test_worker_integration_sink_on_request_and_task_ids_via_hook():
    sink = RecordingEmitter()
    worker, runner, _session = worker_stack(sink)
    assert worker.progress_emitter is sink
    result = worker.handle({"Records": [{"body": json.dumps({"task_id": "task-w"})} ]}, None)
    assert result["results"] == [{"task_id": "task-w", "status": "completed"}]
    request = runner.requests[0]
    assert request.progress_emitter is sink
    assert request.invocation_state == {"user_id": "owner-w", "task_id": "task-w"}

    hook, _ = fixed_hook(sink)
    # Fresh sink view: hook above wraps same sink; drive with TASK state.
    event = FakeEvent(task_id=request.invocation_state["task_id"], user_id=request.invocation_state["user_id"])
    drive_before(hook, event)
    user_id, frame = sink.calls[-1]
    assert user_id == "owner-w"
    assert frame["task_id"] == "task-w"
    assert "owner-w" not in json.dumps(frame)


def test_worker_unset_emitter_is_none_on_request():
    worker, runner, _session = worker_stack(None)
    assert worker.progress_emitter is None
    result = worker.handle({"Records": [{"body": json.dumps({"task_id": "task-w"})} ]}, None)
    assert result["results"] == [{"task_id": "task-w", "status": "completed"}]
    assert runner.requests[0].progress_emitter is None


def test_build_default_worker_resolves_env_emitter(monkeypatch):
    from buyer_api.worker import _build_default_worker

    calls = install_fake_boto3(monkeypatch)
    worker = _build_default_worker(environ={"SELLER_ADDRESS": "0xabc"})
    assert isinstance(worker.progress_emitter, DisabledProgressEmitter)

    worker2 = _build_default_worker(
        environ={
            "SELLER_ADDRESS": "0xabc",
            "WS_API_ENDPOINT": "api.def.execute-api.r.amazonaws.com/prod",
            "DYNAMODB_WS_CONNECTIONS_TABLE": "tbl-def",
        }
    )
    assert isinstance(worker2.progress_emitter, WsProgressEmitter)
    assert worker2.progress_emitter.table_name == "tbl-def"
    assert worker2.progress_emitter.endpoint_url == "https://api.def.execute-api.r.amazonaws.com/prod"
    assert calls["client"] == [] and calls["resource"] == []

    # environ dict without WS vars wins over os.environ WS vars.
    monkeypatch.setenv("WS_API_ENDPOINT", "api.os/prod")
    monkeypatch.setenv("DYNAMODB_WS_CONNECTIONS_TABLE", "tbl-os")
    worker3 = _build_default_worker(environ={"SELLER_ADDRESS": "0xabc"})
    assert isinstance(worker3.progress_emitter, DisabledProgressEmitter)


# ---------------------------------------------------------------------------
# Import hygiene (§14.6 item 15)
# ---------------------------------------------------------------------------
def test_progress_import_light_fresh_interpreter():
    repo_root = Path(__file__).resolve().parents[3]
    code = (
        "import sys, buyer_api.progress;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=str(repo_root),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr


def test_agent_worker_turn_runner_main_import_light_fresh_interpreter():
    repo_root = Path(__file__).resolve().parents[3]
    code = (
        "import sys, buyer_api.worker, buyer_api.agent, buyer_api.turn_runner, buyer_api.main;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=str(repo_root),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
