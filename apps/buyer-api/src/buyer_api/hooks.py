"""BudgetGuard (Plan 23 §2.4): strands-free core + lazy strands adapter.

Split in two layers:

- ``BudgetGuardCore`` — deterministic, strands-free spend-cap logic. This
  is the tested surface for ACC-016/019/020/021/022/023/024 buyer legs:
  ``check_quota`` (platform credits), ``reserve_for`` (task cap via the
  ledger only — never from invocation state), ``settle_for``.
- ``BudgetGuard`` (strands) — a thin adapter built lazily via
  ``create_budget_guard`` / module ``__getattr__`` so importing this
  module never imports ``strands``. It maps core results to hook events
  (``event.cancel`` / ``event.cancel_tool = json.dumps(blocked)``).
- Commit reminder (same adapter, Plan 77 §16): after the first
  successful ``shipping_quotes`` of an invocation, the adapter appends
  ``COMMIT_REMINDER`` as a text block to that tool result — ``result``
  is a sanctioned writable ``AfterToolCallEvent`` field in strands
  1.69, so the reminder is visible at the next model step, exactly
  where an offer-seeking turn must self-insert ``commit_offer`` before
  any final text (presenting the best offer, never asking for confirmation). Once per invocation; no other tool triggers it.

The cap is NEVER read from invocation_state or chat args. It is loaded
from the ledger by ``task_id`` (executed by ``ledger.reserve`` here).
"""

import json
from decimal import Decimal
from typing import Any

# Published prices from the seller's free GET /offers endpoint (D3: the
# buyer's single gate-path source). Used by the guard to RESERVE before
# the call; the live 402 ``accepts`` payload is compared against these by
# the buyer's x402 signer (Plan 23 §2.1).
TOOL_PRICES_USDC: dict[str, Decimal] = {
    "aggregator_coupons": Decimal("0.01"),
    "store_applicable_coupons": Decimal("0.03"),
    "shipping_quotes": Decimal("0.02"),
}

# Per-tool toggle catalog (Plan 80 §B.7.1): the single backend source for
# tool ids/kinds/prices. Free ids keep this exact order; paid ids are the
# TOOL_PRICES_USDC keys in dict order, priced only via float(Decimal) of
# the table above — no other price literal exists anywhere.
FREE_TOOL_IDS: tuple[str, ...] = (
    "get_checkout_context",
    "commit_offer",
    "clear_product_lock",
    "product_catalog",
)
PAID_TOOL_IDS: tuple[str, ...] = tuple(TOOL_PRICES_USDC)
TOOL_CATALOG_IDS: tuple[str, ...] = FREE_TOOL_IDS + PAID_TOOL_IDS
TOOL_CATALOG: tuple[tuple[str, str, float | None], ...] = tuple(
    [(tool_id, "free", None) for tool_id in FREE_TOOL_IDS]
    + [
        (tool_id, "paid", float(TOOL_PRICES_USDC[tool_id]))
        for tool_id in PAID_TOOL_IDS
    ]
)

# Shipping headroom the exact applicable-coupons call must not strand:
# single-sourced from the shipping price so the two can never drift.
SHIPPING_RESERVE_USDC = TOOL_PRICES_USDC["shipping_quotes"]

# Only the exact call is guarded; aggregator/shipping stay exempt.
RESERVE_GUARDED_TOOLS = frozenset({"store_applicable_coupons"})

RESERVE_GUIDANCE = (
    "do_not_retry_store_applicable_coupons; compose the best offer from "
    "aggregator_coupons and shipping_quotes results already obtained and "
    "call commit_offer once with the winning store, product_id and coupon_code"
)

QUOTA_CANCEL_REASON = "Monthly usage limit reached. Update limits in User Details."

COMMIT_REMINDER = (
    "Antes da resposta final: se você compôs a melhor oferta, chame "
    "commit_offer com a oferta vencedora e apresente a melhor oferta "
    "em seguida, sem pedir confirmação."
)


