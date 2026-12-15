"""Turn-runner seam for the buyer chat front door (Plan 24 §2.3/§2.4).

``TurnRunner`` is the injected gate seam: production composition supplies
``StrandsTurnRunner`` (below), while tests inject a scripted or
test-double runner; the runner itself is tested both through fake
``agent_factory`` doubles and, since Plan 77 section 13, through a real
``Agent`` driven by a scripted fake model. The backend (``main``) owns
cap/identity — it sets the ledger cap and builds the invocation state
before the runner runs — and the runner owns tool choice. Finalization
releases every reservation the runner reports in ``unsettled``; reporting
(not silent internal release) is what makes the release observable and
testable.

Importing this module never imports ``strands``: ``build_agent`` is
imported from ``.agent`` at module level, and ``.agent`` imports
``strands`` lazily inside the function only.
"""

import copy
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from shared_python.schemas import OrderCommit

from .agent import build_agent
from .stores import AGENT_STATE_SYNC_KEYS, AccountSettings
from .tools import PaidTools


@dataclass(frozen=True)
class UnsettledReservation:
    """A reservation the runner reports as not yet settled at turn end."""

    tool: str
    tool_use_id: str


@dataclass
class TurnRequest:
    """Everything one turn needs, assembled by the backend before running.

    ``agent_state`` is the session record's own dict object (mutations
    persist); ``settings_snapshot`` is the fresh per-turn copy of the
    caller's settings; ``invocation_state`` never carries the cap.
    ``history`` holds stored-shape prior-turn entries only; the current
    message is the invocation itself and is never included in it.
    """

    message: str
    task_id: str
    session_id: str
    user_id: str
    invocation_state: dict
    ledger: Any
    agent_state: MutableMapping
    settings_snapshot: AccountSettings
    progress_emitter: Any = None
    tool_trajectory: Any = None
    history: list[dict] = field(default_factory=list)


@dataclass
class TurnOutcome:
    """Runner result mapped by the backend into the ``/chat`` response."""

    status: Literal["completed", "clarification", "cancelled"] = "completed"
    text: str | None = None
    clarification: str | None = None
    commits: list[OrderCommit] = field(default_factory=list)
    blocked: list[dict] = field(default_factory=list)
    unsettled: list[UnsettledReservation] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    comparison: dict | None = None


class TurnRunner(Protocol):
    """Runs one turn and reports its outcome (incl. unsettled reservations)."""

    def run(self, request: TurnRequest) -> TurnOutcome: ...


def _result_text(result: Any) -> str:
    # benchmarks/run.py reads the live agent output as ``str(response)``
    # (line 110, after calling ``agent(input, invocation_state=...)`` at
    # line 90) — mirrored exactly, no other shape is guessed at.
    return str(result)


def _tool_calls_snapshot(collector: Any) -> list[dict]:
    """Deep-copied collector entries; ``[]`` when absent or faulty."""
    if collector is None:
        return []
    try:
        snapshot = collector.entries()
        if snapshot is None:
            return []
        return copy.deepcopy(list(snapshot))
    except Exception:  # noqa: BLE001  (snapshot never fails the turn)
        return []


def _committed_store(commits: list) -> str | None:
    if not commits:
        return None
    store = getattr(commits[0], "store", None)
    return store if isinstance(store, str) and store else None


def _comparison_snapshot(collector: Any, committed_store: str | None) -> dict | None:
    """Collector comparison; ``None`` when absent, faulty, or non-dict."""
    if collector is None:
        return None
    fn = getattr(collector, "comparison", None)
    if not callable(fn):
        return None
    try:
        result = fn(committed_store)
    except Exception:  # noqa: BLE001  (comparison never fails the turn)
        return None
    return result if isinstance(result, dict) else None


def _warm_sellers(tools: Any) -> None:
    """Best-effort seller pre-warm, once per distinct ``PaidTools`` owner.

    Bound paid tools carry their owner as ``__self__``; warming through
    that owner's executor reuses the same transport instance the paid
    calls will use. Any failure (missing/non-callable/ raising
    ``warm_seller``) is swallowed: pre-warm never fails the turn.
    """
    seen: set[int] = set()
    for tool in tools or []:
        owner = getattr(tool, "__self__", None)
        if not isinstance(owner, PaidTools) or id(owner) in seen:
            continue
        seen.add(id(owner))
        warm = getattr(owner.executor, "warm_seller", None)
        if not callable(warm):
            continue
        try:
            warm()
        except Exception:  # noqa: BLE001, S110  (pre-warm never fails the turn)
            pass


def _commits_from_agent_state(agent_state: MutableMapping) -> list[OrderCommit]:
    """Read back the commit ``commit_order`` wrote, mirroring the driver.

    One ``OrderCommit`` when both ``locked_store`` and ``product_id``
    are set (``coupon_code`` may be ``None`` — it is optional on the
    schema); otherwise no commit.
    """
    locked_store = agent_state.get("locked_store")
    product_id = agent_state.get("product_id")
    if locked_store is not None and product_id is not None:
        return [
            OrderCommit(
                store=locked_store,
                product_id=product_id,
                coupon_code=agent_state.get("coupon_code"),
            )
        ]
    return []


_MISSING = object()
_NO_SNAPSHOT = object()


def _state_snapshot(getter: Any) -> Any:
    """Public no-arg snapshot for a real AgentState; fallback marker else."""
    try:
        snapshot = getter()
    except Exception:  # noqa: BLE001  (sync-back never fails the turn)
        return _NO_SNAPSHOT
    return snapshot if isinstance(snapshot, dict) else _NO_SNAPSHOT


