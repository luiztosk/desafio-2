# desafio-2 — Agent with x402 payments (phase 2)

Agent that decides whether it is worth buying information/a service (x402)
within a query cap, and answers the user with the best offer. Two parts:
**seller** (API that sells the resource) and **buyer** (agent with a test wallet).

Documentation: `docs/README.md` (map), `docs/plans/` (plans), `docs/references/`.

---

## Adopted AI-agent directives

> We work with agents under a **short constitution + automatic gates that the
> agent does not bypass**: tests that must prove they catch defects
> (*mutation testing*), acceptance approved by a human **before** coding, and
> review by whoever did not write the code, looking at gate output — not at the
> summary of whoever coded. Values transfer to the agent; process ceremony, no.

Exact points adopted from Uncle Bob, with sources and what we deliberately do not
adopt in our models: [`docs/uncle-bob-adopted-directives.md`](docs/uncle-bob-adopted-directives.md)
· locked decision: [`docs/adr/0005-locked-agent-directives.md`](docs/adr/0005-locked-agent-directives.md)
· per-model matrix: [`docs/plans/11-directives-by-model.md`](docs/plans/11-directives-by-model.md).

Gauntlet transplant guide — how to copy `.kilo/` + root `kilo.json` (plus the
adapted constitution and pinned gates) into a new project, with `.feature` and
gate-script snippets: [`.kilo/README.md`](.kilo/README.md).

---

## Repository structure (monorepo)

```
apps/
  seller-api/   # FastAPI: 3 paid x402 routes + GET /offers (free)
  buyer-api/    # FastAPI: Cognito, Strands agent, BudgetGuard, KMS signer
  web/          # Vite + React: chat, Cognito login, Advanced options
infra/          # AWS CDK (TypeScript) — manual deploy only
benchmarks/     # unified run_case, profile runner, deterministic evaluator
packages/
  shared-python/# OrderCommit, InvocationState, oracle, ledger, profiles, cases
  sim-data/     # stores, catalog, coupons, postal code (CEP)→distance (fictitious)
tests/          # e2e (401 without token, 202 with invite, x402 flow)
docs/           # plans, adr, references
scripts/lock.sh # regenerates lock files (Python + Node)
```

---

## First clone and test (grader may follow this flow)

```bash
git clone <repo>
cd desafio-2

# 1. Python environment
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# 2. Environment variables (no secrets)
cp .env.example .env
# edit .env with region, user pool, etc.

# 3. Infra (CDK, manual deploy — CI/CD does not deploy)
cd infra
npm install
npx cdk bootstrap        # once per account/region
npx cdk deploy --all     # manual, from the terminal
cd ..

# 4. Cognito: invite for the grader (no public signup)
python scripts/bootstrap_cognito.py --email grader@example.com
# prints an invite link/token

# 5. Smoke test
python scripts/smoke_test.py
# (a) POST /tasks without token -> 401
# (b) POST /tasks with token  -> 202
# (c) GET /offers           -> 3 routes with prices

# 6. Benchmarks (requires AWS credentials + Strands model)
python -m benchmarks.run
```

> **Do not deploy via CI/CD.** GitHub Actions may run `lint`, `test`, `build`, `cdk synth`, but **not** `cdk deploy`. Deployment is always manual from the terminal (§D.2 of plan 05).

---

## Run locally (Docker, LOCAL-ONLY)

The local stack under `infra/local/` boots DynamoDB Local, the seller API,
the buyer API, and the web dev server with dummy local credentials and
in-process fakes (no Sepolia money movement, no LLM):

```bash
docker compose -f infra/local/docker-compose.yml up -d dynamodb-local seller-api buyer-api web
docker compose -f infra/local/docker-compose.yml run --rm init   # create tables + seed
docker compose -f infra/local/docker-compose.yml down            # teardown
```

Then run the Plan 36 D8 curl smoke (`docs/plans/36-local-stack.md`):
offers on `localhost:8001`, unpaid 402, locally-faked paid resource, buyer
chat/settings with `Bearer local-token` on `localhost:8000`, web on
`localhost:5173`.

---

## x402 (Base Sepolia)

The seller exposes 3 paid routes on the **Purchases** track:

| Route | Price | Information sold |
|---|---:|---|
| `GET /agregador/cupons` | 0.01 USDC | Public coupons per store |
| `POST /loja/cupons/aplicaveis` | 0.03 USDC | Best coupon for cart + profile |
| `POST /entregas/cotacoes` | 0.02 USDC | Shipping/deadline for a postal code (CEP) |

The buyer:
1. Reserves the published price (`TOOL_PRICES_USDC`) via `BudgetGuard` (`BeforeToolCallEvent`).
2. Receives the seller's `accepts` in the 402 response.
3. The **KMS signer** compares `amount/asset/network/recipient` of the `accepts` with the reserved value and the seller config; it only signs if everything matches.
4. Pays via the facilitator (CDP, Base Sepolia) and sends `X-PAYMENT`.

The spend cap comes from DynamoDB (`task-ledger`, by `task_id`) — never from `invocation_state` nor from the chat.

**x402 references** (implementation basis for the seller/buyer slices):

- Reference PoC (Express paywall, `/weather`, Base Sepolia): [gabrielmissio/poc-x402](https://github.com/gabrielmissio/poc-x402)
- [x402 Quickstart for Sellers](https://docs.x402.org/getting-started/quickstart-for-sellers) — FastAPI middleware, facilitator verify/settle, `exact` scheme
- [x402 Quickstart for Buyers](https://docs.x402.org/getting-started/quickstart-for-buyers) — client payment flow, signer, spend controls

---

## Technical delivery (evidence required by the challenge)

1. **Environment:** clonable repository, `.env.example`, manual `cdk deploy --all` instructions.
2. **x402 integration:** 3 paid routes returning 402 with `accepts`; buyer pays on Base Sepolia.
3. **Access test:** `POST /tasks` without token → 401; with Cognito invite → 202.
4. **Wallet and budget:** `BudgetGuard` blocks paid calls when the cap runs out; ledger is atomic (`ConditionExpression`).
5. **Economic viability:** `docs/plans/06-economic-viability.md` (seller/buyer cost table at two monthly volumes).

---

## Tests

```bash
# Shared packages (schemas, oracle, ledger)
cd packages/shared-python && pytest

# Benchmark (requires credentialed Strands model)
python -m benchmarks.run   # writes benchmarks/results.json

# Smoke test against the deployed stack
python scripts/smoke_test.py
```

---

## License

Private — internship challenge.
