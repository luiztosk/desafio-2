"""Root mirror mutation-hardening tests for Plan 67 S5b WS progress.

The mutmut runner collects root ``tests/`` only, so this file re-pins
the killing predicates of ``apps/buyer-api/tests/test_progress.py``
over the same public seams with its own doubles and independent
expected literals (never importing expected copy from
``buyer_api.progress``): exact §14.2 copy, exact frame key set,
seq/reset/no-consume, hook truth table, 410 shapes, swallowed faults,
env resolution, endpoint normalization, and the worker/runner/agent
wiring lines. Offline only — no live AWS/LLM/boto3/strands Agent.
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

import buyer_api.agent as agent_module
import buyer_api.progress as progress_module
import buyer_api.worker as worker_module
from buyer_api.progress import (
    GENERIC_PROGRESS_COPY,
    PROGRESS_COPY,
    DisabledProgressEmitter,
    ProgressCore,
    WsProgressEmitter,
    create_progress_hook,
    resolve_progress_emitter,
)
from buyer_api.turn_runner import TurnOutcome, TurnRequest
from buyer_api.worker import ChatTaskWorker, _build_default_worker

NOW = datetime(2026, 12, 14, 9, 30, 0, tzinfo=UTC)
NOW_TS = "2026-12-14T09:30:00+00:00"
LEAK = "mirror-leak-sentinel"
OWNER = "mirror-owner-7"
TASK = "mirror-task-7"

MIRROR_COPY = {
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
        "start": "Consultando seu CEP e perfil...",
        "done": "CEP e perfil consultados.",
        "blocked": "Não foi possível consultar seu CEP e perfil.",
    },
    "commit_offer": {
        "start": "Confirmando a melhor oferta...",
        "done": "Melhor oferta confirmada.",
        "blocked": "Não foi possível confirmar a melhor oferta.",
    },
    "clear_product_lock": {
        "start": "Limpando a seleção atual...",
        "done": "Seleção limpa.",
        "blocked": "Não foi possível limpar a seleção atual.",
    },
}
MIRROR_GENERIC = {
    "start": "Processando...",
    "done": "Etapa concluída.",
    "blocked": "Não foi possível concluir esta etapa.",
}
KEYS7 = {"type", "seq", "task_id", "tool", "phase", "message", "ts"}


@pytest.fixture(autouse=True)
def _fresh_progress_hook_class():
    """Reset the lazy adapter-class cache so each test rebuilds it fresh.

    Under fork-isolated mutation runs the parent process may already have
    built/cached ``_progress_hook_class``; without this reset the factory
    trampoline (and therefore its mutants) would never re-execute.
    """

    progress_module._progress_hook_class = None
    yield
    progress_module._progress_hook_class = None


class Sink:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def emit(self, *, user_id, frame):
        self.calls.append((user_id, copy.deepcopy(frame)))
        if self.error is not None:
            raise self.error
        return None


class Ev:
    def __init__(self, tool="commit_offer", task_id=TASK, user_id=OWNER,
                 cancel_tool=False, exception=None, duration=0.75, drop=()):
        self.tool_use = {"name": tool, "tool_name": "decoy-name", "toolUseId": "tu-m"}
        self.invocation_state = {
            "task_id": task_id, "taskId": "decoy-task", "user_id": user_id,
            "sub": "decoy-sub", "utterance": LEAK, "email": "m@x.invalid",
            "token": LEAK, "amount": "4242",
        }
        self.cancel_tool = cancel_tool
        self.exception = exception
        self.duration = duration
        for name in drop:
            delattr(self, name)
        self.result_hits = 0

    @property
    def result(self):
        self.result_hits += 1
        return {"blocked": LEAK, "amount": "4242"}


def callbacks(hook):
    seen = {}

    class Reg:
        def add_callback(self, event_type, cb):
            seen[event_type] = cb

    hook.register_hooks(Reg())
    return seen


def before(hook, event):
    from strands.hooks.events import BeforeToolCallEvent

    return callbacks(hook)[BeforeToolCallEvent](event)


def after(hook, event):
    from strands.hooks.events import AfterToolCallEvent

    return callbacks(hook)[AfterToolCallEvent](event)


def hook_with(now_fn=lambda: NOW):  # noqa: E731
    sink = Sink()
    return create_progress_hook(sink, now_fn=now_fn), sink


def test_mirror_copy_tables_exact_maps():
    assert PROGRESS_COPY == MIRROR_COPY
    assert GENERIC_PROGRESS_COPY == MIRROR_GENERIC


@pytest.mark.parametrize("tool,phases", sorted(MIRROR_COPY.items()))
def test_mirror_exact_frames_all_tools(tool, phases):
    hook, sink = hook_with()
    before(hook, Ev(tool=tool))
    after(hook, Ev(tool=tool))
    before(hook, Ev(tool=tool, cancel_tool="cancelled-by-guard"))
    after(hook, Ev(tool=tool, duration=None))
    assert sink.calls == [
        (OWNER, {"type": "progress", "seq": 1, "task_id": TASK, "tool": tool,
                 "phase": "start", "message": phases["start"], "ts": NOW_TS}),
        (OWNER, {"type": "progress", "seq": 2, "task_id": TASK, "tool": tool,
                 "phase": "done", "message": phases["done"], "ts": NOW_TS}),
        (OWNER, {"type": "progress", "seq": 3, "task_id": TASK, "tool": tool,
                 "phase": "blocked", "message": phases["blocked"], "ts": NOW_TS}),
        (OWNER, {"type": "progress", "seq": 4, "task_id": TASK, "tool": tool,
                 "phase": "blocked", "message": phases["blocked"], "ts": NOW_TS}),
    ]
    for _uid, frame in sink.calls:
        assert set(frame) == KEYS7 and type(frame["seq"]) is int


@pytest.mark.parametrize("phase", ["start", "done", "blocked"])
def test_mirror_generic_fallback_verbatim_tool(phase):
    hook, sink = hook_with()
    if phase == "start":
        before(hook, Ev(tool="product_catalog"))
    elif phase == "done":
        after(hook, Ev(tool="never_seen_tool"))
    else:
        after(hook, Ev(tool="never_seen_tool", exception=RuntimeError(LEAK)))
    frame = sink.calls[0][1]
    assert frame["message"] == MIRROR_GENERIC[phase]
    assert frame["tool"] == ("product_catalog" if phase == "start" else "never_seen_tool")
    assert frame["phase"] == phase and set(frame) == KEYS7


@pytest.mark.parametrize("cancelled,phase", [(False, "start"), ("", "start"), (0, "start"), (True, "blocked"), ("x", "blocked")])
def test_mirror_before_cancel_truthiness(cancelled, phase):
    hook, sink = hook_with()
    before(hook, Ev(cancel_tool=cancelled))
    assert [c[1]["phase"] for c in sink.calls] == [phase]


def test_mirror_before_missing_cancel_attr_starts():
    hook, sink = hook_with()
    before(hook, Ev(drop=("cancel_tool",)))
    assert sink.calls == [
        (OWNER, {"type": "progress", "seq": 1, "task_id": TASK, "tool": "commit_offer",
                 "phase": "start", "message": "Confirmando a melhor oferta...", "ts": NOW_TS})
    ]


@pytest.mark.parametrize(
    "exception,duration,phase",
    [
        (None, 0.75, "done"), (None, 0.0, "done"), (None, "elapsed", "done"),
        (None, None, "blocked"), (RuntimeError(LEAK), 0.75, "blocked"),
        (0, 0.75, "blocked"), ("boom", None, "blocked"),
    ],
)
def test_mirror_after_truth_table(exception, duration, phase):
    hook, sink = hook_with()
    event = Ev(exception=exception, duration=duration)
    after(hook, event)
    assert sink.calls[0][1]["phase"] == phase
    assert sink.calls[0][1]["seq"] == 1
    assert event.result_hits == 0


def test_mirror_after_missing_exception_attr_done_when_duration_set():
    hook, sink = hook_with()
    after(hook, Ev(drop=("exception",)))
    assert sink.calls[0][1]["phase"] == "done"


def test_mirror_after_missing_duration_attr_blocked_exact_frame():
    # Kills the duration default-drop mutant: a missing duration attribute
    # must still emit exactly one blocked frame (seq consumed), not be
    # swallowed into no frame at all.
    hook, sink = hook_with()
    event = Ev(drop=("duration",))
    after(hook, event)
    assert sink.calls == [
        (OWNER, {"type": "progress", "seq": 1, "task_id": TASK, "tool": "commit_offer",
                 "phase": "blocked", "message": "Não foi possível confirmar a melhor oferta.",
                 "ts": NOW_TS})
    ]
    assert event.result_hits == 0
    after(hook, Ev())
    assert sink.calls[1] == (
        OWNER, {"type": "progress", "seq": 2, "task_id": TASK, "tool": "commit_offer",
                "phase": "done", "message": "Melhor oferta confirmada.", "ts": NOW_TS}
    )


def test_mirror_blocked_result_dict_done_sentinel_absent():
    hook, sink = hook_with()
    event = Ev(exception=None, duration=3.0)
    after(hook, event)
    assert sink.calls[0][1]["message"] == "Melhor oferta confirmada."
    assert event.result_hits == 0
    blob = json.dumps(sink.calls[0][1], ensure_ascii=False)
    assert LEAK not in blob and "4242" not in blob and OWNER not in blob


def test_mirror_adapter_registration_classes_and_cache():
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    hook, _sink = hook_with()
    seen = callbacks(hook)
    assert set(seen) == {BeforeToolCallEvent, AfterToolCallEvent}
    assert seen[BeforeToolCallEvent].__self__ is hook
    assert type(create_progress_hook(Sink())) is type(hook)
    from buyer_api.progress import ProgressHook

    assert isinstance(hook, ProgressHook)
    with pytest.raises(AttributeError) as excinfo:
        getattr(progress_module, "no_such_export_xyz")
    assert str(excinfo.value) == "module 'buyer_api.progress' has no attribute 'no_such_export_xyz'"


@pytest.mark.parametrize(
    "kw",
    [
        {"task_id": None}, {"task_id": ""}, {"task_id": 7}, {"task_id": ["x"]},
        {"user_id": None}, {"user_id": ""}, {"user_id": 7},
        {"tool": None}, {"tool": ""}, {"tool": 7}, {"tool": {}},
    ],
)
def test_mirror_bad_ids_skip_no_seq(kw):
    hook, sink = hook_with()
    before(hook, Ev(**kw))
    after(hook, Ev(**kw))
    assert sink.calls == []
    before(hook, Ev())
    assert sink.calls[0][1]["seq"] == 1


def test_mirror_whitespace_id_is_nonempty_and_emits():
    sink = Sink()
    ProgressCore(sink, now_fn=lambda: NOW).before_tool_call(" ", " ", " ")
    assert len(sink.calls) == 1
    assert sink.calls[0][1]["tool"] == " " and sink.calls[0][1]["task_id"] == " "


def test_mirror_seq_reset_and_core_direct_phases():
    sink = Sink()
    core = ProgressCore(sink, now_fn=lambda: NOW)
    core.before_tool_call("commit_offer", TASK, OWNER)
    core.after_tool_call("commit_offer", TASK, OWNER, exception=None, duration=None)
    core.before_tool_call("commit_offer", TASK, OWNER, cancelled=1)
    assert [(c[1]["seq"], c[1]["phase"]) for c in sink.calls] == [
        (1, "start"), (2, "blocked"), (3, "blocked")
    ]
    ProgressCore(sink, now_fn=lambda: NOW).before_tool_call("commit_offer", TASK, OWNER)
    assert sink.calls[3][1]["seq"] == 1


def test_mirror_now_fn_failure_and_raising_sink_swallowed():
    state = {"fail": True}

    def flaky():
        if state["fail"]:
            raise RuntimeError(LEAK)
        return NOW

    sink = Sink()
    core = ProgressCore(sink, now_fn=flaky)
    core.before_tool_call("commit_offer", TASK, OWNER)
    assert sink.calls == []
    state["fail"] = False
    core.before_tool_call("commit_offer", TASK, OWNER)
    assert sink.calls[0][1]["seq"] == 1

    boom_sink = Sink(error=RuntimeError(LEAK))
    hook = create_progress_hook(boom_sink, now_fn=lambda: NOW)
    assert before(hook, Ev()) is None
    assert len(boom_sink.calls) == 1


def test_mirror_default_now_fn_format():
    sink = Sink()
    ProgressCore(sink).after_tool_call("commit_offer", TASK, OWNER, exception=None, duration=1)
    ts = sink.calls[0][1]["ts"]
    assert ts.endswith("+00:00") and datetime.fromisoformat(ts).tzinfo is not None


def test_mirror_exploding_tool_use_never_raises():
    hook, sink = hook_with()

    class Boom:
        invocation_state = {"task_id": TASK, "user_id": OWNER}
        cancel_tool = False

        @property
        def tool_use(self):
            raise RuntimeError(LEAK)

    assert before(hook, Boom()) is None
    assert sink.calls == []


# ---------------------------------------------------------------------------
# Delivery sink
# ---------------------------------------------------------------------------
FRAME = {
    "type": "progress", "seq": 4, "task_id": TASK, "tool": "get_checkout_context",
    "phase": "blocked", "message": "Não foi possível consultar seu CEP e perfil.",
    "ts": NOW_TS,
}
FRAME_BYTES = (
    b'{"type": "progress", "seq": 4, "task_id": "mirror-task-7", '
    b'"tool": "get_checkout_context", "phase": "blocked", '
    b'"message": "N\xc3\xa3o foi poss\xc3\xadvel consultar seu CEP e perfil.", '
    b'"ts": "2026-12-14T09:30:00+00:00"}'
)


class GoneAttr(Exception):
    def __init__(self, code=410):
        super().__init__(LEAK)
        self.status_code = code


class GoneErr(Exception):
    response = {"Error": {"Code": "GoneException"}}


class GoneMeta(Exception):
    def __init__(self, code=410):
        self.response = {"ResponseMetadata": {"HTTPStatusCode": code}}


class Table:
    def __init__(self, items=None, query_error=None, delete_error=None, response=None):
        self.items = items if items is not None else []
        self.query_error = query_error
        self.delete_error = delete_error
        self.response = response
        self.queries = []
        self.deletes = []

    def query(self, *, IndexName, KeyConditionExpression):
        self.queries.append((IndexName, KeyConditionExpression))
        if self.query_error is not None:
            raise self.query_error
        if self.response is not None:
            return self.response
        return {"Items": self.items}

    def delete_item(self, *, Key):
        self.deletes.append(Key)
        if self.delete_error is not None:
            raise self.delete_error
        return {}


class Mgmt:
    def __init__(self, errors=None):
        self.errors = errors or {}
        self.posts = []

    def post_to_connection(self, *, ConnectionId, Data):
        self.posts.append((ConnectionId, Data))
        if ConnectionId in self.errors:
            raise self.errors[ConnectionId]
        return {}


def emitter_for(table, mgmt, endpoint="m9.execute-api.sa-east-1.amazonaws.com/prod", region=None):
    return WsProgressEmitter(endpoint, "mirror-ws-table", table=table, management_client=mgmt, region_name=region)


def test_mirror_delivery_bytes_query_key_and_order():
    table = Table([{"connection_id": "conn-a"}, {"connection_id": "conn-b"}])
    mgmt = Mgmt()
    assert emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert FRAME_BYTES == json.dumps(FRAME, ensure_ascii=False).encode("utf-8")
    assert mgmt.posts == [("conn-a", FRAME_BYTES), ("conn-b", FRAME_BYTES)]
    assert table.deletes == []
    index_name, condition = table.queries[0]
    assert index_name == "user_id-index"
    key_obj, bound = condition._values
    assert key_obj.name == "user_id" and bound == OWNER
    emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME))
    assert len(table.queries) == 2 and len(mgmt.posts) == 4


def test_mirror_delivery_filters_bad_connection_rows():
    rows = [
        {"connection_id": "ok-1"}, {}, {"connection_id": ""}, {"connection_id": 0},
        {"connection_id": None}, 42, None, {"connection_id": "ok-2"},
    ]
    table, mgmt = Table(rows), Mgmt()
    emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME))
    assert [p[0] for p in mgmt.posts] == ["ok-1", "ok-2"]


@pytest.mark.parametrize("response", [{}, {"Items": None}, {"Items": []}, ["junk"], None, "junk"])
def test_mirror_delivery_no_usable_items_zero_posts_no_log(response, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table, mgmt = Table(response=response), Mgmt()
    assert emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert mgmt.posts == [] and table.deletes == [] and caplog.records == []


def install_boto3(monkeypatch, *, table_obj=None, client_obj=None, resource_error=None, client_error=None):
    calls = {"client": [], "resource": [], "tables": []}
    module = types.ModuleType("boto3")

    class Res:
        def Table(self, name):
            calls["tables"].append(name)
            return table_obj

    def resource(service, **kwargs):
        calls["resource"].append((service, kwargs))
        if resource_error is not None:
            raise resource_error
        return Res()

    def client(service, **kwargs):
        calls["client"].append((service, kwargs))
        if client_error is not None:
            raise client_error
        return client_obj

    module.resource = resource  # type: ignore[attr-defined]
    module.client = client  # type: ignore[attr-defined]
    conds = types.ModuleType("boto3.dynamodb.conditions")

    class FK:
        def __init__(self, name):
            self.name = name

        def eq(self, value):
            return ("eq", self.name, value)

    conds.Key = FK  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", module)
    monkeypatch.setitem(sys.modules, "boto3.dynamodb", types.ModuleType("boto3.dynamodb"))
    monkeypatch.setitem(sys.modules, "boto3.dynamodb.conditions", conds)
    return calls


def test_mirror_zero_connections_never_builds_management(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    calls = install_boto3(monkeypatch)
    table = Table([])
    em = WsProgressEmitter("m9.execute-api.r.amazonaws.com/prod", "t-m", table=table)
    assert em.emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert calls["client"] == [] and caplog.records == []
    assert table.queries[0][1] == ("eq", "user_id", OWNER)


@pytest.mark.parametrize("make", [lambda: GoneAttr(410), GoneErr, lambda: GoneMeta(410)])
def test_mirror_gone_shapes_delete_only_that_conn(make, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = Table([{"connection_id": "c1"}, {"connection_id": "c2"}, {"connection_id": "c3"}])
    mgmt = Mgmt({"c2": make()})
    assert emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert [p[0] for p in mgmt.posts] == ["c1", "c2", "c3"]
    assert table.deletes == [{"connection_id": "c2"}]
    assert caplog.records == []


def test_mirror_gone_combo_fallthrough_shapes():
    class Combo(Exception):
        status_code = 500
        response = {"Error": {"Code": "SomethingElse"}, "ResponseMetadata": {"HTTPStatusCode": 410}}

    class Combo2(Exception):
        response = {"Error": "junk", "ResponseMetadata": {"HTTPStatusCode": 410}}

    for exc in (Combo(), Combo2(), GoneAttr(410)):
        table = Table([{"connection_id": "cx"}])
        emitter_for(table, Mgmt({"cx": exc})).emit(user_id=OWNER, frame=dict(FRAME))
        assert table.deletes == [{"connection_id": "cx"}]


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError(LEAK), GoneAttr(409), GoneAttr("410"), GoneMeta(404),
        SimpleNamespace(response=None), SimpleNamespace(response="x"),
        SimpleNamespace(response=[410]),
        SimpleNamespace(response={"Error": {"Code": "goneexception"}}),
        SimpleNamespace(response={"Error": {"Code": 410}}),
        SimpleNamespace(response={"ResponseMetadata": {"HTTPStatusCode": "410"}}),
        SimpleNamespace(response={"ResponseMetadata": None}),
        object(),
    ],
)
def test_mirror_non_gone_swallowed_generic_continues(exc, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = Table([{"connection_id": "c1"}, {"connection_id": "c2"}])
    mgmt = Mgmt({"c1": exc})
    assert emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert [p[0] for p in mgmt.posts] == ["c1", "c2"]
    assert table.deletes == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert LEAK not in caplog.text and OWNER not in caplog.text and "c1" not in caplog.text


def test_mirror_delete_failure_after_gone_swallowed(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = Table([{"connection_id": "c1"}, {"connection_id": "c2"}], delete_error=RuntimeError(LEAK))
    mgmt = Mgmt({"c1": GoneErr()})
    emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME))
    assert [p[0] for p in mgmt.posts] == ["c1", "c2"]
    assert table.deletes == [{"connection_id": "c1"}]
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert LEAK not in caplog.text


def test_mirror_lookup_failure_one_generic_log(caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table, mgmt = Table(query_error=RuntimeError(LEAK)), Mgmt()
    assert emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert mgmt.posts == [] and table.deletes == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]


def test_mirror_lazy_table_build_failure(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    calls = install_boto3(monkeypatch, resource_error=RuntimeError(LEAK))
    em = WsProgressEmitter("m9.execute-api.r.amazonaws.com/prod", "t-m", region_name="sa-east-1")
    assert em.emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert calls["resource"] == [("dynamodb", {"region_name": "sa-east-1"})]
    assert calls["client"] == []
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]


def test_mirror_lazy_management_build_failure(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table = Table([{"connection_id": "c1"}, {"connection_id": "c2"}])
    calls = install_boto3(monkeypatch, client_error=RuntimeError(LEAK))
    em = WsProgressEmitter("m9.execute-api.r.amazonaws.com/prod", "t-m", table=table, region_name="eu-9")
    assert em.emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert calls["client"] == [
        ("apigatewaymanagementapi", {"endpoint_url": "https://m9.execute-api.r.amazonaws.com/prod", "region_name": "eu-9"})
    ]
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]
    assert len(table.queries) == 1


def test_mirror_lazy_cached_once_and_injected_bypass(monkeypatch):
    table, mgmt = Table([{"connection_id": "c1"}]), Mgmt()
    calls = install_boto3(monkeypatch, table_obj=table, client_obj=mgmt)
    em = WsProgressEmitter("m9.execute-api.r.amazonaws.com/prod", "t-lazy", region_name="r-1")
    em.emit(user_id=OWNER, frame=dict(FRAME))
    em.emit(user_id=OWNER, frame=dict(FRAME))
    assert calls["resource"] == [("dynamodb", {"region_name": "r-1"})]
    assert calls["tables"] == ["t-lazy"]
    assert len(calls["client"]) == 1 and len(mgmt.posts) == 2
    calls2 = install_boto3(
        monkeypatch, resource_error=AssertionError("no"), client_error=AssertionError("no")
    )
    emitter_for(table, mgmt).emit(user_id=OWNER, frame=dict(FRAME))
    assert calls2["resource"] == [] and calls2["client"] == []


def test_mirror_unserializable_frame_swallowed_after_build(monkeypatch, caplog):
    caplog.at_level(logging.WARNING, logger="buyer_api.progress")
    table, mgmt = Table([{"connection_id": "c1"}]), Mgmt()
    calls = install_boto3(monkeypatch, client_obj=mgmt)
    em = WsProgressEmitter("m9.execute-api.r.amazonaws.com/prod", "t-m", table=table)
    bad = dict(FRAME)
    bad["message"] = {"a", "set"}
    assert em.emit(user_id=OWNER, frame=bad) is None
    assert mgmt.posts == []
    assert len(calls["client"]) == 1
    assert [r.getMessage() for r in caplog.records] == ["ws progress delivery failed"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("m9.execute-api.r.amazonaws.com/prod", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("https://m9.execute-api.r.amazonaws.com/prod", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("http://m9.execute-api.r.amazonaws.com/prod", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("HTTPS://m9.execute-api.r.amazonaws.com/prod/", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("hTtPs://m9.execute-api.r.amazonaws.com/prod//", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("\t http://m9.execute-api.r.amazonaws.com/prod \n", "https://m9.execute-api.r.amazonaws.com/prod"),
        ("m9.execute-api.r.amazonaws.com/prodX", "https://m9.execute-api.r.amazonaws.com/prodX"),
        ("m9.execute-api.r.amazonaws.com/prodXX", "https://m9.execute-api.r.amazonaws.com/prodXX"),
        ("m9.execute-api.r.amazonaws.com/prodX/", "https://m9.execute-api.r.amazonaws.com/prodX"),
        ("", "https://"),
        (None, "https://"),
        (123, "https://"),
    ],
)
def test_mirror_endpoint_normalization(raw, expected, monkeypatch):
    table, mgmt = Table([{"connection_id": "c1"}]), Mgmt()
    calls = install_boto3(monkeypatch, client_obj=mgmt)
    em = WsProgressEmitter(raw, "t-m", table=table)
    assert em.endpoint_url == expected
    assert em.endpoint == raw
    em.emit(user_id=OWNER, frame=dict(FRAME))
    assert calls["client"][0][1]["endpoint_url"] == expected
    assert calls["client"][0][1]["region_name"] is None


@pytest.mark.parametrize(
    "environ",
    [
        {}, {"WS_API_ENDPOINT": "e/prod"}, {"DYNAMODB_WS_CONNECTIONS_TABLE": "t"},
        {"WS_API_ENDPOINT": "", "DYNAMODB_WS_CONNECTIONS_TABLE": "t"},
        {"WS_API_ENDPOINT": "e/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": " \t "},
        {"WS_API_ENDPOINT": None, "DYNAMODB_WS_CONNECTIONS_TABLE": "t"},
        {"WS_API_ENDPOINT": "e/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": 9},
        {"WS_API_ENDPOINT": b"e/prod", "DYNAMODB_WS_CONNECTIONS_TABLE": "t"},
    ],
)
def test_mirror_resolver_disabled_cases(monkeypatch, environ):
    calls = install_boto3(monkeypatch)
    em = resolve_progress_emitter(environ)
    assert isinstance(em, DisabledProgressEmitter)
    assert em.emit(user_id=OWNER, frame=dict(FRAME)) is None
    assert calls["client"] == [] and calls["resource"] == []


def test_mirror_resolver_odd_environ_and_both_set(monkeypatch):
    assert isinstance(resolve_progress_emitter(object()), DisabledProgressEmitter)
    assert isinstance(resolve_progress_emitter(SimpleNamespace()), DisabledProgressEmitter)

    class BadEnv(dict):
        def get(self, key, default=None):
            raise TypeError(LEAK)

    assert isinstance(resolve_progress_emitter(BadEnv()), DisabledProgressEmitter)
    em = resolve_progress_emitter(
        {"WS_API_ENDPOINT": " https://e2.execute-api.r.amazonaws.com/prod/ ",
         "DYNAMODB_WS_CONNECTIONS_TABLE": "\tt2\n"}
    )
    assert isinstance(em, WsProgressEmitter)
    assert em.table_name == "t2"
    assert em.endpoint_url == "https://e2.execute-api.r.amazonaws.com/prod"
    assert em.endpoint == "https://e2.execute-api.r.amazonaws.com/prod/"


def test_mirror_resolver_none_uses_os_environ(monkeypatch):
    monkeypatch.setenv("WS_API_ENDPOINT", "os1.execute-api.r.amazonaws.com/prod")
    monkeypatch.setenv("DYNAMODB_WS_CONNECTIONS_TABLE", "os-table")
    em = resolve_progress_emitter()
    assert isinstance(em, WsProgressEmitter) and em.table_name == "os-table"
    monkeypatch.delenv("DYNAMODB_WS_CONNECTIONS_TABLE")
    assert isinstance(resolve_progress_emitter(), DisabledProgressEmitter)


# ---------------------------------------------------------------------------
# Wiring: agent / runner / worker
# ---------------------------------------------------------------------------
def test_mirror_build_agent_hook_order_and_factory_gate(monkeypatch):
    import strands

    from buyer_api.hooks import BudgetGuard as GuardCls
    from buyer_api.progress import ProgressHook

    built = []

    class FakeAgent:
        def __init__(self, **kwargs):
            built.append(kwargs)

    monkeypatch.setattr(strands, "Agent", FakeAgent)
    sentinel_hook = object()
    factory_calls = []

    def fake_factory(emitter):
        factory_calls.append(emitter)
        return sentinel_hook

    monkeypatch.setattr(agent_module, "create_progress_hook", fake_factory)
    sink = Sink()
    agent_module.build_agent(object(), model=object(), profile="public_only", progress=sink)
    hooks = built[0]["hooks"]
    assert len(hooks) == 2 and hooks[1] is sentinel_hook
    assert isinstance(hooks[0], GuardCls)
    assert factory_calls == [sink]

    built.clear()
    factory_calls.clear()

    def exploding_factory(emitter):
        raise AssertionError("factory must not run when progress unset")

    monkeypatch.setattr(agent_module, "create_progress_hook", exploding_factory)
    agent_module.build_agent(object(), model=object(), profile="public_only")
    assert len(built[0]["hooks"]) == 1
    assert isinstance(built[0]["hooks"][0], GuardCls)
    assert factory_calls == []

    # Real factory: adapter exposes the sink on both attrs.
    monkeypatch.undo()
    monkeypatch.setattr(strands, "Agent", FakeAgent)
    built.clear()
    agent_module.build_agent(object(), model=object(), profile="public_only", progress=sink)
    real = built[0]["hooks"][1]
    assert isinstance(real, ProgressHook)
    assert real.emitter is sink and real.core.emitter is sink


def _factory_agent():
    def agent(*args, **kwargs):
        return "mirror-result"

    return agent


def test_mirror_runner_progress_kwarg_only_when_set():
    from buyer_api.turn_runner import StrandsTurnRunner
    from shared_python.in_memory_ledger import InMemoryLedger
    from buyer_api.stores import AccountSettings

    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return _factory_agent()

    runner = StrandsTurnRunner(agent_factory=factory)
    base = {
        "message": "m", "task_id": TASK, "session_id": "s-m", "user_id": OWNER,
        "invocation_state": {"user_id": OWNER, "task_id": TASK},
        "ledger": InMemoryLedger(), "agent_state": {},
        "settings_snapshot": AccountSettings(
            postal_code=None, shipping_method="standard",
            customer_profile={}, per_turn_spending_usdc=0.05,
        ),
    }
    sink = Sink()
    runner.run(TurnRequest(**base, progress_emitter=sink))
    assert calls[-1]["progress"] is sink
    assert set(calls[-1]) == {"ledger", "profile", "state", "paid_tools", "progress"}

    runner.run(TurnRequest(**base))
    assert "progress" not in calls[-1]
    assert set(calls[-1]) == {"ledger", "profile", "state", "paid_tools"}
    assert TurnRequest(**base).progress_emitter is None

    runner.run(TurnRequest(**base, progress_emitter=None))
    assert "progress" not in calls[-1]

    duck = SimpleNamespace(
        message="m", invocation_state={}, ledger=object(), agent_state={}
    )
    runner.run(duck)
    assert "progress" not in calls[-1]


class Runner:
    def __init__(self):
        self.requests = []

    def run(self, request):
        self.requests.append(request)
        return TurnOutcome(status="completed", text="mirror-ok")


def mirror_worker(sink_marker):
    from buyer_api.stores import InMemorySessionStore
    from buyer_api.tasks import InMemoryTaskStore
    from buyer_api.traces import InMemoryTraceStore
    from shared_python.in_memory_ledger import InMemoryLedger

    ledger = InMemoryLedger()
    ledger.set_cap(TASK, 0.08)
    sessions = InMemorySessionStore()
    session = sessions.create(OWNER)
    tasks = InMemoryTaskStore()
    tasks.create({
        "task_id": TASK, "user_id": OWNER, "session_id": session.session_id,
        "created_at": NOW_TS, "updated_at": NOW_TS, "cap_usdc": 0.08,
        "message": "mirror worker please",
        "invocation_state": {"user_id": OWNER, "task_id": TASK},
        "settings_snapshot": {
            "postal_code": "22222-222", "shipping_method": "standard",
            "customer_profile": {}, "per_turn_spending_usdc": 0.08,
        },
        "agent_state": {"product_id": None, "locked_store": None, "coupon_code": None},
        "session_version": session.version,
    })
    runner = Runner()
    worker = ChatTaskWorker(
        task_store=tasks, session_store=sessions, ledger=ledger,
        trace_store=InMemoryTraceStore(), turn_runner=runner,
        finalize_turn=lambda *a, **k: 0.0,
        now_fn=lambda: NOW, monotonic_fn=lambda: 3.0,
        progress_emitter=sink_marker,
    )
    return worker, runner


def test_mirror_worker_ctor_default_and_identity():
    plain = ChatTaskWorker(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
        SimpleNamespace(), SimpleNamespace(),
    )
    assert plain.progress_emitter is None
    sink = Sink()
    worker, _runner = mirror_worker(sink)
    assert worker.progress_emitter is sink


def test_mirror_worker_request_carries_sink_and_unset_none():
    sink = Sink()
    worker, runner = mirror_worker(sink)
    result = worker.handle({"Records": [{"body": json.dumps({"task_id": TASK})}]}, None)
    assert result["results"] == [{"task_id": TASK, "status": "completed"}]
    request = runner.requests[0]
    assert request.progress_emitter is sink
    # TASK invocation_state drives the hook to the internal user_id.
    hook, _ = hook_with()
    hook.core.emitter = sink
    before(hook, Ev(task_id=request.invocation_state["task_id"], user_id=request.invocation_state["user_id"]))
    assert sink.calls[-1][0] == OWNER
    assert sink.calls[-1][1]["task_id"] == TASK

    worker2, runner2 = mirror_worker(None)
    result2 = worker2.handle({"Records": [{"body": json.dumps({"task_id": TASK})}]}, None)
    assert result2["results"] == [{"task_id": TASK, "status": "completed"}]
    assert runner2.requests[0].progress_emitter is None


def test_mirror_build_default_worker_threads_environ(monkeypatch):
    calls = install_boto3(monkeypatch)
    seen = []
    sentinel_sink = object()

    def fake_resolve(environ):
        seen.append(environ)
        return sentinel_sink

    monkeypatch.setattr(progress_module, "resolve_progress_emitter", fake_resolve)
    environ = {"SELLER_ADDRESS": "0xmirror"}
    built = _build_default_worker(environ=environ)
    assert seen == [environ]
    assert built.progress_emitter is sentinel_sink
    assert calls["client"] == [] and calls["resource"] == []

    monkeypatch.undo()
    monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
    worker = _build_default_worker(environ={"SELLER_ADDRESS": "0xmirror"})
    assert isinstance(worker.progress_emitter, DisabledProgressEmitter)
    worker2 = _build_default_worker(environ={
        "SELLER_ADDRESS": "0xmirror",
        "WS_API_ENDPOINT": "w7.execute-api.r.amazonaws.com/prod",
        "DYNAMODB_WS_CONNECTIONS_TABLE": "wt7",
    })
    assert isinstance(worker2.progress_emitter, WsProgressEmitter)
    assert worker2.progress_emitter.table_name == "wt7"
    assert worker2.progress_emitter.endpoint_url == "https://w7.execute-api.r.amazonaws.com/prod"


def test_mirror_build_default_worker_environ_dict_beats_os_env(monkeypatch):
    monkeypatch.setenv("WS_API_ENDPOINT", "os9.execute-api.r.amazonaws.com/prod")
    monkeypatch.setenv("DYNAMODB_WS_CONNECTIONS_TABLE", "os9-table")
    built = _build_default_worker(environ={"SELLER_ADDRESS": "0xmirror"})
    assert isinstance(built.progress_emitter, DisabledProgressEmitter)


def test_mirror_import_light_subprocess():
    repo_root = Path(__file__).resolve().parents[1]
    code = (
        "import sys, buyer_api.progress, buyer_api.worker, buyer_api.agent,"
        " buyer_api.turn_runner, buyer_api.main;"
        "assert 'strands' not in sys.modules, 'strands leaked';"
        "assert 'boto3' not in sys.modules, 'boto3 leaked'"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=str(repo_root),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
