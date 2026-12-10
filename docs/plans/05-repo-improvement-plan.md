# `docs/plans/05-repo-improvement-plan.md`

Consolidated resolution of the analysis report. Every conflict and gap from the report is resolved here against the decisions made across the planning conversation. Sections A and B are the audit trail; C–G are the operational spec the repo should follow from now on. Where this document disagrees with an earlier plan, **this document wins**.

---

## A. Conflict resolutions

The report flagged five internal contradictions. Each is resolved below with a one-line rule and a pointer to the canonical section.

### A.1 — Two `run_case` functions (report §3.1)

**Rule:** there is one `run_case`, defined in §C.7. It returns `{output, trajectory, invocation_state, agent_state, commits, spend_usdc, blocked_calls}`. The versions in plans 02 and 04 are superseded. The `invocation_state` and `agent_state` keys are mandatory because the checkout oracle needs both (shipping input lives in `invocation_state`, product lock lives in `agent_state`).

### A.2 — Postal code source of truth (report §3.2)

**Rule:** Postal code (CEP) has exactly **one source of truth — DynamoDB `user-settings`**. The user enters the postal code in the UI form; the backend writes it to DynamoDB in the same request that handles the form submission. Every subsequent chat message re-reads DynamoDB and injects `user_postal_code` into `invocation_state`. `customer_profile` (e.g. `{"first_purchase": ["libre_store"]}`) follows the same path: stored in `user-settings`, read fresh on each chat call, injected into `invocation_state.customer_profile` — never written to `agent.state`. The form and the side-menu checkboxes are *input paths*, not *storage locations*. The postal code is **never** written to `agent.state` (otherwise it becomes part of the session snapshot and can drift from DynamoDB).

### A.3 — Quota source tension (report §3.3)

**Rule (memorize):**

| Limit | Lives in | Read by | Not in |
|---|---|---|---|
| Platform quota (`remaining_credits`) | DynamoDB `user-settings` | `BeforeInvocationEvent` via `invocation_state["usage_limits"]` | — |
| Task spend cap (USDC) | DynamoDB `task-ledger` record, written by backend **before** run | `BeforeToolCallEvent` hook, **fetched by key `task_id`** | `invocation_state` (deliberately — see §C.6) |
| 402 terms (amount, asset, network, recipient) | The seller's live HTTP 402 response | x402 signer, **after** the 402 response, **before** `kms:Sign` | — |

`invocation_state` carries identity and configuration (`user_id`, `task_id`, `user_postal_code`, `usage_limits`). It never carries the spend cap. The cap is loaded by the hook from DynamoDB using `task_id`. This is the single structural guarantee that satisfies the challenge's "only the backend controls the cap".

### A.4 — `show_result` vs `commit_order` (report §3.4)

**Rule:** the commit tool is named **`commit_order`**. The name `show_result` is retired. `commit_order` accepts `OrderCommit` (schema in §C.2), which contains **no price fields and no shipping field**. It commits only agent-owned decisions: `store`, `product_id`, `coupon_code`. Prices are computed by the checkout oracle (§C.5) from `OrderCommit + invocation_state`. This resolves the "does the agent report prices?" ambiguity from plan 04 in favor of "no".

### A.5 — Static `TOOL_PRICES_USDC` vs live 402 `accepts` (report §3.5)

**Rule:** the two operate in sequence, and this is intentional.

1. **`TOOL_PRICES_USDC`** is the *published* price from the seller's free `GET /offers` (`list_offers`) endpoint. It is the number the `BudgetGuard` reserves **before** the call.
2. **The 402 `accepts` payload** is the *live* price the seller is demanding **right now**. The x402 signer compares it field-by-field with the reserved amount and the seller's known configuration:
   - `amount == TOOL_PRICES_USDC[tool_name]` (or the call is aborted; log `price_mismatch`)
   - `asset == USDC`, `network == Base Sepolia`, `recipient == SELLER_ADDRESS` (from config)
