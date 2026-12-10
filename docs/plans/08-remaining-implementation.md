# `docs/plans/08-remaining-implementation.md`

What remains to be implemented for the repo to match the specs in `docs/plans/05-repo-improvement-plan.md` and in the `README.md`. Each item lists the module, the interfaces to expose, the dependencies, the exit criterion, and how to test it in isolation before integrating.

---

## 1. Current state (reference)

The following already exist and match the docs:

| Module | Files | What it already covers |
|---|---|---|
| `packages/shared-python` | `schemas.py`, `oracle.py`, `ledger.py`, `in_memory_ledger.py`, `profiles.py`, `prompts.py`, `cases.py` | `OrderCommit`, `InvocationState`, `CaseMetadata`, `compute_final_price`, the `Ledger` protocol, `InMemoryLedger`, `PROFILES`, 7 cases, the system prompt |
| `apps/seller-api` | `src/main.py` | `GET /offers`, 3 x402 routes (0.01/0.03/0.02), 402 with `accepts`, pluggable verification |
| `apps/buyer-api` | `agent.py`, `auth.py`, `hooks.py`, `signer.py`, `tools.py` | `BudgetGuard` hook, `CognitoAuthorizer`, KMS signer, `commit_order`/`get_checkout_context`/`clear_product_lock`, agent factory |
| `benchmarks` | `run.py`, `evaluator.py` | Unified `run_case`, 5×N runner, `FinalPriceEvaluator` |
| `docs/adr` | `0001–0004.md` | Four ADRs |

---

## 2. Missing modules (suggested order, decoupled)

### 2.1 `packages/shared-python` — `DynamoLedger` (real, DynamoDB)

**Why it is missing:** only `InMemoryLedger` exists. Spec §C.6 requires both implementations with the same interface, and the cap must be read from the DynamoDB `task-ledger` by `task_id`, never from `invocation_state`.

**Interfaces to expose:**
- `class DynamoLedger(Ledger)` with `set_cap`, `reserve`, `settle`, `remaining` identical to the protocol.
- `set_cap(task_id, cap_usdc)`: `put_item` with `pk=TASK#<task_id>`, attributes `cap_usdc`, `spent_usdc`, `reserved_usdc`, `reservations` (a map of `tool_use_id` → amount).
- `reserve(task_id, tool_use_id, amount)`: `update_item` with a `ConditionExpression` `spent_usdc + reserved_usdc + :amt <= :cap` and `attribute_not_exists(reservations.#tid)`, or an update of the reservations map. Returns `(ok, remaining)`.
- `settle(task_id, tool_use_id, success, was_cancelled)`: removes the reservation; if successful, adds to `spent_usdc`; otherwise, only releases the reservation. Idempotent on `tool_use_id`.
- `remaining(task_id)`: `cap_usdc - spent_usdc - reserved_usdc`.

**Dependencies:** `boto3`, the `task-ledger` table (name via the `DYNAMODB_TASK_LEDGER_TABLE` env var).

**Exit criterion:** the unit tests pass with `moto` mocking DynamoDB; `reserve` concurrency is serialized by the `ConditionExpression`; `settle` is idempotent.

**How to test it in isolation:** `pytest packages/shared-python/tests/test_dynamo_ledger.py` with `moto.mock_aws`, no real AWS, no credentials.

---

### 2.2 `apps/buyer-api` — FastAPI app and task routes

**Why it is missing:** there is no `main.py` and no routes. The challenge access test (401 without a token, 202 with an invitation, task running) cannot run.

**Interfaces to expose:**
- `POST /tasks` (Cognito-protected): receives `postal_code`, `shipping_method`, `customer_profile`, `task_cap_usdc`; creates a record in `task-ledger` with the cap; returns `task_id` (202). No token → 401.
- `PATCH /tasks/{task_id}/cap` (Cognito-protected): updates the task cap in the `task-ledger` (only the backend controls the cap).
- `POST /tasks/{task_id}/run` (Cognito-protected): builds the `InvocationState` (postal code/shipping from the DynamoDB `user-settings` or from the request), injects it into the agent, runs a `run_case`-like flow with `BudgetGuard` + ledger, returns the result and `spend_usdc`.
- `GET /offers` proxy (optional, no auth): forwards to the seller-api.

**Dependencies:** `fastapi`, `uvicorn`, `boto3` (DynamoDB `user-settings` + `task-ledger`), `desafio-shared-python`, `desafio-sim-data`, the buyer-api hooks/signer/agent.

