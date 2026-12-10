# `docs/plans/09-test-plan.md`

A plan exclusively about tests. The goal is to run **each module in isolation**, testing its interfaces and contracts, before integrating them all. This isolates individual errors (schemas, signatures, the `accepts` shape, Strands events, `ConditionExpression`) instead of debugging an entire stack.

---

## 1. Philosophy

- **Unit first:** each module has its own tests, without depending on other modules being ready.
- **Mocks instead of real AWS:** `moto` for DynamoDB, fake `verify_fn`/`kms_client` for Cognito/KMS, mocked `httpx`/`responses` for the seller. No unit test requires AWS credentials.
- **Explicit contracts:** pydantic validates the schemas (`OrderCommit`, `InvocationState`, `CaseMetadata`, the `accepts` output). If an interface changes, the test breaks immediately in the module that owns it.
- **Layers:** unit (isolated) → contract (two modules with stubs) → integration (two real modules) → e2e (deployed stack). Only the e2e layer needs AWS.

---

## 2. Test directory structure

```
tests/                  # e2e (requires a deployed stack)
  test_access.py        # 401 without a token, 202 with an invitation
  test_x402_happy.py    # full payment flow
packages/
  shared-python/
    tests/
      test_schemas.py          # pydantic validation, rejects unknown keys
      test_oracle.py           # compute_final_price with known inputs
      test_ledger_inmemory.py  # reserve/settle/idempotence/remaining
      test_ledger_dynamo.py    # with moto (mocked DynamoDB)
      test_profiles.py         # well-formed PROFILES
      test_cases.py            # CaseMetadata validation, 7 mapped cases
  sim-data/
    tests/
      test_catalog.py
      test_coupons.py
      test_shipping.py
apps/
  seller-api/
    tests/
      test_offers.py           # GET /offers returns 3 routes + prices
      test_402_response.py     # 402 with accepts, correct shape
      test_payment_verify.py   # pluggable verification (default accepts non-empty)
  buyer-api/
    tests/
      test_hooks.py            # BudgetGuard: quota, reserve, blocking, settle/release
      test_signer.py           # verify_accepts, price_mismatch, amount/asset/network/recipient
      test_tools.py            # commit_order, get_checkout_context, clear_product_lock
      test_agent.py            # build_agent, invocation_state_for
      test_api.py              # TestClient: POST /tasks 401/202, PATCH cap, POST /run
      test_paid_tools.py       # paid tools with a mocked seller
  web/
    tests/                     # React components with Vitest/RTL (when there is a UI)
infra/
    # no unit test; validated with `cdk synth`
scripts/
    tests/
      test_smoke.py            # smoke_test with --base-url localhost (no real stack)
```

---

## 3. Tests per module (detailed)

### 3.1 `packages/shared-python`

**`test_schemas.py`**
- `OrderCommit` accepts `store`, `product_id`, `coupon_code` (optional); rejects `shipping_method`, `postal_code`, price fields.
- `InvocationState` requires `user_id`, `task_id`; accepts `user_postal_code`, `shipping_method`, `customer_profile`, `usage_limits`.
- `CaseMetadata` rejects unknown keys (`model_validator`); `decision_driver` is limited to the 5 values.
- `RunResult` requires all the `run_case` output fields.

**`test_oracle.py`**
- `compute_final_price` with a known catalog:
  - `fone-xyz` (BRL 200.00) without a coupon, pickup → 200.00.
  - `fone-xyz` + `PRIMEIRA30` at `libre_store` with `first_purchase: ["libre_store"]` → 180.00.
  - `fone-xyz` + `PRIMEIRA30` without first_purchase → the discount does not apply → 200.00.
  - `libre_store` standard → +8.00 in shipping.
  - `mara_stores` standard with a BRL 200 product → free shipping (≥ BRL 150).
- `coupon_applies` validates store, `first_purchase_only`, `min_total`.
- `cart_weight` returns the product's weight.

**`test_ledger_inmemory.py`**
- `reserve` within the cap returns `(True, remaining)`.
- `reserve` exceeding the cap returns `(False, remaining)`.
- Idempotence: the same `tool_use_id` reserves only once.
- `settle(success=True)` adds to `spent_usdc` and releases the reservation.
- `settle(success=False)` releases the reservation without charging.
- `settle` is idempotent: calling it twice with the same `tool_use_id` does not duplicate.
- `remaining = cap - spent - reserved`.
- Simulated concurrency with `threading.Lock`.

