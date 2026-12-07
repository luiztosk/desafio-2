# ADR 0002 — Teto de gasto no DynamoDB (task-ledger), nunca em invocation_state

**Status:** Aceito
**Contexto:** O plano 02 injetava possivelmente o teto (cap) em
`invocation_state`. Como `invocation_state` é montado pelo backend a partir de
entrada do chat/usuário, isso permitiria elevar o teto por via do modelo,
violando o requisito "só o backend controla o teto".
**Decisão:** O cap é gravado pelo backend no registro `task-ledger` do DynamoDB
(`pk=TASK#<task_id>`) **antes** da execução. O hook `BudgetGuard` (`BeforeToolCallEvent`)
carrega o cap pelo `task_id` (`apps/buyer-api/src/buyer_api/hooks.py`).
`invocation_state` carrega apenas identidade e configuração
(`user_id`, `task_id`, `user_cep`, `shipping_method`, `customer_profile`,
`usage_limits`). Nunca o cap.
**Consequências:**
- O teto é inalterável a partir de chat/args do modelo.
- O hook precisa de `task_id` em `invocation_state` (garantido por
  `InvocationState`, `schemas.py`).
- Reservas usam `ConditionExpression` (`spent + reserved + amt <= cap`) para
  evitar double-spend em chamadas paralelas.