3. If the live 402 disagrees with the published price, the signer **does not sign**, the reservation is released, and the tool returns an error the agent can see. The reservation ledger is never charged for a mismatched call.

This gives you the challenge's three guarantees simultaneously: the published catalog is the source of the *plan*, the live 402 is the source of the *payment*, and the signer is the boundary that enforces agreement. It also produces a clean benchmark column: `price_mismatch_count`, which should be zero in normal operation and non-zero only when you deliberately test price drift.

---

## B. Gap resolutions

Numbered to match the report. Each item names the artifact that closes it.

### B.1 — Paid-tool input/output schemas (critical)

Defined in **§C.4**. Three tools, exact schemas, no ambiguity.

### B.2 — `run_case` signature (critical)

Resolved by §A.1. Implementation in **§C.7**.

### B.3 — Benchmark runner doesn't wire the ledger or hooks (critical)

The benchmark `Agent` **must** be constructed with the same `BudgetGuard(ledger)` hook used in production. The runner constructs a fresh `InMemoryLedger` per profile (same interface as `DynamoLedger`, see §C.6) with `cap` from `case.metadata.task_cap`. A `task_id` is generated per `(case, profile)` and stored in `case.metadata` for the run. Without this, the "Insufficient cap" scenario cannot be produced in the benchmark, and the KPI `spend_usdc` is fiction. Implementation in **§C.8**.

### B.4 — `invocation_state` seeding is incomplete (critical)

`invocation_state` in both production and benchmark includes `task_id`. The plan-02 example that omits it is superseded. Every call site that builds `invocation_state` **must** include: `user_id`, `task_id`, `user_postal_code`, `shipping_method`, `customer_profile`, `usage_limits`. A `pydantic` model `InvocationState` (§C.3) makes the contract enforceable at runtime.

### B.5 — `PROFILES` and `SYSTEM_PROMPT` undefined (critical)

Defined in **§C.9** (profiles) and **§C.10** (system prompt). Both are single-sourced in `packages/shared/` so the benchmark and the buyer API import the same objects; there is no second copy.

### B.6 — No benchmark cases mapped to plan-01 stores (important)

Resolved by **§C.11**. Each `Case.metadata["store_scenario"]` names one of the three real store profiles (`china_libre_mara`, `libre_store`, `mara_stores`) from plan 01. Generic "Store A/B" cases are retained only as smoke tests, not as benchmark cases.

### B.7 — `Case.metadata` schema not enumerated (important)

Defined in **§C.11**. `metadata` is a typed `CaseMetadata` model with a closed set of `decision_driver` values. Unknown keys are rejected at case load.

### B.8 — `avg_final_price` uses ground truth (important)

Resolved by **§C.8**. `avg_final_price` is computed as `mean(compute_final_price(c.last_commit, c.invocation_state) for c in results)`. The ground-truth price is a *separate* column (`avg_expected_price`), used only for the diff. The KPI is the agent's committed order cost, not the optimum.

### B.9 — Postal-code-to-shipping formula missing (important)

Defined in **§C.5**. Shipping is `cost(store, method, postal_code, cart_weight_kg)`. A small lookup table covers the three plan-01 stores; distance is derived from a precomputed postal-code-origin table (no live API in the benchmark). This is a **simulated** cost model, which is permitted by the challenge ("business data may be fictional").

### B.10 — Seller side not planned (critical)

Planned in **§C.12**. The seller API is a first-class deployable (`apps/seller-api`) with three x402 routes and one free `/offers` route. It is implemented and tested against Base Sepolia **before** the buyer agent is written (see §G).

### B.11 — No repo/AWS setup plan (critical)

**§D** (repo layout) and **§E** (AWS). CDK, manual deploy from terminal, no CI/CD deploy step. `README.md` at the repo root carries clone → test → deploy instructions.

