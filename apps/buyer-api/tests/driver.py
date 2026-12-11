"""Scripted turn driver + fuzzy catalog seam (Plan 23 §2.6/§9, test-side).

Honesty boundary: driver steps are DICTATED by the frozen scenario, not
chosen by a model. What binds offline is tool sequencing, spend
accounting, blocked-call adaptation at the tool layer, and commit
invariants — never "the model chooses correctly". No LLM claim is made.

Fuzzy resolution (Plan 23 §9 amendment, 4.4b leg): deterministic token
scoring over catalog ``name`` + ``brand`` text (entries have no separate
model field, so model text matches against ``name``). ``CUTOFF = 0.5``:
a candidate must score STRICTLY above the cutoff (fraction of query
tokens present in the entry). Exactly one candidate -> ``Resolved``
(thereafter the product is referred to ONLY by ``product_id``); more
than one -> ``Ambiguous`` (clarification, no commit); zero ->
``NotFound`` (also clarification, no commit).

Pinned examples against the real sim-data catalog (asserted in
``test_agent.py``):
  - unique:    "Fone XYZ"        -> fone-xyz (fone-abc scores 0.5, excluded)
  - ambiguous: "PlayStation 5"   -> prod_1001el482, prod_4001so745,
                                    prod_4002so386, prod_4005so418
  - zero:      "zxqw gibberish"  -> NotFound

The buyer PACKAGE never imports ``sim_data`` (ADR 0004 contract); this
test-support module may read ``sim_data.CATALOG``.
"""

import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    ShippingQuoteInput,
)
from buyer_api.tools import commit_order, get_checkout_context
from shared_python.schemas import OrderCommit
from sim_data.catalog import CATALOG

# Pinned cutoff: candidate score (query tokens found / query tokens)
# must be strictly greater than this to count as a match.
CUTOFF = 0.5


@dataclass(frozen=True)
class Resolved:
    product_id: str


@dataclass(frozen=True)
class Ambiguous:
    candidate_ids: tuple[str, ...]


@dataclass(frozen=True)
class NotFound:
    query: str


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def _score(query_tokens: set[str], entry_tokens: set[str]) -> float:
    if not query_tokens:
        return 0.0
    return len(query_tokens & entry_tokens) / len(query_tokens)


def resolve_product(query: str, catalog: dict | None = None) -> Any:
    """Resolve free-text ``query`` to Resolved | Ambiguous | NotFound.

    Deterministic: catalog insertion order, casefolded token overlap
    over ``name`` + ``brand``, pinned ``CUTOFF`` (strictly above).
    """
    catalog = CATALOG if catalog is None else catalog
    query_tokens = _tokens(query)
    candidates = [
        product_id
        for product_id, entry in catalog.items()
        if _score(query_tokens, _tokens(f"{entry['name']} {entry['brand']}")) > CUTOFF
    ]
    if len(candidates) == 1:
        return Resolved(product_id=candidates[0])
    if len(candidates) > 1:
        return Ambiguous(candidate_ids=tuple(candidates))
    return NotFound(query=query)


class FakeAgentState:
    """Dict-backed agent.state double with the strands set/get surface."""

    def __init__(self, initial: dict | None = None) -> None:
        self._data: dict[str, Any] = dict(initial or {})

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def as_dict(self) -> dict[str, Any]:
        return dict(self._data)


@dataclass
class TurnResult:
    trajectory: list[dict[str, Any]] = field(default_factory=list)
    commits: list[OrderCommit] = field(default_factory=list)
    clarification: str | None = None
    blocked: list[dict[str, Any]] = field(default_factory=list)
    results: dict[str, Any] = field(default_factory=dict)

    @property
    def tool_names(self) -> list[str]:
        return [step["tool"] for step in self.trajectory]