**`test_ledger_dynamo.py`** (with `moto.mock_aws`)
- Creates the `task-ledger` table with pk `task_id`.
- `set_cap` writes an item; `reserve` uses a `ConditionExpression` `spent + reserved + :amt <= :cap`.
- Two concurrent reservations that together exceed the cap: one is rejected.
- `settle` is idempotent.
- `remaining` reflects the state after settle.

**`test_profiles.py`**
- `PROFILES` has the 5 keys (`public_only`, `plus_aggregator`, `plus_applicable`, `plus_shipping`, `all`).
- Each profile is a list (empty or with callables).

**`test_cases.py`**
- The 7 cases in `CASES` load with valid `CaseMetadata`.
- `store_scenario` is one of the 3 values from plan 01 (`01-flow-and-assumptions.md`).
- `decision_driver` is one of the 5 closed values.
- `EXPECTED_COMMITS` has a commit for each case.

### 3.2 `packages/sim-data`

- `CATALOG`, `COUPON_DB`, `STORE_PROFILES`, `SHIPPING_TABLE`, `POSTAL_CODE_DISTANCE_KM` load and have the expected keys.
- Prices and weights consistent with the oracle (`packages/shared-python`).

### 3.3 `apps/seller-api`

**`test_offers.py`**
- `GET /offers` returns 200 with 3 routes, prices 0.01/0.03/0.02, `currency=USDC`, `network=eip155:8453`, `seller`.

**`test_402_response.py`**
- A paid call without `X-PAYMENT` returns 402.
- The 402 body has `x402_version=2`, `error="Payment required"`, `accepts` with `scheme=exact`, `network`, `asset=USDC`, `amount`, `pay_to`.
- A paid call with a valid `X-PAYMENT` (default verification) returns the resource.

**`test_payment_verify.py`**
- The default `PaymentVerifier` accepts a non-empty payload; rejects `None`/empty.
- A custom `verify_fn` can be injected to test refusal.

### 3.4 `apps/buyer-api`

**`test_hooks.py`** (`BudgetGuard`)
- `check_quota` cancels when `remaining_credits <= 0`.
- `check_and_reserve` reserves the published price for paid tools; ignores free tools.
- `check_and_reserve` cancels when the ledger returns `ok=False` (cap exhausted).
- `settle_or_release` calls `settle(success=True)` when the call ends without an exception and was not cancelled.
- `settle_or_release` calls `settle(success=False, was_cancelled=True)` when `duration is None` (cancelled).
- The cap is never read from `invocation_state` or chat args; always from the ledger by `task_id`.

**`test_signer.py`** (`Signer`)
- `verify_accepts` accepts when `amount/asset/network/payTo` match the reserved values and the config.
- `verify_accepts` raises `PriceMismatchError` when `amount` diverges (price drift).
- `verify_accepts` raises `PriceMismatchError` when `asset != USDC`.
- `verify_accepts` raises `PriceMismatchError` when `network != eip155:8453`.
- `verify_accepts` raises `PriceMismatchError` when `payTo != SELLER_ADDRESS`.
- `sign_payment_payload` with a fake `kms_client` returns a hex signature; does not call real AWS.
- `build_x402_header` chains `verify_accepts` → payload assembly → signing.

**`test_tools.py`**
- `get_checkout_context` reads `postal_code`, `shipping_method`, `customer_profile` from `invocation_state`; does not write.
- `get_checkout_context` returns an error when `postal_code` is None.
- `commit_order` writes `product_id`, `locked_store`, `coupon_code` to `agent.state`; does not write prices or shipping.
- `clear_product_lock` zeroes the three fields.

**`test_agent.py`**
- `build_agent` builds an `Agent` with `get_checkout_context`, `commit_order`, `clear_product_lock`, a tools profile, `SYSTEM_PROMPT`, `BudgetGuard(ledger)`.
- `invocation_state_for` produces a dict compatible with `InvocationState` (keys: `user_id`, `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`, `usage_limits`).

**`test_api.py`** (FastAPI `TestClient`, no AWS)
- `POST /tasks` without `Authorization` → 401.
- `POST /tasks` with an invalid token → 401.
- `POST /tasks` with a fake `verify_fn` (accepts any token) → 202 and returns `task_id`.
- `PATCH /tasks/{id}/cap` updates the cap in the ledger (in memory).
- `POST /tasks/{id}/run` runs the agent with an `invocation_state` built from claims + request.

