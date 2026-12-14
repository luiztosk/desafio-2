"""Worker WS progress emitter (Plan 67 S5b, §14).

Strands-free core plus a lazy strands adapter, mirroring ``hooks.py``
(``BudgetGuardCore`` / ``create_budget_guard``): importing this module
imports no ``strands`` and constructs nothing (no boto3 at top level).

Frames carry exactly ``{type, seq, task_id, tool, phase, message, ts}``
— never user/chat text, tool results, tokens, emails, amounts, or any
``user_id`` value. ``user_id`` travels only as the sink's separate
internal argument for the GSI lookup. The production sink
(``WsProgressEmitter``) lazily builds its DynamoDB table and API
Gateway management client on first need inside ``emit``; when either
required env var is unset the resolver returns the no-op
``DisabledProgressEmitter`` so the turn proceeds exactly as before.
"""

import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("buyer_api.progress")

_PROGRESS_DUMPS_KWARGS = {"ensure_ascii": False}
_PROGRESS_ENCODING = "utf-8"

PROGRESS_COPY: dict[str, dict[str, str]] = {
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

GENERIC_PROGRESS_COPY: dict[str, str] = {
    "start": "Processando...",
    "done": "Etapa concluída.",
    "blocked": "Não foi possível concluir esta etapa.",
}


def _clean_env_value(value: Any) -> str | None:
    """Stripped string value, or ``None`` when missing/non-string/blank."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _env_value(environ: Any, key: str) -> str | None:
    """Cleaned ``environ[key]``; odd mappings count as unset."""
    try:
        value = environ.get(key)
    except (AttributeError, TypeError):
        return None
    return _clean_env_value(value)


def _management_endpoint(raw: Any) -> str:
    """Frozen normalization: strip scheme/padding/slashes, force https."""
    rest = _clean_env_value(raw) or ""
    lowered = rest.lower()
    if lowered.startswith("https://"):
        rest = rest[len("https://"):]
    elif lowered.startswith("http://"):
        rest = rest[len("http://"):]
    return "https://" + rest.rstrip("/")


def _is_gone(exc: BaseException) -> bool:
    """True for any §14.5 410 shape; never raises on odd shapes."""
    if getattr(exc, "status_code", None) == 410:
        return True
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error")
    if isinstance(error, dict) and error.get("Code") == "GoneException":
        return True
    metadata = response.get("ResponseMetadata")
    return isinstance(metadata, dict) and metadata.get("HTTPStatusCode") == 410


class DisabledProgressEmitter:
    """No-op sink used when the WS env is not fully configured."""

    def emit(self, *, user_id: str, frame: dict) -> None:
        return None


class WsProgressEmitter:
    """Production sink: one GSI query per frame, fan-out posts.

    Injected ``table``/``management_client`` fakes bypass boto3
    entirely; otherwise both are built lazily on first need inside
    ``emit`` and cached (the management client only once at least one
    connection exists). ``emit`` never raises: every fault is swallowed
    behind one generic log line per fault occurrence.
    """

    def __init__(
        self,
        endpoint: str,
        table_name: str,
        *,
        table: Any = None,
        management_client: Any = None,
        region_name: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.table_name = table_name
        self.endpoint_url = _management_endpoint(endpoint)
        self._table = table
        self._management_client = management_client
        self._region_name = region_name

    def _ensure_table(self) -> Any:
        if self._table is None:
            import boto3  # lazy: first real emit only (enqueue precedent)

            self._table = boto3.resource(
                "dynamodb", region_name=self._region_name
            ).Table(self.table_name)
        return self._table

    def _ensure_management_client(self) -> Any:
        if self._management_client is None:
            import boto3  # lazy: first post only (enqueue precedent)

            self._management_client = boto3.client(
                "apigatewaymanagementapi",
                endpoint_url=self.endpoint_url,
                region_name=self._region_name,
            )
        return self._management_client

    def _lookup_connection_ids(self, table: Any, user_id: str) -> list[str]:
        from boto3.dynamodb.conditions import Key  # lazy: at emit time

        response = table.query(
            IndexName="user_id-index",
            KeyConditionExpression=Key("user_id").eq(user_id),
        )
        items = response.get("Items") if isinstance(response, dict) else None
        connection_ids: list[str] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            connection_id = item.get("connection_id")
            if isinstance(connection_id, str) and connection_id:
                connection_ids.append(connection_id)
        return connection_ids

    def emit(self, *, user_id: str, frame: dict) -> None:
        try:
            table = self._ensure_table()
            connection_ids = self._lookup_connection_ids(table, user_id)
        except Exception:  # noqa: BLE001  (build/lookup fault: swallow)
            logger.warning("ws progress delivery failed")
            return
        if not connection_ids:
            return
        try:
            management = self._ensure_management_client()
            data = json.dumps(frame, **_PROGRESS_DUMPS_KWARGS).encode(
                _PROGRESS_ENCODING
            )
        except Exception:  # noqa: BLE001  (build/serialize fault: swallow)
            logger.warning("ws progress delivery failed")
            return
        for connection_id in connection_ids:
            try:
                management.post_to_connection(ConnectionId=connection_id, Data=data)
            except Exception as exc:  # noqa: BLE001  (per-connection fault)
                if _is_gone(exc):
                    self._delete_gone(table, connection_id)
                else:
                    logger.warning("ws progress delivery failed")

    @staticmethod
    def _delete_gone(table: Any, connection_id: str) -> None:
        try:
            table.delete_item(Key={"connection_id": connection_id})
        except Exception:  # noqa: BLE001  (delete fault: swallow)
            logger.warning("ws progress delivery failed")


def resolve_progress_emitter(environ: Any = None) -> Any:
    """Production sink when both WS env vars are set, else the no-op."""
    env = os.environ if environ is None else environ
    endpoint = _env_value(env, "WS_API_ENDPOINT")
    table_name = _env_value(env, "DYNAMODB_WS_CONNECTIONS_TABLE")
    if endpoint is None or table_name is None:
        return DisabledProgressEmitter()
    return WsProgressEmitter(endpoint, table_name)


def _valid(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


class ProgressCore:
    """Strands-free frame builder owning the per-turn ``seq`` counter."""

    def __init__(self, emitter: Any, *, now_fn: Any = None) -> None:
        self.emitter = emitter
        self._now_fn = now_fn if now_fn is not None else (lambda: datetime.now(UTC))
        self._seq = 0

    def before_tool_call(
        self, tool_name: Any, task_id: Any, user_id: Any, *, cancelled: Any = False
    ) -> None:
        phase = "blocked" if cancelled else "start"
        self._emit(phase, tool_name, task_id, user_id)

    def after_tool_call(
        self, tool_name: Any, task_id: Any, user_id: Any, *, exception: Any, duration: Any
    ) -> None:
        phase = "done" if exception is None and duration is not None else "blocked"
        self._emit(phase, tool_name, task_id, user_id)

    def _emit(self, phase: str, tool_name: Any, task_id: Any, user_id: Any) -> None:
        if not (_valid(tool_name) and _valid(task_id) and _valid(user_id)):
            return
        try:
            ts = self._now_fn().isoformat()
            self._seq += 1
            frame = {
                "type": "progress",
                "seq": self._seq,
                "task_id": task_id,
                "tool": tool_name,
                "phase": phase,
                "message": PROGRESS_COPY.get(tool_name, GENERIC_PROGRESS_COPY)[phase],
                "ts": ts,
            }
            self.emitter.emit(user_id=user_id, frame=frame)
        except Exception:  # noqa: BLE001  (callbacks never raise into tools)
            return


def _tool_name_from(tool_use: Any) -> Any:
    if not isinstance(tool_use, dict):
        return None
    return tool_use.get("name")


def _state_value(invocation_state: Any, key: str) -> Any:
    if not isinstance(invocation_state, dict):
        return None
    return invocation_state.get(key)


# ---------------------------------------------------------------------------
# Strands adapter (lazy): importing this module never imports strands.
# ---------------------------------------------------------------------------
_progress_hook_class: type | None = None


def _make_progress_hook_class() -> type:
    global _progress_hook_class
    if _progress_hook_class is not None:
        return _progress_hook_class
    from strands.hooks import HookProvider, HookRegistry  # lazy (hooks precedent)
    from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent

    class ProgressHook(HookProvider):
        """Thin strands adapter over ``ProgressCore`` (no copy logic here)."""

        def __init__(self, emitter: Any, *, now_fn: Any = None) -> None:
            self.emitter = emitter
            self.core = ProgressCore(emitter, now_fn=now_fn)

        def register_hooks(self, registry: HookRegistry) -> None:
            registry.add_callback(BeforeToolCallEvent, self.on_before_tool_call)
            registry.add_callback(AfterToolCallEvent, self.on_after_tool_call)

        def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
            try:
                tool_name = _tool_name_from(event.tool_use)
                task_id = _state_value(event.invocation_state, "task_id")
                user_id = _state_value(event.invocation_state, "user_id")
                try:
                    cancelled = event.cancel_tool
                except AttributeError:
                    self.core.before_tool_call(tool_name, task_id, user_id)
                else:
                    self.core.before_tool_call(
                        tool_name, task_id, user_id, cancelled=cancelled
                    )
            except Exception:  # noqa: BLE001  (never crash the tool call)
                return

        def on_after_tool_call(self, event: AfterToolCallEvent) -> None:
            try:
                self.core.after_tool_call(
                    _tool_name_from(event.tool_use),
                    _state_value(event.invocation_state, "task_id"),
                    _state_value(event.invocation_state, "user_id"),
                    exception=getattr(event, "exception", None),
                    duration=getattr(event, "duration", None),
                )
            except Exception:  # noqa: BLE001  (never read result; never raise)
                return

    _progress_hook_class = ProgressHook
    return ProgressHook


def create_progress_hook(emitter: Any, *, now_fn: Any = None) -> Any:
    """Build the strands progress adapter (imports strands lazily)."""
    return _make_progress_hook_class()(emitter, now_fn=now_fn)


def __getattr__(name: str) -> Any:
    # PEP 562 lazy export: `from buyer_api.progress import ProgressHook`
    # imports strands only when the adapter is actually accessed.
    if name == "ProgressHook":
        return _make_progress_hook_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
