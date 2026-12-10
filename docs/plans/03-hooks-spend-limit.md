Yes — hooks are the right layer, and your instinct is correct: **do not make the model or the tool body responsible for the limit.** But there are three distinct limits in your design, and they belong to three different enforcement points. The hook is authoritative for one of them and a cheap pre-flight for the others; the actual payment signer must re-check the rest because only it sees the 402 response.

## The three limits and where each is enforced

| Limit | Source of truth | Enforced by | Why not elsewhere |
|---|---|---|---|
| **Platform quota** (credits, monthly calls) | DynamoDB user config | `BeforeInvocationEvent.cancel` | Stop before any tokens or tool calls are spent |
| **Task spend cap** (e.g. 0.05 USDC) | DynamoDB task record, written by backend **before** the run | `BeforeToolCallEvent.cancel_tool` | The challenge requires the cap to be unchangeable from chat/model args; the hook reads it from the task record, not from the model |
| **Per-call amount + recipient/asset/network** | The 402 `accepts` payload | **x402 client / signer**, not the hook | The hook fires before the tool runs, so it cannot see the 402 terms |

The hook can only answer *"is this tool allowed given the remaining budget?"*. It cannot answer *"is the seller asking for the amount we expect on the right chain to the right address?"* — that check happens inside the paid tool after the 402 response, before signing. Keep both: the hook is the policy gate, the signer is the cryptographic gate.

The challenge's wording — *"valide rede, ativo, destinatário e valor contra o saldo disponível (teto menos gastos confirmados e reservas pendentes)"* [validate network, asset, recipient, and amount against the available balance (cap minus confirmed spends and pending reservations)] — is actually two checks: the **value vs. balance** part is the hook's job; the **network/asset/recipient** part is the signer's job.

## Why `BeforeToolCallEvent` is the correct event

It fires **after tool lookup but before execution**, and it exposes `tool_use`, `selected_tool`, `invocation_state`, and a writable `cancel_tool`. Setting `cancel_tool` to a string places that string into a **tool result with an error status** — the model sees it and can adapt, which is exactly the behavior you want for the "Insufficient cap" scenario: the agent learns the shipping call was blocked and commits with what it has.

Do **not** use `BeforeToolsEvent.cancel` for policy. It cancels the whole batch and **skips the per-tool hooks** entirely, which would prevent your budget hook from ever running. Per-tool cancellation is the policy primitive; batch cancellation is a coarse escape hatch.

For the invocation-level quota, `BeforeInvocationEvent` carries `invocation_state` and a writable `cancel`, and fires before any model inference. `BeforeModelCallEvent` also has a `cancel`, which is a cheaper place to stop a runaway agent loop on token budget.

## Code: a `BudgetGuard` HookProvider

```python
from strands.hooks import HookProvider, HookRegistry
from strands.hooks.events import (
    BeforeInvocationEvent,
    BeforeToolCallEvent,
    AfterToolCallEvent,
)

# Static prices from the seller's FREE offer catalog (/offers).
# Never from invocation_state — the model must not be able to spoof them.
TOOL_PRICES_USDC = {
    "aggregator_coupons": 0.01,
    "store_applicable_coupons": 0.03,
    "shipping_quotes": 0.02,
}


class BudgetGuard(HookProvider):
    """Deterministic spend cap. Never reads the cap from chat or tool args."""

    def __init__(self, ledger: "BudgetLedger"):
        self.ledger = ledger

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeInvocationEvent, self.check_quota)
        registry.add_callback(BeforeToolCallEvent, self.check_and_reserve)
        registry.add_callback(AfterToolCallEvent, self.settle_or_release)

    def check_quota(self, event: BeforeInvocationEvent) -> None:
        limits = event.invocation_state.get("usage_limits", {})
        if limits.get("remaining_credits", 0) <= 0:
            event.cancel = "Monthly usage limit reached. Update limits in User Details."

    def check_and_reserve(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        price = TOOL_PRICES_USDC.get(name)
        if price is None:
            return  # free tool, nothing to reserve

        task_id = event.invocation_state["task_id"]
        tool_use_id = event.tool_use["toolUseId"]

        ok, remaining = self.ledger.reserve(
            task_id=task_id,
            tool_use_id=tool_use_id,   # idempotency key
            amount=price,
        )
        if not ok:
            # Error tool result -> model sees it and can adapt.
            event.cancel_tool = (
                f'{{"blocked":"budget","tool":"{name}",'
                f'"required":{price},"remaining":{remaining:.3f}}}'
            )

    def settle_or_release(self, event: AfterToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name not in TOOL_PRICES_USDC:
            return
        self.ledger.settle(
            task_id=event.invocation_state["task_id"],
            tool_use_id=event.tool_use["toolUseId"],
            success=not isinstance(event.result, Exception),
            # duration is None when the call was cancelled before execution
            was_cancelled=event.duration is None,
        )
```

`AfterToolCallEvent` gives you `result` (a `ToolResult` or an `Exception`), `duration` (which is `None` when a `BeforeToolCallEvent` hook cancelled the call), and a writable `result`. That is enough to release a reservation on cancellation or turn a confirmed-but-failed payment into a refund of the reservation.

Registration is either `agent.add_hook(callback, EventType)` per callback, or the `HookProvider` protocol you see above for a cohesive set. The provider form is better here because the three callbacks share the ledger and must be installed together.

## The DynamoDB ledger