class BudgetGuardCore:
    """Strands-free budget logic over a ``shared_python.Ledger``."""

    def __init__(self, ledger: Any) -> None:
        self.ledger = ledger
        # Per-process map (Lambda container/short-lived test stacks); keyed by task_id, entries are small.
        self._exact_reserved: dict[str, set[str]] = {}
        self._commit_reminder_sent = False

    # --- commit reminder (Plan 77 §16) -------------------------------------

    def reset_commit_reminder(self) -> None:
        """Re-arm the once-per-invocation commit reminder."""
        self._commit_reminder_sent = False

    def commit_reminder_due(
        self, tool_name: str, exception: BaseException | None, duration: float | None
    ) -> bool:
        """True once per invocation, after a successful shipping_quotes.

        Successful means the tool actually ran: no exception and a
        measured duration (a budget-cancelled call has duration None).
        The first due call flips the flag; later calls in the same
        invocation — and every other tool — return False.
        """
        if tool_name != "shipping_quotes":
            return False
        if self._commit_reminder_sent:
            return False
        if exception is not None:
            return False
        if duration is None:
            return False
        self._commit_reminder_sent = True
        return True

    # --- invocation-level quota (monthly credits) -------------------------

    def check_quota(self, invocation_state: dict[str, Any] | None) -> str | None:
        """Return a cancel reason when platform credits are exhausted."""
        limits = (invocation_state or {}).get("usage_limits") or {}
        try:
            remaining_credits = int(limits.get("remaining_credits", 0))
        except (TypeError, ValueError):
            remaining_credits = 0
        if remaining_credits <= 0:
            return QUOTA_CANCEL_REASON
        return None

    # --- per-tool task spend cap ------------------------------------------

    def reserve_for(
        self, tool_name: str, task_id: str, tool_use_id: str
    ) -> dict[str, Any]:
        """Reserve the published price for a paid tool; free tools are no-ops.

        Returns ``{"reserved": True, "price": <float|None>, "remaining": ...}``
        on success, or the exact structured blocked dict
        ``{"blocked": "budget", "tool": name, "required": float,
        "remaining": float}`` (ACC-021). Free tools (price ``None``) make
        NO ledger call (ACC-023). The cap itself is read only inside
        ``ledger.reserve`` by ``task_id`` (ACC-024) — no claimed cap from
        invocation state or chat args can influence this path.
        """
        price = TOOL_PRICES_USDC.get(tool_name)
        if price is None:
            return {"reserved": True, "price": None, "remaining": None}
        ok, remaining = self.ledger.reserve(
            task_id=task_id,
            tool_use_id=tool_use_id,
            amount=float(price),
        )
        if not ok:
            return {
                "blocked": "budget",
                "tool": tool_name,
                "required": float(price),
                "remaining": float(remaining),
            }
        blocked = self._reserve_guard_block(
            tool_name, task_id, tool_use_id, price, remaining
        )
        if blocked is not None:
            return blocked
        if tool_name in RESERVE_GUARDED_TOOLS:
            self._exact_reserved.setdefault(task_id, set()).add(tool_use_id)
        return {"reserved": True, "price": float(price), "remaining": float(remaining)}

    def _reserve_guard_block(
        self,
        tool_name: str,
        task_id: str,
        tool_use_id: str,
        price: Decimal,
        remaining: float,
    ) -> dict[str, Any] | None:
        """Block a guarded reserve that would strand < the shipping reserve.

        Boundary: the FIRST exact in the band stays ALLOWED (frozen
        ACC-087 funds agg->applicable at cap 0.05, spend 0.04, shipping
        budget-blocked; ACC-001/002/004/006/060 also pin first-exact
        successes, incl. remaining_after == 0). SUBSEQUENT exacts in the
        band (different tool_use_id, a prior exact already allowed this
        task) block+release to preserve shipping (live seq3 multi-exact).
        """
        if tool_name not in RESERVE_GUARDED_TOOLS:
            return None
        remaining_after = Decimal(str(remaining))
        if not (Decimal(0) < remaining_after < SHIPPING_RESERVE_USDC):
            return None
        recorded = self._exact_reserved.get(task_id, set())
        if tool_use_id in recorded:
            return None
        if not recorded:
            return None
        self.settle_for(tool_name, task_id, tool_use_id, success=False)
        remaining_before = remaining_after + price
        return {
            "blocked": "budget_reserve",
            "tool": tool_name,
            "required": float(price + SHIPPING_RESERVE_USDC),
            "remaining": float(remaining_before),
            "remaining_usdc": float(remaining_before),
            "price_usdc": float(price),
            "shipping_reserve_usdc": float(SHIPPING_RESERVE_USDC),
            "guidance": RESERVE_GUIDANCE,
        }

    # --- settle or release after the call ---------------------------------

    def settle_for(
        self,
        tool_name: str,
        task_id: str,
        tool_use_id: str,
        success: bool,
        was_cancelled: bool = False,
    ) -> None:
        """Delegate to ``ledger.settle``; no-op for free tools (ACC-019/023).

        The ledger is idempotent on ``tool_use_id``: a second settle for
        the same id changes nothing.
        """
        if tool_name not in TOOL_PRICES_USDC:
            return
        self.ledger.settle(
            task_id=task_id,
            tool_use_id=tool_use_id,
            success=success,
            was_cancelled=was_cancelled,
        )


