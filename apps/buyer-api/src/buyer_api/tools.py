"""Agent-facing tools for the buyer agent.

- get_checkout_context: read-only access to user-owned config (postal code, shipping).
- commit_order: commits the agent's final decision (store, product_id, coupon).
- clear_product_lock: clears the product lock so the user can compare again.
"""

from typing import Any

from shared_python.schemas import OrderCommit


def get_checkout_context(tool_context: Any) -> dict[str, Any]:
    """Return the user's delivery context from invocation_state. Read-only.

    The agent reads postal_code, shipping_method, and customer_profile here; it never
    writes them. Postal code and shipping live in DynamoDB and are injected fresh per
    request via invocation_state — never in agent.state, never in the prompt.
    """
    inv = tool_context.invocation_state
    postal_code = inv.get("user_postal_code")
    shipping = inv.get("shipping_method")
    profile = inv.get("customer_profile", {})
    if not postal_code:
        return {
            "postal_code": None,
            "shipping_method": shipping,
            "error": "User has not configured a postal code yet.",
        }
    return {
        "postal_code": postal_code,
        "shipping_method": shipping,
        "customer_profile": profile,
    }


def commit_order(tool_context: Any, commit: OrderCommit) -> str:
    """Commit the final purchase decision.

    Call this tool LAST, once. Records store, product_id, and coupon_code in
    agent.state for the evaluator to inspect. Prices and shipping are computed
    by the checkout oracle from commit + invocation_state — never reported here.
    """
    state = tool_context.agent.state
    state.set("product_id", commit.product_id)
    state.set("locked_store", commit.store)
    state.set("coupon_code", commit.coupon_code)
    return (
        f"Committed order: {commit.product_id} from {commit.store}"
        + (f" with coupon {commit.coupon_code}" if commit.coupon_code else "")
    )


def clear_product_lock(tool_context: Any) -> str:
    """Clear the product lock so the user can compare other products."""
    state = tool_context.agent.state
    state.set("product_id", None)
    state.set("locked_store", None)
    state.set("coupon_code", None)
    return "Product lock cleared."