def _apply_snapshot(target: MutableMapping, snapshot: dict) -> None:
    for key in AGENT_STATE_SYNC_KEYS:
        if key in snapshot:
            target[key] = snapshot[key]
        else:
            target.pop(key, None)


def _apply_per_key(target: MutableMapping, getter: Any) -> None:
    for key in AGENT_STATE_SYNC_KEYS:
        try:
            value = getter(key, _MISSING)
        except Exception:  # noqa: BLE001  (sync-back never fails the turn)
            return
        if value is _MISSING:
            target.pop(key, None)
        else:
            target[key] = value


def _sync_agent_state_back(agent_state: MutableMapping, agent: Any) -> None:
    """Copy schema keys from the agent's internal state back, in place.

    Strands deep-copies the dict handed to ``Agent(state=...)``, so tool
    writes land in the agent's own state copy; without this step the
    request dict stays pristine (Plan 77 section 13). Real AgentState
    exposes presence only through the public no-arg ``get`` snapshot
    (per-key ``get`` conflates missing with present-None and rejects a
    sentinel); dict-like fakes fall back to a sentinel per-key read.
    Agents with no state or no callable ``get`` (fake factories) are a
    silent no-op. Non-schema keys are untouched on both sides.
    """
    state = getattr(agent, "state", None)
    if state is None:
        return
    getter = getattr(state, "get", None)
    if not callable(getter):
        return
    snapshot = _state_snapshot(getter)
    if snapshot is _NO_SNAPSHOT:
        _apply_per_key(agent_state, getter)
    else:
        _apply_snapshot(agent_state, snapshot)


class StrandsTurnRunner:
    """Production strands runner.

    Offline, gates exercise this runner through fake ``agent_factory``
    doubles (construction conformance) and, since Plan 77 section 13,
    through a real ``Agent`` from the default ``build_agent`` driven by
    a scripted fake model (``test_state_syncback.py``). Live strands
    invocation-state injection with a real LLM is still unverified
    offline
    (Plan 23 risk 5; Plan 24 §7 risk 1) — ``run`` mirrors the
    ``benchmarks/run.py`` call shape, but equivalence of live LLM
    behavior is not claimed. Composition is injected by the composition
    root: this runner constructs no KMS signer, HTTP client, or
    transport, and ``tools_factory`` (when supplied) is owned by that
    root (executor/signer/transport live there). ``unsettled`` is
    always empty: the production strands hook settles per completed
    call, so the residual window is a turn ending mid-call (Plan 24
    §7 risk 2) — documented here, not tracked, because the hook cannot
    report what it never saw complete.

    ``build_agent`` contract: it already owns the free trio
    (``get_checkout_context``/``commit_order``/``clear_product_lock``)
    and appends ``paid_tools``; ``tools_factory`` therefore supplies
    PAID tools only, and no factory means ``paid_tools=[]``. The
    ``profile`` constructor argument is ``build_agent``'s tool-profile
    name (default ``"all"``) — never the customer's profile dict, which
    travels inside ``invocation_state`` at call time. ``model=None``
    (default) omits the kwarg entirely so ``build_agent``'s own default
    model applies; a non-None model passes through.
    """

    def __init__(
        self,
        *,
        model: Any = None,
        profile: str = "all",
        tools_factory: Callable[[TurnRequest], list] | None = None,
        agent_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._model = model
        self._profile = profile
        self._tools_factory = tools_factory
        self._agent_factory = (
            agent_factory if agent_factory is not None else build_agent
        )

    def run(self, request: TurnRequest) -> TurnOutcome:
        tools = self._tools_factory(request) if self._tools_factory is not None else []
        # Warm via PaidTools inventory presence on the same
        # executor/transport instance. Prod profile is always "all", so
        # inventory gating (not profile resolution) decides; duplicating
        # profile resolution here was rejected. Cost is bounded by the
        # transport's 2s warm timeout; warmup failure never fails the turn.
        _warm_sellers(tools)
        kwargs: dict[str, Any] = {
            "ledger": request.ledger,
            "profile": self._profile,
            "state": request.agent_state,
            "paid_tools": tools,
        }
        if self._model is not None:
            kwargs["model"] = self._model
        progress = getattr(request, "progress_emitter", None)
        if progress is not None:
            kwargs["progress"] = progress
        tool_trajectory = getattr(request, "tool_trajectory", None)
        if tool_trajectory is not None:
            kwargs["tool_trajectory"] = tool_trajectory
        history = getattr(request, "history", None)
        if history:
            kwargs["history"] = history
        disabled_tools = getattr(
            getattr(request, "settings_snapshot", None), "disabled_tools", None
        )
        if disabled_tools:
            kwargs["disabled_tools"] = list(disabled_tools)
        agent = self._agent_factory(**kwargs)
        # benchmarks/run.py:90 — agent(message, invocation_state=...).
        result = agent(request.message, invocation_state=request.invocation_state)
        # Sync back before building the outcome: tool writes landed in
        # the agent's deep-copied state, so reads below must see them.
        _sync_agent_state_back(request.agent_state, agent)
        # status/clarification/blocked/unsettled rely on the TurnOutcome
        # dataclass defaults ("completed"/None/fresh lists) — explicit
        # kwargs equal to the defaults were equivalent mutants.
        # ``tool_calls``/``comparison`` are exceptions: computed snapshots
        # passed explicitly even when empty/None, so removing them loses
        # recorded entries / the totals verification.
        commits = _commits_from_agent_state(request.agent_state)
        return TurnOutcome(
            text=_result_text(result),
            commits=commits,
            tool_calls=_tool_calls_snapshot(tool_trajectory),
            comparison=_comparison_snapshot(
                tool_trajectory, _committed_store(commits)
            ),
        )