**`test_paid_tools.py`**
- A paid tool calls the seller via `httpx.MockTransport` (or `responses`).
- When the seller returns 402, the tool extracts `accepts`, calls `Signer.verify_accepts`, signs with a fake KMS, and sends `X-PAYMENT`.
- When `accepts` diverges from the published price, the tool raises `PriceMismatchError` and does not pay.
- When the payment succeeds, the tool returns the resource (coupons, subtotal, shipping options).
- A reservation is made before the call and released/settled afterward (via the hook).

### 3.5 `apps/web`

- `npm run build` does not fail (TypeScript compiles).
- When there are components: tests with Vitest + React Testing Library mocking API calls (`axios` with `MockAdapter`).
- Login via the Cognito Hosted UI is tested only at the e2e layer.

### 3.6 `infra`

- `cd infra && npx cdk synth` does not fail (validates the CDK template without a deploy, without credentials).
- `cdk diff` against an empty state produces the expected output (not an automated test, but a validation step).

### 3.7 `scripts`

**`test_smoke.py`**
- `smoke_test.py` accepts `--base-url` to point at `localhost` in contract tests.
- (a) `POST /tasks` without a token → 401.
- (b) `POST /tasks` with a valid fake token → 202.
- (c) `GET /offers` → 3 routes with prices.
- Does not require a real stack when run with a local mock.

---

## 4. How to run in isolation

Each module can be tested without the others:

```bash
# shared-python (pytest + moto only)
cd packages/shared-python && pytest

# sim-data
cd packages/sim-data && pytest

# seller-api (pytest only, without the seller running)
cd apps/seller-api && pytest

# buyer-api (InMemoryLedger, fake Cognito/KMS, mocked seller)
cd apps/buyer-api && pytest

# web
cd apps/web && npm run build   # and npm test when there are component tests

# infra (no AWS required)
cd infra && npx cdk synth

# scripts (with --base-url localhost for contract)
python scripts/smoke_test.py --base-url http://localhost:8000
```

At the root, there is no single `pytest` that runs everything at once because the modules have separate environments (Python vs Node). Each `pytest` is independent.

---

## 5. Contracts tested between modules (contract layer)

When two modules are ready, test the interface between them with stubs:

| Contract | Module A | Module B | Test |
|---|---|---|---|
| `InvocationState` shape | `shared-python` | `buyer-api` | `invocation_state_for` produces a dict valid for `InvocationState(**dict)` |
| `Ledger` protocol | `shared-python` | `buyer-api` hooks | `BudgetGuard` works with `InMemoryLedger` and with `DynamoLedger` (moto) |
| Published price vs `accepts` | `seller-api` (`/offers`) | `buyer-api` signer | `TOOL_PRICES_USDC` matches the `amount` in the seller's `accepts` |
| `OrderCommit` without prices | `buyer-api` tools | `shared-python` oracle | `commit_order` does not include price/shipping; `compute_final_price` calculates afterward |
| Cases mapped to stores | `shared-python` cases | plan 01 (`01-flow-and-assumptions.md`) | each `store_scenario` exists in `STORE_PROFILES` |

---

## 6. Pass criteria

- All unit tests pass without AWS credentials and without a deployed stack.
- No unit test imports modules that do not exist yet (avoid premature coupling).
- Any change to a schema (`OrderCommit`, `InvocationState`, `CaseMetadata`) breaks the corresponding test in the same module — it does not require running benchmarks or e2e to discover.
- The contract smoke test (`test_smoke.py` with `--base-url localhost`) passes against a local buyer-api with `InMemoryLedger` and a fake `CognitoAuthorizer`. The `scripts/smoke_test.py` and `scripts/bootstrap_cognito.py` scripts referenced here are planned in `docs/plans/08-remaining-implementation.md` §2.6 and do not yet exist in the repo.

---

## 7. What this plan does NOT cover

- e2e tests against real AWS (requires a manual `cdk deploy --all`, credentials, KMS, the CDP facilitator, Base Sepolia). They live in `tests/` and run only after full integration.
- Performance/load tests.
- Web UI tests beyond the build and (when they exist) isolated components.
