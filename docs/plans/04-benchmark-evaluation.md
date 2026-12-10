# Deterministic final-price evaluation (`commit_order` tool + checkout oracle)

This document describes how we score the agent's **final order price** with no LLM judge, using:

1. a `commit_order` tool that the agent calls to commit its order decision (`store`, `product_id`, `coupon_code` — **no prices, no shipping**);
2. a checkout oracle `compute_final_price(commit, invocation_state)` that computes the real final price from the commit + invocation state;
3. a custom deterministic `FinalPriceEvaluator` that compares the oracle's observed price against the expected price;
4. a programmatic benchmark runner that runs the same cases across different **tool profiles** and compares average final price and spend.

The goal is to keep the evaluation cheap, reproducible, and context-light for **Haiku 4.5**.

---

## Canonical spec (source of truth)

The executable specification of the benchmark lives in `packages/shared-python/src/shared_python/` and `benchmarks/`:
- `schemas.py` — `OrderCommit`, `InvocationState`, `CaseMetadata`, `RunResult`
- `oracle.py` — `compute_final_price` (checkout oracle, single source of price truth)
- `prompts.py` — `SYSTEM_PROMPT`
- `profiles.py` — `PROFILES` (5 tool profiles)
- `cases.py` — `CASES` (7 cases mapped to the store profiles in plan 01), `EXPECTED_COMMITS`
- `benchmarks/run.py` — unified `run_case` and runner (`main`)

This plan is the decision record; the code above is the executable specification. In case of conflict, the code wins.

---

## 1. The `commit_order` tool (replaces `show_result`)

**`show_result` is retired.** The agent does not report prices or shipping. The commit artifact is `commit_order`, which carries only agent decisions:

```python
from pydantic import BaseModel, Field
from strands import tool


class OrderCommit(BaseModel):
    store: str = Field(description="Store name, exactly as in the catalog")
    product_id: str = Field(description="Product SKU from the catalog")
    coupon_code: str | None = Field(
        default=None,
        description="Coupon code confirmed to apply to this cart, or null",
    )


@tool
def commit_order(commit: OrderCommit) -> str:
    """Commit the final purchase decision.

    Call this tool LAST, after you have decided which store and product to
    recommend. Include store, product_id, and coupon_code (or null). Never
    include shipping or prices — the checkout oracle computes them.
    Do not call it more than once.
    """
    return f"Committed: {commit.product_id} from {commit.store}{' with coupon ' + commit.coupon_code if commit.coupon_code else ''}"
```

**Why no prices:** the checkout oracle (`compute_final_price`) is the sole source of price truth. The agent commits decisions; the system computes the price. This prevents the agent from "lying" about the price to win the evaluation.

**Prompt discipline for Haiku 4.5:** one short system-prompt line (single-sourced in `packages/shared-python/src/shared_python/prompts.py`):

> After choosing the best offer, call `commit_order` with the store, product_id, and coupon_code (or null). Never include shipping or prices.

---

## 2. The deterministic evaluator

`FinalPriceEvaluator` reads the last `commit_order` call from the trajectory, applies the checkout oracle (`compute_final_price(commit, invocation_state)`) to the observed commit, and compares it with the expected price (also via the oracle on the expected commit + the same `invocation_state`). Tolerance of 1 cent.

**Oracle/test-oracle link:** `FinalPriceEvaluator` is the operational instance of the test-oracle concept in `docs/references/test-oracles.md`: the oracle is `compute_final_price(commit, invocation_state)`, and the evaluator compares the observed and expected values produced by that oracle.

---

## 3. Wiring it into Strands Evals

### Case definitions

Each cart is a `Case`. The `input` is the order in natural language; `expected_output` is the expected `OrderCommit` as a dict. `metadata` follows `CaseMetadata` (closed, validating keys).

Cases are defined in `packages/shared-python/src/shared_python/cases.py` (7 cases, mapped to the `china_libre_mara`, `libre_store`, `mara_stores` profiles in plan 01). Generic "Store A/B" cases are kept only as a smoke test, not as benchmark cases.

### Task function (unified)

The `run_case` function is single and defined in `benchmarks/run.py`. It:

1. Builds `InvocationState` from `case.metadata` (includes `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`, `usage_limits`).
2. Sets the cap in the ledger via `ledger.set_cap(task_id, task_cap_usdc)`.
3. Builds the `Agent` with `hooks=[BudgetGuard(ledger)]` and `tools=[get_checkout_context, commit_order, *PROFILES[profile]]`.
4. Runs the agent with `invocation_state=inv.model_dump()`.
5. Extracts the trajectory, collects commits (`commit_order`), blocked calls, and spend (`cap - remaining`).
6. Returns `RunResult` with `output`, `trajectory`, `invocation_state`, `agent_state`, `commits`, `spend_usdc`, `blocked_calls`.

```python
def run_case(case: Case, profile: str, ledger: Ledger) -> RunResult:
    ...
```

Earlier versions of `run_case` in plan 02 are superseded.

---

## 4. Comparing tool profiles programmatically

The point of the benchmark: **same cases, different tool sets, compares average final price and spend**. The profiles are defined in `packages/shared-python/src/shared_python/profiles.py`:

```python
PROFILES = {
    "public_only": [],
    "plus_aggregator": [aggregator_coupons],
    "plus_applicable": [store_applicable_coupons],
    "plus_shipping": [shipping_quotes],
    "all": [aggregator_coupons, store_applicable_coupons, shipping_quotes],
}
```

The runner executes one `Experiment` per profile and aggregates `avg_final_price` (agent price, via the oracle), `pass_rate`, `total_spend_usdc` (from the ledger, not the trajectory), `blocked_call_count`, and `avg_expected_price` (optimum, for diff/regret).

**Important detail:** `spend_usdc` is authoritative because it comes from the ledger (adjusted by the `BudgetGuard` hook), not from the trajectory. `avg_final_price` is now the price of the order committed by the agent, not the ground truth. The delta between `avg_final_price` and `avg_expected_price` is the "regret" that paid tools should reduce.

### CLI alternative

`strands-evals run` supports experiment-file mode; the Python API is preferred because we need to swap tool sets per profile.

---

## 5. What the benchmark tells us

For each profile we report:
- **avg_final_price** (agent order price, challenge KPI);
- **avg_expected_price** (optimum, for diff);
- **pass_rate** in `FinalPriceEvaluator`;
- **total_spend_usdc** (from the ledger);
- **blocked_call_count** ("Insufficient cap" scenario).

Interesting comparisons:
- `public_only` vs `all`: does paid information change the chosen price?
- `plus_shipping` vs `all`: is shipping the data that swings the decision, or is it the coupon?
- high pass rate and zero spend: "Sufficient free data" (agent answers correctly with free data only).

Since the evaluator is deterministic, the same cases and profiles always produce the same table.

---

## 6. Context-efficiency notes for Haiku 4.5

- The `commit_order` schema has three short fields; it is the only addition to the context.
- The trajectory passed to the evaluator is the extracted list of tool calls, not the full message history.
- No LLM judge is invoked; there are no Bedrock Judge credentials.
- If the agent forgets to call `commit_order`, add one line to the system prompt; the evaluator fails those cases explicitly.

---

## 7. References

(Same Strands documentation links as before, retained for the evaluator contract and trajectory extraction.)
