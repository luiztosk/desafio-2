# 45 — Runtime packaging: production images, entrypoints, web upload, pinned CDK CLI (working spec)

> **Status: APPROVED at human gate — recorded 2026-12-12 (coordinator
> brief = the human gate approval for this slice's scope; no gate
> questions are re-asked).** Scope approved: close the Plan 31 §5
> deferrals (final production container images for seller-api and
> buyer-api with infra-local entrypoints, web upload wiring
> synth-only, CDK CLI pin + `infra/cdk.json`). Delivery authorized:
> commit the branch, push the branch, open a PR to `main` on QA pass;
> **never push `main`, never merge**. This spec is the slice's frozen
> acceptance (§3). No `.feature` file is changed by this document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance,
> author ≠ reviewer), Plan 31 §5 + D2/D3/D4 (the deferrals this slice
> closes), Plan 36 D3–D5 (local stack precedent; local images stay
> local-only), Plan 41 §3.2 (this slice named as next step).
> Provenance: `gauntlet_specifier` (loop 1; loop-0 inventory carried
> in the principal's resume brief and spot-verified by this session's
> probes); branch `slice/runtime-packaging` at base `d3bcab6`
> (= `origin/main`, clean tree at spec start).
> Principal clerical correction 2026-12-12 (pre-coder, no decision
> changed): §3 step 3 / D6 blessed command runs `npx cdk synth` from
> `infra/` — `cdk.json` discovery is cwd-based, so the CLI must run
> where `infra/cdk.json` lives. Loop ledger: specifier 1/step-cap
> (closed on resume); this correction is not a loop-back.
> Principal probe-adjudication note 2026-12-12 (post-coder, pre-QA;
> factual corrections to §3 expectations probed false against pinned
> lib 2.279.0 — underlying invariants re-pinned harder, no threshold
> relaxed): (a) `fromAsset` in lib 2.279.0 emits NO per-stack
> `AWS::ECR::Repository` (count 0 in both templates and in
> `Template.fromStack`); the asset-built fact is proven by
> `*.assets.json` `dockerImages` entries (Dockerfile paths →
> bootstrap `container-assets` repository, 64-hex tags) and the
> template `Image` `Fn::Sub` intrinsic — §3's `expect: 1` ECR greps
> are corrected to `expect: 0` + assets.json evidence, and the D7
> unit assertions pining the intrinsic shape carry the verdict.
> (b) §3 title-smoke binding corrected to
> `python -c "from app import app; print(app.title)"` (the entrypoint
> module is `app.py`; `app.title` alone reads the module). (c) §3
> substring greps `AWS::S3::Bucket` / `AWS::Cognito::UserPool` also
> match `AWS::S3::BucketPolicy` / `AWS::Cognito::UserPoolClient`
> lines (count 2, not 1); resource-count truth is pinned by the
> infra unit tests. (d) D4's `grantRead`/`grantReadWrite` do not
> exist on `ITable` in lib 2.279.0; `grantReadData`/
> `grantReadWriteData` are the lib's read/read-write grants (seller
> read set wider than GetItem+Scan by Query/BatchGetItem/
> ConditionCheckItem/DescribeTable — read-only actions, recorded).
> Principal loop-1 adjudication 2026-12-12 (cause: generated-tree
> gate poisoning; back to coder): the first aggregate gate run failed
> test (collection errors from `infra/cdk.out/asset.*/…/test_*.py`
> staged copies — root pytest collects recursively) and duplication
> (jscpd scanned the `apps/web/node_modules` tree the required web
> build created; its `--ignore **/node_modules/**` does not exclude
> it in practice — pre-existing gate fragility, baseline gates were
> recorded with no `node_modules` present). Complexity's expanded
> failure count was downstream of the poisoned coverage from the
> failed test run, not an independent regression. Fix within D1's
> add-only rule: extend `RUNTIME_ASSET_EXCLUDES` so staged assets
> contain zero `test_*.py`/`conftest.py` (the Dockerfiles copy only
> the `src/` closure), and sequence §3 step 5 to remove regenerated
> trees (`apps/web/node_modules`, `infra/cdk.out`) before the repo
> gates — same hygiene class as `test.sh`'s `--ignore=mutants`. No
> threshold changed; lint stayed at the baseline 7 throughout.

