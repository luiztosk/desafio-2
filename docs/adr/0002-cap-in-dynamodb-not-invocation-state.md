# ADR 0002 — Spend cap in DynamoDB (task-ledger), never in invocation_state

**Status:** Accepted
**Context:** Plan 02 possibly injected the cap into
`invocation_state`. Since `invocation_state` is assembled by the backend from
chat/user input, that would allow raising the cap via the model,
violating the requirement "only the backend controls the cap".
**Decision:** The cap is written by the backend in the DynamoDB `task-ledger` record
(`pk=TASK#<task_id>`) **before** execution. The `BudgetGuard` hook (`BeforeToolCallEvent`)
loads the cap by `task_id` (`apps/buyer-api/src/buyer_api/hooks.py`).
`invocation_state` carries only identity and configuration
(`user_id`, `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`,
`usage_limits`). Never the cap.
**Consequences:**
- The cap is unchangeable from chat/model args.
- The hook needs `task_id` in `invocation_state` (guaranteed by
  `InvocationState`, `schemas.py`).
- Reservations use `ConditionExpression` (`spent + reserved + amt <= cap`) to
  avoid double-spend in parallel calls.
