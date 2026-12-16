"""buyer_api — buyer agent package.

Eager imports are strands/boto3/auth/jwt-free (Plan 23 §2.6/D7):
``build_agent``, ``invocation_state_for``, the strands ``BudgetGuard``
adapter, and the hooks/tools exports are exposed lazily via module
``__getattr__`` (PEP 562), so ``import buyer_api`` (and therefore
``import buyer_api.worker``, Plan 63 S3) never pulls the LLM
framework, AWS SDK, auth/JWT stack, or the signer chain (``tools``
imports ``paid`` imports ``signer``, which reads env at import time)
before the composition root has loaded secrets. ``auth`` stays
unimported until the deferred 4.4c chat app.
"""

import importlib
from typing import Any

__all__ = [
    "TOOL_PRICES_USDC",
    "BudgetGuard",
    "BudgetGuardCore",
    "PaidTools",
    "build_agent",
    "clear_product_lock",
    "commit_offer",
    "get_checkout_context",
    "invocation_state_for",
]

_LAZY_MODULES = {
    "TOOL_PRICES_USDC": "hooks",
    "BudgetGuard": "hooks",
    "BudgetGuardCore": "hooks",
    "PaidTools": "tools",
    "build_agent": "agent",
    "invocation_state_for": "agent",
    "clear_product_lock": "tools",
    "commit_offer": "tools",
    "get_checkout_context": "tools",
}


def __getattr__(name: str) -> Any:
    module_name = _LAZY_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(f".{module_name}", __name__)
    return getattr(module, name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_MODULES))