### B.12 — Plan 01 fork section cut off (important)

Completed in **§C.13**. The fork is: "user names a specific store → skip `agregador/cupons` (0.01) and go straight to `loja/cupons/aplicaveis` + `entregas/cotacoes` for that store; if the user says 'pickup', skip `entregas/cotacoes` entirely (0.02 saved)." This is the branch the benchmark uses to demonstrate the "Sufficient free data" scenario.

### B.13 — No pinned dependency versions (important)

**§F**. `pyproject.toml` for Python, `package.json` for TypeScript, both with exact pins. A `scripts/lock.sh` regenerates both lock files and is run manually before tagging a release.

### B.14 — Oracle → evaluator link not explicit (nice-to-have)

One sentence, added to **§C.5**: "`FinalPriceEvaluator` is the operational instance of the test-oracle concept in `docs/references/test-oracles.md`: the oracle is `compute_final_price(commit, invocation_state)`, and the evaluator compares the observed and expected outputs produced by that oracle."

### B.15 — ADRs directory (nice-to-have)

**§G.1** lists four ADRs to write. They are cheap and close the "why" loop for a reviewer.

---

## C. Canonical specifications

These are the **single sources of truth**. Any code that contradicts a spec here is a bug.

### C.1 — Directory layout (single monorepo)

```
repo/
├── apps/
│   ├── seller-api/            # FastAPI: 3 x402 routes + free /offers
│   ├── buyer-api/             # FastAPI: Cognito-protected task API + agent + x402 client
│   └── web/                   # Vite + React: chat UI, Cognito login, advanced options
├── packages/
│   ├── shared-python/         # OrderCommit, InvocationState, CaseMetadata, oracle, ledger iface
│   └── sim-data/              # store profiles, product catalog, coupon DB, postal-code→distance table
├── infra/                     # AWS CDK (TypeScript), deployed manually
├── benchmarks/                # profiles.py, cases/, run.py, evaluator.py
├── tests/                     # cross-app e2e (Cognito 401, x402 happy path)
├── docs/
│   ├── plans/                 # this file + 01–04
│   ├── adr/                   # ADRs
│   └── references/            # test-oracles.md
├── README.md                  # clone → test → deploy
├── pyproject.toml             # pinned Python deps (root workspace)
└── package.json               # pinned Node deps (workspace root)
```

A single `README.md`, a single `pyproject.toml` at the root using a workspace, and a single `package.json` with workspaces. Two lock files, both committed. This satisfies the challenge's "single repository" requirement and closes gap #11.

### C.2 — `OrderCommit` (canonical)

```python
from typing import Literal
from pydantic import BaseModel, Field

class OrderCommit(BaseModel):
    store: str = Field(description="Store name, exactly as in the catalog")
    product_id: str = Field(description="Product SKU from the catalog")
    coupon_code: str | None = Field(
        default=None,
        description="Coupon code confirmed to apply to this cart, or null",
    )
    # Deliberately absent:
    #   shipping_method  -> user-owned, in invocation_state
    #   postal_code      -> user-owned, in invocation_state
    #   price fields     -> system-owned, computed by the checkout oracle
```

The `@tool commit_order(commit: OrderCommit)` wrapper is the only agent-facing way to commit. Trajectory extraction (§C.7) reads the **last** `commit_order` call.

### C.3 — `InvocationState` and `CaseMetadata` (canonical)

```python
class InvocationState(BaseModel):
    user_id: str
    task_id: str
    user_postal_code: str | None
    shipping_method: Literal["pickup", "standard", "express"] | None
    customer_profile: dict   # {"first_purchase": ["libre_store"]}
    usage_limits: dict[str, int]   # {"remaining_credits": int}

class CaseMetadata(BaseModel):
    store_scenario: Literal["china_libre_mara", "libre_store", "mara_stores"]
    postal_code: str | None
    shipping_method: Literal["pickup", "standard", "express"]
    customer_profile: dict         # {"first_purchase": ["TiendaLibre"]}
    task_cap_usdc: float           # cap for this case (usually 0.05 or 0.03)
    decision_driver: Literal["price", "coupon", "shipping", "tie", "free_sufficient"]
    notes: str | None = None
```