**Goal.** Replace the synth-only placeholder container image with real,
buildable production images for both APIs (Dockerfiles + thin entrypoints
under `infra/runtime/`, Plan 31 D2's proposed home), wire the built web
app into the existing `WebStack` S3/CloudFront shape, and pin the CDK
CLI + `infra/cdk.json` so both the legacy `npm run synth` gate and
`cdk synth` are reproducible — all verified offline-of-AWS by synth,
infra tests, and local Docker smokes. (**No AWS calls, no deploy, no
bootstrap.**) `Challenge2Stack` stays byte-untouched; local-only images
under `infra/local/` stay untouched.

**Frozen-acceptance statement.** No ACC-001…066 scenario maps to runtime
packaging (Plan 31 D6 / Plan 36 D10 precedent: infrastructure packaging
has no Gherkin). Some scenarios are *exercised* indirectly by the smokes
(seller offers/402 shape, buyer 401 fail-closed) but only through their
already-landed unit-test bindings — this slice binds nothing new and
**proposes no `features/**` delta**. QA's verdict is on §3, clean-context.

## 1. Verified inventory (2026-12-12, this worktree + probes)

| Source | Verified fact this spec builds on |
|---|---|
| `git` | HEAD `d3bcab6`, branch `slice/runtime-packaging`, clean tree at spec start. Base = `origin/main`. |
| `infra/package.json` / `infra/tsconfig.json` | Exact pins: `aws-cdk-lib 2.279.0`, `constructs 10.8.1`, `typescript 5.9.3`, `@types/node 20.19.43`, `@aws-sdk/client-dynamodb 3.1189.0`. Scripts: `build` (`tsc`), `synth` (`tsc && node dist/src/main.js`), `test`, `seed:dry-run`, `deploy` (`npx cdk deploy --all`, floating CLI). **No `aws-cdk` CLI dependency, no `cdk.json`.** `tsconfig` picks up new `src/**`/`test/**` with no change. **`infra/node_modules` is ABSENT** — one-time `npm install` is a gate step (§3). Root `.gitignore` ignores `package-lock.json` globally, so the generated `infra/package-lock.json` stays untracked and out of the diff. |
| **Probe (this session): CDK CLI versioning** | **`aws-cdk@2.279.0` does not exist on npm (404); no `2.278.x`/`2.279.x`/`2.280.x` CLI versions exist at all.** The CLI is versioned independently of `aws-cdk-lib`. Probed: `aws-cdk@2.1150.0` **exists** (latest `2.x`, `bin: cdk`, `engines.node >= 22.0.0`; this host has node v24.22.3). There is no exact-version CLI match for lib 2.279.0 — D6 pins `2.1150.0` and proves compatibility empirically at synth. |
| **Probe (this session): base image** | `docker buildx imagetools inspect python:3.13-slim` → index digest `sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7` (`3.13.18-slim-trixie`, multi-arch manifest list). D3 pins this digest. Docker 29.9.2-ce + buildx 0.38.1 present. |
| `infra/src/main.ts` | `Challenge2Stack` (4 DynamoDB tables + Plan 25 seed outputs incl. `SeedBundleSha256` pin) + six Plan 31 stacks. `new App({ outdir: 'cdk.out' })` hardcoded (line 69) — D6 changes exactly this line to respect `CDK_OUTDIR`. `Challenge2Stack` class body and instantiation line stay byte-untouched; `main.ts` hunks in this slice are limited to the two pinned in D8. |
| `infra/src/stacks/fargate-api.ts` | Shared helper: constructed public-only VPC (`natGateways: 0`, ≤2 AZs), cluster, task def (cpu 256 / mem 512, container port 8080), service (`desiredCount: 1`, public IP), internet-facing ALB HTTP :80 → 8080. **No health-check tuning.** Image is `ecs.ContainerImage.fromRegistry('public.ecr.aws/amazonlinux/amazonlinux:2023-minimal')` with a loud MUST-NOT-deploy comment. Execution role gets `grantRead` on consumed secrets. |
| `infra/src/stacks/seller-api.ts` / `buyer-api.ts` | Seller env: only `SELLER_ADDRESS` as container secret; `FACILITATOR_URL` omitted by design. Buyer env: `X402_KMS_KEY_ID` (cross-stack), `TASK_LEDGER_TABLE='task-ledger'`, `USER_SETTINGS_TABLE='user-settings'`, `SELLER_API_URL` (cross-stack), `SELLER_ADDRESS` secret. **The last three buyer envs are read by no code today** (dead literals — `_resolve_ledger` reads `DYNAMODB_TASK_LEDGER_TABLE`, nothing reads the others). Buyer HTTP API + JWT authorizer on `POST /chat` + `PUT /settings`; no `/tasks` routes. |
| `infra/src/stacks/web.ts` / `secrets.ts` / `kms.ts` / `cognito.ts` | Web: private bucket (DESTROY, no `autoDeleteObjects`) + distribution + OAC + SPA 403/404→200, **no upload**. Secrets: 3 valueless secrets (`challenge2/seller-address`, `challenge2/facilitator-api-key`, `challenge2/cdp-credentials`; `GenerateSecretString` deleted via override). KMS: `ECC_SECG_P256K1`/`SIGN_VERIFY` RETAIN key + `buyer-payment` role (`ecs-tasks.amazonaws.com`, physical name), key policy grants `kms:Sign` to that role only; **no service assumes that role today**. Cognito: admin-create-only pool + secret-less client. |
| `infra/test/app-stacks.test.ts` (Plan 31 D6) | Pins the placeholder image string verbatim in both stacks, the exact buyer env key set (incl. dead literals), seller env exact-empty, **zero** `Custom::CDKBucketDeployment`, KMS sign-statement hardening, outputs-intrinsic hardening. **Every placeholder/env/web-zero assertion is replaced by this slice (D7).** `seed-mapping.test.ts` untouched. |
| `apps/seller-api/src/seller_api/main.py` | Module-level `app = create_app()` (last line). Env reads: `SELLER_ADDRESS` (default zero address); `HttpFacilitatorAdapter` → `FACILITATOR_URL` or x402-lib CDP default; `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET` (both-or-neither, else `ValueError` at client build; CDP path lazily uses `cdp.x402.create_facilitator_config()` — hence `cdp-sdk` must be in the production image); `SELLER_CATALOG_BACKEND` (default `simdata`, unknown → `ValueError`); `DYNAMODB_PRODUCT_CATALOG_TABLE` (default `product-catalog`), `DYNAMODB_COUPONS_TABLE` (default `coupons`), `AWS_REGION`, `DYNAMODB_ENDPOINT_URL` (Dynamo catalog path, `boto3` lazy). Routes: free `GET /offers`; paid x402 `GET /agregador/cupons`, `POST /loja/cupons/aplicaveis`, `POST /entregas/cotacoes`. Importing constructs no network client. |
| `apps/buyer-api/src/buyer_api/main.py` + `auth.py` | **No module-level app.** `create_app(*, verify_fn=None, settings_store=None, session_store=None, ledger=None, dynamo_client=None, turn_runner REQUIRED, remaining_credits=1000)`. `_resolve_ledger`: `LEDGER_BACKEND` (unset/`""`→memory, unknown→`ValueError`), table `DYNAMODB_TASK_LEDGER_TABLE` default `"task-ledger"`, client via `AWS_REGION` + `DYNAMODB_ENDPOINT_URL`. Auth fails closed: `verify_fn=None` → `_default_verify` raises `NotImplementedError("Wire a real Cognito JWKS verifier for production.")` → 401. Missing Bearer → 401 before `verify_fn`; claims need non-empty string `sub`. **No production `verify_fn` exists anywhere** (grep-verified). Settings/session stores: in-memory only (`stores.py`). |
| Buyer composition seams (verified shapes) | `StrandsTurnRunner(*, model=None, profile="all", tools_factory=None, agent_factory=None)` exists; `run()` calls `tools_factory(request)` then `build_agent(ledger=request.ledger, profile, state=request.agent_state, paid_tools=tools)` and `agent(message, invocation_state=...)`. `PaidTools(executor)` bound methods, in Plan 04 §4 order: `aggregator_coupons`, `store_applicable_coupons`, `shipping_quotes`, each `(task_id, tool_use_id, inp)`. `PaidCallExecutor(*, guard_core=BudgetGuardCore(ledger), signer, transport, recorder, payer=<zero-address default>)`. `HttpxSellerTransport(base_url)` constructor-injected (no env read in `apps/**` for the seller URL). `Signer()` defaults read `X402_KMS_KEY_ID`/`SELLER_ADDRESS` **at import** in `signer.py`. Precedent composition: `apps/buyer-api/tests/conftest.py:make_stack` + `benchmarks/run.py:_paid_tools` (inventory order above, one `PaidTools` instance). |
| Python packaging + `uv.lock` resolved (probed) | Seller deps: `fastapi>=0.165,<1`, `uvicorn>=0.56,<1`, `x402[fastapi]==2.31.0`, `pydantic>=2.10,<3`, `boto3>=1.35,<2`, `cdp-sdk==1.54.1`, workspace `shared-python` + `sim-data`. Buyer deps: `fastapi`, `strands-agents>=1.69,<2`, `boto3>=1.35,<2`, `x402[evm]==2.31.0`, `httpx>=0.27,<1`, `shared-python` (no direct `uvicorn`/`pydantic` — D3 pins both explicitly for image completeness, versions from the lock). Resolved in `uv.lock`: `pyjwt 2.15.1`, `cryptography 51.0.1` (transitive today), `boto3`/`botocore 1.44.23`, `cdp-sdk 1.54.1`, `x402 2.31.0`, `fastapi 0.167.0`, `uvicorn 0.56.0`, `pydantic 2.14.4`, `strands-agents 1.69.0`, `httpx 0.29.0`. All `requires-python>=3.13`. |
| `infra/local/` (Plan 36, LOCAL-ONLY) | Seller/buyer/web/init Dockerfiles + `seller_app.py`/`buyer_app.py` shims inject fakes (fake facilitator; any-Bearer verifier; deterministic runner). Local seller omits `boto3`/`cdp-sdk`; local buyer uses bare `x402==2.31.0`. **Production images are new files under `infra/runtime/`; `infra/local/**` stays byte-untouched** (it remains the local dev stack). |
| `apps/web` | `package-lock.json` **is tracked** (`git ls-files` verified; `apps/web/.gitignore` negates the root ignore) → `npm ci` reproducible. `build` = `vite build`; `dist/` gitignored build output, absent until built. No web container in production (Plan 31 D4 form stands). |
| Gates (Plan 41 baseline) | `scripts/gates/check.sh` on `main`: test/deps/duplication/mutation PASS; **lint FAIL 7 errors + complexity FAIL 3 rows pre-existing**. Lint scope = `apps packages benchmarks`; root pytest collects recursively (a `test_*.py` under `infra/` *would* collect). This slice adds **zero new failures** vs the baseline the coder records at start. |
| Coder permissions (process note) | Coder agent frontmatter denies `infra/**` at prompt level; per-path denies are not enforced on subagents (Plan 15, Plan 31 R5). Recorded as risk; `.kilo/**` is not edited by this slice. |

## 2. Decisions

### D1 — Container image form in CDK: `fromAsset`, repo-root context

Both API stacks replace the placeholder with a locally built image asset:

```ts
ecs.ContainerImage.fromAsset(REPO_ROOT, {
  file: 'infra/runtime/seller-api/Dockerfile',   // resp. buyer-api
  exclude: RUNTIME_ASSET_EXCLUDES,
})
```

- **Context = repo root.** The Dockerfiles `COPY` the uv-workspace import
  closure (`packages/…`, `apps/…`) — only a repo-root context can reach
  them without copying sources into `infra/**`. `REPO_ROOT` is computed
  in the shared helper as `path.join(__dirname, '..', '..', '..', '..')`
  from the *compiled* output location (`infra/dist/src/stacks/*.js` →
  four levels up = repo root; the gate always builds with `tsc` first,
  which the spec states so nobody "fixes" it for ts-node).
  *Coder probe (expected): the resolved context contains
  `infra/runtime/` and `packages/`; the Docker builds in §3 succeed.
  A wrong depth fails the build loudly — that is the detector.*
- **`AssetOptions.exclude` is mandatory** (there is no root
  `.dockerignore`, and root files are outside allowed paths). Pinned
  baseline, exported once from `fargate-api.ts` as
  `RUNTIME_ASSET_EXCLUDES` and imported by both stacks (no drift):
  `['.git', '.kilo', '.venv', '**/node_modules', 'infra/node_modules',`
  `'infra/cdk.out', 'infra/dist', 'mutants', '**/__pycache__',`
  `'apps/web/dist', 'apps/web/node_modules', 'scripts/gates/artifacts']`.
  The coder may only *add* entries (recorded in the handoff), never
  remove one. Rationale: without excludes the synth asset hash churns
  on every `node_modules`/`.venv` change and staging copies the whole
  tree (in a worktree under `.kilo/worktrees/…` this is fatal to synth
  time). The staged context is then further narrowed by the
  Dockerfile `COPY`s (D3).
- **Docker-at-synth is a hard precondition, recorded honestly.**
  `fromAsset` stages *and builds* the context at synth (and during
  `Template.fromStack` in `npm test`). Synth therefore requires a
  running Docker daemon; it remains **offline-of-AWS** (no account,
  credential, context, or VPC lookups). If Docker is unavailable the
  gate cannot pass — that is a loop/escalation, never a partial claim.
  Docker layer caching makes the repeated builds (test + two synths)
  cheap after the first.
- **Template shape + test pinning (replaces the placeholder pins).**
  The synthesized `Image` is an intrinsic (asset repository URI joined
  with the asset tag), never a literal string. D7 asserts, per API
  stack: exactly 1 `AWS::ECR::Repository`; container `Image` is an
  object (intrinsic); the string `amazonlinux` appears **nowhere** in
  either template. *Coder probe (expected): the exact intrinsic shape
  is whatever lib 2.279.0 emits; the assertions above pin the
  invariants (asset-built, not registry placeholder) without
  over-pinning CDK internals.*

*Rejected alternatives:* `fromRegistry` with a real ECR repository name
pre-built by hand — splits the build out of synth (unreproducible,
needs an external push step, fake wiring of the Plan 25 kind) —
rejected. Keeping the placeholder until a deploy slice — the exact
Plan 31 §5.1 trap (a complete-looking service fronting a stock OS
image) — rejected. Context = `infra/` with the closure copied under
`infra/runtime/` — duplicates `apps/**`/`packages/**` sources into a
second tree that drifts — rejected.

### D2 — Production entrypoints under `infra/runtime/<service>/app.py`

New files, loud `PRODUCTION entrypoint (Plan 45 D2)` headers, real
adapters, **zero edits under `apps/**`**. Both files are named `app.py`
(deliberately not `test_*.py` — root pytest must not collect them, D7).

**Seller** — serve the module-level app (Plan 31 D2's proposal). The
object already exists and is fully env-driven (`SELLER_ADDRESS`,
facilitator/CDP envs, catalog backend envs per §1); constructing a
second app via `create_app()` would be an identical-but-separate code
path for no gain:

```python
# PRODUCTION entrypoint (Plan 45 D2). Real HttpFacilitatorAdapter via
# seller_api.main's module-level app; env-driven, no fakes.
from seller_api.main import app
```

**Buyer** — no module-level app exists, so the entrypoint is the
composition root Plan 31 D2/D3 anticipated. Pinned shape (imports
verbatim from the landed seams in §1):

```python
import os
import jwt
from jwt import PyJWKClient
from buyer_api.main import create_app
from buyer_api.hooks import BudgetGuardCore
from buyer_api.paid import HttpxSellerTransport, InMemoryMismatchRecorder, PaidCallExecutor
from buyer_api.signer import Signer
from buyer_api.tools import PaidTools
from buyer_api.turn_runner import StrandsTurnRunner

_jwks_client = None

def _verify_fn(token: str) -> dict:  # verify_fn contract: auth.py:35
    global _jwks_client
    region = os.environ["AWS_REGION"]
    pool_id = os.environ["COGNITO_USER_POOL_ID"]
    client_id = os.environ["COGNITO_USER_POOL_CLIENT_ID"]
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
    if _jwks_client is None:
        _jwks_client = PyJWKClient(f"{issuer}/.well-known/jwks.json")
    signing_key = _jwks_client.get_signing_key_from_jwt(token)
    return jwt.decode(token, signing_key.key, algorithms=["RS256"],
                      issuer=issuer, audience=client_id,
                      options={"require": ["exp", "iss", "aud"]})

def _tools_factory(request):
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(request.ledger),
        signer=Signer(),
        transport=HttpxSellerTransport(os.environ["SELLER_API_URL"]),
        recorder=InMemoryMismatchRecorder(),
    )
    tools = PaidTools(executor)
    return [tools.aggregator_coupons, tools.store_applicable_coupons, tools.shipping_quotes]

app = create_app(verify_fn=_verify_fn,
                 turn_runner=StrandsTurnRunner(tools_factory=_tools_factory))
```

Binding decisions inside this shape:

- **JWKS verifier = PyJWT:** `PyJWKClient` (library-managed key cache;
  no hand-rolled JWKS fetch/cache logic), RS256 only, `iss` pinned to
  the Cognito issuer URL, `aud` = the pool client id, `exp`/`iss`/`aud`
  required. All validation semantics live in PyJWT; every exception
  propagates to `CognitoAuthorizer`, which maps it to 401 — the
  fail-closed landed behavior. Missing envs raise `KeyError` inside
  `verify_fn` → also 401 (never fail-open). The singleton is safe
  because ECS task envs are immutable for a task's life.
- **Env names pinned:** `AWS_REGION`, `COGNITO_USER_POOL_ID`,
  `COGNITO_USER_POOL_CLIENT_ID`, `SELLER_API_URL` (stack mapping in D4).
  No model env is invented: `StrandsTurnRunner()` keeps its landed
  defaults (`model=None` → `build_agent`'s default model,
  `profile="all"`). A model-selection env is a later slice's call.
- **Ledger:** not passed explicitly — the landed factory default path
  resolves it from `LEDGER_BACKEND=dynamo` + `DYNAMODB_TASK_LEDGER_TABLE`
  (stack envs, D4). Explicitly *not* constructing `DynamoLedger` here
  keeps Plan 27's rule (env → table wiring in the composition root —
  which is this file, via env, through the already-gated resolver).
- **`TASK_LEDGER_TABLE` rename approved:** the buyer stack env is
  renamed to `DYNAMODB_TASK_LEDGER_TABLE` (the name the code actually
  reads) and `LEDGER_BACKEND=dynamo` is added; D6 test pins the rename.
  *Rejected:* entrypoint translation (`os.environ["DYNAMODB_…"] =
  os.environ["TASK_…"]`) — hidden wiring that keeps a dead name alive
  and would silently break if the stack literal ever diverged.
- **`USER_SETTINGS_TABLE` is dropped** from the buyer stack env.
  Nothing reads it, and no Dynamo settings store exists (below);
  keeping it would falsely claim settings persistence. When a Dynamo
  settings store lands it will add `DYNAMODB_USER_SETTINGS_TABLE`
  through its own spec. *Rejected:* keep-as-labeled-unread — dead env
  literals are how Plan 31's honesty debt accumulated; this slice
  removes the class, it does not add to it.
- **Settings/session stores stay in-memory** (factory defaults), with
  the limitation recorded in §5/R5: per-process only, lost on task
  restart, single-task `desiredCount: 1` makes this coherent for the
  synth-verified shape. *Rejected:* a Dynamo settings store written
  into the entrypoint — that is new persistence *logic* (item mapping,
  Decimal/float handling), not composition glue; it needs its own
  spec + gated tests, not a packaging slice.
- **`Signer()` payer limitation recorded:** `PaidCallExecutor`'s
  default `payer` (zero address) is kept; deriving the buyer wallet
  address from KMS key metadata belongs to the production KMS signer
  slice (Plan 41 §3.4). No proof is built on any smoked path (D7), so
  nothing in this slice exercises it.

**Glue-vs-logic split (explicit — this drives the hardender verdict in D8):**

| Entrypoint element | Class | Why |
|---|---|---|
| Seller import-and-serve | Glue | Re-export of the landed module-level app; zero decisions. |
| Buyer env reads (`AWS_REGION`, `COGNITO_*`, `SELLER_API_URL`) | Glue | Configuration plumbing into library/app constructors. |
| JWKS client construction + `jwt.decode(...)` call with pinned alg/iss/aud | Glue | All validation logic is PyJWT's; the entrypoint adds no accept/reject branch (exceptions propagate to the landed authorizer). |
| `tools_factory`: executor/signer/transport/recorder wiring per request | Glue | Mirrors the gated `make_stack` composition exactly; per-request `request.ledger` is the landed seam's own contract. |
| `StrandsTurnRunner` / `create_app` construction | Glue | Constructor calls over already-gated factories. |
| *(absent, by design)* pricing, cap checks, persistence mapping, token policy | — | None of it is written here; all of it lives in landed `apps/**` code. |

REVIEWER CHECK: if the coder's diff adds branching beyond env lookup,
the lazy JWKS singleton, and the wiring above, that is **logic** — loop
back (D8) and re-assess hardender with the specifier. Line budget:
seller ≤ ~6 lines, buyer ≤ ~55 lines including comments.

### D3 — Dockerfile standards (both services)

New files `infra/runtime/<service>/Dockerfile`, build context repo
root (D1). Pinned content shape (seller shown; buyer per the delta
list below):

```dockerfile
# PRODUCTION seller-api image (Plan 45 D3). Real entrypoint, non-root.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY packages/shared-python/src /app/packages/shared-python/src
COPY packages/sim-data/src /app/packages/sim-data/src
COPY apps/seller-api/src/seller_api /app/apps/seller-api/src/seller_api
COPY infra/runtime/seller-api/app.py /app/infra/runtime/seller-api/app.py

RUN pip install --no-cache-dir \
    "fastapi==0.167.0" \
    "uvicorn==0.56.0" \
    "x402[fastapi]==2.31.0" \
    "pydantic==2.14.4" \
    "boto3==1.44.23" \
    "cdp-sdk==1.54.1"

RUN groupadd --system app && useradd --system --uid 10001 --gid app --home-dir /app app \
    && chown -R app:app /app
USER app
ENV HOME=/app PYTHONPATH=/app/packages/shared-python/src:/app/packages/sim-data/src:/app/apps/seller-api/src:/app/infra/runtime/seller-api

EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
```

Standards, each binding:

- **Base:** `python:3.13-slim` pinned by the index **digest** probed in
  §1 (`3.13.18-slim`). Digest (not a patch tag) is the pin: a tag can
  be re-pointed upstream; a digest cannot. *Coder probe (expected):
  `docker build` pulls exactly this digest.*
- **Pip pins = direct deps exact, mirroring pyprojects + `uv.lock`
  resolved versions.** Seller: above. Buyer: `fastapi==0.167.0`,
  `uvicorn==0.56.0`, `strands-agents==1.69.0`, `boto3==1.44.23`,
  `x402[evm]==2.31.0`, `httpx==0.29.0`, `pydantic==2.14.4`,
  `PyJWT[crypto]==2.15.1`, `cryptography==51.0.1`. Two deliberate
  image-completeness pins beyond the buyer pyproject's direct list,
  both at lockfile versions: `uvicorn` (the serving runtime — the
  local buyer image already installs it; an image CMD must not depend
  on a transitive accident) and `pydantic` (imported directly by
  `buyer_api.main`, declared by `shared-python`). `cryptography` is
  pinned beside `PyJWT[crypto]` so the crypto stack cannot float
  independently of the lock. Production must **not** repeat the local
  images' omissions (seller-local lacks `boto3`/`cdp-sdk`; buyer-local
  uses bare `x402` instead of `x402[evm]`). Transitive float remains
  (risk R3) — direct pins are the deterministic surface this slice
  controls without a pip-tools lockfile; the coder records the
  resolved set from the build log in the handoff.