The hook is only as correct as the reserve operation. A read-modify-write with `get_item` then `put_item` will double-spend under concurrent tool calls (the model can emit several tool calls in one batch). Use a **conditional update** with a guard expression:

```python
def reserve(self, task_id: str, tool_use_id: str, amount: float) -> tuple[bool, float]:
    try:
        resp = self.table.update_item(
            Key={"pk": f"TASK#{task_id}", "sk": "LEDGER"},
            UpdateExpression=(
                "SET reserved = if_not_exists(reserved, :z) + :amt, "
                "    reservations.#tid = :amt"
            ),
            ConditionExpression=(
                "attribute_not_exists(reservations.#tid) AND "
                "spent + reserved + :amt <= :cap"
            ),
            ExpressionAttributeNames={"#tid": tool_use_id},
            ExpressionAttributeValues={
                ":amt": Decimal(str(amount)),
                ":cap": Decimal(str(self.cap)),  # from task record, not chat
                ":z": Decimal("0"),
            },
            ReturnValues="ALL_NEW",
        )
        remaining = self.cap - float(resp["Attributes"]["spent"]) - float(
            resp["Attributes"]["reserved"]
        )
        return True, remaining
    except self.table.meta.client.exceptions.ConditionalCheckFailedException:
        return False, self._remaining(task_id)
```

Key properties:

- **The cap is read from the task record** (`pk=TASK#<id>`), which the backend wrote before the run. Nothing in `invocation_state` can raise it, and the challenge's "only the backend controls the cap" is satisfied structurally.
- **`tool_use_id` is the idempotency key.** Retries (`AfterToolCallEvent.retry`) and duplicate hook fires cannot double-reserve.
- **`spent + reserved + amount <= cap`** is the single expression that implements "cap minus confirmed spends and pending reservations".
- **`ConditionExpression` is what makes it atomic**, so two parallel shipping calls cannot both pass a 0.03 cap.

`settle` moves `reserved` → `spent` on success, and decrements `reserved` on cancellation or failure. Both are idempotent on `tool_use_id`.

## Wiring

```python
agent = Agent(
    model="anthropic.claude-haiku-4-5",
    tools=[get_checkout_context, commit_order, *TOOL_PROFILE["all"]],
    system_prompt=SYSTEM_PROMPT,
    hooks=[BudgetGuard(ledger)],          # or agent.add_hook(...)
    state={"product_id": None},           # agent state, not the cap
)

agent(
    message,
    invocation_state={
        "user_id": user_id,
        "task_id": task_id,               # ledger key
        "user_postal_code": user_config["postal_code"],
        "usage_limits": user_config["usage_limits"],
        # no "cap" here — the hook reads it from the task record
    },
)
```

Note the distinction from the previous design: **the cap is not in `invocation_state`.** `invocation_state` is constructed by your backend, so it would be *possible* to pass the cap there — but keeping it in DynamoDB and having the hook load it closes the door on any future code path that assembles `invocation_state` from less trusted input. `invocation_state` carries identity and configuration; DynamoDB carries the authority.

## What the agent sees when blocked

The `cancel_tool` string becomes the tool's error result. Make it structured so the agent can recover:

```
{"blocked":"budget","tool":"shipping_quotes","required":0.02,"remaining":0.0}
```

This is the evidence the "Insufficient cap" scenario asks for: the trajectory shows the tool call was attempted, the hook blocked it, and **no signature happened**. The evaluator reads `spend_usdc` from the trajectory (only successful paid calls) and `blocked_calls` from the cancelled entries, so the benchmark table can report *"agent tried to exceed the cap and was stopped pre-signature"* without any extra instrumentation.

## Pitfalls worth designing around

- **Hooks are in-process, not a security boundary.** A compromised process can unregister them. For this project that is fine; the real boundary is the KMS key policy (only the payment role can `kms:Sign`). Hooks enforce *policy*, KMS enforces *authority*.
- **`BeforeInvocationEvent.cancel` prevents the run, not a purchase.** It is the right place for the monthly quota, the wrong place for the per-call cap — the cap must be evaluated per tool because that is where the price is known.
- **Batch tool calls.** `BeforeToolCallEvent` fires once per tool call, so two paid tools in one assistant message are two reservations. That is what you want, and the conditional write makes it correct.
- **Ordering.** If you later add other hooks (logging, approval), use the `order` option or the `HookOrder` presets to place the budget check before anything that could incur side effects.
- **Latency.** One DynamoDB conditional write per paid tool call is acceptable (single-digit ms in-region). Do not cache the ledger per invocation across a multi-instance deployment — the conditional write *is* the correctness mechanism.

## Canonical ledger interface (source of truth)

The ledger interface is now specified as code in `packages/shared-python/src/shared_python/ledger.py` (`Ledger` protocol):
- `set_cap(task_id, cap_usdc)` — writes the cap before the run (backend).
- `reserve(task_id, tool_use_id, amount)` → `(ok, remaining)` — conditional, idempotent by `tool_use_id`.
- `settle(task_id, tool_use_id, success, was_cancelled)` — moves reserved → spent or releases.
- `remaining(task_id)` — cap − spent − reserved.

Two implementations satisfy the protocol: `DynamoLedger` (production, `update_item` with `ConditionExpression`) and `InMemoryLedger` (benchmark, `threading.Lock`). The cap **never** comes from `invocation_state`; it is read from the `task-ledger` record by `task_id` (see rule in A.3 of plan 05).