`InvocationState` is constructed by the backend and validated on every chat call. `CaseMetadata` is validated at benchmark load; unknown keys fail fast.

### C.4 — Paid tool schemas (closes gap #1)

All three follow the same shape: `@tool(context=True)` with `ToolContext` injection, prices read from `TOOL_PRICES_USDC`, x402 signer called after the 402 response.

#### C.4.1 — `aggregator_coupons` (0.01 USDC, `GET /agregador/cupons`)

```python
class AggregatorCouponsInput(BaseModel):
    product_id: str
    limit: int = 20

class PublicCoupon(BaseModel):
    store: str
    code: str
    discount_pct: float
    valid_until: str          # ISO date
    first_purchase_only: bool

class AggregatorCouponsOutput(BaseModel):
    coupons: list[PublicCoupon]
```

Purpose: compare across stores before choosing. Public rules only.

#### C.4.2 — `store_applicable_coupons` (0.03 USDC, `POST /loja/cupons/aplicaveis`)

```python
class CartItem(BaseModel):
    product_id: str
    qty: int

class ApplicableCouponsInput(BaseModel):
    store: str
    cart: list[CartItem]
    customer_profile: dict

class ApplicableCouponsOutput(BaseModel):
    best_coupon: str | None
    subtotal_after_discount: float   # BRL
    rules_applied: list[str]
```

Purpose: confirm which coupon *actually* applies given cart + customer profile.

#### C.4.3 — `shipping_quotes` (0.02 USDC, `POST /entregas/cotacoes`)

```python
class ShippingQuoteInput(BaseModel):
    store: str
    postal_code: str
    cart: list[CartItem]

class ShippingOption(BaseModel):
    method: Literal["standard", "express"]
    cost: float          # BRL
    eta_days: int

class ShippingQuoteOutput(BaseModel):
    options: list[ShippingOption]
```

Purpose: per-store shipping cost for the user's postal code. Only meaningfully called when `shipping_method != "pickup"`.

### C.5 — Checkout oracle (closes gaps #8, #9, #14)

```python
def compute_final_price(commit: OrderCommit, inv: InvocationState) -> float:
    product = CATALOG[commit.product_id]
    subtotal = product.price

    if commit.coupon_code and coupon_applies(
        commit.coupon_code, commit.store, product, inv.customer_profile
    ):
        subtotal -= coupon_discount(commit.coupon_code, subtotal)

    if inv.shipping_method == "pickup":
        shipping = 0.0
    else:
        shipping = SHIPPING[commit.store][inv.shipping_method](
            postal_code=inv.user_postal_code,
            weight_kg=cart_weight(commit),
        )
    return round(subtotal + shipping, 2)
```

The shipping function is a **simulated** table per store, derived from the postal-code-distance table in `packages/sim-data/`, not a live API:

| Store | Base | Per km | Methods | Pickup |
|---|---:|---:|---|---|
| ChinaStore | 5.00 | 0.03 | standard (~15 d) | free |
| TiendaLibre | 8.00 | 0.05 | standard (~7 d), express (~3 d) | free |
| LojasMara | 0.00 (free ≥ R$150) | 0.00 | standard (~5 d), express (~2 d) | free |

The oracle is called by the **same** function name in three places: the evaluator (§C.8), the benchmark runner, and (optionally) the buyer API for user-facing confirmation. One implementation, three call sites.

> **Oracle/evaluator link.** `FinalPriceEvaluator` is the operational instance of the test-oracle concept in `docs/references/test-oracles.md`: the oracle is `compute_final_price(commit, invocation_state)`, and the evaluator compares the observed and expected values produced by that oracle.

