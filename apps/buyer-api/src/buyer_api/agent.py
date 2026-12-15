"""Agent factory for the buyer agent.

Builds a Strands Agent with:
  - commit_order, get_checkout_context, clear_product_lock tools
  - BudgetGuard hook (spend cap enforcement)
  - agent.state initialized with product_id/locked_store/coupon_code

``strands`` is imported lazily inside ``build_agent`` (Plan 23 D7) so
importing this module — and therefore the signer/tools/hooks-core test
surface — never requires the LLM framework.
"""

from typing import Any

from shared_python.profiles import PROFILES
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.schemas import InvocationState

from .hooks import FREE_TOOL_IDS, create_budget_guard
from .progress import create_progress_hook
from .tool_trajectory import create_tool_trajectory_hook
from .tools import PaidTools, free_model_tools

_PT_BULLET = "- Always answer the user in Portuguese, never in English."

# History-feed window for prior turns. No prior entry cap existed (only
# the 350K-char save guard in stores.py); this caps the last 50 STORED
# entries pre-flatten, so invalid entries burn window slots -- roughly
# 25 turns of user/assistant pairs.
_HISTORY_FEED_LIMIT = 50


def _messages_from_history(history: Any) -> list[dict]:
    """Flatten stored-shape history entries to Strands message shape.

    Only the last ``_HISTORY_FEED_LIMIT`` stored entries are considered
    (pre-flatten). Non-list/tuple history yields no messages. Entries
    survive only when they are dicts with role exactly ``"user"`` or
    ``"assistant"`` and a string content whose ``strip()`` is non-empty;
    the emitted text is the content verbatim (unstripped), extra keys
    are dropped, and entries are never merged, reordered, or fabricated.
    """
    if not isinstance(history, (list, tuple)):
        return []
    messages: list[dict] = []
    for entry in history[-_HISTORY_FEED_LIMIT:]:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        if role not in ("user", "assistant"):
            continue
        content = entry.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        messages.append({"role": role, "content": [{"text": content}]})
    return messages


