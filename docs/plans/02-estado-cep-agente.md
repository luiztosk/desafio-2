Yes — but the key move is to **separate the two lifetimes**, not just "put it in state." Your instinct to use `invocation_state` for CEP is correct, and it implies a cleaner split than putting everything in `agent.state`.

## The three layers

| Layer | Mechanism | Lifetime | Who writes | Use for |
|---|---|---|---|---|
| **User config** | DynamoDB → `invocation_state` | Per invocation (fresh each call) | Application backend | `cep`, usage limits, user flags |
| **Durable agent state** | `agent.state` + session manager | Across invocations, persisted | Agent via tools / harness | `product_id` lock, chosen store, coupon code |
| **Decision record** | Trajectory (`commit_order` call) | Immutable per run | Agent | Final commit for evaluation |

The rule of thumb from the Strands docs: **invocation state** is for "context and configuration that should not appear in prompts but affects tool behavior… best suited for parameters that can change between agent invocations" (user IDs, session IDs, flags). **Agent state** is durable key-value storage that persists across requests and is deep-copied on read/write.

Your CEP is exactly invocation state: it lives in DynamoDB, is fetched fresh on every chat request, and should never be baked into a session snapshot (otherwise a CEP change in user settings wouldn't take effect until a new session). `product_id` is exactly agent state: it is a decision that should survive across turns until the user changes their mind.

## CEP via DynamoDB → invocation_state

Your example is already the right pattern. Slightly tightened:

```python
from strands import Agent, tool, ToolContext

@tool(context=True)
def get_delivery_context(tool_context: ToolContext) -> dict:
    """Return the user's CEP from profile settings. Read-only."""
    cep = tool_context.invocation_state.get("user_cep")
    if not cep:
        return {"cep": None, "error": "User has not configured a CEP yet."}
    return {"cep": cep}
```

```python
def handle_chat_message(user_id: str, session_id: str, message: str):
    user_config = db.get_user_settings(user_id)   # fresh every request
    agent = build_agent(session_id)              # restores session state

    response = agent(
        message,
        invocation_state={
            "user_id": user_id,
            "user_cep": user_config.get("cep"),
            "shipping_method": user_config.get("shipping_method"),
        },
    )
    return response
```

Because `invocation_state` is shared by reference across all hooks and tools for the duration of one invocation, every paid tool can read `user_cep` without the model ever seeing it. It is **not** persisted in the session snapshot, so a CEP change in DynamoDB takes effect on the next message — which is what you want.

**Important:** do not also write CEP into `agent.state`. If you do, it becomes part of the session snapshot and you now have two sources of truth that can drift.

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

| Action | Conversation history | `product_id` lock | CEP / shipping |
|---|---|---|---|
| `clear_product_lock` | Preserved | Cleared | Preserved (from DynamoDB) |
| **New session** | Lost | Lost (new empty state) | **Preserved** (re-injected from DynamoDB next call) |

Because CEP lives in DynamoDB and is injected via `invocation_state`, **a new session is clean and cheap**: you lose the conversation and the product lock, but CEP and shipping come back automatically on the first message of the new session. That is a nice property.

My recommendation:

- **User says "show me another product"** → `clear_product_lock` (keep conversation context, cheaper).
- **User starts a new cart / new task** → new session ID. The evaluator treats it as a fresh benchmark case, and CEP survives via DynamoDB.
- **Benchmark harness** → always new session per case, `invocation_state` seeded from `case.metadata`. Deterministic and reproducible.

## What the evaluator reads

The evaluator should read the final commit from the trajectory, and the shipping context from the **same `invocation_state` the run used** (not from `agent.state`, because CEP isn't there):

```python
def run_case(case: Case) -> dict:
    agent = build_agent(session_id=f"bench-{case.name}")
    invocation_state = {
        "user_id": case.metadata["user_id"],
        "user_cep": case.metadata["cep"],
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

## Canonical schema (fonte da verdade)

A camada de estado agora é especificada como código em `packages/shared-python/src/shared_python/schemas.py`:

- `InvocationState` — `user_id`, `task_id`, `user_cep`, `shipping_method`, `customer_profile`, `usage_limits`. Inclui `task_id` (obrigatório para o hook de gasto ler o teto do DynamoDB) e `customer_profile` (necessário para validar cupons de `primeira_compra`).
- `OrderCommit` — `store`, `product_id`, `coupon_code`. Sem campos de preço nem frete; esses são computados pelo checkout oracle (`compute_final_price`) a partir de `OrderCommit + InvocationState`.
- `CaseMetadata` — `store_scenario`, `cep`, `shipping_method`, `customer_profile`, `task_cap_usdc`, `decision_driver`, `notes`. Rejeita chaves desconhecidas no carregamento.

A seeding de `invocation_state` do exemplo acima está supersedida: toda chamada **deve** incluir `user_id`, `task_id`, `user_cep`, `shipping_method`, `customer_profile` e `usage_limits`. O exemplo antigo que omite `task_id` e `customer_profile` não é mais válido.

**Important:** CEP nunca é gravado em `agent.state`; permanece em `invocation_state` (DynamoDB, injetado fresh a cada request). O teto de gasto (cap) também nunca entra em `invocation_state` — o hook `BeforeToolCallEvent` lê o cap do registro `task-ledger` do DynamoDB por `task_id` (ver plano 03).