# ---------------------------------------------------------------------------
# Strands adapter (lazy): importing this module never imports strands.
# ---------------------------------------------------------------------------
_budget_guard_class: type | None = None


def _make_budget_guard_class() -> type:
    global _budget_guard_class
    if _budget_guard_class is not None:
        return _budget_guard_class
    from strands.hooks import HookProvider, HookRegistry  # lazy (D7)
    from strands.hooks.events import (
        AfterToolCallEvent,
        BeforeInvocationEvent,
        BeforeToolCallEvent,
    )

    class BudgetGuard(HookProvider):
        """Thin strands adapter over ``BudgetGuardCore`` (no cap logic here)."""

        def __init__(self, ledger: Any) -> None:
            self.ledger = ledger
            self.core = BudgetGuardCore(ledger)

        def register_hooks(self, registry: HookRegistry) -> None:
            registry.add_callback(BeforeInvocationEvent, self.check_quota)
            registry.add_callback(BeforeInvocationEvent, self.reset_commit_reminder)
            registry.add_callback(BeforeToolCallEvent, self.check_and_reserve)
            registry.add_callback(AfterToolCallEvent, self.settle_or_release)

        def reset_commit_reminder(self, event: BeforeInvocationEvent) -> None:
            self.core.reset_commit_reminder()

        def check_quota(self, event: BeforeInvocationEvent) -> None:
            reason = self.core.check_quota(event.invocation_state)
            if reason is not None:
                event.cancel = reason

        def check_and_reserve(self, event: BeforeToolCallEvent) -> None:
            result = self.core.reserve_for(
                event.tool_use["name"],
                event.invocation_state["task_id"],
                event.tool_use["toolUseId"],
            )
            if "blocked" in result:
                # json.dumps(blocked) — same fields, model-visible (Plan 23 §2.4).
                event.cancel_tool = json.dumps(result)

        def settle_or_release(self, event: AfterToolCallEvent) -> None:
            was_cancelled = event.duration is None
            success = event.exception is None and not was_cancelled
            self.core.settle_for(
                event.tool_use["name"],
                event.invocation_state["task_id"],
                event.tool_use["toolUseId"],
                success=success,
                was_cancelled=was_cancelled,
            )
            result = getattr(event, "result", None)
            if (
                self.core.commit_reminder_due(
                    event.tool_use["name"], event.exception, event.duration
                )
                and isinstance(result, dict)
                and isinstance(result.get("content"), list)
            ):
                result["content"].append({"text": COMMIT_REMINDER})

    _budget_guard_class = BudgetGuard
    return BudgetGuard


def create_budget_guard(ledger: Any) -> Any:
    """Build the strands ``BudgetGuard`` adapter (imports strands lazily)."""
    return _make_budget_guard_class()(ledger)


def __getattr__(name: str) -> Any:
    # PEP 562 lazy export: `from buyer_api.hooks import BudgetGuard`
    # imports strands only when the adapter is actually accessed.
    if name == "BudgetGuard":
        return _make_budget_guard_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