def _clean_segment(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _draft_context_line(state: Any) -> str | None:
    getter = getattr(state, "get", None)
    if not callable(getter):
        return None
    product_id = _clean_segment(getter("draft_product_id"))
    if product_id is None:
        return None
    line = f"produto atual: {product_id}"
    name = _clean_segment(getter("draft_product_name"))
    if name is not None:
        line += f" ({name})"
    store = _clean_segment(getter("draft_store"))
    if store is not None:
        line += f" — loja {store}"
    return line


def _system_prompt_for(state: Any) -> str:
    line = _draft_context_line(state)
    if line is None:
        return SYSTEM_PROMPT
    idx = SYSTEM_PROMPT.rfind(_PT_BULLET)
    if idx < 0:
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT[:idx] + line + "\n" + SYSTEM_PROMPT[idx:]


def _paid_tool_index(paid_tools: Any) -> dict[str, Any]:
    """Index inventory tools by string ``__name__``; first entry per name wins."""
    index: dict[str, Any] = {}
    for tool in paid_tools or []:
        name = getattr(tool, "__name__", None)
        if isinstance(name, str) and name not in index:
            index[name] = tool
    return index


def _resolve_profile_tools(profile: str, paid_tools: Any, disabled: Any = None) -> list:
    """Resolve shared PROFILES entries to callables via the paid inventory.

    String entries resolve by ``__name__`` (first inventory entry per name
    wins; entries without a string ``__name__`` — including raw strings,
    which have none — are never indexed). Non-string entries pass through
    unchanged in profile position. Inventory entries not named by the
    profile are dropped. Any unresolved name raises one ValueError listing
    every missing name in profile order, before any Agent is constructed.
    An unknown profile raises KeyError from the PROFILES lookup.
    """
    entries = PROFILES[profile]
    index = _paid_tool_index(paid_tools)
    resolved: list = []
    missing: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            resolved.append(entry)
        elif disabled is not None and entry in disabled:
            # Plan 80 §B.7.5: a disabled id never triggers an
            # unresolved-profile error; resolution failures may only
            # surface for enabled tools.
            continue
        elif entry in index:
            resolved.append(index[entry])
        else:
            missing.append(entry)
    if missing:
        raise ValueError(
            f"unresolved profile tools for profile '{profile}': {', '.join(missing)}"
        )
    return resolved


def _model_tools_for_resolved(resolved: list) -> list:
    """Map bound ``PaidTools`` methods to their model-facing wrappers.

    Bound methods whose ``__self__`` is a ``PaidTools`` instance become
    ``owner.model_tools()[__name__]`` (cached per owner for this call, so
    one wrapper dict is built per owner). Everything else — plain
    fakes, already-decorated tools, sentinels — passes through unchanged.
    """
    cache: dict[int, dict[str, Any]] = {}
    transformed: list = []
    for entry in resolved:
        owner = getattr(entry, "__self__", None)
        name = getattr(entry, "__name__", None)
        if isinstance(owner, PaidTools) and isinstance(name, str):
            key = id(owner)
            if key not in cache:
                cache[key] = owner.model_tools()
            transformed.append(cache[key][name])
        else:
            transformed.append(entry)
    return transformed


def _catalog_tools_for_inventory(inventory: list, disabled: Any = None) -> list:
    """Return the free catalog tool for the first ``PaidTools`` owner.

    Scans the raw (profile-independent) inventory for the first entry
    whose ``__self__`` is a ``PaidTools`` instance and returns that
    owner's ``product_catalog`` wrapper as a one-element list. No
    owner — ``None``/empty inventory or plain fakes — returns ``[]``,
    leaving construction identical to a catalog-free build.
    """
    if disabled is not None and "product_catalog" in disabled:
        return []
    for entry in inventory:
        owner = getattr(entry, "__self__", None)
        if isinstance(owner, PaidTools):
            return [owner.model_tools()["product_catalog"]]
    return []


def _offered_tools(profile: str, inventory: list, disabled_tools: Any) -> list:
    """Tools offered to the model, in build order.

    Free trio (filtered), then ``product_catalog`` (unless disabled),
    then profile-resolved paid tools transformed to model wrappers.
    Plan 80 §B.7.5: disabled ids are simply not offered; unknown ids
    are ignored silently (membership only). Empty/default yields the
    identical offering to a toggle-free build.
    """
    disabled = {
        entry for entry in (disabled_tools or []) if isinstance(entry, str)
    }
    resolved = _resolve_profile_tools(profile, inventory, disabled)
    transformed = _model_tools_for_resolved(resolved)
    catalog_tools = _catalog_tools_for_inventory(inventory, disabled)
    free_tools = [
        tool
        for tool_id, tool in zip(FREE_TOOL_IDS[:3], free_model_tools())
        if tool_id not in disabled
    ]
    return [*free_tools, *catalog_tools, *transformed]


def _hooks_for(ledger: Any, progress: Any, tool_trajectory: Any) -> list:
    """Agent hooks in order: budget guard, progress, tool trajectory."""
    hooks = [create_budget_guard(ledger)]
    if progress is not None:
        hooks.append(create_progress_hook(progress))
    if tool_trajectory is not None:
        hooks.append(create_tool_trajectory_hook(tool_trajectory))
    return hooks


def build_agent(
    ledger,
    model: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0",
    profile: str = "all",
    state: dict | None = None,
    paid_tools: Any = None,
    progress: Any = None,
    tool_trajectory: Any = None,
    history: Any = None,
    disabled_tools: Any = None,
) -> Any:
    """Build the strands Agent (strands imported lazily, here only).

    `paid_tools` is the inventory of paid callables injected by the
    composition root; the profile in shared PROFILES governs which of
    them are used, resolving each string entry by ``__name__`` in profile
    order after the free trio. When the inventory carries a bound
    ``PaidTools`` owner, exactly one free ``product_catalog`` tool from
    the first such owner follows the trio under every profile.
    Inventory entries not named by the profile
    are dropped, non-string profile entries pass through unchanged, and a
    profile name with no matching inventory entry raises ValueError
    before any Agent is constructed.
    ``tool_trajectory`` is the optional per-turn tool-call collector
    (Plan 80 BE-1); when supplied, its strands adapter is appended
    after the budget guard and progress hook (so it observes any
    ``cancel_tool`` the budget guard set).
    ``history`` is the optional stored-shape prior-turn history; it is
    flattened via ``_messages_from_history`` and passed to ``Agent`` as
    ``messages`` only when the flattened list is non-empty (omitted
    entirely otherwise, keeping construction identical to no history).
    """
    inventory = list(paid_tools) if paid_tools is not None else []
    tools = _offered_tools(profile, inventory, disabled_tools)

    from strands import Agent  # lazy: LLM framework only in the agent path

    if isinstance(model, str):
        from strands.models.bedrock import BedrockModel

        model = BedrockModel(model_id=model, temperature=0)

    hooks = _hooks_for(ledger, progress, tool_trajectory)
    agent_kwargs: dict[str, Any] = {
        "model": model,
        "tools": tools,
        "system_prompt": _system_prompt_for(state),
        "hooks": hooks,
        "state": state
        or {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
    }
    messages = _messages_from_history(history)
    if messages:
        agent_kwargs["messages"] = messages
    return Agent(**agent_kwargs)


def invocation_state_for(
    user_id: str,
    task_id: str,
    user_postal_code: str | None = None,
    shipping_method: str | None = None,
    customer_profile: dict | None = None,
    remaining_credits: int = 1_000,
) -> dict:
    return InvocationState(
        user_id=user_id,
        task_id=task_id,
        user_postal_code=user_postal_code,
        shipping_method=shipping_method,
        customer_profile=customer_profile or {},
        usage_limits={"remaining_credits": remaining_credits},
    ).model_dump()