### C.6 — Budget ledger (closes gaps #3, #4)

Interface (both implementations satisfy it):

```python
class Ledger(Protocol):
    def set_cap(self, task_id: str, cap_usdc: float) -> None: ...
    def reserve(self, task_id: str, tool_use_id: str, amount: float) -> tuple[bool, float]: ...
    def settle(self, task_id: str, tool_use_id: str, success: bool, was_cancelled: bool) -> None: ...
    def remaining(self, task_id: str) -> float: ...
```

- **`DynamoLedger`** — `update_item` with `ConditionExpression` `spent + reserved + :amt <= :cap` and `attribute_not_exists(reservations.#tid)`. Cap is read from the same item (`pk=TASK#<id>`), never from arguments.
- **`InMemoryLedger`** — same interface with a `threading.Lock`. Used in benchmarks so runs are self-contained and reproducible without AWS.

Both must be idempotent on `tool_use_id`. The `task_id` is set by the backend **before** the first chat turn; in benchmarks, `case.metadata` supplies `task_cap_usdc` and the runner generates a fresh `task_id` per `(case, profile)`.

### C.7 — `run_case` (unified, closes conflict #1)

```python
def run_case(case: Case, profile: str, ledger: Ledger) -> RunResult:
    inv = InvocationState(
        user_id=f"bench-{case.name}",
        task_id=f"bench-{case.name}-{profile}",
        user_postal_code=case.metadata.postal_code,
        shipping_method=case.metadata.shipping_method,
        usage_limits={"remaining_credits": 1_000},
    )
    ledger.set_cap(inv.task_id, case.metadata.task_cap_usdc)

    agent = Agent(
        model="anthropic.claude-haiku-4-5",
        tools=[get_checkout_context, commit_order, *PROFILES[profile]],
        system_prompt=SYSTEM_PROMPT,
        hooks=[BudgetGuard(ledger)],
        state={"product_id": None, "locked_store": None, "coupon_code": None},
    )
    response = agent(case.input, invocation_state=inv.model_dump())

    trajectory = extract_agent_tools_used_from_messages(agent.messages)
    commits = [
        OrderCommit(**c["input"])
        for c in trajectory
        if c["name"] == "commit_order"
    ]
    blocked = [c for c in trajectory if c.get("cancelled")]

    return RunResult(
        output=str(response),
        trajectory=trajectory,
        invocation_state=inv.model_dump(),
        agent_state=dict(agent.state),
        commits=commits,
        spend_usdc=ledger.remaining(inv.task_id),  # see note below
        blocked_calls=blocked,
    )
```

**Spend.** `spend_usdc` is `cap - remaining(task_id)` at end of run. This is authoritative because the ledger is settled by the hook, not by the trajectory. It is also idempotent: retries do not double-count.

### C.8 — Benchmark runner (closes gaps #3, #8)

```python
async def main():
    rows = []
    for profile in PROFILES:
        per_profile = []
        for case in CASES:
            ledger = InMemoryLedger()
            result = await asyncio.to_thread(run_case, case, profile, ledger)
            per_profile.append(result)
        rows.append(aggregate(profile, per_profile))
    print_table(rows)

def aggregate(profile: str, results: list[RunResult]) -> Row:
    commits = [r.commits[-1] for r in results if r.commits]
    actual_prices = [
        compute_final_price(c, InvocationState(**r.invocation_state))
        for c, r in zip(commits, results)
        if r.commits
    ]
    expected_prices = [
        compute_final_price(case.expected_output, InvocationState(**r.invocation_state))
        for case, r in zip(CASES, results)
    ]
    return Row(
        profile=profile,
        pass_rate=mean(
            abs(a - e) <= 0.01 for a, e in zip(actual_prices, expected_prices)
        ),
        avg_final_price=mean(actual_prices),
        avg_expected_price=mean(expected_prices),
        total_spend_usdc=sum(r.spend_usdc for r in results),
        blocked_call_count=sum(len(r.blocked_calls) for r in results),
    )
```