- **Copy only the import closure:** shared-python (+ sim-data for
  seller only — buyer code never imports it), the app's `src/<pkg>`
  tree, and the entrypoint. No tests, benchmarks, docs, or web trees.
  Workspace packages are **not** pip-installed (same honest shape as
  Plan 36 D3/D4): importable via the pinned `PYTHONPATH`.
- **Non-root:** system user `app`, uid **10001**, `USER app`,
  `HOME=/app`, `/app` chowned. Nothing the apps do at runtime needs
  root or writes outside memory (`InMemoryReplayStore`, in-memory
  stores; PyJWKClient caches in memory). The §3 smoke proves
  `id -u` = 10001 inside both running images.
- `EXPOSE 8080`, `PYTHONUNBUFFERED=1`, uvicorn on `0.0.0.0:8080`
  (matches the unchanged task-def/ALB port mapping).

*Rejected alternatives:* `uv sync` of the whole workspace in-image
(heavier, touches the forbidden root lockfile/workspace layout —
Plan 36 D3's reasoning carries); floating ranges copied from the
local Dockerfiles (unreproducible builds; the local images are
dev-only and their drift is precisely what this slice must not
inherit); root user (no justification exists).

### D4 — Stack env / secrets / IAM / health-check wiring (`infra/src/**`)

`Challenge2Stack` class and template stay byte-untouched (D1 of Plan 31
carries): table references use `Table.fromTableName` literals, never
cross-stack imports of its outputs.

**Seller container** (env exact set; secrets exact set):

| Name | Form | Source / rationale |
|---|---|---|
| `SELLER_ADDRESS` | container secret (whole secret) | Unchanged (Plan 31 D3). |
| `CDP_API_KEY_ID` | container secret ← JSON field `CDP_API_KEY_ID` of `challenge2/cdp-credentials` | The adapter reads plain envs `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET` (both-or-neither; §1). Field names pinned **equal to the env names** — this is the operator contract recorded in §4: the secret's JSON is `{"CDP_API_KEY_ID": "…", "CDP_API_KEY_SECRET": "…"}`. Execution-role `grantRead` comes from the helper's existing loop. |
| `CDP_API_KEY_SECRET` | container secret ← JSON field `CDP_API_KEY_SECRET` (same secret) | Same as above. |
| `SELLER_CATALOG_BACKEND` | plain env `'dynamo'` | **Decision: dynamo.** Production serves the seeded DynamoDB catalog (Plan 34 landed the read path; the tables exist in `Challenge2Stack`). The sim-data default remains the *code* default for local/tests; the stack stating `dynamo` is the production intent made explicit. (The §3 seller smoke overrides to `simdata` in-container because the smoked paths never read the catalog — recorded there, not hidden.) |
| `DYNAMODB_PRODUCT_CATALOG_TABLE` | plain env literal `'product-catalog'` | Physical name pinned by Plan 25; literal (not cross-stack import) preserves `Challenge2Stack`'s untouched template. |
| `DYNAMODB_COUPONS_TABLE` | plain env literal `'coupons'` | Same rationale. |
| `AWS_REGION` | plain env ← `Stack.of(this).region` (pseudo-parameter intrinsic) | The Dynamo catalog source's boto3 resource reads it; ECS does not inject it automatically. |

`FACILITATOR_URL` stays **omitted** (Plan 31 D3 carries: with CDP keys
present the adapter takes the CDP config path; keyless fallback uses
the lib default inside the adapter only).
**`challenge2/facilitator-api-key` remains a recorded non-consumer:**
no landed code reads any env/field for it (facilitator auth is the CDP
config's, via the two envs above). It is not wired to the container —
granting read access to a secret nothing consumes is pure IAM surface.
The secret stays in `SecretsManagerStack` for a future consumer.

**Buyer container** (env exact set; secrets exact set):

| Name | Form | Source / rationale |
|---|---|---|
| `X402_KMS_KEY_ID` | plain env ← `KmsStack.key.keyId` | Unchanged. Read at import by `signer.py`. |
| `SELLER_ADDRESS` | container secret (whole secret) | Unchanged. Read at import by `signer.py`. |
| `SELLER_API_URL` | plain env ← `SellerApiStack.apiUrl` | Unchanged name; **now actually read** (entrypoint transport, D2). |
| `LEDGER_BACKEND` | plain env literal `'dynamo'` | Selects the landed `_resolve_ledger` Dynamo path (Plan 32). |
| `DYNAMODB_TASK_LEDGER_TABLE` | plain env literal `'task-ledger'` | **Renamed** from the dead `TASK_LEDGER_TABLE` (D2). `USER_SETTINGS_TABLE` dropped (D2). |
| `COGNITO_USER_POOL_ID` | plain env ← `CognitoStack.userPool.userPoolId` | Entrypoint JWKS issuer (D2). |
| `COGNITO_USER_POOL_CLIENT_ID` | plain env ← `CognitoStack.userPoolClient.userPoolClientId` | Entrypoint JWKS audience (D2). |
| `AWS_REGION` | plain env ← `Stack.of(this).region` | JWKS issuer host + boto3 Dynamo/KMS region. |

**Task-role IAM (minimal, included):**

- **Seller:** `Table.fromTableName(this, 'ProductCatalogTable', 'product-catalog').grantRead(taskRole)`
  and the coupons equivalent (`'CouponsTable'`, `'coupons'`). The
  catalog source performs `GetItem` (consistent read) + `Scan` only;
  `grantRead` is the CDK-exact grant for that. `fromTableName` creates
  **no** `AWS::DynamoDB::Table` resource in the seller template (D7
  asserts zero) — `Challenge2Stack` untouched.
- **Buyer:** the Plan 31 `buyer-payment` role becomes the service's
  **task role** (`fargate-api` gains an optional `taskRole` passed to
  `FargateTaskDefinition`; buyer passes `kmsStack.buyerPaymentRole`).
  This completes Plan 31 D1's intent (the role was created for exactly
  this and assumed by no service) and needs **no new KMS statement**:
  the pre-existing key-policy `kms:Sign` grant to that role is the
  sign path. Ledger access:
  `Table.fromTableName(this, 'TaskLedgerTable', 'task-ledger').grantReadWrite(taskRole)`
  (`DynamoLedger` reads/writes reservations and caps). Execution role
  remains auto-created (secrets/ENI/logs) as today.
  *Rejected:* keep the auto task role + `key.grantSign(taskRole)` —
  leaves the `buyer-payment` role orphaned forever and duplicates the
  sign grant in a second mechanism for zero gain.

**ALB health checks (per service, required — no silent CDK default):**

- Seller target group: `path: '/offers'`, matcher **`200`** (free route,
  no facilitator/catalog contact). 
- Buyer target group: `path: '/chat'`, matcher **`405`**. The buyer has
  no free GET route; `GET /chat` hits FastAPI's method mismatch and
  returns 405 *before* any auth dependency (no route for GET exists),
  with zero credentials, LLM, or network. `405` therefore proves the
  app's routing layer is live — strictly stronger evidence than the
  alternative `GET /` → `404` matcher, which proves only that *something*
  answered. The §3 smoke verifies `GET /chat` → 405 on the real image
  before any deploy relies on it.
- Plumbing: `fargate-api` gains a required
  `healthCheck: { path: string; matcher: string }` prop applied in
  `listener.addTargets`. *Coder probe (expected): `tsc` passes and the
  template carries `HealthCheckPath` + `Matcher.HttpCode` with exactly
  these values (D7).*

*Rejected alternatives:* deferring IAM to a deploy slice (images that
cannot read their catalog/ledger or sign are fake wiring — the grants
are four lines of lookup-free CDK and synth-verifiable now); env-literal
CDP keys (secret values in templates — forbidden since Plan 31 D3).

### D5 — Web upload wiring: `BucketDeployment` in `WebStack`

`WebStack` gains, unconditionally:

```ts
new s3deploy.BucketDeployment(this, 'WebsiteDeployment', {
  sources: [s3deploy.Source.asset(WEB_DIST)],
  destinationBucket: this.bucket,
  distribution: this.distribution,
  distributionPaths: ['/*'],
  prune: true,
});
```

(imports from `aws-cdk-lib/aws-s3-deployment`, part of the pinned
monolith — *coder probe (expected): module resolves at `tsc`;
exactly 1 `Custom::CDKBucketDeployment` in the template.*)
`WEB_DIST` = `path.join(__dirname, '..', '..', '..', '..', 'apps', 'web', 'dist')`
(compiled-location arithmetic identical to D1). `prune: true` explicit
(stale objects removed on deploy; build output is regenerable).
Invalidation `distributionPaths: ['/*']` — the whole SPA revalidates;
the app is one `index.html` shell + hashed assets.

**Precondition (pinned, not conditional):** `apps/web/dist` must exist
*before* `npm test` or either synth — `Source.asset` stages at synth
and a missing directory fails loudly. §3 therefore runs
`npm ci && npm run build` in `apps/web` **first**. *Rejected:* an
`fs.existsSync` conditional construct — synth output would depend on
whatever happens to be on disk (non-reproducible templates, tests that
pass or fail by machine state; exactly the Plan 31 D4 trap, now with
the artifact landed). Missing dist = loud failure is the honest form.
**Serving decision recorded:** production web = S3 + CloudFront (this
wiring); there is no web container in production; `Dockerfile.web`
stays local-dev-only. `apps/web/**` edits in this slice: **zero**.

### D6 — CDK CLI pin + `infra/cdk.json`

- **`aws-cdk` exact devDependency `2.1150.0`** in `infra/package.json`
  (exact-style like every other pin). Why not equal to lib `2.279.0`:
  that CLI version **does not exist on npm** (§1 probe) — the CLI and
  lib are versioned independently. Why pinned-not-equal is safe here:
  `cdk synth` is a thin shell that runs the app command and reads the
  cloud assembly the app's *own* bundled `aws-cdk-lib 2.279.0`
  produces; the CLI version does not synthesize constructs. The
  residual skew risk is therefore empirical, and it is discharged
  binarily: `npx cdk synth` exit 0 in §3 plus the same template greps
  as the legacy synth. If the pinned CLI cannot drive lib 2.279.0 to
  a green synth, that is a loop-back with evidence — never a silent
  version bump inside the slice (a bump re-pins deliberately, with
  Plan 25-style test updates, in its own change).
- **`infra/cdk.json`** (new):

```json
{
  "app": "npm run build && node dist/src/main.js",
  "context": {}
}
```

  The app command builds TS then runs the compiled `main.js` — the same
  two steps as the legacy `synth` script, so the two blessed paths
  cannot diverge in code. Empty `context` is pinned: no context
  lookups exist anywhere in the stacks (Plan 31 D2 audit carries), and
  an accidental lookup would fail offline instead of silently phoning
  AWS.
- **`main.ts` outdir (the one pinned line change):**
  `new App({ outdir: process.env.CDK_OUTDIR ?? 'cdk.out' })`.
  The CDK CLI passes its output directory via `CDK_OUTDIR`; respecting
  it is the standard CDK app contract. With the env unset (legacy
  `npm run synth`) the behavior is byte-identical to today
  (`cdk.out`). *Coder probe (expected): both synths write templates
  under `infra/cdk.out/`; templates identical between the two paths.*
- **Blessed command set (both must pass, §3):** `npm run synth`
  (legacy gate, unchanged script) **and** `npx cdk synth` run from
  `infra/` (resolves the locally pinned CLI bin). `deploy` script
  becomes `cdk deploy --all`
  (local bin via npm script PATH — pinned, no floating `npx`
  resolution). Deploy itself stays manual-only and out of this slice
  (Plan 05 §D.2 carries).

*Rejected alternatives:* floating `npx cdk@latest` (the current deploy
script's behavior — unreproducible by definition); pinning a `3.0.0`
CLI (major-line skew against a 2.x lib with no need — `2.1150.0` is
the probed latest 2.x); replacing `npm run synth` with `cdk synth`
(Plan 25 D5's gate is extended, not replaced — same reasoning as
Plan 31 D5).

### D7 — Tests and acceptance

**`infra/test/app-stacks.test.ts` updates (enumerated; all other
assertions carry):**

1. Delete `PLACEHOLDER_IMAGE` + its comment. Replace with the D1
   invariant (per API stack: exactly 1 `AWS::ECR::Repository`;
   container `Image` is an intrinsic object; template JSON contains
   no `amazonlinux`).
2. **Seller:** env exact key set
   `['AWS_REGION','DYNAMODB_COUPONS_TABLE','DYNAMODB_PRODUCT_CATALOG_TABLE','SELLER_CATALOG_BACKEND']`
   with literal values `dynamo`/`product-catalog`/`coupons` and
   `AWS_REGION` an intrinsic containing `AWS::Region`; secrets exact
   key set `['CDP_API_KEY_ID','CDP_API_KEY_SECRET','SELLER_ADDRESS']`
   with the seller-address export ref (existing assertion carries) and,
   for each CDP entry, the cdp-credentials export ref **plus** its own
   field name in the valueFrom (a field-swap mutant must fail);
   zero `AWS::DynamoDB::Table` resources; IAM policy JSON contains
   both imported table names and `dynamodb:GetItem` + `dynamodb:Scan`;
   target group `HealthCheckPath = '/offers'`, matcher `200`.
3. **Buyer:** env exact sorted key set
   `['AWS_REGION','COGNITO_USER_POOL_CLIENT_ID','COGNITO_USER_POOL_ID','DYNAMODB_TASK_LEDGER_TABLE','LEDGER_BACKEND','SELLER_API_URL','X402_KMS_KEY_ID']`
   with `LEDGER_BACKEND='dynamo'`, `DYNAMODB_TASK_LEDGER_TABLE='task-ledger'`,
   and source-specific export pins for `X402_KMS_KEY_ID`,
   `SELLER_API_URL` (existing) and both `COGNITO_*` (user-pool vs
   user-pool-client exports, distinguished — mirror the authorizer
   hardening style); `TASK_LEDGER_TABLE`/`USER_SETTINGS_TABLE` absent;
   secrets exactly `['SELLER_ADDRESS']` (existing); task definition
   `TaskRoleArn` references the `buyer-payment` role export from
   `KmsStack`; IAM JSON contains `task-ledger` and the `grantReadWrite`
   action set (**coder probe:** pin the exact actions lib 2.279.0
   emits for `grantReadWrite` — expected `GetItem/PutItem/UpdateItem/DeleteItem`
   family; assert at least `dynamodb:PutItem` + `dynamodb:GetItem`
   against the ledger table name); health check `'/chat'` + `405`.
4. **Web:** deployment count `0 → 1` (title updated to match); all
   other web assertions carry (bucket/distribution/OAC/SPA/outputs).
5. **Cross-cutting:** add "no `amazonlinux` substring" to the existing
   no-`SecretString`/`/tasks`/vpc-context sweep; the
   outputs-intrinsic sweep carries unchanged.
6. Everything else (seller/buyer resource counts, JWT authorizer
   hardening, ALB integration hardening, Cognito/KMS/Secrets blocks)
   carries **verbatim**.

**Entrypoint Python unit tests: NONE (decided).** The entrypoints are
composition glue over already-gated logic (D2 table); their real
failure modes are wiring failures (wrong import path, missing package,
env-name mismatch, root user), which the Docker smokes below detect
*better* than an in-process test importing `app` from the repo tree
(where workspace `PYTHONPATH` masks exactly the packaging bugs this
slice exists to prove absent). A `test_*.py` under `infra/runtime/`
would also be root-pytest-collected (coverage/gate surface for glue
with no mutation value — mutmut collects only root `tests/`). The
smokes are the acceptance; entrypoint files are named `app.py` so the
repo gates never collect them.

**Docker smokes (in §3, verbatim):** build both production images;
assert non-root (`id -u` = 10001) and in-container import
(`app.title`) in both; seller `GET /offers` → 200 and unpaid
`GET /agregador/cupons` → 402; buyer `POST /chat` without Bearer → 401,
with literal `garbage` Bearer → 401 (not JWT-shaped → PyJWT raises
before any JWKS fetch), `GET /chat` → 405. **No facilitator, LLM, or
Cognito network call occurs on any smoked path** (code-order: auth
dependency before runner/transport; 402 gate before facilitator;
seller smoke pins `SELLER_CATALOG_BACKEND=simdata` in-container
because neither smoked seller path reads the catalog). **The buyer
happy path is explicitly NOT smoked** — it requires a valid Cognito
token, a live LLM turn, and a seller call; that proof belongs to a
deploy/live slice (recorded in §4, risk R4).

### D8 — File manifest, scope guards, hardender, loop rule

**Create:**

| Path | Content |
|---|---|
| `infra/runtime/seller-api/Dockerfile` | D3 seller image. |
| `infra/runtime/seller-api/app.py` | D2 seller entrypoint (import-and-serve). |
| `infra/runtime/buyer-api/Dockerfile` | D3 buyer image. |
| `infra/runtime/buyer-api/app.py` | D2 buyer composition root (JWKS verify + tools_factory + StrandsTurnRunner). |
| `infra/cdk.json` | D6 app command + empty context. |

**Modify:**

| Path | Change |
|---|---|
| `infra/package.json` | Add exact devDep `aws-cdk 2.1150.0`; `deploy` → `cdk deploy --all`. `synth` script unchanged. |
| `infra/src/main.ts` | **Exactly two hunks:** (1) line 69 outdir → `process.env.CDK_OUTDIR ?? 'cdk.out'` (D6); (2) seller instantiation gains `cdpCredentialsSecret: secretsStack.cdpCredentialsSecret,` (D4). `Challenge2Stack` class + instantiation byte-unchanged (QA diffs this). |
| `infra/src/stacks/fargate-api.ts` | `image` + `healthCheck` required props, optional `taskRole`; placeholder deleted; `RUNTIME_ASSET_EXCLUDES` + repo-root path exported; health check applied at `addTargets`. |
| `infra/src/stacks/seller-api.ts` | D1 `fromAsset` image; D4 env/secrets tables + catalog/coupons `grantRead`; props gain `cdpCredentialsSecret`; `/offers` health check. |
| `infra/src/stacks/buyer-api.ts` | D1 `fromAsset` image; D4 env rename/table (7 keys), `buyer-payment` as task role, ledger `grantReadWrite`; `/chat` 405 health check. |
| `infra/src/stacks/web.ts` | D5 `BucketDeployment` (asset dist, `['/*']`, prune). |
| `infra/test/app-stacks.test.ts` | D7 enumerated assertion updates only. |

**Explicitly untouched:** `infra/local/**` (all local Dockerfiles,
shims, compose), `infra/src/stacks/{cognito,kms,secrets}.ts`,
`infra/src/seed/**`, `infra/test/seed-mapping.test.ts`,
`infra/tsconfig.json`, `apps/web/**` (zero edits expected — the build
output `dist/` is generated, ignored, never committed).
Generated locally, ignored/untracked, **not** part of the diff:
`infra/node_modules/`, `infra/package-lock.json`, `infra/dist/`,
`infra/cdk.out/`, `apps/web/node_modules/`, `apps/web/dist/`,
local Docker image tags from the smokes.

**Scope guards (binding).** Allowed: `infra/**` files above +
`docs/plans/45*` (this spec; the coder does not edit it). Forbidden:
`apps/seller-api/**`, `apps/buyer-api/**`, `benchmarks/**`,
`packages/**`, `features/**`, root `pyproject.toml`/`uv.lock`,
`tests/test_seller_hardening.py`, `scripts/gates/**`, `.kilo/**`,
`DONT-MODIFY-*`, all other `docs/plans/**`. **No AWS calls, no deploy,
no bootstrap** — synth only. Network use: the one-time
`npm install`/`npm ci`/`npm run build` + Docker pulls/builds of
already-declared dependencies. No secret values anywhere (CDP secret
*fields* are names, never values).

**Hardender verdict: SKIPPED for this slice.** Justification tied to
the D2 split: every line under `infra/runtime/` is composition glue
(constructor calls, env plumbing, library delegation to PyJWT) over
logic that is already gated in `apps/**`; there is no new
pricing/cap/auth/persistence decision to harden, and the entrypoints
sit outside the pinned lint/mutation scopes by design (D7). Condition:
if review finds logic-classified code beyond the D2 table in the
entrypoints, that is a loop-back and the hardender question reopens
with the specifier before proceeding.

**Loop rule:** max **2 loop-backs per cause** → stop and escalate to
the human with evidence; thresholds (gate counts, smoke codes, exact
pins) are **never renegotiated in-loop**. The coder records the
pre-change gate baseline counts (§1) in the handoff before editing.

## 3. Acceptance / verification (binary exit)

Preconditions (hard): Docker daemon running; web built **before** any
infra test/synth (D5); `infra/node_modules` installed once. All
commands verbatim from the repo root; every one must exit 0 except the
explicitly-noted aggregate gate exit. QA runs the same set
clean-context (diff + raw gate output + this spec only):

```bash
# 0. Web build FIRST (D5 precondition) — dist is gitignored build output:
npm ci --prefix apps/web && npm run build --prefix apps/web
test -f apps/web/dist/index.html        # exit 0

# 1. Infra install (one-time network use) + tests (docker builds happen here too):
npm install --prefix infra
npm test --prefix infra                 # seed-mapping (untouched) + app-stacks D7 assertions

# 2. Legacy synth gate (unchanged script), then template greps:
npm run synth --prefix infra
ls infra/cdk.out/*.template.json | wc -l   # expect: 7
grep -c 'AWS::DynamoDB::Table' infra/cdk.out/Challenge2Stack.template.json          # expect: 4
grep -c 'PAY_PER_REQUEST' infra/cdk.out/Challenge2Stack.template.json               # expect: 4
grep -c 'SeedBundleSha256' infra/cdk.out/Challenge2Stack.template.json              # expect: >= 1
grep -c 'SeedProductCount' infra/cdk.out/Challenge2Stack.template.json              # expect: >= 1
# Seller:
grep -c 'AWS::ECR::Repository' infra/cdk.out/SellerApiStack.template.json           # expect: 0 (principal note (a): lib 2.279 fromAsset uses bootstrap container-assets repo; see *.assets.json dockerImages)
grep -c 'AWS::ECS::TaskDefinition' infra/cdk.out/SellerApiStack.template.json       # expect: 1
! grep -q 'amazonlinux' infra/cdk.out/SellerApiStack.template.json                  # exit 0 (placeholder gone)
! grep -q 'AWS::DynamoDB::Table' infra/cdk.out/SellerApiStack.template.json          # exit 0 (fromTableName only)
grep -c 'SELLER_ADDRESS' infra/cdk.out/SellerApiStack.template.json                 # expect: >= 1
grep -c 'CDP_API_KEY_ID' infra/cdk.out/SellerApiStack.template.json                 # expect: >= 1
grep -c 'CDP_API_KEY_SECRET' infra/cdk.out/SellerApiStack.template.json             # expect: >= 1
grep -c 'SELLER_CATALOG_BACKEND' infra/cdk.out/SellerApiStack.template.json         # expect: >= 1
grep -c '/offers' infra/cdk.out/SellerApiStack.template.json                        # expect: >= 1 (HC path)
# Buyer:
grep -c 'AWS::ECR::Repository' infra/cdk.out/BuyerApiStack.template.json            # expect: 0 (principal note (a))
! grep -q 'amazonlinux' infra/cdk.out/BuyerApiStack.template.json                   # exit 0
grep -c 'AWS::ApiGatewayV2::Api' infra/cdk.out/BuyerApiStack.template.json          # expect: 1
grep -c 'AWS::ApiGatewayV2::Route' infra/cdk.out/BuyerApiStack.template.json         # expect: 2
grep -c 'X402_KMS_KEY_ID' infra/cdk.out/BuyerApiStack.template.json                 # expect: >= 1
grep -c 'DYNAMODB_TASK_LEDGER_TABLE' infra/cdk.out/BuyerApiStack.template.json      # expect: >= 1
! grep -qw 'TASK_LEDGER_TABLE' infra/cdk.out/BuyerApiStack.template.json            # exit 0 (renamed)
! grep -q 'USER_SETTINGS_TABLE' infra/cdk.out/BuyerApiStack.template.json           # exit 0 (dropped)
grep -c 'LEDGER_BACKEND' infra/cdk.out/BuyerApiStack.template.json                  # expect: >= 1
grep -c 'COGNITO_USER_POOL_ID' infra/cdk.out/BuyerApiStack.template.json            # expect: >= 1
grep -c 'COGNITO_USER_POOL_CLIENT_ID' infra/cdk.out/BuyerApiStack.template.json     # expect: >= 1
grep -c 'SELLER_API_URL' infra/cdk.out/BuyerApiStack.template.json                  # expect: >= 1
grep -q '405' infra/cdk.out/BuyerApiStack.template.json                             # exit 0 (HC matcher)
! grep -q '/tasks' infra/cdk.out/BuyerApiStack.template.json                        # exit 0
# Web:
grep -c 'AWS::S3::Bucket' infra/cdk.out/WebStack.template.json                      # expect: 1
grep -c 'AWS::CloudFront::Distribution' infra/cdk.out/WebStack.template.json        # expect: 1
grep -c 'AWS::CloudFront::OriginAccessControl' infra/cdk.out/WebStack.template.json # expect: 1
grep -c 'CDKBucketDeployment' infra/cdk.out/WebStack.template.json                  # expect: >= 1 (upload wired)
# Cognito / KMS / Secrets (Plan 31 pins carry):
grep -c 'AWS::Cognito::UserPool' infra/cdk.out/CognitoStack.template.json           # expect: 1
grep -c 'AWS::KMS::Key' infra/cdk.out/KmsStack.template.json                        # expect: 1
grep -c 'ECC_SECG_P256K1' infra/cdk.out/KmsStack.template.json                      # expect: >= 1
grep -c 'AWS::SecretsManager::Secret' infra/cdk.out/SecretsManagerStack.template.json  # expect: 3
! grep -q 'SecretString' infra/cdk.out/SecretsManagerStack.template.json infra/cdk.out/SellerApiStack.template.json infra/cdk.out/BuyerApiStack.template.json infra/cdk.out/WebStack.template.json  # exit 0

# 3. Pinned-CLI synth (D6): run FROM infra/ (cdk.json discovery is
#    cwd-based); same templates via cdk.json app command:
(cd infra && npx cdk synth --quiet)
test -f infra/cdk.out/SellerApiStack.template.json && test -f infra/cdk.out/BuyerApiStack.template.json && echo "cdk synth ok"

# 4. Production image builds + smokes (NO facilitator/LLM/Cognito calls):
docker build -f infra/runtime/seller-api/Dockerfile -t desafio2-seller:packaging .
docker build -f infra/runtime/buyer-api/Dockerfile -t desafio2-buyer:packaging .

docker run -d --name seller-pkg-smoke -p 18080:8080 \
  -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e SELLER_CATALOG_BACKEND=simdata \
  desafio2-seller:packaging
for i in $(seq 1 30); do curl -sf http://localhost:18080/offers >/dev/null && break; sleep 1; done
curl -sf http://localhost:18080/offers | grep -q '/agregador/cupons'   # exit 0 (200 + routes)
[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18080/agregador/cupons)" = "402" ]
[ "$(docker exec seller-pkg-smoke id -u)" = "10001" ]
docker exec seller-pkg-smoke python -c "from app import app; print(app.title)"   # expect stdout: desafio-2 seller-api
docker stop seller-pkg-smoke

docker run -d --name buyer-pkg-smoke -p 18081:8080 \
  -e AWS_REGION=us-east-1 \
  -e COGNITO_USER_POOL_ID=us-east-1_localdummy \
  -e COGNITO_USER_POOL_CLIENT_ID=localdummy \
  -e LEDGER_BACKEND=dynamo \
  -e DYNAMODB_TASK_LEDGER_TABLE=task-ledger \
  -e SELLER_API_URL=http://seller-pkg-smoke:8080 \
  -e X402_KMS_KEY_ID= -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e AWS_ACCESS_KEY_ID=local -e AWS_SECRET_ACCESS_KEY=local \
  desafio2-buyer:packaging
for i in $(seq 1 30); do [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18081/chat)" != "000" ] && break; sleep 1; done
[ "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://localhost:18081/chat -H 'Content-Type: application/json' -d '{"message":"hello"}')" = "401" ]
[ "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://localhost:18081/chat -H 'Content-Type: application/json' -H 'Authorization: Bearer garbage' -d '{"message":"hello"}')" = "401" ]
[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18081/chat)" = "405" ]
[ "$(docker exec buyer-pkg-smoke id -u)" = "10001" ]
docker exec buyer-pkg-smoke python -c "from app import app; print(app.title)"   # expect stdout: desafio-2 buyer-api
docker stop buyer-pkg-smoke

# 5. Repo gates: FIRST remove regenerated trees the §3 steps created
#    (apps/web/node_modules trips jscpd's ignore; infra/cdk.out staged
#    assets must not be pytest-collected — loop-1 adjudication, header):
rm -rf apps/web/node_modules infra/cdk.out
#    no new failures vs the coder-recorded pre-change baseline
#    (Plan 41: lint FAIL 7 errors + complexity FAIL 3 rows pre-existing; aggregate exit 1):
./scripts/gates/check.sh
# expected summary lines: PASS test / FAIL lint (7 errors) / FAIL complexity (3 rows) /
# PASS deps / PASS duplication / PASS mutation — identical failure set to baseline.

# 6. Scope audit:
git status --porcelain
git diff --stat    # QA: D8 manifest paths only; Challenge2Stack class untouched;
                   # no apps/**, packages/**, features/**, infra/local/**, cdk.out/dist/node_modules committed
```

Any deviation from a pinned expectation (exit code, count, smoke code,
gate failure set) = loop back to the coder (max 2 per cause, D8).

## 4. Out of scope and remaining deferrals (explicit)

1. **Real deployment (later slice):** `cdk bootstrap`, manual
   `cdk deploy --all` by a human operator (Plan 05 §D.2 — never CI),
   real seeding write mode (Plan 25 §5.5). This slice is synth+smoke
   only. **Before any deploy:** populate `challenge2/seller-address`
   and `challenge2/cdp-credentials` (JSON with fields
   `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET`, D4) — unpopulated, the seller
   either fails task start (missing secret fields) or falls back to
   the adapter's keyless default (empty envs strip to unset); both are
   recorded failure modes, not silently-good states.
2. **Valid-token buyer proof (later slice):** a real Cognito-issued
   token through the JWKS `verify_fn`, a live LLM turn through
   `StrandsTurnRunner`, and an end-to-end paid call — all explicitly
   unsmoked here (D7). First proof is the deploy/live runbook's job.
3. **DynamoDB settings/session stores** (replaces in-memory defaults +
   re-adds `DYNAMODB_USER_SETTINGS_TABLE`): own spec, own gated tests.
   Until then, buyer settings/sessions are per-task-process (R5).
4. **Production KMS EIP-712 signer + real `payer` derivation**
   (Plan 41 §3.4): the executor's zero-address payer default stays;
   KMS `kms:Sign` wiring is complete (D4) but the signature format
   boundary is unchanged from `signer.py`'s recorded honest boundary.
5. **`challenge2/facilitator-api-key` consumer:** none exists; wiring
   it waits for code that reads it (recorded non-consumer, D4).
6. **Lockfile commit for `infra/`:** needs a root `.gitignore` change
   — coordinator/human territory (Plan 25 §5.6 carried). Direct pins
   + the pinned CLI carry reproducibility meanwhile.
7. **HTTPS/custom domain for the ALBs, web domain wiring, Cognito
   Hosted-UI/web token flows, user bootstrap** (Plan 31 §5.5 carried):
   unchanged, later slices.
8. **`infra/local/**` retirement or promotion:** the local stack stays
   as the dev rehearsal path; aligning its images to the production
   pins is a separate convenience change, not this slice.

## 5. Risks

- **R1 — Docker-at-synth availability:** `npm test` and both synths now
  build two images. No daemon ⇒ no green gate, and no partial claim is
  permitted (D1). Mitigated by layer caching after the first build;
  the cost is accepted as the price of honest assets.
- **R2 — `apps/web/dist` precondition:** synth/test fail loudly when
  dist is absent (D5). The failure is a *missing local build artifact*,
  easily mistaken for a code bug — §3 step 0 exists so QA never
  rediscovers it. The unconditional construct is deliberate
  (reproducibility over convenience).
- **R3 — Transitive pip float:** direct pins are exact (D3), but pip
  resolves transitives at build time; two builds on different days can
  differ below the direct surface. Mitigated by pinning the crypto
  pair explicitly and recording the resolved set in the handoff; a
  full pip lockfile is future work (same class as the infra npm
  lockfile deferral).
- **R4 — JWKS runtime network + unsmoked happy path:** the
  `verify_fn` fetches Cognito JWKS at runtime (cached by PyJWKClient);
  only the fail-closed paths are smoked (D7), and only the
  not-JWT-shaped garbage token is guaranteed fetch-free. A mis-pinned
  issuer/audience would 401 every real user while passing this slice —
  accepted, recorded, and assigned to the live-proof slice (§4.2);
  the env names and issuer construction are template-pinned here so
  the values themselves cannot drift silently.
- **R5 — In-memory settings/sessions:** buyer settings and chat
  sessions live per task process and vanish on restart/redeploy
  (ledger rows persist in DynamoDB). Coherent at `desiredCount: 1`
  for the verified shape; recorded so the deploy slice does not
  mistake it for the Plan 05 DynamoDB-settings design.
- **R6 — Asset context size/hash churn:** without the D1 excludes the
  repo-root context would stage `node_modules`/worktree trees and hash
  would churn on unrelated changes. The pinned exclude list is the
  mitigation; the coder records the staged context size from the
  build log in the handoff (expected: small — closure copies only).
- **R7 — CLI/lib version skew:** the pinned CLI (2.1150.0) is not the
  lib version (2.279.0) because no such CLI exists (§1). Compatibility
  is proven empirically by the dual-synth acceptance; a future CLI or
  lib bump must re-pin both deliberately and re-run §3, never float.
- **R8 — `buyer-payment` role as task role:** one role now holds KMS
  sign (key policy) + ledger RW (IAM policy). This is the pre-existing
  Plan 31 design intent, but it concentrates privilege; the deploy
  slice should confirm the task role needs nothing else. Recorded,
  not silently broadened (no other grants added here).
- **R9 — 405 health-check assumption:** relies on FastAPI returning
  405 for `GET /chat` before auth dependencies. Verified on the real
  image in §3 step 4; if a future buyer route change adds a GET route,
  the matcher must be revisited in that slice (the D7 test pins the
  matcher so the drift is visible).

## 6. Handoff (principal collects; coder starts from §3)

```
goal: slice/runtime-packaging (Plan 45, D1-D8 as gated 2026-12-12)
acceptance: none newly bound (no ACC maps, header statement); §3 binary set is the verdict
diff: <stat + paths; D8 manifest only; Challenge2Stack class untouched;
       apps/packages/features/infra-local diffs empty; no dist/cdk.out/node_modules committed>
probes: <fromAsset template shape observed; BucketDeployment module resolved;
         grantReadWrite action set pinned; staged context size; resolved pip set>
gates: <verbatim §3 output incl. dual-synth greps + docker smoke codes/titles;
        baseline counts recorded before editing; failure set identical to baseline>
loops: <n>/<cause>    pending: <text>
hardender: skipped per D8 (glue-only entrypoints) — or <reopened cause>
risks: R1 docker-at-synth · R4 JWKS happy path unsmoked · R5 in-memory stores · R7 CLI/lib skew (empirically discharged)
delivery: branch push + PR to main on QA pass; never push main, never merge
```

## 7. Outcome — KMS payer derivation (§4.4 deferral, 2026-12-14)

Live evidence (coordinator 2026-12-13): deployed buyer paid tools
blocked pre-flight — `PaidCallExecutor` payer defaulted to the zero
address and production composition never overrode it, so paid calls
signed `from = 0x000…0` and never reached seller HTTP. The KMS wallet
address is derived at runtime only; no deployed address literal is
recorded in this repo.

Implementation (branch `slice/kms-payer-derivation`):

- `buyer_api.signer`: pure-Python Keccak-256 (no new dependency;
  `hashlib.sha3_256` is FIPS SHA-3, not Keccak — pinned by vectors),
  `address_from_public_key_der` (lazy `cryptography` DER parse,
  secp256k1-only, EIP-55), `derive_payer_address` (lazy boto3
  `kms:GetPublicKey`, per-key-id process cache on the default-client
  path; injected client is an uncached test seam). Vector evidence:
  privkey 1 → `0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf`; Hardhat #0
  → `0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266`.
- `buyer_api.paid`: fail-closed guard — a signer declaring a KMS key
  id (`hasattr(signer, "key_id") and signer.key_id`) with an
  empty/zero payer raises `ValueError` at executor construction.
  Explicit non-zero payer always wins; fake-port/duck test signers and
  the zero default for explicit-test compositions are unchanged.
- `infra/runtime/buyer-api/app.py`: `_tools_factory` passes
  `payer=derive_payer_address(key_id=signer.key_id)` (the same file is
  copied into the buyer-lambda image, so both compositions derive).
- `infra/src/stacks/kms.ts`: key-policy statement now grants
  `['kms:Sign', 'kms:GetPublicKey']` to the buyer-payment role only
  (jest pin: exactly one such statement; synth grep count 1).

Gates (principal aggregate, verbatim summary): `2303 passed,
20 skipped` test PASS · lint PASS · complexity PASS (378 checked,
0 at/over CRAP 10) · deps PASS (4 kept) · duplication PASS (21 clones,
0.74%) · mutation PASS (`survived=0 unchecked=0`). Infra jest
82/82 pass. QA clean-context PASS: frozen `features/` 76 passed /
20 skipped, zero delta; derivation/guard/composition/IAM probes all
green. Loops: lint 1/2 closed (`TRY004` noqa — `ValueError` is the
frozen invalid-key-material contract); mutation-equivalent 1/2
closed (7 proven equivalents retired by behavior-identical
restructures, Plan 59 precedent). Duplication red once was
generated-tree (`apps/web/node_modules`) poisoning, adjudicated per
§3 loop 1 — trees removed, not code.

Recorded debt (architect, non-blocking): `cryptography` is a
transitive-only uv dependency of `buyer-api` but a standalone pin
(`51.0.1`) in both production Dockerfiles — those pins are now
load-bearing. Declare it directly in `apps/buyer-api/pyproject.toml`
(+ `uv.lock` regen) in the next slice authorized to touch them.

Deferred (not this slice): coordinator redeploys buyer runtime after
merge, human funds the derived wallet on Base Sepolia, then live
paid smoke. No deploy from the slice session; delivery is
commit + push + PR to `main` on QA pass, never merge.
