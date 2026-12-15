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

from .hooks import create_budget_guard
from .progress import create_progress_hook
from .tool_trajectory import create_tool_trajectory_hook
from .tools import PaidTools, free_model_tools

_PT_BULLET = "- Always answer the user in Portuguese, never in English."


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


def _resolve_profile_tools(profile: str, paid_tools: Any) -> list:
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
    index: dict[str, Any] = {}
    for tool in paid_tools or []:
        name = getattr(tool, "__name__", None)
        if isinstance(name, str) and name not in index:
            index[name] = tool
    resolved: list = []
    missing: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            resolved.append(entry)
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


def _catalog_tools_for_inventory(inventory: list) -> list:
    """Return the free catalog tool for the first ``PaidTools`` owner.

    Scans the raw (profile-independent) inventory for the first entry
    whose ``__self__`` is a ``PaidTools`` instance and returns that
    owner's ``product_catalog`` wrapper as a one-element list. No
    owner — ``None``/empty inventory or plain fakes — returns ``[]``,
    leaving construction identical to a catalog-free build.
    """
    for entry in inventory:
        owner = getattr(entry, "__self__", None)
        if isinstance(owner, PaidTools):
            return [owner.model_tools()["product_catalog"]]
    return []


def build_agent(
    ledger,
    model: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0",
    profile: str = "all",
    state: dict | None = None,
    paid_tools: Any = None,
    progress: Any = None,
    tool_trajectory: Any = None,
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
    """
    inventory = list(paid_tools) if paid_tools is not None else []
    resolved = _resolve_profile_tools(profile, inventory)
    transformed = _model_tools_for_resolved(resolved)
    catalog_tools = _catalog_tools_for_inventory(inventory)

    from strands import Agent  # lazy: LLM framework only in the agent path

    if isinstance(model, str):
        from strands.models.bedrock import BedrockModel

        model = BedrockModel(model_id=model, temperature=0)

    hooks = [create_budget_guard(ledger)]
    if progress is not None:
        hooks.append(create_progress_hook(progress))
    if tool_trajectory is not None:
        hooks.append(create_tool_trajectory_hook(tool_trajectory))
    return Agent(
        model=model,
        tools=[
            *free_model_tools(),
            *catalog_tools,
            *transformed,
        ],
        system_prompt=_system_prompt_for(state),
        hooks=hooks,
        state=state
        or {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        },
    )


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
