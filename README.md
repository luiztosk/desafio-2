# desafio-2 — Agent with x402 payments (phase 2)

Agent that decides whether it is worth buying information/a service (x402)
within a query cap, and answers the user with the best offer. Two parts:
**seller** (API that sells the resource) and **buyer** (agent with a test wallet).
In short: an agent that buys information paying in test USDC — under a
spend cap the chat itself cannot raise — verifies competing offers
(coupons, freight, deadlines) before committing, and presents the best
verified offer. Buying from the store is a later stage, by design.

Documentation: `docs/README.md` (map), `docs/plans/` (plans), `docs/references/`.

## Contents

- [Adopted AI-agent directives](#adopted-ai-agent-directives)
- [Repository structure (monorepo)](#repository-structure-monorepo)
- [Run locally — host-native (primary flow)](#run-locally--host-native-primary-flow)
  - [0. Clone and sync](#0-clone-and-sync)
  - [1. Seller (terminal 1)](#1-seller-terminal-1)
  - [2. Buyer — production composition (terminal 2)](#2-buyer--production-composition-terminal-2)
  - [3. Web (terminal 3)](#3-web-terminal-3)
- [Alternative: Docker local stack (rehearsal)](#alternative-docker-local-stack-rehearsal)
- [Deploy to AWS (manual only — not executed by this flow)](#deploy-to-aws-manual-only--not-executed-by-this-flow)
- [x402 (Base Sepolia)](#x402-base-sepolia)
- [Technical delivery (evidence required by the challenge)](#technical-delivery-evidence-required-by-the-challenge)
- [Tests](#tests)
- [Benchmark pico (Plan 82)](#benchmark-pico-plan-82)
  - [LATEST pico-s results](#latest-pico-s-results)
  - [pico-m results](#pico-m-results)
- [Appendix — per-case oracle tables (S and M)](#appendix--per-case-oracle-tables-s-and-m)
- [License](#license)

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
  buyer-api/    # FastAPI: Cognito auth, Strands agent, BudgetGuard, KMS signer
  web/          # Vite + React: chat, Cognito login, Advanced options
infra/          # AWS CDK (TypeScript) — manual deploy only
  runtime/      # production entrypoints + Dockerfiles (seller-api, buyer-api)
  local/        # LOCAL-ONLY Docker stack + shims (alternative, see below)
benchmarks/     # unified run_case, profile runner, deterministic evaluator
packages/
  shared-python/# OrderCommit, InvocationState, oracle, ledger, profiles, cases
  sim-data/     # stores, catalog, coupons, postal code (CEP)→distance (fictitious)
tests/          # e2e bindings (401 without token, chat/settings, x402 flow)
docs/           # plans, adr, references
scripts/lock.sh # regenerates lock files (Python + Node)
```

---

## Run locally — host-native (primary flow)

The primary local flow runs the **same ASGI apps and entrypoints that are
deployed to AWS**, directly on the host with `uv`/`uvicorn` — no Docker
required. The production container images serve these same entrypoints
(on container port 8080); locally you pick the host port.

| Service | Host command (entrypoint) | Host port | Deployed form |
|---|---|---:|---|
| Seller | `uv run uvicorn seller_api.main:app --port 4021` | 4021 | `infra/runtime/seller-api/app.py` (`app:app`, port 8080) |
| Buyer (production composition) | `uv run uvicorn app:app --app-dir infra/runtime/buyer-api --port 8000` | 8000 | same entrypoint, port 8080 |
| Buyer (local shim, optional) | `uv run uvicorn buyer_app:app --app-dir infra/local --port 8000` | 8000 | LOCAL-ONLY, never deployed |
| Web | `npm run dev --prefix apps/web` | 5173 | `apps/web/dist` on S3 (REST endpoint live; CloudFront `WebStack` path SCP-blocked in this account — Plans 52/66) |

### 0. Clone and sync

Prerequisites: Python ≥ 3.13, [`uv`](https://docs.astral.sh/uv/), Node/npm.

```bash
git clone <repo>
cd desafio-2
uv sync
```

The repo root is a **uv workspace** (`package = false` in `pyproject.toml`;
members: `packages/shared-python`, `packages/sim-data`, `apps/seller-api`,
`apps/buyer-api`). `uv sync` installs the whole workspace into the root
environment — run everything with `uv run …`. Do **not** use a `venv` +
`pip install -e .` flow: the root project is not a distributable package.

```bash
cp .env.example .env   # names only; fill in a LOCAL copy, never commit values
```

**dotenvx preflight (operator tooling, team mode):** install the exact pin
`npm install -g @dotenvx/dotenvx@2.38.2` (never `@latest`; if the global
prefix is unwritable, use `npm install -g --prefix ~/.local @dotenvx/dotenvx@2.38.2`
and put that prefix on `PATH`). Preflight: `dotenvx --version` must print
`2.38.2`. Two modes: **team/encrypted mode** uses the wrapped forms below,
after operator step H encrypts the real `.env` (Plan 43 §10; pilot-proven on
dummy values only — real encryption is PENDING human); **grader/plain mode**
is `cp .env.example .env` + plain `uv run`, unchanged. Plain forms are the
secret-unset unsigned smoke; wrapped forms populate the secret names from
the (encrypted) file.

A `.env` file is only needed for the AWS/live flows below. The host smoke in
this section runs with the secret env names **unset**
(`CDP_API_KEY_ID`, `CDP_API_KEY_SECRET`, `BUYER_PRIVATE_KEY`, `FACILITATOR_URL`)
and sends **unsigned requests only** — never signed/live facilitator calls.

### 1. Seller (terminal 1)

```bash
uv run uvicorn seller_api.main:app --port 4021
```

Team-mode wrapped variant:

```bash
dotenvx run -- uv run --no-env-file uvicorn seller_api.main:app --port 4021
```

This is the module-level production app: production facilitator selection
(`FACILITATOR_URL`, or the CDP facilitator when **both** `CDP_API_KEY_ID` and
`CDP_API_KEY_SECRET` are set — exactly one set fails closed) and the sim-data
catalog default (`SELLER_CATALOG_BACKEND` unset ⇒ `simdata`;
`SELLER_ADDRESS` unset ⇒ the zero address in `/offers` output). The deployed
image serves the identical object via `infra/runtime/seller-api/app.py`;
host-side that equivalent also works and was verified:
`uv run uvicorn app:app --app-dir infra/runtime/seller-api --port 4021`.

Smoke (unsigned; the facilitator is never contacted on these paths):

```bash
curl -s http://localhost:4021/offers
# expect HTTP 200: the 3 paid routes (0.01 / 0.03 / 0.02 USDC), currency USDC,
# network eip155:84532, and a "seller" pin (zero address unless SELLER_ADDRESS set)

curl -si "http://localhost:4021/agregador/cupons?limit=20" | head -n 20
# expect HTTP 402 + PAYMENT-REQUIRED header; body x402Version 2, accepts[0].amount "10000"
```

### 2. Buyer — production composition (terminal 2)

```bash
AWS_REGION=us-east-1 \
COGNITO_USER_POOL_ID=dummy-pool \
COGNITO_USER_POOL_CLIENT_ID=dummy-client \
SELLER_API_URL=http://localhost:4021 \
uv run uvicorn app:app --app-dir infra/runtime/buyer-api --port 8000
```

Team-mode wrapped variant (inline dummy envs stay before `dotenvx`, so they
win over the file):

```bash
AWS_REGION=us-east-1 COGNITO_USER_POOL_ID=dummy-pool COGNITO_USER_POOL_CLIENT_ID=dummy-client SELLER_API_URL=http://localhost:4021 dotenvx run -- uv run --no-env-file uvicorn app:app --app-dir infra/runtime/buyer-api --port 8000
```

Note: a dummy `SELLER_ADDRESS=0x000…0` may be needed locally (host gap
recorded in Plan 43 §10.8).

`infra/runtime/buyer-api/app.py` is the deployed composition root: real
Cognito JWKS verification (`iss`/`aud`-pinned RS256 via PyJWT) plus the
Strands turn runner with paid tools. Honest local boundary:

- **Unauthenticated smoke needs no secrets.** With `LEDGER_BACKEND` unset the
  ledger resolves to the in-memory implementation, and the `COGNITO_*` /
  `SELLER_API_URL` envs above are only read after authentication / at
  paid-tool construction time — dummy values suffice for the checks below.
  Send **no** `Authorization` header: any Bearer token on this composition
  triggers JWKS verification against the configured pool (a network call),
  which belongs to a credentialed run, not this smoke.
- **Env flips for a credentialed local run:** real `AWS_REGION` +
  `COGNITO_USER_POOL_ID` + `COGNITO_USER_POOL_CLIENT_ID` and a real Cognito
  Bearer token (JWKS happy path); `LEDGER_BACKEND=dynamo` +
  `DYNAMODB_TASK_LEDGER_TABLE` (plus `AWS_REGION`, and
  `DYNAMODB_ENDPOINT_URL` only for a local DynamoDB) selects the Dynamo
  ledger; `SELLER_API_URL` points the paid tools at the real seller;
  `X402_KMS_KEY_ID` / `SELLER_ADDRESS` feed the production signer.
  The authenticated happy path additionally needs a live LLM turn — it is
  deliberately **not** claimed by this host smoke.

```bash
curl -si -X POST http://localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"message":"hello"}' | head -n 5
# expect HTTP 401 {"detail":"Missing bearer token"} (auth fails closed)

curl -s -o /dev/null -w '%{http_code}\n' -X PUT http://localhost:8000/settings \
  -H 'Content-Type: application/json' -d '{}'
# expect: 401

curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8000/chat
# expect: 405 — method not allowed (the production composition exposes POST /chat only)
```

#### Buyer local-shim variant (host-side, optional)

For a dummy-token chat/settings round-trip without Cognito or an LLM, run the
LOCAL-ONLY shim (`infra/local/buyer_app.py`, the same shim the Docker stack
uses) on the host instead of the production composition:

```bash
uv run uvicorn buyer_app:app --app-dir infra/local --port 8000
# LEDGER_BACKEND unset ⇒ in-memory ledger/stores (per-process only)
```

Team-mode wrapped variant:

```bash
dotenvx run -- uv run --no-env-file uvicorn buyer_app:app --app-dir infra/local --port 8000
```

```bash
curl -s -X POST http://localhost:8000/chat -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-token' -d '{"message":"hello"}'
# expect HTTP 200, outcome.text "local smoke: deterministic turn complete"

curl -s -X PUT http://localhost:8000/settings -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-token' \
  -d '{"postal_code":"01310-000","per_turn_spending_usdc":0.05}'
# expect HTTP 200 with the echoed settings
```

This variant accepts any non-empty Bearer token and never calls an LLM,
Cognito, or a facilitator. It is a local smoke shim only — never production.

### 3. Web (terminal 3)

```bash
npm ci --prefix apps/web          # lockfile is tracked; reproducible install
npm run dev --prefix apps/web     # http://localhost:5173
npm run build --prefix apps/web   # production build -> apps/web/dist (live publish: manual S3 bucket, Plan 66)
```

In dev (and preview), Vite proxies `/buyer-api/*` to
`VITE_BUYER_API_TARGET` (default `http://localhost:8000`, prefix stripped, so
the buyer receives `/chat` and `/settings`) — with the host buyer on port
8000 this needs no extra env. Verified through the proxy:
`POST http://localhost:5173/buyer-api/chat` without a token → 401, and with
`Bearer local-token` against the local-shim buyer → 200.

Stop the three terminals (Ctrl+C) when done.

---

## Alternative: Docker local stack (rehearsal)

The stack under `infra/local/` (Plan 36) remains available as a clearly
labeled **rehearsal** alternative: it additionally boots DynamoDB Local,
creates/seeds the four tables, and wires all services in one Compose file.
It is **not** the deployed composition — its seller facilitator is faked
in-process by `infra/local/seller_app.py`, its buyer uses the fake-verifier /
deterministic-runner shim above, and all credentials are dummy local values
(no Sepolia money movement, no LLM):

```bash
docker compose -f infra/local/docker-compose.yml up -d dynamodb-local seller-api buyer-api web
docker compose -f infra/local/docker-compose.yml run --rm init   # create tables + seed
docker compose -f infra/local/docker-compose.yml down            # teardown
```

Then run the Plan 36 D8 curl smoke (`docs/plans/36-local-stack.md`): offers on
`localhost:8001`, unpaid 402, locally-faked paid resource, buyer chat/settings
with `Bearer local-token` on `localhost:8000`, web on `localhost:5173`.

Prefer the host-native flow above for day-to-day work; reach for this stack
when you specifically need the DynamoDB-backed rehearsal.

---

## Deploy to AWS (manual only — not executed by this flow)

Deployment is always **manual from the terminal; never CI/CD** (Plan 05 §D.2).
GitHub Actions (`.github/workflows/ci.yml`: Lint, Test, Build web jobs since
PR #66) runs no `cdk synth` and **not** `cdk deploy`; mutation/complexity/
duplication stay in the local aggregate only. The live shape in this account
is the Lambda + HTTP API seller/buyer (`SellerLambdaStack`/`BuyerLambdaStack`)
plus the S3 web frontend (Plans 52/65/66/73); the Fargate+ALB stacks
(`SellerApiStack`/`BuyerApiStack`) and the CloudFront `WebStack` remain in
the repo for unrestricted accounts and are SCP-blocked here. The steps below
are the operator runbook (Plans 45/48/52); synth-level verification is
pinned there.

```bash
# 0. Build the web app FIRST (dist/ must exist before infra test/synth):
npm ci --prefix apps/web && npm run build --prefix apps/web

# 1. Infra deps (exact pins, incl. aws-cdk CLI 2.1150.0) + Docker running
#    (synth builds the production container images via fromAsset):
npm install --prefix infra

# 2. Synth — run the pinned CLI from infra/ (cdk.json discovery is cwd-based):
(cd infra && npx cdk synth)
# legacy equivalent, same templates:
npm run synth --prefix infra

# 3. Bootstrap once per account/region, then populate secrets operator-side
#    (challenge2/seller-address is required before any API task starts;
#     challenge2/cdp-credentials holds JSON fields CDP_API_KEY_ID /
#     CDP_API_KEY_SECRET — values come from your password manager, never the repo):
(cd infra && npx cdk bootstrap)

# 4. Manual deploy (pinned local-bin CLI; review `cdk diff` first):
npm run deploy --prefix infra    # = cdk deploy --all
```

Cognito users are created **outside CDK** by the operator (admin-create only;
no signup) once the pool/client exist — read their IDs from the stack
outputs. There is no bootstrap script in this repo; passwords never enter
the repo or the synthesized templates.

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

Repository: <https://github.com/luiztosk/desafio-2> (public). PRs run the
lint/test/build workflow (`.github/workflows/ci.yml` triggers on
`pull_request` and on push to `main`; hosted run `49201970809` SUCCESS —
Lint + Test + Build, recorded in `docs/plans/65-overnight-wrapup-2026-12-14.md`).
There is deliberately **no deploy job**; deployment is manual only
(see “Deploy to AWS (manual only)” above — build-first, pinned CDK CLI,
`cdk deploy --all` from the terminal; never CI/CD, not even by button).

Delivery screenshots (2026-12-16, `docs/assets/entrega/`): fresh live
capture of the published login gate —
[`01-login-gate-live.png`](docs/assets/entrega/01-login-gate-live.png)
(invited-account login screen on the deployed S3 frontend; no
credentials visible). Chat and traces stills
([`02-chat-home-existing.png`](docs/assets/entrega/02-chat-home-existing.png),
[`03-chat-order-existing.png`](docs/assets/entrega/03-chat-order-existing.png),
[`04-traces-split-existing.png`](docs/assets/entrega/04-traces-split-existing.png))
are **pre-existing evidence captures** (fixture task ids `task-ok-1` /
`task-shot-1` visible in-frame) — they show the UI shape only and are
not fresh live-turn evidence. Fresh signed-in captures (chat answer,
traces split, settings/tool toggles) require invited-account
credentials this slice does not hold — **gap for human**, listed under
“Evidence gaps” in (5) below.

1. **Environment / AWS.** Clean-clone setup: “Clone and sync” above
   (`git clone`, `uv sync`, `cp .env.example .env`); tests:
   `UV_NO_ENV_FILE=1 uv run pytest apps/seller-api/tests/test_402_response.py -q`.
   **With local services off**, run against the deployed endpoints
   (re-probed 2026-12-16, no token, no paid call):
   web <https://desafio2-web-826373215570.s3.amazonaws.com/index.html> ·
   seller `https://lmbyehuz1g.execute-api.us-east-1.amazonaws.com` ·
   buyer `https://rpgk8vk2td.execute-api.us-east-1.amazonaws.com`.
   Frontend runtime config is `GET {web}/config.js` (replaced at deploy
   with public identifiers only — never secrets; src placeholder in
   `apps/web/public/config.js`): `VITE_BUYER_API_BASE_URL` points at the
   buyer endpoint above, `VITE_PUBLIC_SIGNUP_ENABLED: "false"`.
   `GET {seller}/offers` → 200 (3 routes, prices 0.01/0.03/0.02 USDC,
   coverage, `refresh:"static"`, network `eip155:84532`);
   `GET {seller}/agregador/cupons?limit=20` → 402 + `PAYMENT-REQUIRED`;
   `POST {buyer}/chat` without a token → 401 (probed 2026-12-15 and
   re-probed 2026-12-16; verbatim shapes in
   `docs/plans/81-challenge-compliance-audit.md` §3.1).
2. **x402 integration.** The 3 paid routes announce fixed prices via
   HTTP 402 (`amount` 10000 / 30000 / 20000 raw USDC, asset
   `0x036CbD53842c5426634e7929541eC2318f3dCF7e`, seller
   `0x965ce7380ef465177dBf3A0907C39f02Ff1A5e43`, `x402Version: 2`) and
   deliver the resource only after valid payment
   (verify → handler → settle, fail-closed). **Confirmed purchase
   record:** settle tx
   `0xe6ff196c79e34aa3bdbc3488c3d8d902af936f130193fbcb2f01880ec89ca88e`
   — 0.01 USDC, buyer `0x5D2f…86b24` → seller `0x965c…5e43`, Base
   Sepolia, 2026-12-12T21:25:55Z (Blockscout-verified;
   `presentation/data.md`); a second settle against the deployed
   seller (`0x81ca97ce…`, Plan 65). The data delivered to the buyer on
   the aggregator purchase is the coupons resource
   `{"coupons":[{"store","code","discount_pct","valid_until","first_purchase_only"}]}`
   (`apps/seller-api/src/seller_api/main.py`, `_aggregator_items`).
   **Live CLI evidence (2026-12-16):** free offers + unsigned 402 +
   signed purchase against the deployed seller, using the repo CLI
   client `scripts/smoke_live_x402.py` (Plan 40; key by env name only
   via dotenvx, script-local EIP-712 signer, production KMS path
   untouched) — transcript
   ([`x402-offers-402.png`](docs/assets/entrega/x402-offers-402.png) /
   [`x402-offers-402-transcript.txt`](docs/assets/entrega/x402-offers-402-transcript.txt)),
   verbatim run log
   ([`x402-live-run.log`](docs/assets/entrega/x402-live-run.log)),
   settlement
   ([`x402-settlement.png`](docs/assets/entrega/x402-settlement.png)):
   tx `0x6047c51d9ab906e685ff875785204dcf6b272360991711d7b81ffb41383ea497`,
   status ok, 10000 raw = 0.01 USDC, 2026-12-16T16:40:13Z, block
   72586722 (Blockscout API render; the tx page itself is a JS app).
   **Human-run terminal captures (2026-12-16):** free offers —
   [`curl-seller_api-offers.png`](docs/assets/entrega/curl-seller_api-offers.png);

   <figure>
   <img src="docs/assets/entrega/curl-seller_api-offers.png" alt="GET /offers — free price/coverage discovery">
   <figcaption>GET /offers — free price/coverage discovery (3 paid routes, prices, network pin).</figcaption>
   </figure>

   signed purchase with delivered payload —
   [`smoke-live-x402-aggregator-purchase.png`](docs/assets/entrega/smoke-live-x402-aggregator-purchase.png)
   (shows preflight, offers pin, pretty `resource:` JSON with 13
   coupons, buyer wallet, `transaction:
   0x0c5c8c6c3a1d98c64071c521ca37f70f766db7a9d0801bc0bc1fbc9591cf9d3`,
   and the settled-evidence line; key presence shown as a boolean
   only);

   <figure>
   <img src="docs/assets/entrega/smoke-live-x402-aggregator-purchase.png" alt="Signed aggregator purchase via smoke_live_x402.py — delivered coupons payload">
   <figcaption>Signed aggregator purchase via the repo smoke client (<code>scripts/smoke_live_x402.py</code>) — delivered coupons payload, buyer wallet, tx <code>0x0c5c8c6c…</code>, settled-evidence line.</figcaption>
   </figure>

   Basescan token-holder view of that settle —
   [`basescan-aggregator-purchase-proof.png`](docs/assets/entrega/basescan-aggregator-purchase-proof.png)
   (TransferWithAuthorization, 0.01 USDC buyer→seller).

   <figure>
   <img src="docs/assets/entrega/basescan-aggregator-purchase-proof.png" alt="Basescan — USDC token transfer buyer to seller">
   <figcaption>Basescan token-holder view — TransferWithAuthorization, 0.01 USDC buyer → seller.</figcaption>
   </figure>
   Earlier failed x402.org attempts cost 0.00 (never broadcast).
3. **Access test.** Without a token: `POST /chat` → **401** (deployed
   gateway shape `{"message":"Unauthorized"}`; app-layer shape
   `{"detail":"Missing bearer token"}` in the local smoke above). The
   attempt **creates no task and starts no purchase**: auth runs
   before any session/settings/ledger touch
   (`apps/buyer-api/src/buyer_api/main.py`). With an invited,
   authenticated token (deployed record, Plan 73): `POST /chat` → 200
   turn outcome with paid tools executing; `POST /chat/tasks` → 202
   queued, poll returns the terminal outcome including
   `spend_total_usdc`; `GET /settings` → 200 with the stored cap
   (default 0.05). Public signup is disabled
   (`selfSignUpEnabled: false`, `infra/src/stacks/cognito.ts`); users
   arrive only via Admins-only `POST /admin/invites`. Seller routes
   stay token-free for x402 clients (no authorizer on the seller API).
   **Live captures (2026-12-16):** no-token `POST /chat/tasks` — client
   ([`curl-chat-tasks-401-IAMEYoQ.png`](docs/assets/entrega/curl-chat-tasks-401-IAMEYoQ.png):
   `HTTP/2 401`, `www-authenticate: Bearer`) and API Gateway log
   ([`chat-tasks-buyer-api-401-gateway.png`](docs/assets/entrega/chat-tasks-buyer-api-401-gateway.png):
   `"POST POST /chat/tasks" 401 26`; separate requests minutes apart —
   request-id correlation not claimed for the 401 pair).

   <figure>
   <img src="docs/assets/entrega/curl-chat-tasks-401-IAMEYoQ.png" alt="No-token POST /chat/tasks — client 401">
   <figcaption>No-token POST /chat/tasks — client-side 401 (HTTP/2 401, Bearer challenge).</figcaption>
   </figure>

   <figure>
   <img src="docs/assets/entrega/chat-tasks-buyer-api-401-gateway.png" alt="API Gateway log — no-token POST /chat/tasks 401">
   <figcaption>API Gateway access log — the no-token request recorded as 401 (<code>"POST POST /chat/tasks" 401 26</code>).</figcaption>
   </figure>

   With an
   invited token on the same endpoint: client DevTools
   ([`chat-tasks-MEa9A-authorized-client.png`](docs/assets/entrega/chat-tasks-MEa9A-authorized-client.png):
   `POST /chat/tasks` → `202 Accepted`, `Apigw-RequestId
   IfQryjDXoAMEa9A=`, completed answer with commit), payload
   `session_id` ([`chat-tasks-MEa9A-session-id.png`](docs/assets/entrega/chat-tasks-MEa9A-session-id.png)):
   `message "melhor preco galaxy a17"`, `session_id
   f1607ff3-b0f7-4998-a1be-a31ae83ae065`), API Gateway log
   ([`chat-tasks-MEa9A-gateway.png`](docs/assets/entrega/chat-tasks-MEa9A-gateway.png):
   `"POST POST /chat/tasks" 202`, same request-id `IfQryjDXoAMEa9A=`),
   task ledger ([`chat-tasks-MEa9A-task-ledger.png`](docs/assets/entrega/chat-tasks-MEa9A-task-ledger.png):
   `task-ledger` item `SESSION#…` with the same `session_id`,
   `history`, `owner_sub`). Email and client IP redacted in-frame;
   short-lived Cognito JWT prefixes remain visible in DevTools
   (re-login after capture recommended).

   <figure>
   <img src="docs/assets/entrega/chat-tasks-MEa9A-authorized-client.png" alt="Authorized client — POST /chat/tasks 202 with completed answer">
   <figcaption>Authorized POST /chat/tasks — 202 Accepted, completed answer with commit (request-id IfQryjDXoAMEa9A=).</figcaption>
   </figure>

   <figure>
   <img src="docs/assets/entrega/chat-tasks-MEa9A-session-id.png" alt="Authorized client — request payload session_id">
   <figcaption>Request payload — <code>session_id f1607ff3-…</code> (the conversation this turn belongs to).</figcaption>
   </figure>

   <figure>
   <img src="docs/assets/entrega/chat-tasks-MEa9A-gateway.png" alt="API Gateway log — POST /chat/tasks 202, same request-id">
   <figcaption>API Gateway log — POST /chat/tasks 202, same request-id IfQryjDXoAMEa9A=.</figcaption>
   </figure>

   <figure>
   <img src="docs/assets/entrega/chat-tasks-MEa9A-task-ledger.png" alt="Task ledger — same session_id persisted">
   <figcaption>Task ledger item — SESSION#… persisted with the same session_id, history and owner_sub.</figcaption>
   </figure>
4. **Wallet and budget.** Custody: AWS KMS `ECC_SECG_P256K1` with
   `SIGN_VERIFY` (`infra/src/stacks/kms.ts`); `kms:Sign` +
   `kms:GetPublicKey` are granted to the buyer-payment role only, and
   the production signer never holds plaintext key material (the
   human-local smoke script's env-key path is the recorded exception —
   Plan 81 gap G-04). **Cap configured outside chat:** web settings
   panel / `PUT /settings` (Dynamo-backed), snapshotted before the
   turn, default **0.05 USDC**, `0` disables purchases; only the
   backend ledger controls it — chat messages and model arguments
   cannot change it. (No CLI is shipped; the UI/API is the
   configuration surface.) **Authorized record:** the settle tx in
   (2). **Blocked record:** with 0.03 USDC already spent, a further
   0.02 USDC shipping call is blocked *before signing, even if the
   chat authorizes it* (frozen ACC-016; reserve-before-sign in
   `apps/buyer-api/src/buyer_api/hooks.py`); spend never exceeds the cap.
   **Live captures (2026-12-16):** frontend traces panel
   ([`client-blocked-tool-over-budget.png`](docs/assets/entrega/client-blocked-tool-over-budget.png):
   turn spend `0.05 USDC`; allowed calls `store_applicable_coupons
   0.03` + `shipping_quotes 0.02` returned `status: success`,
   over-budget attempts returned `blocked budget` with
   `required`/`remaining` — recorded before any signing).

   <figure>
   <img src="docs/assets/entrega/client-blocked-tool-over-budget.png" alt="Traces panel — allowed and budget-blocked tool calls">
   <figcaption>Traces panel — allowed calls returned success; over-budget attempts blocked before signing (<code>required</code>/<code>remaining</code> shown).</figcaption>
   </figure>

   And the settings store
   ([`client-user-settings-table.png`](docs/assets/entrega/client-user-settings-table.png):
   `user-settings` items with per-user `per_turn_spending_usdc`
   0.01 / 0.05 — the cap is data, configured outside chat).

   <figure>
   <img src="docs/assets/entrega/client-user-settings-table.png" alt="User settings table — per-turn spending caps">
   <figcaption>User-settings store — per-turn spending caps (0.01 / 0.05 USDC) are data, configured outside chat.</figcaption>
   </figure>

   **Wallet/key custody — how the private key is “stored” and who may
   sign.** There is no key file to store: KMS generates the keypair
   server-side and the private half never leaves AWS. The CDK stack
   creates a sign-only secp256k1 key (non-exportable by construction):

   ```ts
   // infra/src/stacks/kms.ts (KmsStack)
   this.key = new Key(this, 'Key', {
     keySpec: KeySpec.ECC_SECG_P256K1,   // secp256k1 — Ethereum curve
     keyUsage: KeyUsage.SIGN_VERIFY,     // sign/verify only; no export
     removalPolicy: RemovalPolicy.RETAIN,
   });
   ```

   `ECC_SECG_P256K1` + `SIGN_VERIFY` means KMS holds the private key
   in its HSM boundary; nobody can read, download, or copy it into
   `.env`. The wallet (payer) address is derived from the **public**
   key (`kms:GetPublicKey` → `keccak256(pubkey)[-20:]`, Plan 45 §4.4)
   and that address is what gets funded with Base Sepolia USDC.
   Signing is remote: the buyer signer sends only the EIP-712 digest
   (`MessageType=DIGEST`, `SigningAlgorithm=ECDSA_SHA_256`) and KMS
   returns the signature (`apps/buyer-api/src/buyer_api/signer.py`,
   `KmsSignerAdapter`) — the Lambda never holds key bytes.

   **Who may sign — one role only.** The key policy grants
   `kms:Sign` + `kms:GetPublicKey` to exactly one principal, the
   `buyer-payment` task role created in the same stack; its trust
   policy admits the compute principals that execute the buyer
   (`ecs-tasks.amazonaws.com`, plus `lambda.amazonaws.com` under
   `allowLambdaSign`, Plan 52 D5 — the deployed Lambda path):

   ```ts
   // infra/src/stacks/kms.ts — role + trust + key policy
   this.buyerPaymentRole = new Role(this, 'BuyerPaymentRole', {
     roleName: 'buyer-payment',
     assumedBy: props?.allowLambdaSign
       ? new CompositePrincipal(
           new ServicePrincipal('ecs-tasks.amazonaws.com'),
           new ServicePrincipal('lambda.amazonaws.com'),
         )
       : new ServicePrincipal('ecs-tasks.amazonaws.com'),
   });

   this.key.addToResourcePolicy(new PolicyStatement({
     actions: ['kms:Sign', 'kms:GetPublicKey'],
     principals: [new ArnPrincipal(this.buyerPaymentRole.roleArn)],
     resources: ['*'],
   }));
   ```

   Two honest notes for a reviewer: CDK’s default account-root
   enable-IAM statement is standard KMS boilerplate, not an extra
   Sign grant; and the human-local smoke script’s dotenvx env key
   (Plan 81 gap G-04) is a testnet operator tool on a *different*
   wallet — the production signer path above never touches plaintext
   key material.
5. **Scenario records (request · cap · result — reproduce on AWS).**
   Simulated catalog data throughout (240 seeded products, 13 coupons
   after catalog v2 + dedupe, PR #148/#171).
   KPI recomputed on the current
   oracle 2026-12-15 (n=7 benchmark cases): R$ 188.27 → R$ 185.67
   (−R$ 2.60, −1.4%); contributor PRIMEIRA30 (−R$ 18.20 on its case).
   This supersedes the 2026-12-13 slide figures after the catalog-v2
   shipping-stakes change (same figures in `presentation/data.md`).

   | Scenario | Request | Cap | Result |
   |---|---|---|---|
   | Useful purchase (flip) | “Onde esse fone sai mais barato…?” — paid data: PRIMEIRA30 via aggregator+store tools | ≥ 0.04 USDC funds the deciding tools | R$ 190.26 → **R$ 172.06** (−18.20); changing standard→pickup flips the freight term (R$ 180.29 → R$ 175.14), changing when the competitor wins |
   | Insufficient cap | Same request | 0.05 (then 0.03 after 0.03 spent) | At 0.05: aggregator 0.01 + store 0.03 settle (0.04), shipping 0.02 **blocked**, partial ranking reported (ACC-087…090). At 0.03-spent: further 0.02 blocked before signing even if chat authorizes (ACC-016) |
   | Free data sufficient | Product question answerable from the free catalog read | ≥ 0 with balance available | Correct commit, **zero paid calls, spend 0.00 USDC** (`public_only`, ACC-005) |

   Test-USDC spend is reported separately from simulated BRL prices:
   0.01 USDC settled for real (record in (2)); benchmark token cost in
   AWS ≈ US$ 0.23/full suite is AI inference cost, not USDC.

   **Evidence gaps (human to close — nothing invented):**
   (a) Fresh signed-in screenshots (chat answer, traces split,
   settings/tool toggles) — need invited-account credentials; the
   existing stills linked above carry fixture task ids.
   (b) A live spend-cap-refusal screenshot — blocked-purchase proof is
   the frozen scenario record (ACC-016/ACC-087…090), not a capture
   (same gap as `presentation/assets/plan-b/index.md`).
   (c) Plan 77 live chat sequences (2026-12-14, 4/10 PASS) predate later
   prompt/tool fixes; a fresh live run is the current-state record —
   the frozen ACC records above remain the acceptance proof.
6. **Economic viability.** `docs/plans/53-unit-economics.md`: seller
   margins 90% / 95% / 97% per call at 0.01/0.03/0.02 USDC (journey
   US$ 0.060 → US$ 0.057), CDP facilitator free for the first 1,000
   settles/month then US$ 0.001/tx (gas included), fixed-cost
   break-even ~39 journeys/month on Lambda (~965 on the Fargate+ALB
   baseline); monthly volumes 100…1M, sources/region/hypotheses in
   Plan 53 §7–§8 (seller vs buyer costs separated in §4). The Plan 06
   file named in Plans 05/08 was never created — Plan 53 is the landed
   cost report; see the doc map in `docs/README.md`.

---

## Tests

```bash
uv sync

# Seller tests (example; same uv run form for the other packages)
UV_NO_ENV_FILE=1 uv run pytest apps/seller-api/tests/test_402_response.py -q

# Benchmark (requires AWS credentials + Strands model)
UV_NO_ENV_FILE=1 uv run python -m benchmarks.run   # writes benchmarks/results.json
```

Ad-hoc forms set `UV_NO_ENV_FILE=1` so `uv` never loads a (possibly
encrypted) root `.env` — tests/benchmarks stay secret-free.

## Benchmark pico (Plan 82)

pico (S) — smoke/regression micro-benchmark, not leaderboard evidence
Pre-registered divergent-case rule (Plan 83 §5.7 / Plan 82 §3.2): cases chosen because paid data can flip the winner.

Two-tier paid-tools value bench (`benchmarks/pico.py`, cases in
`benchmarks/pico_cases.py`): the same cases run under three arms that
differ only in disabled paid tools — `z-no-paid` (sem ferramentas
pagas), `ab-agg-ship` (A+B aggregator+shipping), `full` (FULL) — same
0.05 USDC task cap, same model. Caps are per arm-run (ASM-CAP):
`pico-s` $0.10, `pico-m` $1.00, guarded preflight by HIGH-band
projections (`projected_arm_run_usd`). Headline KPI is the commit-penalized
bench score (100 × mean clamped per-case term against the oracle
references; the legacy §4.1 formula uses the freight-free
`z_reference_total`, while the `pico-m` table below uses the
Z-oracle-filled basis — see
[docs/references/pico-kpi-reference-definitions.md](docs/references/pico-kpi-reference-definitions.md)).
Commit-rates render in Wilson form `k/n = % [lo%, hi%]` (PICO-018). Results are
in-process with a simulated seller (oracle-priced shipping,
oracle-known coupons), n=1 per arm — not comparable to external
suites. Run records live in [benchmarks/LOG.md](benchmarks/LOG.md).

**Headline results — compact (pico-m, Z-oracle-filled basis, 20 cases
per cell; same format as presentation slides 5–6).** Detail tables and
definitions below; raw per-case rows in
`benchmarks/results_pico_m_budgets.json` (config `3a7f8d921d04`,
model `us.anthropic.claude-haiku-4-5-20251001-v1:0`).

*Budget 0.05 USDC — all arms:*

| Arm | Commits | Avg final (filled) | Diff vs Z-oracle | Score | Captured saving | Pass rate |
|---|---:|---:|---:|---:|---:|---:|
| **Z-oracle baseline** | — | **R$ 2.097,50** | R$ 0,00 | 0,00 | 0,00% | — |
| z-no-paid (Z) | 16/20 | R$ 2.097,50 | R$ 0,00 | 0,00 | 0,00% | 0% |
| ab-agg-ship (AB) | 20/20 | R$ 2.025,79 | −R$ 71,71 | 31,14 | 21,76% | 15% |
| full (FULL) | 18/20 | R$ 1.931,32 | −R$ 166,18 | 58,37 | 50,43% | 25% |
| **oracle_best** | **20/20** | **R$ 1.767,96** | **−R$ 329,54** | **100,00** | **100,00%** | **100%** |

*FULL arm across budgets (raising the task cap):*

| Arm | Commits | Avg final (filled) | Diff vs Z-oracle | Score | Captured saving | Pass rate |
|---|---:|---:|---:|---:|---:|---:|
| **Z-oracle baseline** | — | **R$ 2.097,50** | R$ 0,00 | 0,00 | 0,00% | — |
| FULL 0.05 | 18/20 | R$ 1.931,32 | −R$ 166,18 | 58,37 | 50,43% | 25% |
| FULL 0.10 | 20/20 | R$ 1.812,79 | −R$ 284,71 | 90,44 | 86,40% | 75% |
| FULL 0.20 | 20/20 | R$ 1.802,20 | −R$ 295,30 | 94,12 | 89,61% | 90% |
| **oracle_best** | **20/20** | **R$ 1.767,96** | **−R$ 329,54** | **100,00** | **100,00%** | **100%** |

Note: N=20 per cell; no-commit = Z-oracle fill; simulated catalog data;
not leaderboard evidence (`benchmarks/LOG.md`, 2026-12-16 COMPLETE
entry for budgets 0.05/0.10/0.20).

Per-case oracle product tables (S and M tiers) moved to the
[Appendix](#appendix--per-case-oracle-tables-s-and-m) at the end of this README
(every number kept verbatim).

### LATEST pico-s results

pico (S) — smoke/regression micro-benchmark, not leaderboard evidence

Latest attempt in [benchmarks/LOG.md](benchmarks/LOG.md) (2026-12-16,
post-Z-fix rerun, config `236df6817227`, model
`us.anthropic.claude-haiku-4-5-20251001-v1:0`, cap $0.15/arm-run):
COMPLETE 30/30 case-runs — Z R$ 2.217,83 (commit 9/10 = 90% [60%, 98%],
score 0,00) | AB R$ 2.172,58 (commit 10/10 = 100% [72%, 100%], score
15,55) | FULL R$ 2.263,23 (commit 8/10 = 80% [49%, 94%], score 36,31);
denominator 10/10. Sim-spend (x402-sim ledger, separate from AWS):
AB $0.45 total ($0.05/paid turn), FULL $0.36 ($0.04/paid turn), Z $0.
AWS tokens unmetered in runner; console readback pending — never
summed with x402. This entry supersedes the two earlier 2026-12-16
COMPLETE entries (pre-reframe FULL 1/10; post-reframe FULL 9/10) and
the BLOCKED/extraction-bug history (2026-12-15 no-credentials BLOCKED,
config `59317a81c748` @ f602f52, model `anthropic.claude-haiku-4-5`,
0 case-runs — retained as history in LOG.md, not rewritten).

n=10: ±26.3pp at p=.5; 10/10 licenses ≥72% only; no significance/precision claims.

x402 USDC (simulated test-USDC ledger, separate from AWS inference): Z $0.0000 | AB $0.4500 ($0.0500/paid turn) | FULL $0.3600 ($0.0400/paid turn)
AWS inference USD: projected per arm-run z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap; actuals not metered in-process / pending console readback — never summed with x402 USDC

### pico-m results

nano (M) — smoke/regression micro-benchmark, not leaderboard evidence

Config `3a7f8d921d04`, model `us.anthropic.claude-haiku-4-5-20251001-v1:0`,
20 cases per cell, budgets `0.05, 0.10, 0.20` (180 case-runs total;
raw per-case rows in `benchmarks/results_pico_m_budgets.json`).
This table uses the **Z-oracle-filled** KPI definition recorded in
[docs/references/pico-kpi-reference-definitions.md](docs/references/pico-kpi-reference-definitions.md).

**Reference definitions**

- `z_reference_total` — cheapest catalog list price `min(price_s)`, shipping **excluded**; mean over the 20 pico-m cases is R$ 2.093,07. Keep this only as the legacy Plan 82 §4.1 score/diff reference.
- **Z-oracle** (`commits.z.total`) — commit at the min-list-price store, priced with oracle shipping for the case's CEP/method; mean over the 20 cases is **R$ 2.097,50**. This is the baseline row below and the fill-in value for no-commit cases.
- `oracle_best_total` — FULL-best store + best applicable coupon + shipping; mean over the 20 cases is **R$ 1.767,96**. The bottom reference row below is the perfect arm: by definition 20/20 commits, score 100, captured saving 100%, pass rate 100%.

**Column definitions and fill-in**

- `Commits` — cases with at least one commit out of 20.
- `Avg final (filled)` — mean over **all 20 cases** of `compute_final_price(last_commit, inv)` when the arm committed, otherwise that case's **Z-oracle** total. Filling missing commits with Z-oracle prevents low-commit arms from looking cheaper by dropping expensive cases.
- `Diff vs Z-oracle` — `Avg final (filled) − R$ 2.097,50`; negative is saving.
- `Score (Z-oracle basis)` — `100 × mean(clamp((Z-oracle − filled_total) / (Z-oracle − oracle_best_total), 0, 1))` over all 20 cases (all have positive denominator, minimum R$ 15,73); a no-commit filled at Z-oracle scores 0 for that case.
- `Captured saving` — `100 × (R$ 2.097,50 − Avg final (filled)) / (R$ 2.097,50 − R$ 1.767,96)`.
- `Pass rate` — diagnostic vs the FULL-best expected commit via `FinalPriceEvaluator` (1 iff price matches within R$ 0,01).

| Budget | Arm | Commits | Avg final (filled) | Diff vs Z-oracle | Score (Z-oracle basis) | Captured saving | Pass rate |
|---:|---|---:|---:|---:|---:|---:|---:|
| — | **Z-oracle baseline** | — | **R$ 2.097,50** | R$ 0,00 | 0,00 | 0,00% | — |
| 0.05 | z-no-paid | 16/20 | R$ 2.097,50 | R$ 0,00 | 0,00 | 0,00% | 0% |
| 0.05 | ab-agg-ship | 20/20 | R$ 2.025,79 | −R$ 71,71 | 31,14 | 21,76% | 15% |
| 0.05 | full | 18/20 | R$ 1.931,32 | −R$ 166,18 | 58,37 | 50,43% | 25% |
| 0.10 | z-no-paid | 15/20 | R$ 2.097,50 | R$ 0,00 | 0,00 | 0,00% | 0% |
| 0.10 | ab-agg-ship | 20/20 | R$ 2.021,48 | −R$ 76,02 | 26,93 | 23,07% | 15% |
| 0.10 | full | 20/20 | R$ 1.812,79 | −R$ 284,71 | 90,44 | 86,40% | 75% |
| 0.20 | z-no-paid | 14/20 | R$ 2.097,50 | R$ 0,00 | 0,00 | 0,00% | 0% |
| 0.20 | ab-agg-ship | 20/20 | R$ 2.076,17 | −R$ 21,33 | 21,93 | 6,47% | 10% |
| 0.20 | full | 20/20 | R$ 1.802,20 | −R$ 295,30 | 94,12 | 89,61% | 90% |
| — | **oracle_best** | **20/20** | **R$ 1.767,96** | **−R$ 329,54** | **100,00** | **100,00%** | **100%** |

---

## Appendix — per-case oracle tables (S and M)

Full per-case oracle arm-best totals, relocated verbatim from the
Benchmark section. Reference means: Z-oracle (pico-m, 20 cases)
R$ 2.097,50; `oracle_best_total` mean R$ 1.767,96 (see Benchmark
definitions). Asymmetry note (§4.1): `z_reference_total` excludes
freight (cheapest list price `min(price_s)`), while
`oracle_best_total` and every actual total include shipping.

### pico (S) products (oracle arm-best totals)

pico (S) — smoke/regression micro-benchmark, not leaderboard evidence
Pre-registered divergent-case rule (Plan 83 §5.7 / Plan 82 §3.2): cases chosen because paid data can flip the winner.

| Product | Name | Brand | Flavour | CEP | Profile | Z best | AB best | FULL best | FULL store | FULL coupon |
|---|---|---|---|---|---|---|---|---|---|---|
| prod_1008el3x9 | Samsung Galaxy S25 256GB | Samsung | phones | 01310-000 | standard | R$ 3.329,85 | R$ 2.830,37 | R$ 2.739,38 | china_store | TECH25 |
| prod_1017el7b2 | Apple Watch Series 11 45mm | Apple | smart-home | 01310-000 | first_purchase_libre | R$ 2.924,68 | R$ 2.485,98 | R$ 2.391,63 | china_store | TECH25 |
| prod_3014fu5b8 | Elements Astra Gaming Desk | Elements | gaming | 20000-000 | standard | R$ 1.631,52 | R$ 1.308,80 | R$ 1.307,26 | mara_stores | CASA20 |
| prod_3023fu1t3 | Multilaser Gaming Desk | Multilaser | gaming | 20000-000 | standard | R$ 1.326,02 | R$ 1.085,59 | R$ 1.060,82 | mara_stores | CASA20 |
| prod_3010fu4r2 | Herman Miller Sayl Office Chair | Herman Miller | other | 01310-000 | standard | R$ 3.668,65 | R$ 3.506,99 | R$ 3.288,71 | mara_stores | CASA20 |
| prod_3007fu8x4 | DXRacer Formula Gaming Chair | DXRacer | gaming | 01310-000 | standard | R$ 1.390,35 | R$ 1.184,11 | R$ 1.112,28 | mara_stores | CASA20 |
| prod_2009hw6t8 | AMD Ryzen 7 5800X3D Processor | AMD | other | 01310-000 | standard | R$ 2.135,38 | R$ 1.941,37 | R$ 1.922,67 | libre_store | GAMER10 |
| prod_3016fu6f7 | Husky Gaming G500 Chair | Husky | gaming | 01310-000 | standard | R$ 919,48 | R$ 767,46 | R$ 729,10 | mara_stores | CASA20 |
| prod_4019so6f9 | Microsoft Office Home & Student 2024 | Microsoft | other | 01310-000 | standard | R$ 936,22 | R$ 861,94 | R$ 815,41 | mara_stores | JOGO20 |
| prod_1008el3x9 | Samsung Galaxy S25 256GB | Samsung | phones | 01310-000 | first_purchase_libre | R$ 3.329,85 | R$ 2.830,37 | R$ 2.744,53 | china_store | TECH25 |

Asymmetry note (§4.1): `z_reference_total` excludes freight (cheapest list price `min(price_s)`), while `oracle_best_total` and every actual total include shipping; the Z column is the reference. Score and diff deliberately use this asymmetry — paid arms are credited with freight+coupon savings against the free list-price floor.


### nano (M) products (oracle arm-best totals)

nano (M) — smoke/regression micro-benchmark, not leaderboard evidence
Pre-registered divergent-case rule (Plan 83 §5.7 / Plan 82 §3.2): cases chosen because paid data can flip the winner.

| Product | Name | Brand | Flavour | CEP | Profile | Z best | AB best | FULL best | FULL store | FULL coupon |
|---|---|---|---|---|---|---|---|---|---|---|
| prod_1008el3x9 | Samsung Galaxy S25 256GB | Samsung | phones | 01310-000 | standard | R$ 3.329,85 | R$ 2.830,37 | R$ 2.739,38 | china_store | TECH25 |
| prod_1017el7b2 | Apple Watch Series 11 45mm | Apple | smart-home | 01310-000 | first_purchase_libre | R$ 2.924,68 | R$ 2.485,98 | R$ 2.391,63 | china_store | TECH25 |
| prod_3014fu5b8 | Elements Astra Gaming Desk | Elements | gaming | 20000-000 | standard | R$ 1.631,52 | R$ 1.308,80 | R$ 1.307,26 | mara_stores | CASA20 |
| prod_3023fu1t3 | Multilaser Gaming Desk | Multilaser | gaming | 20000-000 | standard | R$ 1.326,02 | R$ 1.085,59 | R$ 1.060,82 | mara_stores | CASA20 |
| prod_3010fu4r2 | Herman Miller Sayl Office Chair | Herman Miller | other | 01310-000 | standard | R$ 3.668,65 | R$ 3.506,99 | R$ 3.288,71 | mara_stores | CASA20 |
| prod_3007fu8x4 | DXRacer Formula Gaming Chair | DXRacer | gaming | 01310-000 | standard | R$ 1.390,35 | R$ 1.184,11 | R$ 1.112,28 | mara_stores | CASA20 |
| prod_2009hw6t8 | AMD Ryzen 7 5800X3D Processor | AMD | other | 01310-000 | standard | R$ 2.135,38 | R$ 1.941,37 | R$ 1.922,67 | libre_store | GAMER10 |
| prod_3016fu6f7 | Husky Gaming G500 Chair | Husky | gaming | 01310-000 | standard | R$ 919,48 | R$ 767,46 | R$ 729,10 | mara_stores | CASA20 |
| prod_4019so6f9 | Microsoft Office Home & Student 2024 | Microsoft | other | 01310-000 | standard | R$ 936,22 | R$ 861,94 | R$ 815,41 | mara_stores | JOGO20 |
| prod_1008el3x9 | Samsung Galaxy S25 256GB | Samsung | phones | 01310-000 | first_purchase_libre | R$ 3.329,85 | R$ 2.830,37 | R$ 2.744,53 | china_store | TECH25 |
| prod_1012el2n8 | Amazon Fire TV Stick HD | Amazon | smart-home | 01310-000 | standard | R$ 332,48 | R$ 303,74 | R$ 299,23 | libre_store | ELETRO10 |
| prod_1023el4a9 | Amazon Echo Show 5 (3rd Generation) | Amazon | smart-home | 20000-000 | standard | R$ 549,80 | R$ 467,33 | R$ 452,47 | china_store | TECH25 |
| prod_1021el6j4 | Anker Soundcore P20i True Wireless Earbuds | Anker | audio | 20000-000 | standard | R$ 186,82 | R$ 175,65 | R$ 171,09 | libre_store | ELETRO10 |
| prod_1008el3x9 | Samsung Galaxy S25 256GB | Samsung | phones | 01310-000 | standard | R$ 3.329,85 | R$ 2.830,37 | R$ 2.744,53 | china_store | TECH25 |
| prod_1017el7b2 | Apple Watch Series 11 45mm | Apple | smart-home | 01310-000 | standard | R$ 2.924,68 | R$ 2.485,98 | R$ 2.386,48 | china_store | TECH25 |
| prod_1017el7b2 | Apple Watch Series 11 45mm | Apple | smart-home | 01310-000 | standard | R$ 2.924,68 | R$ 2.485,98 | R$ 2.391,63 | china_store | TECH25 |
| prod_3010fu4r2 | Herman Miller Sayl Office Chair | Herman Miller | other | 01310-000 | first_purchase_libre | R$ 3.668,65 | R$ 3.506,99 | R$ 3.288,71 | mara_stores | CASA20 |
| prod_3010fu4r2 | Herman Miller Sayl Office Chair | Herman Miller | other | 01310-000 | standard | R$ 3.660,40 | R$ 3.501,84 | R$ 3.288,71 | mara_stores | CASA20 |
| prod_3007fu8x4 | DXRacer Formula Gaming Chair | DXRacer | gaming | 01310-000 | first_purchase_libre | R$ 1.390,35 | R$ 1.184,11 | R$ 1.112,28 | mara_stores | CASA20 |
| prod_3007fu8x4 | DXRacer Formula Gaming Chair | DXRacer | gaming | 01310-000 | standard | R$ 1.390,35 | R$ 1.178,96 | R$ 1.112,28 | mara_stores | CASA20 |

Asymmetry note (§4.1): `z_reference_total` excludes freight (cheapest list price `min(price_s)`), while `oracle_best_total` and every actual total include shipping; the Z column is the reference. Score and diff deliberately use this asymmetry — paid arms are credited with freight+coupon savings against the free list-price floor.


---

## License

MIT — see [LICENSE](LICENSE). Internship challenge (phase 2, agentic payments with x402); business data is simulated and payments run on Base Sepolia testnet.
