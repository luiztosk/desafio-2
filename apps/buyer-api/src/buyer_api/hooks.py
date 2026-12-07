"""BudgetGuard HookProvider — deterministic spend cap enforcement.

Enforces three limits at three different points (§A.3 of plan 05):
  - Platform quota      -> BeforeInvocationEvent  (reads usage_limits from invocation_state)
  - Task spend cap      -> BeforeToolCallEvent    (reads cap from DynamoDB task-ledger by task_id)
  - 402 terms           -> x402 signer (buyer side, after 402 response, before kms:Sign)

The cap is NEVER read from invocation_state or chat args. It is loaded by the
hook from the ledger using task_id. This is the structural guarantee that
satisfies "só o backend controla o teto".
"""

from decimal import Decimal
from typing import Any

from strands.hooks import HookProvider, HookRegistry
from strands.hooks.events import (
    AfterToolCallEvent,
    BeforeInvocationEvent,
    BeforeToolCallEvent,
)

# Published prices from the seller's free GET /ofertas endpoint.
# Used by the hook to RESERVE before the call. The live 402 `accepts` payload
# is compared against these by the buyer's x402 signer (§A.5).
TOOL_PRICES_USDC: dict[str, Decimal] = {
    "agregador_cupons": Decimal("0.01"),
    "loja_cupons_aplicaveis": Decimal("0.03"),
    "entregas_cotacoes": Decimal("0.02"),
}


class BudgetGuard(HookProvider):
    """Deterministic spend cap. Never reads the cap from chat or tool args."""

    def __init__(self, ledger) -> None:
        self.ledger = ledger

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeInvocationEvent, self.check_quota)
        registry.add_callback(BeforeToolCallEvent, self.check_and_reserve)
        registry.add_callback(AfterToolCallEvent, self.settle_or_release)

    # --- invocation-level quota (monthly credits) -------------------------

    def check_quota(self, event: BeforeInvocationEvent) -> None:
        limits = event.invocation_state.get("usage_limits", {})
        if int(limits.get("remaining_credits", 0)) <= 0:
            event.cancel = (
                "Monthly usage limit reached. Update limits in User Details."
            )

    # --- per-tool task spend cap ------------------------------------------

    def check_and_reserve(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        price = TOOL_PRICES_USDC.get(name)
        if price is None:
            return  # free tool, nothing to reserve

        task_id = event.invocation_state["task_id"]
        tool_use_id = event.tool_use["toolUseId"]

        ok, remaining = self.ledger.reserve(
            task_id=task_id,
            tool_use_id=tool_use_id,
            amount=float(price),
        )
        if not ok:
            # Error tool result -> model sees it and can adapt.
            event.cancel_tool = (
                '{"blocked":"budget","tool":"'
                + name
                + '","required":'
                + str(price)
                + ',"remaining":'
                + f"{remaining:.3f}"
                + "}"
            )

    # --- settle or release after the call ---------------------------------

    def settle_or_release(self, event: AfterToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name not in TOOL_PRICES_USDC:
            return
        # duration is None when a BeforeToolCallEvent hook cancelled the call.
        was_cancelled = event.duration is None
        success = event.exception is None and not was_cancelled
        self.ledger.settle(
            task_id=event.invocation_state["task_id"],
            tool_use_id=event.tool_use["toolUseId"],
            success=success,
            was_cancelled=was_cancelled,
        )