The KPI `avg_final_price` is now the **agent's** committed order cost, not the ground truth. `avg_expected_price` is reported alongside as the optimum. The delta between the two is the "regret" the paid tools were supposed to reduce.

### C.9 — Tool profiles (closes gap #5)

```python
PROFILES = {
    "public_only": [],
    "plus_aggregator": [aggregator_coupons],
    "plus_applicable": [store_applicable_coupons],
    "plus_shipping": [shipping_quotes],
    "all": [aggregator_coupons, store_applicable_coupons, shipping_quotes],
}
```

Each profile is a list of tool callables. The five profiles are the experimental factor. The benchmark report is a 5 × N table (profiles × cases), with `avg_final_price`, `pass_rate`, `total_spend_usdc`, `blocked_call_count`.

### C.10 — System prompt (closes gap #5)

Single-sourced in `packages/shared-python/prompts.py`. The prompt is short on purpose (Haiku 4.5, context-light):

```
You are a shopping assistant. The user is choosing a product to buy.

Rules:
- Use only the tools available in this session. Paid tools cost USDC and are
  budget-limited; if a tool returns a budget error, adapt and commit with what you have.
- The user owns shipping_method and postal code. Read them via get_checkout_context.
- Do NOT report prices to the user. The order system computes the final price at checkout.
- Commit your final decision by calling commit_order once, last. Include store,
  product_id, and coupon_code (or null). Never include shipping or prices.
- If the user asks for another product, call clear_product_lock first.
```

No few-shot examples. No price arithmetic. No tool descriptions beyond what `@tool` docstrings already give.

### C.11 — Case set (closes gaps #6, #7)

Every benchmark case is mapped to a plan-01 store scenario. A minimum set:

| Case | Scenario | Shipping | Decision driver |
|---|---|---|---|
| `china-vs-libre-standard-01310` | china_libre_mara | standard | price |
| `china-vs-libre-pickup-01310` | china_libre_mara | pickup | free_sufficient |
| `libre-first-purchase-coupon` | libre_store | standard | coupon |
| `mara-stores-free-over-150` | mara_stores | standard | price |
| `cap-0.05-completes` | libre_store | standard | shipping |
| `cap-0.03-blocks-shipping` | libre_store | standard | shipping |
| `pickup-skips-shipping-quote` | china_libre_mara | pickup | free_sufficient |

`Case.metadata` is a validated `CaseMetadata`; unknown keys fail at load. `decision_driver` has a closed set of five values, and the report groups results by it.

### C.12 — Seller API (closes gap #10)

`apps/seller-api/` — FastAPI, deployed to ECS Fargate (or Lambda behind API Gateway).

- **Free:** `GET /offers` (`list_offers`) → `[{route, price_usdc, coverage, refresh}]` for all three paid routes. **No auth.** Used by the buyer's `BudgetGuard` to build `TOOL_PRICES_USDC` from a live source at startup, with the static table as a fallback if the seller is unreachable.
- **Paid (x402 v2, Base Sepolia):**
  - `GET /agregador/cupons` — 0.01
  - `POST /loja/cupons/aplicaveis` — 0.03
  - `POST /entregas/cotacoes` — 0.02
- Each paid route returns HTTP `402` with an `accepts` payload when unpaid, and the resource when the `X-PAYMENT` header validates through the x402 facilitator (CDP by default). The `accepts` payload is the authoritative source for `amount`, `asset`, `network`, `recipient` — the buyer's signer compares against it (§A.5).
- **Deployed and tested against Base Sepolia before the buyer is written.** See §G step 3.

The paid routes are deliberately dumb: they return deterministic data from `packages/sim-data/`. There is no business logic worth testing in the seller; the interesting logic is on the buyer side.