**Exit criterion:** `scripts/smoke_test.py` passes: (a) `POST /tasks` without a token → 401; (b) with a guest token → 202; (c) `GET /offers` → 3 routes with prices.

**Open decision (to reconcile with plan 10):** plan 10 exposes the flow by session (`POST /sessions`, `POST /sessions/:id/messages`, `GET /sessions/:id/trace`), while this plan exposes tasks (`POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`). Both cover the same surface (the Cognito-gated "route that initiates a task", 401 without a token, purchase trace) with different resource names. Choose a single contract before implementing `apps/buyer-api/main.py`.

**How to test it in isolation:** `pytest apps/buyer-api/tests/test_api.py` with `TestClient` (FastAPI) and `CognitoAuthorizer` with a fake `verify_fn`; the ledger with `InMemoryLedger` (no AWS needed).

---

### 2.3 `apps/buyer-api` — paid tools with an x402 client

**Why it is missing:** `PROFILES` are all empty `[]` in `profiles.py`. The agent cannot call the 3 paid tools or interact with the seller via x402.

**Interfaces to expose:**
- `aggregator_coupons(tool_context, product_id, limit)` → calls `GET /agregador/cupons` on the seller with `X-PAYMENT`.
- `store_applicable_coupons(tool_context, store, cart, customer_profile)` → calls `POST /loja/cupons/aplicaveis`.
- `shipping_quotes(tool_context, store, postal_code, cart)` → calls `POST /entregas/cotacoes`.
- Each one: reads the published price from `TOOL_PRICES_USDC`, requests a reservation from the `BudgetGuard` (via the hook), receives a 402 `accepts` from the seller, `Signer.verify_accepts` compares `amount/asset/network/recipient`, `KMS.sign`, sends `X-PAYMENT`, returns the resource.

**Dependencies:** `x402`, `boto3` (KMS), `httpx` or `requests` (to call the seller), `SELLER_API_BASE_URL` via env.

**Exit criterion:** each paid tool is invokable with a mocked seller; `price_mismatch` is raised when `accepts` diverges; the reservation is released if the payment fails.

**How to test it in isolation:** `pytest apps/buyer-api/tests/test_paid_tools.py` with `httpx.MockTransport` or `responses` mocking the seller; `Signer` with a fake `kms_client`; an in-memory ledger.

---

### 2.4 `apps/web` — real implementation (chat, login, `Opções avançadas` (Advanced options))

**Why it is missing:** `App.tsx` is a placeholder. There is no chat, no Cognito login, no sidebar with per-store `first_purchase` checkboxes, and no injection into `invocation_state`.

**Interfaces to expose:**
- Login page via the Cognito Hosted UI (no public signup).
- Chat: send a message, see the agent's reply, see the task's total `spend_usdc`.
- "Opções avançadas" (Advanced options): define `task_cap_usdc` (0 disables purchases), `postal_code`, `shipping_method` (pickup/standard/express).
- Sidebar: per-store `first_purchase` checkboxes (`china_store`, `libre_store`, `mara_stores`); written to the DynamoDB `user-settings` via the buyer-api; injected into `invocation_state.customer_profile` on each chat call.
- **The full session/pre-flight/task/result flow** (state machine, `input_required`, `begin_task`, `commit_result`, widget, trace) is specified in `docs/plans/10-session-task-result-flow-plan.md`. The web UI implements that flow; the routes contract (`POST /sessions` vs `POST /tasks`) needs to be reconciled before implementation — see the open decision below.

**Dependencies:** `vite`, `react`, `amazon-cognito-identity-js`, `axios`, the buyer-api URL via env.

**Exit criterion:** a logged-in user starts a task, sees the commit and the spend; the sidebar persists the profile; an unauthenticated buyer cannot access the task routes.

**How to test it in isolation:** `npm run build` in `apps/web`; component tests with Vitest/React Testing Library (when added); the build does not depend on AWS.

---

### 2.5 `infra` — real CDK stacks

**Why it is missing:** `main.ts` is a placeholder. There is no ECS Fargate, ALB, API Gateway with a Cognito authorizer, Cognito user pool, DynamoDB tables, KMS key, or Secrets Manager.

