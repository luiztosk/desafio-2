"""Agent factory for the buyer agent.

Builds a Strands Agent with:
  - commit_order, get_checkout_context, clear_product_lock tools
  - BudgetGuard hook (spend cap enforcement)
  - agent.state initialized with product_id/locked_store/coupon_code
"""

from strands import Agent

from shared_python.schemas import InvocationState
from shared_python.prompts import SYSTEM_PROMPT
from shared_python.profiles import PROFILES

from .hooks import BudgetGuard
from .tools import clear_product_lock, commit_order, get_checkout_context


def build_agent(
    ledger,
    model: str = "anthropic.claude-haiku-4-5",
    profile: str = "all",
    state: dict | None = None,
) -> Agent:
    return Agent(
        model=model,
        tools=[get_checkout_context, commit_order, clear_product_lock, *PROFILES[profile]],
        system_prompt=SYSTEM_PROMPT,
        hooks=[BudgetGuard(ledger)],
        state=state or {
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