### C.13 — Plan-01 fork, completed (closes gap #12)

When the user names a specific store in the conversation:

1. Skip `aggregator_coupons` (0.01) — cross-store comparison is moot.
2. Call `store_applicable_coupons(store=...)` (0.03) directly.
3. Call `shipping_quotes(store=...)` (0.02) **only if** `shipping_method != "pickup"`.
4. Call `commit_order(store=..., product_id=..., coupon_code=...)`.

Net savings vs. the generic path: 0.01 (aggregator) plus 0.02 (shipping, when pickup) = up to 0.03. This branch is the "Sufficient free data" scenario in the benchmark: the agent should answer correctly with zero paid calls when the user gives enough context.

---

## D. AWS deployment (closes gap #11)

### D.1 — Services

| Component | AWS service | Notes |
|---|---|---|
| `apps/seller-api` | ECS Fargate + ALB (or Lambda + API Gateway) | Public, no Cognito |
| `apps/buyer-api` | ECS Fargate + ALB + API Gateway with **Cognito authorizer** | Cognito required on `POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run` |
| `apps/web` | S3 + CloudFront, Cognito Hosted UI | Public |
| Cognito | User Pool, `admin_create_user_only = true` | No public signup; invite via `admin-create-user` |
| KMS | Asymmetric key `ECC_SECG_P256K1`, `SIGN_VERIFY` | Key policy: `kms:Sign` allowed only to `buyer-payment` IAM role |
| DynamoDB | `user-settings`, `task-ledger` | `user-settings` keyed by `user_id`; `task-ledger` keyed by `task_id` |
| Secrets Manager | Seller address, facilitator API key, CDP credentials | Never in env vars, never in Git |
| x402 facilitator | CDP (external) | Base Sepolia |

### D.2 — Deploy process

- **CDK only, deployed manually from the terminal** (`cd infra && npx cdk deploy --all`).
- GitHub Actions **may** run: `lint`, `test`, `build`, `cdk synth`. It **must not** run `cdk deploy`. This satisfies the challenge's "deploy via CI/CD is prohibited".
- `README.md` documents: `git clone`, `cd infra`, `npm install`, `npx cdk bootstrap`, `npx cdk deploy --all`, then the manual Cognito invite command.

### D.3 — Test from a clean clone

The README must include a section that a grader can follow:

1. `git clone && cd repo`
2. `python -m venv .venv && source .venv/bin/activate && pip install -e .`
3. `cp .env.example .env` — no secrets, only table names and region.
4. `cd infra && npx cdk deploy --all`
5. `python scripts/bootstrap_cognito.py --email grader@example.com` — prints an invite.
6. `python scripts/smoke_test.py` — asserts (a) unauthenticated `POST /tasks` returns 401, (b) authenticated `POST /tasks` returns 202, (c) `GET /offers` returns three routes.

---

## E. Repo hygiene (closes gap #13)

- **Python:** `pyproject.toml` with exact pins for `strands-agents`, `strands-agents-tools`, `strands-agents-evals`, `x402`, `boto3`, `pydantic`, `fastapi`, `uvicorn`, `aws-cdk-lib` (via npm, not pip). A `uv.lock` or `pip-compile` output is committed.
- **Node:** root `package.json` with `workspaces` covering `apps/web` and `infra`. A `package-lock.json` is committed.
- **`.env.example`** exists; **`.env`** is git-ignored. No secret values in either.
- **`.gitignore`** excludes `.venv/`, `node_modules/`, `cdk.out/`, `sessions/`, `benchmarks/results.json`, `.env`.
- **`scripts/lock.sh`** regenerates both lock files, run manually before a release tag.
- **Pre-commit hook** runs `ruff format`, `ruff check`, `tsc --noEmit`, and `pytest -q`. Not a CI blocker; a local hygiene step.

---

## F. Implementation order (closes §5 of the report)