**Interfaces to expose (stacks):**
- `SellerApiStack`: ECS Fargate (or Lambda + API Gateway) for `apps/seller-api`, public, no Cognito.
- `BuyerApiStack`: ECS Fargate + ALB + API Gateway with a Cognito authorizer on `POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`.
- `WebStack`: S3 + CloudFront for `apps/web`.
- `CognitoStack`: User Pool with `admin_create_user_only = true` (no public signup).
- `DynamoDBStack`: the `user-settings` (pk `user_id`) and `task-ledger` (pk `task_id`) tables.
- `KMSStack`: asymmetric key `ECC_SECG_P256K1`, `SIGN_VERIFY`; the key policy allows `kms:Sign` only to the `buyer-payment` role.
- `SecretsManagerStack`: `SELLER_ADDRESS`, facilitator API key, CDP credentials (never in env vars or Git).

**Dependencies:** `aws-cdk-lib`, `constructs`, `typescript`.

**Exit criterion:** `npx cdk deploy --all` from a clean clone brings up a working stack; `cdk synth` does not fail; the outputs include the seller-api and buyer-api URLs.

**How to test it in isolation:** `cd infra && npx cdk synth` (no deploy, no credentials); template validation with `cdk diff` against empty.

---

### 2.6 `scripts` — `bootstrap_cognito.py` and `smoke_test.py`

**Why it is missing:** cited in the README §D.3 and in plan 05 §F step 8, but they do not exist.

**Interfaces to expose:**
- `scripts/bootstrap_cognito.py --email <email>`: creates an invited user in Cognito (`admin_create_user`), prints the invitation link/token.
- `scripts/smoke_test.py`: (a) `POST /tasks` without a token → 401; (b) with a guest token → 202; (c) `GET /offers` → 3 routes with prices.

**Dependencies:** `boto3` (Cognito), `requests`/`httpx` (HTTP), env with URLs and Cognito IDs.

**Exit criterion:** the grader can follow the README flow from a clean clone until the smoke test passes.

**How to test it in isolation:** run it against an already deployed stack; does `smoke_test.py` use `InMemoryLedger`? No — it tests the real API, so it requires a stack. It can be run with `--base-url` to point at localhost in contract tests.

---

### 2.7 `docs/plans/06-economic-viability.md`

**Why it is missing:** referenced by the README and by plan 05 §G, but it does not exist. Required for the challenge's technical delivery.

**Required content:** a simulation of an endpoint on Base Mainnet; two monthly volumes; revenue, costs, result, and break-even price per query; separate the seller's costs (settlement, AWS, data) from the buyer's costs (queries, inference, custody); cite sources, region, and hypotheses.

---

### 2.8 Lock files and root workspaces

**Why it is missing:** §E requires two committed lock files (`uv.lock` or the `pip-compile` output, `package-lock.json`). Currently `.gitignore` ignores `package-lock.json` and there is no `uv.lock`. The root `pyproject.toml` lists `workspaces` only for `packages/`, not for `apps/`.

**Actions:**
- Generate `uv.lock` (or `requirements.lock`) and commit it.
- Generate `package-lock.json` and commit it (remove it from `.gitignore` or make an exception).
- Adjust the root `pyproject.toml` to include the app workspaces, if applicable.
- `scripts/lock.sh` already exists; it just needs to be run and the files committed.

---

## 3. Global exit criterion

The repo now passes the challenge's "Technical delivery" checklist:

1. Clonable environment, `.env.example`, manual `cdk deploy --all`.
2. 3 paid routes returning 402 with `accepts`; the buyer pays on Base Sepolia.
3. `POST /tasks` without a token → 401; with an invitation → 202.
4. `BudgetGuard` blocks paid calls when the cap runs out; atomic ledger.
5. Economic viability in `docs/plans/06-economic-viability.md`.

---

## 4. Isolation principle (before integrating)

Each module above must be testable **in isolation**, without depending on all the others being ready:

- `shared-python`: only `pytest`, `moto` (for `DynamoLedger`).
- `seller-api`: `TestClient` or `httpx` with a mocked payment verification.
- `buyer-api` hooks/signer/tools: `InMemoryLedger`, a fake `kms_client`, a fake `verify_fn`.
- `buyer-api` API: `TestClient` + `InMemoryLedger` + `CognitoAuthorizer` with a fake `verify_fn`.
- `web`: `npm run build`, component tests with a mocked API.
- `infra`: `cdk synth` only.

This makes it possible to catch interface errors (schemas, signatures, Strands event names, the `accepts` shape) early, module by module.