class ScriptedTurnDriver:
    """Executes a dictated plan through the REAL buyer components.

    Plan steps are ``(tool_name, args)`` tuples:
      ("resolve_product", {"query": "..."})
      ("aggregator_coupons", {"limit": 20})
      ("store_applicable_coupons", {"store": ..., "customer_profile": {...}})
      ("shipping_quotes", {"store": ..., "postal_code": ...})
      ("get_checkout_context", {})
      ("commit", {"store": ..., "coupon_code": <optional; defaults to the
                   last applicable result's best_coupon>})

    Paid steps use the resolved ``product_id`` only (never the raw query
    text) for cart/product arguments. An Ambiguous/NotFound resolution
    ends the turn as a clarification: remaining steps (incl. commit) do
    not execute. A blocked paid step is recorded and the turn continues,
    so an exhausted cap still commits exactly once (ACC-006).
    """

    def __init__(self, stack: Any, catalog: dict | None = None) -> None:
        self.stack = stack
        self.catalog = CATALOG if catalog is None else catalog
        self.agent_state = FakeAgentState(
            {"product_id": None, "locked_store": None, "coupon_code": None}
        )
        self._counter = 0
        inv = stack.invocation_state if hasattr(stack, "invocation_state") else None
        self.invocation_state: dict[str, Any] = inv or {
            "user_id": "user-1",
            "task_id": stack.task_id,
            "user_postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {},
            "usage_limits": {"remaining_credits": 1000},
        }

    def _next_tool_use_id(self) -> str:
        self._counter += 1
        return f"tu-driver-{self._counter}"

    def _context(self) -> SimpleNamespace:
        return SimpleNamespace(
            invocation_state=self.invocation_state,
            agent=SimpleNamespace(state=self.agent_state),
        )

    def remaining(self) -> float:
        return self.stack.ledger.remaining(self.stack.task_id)

    def spent(self, cap: float) -> float:
        return round(cap - self.remaining(), 10)

    def run(self, plan: list[tuple[str, dict]]) -> TurnResult:
        result = TurnResult()
        resolved_id: str | None = None
        last_best_coupon: str | None = None
        for tool_name, args in plan:
            args = args or {}
            if tool_name == "resolve_product":
                outcome = resolve_product(args["query"], self.catalog)
                if isinstance(outcome, Resolved):
                    resolved_id = outcome.product_id
                    result.trajectory.append(
                        {
                            "tool": "resolve_product",
                            "summary": f"resolved {resolved_id}",
                        }
                    )
                    result.results["resolve_product"] = outcome
                    continue
                kind = "ambiguous" if isinstance(outcome, Ambiguous) else "not_found"
                result.clarification = kind
                summary = (
                    f"ambiguous {list(outcome.candidate_ids)}"
                    if isinstance(outcome, Ambiguous)
                    else f"not_found {outcome.query}"
                )
                result.trajectory.append(
                    {"tool": "resolve_product", "summary": summary}
                )
                result.results["resolve_product"] = outcome
                return result  # clarification ends the turn; no commit/paid calls

            if tool_name == "get_checkout_context":
                ctx_result = get_checkout_context(self._context())
                result.results[tool_name] = ctx_result
                result.trajectory.append(
                    {
                        "tool": tool_name,
                        "summary": f"postal_code={ctx_result.get('postal_code')}",
                    }
                )
                continue

            if tool_name == "commit":
                commit = OrderCommit(
                    store=args["store"],
                    product_id=resolved_id,
                    coupon_code=args.get("coupon_code", last_best_coupon),
                )
                message = commit_order(self._context(), commit)
                result.commits.append(commit)
                result.results[tool_name] = message
                result.trajectory.append({"tool": "commit_order", "summary": message})
                continue

            paid_result = self._run_paid(tool_name, args, resolved_id)
            result.results[tool_name] = paid_result
            if isinstance(paid_result, dict) and "blocked" in paid_result:
                result.blocked.append(paid_result)
                summary = f"blocked required={paid_result['required']}"
            elif isinstance(paid_result, dict) and paid_result.get("price_mismatch"):
                summary = f"price_mismatch {paid_result.get('reason')}"
            elif isinstance(paid_result, dict) and "error" in paid_result:
                summary = f"error {paid_result['error']}"
            else:
                summary = "ok"
                if tool_name == "store_applicable_coupons" and isinstance(
                    paid_result, dict
                ):
                    last_best_coupon = paid_result.get("best_coupon")
            result.trajectory.append({"tool": tool_name, "summary": summary})
        return result

    def _run_paid(self, tool_name: str, args: dict, resolved_id: str | None) -> Any:
        tool_use_id = self._next_tool_use_id()
        tools = self.stack.tools
        if tool_name == "aggregator_coupons":
            return tools.aggregator_coupons(
                self.stack.task_id,
                tool_use_id,
                AggregatorCouponsInput(
                    product_id=resolved_id, limit=args.get("limit", 20)
                ),
            )
        if tool_name == "store_applicable_coupons":
            return tools.store_applicable_coupons(
                self.stack.task_id,
                tool_use_id,
                ApplicableCouponsInput(
                    store=args["store"],
                    cart=[{"product_id": resolved_id, "qty": 1}],
                    customer_profile=args.get("customer_profile", {}),
                ),
            )
        if tool_name == "shipping_quotes":
            return tools.shipping_quotes(
                self.stack.task_id,
                tool_use_id,
                ShippingQuoteInput(
                    store=args["store"],
                    postal_code=args.get(
                        "postal_code", self.invocation_state.get("user_postal_code")
                    ),
                    cart=[{"product_id": resolved_id, "qty": 1}],
                ),
            )
        raise ValueError(f"unknown driver step: {tool_name}")
