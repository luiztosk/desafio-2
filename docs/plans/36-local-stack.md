# 36 — Local-first runtime stack (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D11 as written;
> Q1–Q7 all decided as recommended (§5 gate record).** This spec is the
> slice's frozen acceptance (D9). No `.feature` file is changed by
> this document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance, author ≠
> reviewer), Plan 12 Phase 4.6 note (infra seeding done; app stacks and
> Dynamo consumption landed PRs #22/#23 — AWS deployment later, local
> runtime first per human direction 2026-12-11), Plan 15 (roles/loops),
> Plan 19 §2/§5 (path-disjoint parallel slices; one human gate at a time),
> Plan 25 (D1 four-table schemas; D2 seed mapping; §5.4 seller serves
> sim-data in-process, not DynamoDB), Plan 31 (D2 infra-local shim
> proposal deferred there, adopted here for local only; D3 env honesty),
> Plan 32 (PR #22: buyer `_resolve_ledger` env composition, landed).
> Provenance: `gauntlet_specifier`, 2026-12-11; loop count 0; branch
> `slice/local-stack` at base `main @ ae11e18` (verified, clean tree).
> Plans 34/35 do not exist on this base (in-flight elsewhere) — this spec
> does not depend on them.

**Goal.** Get 4.6 off the ground LOCALLY first: one `docker compose`
stack under `infra/local/` boots DynamoDB Local, the seller API, the
buyer API, and the web dev server; a one-shot init service creates the
four Plan 25 D1 tables and seeds them; a verbatim curl smoke proves
offers → 402 → locally-faked paid resource, buyer chat/settings with a
dummy Bearer token, and web 200 — with **no Sepolia money movement, no
LLM, and zero production-code edits in `apps/**`**. AWS deployment is a
later slice (§9).

## 1. Verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `git` | HEAD `ae11e18`, branch `slice/local-stack`, clean tree at start. |
| `apps/seller-api/src/seller_api/main.py` | Module-level `app = create_app()` line 600. `create_app(*, seller_address=None, facilitator=None, replay_store=None, facilitator_url=None)` lines 480–486. Defaults: `SELLER_ADDRESS` env or zero address (`"0x"+"00"*20`, line 490); `HttpFacilitatorAdapter(facilitator_url)` → `facilitator_url or os.getenv("FACILITATOR_URL") or DEFAULT_FACILITATOR_URL` (the x402 lib CDP URL, lines 328–331). Routes: `GET /offers` free (3 routes/prices/coverage, lines 503–518); paid `GET /agregador/cupons`, `POST /loja/cupons/aplicaveis`, `POST /entregas/cotacoes`. Import injection seam is `FacilitatorPort` (Protocol, lines 285–290: `verify(payload, requirements) -> VerifyResult`, `settle(...) -> SettleResult`); gate is proof → replay → verify → settle, fail-closed 402 on any facilitator exception/mismatch (lines 427–467). Serves `sim_data` in-process (`CATALOG`/`COUPON_DB`, lines 40–41) — reads **no** DynamoDB. |
| `apps/seller-api/tests/conftest.py:26–62,79–88` | `FakeFacilitator` test double: valid by default, echoes given requirements, records calls, settle-success default. `build_client()` wires `create_app(seller_address=TEST_SELLER, facilitator=fake, replay_store=InMemoryReplayStore())`. Paid happy path in tests = any distinct non-empty proof header (`X-PAYMENT: proof-...` / `PAYMENT-SIGNATURE`), distinct per call because of the replay store (`test_resources.py:19–26`, `test_402_response.py:60–62`). Unpaid 402: `x402Version=2` body, accepts amounts `10000`/`30000`/`20000`, `PAYMENT-REQUIRED` header decoding to the same body (`test_402_response.py:28–48`). |
| `apps/buyer-api/src/buyer_api/main.py` | **No module-level app.** `create_app(*, verify_fn=None, settings_store=None, session_store=None, ledger=None, dynamo_client=None, turn_runner REQUIRED, remaining_credits=1000)` lines 227–236. Auth fails closed: `CognitoAuthorizer("", "", "", verify_fn=verify_fn)` line 245; `verify_fn=None` → `_default_verify` raises `NotImplementedError` → 401. `POST /chat` + `PUT /settings` only (lines 251–299). Importing the module never imports `strands` (pinned by test). |
| Ledger composition (PR #22, Plan 32) | `main.py:196–224`: `_resolve_ledger` reads `LEDGER_BACKEND=memory\|dynamo` (unset/`""`→memory, unknown→`ValueError`); table `DYNAMODB_TASK_LEDGER_TABLE` default `"task-ledger"`; `_dynamo_client_for` → `boto3.client("dynamodb", region_name=AWS_REGION or None, endpoint_url=DYNAMODB_ENDPOINT_URL or None)`. End-to-end honored: `LEDGER_BACKEND=dynamo` + `DYNAMODB_ENDPOINT_URL=http://dynamodb-local:8000` selects `DynamoLedger` over a real client with **no `apps/**` edit**. Explicit `ledger=`/`dynamo_client=` injection still wins (`test_ledger_composition.py`). |
| `apps/buyer-api/src/buyer_api/auth.py` | `verify_fn: Callable[[str], dict[str, Any]]` contract (line 35). Missing Bearer → 401 `"Missing bearer token"` before `verify_fn` is called (lines 50–55); any `verify_fn` exception → 401 (lines 56–63). Claims must carry non-empty string `sub` (`main.py:69–77`, else 401 `"Missing subject claim"`). |
| Buyer test seams (reuse sources) | `tests/test_chat.py:52–55` `fake_verify(token)` raising `ValueError` on unknown token; `SpyRunner` lines 82–103 (`run(request) -> TurnOutcome(text="ok", ...)`, records `TurnRequest`s); `tests/test_ledger_composition.py:230–243` `CapturingRunner` (`TurnOutcome(text="ok")`). `TurnRunner` Protocol `turn_runner.py:66–69`; `TurnOutcome` dataclass lines 54–63 (defaults `status="completed"`, empty commits/blocked/unsettled). Production `StrandsTurnRunner` composition (Plan 31's 4.4c-b) has **not** landed — the local shim must not use it. |
| `apps/buyer-api/src/buyer_api/paid.py`, `signer.py` | Seller URL is an injected constructor arg only (`HttpxSellerTransport(base_url)`, `paid.py:88`) — **no env read anywhere in buyer for the seller URL** (grep-verified; Plan 31 D3 `SELLER_API_URL` is a named placeholder read by nothing). `signer.py:46–47` reads `X402_KMS_KEY_ID`/`SELLER_ADDRESS` at import, but the local fake runner never constructs a signer, executor, or transport. |
| `apps/web` | Vite 5 (`vite ^5.4.0`) + React 18; scripts `dev`/`build`/`preview` (`package.json:6–8`). `vite.config.ts:8–22`: `VITE_BUYER_API_TARGET` default `http://localhost:8000`; proxies `/buyer-api/*` → buyer `/chat`/`/settings` (prefix stripped) for both `server` and `preview`. No `dist/` committed; `node_modules` absent in this worktree. |
| `infra/src/seed/seed-dynamodb.ts` | Write mode line 67: `new DynamoDBClient({})` — **no endpoint config**. `BatchWriteItemCommand` only; tables assumed pre-existing. DynamoDB Local starts empty → create-table step required (§3 D6). Mapping/snapshot (`mapping.ts` `productToItem`/`couponToItem`, `snapshot.ts` 104 products / 10 coupons) are pure and reusable. |
| JS SDK endpoint env (inspected 2026-12-11) | `@aws-sdk/client-dynamodb@3.1189.0` tarball inspected (`DynamoDBClient.js`, `endpoint/EndpointParameters.js`, `endpoint/endpointResolver.js`): the client package reads **no** `DYNAMODB_ENDPOINT_URL` and no `AWS_ENDPOINT_URL_DYNAMODB`; the endpoint arrives only via the explicit client option `endpoint` (built-in param `Endpoint`). Whether a transitive Smithy runtime layer honors a generic endpoint env var was **not** established from this package. **Verdict: UNKNOWN for env-auto-honor; `DYNAMODB_ENDPOINT_URL` (the Python/boto3 name) is definitely not the JS mechanism.** Design around it: the local init wrapper passes `endpoint` explicitly (D6). No edit to `infra/src/seed/**` is needed or proposed. |
| Python packaging | Root `pyproject.toml` is a uv workspace (`package=false`); members `packages/shared-python`, `packages/sim-data`, `apps/seller-api`, `apps/buyer-api`. Seller deps: `fastapi>=0.165,<1`, `uvicorn>=0.56,<1`, `x402[fastapi]==2.31.0`, `pydantic>=2.10,<3`, `shared-python`, `sim-data`. Buyer deps: `fastapi`, `strands-agents>=1.69,<2`, `boto3>=1.35,<2`, `x402==2.31.0`, `httpx`, `shared-python`. All `requires-python>=3.13`, hatchling `packages=["src/..."]`. No Dockerfile exists anywhere in the repo. |
| Environment | Docker 29.9.2-ce, Compose 5.8.0 present (principal-verified; re-verified this session). `amazon/dynamodb-local:2.6.1` manifest-inspected OK (published, amd64+arm64) — pin `2.6.1`, never `latest`. `infra/node_modules` and `apps/web/node_modules` absent (init/web services install their own). |
| `.env.example` (current) | Names only, empty placeholders (`AWS_REGION`, `COGNITO_*`, `SELLER_ADDRESS=0x`, `X402_KMS_KEY_ID=`, `DYNAMODB_*_TABLE=`, `SELLER_API_BASE_URL=`, `STRANDS_MODEL=`). Local additions append a clearly-marked local section; existing lines untouched (D7). |

## 2. Decisions

### D1 — Compose placement: `infra/local/docker-compose.yml`

**Recommend `infra/local/docker-compose.yml`** (not repo root). Rationale:
repo convention keeps deployable infra under `infra/**` (CDK stacks,
seed); Plan 31 D2 already proposes infra-local runtime shims, and this
slice's guard (D11) scopes all new runtime files to `infra/local/**`.
A root-level compose file would invite root-config collisions
(`pyproject.toml`/`uv.lock` territory, Plan 19 §2) and blur the
boundary between the CDK stacks in `infra/src/**` and local-only
runtime. Relative paths in the compose file are therefore one level
deeper (`../..` = repo root) — pinned in D3/D5 build contexts.
*Rejected:* root `docker-compose.yml` (root-config collision surface,
no convention supporting it today). Gate question Q1.

### D2 — Services and pinned ports/images

Five services, four long-running + one one-shot profile:

| Service | Image / build | Container port | Host port | Profile |
|---|---|---|---|---|
| `dynamodb-local` | `amazon/dynamodb-local:2.6.1` (pinned, manifest-verified) | 8000 | **8002** | — (default) |
| `seller-api` | build `infra/local/Dockerfile.seller` (D3) | 8001 | **8001** | — |
| `buyer-api` | build `infra/local/Dockerfile.buyer` (D4) | 8000 | **8000** | — |
| `web` | build `infra/local/Dockerfile.web` (D5) | 5173 | **5173** | — |
| `init` | build `infra/local/Dockerfile.init`, one-shot (D6) | — | — | `init` profile only |

Host-port rationale: buyer host **8000** matches the `vite.config.ts`
default target `http://localhost:8000` byte-for-byte, so the web dev
server works identically on host and in compose. Seller **8001** and
DynamoDB host **8002** avoid the buyer port and the DynamoDB-Local
default 8000 collision on the host. Inside the compose network all
services use service names (`dynamodb-local:8000`, `buyer-api:8000`).

No facilitator service: the facilitator is faked in-process by the
seller shim (D3/D7). No healthchecks are invented for the apps (neither
app exposes a `/health` route); liveness is proven by the smoke curls
themselves (D8). `init` retries table creation until DynamoDB Local
answers (D6), so no `depends_on: condition: service_healthy` is needed.

### D3 — Seller service: `infra/local/` shim + Dockerfile, fake facilitator

**No `apps/**` edit.** New file `infra/local/seller_app.py` (LOCAL-ONLY,
loud header comment — must never be copied into a production image):

```python
# LOCAL-ONLY composition shim (Plan 36 D3). Never used in production/AWS.
import os
from seller_api.main import SettleResult, VerifyResult, create_app

class LocalFakeFacilitator:
    """Mirrors apps/seller-api/tests/conftest.py FakeFacilitator defaults:
    verify valid echoing requirements; settle success. No network, no money."""
    def verify(self, payload, requirements):
        return VerifyResult(is_valid=True, requirements=requirements)
    def settle(self, payload, requirements):
        return SettleResult(success=True)

app = create_app(facilitator=LocalFakeFacilitator())
```

`create_app()` with no `seller_address` keeps the landed env reading
(`SELLER_ADDRESS`, D7 dummy) and the landed `InMemoryReplayStore`.
`FACILITATOR_URL` is set to **nothing** in compose (unused on the fake
path; `HttpFacilitatorAdapter` is never constructed because
`facilitator=` is injected). There is deliberately **no env seam to
swap the fake off** in this slice: the module-level `app` in
`seller_api.main` uses the real CDP adapter, and the shim exists
precisely to avoid it. Live facilitator = the parallel live-smoke
slice, out of scope (§9).

`infra/local/Dockerfile.seller` — build context repo root
(`context: ../..`, `dockerfile: infra/local/Dockerfile.seller`):

- Base `python:3.13-slim`; `WORKDIR /app`.
- `COPY` only the import closure: `packages/shared-python/src`,
  `packages/sim-data/src`, `apps/seller-api/src/seller_api`,
  `infra/local/seller_app.py`.
- `pip install` the third-party deps with the exact ranges from
  `apps/seller-api/pyproject.toml` (`fastapi>=0.165,<1`,
  `uvicorn>=0.56,<1`, `x402[fastapi]==2.31.0`, `pydantic>=2.10,<3`) —
  the coder records resolved versions in the handoff. Workspace
  packages are **not** pip-installed; they are importable via
  `PYTHONPATH=/app/packages/shared-python/src:/app/packages/sim-data/src:/app/apps/seller-api/src:/app/infra/local`.
- `EXPOSE 8001`; `CMD ["uvicorn", "seller_app:app", "--host", "0.0.0.0", "--port", "8001"]`.

*Rejected:* serving the module-level `seller_api.main:app` directly —
it constructs `HttpFacilitatorAdapter` against the CDP facilitator URL
and paid routes would attempt real Sepolia verification (D7).
*Rejected:* `uv sync` of the whole workspace in-image — heavier, and
the root lockfile/workspace layout is forbidden territory (D11);
the PYTHONPATH closure above is the smallest honest packaging.

### D4 — Buyer service: `infra/local/` composition shim, fake verify + fake runner

**No `apps/**` edit needed — this is the critical seam, verified.**
`create_app` requires `turn_runner` and fails closed without
`verify_fn`, so the shim supplies both, reusing the exact test seams:

New file `infra/local/buyer_app.py` (LOCAL-ONLY, loud header):

```python
# LOCAL-ONLY composition shim (Plan 36 D4). Never used in
# production/AWS: accepts any Bearer token and never calls an LLM.
from buyer_api.main import create_app
from buyer_api.turn_runner import TurnOutcome

def local_verify_fn(token: str) -> dict:
    """verify_fn contract (auth.py:35): token -> claims with sub.
    Mirrors tests/test_chat.py:52-55 fake_verify's contract; locally ANY
    non-empty token maps to the fixed local subject. Missing Bearer is
    still rejected 401 by CognitoAuthorizer before this is called."""
    if not token.strip():
        raise ValueError("invalid token")
    return {"sub": "local-user"}

class LocalDeterministicRunner:
    """Mirrors SpyRunner/CapturingRunner (test_chat.py:82-103):
    one canned outcome, no LLM, no tools, no payment, no commits."""
    def run(self, request):
        return TurnOutcome(text="local smoke: deterministic turn complete")

app = create_app(
    verify_fn=local_verify_fn,
    turn_runner=LocalDeterministicRunner(),
    remaining_credits=1000,
)
```

Ledger: **not** passed explicitly — env composition (PR #22) resolves
it: compose sets `LEDGER_BACKEND=dynamo`,
`DYNAMODB_ENDPOINT_URL=http://dynamodb-local:8000`,
`DYNAMODB_TASK_LEDGER_TABLE=task-ledger`, `AWS_REGION=us-east-1`,
dummy `AWS_ACCESS_KEY_ID=local` / `AWS_SECRET_ACCESS_KEY=local`
(boto3 default chain reads them; DynamoDB Local ignores their values).
`X402_KMS_KEY_ID=` (empty) is set for honesty — read at import by
`signer.py`, never used by the fake runner. Settings/session stores
stay the factory defaults (in-memory; per-process local smoke only —
recorded as a known local limitation, §9 R3).

Honesty notes pinned:

- `local_verify_fn` accepting any token is a **local-only deviation**
  from the test fake's token map; it is acceptable only because the
  shim lives under `infra/local/` and is reachable only via the local
  compose file. It must never become an `apps/**` default (R1).
- The fake runner reports no `unsettled`, reserves nothing, and makes
  no seller call — `/chat` proves auth → session → settings → cap copy
  (`set_cap` into DynamoDB via the resolved ledger) → runner → response
  shape, nothing more. No live LLM wiring enters this slice (Q3).
- If the coder finds any `apps/**` change unavoidable, that is STOP +
  escalate as a gate question (Q6) — expected cause: none.

`infra/local/Dockerfile.buyer` — same shape as D3: base
`python:3.13-slim` (note: buyer `requires-python>=3.13`, same base),
context repo root; copies `packages/shared-python/src`,
`apps/buyer-api/src/buyer_api`, `infra/local/buyer_app.py`; pip
installs buyer third-party ranges verbatim from
`apps/buyer-api/pyproject.toml` (`fastapi`, `boto3>=1.35,<2`,
`x402==2.31.0`, `httpx`, `strands-agents>=1.69,<2`, `pydantic`) — the
strands dependency is installed to mirror the declared closure but the
fake runner path never imports/invokes it (the landed import-isolation
pin guarantees `buyer_api.main` imports without `strands`).
`PYTHONPATH=.../shared-python/src:.../buyer-api/src:/app/infra/local`;
`CMD uvicorn buyer_app:app --host 0.0.0.0 --port 8000`.

### D5 — Web service: Vite dev server

**Recommend the dev server** for local-first iteration:
`infra/local/Dockerfile.web` — base `node:20-slim` (Vite 5 compatible),
context `../../apps/web`, copies `package.json` (+lockfile if present),
`npm install`, copies the app sources; compose environment
`VITE_BUYER_API_TARGET=http://buyer-api:8000`; command
`npm run dev -- --host 0.0.0.0 --port 5173`. A bind mount of
`apps/web` over the workdir (with an anonymous volume over
`/app/node_modules`) is specified so host edits live-reload — the
standard local-dev shape; preview/production build stays a later
 concern (§9). The proxy path is identical for dev and preview
(`vite.config.ts:21–22`), so this choice costs nothing to revisit.
*Rejected:* `vite build` + `vite preview` — frozen artifact, slower
loop, and `dist/` handling is Plan 31's deferred WebStack concern, not
local-first's. Gate question Q4.

### D6 — Seeding: one-shot `init` service (create tables + seed), explicit endpoint

DynamoDB Local starts empty and `seed-dynamodb.ts` only BatchWrites —
so init must first create the four Plan 25 D1 tables, then seed the two
sim-data tables. One service, profile `init`, files all under
`infra/local/`:

- `infra/local/Dockerfile.init` — base `node:20-slim`, context
  `../../infra`; copies `package.json`/`tsconfig.json`, `npm install`
  (exact pins already in `infra/package.json`, incl.
  `@aws-sdk/client-dynamodb 3.1189.0`), copies `src/` (+`test/` so the
  tsconfig include resolves), `COPY` the wrapper
  `infra/local/init.cjs` to `/app/local/init.cjs`, runs the pinned
  build (`npm run build` = `tsc`, emits `dist/src/seed/mapping.js` +
  `snapshot.js`). Entrypoint: `infra/local/init-entrypoint.sh` →
  `node local/init.cjs` (the build runs at image build time, not per
  boot, so `up --profile init` is fast and offline after first pull).
- `infra/local/init.cjs` (CommonJS `require` — avoids the SDK's
  ESM/CJS interop surface; compiled infra output is CJS):
  1. Construct `DynamoDBClient` with **explicit** options:
     `endpoint: process.env.DYNAMODB_LOCAL_ENDPOINT ?? "http://dynamodb-local:8000"`,
     `region: process.env.AWS_REGION ?? "us-east-1"`,
     `credentials: { accessKeyId: "local", secretAccessKey: "local" }`
     (dummy local-only values; overridable via env, never real keys).
     This is the design-around for the §1 UNKNOWN: no env auto-honor
     is assumed anywhere.
  2. Create-table step with retry (up to 30 attempts × 2 s on
     connection errors; `ResourceInUseException` = already exists →
     continue) for exactly the Plan 25 D1 schemas, all
     `BillingMode: PAY_PER_REQUEST`:

     | Table | Key schema |
     |---|---|
     | `task-ledger` | `pk` (S, HASH), `sk` (S, RANGE) |
     | `user-settings` | `user_id` (S, HASH) |
     | `product-catalog` | `product_id` (S, HASH) |
     | `coupons` | `coupon_code` (S, HASH) |

  3. Seed step reusing the **same TS mapping/snapshot**: `require` the
     compiled `dist/src/seed/mapping.js` (`productToItem`,
     `couponToItem`) and `dist/src/seed/snapshot.js`
     (`SEED_PRODUCTS`/`SEED_COUPONS`); BatchWrite in chunks of 25 with
     the same `UnprocessedItems` retry-to-5 semantics as
     `seed-dynamodb.ts` (that file runs `main()` on import and cannot
     be imported as a library — the small write loop is duplicated in
     the local wrapper only, conversion logic is **not** duplicated).
     Prints pinned lines: `product-catalog: 104 items`,
     `coupons: 10 items`, `total: 114 items` (counts derived from the
     mapped arrays, mirroring Plan 25 D4).
  4. Exits 0 on success, non-zero with the error on failure.

`infra/src/seed/seed-dynamodb.ts` is **not edited** — the wrapper
exists because that file's write mode cannot accept an endpoint.
Editing it (e.g. `endpoint: process.env.DYNAMODB_LOCAL_ENDPOINT` in
the `DynamoDBClient` constructor) is recorded as the alternative in
gate question Q5 and requires explicit approval to touch `infra/src/**`.
Table names honor `PRODUCT_CATALOG_TABLE`/`COUPONS_TABLE` env exactly
like the landed seed script (defaults = pinned physical names).

### D7 — Environment wiring (names + dummy local values only)

Compose `environment` is the source of truth for the local stack;
`.env.example` gains a clearly-commented LOCAL-ONLY section with the
same names and dummy values (append-only; existing lines untouched;
never real keys/addresses anywhere):

| Service | Variable | Local value | Reader / honesty |
|---|---|---|---|
| seller-api | `SELLER_ADDRESS` | `0x1111111111111111111111111111111111111111` (dummy, mirrors test `TEST_SELLER`) | Read by `create_app` (line 490). LOCAL-ONLY dummy — receives no funds, ever. |
| seller-api | `FACILITATOR_URL` | *(unset)* | Unused: fake injected (D3). Deliberately absent so no code path can reach a live facilitator. |
| buyer-api | `LEDGER_BACKEND` | `dynamo` | `_resolve_ledger` (PR #22 seam). |
| buyer-api | `DYNAMODB_ENDPOINT_URL` | `http://dynamodb-local:8000` | `_dynamo_client_for`. |
| buyer-api | `DYNAMODB_TASK_LEDGER_TABLE` | `task-ledger` | `_resolve_ledger` (also the default). |
| buyer-api | `AWS_REGION` | `us-east-1` | `_dynamo_client_for` `region_name`. |
| buyer-api | `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | `local` / `local` | boto3 default chain; DynamoDB Local ignores values. Dummy only. |
| buyer-api | `X402_KMS_KEY_ID` | *(empty)* | Import-time read in `signer.py`; unused by fake runner. |
| buyer-api | `SELLER_API_URL` | *(unset)* | **Read by nothing today** (Plan 31 D3 placeholder). Not set in compose — inventing wiring for it is out of scope. |
| init | `DYNAMODB_LOCAL_ENDPOINT` | `http://dynamodb-local:8000` | Local wrapper only (D6). |
| init | `AWS_REGION`, `PRODUCT_CATALOG_TABLE`, `COUPONS_TABLE` | `us-east-1`, defaults | Wrapper + landed seed contract. |
| web | `VITE_BUYER_API_TARGET` | `http://buyer-api:8000` | `vite.config.ts` (in-network name; host default `localhost:8000` unchanged). |

**Facilitator decision (the brief's open choice): adopt the local fake
via the seller shim (D3).** Rejected alternatives, recorded: (a)
testnet CDP URL with fail-fast-no-funded-wallet — still performs live
network verification attempts, needs credentials, and proves nothing
locally; (b) 402-shape-only (no paid happy path) — leaves the
offers→402→resource goal unproven locally, which is the slice's point.
The fake path moves **no Sepolia money**: verify/settle are in-process
returns. Gate question Q2.

### D8 — Health/smoke sequence (exact, in order)

From repo root, after `docker compose -f infra/local/docker-compose.yml up -d`
and `... run --rm init` (or `--profile init up init`), run verbatim;
expected results pinned per step (QA re-runs the same sequence):

```bash
export DC="docker compose -f infra/local/docker-compose.yml"

# 0. Config is valid (always runnable, even without running services)
$DC config >/dev/null && echo "compose config ok"

# 1. DynamoDB Local + tables + seed (init exits 0, prints counts)
$DC run --rm init
# expect stdout lines: "product-catalog: 104 items", "coupons: 10 items", "total: 114 items"

# 2. Seller offers (free) — 200, exactly the 3 paid routes
curl -s http://localhost:8001/offers
# expect: routes [/agregador/cupons 0.01 all_stores, /loja/cupons/aplicaveis 0.03 per_store_cart,
#         /entregas/cotacoes 0.02 per_store_postal_code], currency USDC, network eip155:84532,
#         seller == the D7 dummy address

# 3. Seller unpaid paid route — 402 + PAYMENT-REQUIRED header present
curl -si http://localhost:8001/agregador/cupons | head -n 20
# expect: HTTP 402, PAYMENT-REQUIRED header non-empty,
#         body x402Version 2, accepts[0].amount "10000", network eip155:84532, asset USDC

# 4. Seller paid happy path via LOCAL fake facilitator — distinct proof per call (replay store)
curl -s -H "X-PAYMENT: proof-local-smoke-1" http://localhost:8001/agregador/cupons
# expect: 200, {"coupons":[...]} first item code PRIMEIRA30, 10 coupons total

# 5. Buyer chat without token — 401 (authorizer fails closed before verify_fn)
curl -si -X POST http://localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"message":"hello"}' | head -n 5
# expect: HTTP 401

# 6. Buyer chat with dummy Bearer — 200 pinned shape via fake runner + Dynamo ledger
curl -s -X POST http://localhost:8000/chat -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-token' -d '{"message":"hello"}'
# expect: {"task_id": <uuid>, "session_id": <uuid>, "status": "completed",
#          "outcome": {"text": "local smoke: deterministic turn complete",
#                      "clarification": null, "commits": [], "blocked": []}}
#         (also proves set_cap hit DynamoDB: a missing task-ledger table 500s here)

# 7. Buyer settings round-trip (same dummy Bearer)
curl -s -X PUT http://localhost:8000/settings -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-token' \
  -d '{"postal_code":"01310-000","per_turn_spending_usdc":0.05}'
# expect: {"postal_code":"01310-000","shipping_method":null,"customer_profile":{},
#          "per_turn_spending_usdc":0.05}
curl -s -X PUT http://localhost:8000/settings -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer local-token' -d '{}'
# expect: identical body echoed (partial-merge keep-all, plan 24 semantics)

# 8. Web dev server — 200 HTML shell
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:5173/
# expect: 200
```

Teardown: `$DC down` (add `-v` only if the operator wants local
DynamoDB data gone; the local stack creates no named volumes by
default — DynamoDB Local data is container-local and ephemeral, which
is the desired local semantics).

### D9 — Acceptance (binary)

All applicable commands must exit 0; QA runs the same set clean-context
(diff + raw gate output + this spec only, Plan 15):

1. `docker compose -f infra/local/docker-compose.yml config` → exit 0.
   **This is the minimum claim floor**: if Docker is unavailable
   downstream, config validation exit 0 is all that may be claimed, and
   the handoff must say so in those words.
2. With Docker available (verified in this environment): D8 steps 0–8
   verbatim, outputs recorded in the PR/handoff (not committed as
   artifacts). Boot order: `up -d dynamodb-local seller-api buyer-api web`,
   then `run --rm init`, then D8 curls. Any step deviating from its
   pinned expectation = loop back to the coder.
   (`config` alone never substitutes for the boot+smoke claim when
   Docker runs.)
3. `./scripts/gates/check.sh` → **no new failures vs the baseline
   recorded at coder start on `ae11e18`** (the coder records the
   baseline counts before editing; known pre-existing lint/complexity
   failures from the Plan 32 exit record are baseline, not regressions).
   This slice adds no Python/TS-gate surface under `apps/**`/
   `packages/**`; the `infra/local/` shim files are outside the pinned
   gate scopes (recorded, not hidden — same posture as Plan 25 R1).
4. Scope-guard diff: `git diff --stat` / `git status --porcelain`
   touches **only** D11-allowed paths. In particular the diffs for
   `apps/`, `packages/`, `infra/src/`, `features/`,
   `pyproject.toml`, `uv.lock`, `scripts/gates/` are **empty**.

Model-written tests are not required by this slice and are not a
substitute for the commands above (ADR 0005 item 3). A stray build
artifact check is part of acceptance: no `.tgz`, `node_modules/`,
`dist/`, or `.env` appears in the committed diff.

### D10 — Frozen-acceptance statement

**No ACC-001…066 scenario maps to a local runtime stack** (Plan 25 D6
precedent: infrastructure/runtime packaging has no Gherkin). Some
scenarios are *exercised* by the smoke (ACC-025 offers, ACC-026 402
shape, ACC-027 paid-resource shape, ACC-053/054 auth, ACC-055/056 chat
+ settings) but only through their already-landed unit-test bindings —
this slice binds nothing new and **proposes no `features/**` delta**.
QA's verdict is on D9, clean-context.

### D11 — File manifest, scope guards, risks, out-of-scope

**Create (exact coder file list):**

| Path | Content |
|---|---|
| `infra/local/docker-compose.yml` | D2 services/ports/env; `init` under profile. |
| `infra/local/Dockerfile.seller` | D3 seller image. |
| `infra/local/Dockerfile.buyer` | D4 buyer image. |
| `infra/local/Dockerfile.web` | D5 web dev image. |
| `infra/local/Dockerfile.init` | D6 init image (node build of `infra/`). |
| `infra/local/seller_app.py` | D3 shim: `create_app(facilitator=LocalFakeFacilitator())`. LOCAL-ONLY. |
| `infra/local/buyer_app.py` | D4 shim: fake verify + deterministic runner. LOCAL-ONLY. |
| `infra/local/init.cjs` | D6 create-tables (retry) + seed via compiled mapping/snapshot, explicit endpoint. |
| `infra/local/init-entrypoint.sh` | `node local/init.cjs` entrypoint for the init image. |

**Modify:**

| Path | Change |
|---|---|
| `.env.example` | Append D7 LOCAL-ONLY section (names + dummy values). Existing lines untouched. |
| `README.md` | **Only if the gate approves (Q7):** short "run locally" section pointing at `infra/local/docker-compose.yml` + D8 smoke. Otherwise untouched. |

**Explicitly untouched:** everything under `apps/**`, `packages/**`,
`infra/src/**` (the CDK stacks and the landed seed — `infra/local/**`
is a new sibling directory for local-only runtime, **not** part of the
CDK app), `infra/test/**`, `infra/package.json`, `features/**`, root
`pyproject.toml`/`uv.lock`, `scripts/gates/**`, `.kilo/**`, all other
`docs/plans/**`.

**Scope guards (binding):** Allowed: `infra/local/**` (new files above),
`.env.example` additions, `docs/plans/36*` (gate record is
coordinator/specifier territory — the coder does not edit this spec),
`README.md` only under Q7 approval. Forbidden: `apps/**`,
`packages/**`, `infra/src/**`, `features/**`, root
`pyproject.toml`/`uv.lock`, `scripts/gates/**`, `.kilo/**`. No real
keys, addresses, or credentials anywhere; network use limited to image
pulls + the in-image `pip`/`npm install` of already-declared
dependencies. Loop-back per Plan 15: 2 failed loops for the same cause
→ stop and escalate to the human; thresholds never renegotiated in-loop.

**Risks:**

- **R1 — Fake verifier/facilitator shipped as production defaults.**
  Mitigated structurally: fakes exist only in `infra/local/*.py`
  shims, wired only by `infra/local/docker-compose.yml`; no `apps/**`
  default changes. Residual: a future slice copying the shim into a
  CDK/runtime image would silently disable auth/payment — the
  LOCAL-ONLY headers and this spec are the record against it; the
  4.4c-b composition root (when it lands) must not import these files.
- **R2 — Buyer shim drift vs the future 4.4c-b composition root.**
  The shim pins today's `create_app` signature by construction; if
  4.4c-b changes the factory, the shim breaks loudly at import (the
  D8 boot is the detector). Accepted: the shim is disposable local
  scaffolding, deleted or rewritten when the real composition root
  lands.
- **R3 — In-memory settings/sessions in the local buyer.** Multi-turn
  continuity and settings survive only per-process; a buyer restart
  loses sessions (ledger rows in DynamoDB Local persist until
  teardown). Accepted for local smoke; documented here so nobody
  mistakes it for the Plan 05 DynamoDB-settings design.
- **R4 — Seed endpoint-env unknown (§1).** Mitigated by construction:
  the wrapper passes `endpoint` explicitly, so the UNKNOWN cannot
  break the slice. If a future probe shows the JS SDK does honor an
  env var, the wrapper may simplify then — never silently now.
- **R5 — Image/tag availability.** `amazon/dynamodb-local:2.6.1`
  manifest-verified this session. `python:3.13-slim` / `node:20-slim`
  are standard published tags; the coder verifies pulls at first
  build and records any substitution in the handoff (a substitution
  is a recorded deviation, not a silent swap).
- **R6 — Gate-scope surprise.** `infra/local/*.py` shims sit outside
  the pinned test/lint/complexity scopes (which target
  `apps packages benchmarks`); if a later slice widens gate scope,
  the shims get linted like everything else. Recorded per the
  Plan 25 R1 precedent.
- **R7 — Host port collisions** (8000/8001/8002/5173 in use). Compose
  fails loudly on bind; the operator frees the port or edits the
  local compose (local file — editing it in-slice is allowed scope,
  but the pinned D8 expectations assume the pinned ports).

**Out of scope (explicit):**

1. **AWS anything:** CDK app-stack runtime packaging/deploy (Plan 31 §5
   deferred items stay deferred), real DynamoDB, Cognito, KMS signer,
   Secrets Manager. Local success here is the precondition, not a
   substitute.
2. **Live wallet / live facilitator / Sepolia settlement** — the
   parallel live-smoke slice owns it; this slice must never contact
   Sepolia or CDP.
3. **Live LLM wiring** (real `StrandsTurnRunner`, 4.4c-b composition
   root, real `verify_fn` against Cognito JWKS).
4. **Seller/buyer `apps/**` wiring fixes** (incl. the placeholder
   `SELLER_API_URL` reader) — none expected; any discovery escalates
   per Q6 instead of being fixed in-slice.
5. **Production web build/hosting** (`vite build` + preview/S3) and
   committing `apps/web/package-lock.json` (gitignored today).
6. **Editing `infra/src/seed/seed-dynamodb.ts`** to accept an endpoint
   (alternative recorded in Q5; requires its own approval).
7. **Persisting** DynamoDB Local data across teardowns (volumes) —
   ephemeral by design (D8).

### D12 — Gate questions are §10 (single approval act)

Approving this spec = approving D1–D11 as written (human freeze act,
ADR 0005 item 3). The coder starts only after the freeze is recorded
in §11 by the coordinator.

## 3. Open questions for the human gate

Recommendation first on each; **approving = D1–D11 as written**, with
the per-question alternatives below available as explicit deviations.

- **Q1 — Compose placement (D1).** *Recommend:
  `infra/local/docker-compose.yml`* (repo convention: infra lives
  under `infra/**`; keeps root configs and the CDK stacks untouched).
  Alternative: repo-root `docker-compose.yml` — more discoverable for a
  casual clone, but adds a root file next to forbidden root configs and
  splits the local-runtime artifacts away from their shims.
- **Q2 — Facilitator stub (D3/D7).** *Recommend: adopt the in-process
  `LocalFakeFacilitator` via the seller shim* — proves
  offers → 402 → paid resource locally with zero money movement and
  zero network. Alternatives rejected in D7: live CDP testnet URL
  (network + credentials + funded-wallet questions, proves nothing
  local) and 402-shape-only (goal unproven).
- **Q3 — Buyer fakes (D4).** *Recommend: adopt `local_verify_fn`
  (any-non-empty-Bearer → fixed `local-user` sub) + the deterministic
  fake runner*, both mirroring the landed test seams
  (`test_chat.py:52–55`, `SpyRunner`). Alternative: require the exact
  test token map (`token-a`→`user-a`) in the shim — marginally more
  faithful, but brittle for manual curl exploration; the contract
  (claims-with-sub, 401-without-Bearer) is identical either way.
  *No live LLM enters this slice under either choice.*
- **Q4 — Web dev server vs build+preview (D5).** *Recommend: Vite dev
  server* (`npm run dev --host 0.0.0.0`) — local-first iteration;
  the proxy serves both modes identically. Alternative: build +
  preview — closer to a production artifact, slower loop, and pulls
  the deferred `dist/` question (Plan 31 D4) into a local slice.
- **Q5 — Seed endpoint mechanism (D6).** *Recommend: the
  `infra/local/init.cjs` wrapper passing `endpoint` explicitly,
  reusing compiled mapping/snapshot — zero edits under `infra/src/**`.*
  Alternative: a minimal edit to `infra/src/seed/seed-dynamodb.ts`
  (`new DynamoDBClient({ endpoint: process.env.DYNAMODB_LOCAL_ENDPOINT })`)
  so the landed script itself targets local — cleaner long-term, but
  it touches the Plan 25-frozen seed surface and therefore needs this
  explicit approval; not assumed anywhere in D1–D11.
- **Q6 — `apps/**` wiring fixes.** *Recommend: approve the spec on the
  verified basis that none is needed* (seller module-level app +
  injection seam, buyer factory + PR #22 env ledger, vite proxy
  default all compose as-is). If the coder proves otherwise, work
  stops and returns as an escalation with cause — a must-edit under
  `apps/**` reopens the slice via loop-back (ADR 0005 item 2), never a
  silent in-slice fix.
- **Q7 — Frozen acceptance + README (D10/D11).** *Recommend: no
  `features/**` delta (QA verdict on D9), and approve the small
  README "run locally" section.* Alternative: skip the README section
  — smaller diff; the compose file + this spec remain the record.
  Either way `features/**`, `apps/**`, `packages/**`, `infra/src/**`,
  root configs, and `scripts/gates/**` stay untouched.

## 4. Handoff (principal collects; coder starts only after §3 freeze)

```
goal: slice/local-stack (Plan 36, D1-D11 as gated; Q1-Q7 in §3)
acceptance: none newly bound (no ACC maps, D10); D9 binary set is the verdict
diff: <stat + paths; D11-allowed only; apps/packages/infra/src/features diff empty>
gates: <verbatim D9 output incl. compose config exit + D8 smoke outputs or the
        config-only claim-floor sentence; baseline counts recorded at start>
loops: <n>/<cause>    pending: <text>
risks: R1 fakes-as-defaults · R2 shim drift vs 4.4c-b · R4 seed endpoint UNKNOWN (designed around)
```

## 5. Gate record (human freeze)

Recorded by `gauntlet_main`, 2026-12-11 (question-tool gate in the
slice session; human answered "Approve as written (Recommended)"):

- **Q1 compose placement:** `infra/local/docker-compose.yml` (recommended).
- **Q2 facilitator stub:** adopt the in-process `LocalFakeFacilitator`
  via the seller shim (recommended). No Sepolia money movement.
- **Q3 buyer fakes:** adopt `local_verify_fn` (any-non-empty Bearer →
  fixed `local-user`) + deterministic fake runner (recommended). No
  live LLM.
- **Q4 web:** Vite dev server (recommended).
- **Q5 seed endpoint:** `infra/local/init.cjs` explicit-endpoint wrapper
  (recommended); **`infra/src/seed/**` stays untouched**.
- **Q6 apps wiring fixes:** approved on the verified none-needed basis;
  any discovery = STOP + escalate, never a silent in-slice fix.
- **Q7 frozen acceptance + README:** no `features/**` delta; small
  README "run locally" section approved (recommended).

**Delivery authorization (human direction 2026-12-11, per slice
brief):** commit on `slice/local-stack`, push the branch only (hook
blocks `main`), open a PR to `main` via `gh` with verbatim outputs +
loop count; never merge.
