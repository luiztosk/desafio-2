Yes — but the key move is to **separate the two lifetimes**, not just "put it in state." Your instinct to use `invocation_state` for the postal code is correct, and it implies a cleaner split than putting everything in `agent.state`.

## The three layers

| Layer | Mechanism | Lifetime | Who writes | Use for |
|---|---|---|---|---|
| **User config** | DynamoDB → `invocation_state` | Per invocation (fresh each call) | Application backend | `postal_code`, usage limits, user flags |
| **Durable agent state** | `agent.state` + session manager | Across invocations, persisted | Agent via tools / harness | `product_id` lock, chosen store, coupon code |
| **Decision record** | Trajectory (`commit_order` call) | Immutable per run | Agent | Final commit for evaluation |

The rule of thumb from the Strands docs: **invocation state** is for "context and configuration that should not appear in prompts but affects tool behavior… best suited for parameters that can change between agent invocations" (user IDs, session IDs, flags). **Agent state** is durable key-value storage that persists across requests and is deep-copied on read/write.

Your postal code (CEP) is exactly invocation state: it lives in DynamoDB, is fetched fresh on every chat request, and should never be baked into a session snapshot (otherwise a postal code change in user settings wouldn't take effect until a new session). `product_id` is exactly agent state: it is a decision that should survive across turns until the user changes their mind.

## Postal code via DynamoDB → invocation_state

Your example is already the right pattern. Slightly tightened:

```python
from strands import Agent, tool, ToolContext

@tool(context=True)
def get_delivery_context(tool_context: ToolContext) -> dict:
    """Return the user's postal code (CEP) from profile settings. Read-only."""
    postal_code = tool_context.invocation_state.get("user_postal_code")
    if not postal_code:
        return {"postal_code": None, "error": "User has not configured a postal code yet."}
    return {"postal_code": postal_code}
```

```python
def handle_chat_message(user_id: str, session_id: str, message: str):
    user_config = db.get_user_settings(user_id)   # fresh every request
    agent = build_agent(session_id)              # restores session state

    response = agent(
        message,
        invocation_state={
            "user_id": user_id,
            "user_postal_code": user_config.get("postal_code"),
            "shipping_method": user_config.get("shipping_method"),
        },
    )
    return response
```

Because `invocation_state` is shared by reference across all hooks and tools for the duration of one invocation, every paid tool can read `user_postal_code` without the model ever seeing it. It is **not** persisted in the session snapshot, so a postal code change in DynamoDB takes effect on the next message — which is what you want.

**Important:** do not also write the postal code into `agent.state`. If you do, it becomes part of the session snapshot and you now have two sources of truth that can drift.

## `product_id` lock via `agent.state`

This is where `agent.state` earns its keep. The lock is a durable decision that should survive turns, be visible to tools, and be inspectable by the evaluator without replaying messages.

```python
from strands import tool, ToolContext

@tool(context=True)
def lock_product(product_id: str, store: str, tool_context: ToolContext) -> str:
    """Lock the conversation to a specific product. Call when the user has
    clearly chosen a product from the catalog. Overwrites any prior lock."""
    tool_context.agent.state.set("product_id", product_id)
    tool_context.agent.state.set("locked_store", store)
    tool_context.agent.state.set("coupon_code", None)  # reset on product change
    return f"Locked to {product_id} at {store}"

@tool(context=True)
def clear_product_lock(tool_context: ToolContext) -> str:
    """Clear the product lock so the user can compare other products."""
    tool_context.agent.state.set("product_id", None)
    tool_context.agent.state.set("locked_store", None)
    tool_context.agent.state.set("coupon_code", None)
    return "Product lock cleared."
```

`agent.state.set` enforces JSON serialization validation, so what you put there is guaranteed to persist through the session manager. With `SnapshotSessionManager`, state is snapshotted after each invocation and restored on the next one — you don't serialize anything manually.

The agent reads the lock through a tool (or you can expose it via a read-only tool like `get_checkout_context`), but the **write** is scoped: only `lock_product` and `clear_product_lock` can change it.

## Clear lock vs. new session

Both work; they differ in what survives.

| Action | Conversation history | `product_id` lock | Postal code / shipping |
|---|---|---|---|
| `clear_product_lock` | Preserved | Cleared | Preserved (from DynamoDB) |
| **New session** | Lost | Lost (new empty state) | **Preserved** (re-injected from DynamoDB next call) |

Because the postal code lives in DynamoDB and is injected via `invocation_state`, **a new session is clean and cheap**: you lose the conversation and the product lock, but the postal code and shipping come back automatically on the first message of the new session. That is a nice property.

My recommendation:

- **User says "show me another product"** → `clear_product_lock` (keep conversation context, cheaper).
- **User starts a new cart / new task** → new session ID. The evaluator treats it as a fresh benchmark case, and the postal code survives via DynamoDB.
- **Benchmark harness** → always new session per case, `invocation_state` seeded from `case.metadata`. Deterministic and reproducible.

## What the evaluator reads

The evaluator should read the final commit from the trajectory, and the shipping context from the **same `invocation_state` the run used** (not from `agent.state`, because the postal code isn't there):

```python
def run_case(case: Case) -> dict:
    agent = build_agent(session_id=f"bench-{case.name}")
    invocation_state = {
        "user_id": case.metadata["user_id"],
        "user_postal_code": case.metadata["postal_code"],
        "shipping_method": case.metadata["shipping_method"],
    }
    response = agent(case.input, invocation_state=invocation_state)
    trajectory = extract_agent_tools_used_from_messages(agent.messages)
    return {
        "output": str(response),
        "trajectory": trajectory,
        "invocation_state": invocation_state,   # for the oracle
        "agent_state": dict(agent.state),       # product_id lock, for diagnostics
    }
```

Then `compute_final_price(commit, invocation_state)` charges real shipping whether or not the agent queried the shipping tool — exactly the behavior you wanted. If the agent locked the wrong product, `agent_state["product_id"]` tells you whether it was a lock error or a reasoning error.

## Canonical schema (source of truth)

The state layer is now specified as code in `packages/shared-python/src/shared_python/schemas.py`:

- `InvocationState` — `user_id`, `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`, `usage_limits`. Includes `task_id` (required for the spend hook to read the cap from DynamoDB) and `customer_profile` (required to validate `first_purchase` coupons).
- `OrderCommit` — `store`, `product_id`, `coupon_code`. No price or shipping fields; those are computed by the checkout oracle (`compute_final_price`) from `OrderCommit + InvocationState`.
- `CaseMetadata` — `store_scenario`, `postal_code`, `shipping_method`, `customer_profile`, `task_cap_usdc`, `decision_driver`, `notes`. Rejects unknown keys on load.

The seeding of `invocation_state` in the example above is superseded: every call **must** include `user_id`, `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`, and `usage_limits`. The old example that omits `task_id` and `customer_profile` is no longer valid.

**Important:** The postal code is never written to `agent.state`; it remains in `invocation_state` (DynamoDB, injected fresh on each request). The spend cap also never enters `invocation_state` — the `BeforeToolCallEvent` hook reads the cap from the `task-ledger` DynamoDB record by `task_id` (see plan 03).