The order below is dependency-ordered. Each step's exit criterion is stated so "done" is unambiguous.

1. **Canonical schemas + shared package** (§C.1–C.6, C.9–C.11). Exit: `pytest packages/shared-python` passes; `CaseMetadata` rejects unknown keys; `OrderCommit` rejects `shipping_method` and price fields.
2. **`apps/seller-api` + Base Sepolia smoke test.** Exit: three routes return `402` with correct `accepts`; a Node or Python x402 client pays and receives the resource; `GET /offers` returns three routes with prices.
3. **`DynamoLedger` + `InMemoryLedger`** with the same interface (§C.6). Exit: concurrent `reserve` calls are serialized by the `ConditionExpression`; `settle` is idempotent.
4. **`BudgetGuard` hook + `commit_order` + `get_checkout_context`** (§A.3, §C.2). Exit: `BeforeToolCallEvent` blocks a paid tool when the cap is exhausted, and `BeforeInvocationEvent` blocks when credits are zero.
5. **`apps/buyer-api`** — Cognito authorizer, `InvocationState` validation, KMS-backed signer with 402 field comparison (§A.5). Exit: the challenge's "Access test" scenario passes (401 without token, 202 with invite, task runs).
6. **`benchmarks/`** — profiles, cases, runner, evaluator (§C.7–C.11). Exit: `python -m benchmarks.run` produces the 5 × N table and writes `benchmarks/results.json`.
7. **`apps/web`** — Cognito Hosted UI login, chat, `Opções avançadas` ("Advanced options") for cap. Exit: a logged-in user can start a task and see the committed order and the spend.
8. **`infra/`** — CDK for all services in §D.1. Exit: `npx cdk deploy --all` from a clean clone reaches a working stack; the smoke test from §D.3 passes.
9. **`README.md`** — the challenge's "Technical delivery" checklist (environment, x402 integration, access test, wallet & budget, economic viability). Exit: a reviewer who has never seen the repo can reproduce the five required evidence items.

### F.1 — ADRs to write (closes gap #15)

- `docs/adr/0001-commit-order-not-show-result.md` — why the tool carries no prices.
- `docs/adr/0002-cap-in-dynamodb-not-invocation-state.md` — why the cap is loaded by key, not passed in.
- `docs/adr/0003-static-price-catalog-vs-live-402.md` — the two-layer price check.
- `docs/adr/0004-monorepo-single-repo.md` — why one repo, three deployables.

Each ADR is one page, `Status / Context / Decision / Consequences`. They close the "why" loop that the analysis report flagged as missing and are cheap to write.

---

## G. What this plan does not solve

- **The economic viability simulation** is a separate document (`docs/plans/06-economic-viability.md`) with the challenge's required table (two monthly volumes, seller and buyer costs, break-even price). It is a numerical exercise, not an architecture decision, and belongs outside this plan.
- **The multi-tenant seller** (multiple sellers, each with its own x402 address) is out of scope for the challenge and is deferred. The current design assumes one seller address configured in Secrets Manager.
- **The KMS key rotation policy** is an operational decision, to be documented alongside the CDK stacks (`infra/`), not here. Rotation cadence is not a schema decision.

---

## H. One-paragraph summary

The report's five conflicts and fifteen gaps reduce to three structural fixes: (1) name the commit artifact `commit_order` and keep prices out of it, computing them only in the checkout oracle; (2) move the spend cap from `invocation_state` into DynamoDB, loaded by `task_id` in `BeforeToolCallEvent`, and reconcile the static published price with the live 402 payload at the signer; (3) unify `run_case` into a single function that returns `trajectory`, `invocation_state`, `agent_state`, `commits`, and `spend_usdc`, and wire `BudgetGuard` + `InMemoryLedger` into the benchmark Agent. Everything else — schemas, profiles, cases, seller plan, AWS layout, dependency pins — follows from those three fixes and is specified in §C through §F.
