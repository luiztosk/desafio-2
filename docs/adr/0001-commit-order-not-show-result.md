# ADR 0001 — commit_order carries only agent decisions (no prices)

**Status:** Accepted
**Context:** Plan 04 (`docs/plans/04-benchmark-evaluation.md`) originally used a `show_result`
tool that carried `final_price` and `shipping_cost` reported by the agent. This
allows the agent to "lie" about the price to win the evaluation, and couples the
evaluation to what the agent says, not to what the system would actually charge.
**Decision:** The commit tool is called `commit_order` and accepts only
`store`, `product_id` and `coupon_code` (canon: `packages/shared-python/src/shared_python/schemas.py`, `OrderCommit`).
Prices and shipping are computed exclusively by the checkout oracle
`compute_final_price(commit, invocation_state)` (`oracle.py`), which is the
single source of truth for price. The evaluator compares prices produced by the
oracle, not prices reported by the agent.
**Consequences:**
- The agent cannot inflate/deflate the price to deceive the evaluation.
- The evaluator needs the `invocation_state` of the execution (postal_code, shipping) to
  recompute the commit price.
- `show_result` is retired; all plans that reference it are
  superseded by `docs/plans/04-benchmark-evaluation.md`.
