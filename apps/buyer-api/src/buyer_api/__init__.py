"""buyer_api — buyer agent package.

Eager imports are strands/boto3/auth/jwt-free (Plan 19 §2.6/D7):
``build_agent``, ``invocation_state_for`` and the strands ``BudgetGuard``
adapter are exposed lazily via module ``__getattr__`` (PEP 562), so
``import buyer_api`` never pulls the LLM framework, AWS SDK, or auth/JWT
stack. ``auth`` stays unimported until the deferred 4.4c chat app.
"""

from typing import Any

from .hooks import TOOL_PRICES_USDC, BudgetGuardCore
from .tools import PaidTools, clear_product_lock, commit_order, get_checkout_context

__all__ = [
    "TOOL_PRICES_USDC",
    "BudgetGuard",
    "BudgetGuardCore",
    "PaidTools",
    "build_agent",
    "clear_product_lock",
    "commit_order",
    "get_checkout_context",
    "invocation_state_for",
]

_LAZY = {"build_agent", "invocation_state_for", "BudgetGuard"}


def __getattr__(name: str) -> Any:
    if name in ("build_agent", "invocation_state_for"):
        from . import agent

        return getattr(agent, name)
    if name == "BudgetGuard":
        from .hooks import BudgetGuard

        return BudgetGuard
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY)
