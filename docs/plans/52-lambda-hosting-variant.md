# 52 — Lambda + API Gateway hosting variant for seller-api and buyer-api (working spec)

> **Status: APPROVED at human gate — recorded 2026-12-13 (coordinator
> brief = the human gate approval for this slice's scope; no gate
> questions are re-asked. The §7 questions are recorded Plan-31-style
> with the brief's pre-approved recommendations pinned as decisions
> D1–D9 below.)** Scope approved: add a Lambda + HTTP API hosting
> variant for both APIs that deploys under the fellowship account's
> SCP (which denies `elasticloadbalancing:*` and `cloudfront:*` even
> for reads — the Fargate+ALB and CloudFront stacks cannot deploy
> there), reusing the Plan 45 container images and the already-deployed
> foundations (Challenge2Stack tables, SecretsManagerStack,
> CognitoStack, KmsStack). Delivery authorized: commit the branch,
> push the branch, open a PR to `main` on QA pass; **never push
> `main`, never merge**. **No deploy from this session** — synth-only
> offline plus local Docker smokes; the coordinator deploys
> post-merge (§D8 records the command shape). This spec is the
> slice's frozen acceptance (§3). No `.feature` file is changed by
> this document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance,
> author ≠ reviewer), Plan 31 D1–D6 (Fargate stacks + foundations this
> variant mirrors), Plan 45 D1–D8 (production images/entrypoints this
> variant reuses; loop-1 gate-poisoning precedent), Plan 48 (Desafio-1
> SCP precedent, §1.10 credential bridge, §1.11 budget, §3.2.3 CORS
> open pick).
> Principal adjudication 2026-12-13 (loop 1, cause: gated-outdir
> staging recursion — spec conflict D9-vs-§3 resolved, no decision
> changed): the gated synth writes `infra/cdk.out-lambda` inside the
> repo-root asset context; without an exclude, asset staging copies
> its own tmp dir recursively (`ENAMETOOLONG`). Appending
> `'infra/cdk.out-lambda'` to `RUNTIME_ASSET_EXCLUDES` in
> `fargate-api.ts` is ACCEPTED: the baseline's own add-only contract
> permits appends (Plan 45 D1), default synth must stay template-
> neutral (re-proven by §3 step-2 greps after the append), and
> per-stack excludes alone cannot fix Fargate asset staging.
> Provenance: `gauntlet_specifier`, 2026-12-13; branch
> `slice/lambda-hosting` at base `8a1d20b`
> (clean tree at spec start). Account context verified live by the
> coordinator 2026-12-13 (account `826373215570`, `us-east-1`, SSO
> profile `desafio-2`): the SCP denies ELB/CloudFront; APIGW REST +
> HTTP, Lambda, S3, Bedrock, DynamoDB, Cognito, KMS, Secrets Manager,
> Logs are allowed. Foundations Challenge2Stack,
> SecretsManagerStack (seller-address + cdp-credentials populated),
> CognitoStack, KmsStack are **already deployed**.

**Goal.** Add `SellerLambdaStack` and `BuyerLambdaStack` — HTTP API
(v2) → Lambda (container image, Mangum ASGI handler) — for both APIs,
env-gated in `main.ts` so the default synth stays the honest 7
templates (the Fargate/ALB + CloudFront path remains the
unrestricted-account path, byte-intact). Secrets reach the apps
through an identical app-read env contract (`SELLER_ADDRESS`,
`CDP_API_KEY_ID`/`CDP_API_KEY_SECRET`) via a fail-fast entrypoint
loader fed by plumbing ARN envs. Verified offline-of-AWS by infra
tests, dual synth (default + gated), and in-container handler
smokes. (**No AWS calls, no deploy, no bootstrap from this session.**)

**Frozen-acceptance statement.** No ACC-001…066 scenario maps to
hosting shape (Plan 31 D6 / Plan 45 precedent: infrastructure
packaging/hosting has no Gherkin). Some scenarios are *exercised*
indirectly by the smokes (seller offers/402 shape, buyer 401
fail-closed) through their already-landed unit-test bindings only —
this slice binds nothing new and **proposes no `features/**` delta**.
QA's verdict is on §3, clean-context.

## 1. Verified inventory (2026-12-13, this worktree + probes)

| Source | Verified fact this spec builds on |
|---|---|
| `git` / toolchain | HEAD `8a1d20b` (merge PR #41), branch `slice/lambda-hosting`, clean tree at spec start. node v24.22.3, python 3.13.18, Docker 29.9.2-ce daemon running. **`infra/node_modules` ABSENT** (re-verified this session) — one-time `npm install` is a gate step (§3). Root `.gitignore` ignores `package-lock.json` globally (Plan 45 §1 carries). |
| `infra/src/main.ts` (read this session) | `Challenge2Stack` byte-untouched class (lines 19–67) + 7 stack instantiations: `SecretsManagerStack`, `CognitoStack`, `KmsStack`, `SellerApiStack` (seller-address + cdp-credentials secret props), `BuyerApiStack` (cognito/kms stacks, seller-address secret, `sellerApiStack.apiUrl`), `WebStack`. `App({ outdir: process.env.CDK_OUTDIR ?? 'cdk.out' })` (Plan 45 D6). Plan 45 §3 acceptance expects exactly **7 templates** on default synth — D8 keeps that. |
| `infra/src/stacks/fargate-api.ts` (read) | Shared helper; `REPO_ROOT` = 4 levels up from compiled `infra/dist/src/stacks/*.js`; `RUNTIME_ASSET_EXCLUDES` add-only baseline incl. the Plan 45 loop-1 test-tree fix (`tests`, `**/tests`, `scripts`, `features`, `benchmarks`, `docs`, `src`). Lambda stacks import both verbatim (D2) — no new excludes needed (D9). |
| `SellerApiStack` (read) | `fromAsset(REPO_ROOT, {file: 'infra/runtime/seller-api/Dockerfile', exclude})`; health `/offers` 200; env `{AWS_REGION` intrinsic, `SELLER_CATALOG_BACKEND=dynamo`, `DYNAMODB_PRODUCT_CATALOG_TABLE=product-catalog`, `DYNAMODB_COUPONS_TABLE=coupons}`; secrets `{SELLER_ADDRESS` whole ← seller-address secret, `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET` ← cdp-credentials JSON fields}`; task role `grantReadData` on product-catalog + coupons via `Table.fromTableName`; output `SellerApiUrl=http://<ALB DNS>`. `FACILITATOR_URL` omitted by design. |
| `BuyerApiStack` (read) | `fromAsset(.../buyer-api/Dockerfile)`; health `/chat` 405; task role = `kmsStack.buyerPaymentRole`; env `{X402_KMS_KEY_ID` ← kms keyId, `LEDGER_BACKEND=dynamo`, `DYNAMODB_TASK_LEDGER_TABLE=task-ledger`, `SELLER_API_URL` ← `sellerApiStack.apiUrl`, `COGNITO_USER_POOL_ID`/`COGNITO_USER_POOL_CLIENT_ID` ← cognito stack, `AWS_REGION` intrinsic}`; secrets `{SELLER_ADDRESS` whole}`; ledger `grantReadWriteData(task-ledger)` on the task role; HTTP API + `HttpJwtAuthorizer` (issuer `https://cognito-idp.<region>.amazonaws.com/<poolId>`, audience `[clientId]`, identitySource `$request.header.Authorization`) on `POST /chat` + `PUT /settings` via VPC link → ALB. Output `BuyerApiUrl`. |
| `KmsStack` (read) | `ECC_SECG_P256K1`/`SIGN_VERIFY` key, `RemovalPolicy.RETAIN`; `buyer-payment` role `roleName='buyer-payment'` trusted by `ecs-tasks.amazonaws.com` **only**; key policy grants `kms:Sign` to that role only (+ CDK root-enable statement). **Already deployed** — any change must be update-in-place, no destroy/replace (D5). |
| `SecretsManagerStack` / `CognitoStack` (read) | 3 valueless RETAIN secrets `challenge2/{seller-address,facilitator-api-key,cdp-credentials}`; props `sellerAddressSecret`/`facilitatorApiKeySecret`/`cdpCredentialsSecret`; ARN outputs. Cognito: admin-create-only pool + secret-less client; props `userPool`/`userPoolClient`. Both **already deployed**, seller-address + cdp-credentials populated live (coordinator-verified). |
| `infra/runtime/seller-api/app.py` + `Dockerfile` (read) | `app.py` (3 lines): `from seller_api.main import app` — module-level app = `create_app()` at `seller_api/main.py:969`. Reads `SELLER_ADDRESS` at app construction (default zero address, `main.py:855`); CDP pair envs read **lazily** at first facilitator-client build, both-or-neither (`main.py:546-557`); `SELLER_CATALOG_BACKEND` env. Dockerfile: `python:3.13-slim@sha256:168d3a5d…`, pip pins `fastapi==0.167.0 uvicorn==0.56.0 x402[fastapi]==2.31.0 pydantic==2.14.4 boto3==1.44.23 cdp-sdk==1.54.1`, non-root uid 10001, uvicorn CMD `app:app` :8080. |
| `infra/runtime/buyer-api/app.py` + `Dockerfile` (read) | 59-line composition root: `_verify_fn` (PyJWT `PyJWKClient`; `AWS_REGION`/`COGNITO_USER_POOL_ID`/`COGNITO_USER_POOL_CLIENT_ID` read **per call**; lazy singleton), `_tools_factory` (per-request `PaidCallExecutor` + `Signer()` + `HttpxSellerTransport(os.environ["SELLER_API_URL"])`), `app = create_app(verify_fn, StrandsTurnRunner(tools_factory))`. Dockerfile pins add `strands-agents==1.69.0`, `x402[evm]==2.31.0`, `httpx==0.29.0`, `PyJWT[crypto]==2.15.1`, `cryptography==51.0.1`. |
| **Signer KMS call (verified this session — D5 load-bearing)** | `apps/buyer-api/src/buyer_api/signer.py:50-51` reads `X402_KMS_KEY_ID`/`SELLER_ADDRESS` into **module globals at import**. `KmsSignerAdapter.sign` (lines 137–159) makes a **real** `boto3.client("kms").sign(KeyId=…, Message=<digest>, MessageType="DIGEST", SigningAlgorithm="ECDSA_SHA_256")` call; `Signer()` with no args constructs that adapter (line 181). So `kms:Sign` authorization for the Lambda execution principal is a **live requirement**, not deferred wiring — and the secrets loader must run **before** `signer.py` (and anything importing it, incl. `paid.py`) is imported (D4). The signature format boundary (sha256-of-payload, not EIP-712) is unchanged by this slice — no signing logic is touched. |
| Routes / streaming (grep-verified) | Seller: `GET /offers` (free), `GET /agregador/cupons`, `POST /loja/cupons/aplicaveis`, `POST /entregas/cotacoes` (paid x402; unsigned → 402 + `PAYMENT-REQUIRED` header before any facilitator call). Buyer: `POST /chat`, `PUT /settings` (auth dependency first; missing Bearer → 401 before `verify_fn`). **Zero `StreamingResponse` anywhere in `apps/**`** (grep this session) — both apps are plain request/response; no SSE/streaming semantics exist to preserve. |
| `infra/test/app-stacks.test.ts` (read) | `node:test` + `Template.fromStack`, own `App`, imports stack modules only (never `main.ts`). Pins exact Fargate env sets, secret sources (export refs + CDP field names), JWT authorizer hardening, zero `SecretString`/`/tasks`/`amazonlinux`, KMS sign-statement hardening (exactly one `kms:Sign` statement, principal = buyer-payment role), outputs-intrinsic. **This file stays byte-untouched** (D7/D9) — the Lambda assertions live in a new file. `seed-mapping.test.ts` untouched. |
| Gate poisoning precedent (Plan 45 loop-1) | Root pytest collects recursively: any new `test_*.py`/`conftest.py` under `infra/` would be collected; staged `cdk.out` assets poison collection unless removed before repo gates. Entrypoints are named `app.py` deliberately; the handler-smoke harness follows the same rule (D7). |
| **Probe (this session): Mangum on PyPI** | `mangum==0.22.0` is the current release (probed PyPI JSON + `pip download --no-deps` wheel to scratch, cleaned after): classifier `License :: OSI Approved :: MIT License`, `requires_python >=3.10`, sole dependency `typing-extensions`. Wheel inspection: `mangum/handlers/api_gateway.py` branches on `event_version == "2.0"` — **API Gateway payload format 2.0 supported** (auto-detected by bare `Mangum(app)`). D2 pins `0.22.0`. |
| **Probe (this session): aws-lambda-web-adapter** | AWS-published extension layers (`arn:aws:lambda:<region>:753240867330:layer:LambdaAdapter-<runtime>:<version>` form, per region × arch × runtime matrix). The honest pin is therefore a literal-ARN matrix, not a pip pin; it also runs the app as an HTTP subprocess on localhost:8080 under uvicorn. Evaluated and rejected in D2. |
| **Probe (this session): CDK Lambda image CMD override** | `aws-cdk-lib@2.279.0` type definitions fetched (unpkg): `AssetImageCodeProps` (the props of `DockerImageCode.fromImageAsset`) carries `cmd?: string[]` — "Specify or override the CMD on the specified Docker image… in exec form". D3 pins `cmd: ['app.handler']`; coder probe (expected): `tsc` accepts the prop and the template carries `ImageConfig.Command = ['app.handler']` (D7 asserts). `FunctionOptions.role` docs in the same lib confirm a **supplied** role must be given the basic-execution managed policy by the caller (feeds D5). |
| Plan 48 anchors | §1.10: CDK 2.1150 needs `eval "$(aws configure export-credentials --profile desafio-2 --format env)"` because the SSO `login_session` profile is invisible to its SDK v2 (Desafio-1 pattern). §1.11: fellow budget ≈ US$20 — serverless-only footprint is the cost discipline. §3.2.3: browser→execute-api direct was the honest path; CORS origin pick `[HUMAN]`-open (D6). Foundations already deployed; web frontend manually deployed to an S3 website bucket as operator workaround — `WebStack` remains for unrestricted accounts, out of scope here. |

## 2. Decisions

### D1 — Stack decomposition: two stacks; buyer wired to the Lambda seller

New stacks, mirroring the Plan 31 per-service shape (one stack per
service, same found­ation props):

| Stack ID (file) | Contents |
|---|---|
| `SellerLambdaStack` (`infra/src/stacks/seller-lambda.ts`) | `lambda.Function` (image, D2/D3) + `apigwv2.HttpApi` + 4 routes, **no authorizer** (D6). Output `SellerLambdaApiUrl`. Props: `sellerAddressSecret`, `cdpCredentialsSecret` (the `Secret` objects, same as `SellerApiStack`). Public readonly: `apiUrl`, `httpApi`, `lambdaFunction`. |
| `BuyerLambdaStack` (`infra/src/stacks/buyer-lambda.ts`) | `lambda.Function` (image; role = `kmsStack.buyerPaymentRole`, D5) + `apigwv2.HttpApi` + JWT authorizer + 2 routes (D6). Output `BuyerLambdaApiUrl`. Props: `cognitoStack`, `kmsStack`, `sellerAddressSecret`, `sellerApiUrl` (string). Public readonly: `apiUrl`, `httpApi`, `lambdaFunction`, `authorizer`. |

**Buyer `SELLER_API_URL` ← `SellerLambdaStack.apiUrl`** (the
execute-api URL of the Lambda seller), **not** `SellerApiStack.apiUrl`.
Rationale: the variant must be self-contained under this SCP — wiring
the buyer Lambda to the Fargate seller's ALB URL would point it at a
stack that cannot deploy in this account (fake wiring of the kind
Plan 31 rejected). The Fargate `BuyerApiStack` keeps its existing
ALB-source wiring untouched. Cross-stack dependency
`BuyerLambdaStack → SellerLambdaStack` is acyclic (seller imports
only SecretsManagerStack).

*Rejected:* one `ApiLambdaStack` — conflates two services with
different roles (seller auto-role vs buyer-payment reuse), different
authorizers and different deploy blast radii into a single update
unit, and breaks the per-service file/stack symmetry every test in
`app-stacks.test.ts` is organized around. Rejected.

### D2 — Adapter: Mangum `0.22.0`, pip-pinned in both images

**Decision: `mangum==0.22.0`** (probed §1: MIT classifier, sole dep
`typing-extensions`, `requires_python>=3.10`, payload-format-2.0
handler branch verified in the wheel). Handler export in each
entrypoint: `from mangum import Mangum` … `handler = Mangum(app)`
(bare construction — event-shape auto-detection is the library's
documented default and the probed 2.0 branch; no kwargs invented).

Evaluation against the runner-up:

| Criterion | Mangum (chosen) | aws-lambda-web-adapter layer |
|---|---|---|
| Pinning form | One exact pip line `"mangum==0.22.0"` in both Dockerfiles — identical form to every existing Plan 45 pin; `typing-extensions` is the only transitive added. | Literal layer ARN per region × arch × runtime (`…753240867330:layer:LambdaAdapter-…:<ver>`); a matrix of literals to keep current, region-locked strings in an otherwise env-agnostic synth. |
| Entrypoint impact | In-process ASGI handler called directly by the Lambda runtime (CMD override `app.handler`, D3). The D4 secrets loader runs in the same process **before** the app import — the only shape that satisfies signer.py's import-time env reads. | App runs as a uvicorn subprocess behind the extension; the loader would need a wrapper entrypoint script that fetches secrets *before* exec-ing uvicorn — a second process shape to smoke and to fail. |
| Offline smoke | Handler is a plain callable: the §3 smoke feeds payload-2.0 event dicts to `app.handler` **inside the built image** — packaging-proving and network-free on the smoked paths. | Smoke would need the Lambda Runtime Interface Emulator + the extension layer present — not available offline in a plain `docker run`. |
| Cold start | Mangum import is negligible next to the app import itself (buyer imports Strands at module load either way). No subprocess boot. | Extension + full uvicorn server boot per execution environment. |
| Header/status fidelity | Mangum translates ASGI messages ⇄ payload-2.0 events in-process; the 402 `PAYMENT-REQUIRED` header and 401 shapes are asserted verbatim by the smoke (D7). | HTTP round-trip through localhost preserves headers trivially, but at the cost of the subprocess + layer above. Fidelity is not the differentiator; testability is. |

**Python-env justification (binding):** Mangum enters **only** the
two Dockerfiles' pip pins. No `apps/**` pyproject change, no root
`pyproject.toml`/`uv.lock` change, no lock regen: the entrypoints
under `infra/runtime/` are infra glue outside the uv workspace, and
root pytest never imports them (named `app.py`, not collected —
Plan 45 D7). Both images must carry Mangum even though Fargate
serves via uvicorn, because both entrypoints now import it
unconditionally at module load (D3) — the Plan 45 image-completeness
precedent (PyJWT/cryptography pins). The coder records the resolved
`typing-extensions` version from the build log in the handoff (R3
class). *Probe expectation: `./scripts/gates/test.sh` untouched-green
with zero python-env diff; any need to touch the lockfile is a
loop-back with evidence, never an in-loop lock regen.*

*Rejected:* `Mangum` with custom kwargs (handler-class pinning,
lifespan overrides) — invented configuration with no probed need;
the bare form is smoke-verified in §3. A hand-rolled ASGI→event
adapter in the entrypoint — new logic-classified code duplicating a
MIT library's gated-by-use surface; rejected.

### D3 — Image/entrypoint delta: one image per service serves both runtimes

The Plan 45 Dockerfiles and entrypoints already carry everything
both runtimes need; the delta is additive glue only:

1. **Dockerfiles (both):** add the single pip line `"mangum==0.22.0"`
   to the existing `RUN pip install` block. Base digest, pins,
   non-root uid 10001, `EXPOSE 8080`, and the uvicorn `CMD` are
   **unchanged** — Fargate keeps serving `uvicorn app:app`, Lambda
   overrides CMD at deploy time (below). No `Dockerfile.lambda`
   files (a second image definition per service is a drift surface
   for zero gain — rejected).
2. **CDK image form (both Lambda stacks):**
   ```ts
   lambda.DockerImageCode.fromImageAsset(REPO_ROOT, {
     file: 'infra/runtime/<service>/Dockerfile',
     exclude: RUNTIME_ASSET_EXCLUDES,
     cmd: ['app.handler'],
   })
   ```
   on `new lambda.Function(this, 'Function', { runtime:
   lambda.Runtime.FROM_IMAGE, handler: lambda.Handler.FROM_IMAGE,
   … })`. (`cmd`-override capability probed in lib 2.279.0, §1.)
3. **Entrypoints:** `app.py` gains the D4 loader (before any app
   import) and the Mangum handler export (after `app` exists).
   Seller keeps `from seller_api.main import app` as its app source;
   buyer keeps its D2 composition code **verbatim** except the
   import-block reorder the loader forces (loader + its `os`/`json`
   imports move above the `buyer_api.*` imports; `jwt` imports may
   stay with the buyer block). Line budgets (reviewer-enforced):
   seller `app.py` ≤ ~50 lines total, buyer ≤ ~90 lines total,
   comments included.

**Glue-vs-logic split (explicit — drives the hardender verdict, D9):**

| Entrypoint element | Class | Why |
|---|---|---|
| Secrets loader: presence check, `get_secret_value` fetch, JSON-field extraction, `os.environ` injection, fail-fast `RuntimeError` | Glue | Env plumbing from the Secrets Manager API into the *identical* env contract the apps already read; the only branches are presence/plumbing branches — no value is interpreted, defaulted, or branched on (§D4 table). |
| `handler = Mangum(app)` | Glue | Library delegation; all event translation semantics are Mangum's. |
| Buyer import-block reorder | Glue | Ordering plumbing forced by signer.py's import-time reads (§1). |
| *(absent, by design)* pricing, cap checks, persistence mapping, token policy, signing | — | None of it is written here; all of it lives in landed `apps/**` code. `infra/runtime/**` edits are glue-only. |

REVIEWER CHECK: any branching beyond presence/fetch/field-extract in
the loader, or any change to the buyer composition functions, is
**logic** — loop back (D9) and re-assess hardender with the
specifier.

*Rejected:* separate `Dockerfile.lambda` + `app.lambda.py` files
(duplicated image/entrypoint definitions that drift from the Fargate
path — the exact Plan 31 D2 trap in a new costume); **zero**
`apps/**` edits (the env reads that force loader ordering live in
landed app code and stay untouched — all adaptation lives under
`infra/runtime/**`, inside the allowed `infra/**` scope).

### D4 — Secrets on Lambda: pinned loader, identical app-read contract

ECS secret injection does not exist on Lambda. The app-read env
contract stays **byte-identical** to the Fargate stacks; only the
delivery mechanism changes:

- **App-read envs (identical names; never set as plain Lambda env):**
  seller `SELLER_ADDRESS`, `CDP_API_KEY_ID`, `CDP_API_KEY_SECRET`;
  buyer `SELLER_ADDRESS`. These are injected into `os.environ` by the
  loader at entrypoint import (D3), before any app module reads them.
- **Plumbing envs (Lambda-only; NOT app-read; pinned exact names):**
  `SELLER_ADDRESS_SECRET_ARN` ← `sellerAddressSecret.secretArn`
  (both Lambdas); `CDP_CREDENTIALS_SECRET_ARN` ←
  `cdpCredentialsSecret.secretArn` (seller only). ARNs are public
  identifiers, not secret values — plain env is the honest form.
- **Operator contract unchanged:** `challenge2/seller-address` holds
  the address verbatim; `challenge2/cdp-credentials` JSON fields are
  named `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET` (Plan 45 D4). Already
  populated live — no operator action is introduced by this slice.

**Loader semantics (pinned; per-service mapping tables):**

| Service | Target env | Source | Mode |
|---|---|---|---|
| seller | `SELLER_ADDRESS` | `SELLER_ADDRESS_SECRET_ARN` | whole secret (SecretString verbatim) |
| seller | `CDP_API_KEY_ID` + `CDP_API_KEY_SECRET` | `CDP_CREDENTIALS_SECRET_ARN` | JSON fields, atomic pair |
| buyer | `SELLER_ADDRESS` | `SELLER_ADDRESS_SECRET_ARN` | whole secret (SecretString verbatim) |

1. **Skip-if-present:** a target env already non-empty in
   `os.environ` is never overwritten and triggers no fetch (enables
   the offline handler smoke and the Fargate path, where ECS injects
   the same names). The CDP pair is atomic: both present → skip;
   otherwise, if `CDP_CREDENTIALS_SECRET_ARN` is present, fetch once
   and set both (a missing field raises, rule 4); if the ARN env is
   absent, skip the pair entirely (Fargate-with-ECS-secrets and the
   keyless adapter fallback keep today's behavior exactly).
2. **Lazy AWS client:** `boto3` is imported inside the loader
   function only when a fetch is actually needed
   (`boto3.client("secretsmanager")`, region from the Lambda-default
   `AWS_REGION` env — no region argument invented). Offline paths
   never import boto3 through the loader.
3. **Fetch:** `get_secret_value(SecretId=<ARN env value>)["SecretString"]`.
   Whole-secret mode: the string is the value, verbatim (mirrors ECS
   whole-secret injection). JSON-field mode: `json.loads`, then
   `str(parsed[field])` per field.
4. **Fail fast (binding):** any boto error, missing/empty
   `SecretString` (whole mode), non-dict JSON, or missing field
   (JSON mode) raises `RuntimeError` naming the target env and the
   ARN env — **never the secret value**. For `SELLER_ADDRESS`
   specifically: target unset **and** ARN env unset is also a
   `RuntimeError` (a Lambda wiring bug must fail at cold start,
   loudly — never the code's zero-address default; contrast Plan 31
   R7's recorded trap). The CDP pair is exempt from the
   unset-ARN raise per rule 1 (keyless fallback is a landed,
   deliberate mode). On Fargate the raise is unreachable for
   `SELLER_ADDRESS` (ECS always injects it or the task fails to
   start — pre-existing behavior).
5. **Ordering (load-bearing):** the loader call executes **before**
   `from seller_api.main import app` (seller) and **before every**
   `buyer_api.*` import (buyer — `signer.py` module globals and
   `paid.py`'s import of signer both read envs at import, §1).
   `handler = Mangum(app)` comes last, after `app` exists.

**IAM:** each Lambda execution role gets `secretsmanager:GetSecretValue`
on exactly the secrets it fetches — seller via
`props.sellerAddressSecret.grantRead(role)` +
`props.cdpCredentialsSecret.grantRead(role)`; buyer via
`props.sellerAddressSecret.grantRead(kmsStack.buyerPaymentRole)`
(D5 — the grant attaches to the reused role, the same precedent as
Plan 45's ledger grant landing in the KmsStack template).

### D5 — IAM parity and the buyer KMS mechanism

**Seller Lambda role** (CDK-auto-created, loaded with the basic
execution policy by CDK): `grantReadData` on `product-catalog` +
`coupons` via `Table.fromTableName` (identical literals/grants to
`SellerApiStack`), plus the two secret `grantRead`s (D4). No table
resources in the template (`Challenge2Stack` untouched).

**Buyer KMS (verified live call, §1):** the buyer Lambda must be
able to call `kms:Sign` on the deployed key. **Decision: reuse the
deployed `buyer-payment` role as the Lambda execution role, extended
for Lambda trust in place.**

- `KmsStack` gains an **optional** prop `allowLambdaSign?: boolean`
  (default `false`). When `true`, the role's trust gains
  `lambda.amazonaws.com` alongside the existing
  `ecs-tasks.amazonaws.com` (composite principal). When `false`
  (the default, and the only value the default synth ever sees), the
  `KmsStack` template is **byte-identical to today** — proven by the
  existing `app-stacks.test.ts` passing untouched (it constructs
  `KmsStack` without the prop) plus the §3 negative grep.
- `BuyerLambdaStack` passes `role: props.kmsStack.buyerPaymentRole`
  and attaches `service-role/AWSLambdaBasicExecutionRole` via
  `role.addManagedPolicy(...)` (required for a supplied role — probed
  lib docs, §1; without it the function cannot write logs).
- **No `key.grantSign` call anywhere.** The pre-existing key-policy
  statement (`kms:Sign` → buyer-payment role) already authorizes the
  reused role; the key resource and its policy are untouched.
- **Ledger:** inherited, not re-granted. The existing
  `grantReadWriteData(task-ledger)` on `buyer-payment` (Plan 45,
  landed by the always-instantiated `BuyerApiStack`) covers the
  Lambda path through the same role. `BuyerLambdaStack` adds no
  second ledger grant (duplicate-statement churn for zero gain);
  the dependency is recorded in §5/R6 and asserted in D7 against the
  gated KmsStack template.
- **Deployed-stack compat:** the gated deploy updates `KmsStack`
  **in place** — role trust statement added, managed policy added,
  one secrets-read policy added (D4 grant). `roleName='buyer-payment'`
  and the RETAIN key are unchanged; nothing is replaced.

*Rejected:* (a) a new dedicated Lambda role in `BuyerLambdaStack` +
`key.grantSign(newRole)` — the key-policy statement would synthesize
in `KmsStack` referencing the new role's ARN while `BuyerLambdaStack`
imports the key id from `KmsStack`: a **circular cross-stack
dependency** that fails synth (expected probe: CDK circular-
dependency error; the coder need not build it to reject it — the
reference directions are decisive). (a′) new role + IAM-only
`kms:Sign` policy leaning on the key's root-enable statement —
splits sign authorization across two mechanisms (key policy for
Fargate, IAM for Lambda) that drift independently; rejected for the
single-mechanism reuse above. The privilege concentration (one role,
two compute principals, KMS+ledger+secrets) is real and recorded as
risk R6 — it is the pre-existing Plan 45 R8 shape, amplified by one
trust principal, not a new class of surface.

### D6 — API shape: HTTP API both; JWT on buyer only; no CORS this slice

- **Payload format 2.0 pinned** on every integration:
  `new integrations.HttpLambdaIntegration('LambdaIntegration', fn, {
  payloadFormatVersion: integrations.PayloadFormatVersion.TWO_0 })`
  (CDK enum name is a coder probe at `tsc` — expected to resolve in
  lib 2.279.0; a missing enum is a loop-back, never a silent downgrade
  to 1.0).
- **Seller:** `HttpApi` with 4 routes — `GET /offers`,
  `GET /agregador/cupons`, `POST /loja/cupons/aplicaveis`,
  `POST /entregas/cotacoes` — **no authorizer** (public, x402-gated;
  mirrors the Fargate public ALB). Construct IDs `OffersRoute`,
  `AggregatorCouponsRoute`, `StoreCouponsRoute`, `ShippingQuotesRoute`.
- **Buyer:** JWT authorizer constructed **verbatim** as
  `BuyerApiStack` lines 81–88 (issuer intrinsic from pool region +
  pool id, `jwtAudience: [clientId]`,
  `identitySource: ['$request.header.Authorization']`, construct ID
  `JwtAuthorizer`) bound to `POST /chat` + `PUT /settings` (IDs
  `ChatRoute`/`SettingsRoute`, mirroring the Fargate buyer) with
  `HttpLambdaIntegration` — **no VPC link, no ALB** (the SCP point).
- **CORS: none pinned this slice (deferred, recorded).** No
  `corsPreflight` on either API. Rationale: synth-only slice, and no
  CDK-owned browser origin exists to pin (the S3-website workaround
  is operator-deployed with a non-CDK origin; Plan 48 §3.2.3 leaves
  the origin pick `[HUMAN]`-open). Inventing `*` would be fake
  wiring. Consequence recorded honestly: browser-direct calls fail
  preflight until the deploy slice pins the origin (curl/server-side
  callers are unaffected). *Rejected:* wildcard CORS now; pinning
  the workaround bucket's origin (not CDK-owned, would rot silently).

### D7 — Lambda config, tests, and handler smoke

**Function config (pinned per service):**

| Prop | Seller | Buyer | Rationale |
|---|---|---|---|
| `memorySize` | 512 | 1024 | Seller = Fargate parity (512 MiB task); buyer imports Strands/Bedrock stack at cold start and runs agent turns — 1024 (Lambda CPU scales with memory; import latency is the dominant cost). |
| `timeout` | `Duration.seconds(29)` | `Duration.seconds(29)` | HTTP API integration timeout caps at 30 s; 29 s leaves the gateway its response margin. The caveat is recorded, not solved: a buyer turn longer than ~30 s is truncated by the gateway (R2) — no streaming route exists to preserve (grep-verified §1), and function response streaming is therefore **not used**. |
| `architecture` | `Architecture.X86_64` | `Architecture.X86_64` | Host Docker builds are amd64 today (Plan 45); arm64 would need multi-arch builds — deferred (§4). Explicit, never CDK-default-by-accident. |

Explicitly **unset** (minimal synth surface, each recorded): no
`reservedConcurrentExecutions` (account default; nothing at fellow
scale needs a reservation — and none may silently throttle the
benchmark), no `logRetention`/`logGroup` (CDK's auto log group,
never-expire; an explicit retention would add a retention custom
resource + role per stack for ~zero log volume — rejected), no
`deadLetterQueue`/`deadLetterTopic` (sync gateway invokes surface
errors to the caller as 5xx; an async DLQ would never fire).
Environment (complete pinned sets; §D8/D9 assert exact keys):

- Seller Lambda env (6): `AWS_REGION` (Stack-region intrinsic —
  mirrors Fargate; Lambda also injects it, setting it explicitly is
  parity, not invention), `SELLER_CATALOG_BACKEND=dynamo`,
  `DYNAMODB_PRODUCT_CATALOG_TABLE=product-catalog`,
  `DYNAMODB_COUPONS_TABLE=coupons`, `SELLER_ADDRESS_SECRET_ARN`,
  `CDP_CREDENTIALS_SECRET_ARN` (the last two are the D4 plumbing envs).
- Buyer Lambda env (8): `AWS_REGION`, `X402_KMS_KEY_ID` ←
  `kmsStack.key.keyId`, `LEDGER_BACKEND=dynamo`,
  `DYNAMODB_TASK_LEDGER_TABLE=task-ledger`, `SELLER_API_URL` ←
  `SellerLambdaStack.apiUrl`, `COGNITO_USER_POOL_ID`,
  `COGNITO_USER_POOL_CLIENT_ID`, `SELLER_ADDRESS_SECRET_ARN`.

**Infra tests — new file `infra/test/lambda-stacks.test.ts`**
(`node:test` + `Template.fromStack`, own `App` mirroring the gated
`main.ts` wiring: foundations with `allowLambdaSign: true`, the two
Fargate stacks — needed for env parity and the inherited ledger
grant — then the two Lambda stacks; stack modules only, never
`main.ts`). `app-stacks.test.ts` byte-untouched. Assertions:

1. Per Lambda stack: exactly 1 `AWS::Lambda::Function`, 1
   `AWS::ApiGatewayV2::Api`; seller 4 routes / buyer 2 routes with
   exact sorted `RouteKey`s; authorizer seller **0** / buyer **1**;
   every route's `Target` refs an integration with
   `IntegrationType: AWS_PROXY`, payload format 2.0, and
   `IntegrationUri` referencing the Function.
2. **Zero forbidden types** in both Lambda templates (the SCP point,
   asserted by type scan): no `AWS::ElasticLoadBalancingV2::*`, no
   `AWS::ECS::*`, no `AWS::EC2::*`, no `AWS::CloudFront::*`, no
   `AWS::ApiGatewayV2::VpcLink`, no `AWS::DynamoDB::Table`.
3. Function shape: `PackageType: Image`; `Code.ImageUri` is an
   intrinsic object containing `container-assets` + a 64-hex tag
   (Plan 45 asset shape); `ImageConfig.Command` deep-equals
   `['app.handler']`; `MemorySize` 512/1024; `Timeout: 29`;
   `Architectures: ['x86_64']`. *(Coder probe: if lib 2.279.0 emits
   a `Handler` property for `FROM_IMAGE`, record the actual shape in
   the handoff and pin what the lib emits — the CMD assertion is the
   load-bearing one.)*
4. **Env parity vs Fargate** (same App): exact Lambda env key sets
   above; literal values equal the Fargate literals
   (`dynamo`/`product-catalog`/`coupons`/`task-ledger`); intrinsics
   pinned by export ref — buyer `X402_KMS_KEY_ID` imports
   `KmsStack:ExportsOutputRefKey`, both `COGNITO_*` distinguished
   (pool vs client export), `SELLER_API_URL` imports a
   `SellerLambdaStack` export and **not** `SellerApiStack:` (a
   wrong-source mutant must fail); plumbing envs import
   `SecretsManagerStack:ExportsOutputRefSellerAddress` /
   `…RefCdpCredentials`; app-read secret names (`SELLER_ADDRESS`,
   `CDP_API_KEY_ID`, `CDP_API_KEY_SECRET`) **absent** from Lambda env.
5. **Secret-source parity:** the loaders' target sets (pinned lists
   in the test, citing D4) equal the Fargate container `Secrets` key
   sets, and the plumbing ARNs import the same secret exports the
   Fargate `valueFrom`s do.
6. **JWT hardening mirrored:** buyer authorizer assertions copied
   from the hardened `app-stacks.test.ts` buyer block (issuer =
   pool-id `Fn::ImportValue`, not client id, not literal; audience =
   client export; identity source; every route `AuthorizationType:
   JWT` with `AuthorizerId` ref). Integration variant replaces the
   ALB-integration assertions: every route targets the Lambda
   integration (assertion 1).
7. **IAM:** seller policies contain `product-catalog`, `coupons`,
   `dynamodb:GetItem`, `dynamodb:Scan`, and
   `secretsmanager:GetSecretValue` with both secret export refs.
   Buyer: Function `Role` refs the `KmsStack` buyer-payment export;
   gated KmsStack template trust contains **both**
   `ecs-tasks.amazonaws.com` and `lambda.amazonaws.com`; its IAM
   policies contain `task-ledger` + `dynamodb:PutItem`/`GetItem`
   (inherited grant), the seller-address secret export ref with
   `GetSecretValue`, and `AWSLambdaBasicExecutionRole`; key-policy
   `kms:Sign` statements still **exactly 1**, principal =
   buyer-payment role (D6.6 invariant survives the trust change).
8. Outputs `SellerLambdaApiUrl`/`BuyerLambdaApiUrl` present with
   intrinsic (object) values; cross-cutting sweep over both Lambda
   templates + gated KmsStack: no `SecretString`, no `/tasks`, no
   `amazonlinux`, no `vpc-id`/`availability-zones` context keys.

**Entrypoint Python unit tests: NONE (decided, Plan 45 D7 carries).**
Loader/handler failure modes are wiring failures (import order,
missing package, env-name mismatch) that the in-image handler smoke
detects better than an in-process import from the repo tree (where
workspace `PYTHONPATH` masks exactly the packaging bugs this slice
proves absent). The harness is named `handler_smoke.py` — never
`test_*.py` — so root pytest never collects it.

**Handler smoke (in §3, Docker):** new harness file
`infra/runtime/smoke/handler_smoke.py`, invoked *inside the built
images* via a read-only bind mount (`docker run --rm -v
"$PWD/infra/runtime/smoke:/smoke:ro" <tag> python
/smoke/handler_smoke.py seller|buyer`) — mounted, **not** COPYed by
either Dockerfile (the image closure stays byte-identical except the
Mangum pin; the harness must not ship in the production image).
It feeds minimal payload-format-2.0 event dicts (`version: "2.0"`,
`rawPath`, `headers`, `requestContext.http.{method,path}`, `body`,
`isBase64Encoded: false`) to `from app import handler` and asserts,
exiting non-zero on any mismatch:

- seller: `GET /offers` → 200 (body contains `/agregador/cupons`);
  unsigned `GET /agregador/cupons` → **402 with a `PAYMENT-REQUIRED`
  header present** (case-insensitive key check — payload-2.0
  response header casing is Mangum's to emit; presence is the pin).
  Env: `SELLER_ADDRESS=0x1111…` (loader skip path),
  `SELLER_CATALOG_BACKEND=simdata` (smoked paths never read the
  catalog — same recorded override as Plan 45), CDP pair unset, no
  `*_SECRET_ARN` envs (keyless path). No facilitator call occurs
  (402 gate precedes it).
- buyer: `POST /chat` no Bearer → **401**; Bearer `garbage` → **401**
  (not JWT-shaped → PyJWT raises before any JWKS fetch, Plan 45 D7);
  `GET /chat` → 405. Env mirrors the Plan 45 buyer smoke (dummy
  `COGNITO_*`, `LEDGER_BACKEND=dynamo`, dummy AWS creds,
  `SELLER_API_URL=http://seller.invalid` — never called on smoked
  paths; in AWS the gateway JWT authorizer would 401 first, the
  app-level 401 is what Lambda+app composition must prove).
  *(Coder probe: event dicts must satisfy Mangum 0.22.0's 2.0
  parser as-is; adding minimal required fields to the harness is
  plumbing, recorded in the handoff — weakening an asserted status
  code is a loop-back.)*

The Plan 45 uvicorn smokes are **re-run** in §3 (abbreviated to the
load-bearing assertions): the loader + Mangum import must not break
the Fargate boot path in the same images.

### D8 — `main.ts` gating, deploy compat, cost note

**Env flag (pinned):** `LAMBDA_HOSTING`, enabled iff the value is
exactly `'1'` (`'true'`, `'0'`, unset, anything else = OFF). In
`main.ts`:

```ts
const lambdaHosting = process.env.LAMBDA_HOSTING === '1';
const kmsStack = new KmsStack(app, 'KmsStack', { allowLambdaSign: lambdaHosting });
…existing 7 instantiations unchanged (sellerApiStack var kept)…
if (lambdaHosting) {
  const sellerLambdaStack = new SellerLambdaStack(app, 'SellerLambdaStack', {
    sellerAddressSecret: secretsStack.sellerAddressSecret,
    cdpCredentialsSecret: secretsStack.cdpCredentialsSecret,
  });
  new BuyerLambdaStack(app, 'BuyerLambdaStack', {
    cognitoStack, kmsStack,
    sellerAddressSecret: secretsStack.sellerAddressSecret,
    sellerApiUrl: sellerLambdaStack.apiUrl,
  });
}
```

`Challenge2Stack` class + instantiation byte-untouched (QA diffs
this). Default synth: **exactly 7 templates, KmsStack template
byte-identical** (`allowLambdaSign` defaults false; the existing
test/App constructions prove it). Gated synth: **9 templates**.

**Deployed-foundations compat (enumerated exactly; coordinator
deploys post-merge, OUT of this slice):**

| Stack | Gated-deploy effect |
|---|---|
| `Challenge2Stack` | none (no new refs to its outputs; `fromTableName` literals only) |
| `SecretsManagerStack`, `CognitoStack`, `WebStack`, `SellerApiStack`, `BuyerApiStack` | none (templates unchanged; Fargate buyer keeps ALB `SELLER_API_URL`) |
| `KmsStack` | **update-in-place only:** trust +`lambda.amazonaws.com`, `AWSLambdaBasicExecutionRole` added to the role, +1 secrets-read policy on the role (D4/D5). Key + key policy untouched; `roleName` unchanged; RETAIN intact. |
| `SellerLambdaStack`, `BuyerLambdaStack` | all-new resources |

Recorded coordinator command shape (not executed in-slice; needs the
Plan 48 §1.10 credential bridge because CDK 2.1150's SDK v2 cannot
see the SSO `login_session` profile):

```bash
npm ci --prefix apps/web && npm run build --prefix apps/web   # WebStack synth precondition (Plan 45 D5)
eval "$(aws configure export-credentials --profile desafio-2 --format env)"
(cd infra && LAMBDA_HOSTING=1 npx cdk deploy KmsStack SellerLambdaStack BuyerLambdaStack --require-approval never --outputs-file ../cdk-outputs.lambda.json)
```

Targeted stack list, never gated `--all` (a gated `--all` would also
roll the undeployable Fargate/Web stacks). Bootstrap is assumed
present (foundations + container assets already deployed — recorded
observation, coordinator confirms at deploy).

**Cost note (estimate, labeled):** us-east-1 list prices, order of
magnitude. Fargate baseline: 2 × ALB ≈ $0.0225/h × 730 h ≈ **$16/mo
each (~$33/mo both)**, plus Fargate task hours and data processing —
the ALB line alone exceeds the Plan 48 §1.11 fellow budget (~$20).
Lambda variant: HTTP API (1M free requests/mo, then ~$1.00/M) +
Lambda requests ($0.20/M) + duration (512 MB–1 GB × actual seconds);
at fellow/demo scale (≪100k requests/mo, short turns) the variant
lands at **≈ $0–1/mo**. That asymmetry — not preference — is why the
variant exists; the Fargate path remains the unrestricted-account
shape at its known cost.

### D9 — File manifest, scope guards, hardender, loop rule

**Create:**

| Path | Content |
|---|---|
| `infra/src/stacks/seller-lambda.ts` | `SellerLambdaStack` (D1/D6): Function + HttpApi + 4 routes, seller env/IAM (D4/D5/D7), `SellerLambdaApiUrl` |
| `infra/src/stacks/buyer-lambda.ts` | `BuyerLambdaStack` (D1/D5/D6): Function on buyer-payment role + HttpApi + JWT authorizer + 2 routes, buyer env, `BuyerLambdaApiUrl` |
| `infra/test/lambda-stacks.test.ts` | D7 assertions (`node:test` + `Template.fromStack`) |
| `infra/runtime/smoke/handler_smoke.py` | D7 payload-2.0 handler harness (`seller`/`buyer` argv; mounted read-only, never COPYed) |

**Modify:**

| Path | Change |
|---|---|
| `infra/src/main.ts` | D8 gating block + `allowLambdaSign` prop on the KmsStack instantiation. `Challenge2Stack` class/instantiation byte-unchanged (QA-sensitive). |
| `infra/src/stacks/kms.ts` | Optional `allowLambdaSign` prop (default false): composite trust when true. Nothing else. |
| `infra/runtime/seller-api/app.py` | D4 loader (before app import) + `handler = Mangum(app)`; ≤ ~50 lines |
| `infra/runtime/buyer-api/app.py` | D4 loader (before `buyer_api.*` imports) + handler export; composition code verbatim; ≤ ~90 lines |
| `infra/runtime/seller-api/Dockerfile` | + `"mangum==0.22.0"` pip pin line only |
| `infra/runtime/buyer-api/Dockerfile` | + `"mangum==0.22.0"` pip pin line only |

**Explicitly untouched:** `infra/src/stacks/{fargate-api,seller-api,buyer-api,cognito,secrets,web}.ts`,
`infra/test/app-stacks.test.ts`, `infra/test/seed-mapping.test.ts`,
`infra/package.json` (**zero new npm dependencies** — all Lambda/APIGW
modules ship in the pinned `aws-cdk-lib 2.279.0` monolith; coder
verifies at `tsc`), `infra/cdk.json`, `infra/tsconfig.json`,
`infra/local/**`, `infra/src/seed/**`, `apps/**`, `packages/**`,
`features/**`, `benchmarks/**`, `tests/**`, root
`pyproject.toml`/`uv.lock`, `scripts/**`, `.kilo/**`, `AGENTS.md`,
`kilo.json`, `DONT-MODIFY-*`, all other `docs/plans/**`. Generated
locally, ignored/untracked, **not** part of the diff:
`infra/node_modules/`, `infra/package-lock.json`, `infra/dist/`,
`infra/cdk.out/`, `infra/cdk.out-lambda/`, `apps/web/node_modules/`,
`apps/web/dist/`, local Docker image tags.

**Scope guards (binding).** Allowed: the manifest above (all under
`infra/**`) + this plan doc (specifier-owned; the coder does not edit
it). Forbidden: everything in the untouched list. **No AWS calls, no
deploy, no bootstrap** — synth offline + local Docker only. Network
use: one-time `npm install`, the `apps/web` build, Docker pulls/builds
of already-declared dependencies, and the Mangum pin (probed §1).
No secret values anywhere (ARNs and secret *field names* only).

**Hardender verdict: SKIPPED for this slice.** Justification tied to
the D3 split: every changed Python line is composition glue (secret
fetch plumbing, library delegation to Mangum) over logic already
gated in `apps/**`; there is no new pricing/cap/auth/persistence/
signing decision, and the entrypoints sit outside the pinned
lint/mutation scopes by design (D7). Condition: if review finds
logic-classified code beyond the D3 table in the entrypoints, that
is a loop-back and the hardender question reopens with the
specifier before proceeding.

**Loop rule:** max **2 loop-backs per cause** → stop and escalate to
the human with evidence; thresholds (gate counts, smoke codes, exact
pins) are **never renegotiated in-loop**. The coder records the
pre-change gate baseline counts in the handoff before editing.

## 3. Acceptance / verification (binary exit)

Preconditions (hard): Docker daemon running; web built **before** any
infra test/synth (Plan 45 D5 — the unconditional `WebStack`
`BucketDeployment` stages `apps/web/dist`; the gated synth includes
the WebStack, so the precondition applies to both synths, pinned
honestly here rather than scoped around). All commands verbatim from
the repo root; every one must exit 0 except the explicitly-noted
aggregate-gate line. **Sequencing (QCD):** default synth greps run
first; the gated synth writes to a **separate** outdir
(`CDK_OUTDIR=cdk.out-lambda`) so no gated template can poison the
default-synth greps; generated trees are removed before the repo
gates (Plan 45 loop-1 adjudication). QA runs the same set
clean-context (diff + raw gate output + this spec only):

```bash
# 0. Web build FIRST (Plan 45 D5 precondition for BOTH synths):
npm ci --prefix apps/web && npm run build --prefix apps/web
test -f apps/web/dist/index.html        # exit 0

# 1. Infra install (one-time network) + tests (docker builds happen here too):
npm install --prefix infra
npm test --prefix infra                 # seed-mapping + app-stacks (untouched) + lambda-stacks (D7)

# 2. Default synth (flag OFF) + 7 templates + Plan 45 spot greps:
npm run synth --prefix infra
ls infra/cdk.out/*.template.json | wc -l   # expect: 7
grep -c 'AWS::DynamoDB::Table' infra/cdk.out/Challenge2Stack.template.json          # expect: 4
grep -c 'AWS::ECS::TaskDefinition' infra/cdk.out/SellerApiStack.template.json       # expect: 1
grep -c 'CDP_API_KEY_ID' infra/cdk.out/SellerApiStack.template.json                 # expect: >= 1
grep -c 'AWS::ApiGatewayV2::Route' infra/cdk.out/BuyerApiStack.template.json        # expect: 2
grep -c 'CDKBucketDeployment' infra/cdk.out/WebStack.template.json                  # expect: >= 1
grep -c 'AWS::KMS::Key' infra/cdk.out/KmsStack.template.json                        # expect: 1
! grep -q 'lambda.amazonaws.com' infra/cdk.out/KmsStack.template.json               # exit 0 (flag OFF: trust unchanged)
! grep -q 'SecretString' infra/cdk.out/SellerApiStack.template.json infra/cdk.out/BuyerApiStack.template.json infra/cdk.out/KmsStack.template.json  # exit 0
! ls infra/cdk.out/SellerLambdaStack.template.json                                  # exit 0 (no gated stacks by default)

# 3. Pinned-CLI synth, flag still OFF (Plan 45 D6 path):
(cd infra && npx cdk synth --quiet)
test -f infra/cdk.out/SellerApiStack.template.json && test -f infra/cdk.out/BuyerApiStack.template.json && echo "cdk synth ok"

# 4. Gated synth into a SEPARATE outdir + Lambda template greps:
LAMBDA_HOSTING=1 CDK_OUTDIR=cdk.out-lambda npm run synth --prefix infra
ls infra/cdk.out-lambda/*.template.json | wc -l   # expect: 9
# SellerLambda:
grep -c 'AWS::Lambda::Function' infra/cdk.out-lambda/SellerLambdaStack.template.json   # expect: 1
grep -c 'AWS::ApiGatewayV2::Api' infra/cdk.out-lambda/SellerLambdaStack.template.json  # expect: 1
grep -c 'AWS::ApiGatewayV2::Route' infra/cdk.out-lambda/SellerLambdaStack.template.json # expect: 4
! grep -q 'AWS::ApiGatewayV2::Authorizer' infra/cdk.out-lambda/SellerLambdaStack.template.json  # exit 0 (no authorizer)
grep -c 'SELLER_ADDRESS_SECRET_ARN' infra/cdk.out-lambda/SellerLambdaStack.template.json        # expect: >= 1
grep -c 'CDP_CREDENTIALS_SECRET_ARN' infra/cdk.out-lambda/SellerLambdaStack.template.json       # expect: >= 1
grep -q 'app.handler' infra/cdk.out-lambda/SellerLambdaStack.template.json                      # exit 0 (CMD override)
# BuyerLambda:
grep -c 'AWS::Lambda::Function' infra/cdk.out-lambda/BuyerLambdaStack.template.json   # expect: 1
grep -c 'AWS::ApiGatewayV2::Api' infra/cdk.out-lambda/BuyerLambdaStack.template.json   # expect: 1
grep -c 'AWS::ApiGatewayV2::Route' infra/cdk.out-lambda/BuyerLambdaStack.template.json # expect: 2
grep -c 'AWS::ApiGatewayV2::Authorizer' infra/cdk.out-lambda/BuyerLambdaStack.template.json # expect: 1
grep -c 'SELLER_ADDRESS_SECRET_ARN' infra/cdk.out-lambda/BuyerLambdaStack.template.json        # expect: >= 1
grep -c 'SELLER_API_URL' infra/cdk.out-lambda/BuyerLambdaStack.template.json                    # expect: >= 1
grep -q 'app.handler' infra/cdk.out-lambda/BuyerLambdaStack.template.json                      # exit 0
# Gated KmsStack: lambda trust present, key intact:
grep -c 'lambda.amazonaws.com' infra/cdk.out-lambda/KmsStack.template.json          # expect: >= 1
grep -c 'AWS::KMS::Key' infra/cdk.out-lambda/KmsStack.template.json                  # expect: 1
grep -c 'ECC_SECG_P256K1' infra/cdk.out-lambda/KmsStack.template.json                 # expect: >= 1
# The SCP point: zero ELB/ECS/EC2/CloudFront/VpcLink types in the Lambda stacks:
! grep -q 'AWS::ElasticLoadBalancingV2\|AWS::ECS::\|AWS::EC2::\|AWS::CloudFront::\|AWS::ApiGatewayV2::VpcLink' infra/cdk.out-lambda/SellerLambdaStack.template.json infra/cdk.out-lambda/BuyerLambdaStack.template.json  # exit 0
! grep -q 'SecretString' infra/cdk.out-lambda/SellerLambdaStack.template.json infra/cdk.out-lambda/BuyerLambdaStack.template.json  # exit 0

# 5. Image builds + uvicorn regression smokes + in-image handler smokes:
docker build -f infra/runtime/seller-api/Dockerfile -t desafio2-seller:lambda-hosting .
docker build -f infra/runtime/buyer-api/Dockerfile -t desafio2-buyer:lambda-hosting .

# 5a. Fargate path unbroken (Plan 45 assertions, loader+Mangum must not break uvicorn boot):
docker run -d --name seller-lh-smoke -p 18080:8080 \
  -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e SELLER_CATALOG_BACKEND=simdata \
  desafio2-seller:lambda-hosting
for i in $(seq 1 30); do curl -sf http://localhost:18080/offers >/dev/null && break; sleep 1; done
[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18080/offers)" = "200" ]
[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18080/agregador/cupons)" = "402" ]
[ "$(docker exec seller-lh-smoke id -u)" = "10001" ]
docker stop seller-lh-smoke

docker run -d --name buyer-lh-smoke -p 18081:8080 \
  -e AWS_REGION=us-east-1 \
  -e COGNITO_USER_POOL_ID=us-east-1_localdummy \
  -e COGNITO_USER_POOL_CLIENT_ID=localdummy \
  -e LEDGER_BACKEND=dynamo \
  -e DYNAMODB_TASK_LEDGER_TABLE=task-ledger \
  -e SELLER_API_URL=http://seller-lh-smoke:8080 \
  -e X402_KMS_KEY_ID= -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e AWS_ACCESS_KEY_ID=local -e AWS_SECRET_ACCESS_KEY=local \
  desafio2-buyer:lambda-hosting
for i in $(seq 1 30); do [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18081/chat)" != "000" ] && break; sleep 1; done
[ "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://localhost:18081/chat -H 'Content-Type: application/json' -d '{"message":"hello"}')" = "401" ]
[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18081/chat)" = "405" ]
[ "$(docker exec buyer-lh-smoke id -u)" = "10001" ]
docker stop buyer-lh-smoke

# 5b. Lambda handler smokes INSIDE the built images (harness bind-mounted, never baked in):
docker run --rm -v "$PWD/infra/runtime/smoke:/smoke:ro" \
  -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e SELLER_CATALOG_BACKEND=simdata -e AWS_REGION=us-east-1 \
  desafio2-seller:lambda-hosting python /smoke/handler_smoke.py seller   # expect exit 0: 200 offers, 402+PAYMENT-REQUIRED
docker run --rm -v "$PWD/infra/runtime/smoke:/smoke:ro" \
  -e AWS_REGION=us-east-1 \
  -e COGNITO_USER_POOL_ID=us-east-1_localdummy \
  -e COGNITO_USER_POOL_CLIENT_ID=localdummy \
  -e LEDGER_BACKEND=dynamo -e DYNAMODB_TASK_LEDGER_TABLE=task-ledger \
  -e SELLER_API_URL=http://seller.invalid \
  -e X402_KMS_KEY_ID= -e SELLER_ADDRESS=0x1111111111111111111111111111111111111111 \
  -e AWS_ACCESS_KEY_ID=local -e AWS_SECRET_ACCESS_KEY=local \
  desafio2-buyer:lambda-hosting python /smoke/handler_smoke.py buyer    # expect exit 0: 401 / 401 / 405

# 6. Repo gates: FIRST remove regenerated trees (§3 steps created them;
#    Plan 45 loop-1: staged assets must not be pytest-collected):
rm -rf apps/web/node_modules infra/cdk.out infra/cdk.out-lambda
./scripts/gates/test.sh        # expect: PASS (untouched-green; infra-only diff)
./scripts/gates/check.sh       # no new failures vs coder-recorded pre-change baseline
                               # (Plan 45 baseline: lint FAIL 7 + complexity FAIL 3 pre-existing)

# 7. Scope audit:
git status --porcelain
git diff --stat                # QA: D9 manifest paths only; Challenge2Stack class untouched;
                               # no apps/**, packages/**, features/**, infra/local/** committed
```

Any deviation from a pinned expectation (exit code, count, smoke
code, gate failure set) = loop back to the coder (max 2 per cause,
D9).

## 4. Out of scope and remaining deferrals (explicit)

1. **Deploy (coordinator, post-merge):** `cdk deploy` of the gated
   stacks (command shape recorded in D8), bootstrap confirmation,
   live proof (valid-token buyer turn, paid x402 round-trip through
   the Lambda seller, KMS sign against the deployed key). This slice
   is synth + local-smoke only. **Before the buyer Lambda serves real
   traffic, the sellers/buyer secrets must already be populated
   (they are, live — coordinator-verified) and the gated `KmsStack`
   update must land before/with `BuyerLambdaStack`** (D8 order).
2. **Web hosting:** `WebStack`/CloudFront unchanged (unrestricted-
   account path). The manual S3-website workaround is operator-owned
   and untouched; no CDK resource is added for it here.
3. **CORS / custom domain / ACM** for either HTTP API (D6): the
   origin pick belongs to the deploy slice that owns the browser
   origin (Plan 48 §3.2.3).
4. **Gateway-timeout engineering:** no streaming, no async job shape
   for long buyer turns (R2). If live turns exceed ~30 s, that is a
   buyer-architecture decision (own spec), not an infra knob.
5. **Arm64 / SnapStart / provisioned concurrency / response
   streaming** (D7): each is a deliberate non-goal with its reason
   recorded; none is smuggled in via CDK defaults.
6. **DynamoDB-backed settings/session/replay stores:** in-memory
   stores persist as-is (R3) — same deferred status as Plan 45 §4.3,
   now with Lambda execution-environment semantics (R3).
7. **KMS signer logic / payer derivation:** `signer.py` untouched;
   the real `kms:Sign` call exists (§1) and is now authorized on the
   Lambda path via role reuse (D5). EIP-712 format work stays with
   the production-signer slice (Plan 41 §3.4).
8. **`challenge2/facilitator-api-key` consumer:** none exists
   (Plan 45 D4 carries); not wired to either Lambda (granting read
   access to an unconsumed secret is pure IAM surface).
9. **Lockfiles:** `infra/package-lock.json` stays gitignored
   (Plan 25 §5.6 carried); no Python lock change by design (D2).
10. **Fargate stack changes:** zero. The unrestricted-account path
    (Plan 31 + Plan 45) is byte-intact except the images' added
    Mangum pin, which the uvicorn path ignores at runtime (D3).

## 5. Risks

- **R1 — Cold-start secret fetch:** every new execution environment
  pays one (seller: up to two) Secrets Manager calls at init; a fetch
  failure is an init error — fail-visible in CloudWatch and to the
  caller, never a silent zero-address run (D4 rule 4). Warm reuse
  amortizes it; Lambda may-provision semantics mean the cost recurs
  on env replacement. Accepted and recorded; no caching layer is
  invented in glue.
- **R2 — 30 s gateway cap vs buyer turn:** HTTP API integration
  timeouts cap at 30 s; function timeout pinned at 29 s (D7). A
  Strands/Bedrock turn exceeding the cap is truncated by the gateway
  while the function may still finish (billed, unobserved). No
  streaming route exists today (grep-verified) so nothing is lost
  relative to the Fargate shape — but the Fargate/ALB path had no
  such cap, so this is a real behavioral delta of the variant,
  assigned to the live-proof deploy step (§4.1) to measure.
- **R3 — In-memory stores on Lambda:** buyer settings/sessions and
  the seller `InMemoryReplayStore` live per execution environment.
  Freeze/thaw and multi-environment concurrency weaken both vs the
  Fargate `desiredCount: 1` single-task coherence: settings/sessions
  may vanish or split across environments; replay detection only
  holds within one environment (the facilitator verify still gates
  every paid call — replay is defense-in-depth, recorded honestly).
  Same deferred Dynamo-store status as Plan 45 R5; no store is
  invented in this slice.
- **R4 — Docker-at-synth (carried):** `npm test` and both synths
  build the two images (Plan 45 D1). The gated synth reuses the
  **same** Dockerfiles (CMD override only), so the asset is identical
  and layer caching makes the extra synth cheap. No daemon ⇒ no
  green gate, no partial claim.
- **R5 — Env-flag divergence:** gated and default synths differ by
  design (9 vs 7 templates; KmsStack trust). The failure mode is
  operational (deploying without the flag silently omits the Lambda
  stacks — visible as 7 templates), mitigated by D7's in-process
  gated construction (tests never depend on the ambient env) and
  §3's separate-outdir sequencing.
- **R6 — buyer-payment role concentration (amplified):** one role now
  serves ECS task + Lambda execution, holding KMS sign (key policy),
  ledger RW, seller-address read, and basic-exec managed policy
  (Plan 45 R8, extended). The ledger grant's presence in `KmsStack`
  depends on the always-instantiated `BuyerApiStack` (D5) — if the
  Fargate stacks are ever gate-removed, the Lambda role must gain
  its own explicit ledger grant in that slice. Recorded so the
  dependency is not mistaken for self-containment it does not claim.
- **R7 — Mangum outside the Python lock:** direct pin in Dockerfiles
  only (D2); `typing-extensions` floats transitively (Plan 45 R3
  class). Mitigated by recording the resolved version in the
  handoff; a pip-tools lockfile remains future work.
- **R8 — Loader ordering fragility:** correctness depends on
  `app.py` fetch-before-import (D4 rule 5) because landed app code
  reads envs at import (`signer.py:50-51`, seller `main.py:969`
  construction). The in-image handler smoke proves the ordering
  end-to-end for the shipped images; a future `apps/**` change that
  captures envs earlier (or a loader moved below the imports) breaks
  it loudly in §3 — which is the point of pinning the smoke in-image.
- **R9 — No CORS:** browser-direct calls to either HTTP API fail
  preflight until the deploy slice pins an origin (D6). Curl and
  server-side callers (the buyer→seller path) are unaffected; the
  hosted SPA cannot call the buyer Lambda from a browser until §4.3
  lands. Recorded, not hidden behind a wildcard.

## 6. Handoff (principal collects; coder starts from §3)

```
goal: slice/lambda-hosting (Plan 52, D1-D9 as gated 2026-12-13)
acceptance: none newly bound (no ACC maps, header statement); §3 binary set is the verdict
diff: <stat + paths; D9 manifest only; Challenge2Stack class untouched;
       apps/packages/features/infra-local diffs empty; no cdk.out/dist/node_modules committed>
probes: <Mangum payload-2.0 handler smoke in-image; DockerImageCode cmd template shape;
         PayloadFormatVersion enum resolved; resolved typing-extensions version;
         gated KmsStack template diff vs default (trust/policy only)>
gates: <verbatim §3 output incl. 7-vs-9 synth greps + uvicorn & handler smoke codes;
        baseline counts recorded before editing; test.sh PASS; no new check.sh failures>
loops: <n>/<cause>    pending: <text>
hardender: skipped per D9 (glue-only entrypoints) — or <reopened cause>
risks: R1 cold-start fetch · R2 30s gateway cap vs buyer turn · R3 in-memory stores on Lambda · R6 role concentration
delivery: branch push + PR to main on QA pass; never push main, never merge; NO deploy from this session
```

## 7. Open questions for the human gate (recorded; scope pre-approved per header)

Recommendation first on each; the coordinator brief's approval is
recorded as the freeze act for D1–D9 as written (ADR 0005 item 3).
These are preserved in Plan-31 shape so the decision record survives
even though no answer is blocking.

- **Q1 — Adopt D1 + D8 as recommended?** Two stacks
  (`SellerLambdaStack`/`BuyerLambdaStack`), buyer wired to the Lambda
  seller, `LAMBDA_HOSTING=1` gating with the default synth provably
  unchanged (7 templates, KmsStack byte-identical). *Recommend:
  approve as written (pre-approved).* Alternative: one combined
  stack — rejected in D1 (coupled blast radius, broken symmetry).
- **Q2 — Adapter: Mangum confirmed over aws-lambda-web-adapter?**
  *Recommend: yes* — pip-pin form, in-process handler enabling the
  D4 loader ordering and the offline in-image smoke, vs a
  region×arch×runtime layer-ARN matrix plus a uvicorn subprocess
  (D2 table). Alternative: web-adapter layer — rejected; would also
  force a wrapper-entrypoint secrets fetch the spec does not want.
- **Q3 — KMS mechanism: reuse `buyer-payment` (trust extension) over
  a new dedicated Lambda role?** *Recommend: yes* — the new-role +
  `grantSign` form is a circular cross-stack dependency (D5), and
  role reuse keeps one sign-authorization mechanism with an
  update-in-place deployed change. Alternative: dedicated role +
  IAM-only sign policy via the root-enable statement — rejected as
  a dual mechanism (D5).
- **Q4 — CORS deferred to the deploy slice (no `corsPreflight` now)?**
  *Recommend: yes* — no CDK-owned browser origin exists to pin, and
  a wildcard would be fake wiring (D6/R9). Alternative: pin `*` now —
  rejected; the origin pick is Plan 48 §3.2.3's `[HUMAN]` decision,
  owned by the slice that deploys the web origin.

## 8. Follow-up fix (2026-12-13) — reserved `AWS_REGION` env rejected by Lambda

> **Status: fix slice `slice/lambda-region-fix`; specifier CONFIRM
> under coordinator deploy authorization (same pre-approved pattern
> as the header); no `.feature` delta, no new ACC id. No deploy from
> the fix session — the coordinator redeploys on top of the rolled-
> back stacks post-merge. This section supersedes the D7 Lambda env
> sets below for the `AWS_REGION` line only; all other D7 pins stand.**

**Live failure.** The coordinator's post-merge deploy (2026-12-13)
failed at `SellerLambdaStack` `CREATE_FAILED`: Lambda's
CreateFunction rejected the function environment with the reserved
key `AWS_REGION`. `BuyerLambdaStack` carries the identical shape and
would fail identically. The stack auto-rolled-back
(`ROLLBACK_COMPLETE`); foundations are untouched and there must be
**no destroy anywhere** — the redeploy stacks on top.

**Root cause.** The Plan 52 loop-1 code in both stacks rendered
`AWS_REGION` into the template via
`(lambdaFunction.node.defaultChild as CfnFunction)
.addPropertyOverride('Environment.Variables.AWS_REGION',
Stack.of(this).region)`, deliberately bypassing aws-cdk-lib
2.279.0's reserved-key throw in `addEnvironment` so the synthesized
template matched D7's pinned env sets ("template-identical"). The
override worked exactly as written — principal's pre-fix gated
synth (9 templates) proved both deployed templates carried
`"AWS_REGION": {"Ref": "AWS::Region"}` inside
`AWS::Lambda::Function` `Environment.Variables` — and Jest *pinned*
that presence (exact 6-key seller / 8-key buyer sets plus
`AWS::Region` intrinsic assertions), so the synth assertions did
not miss the key; they encoded the wrong D7 assumption that
explicit `AWS_REGION` "parity" with Fargate is harmless. CDK's guard
exists precisely because Lambda rejects reserved keys server-side:
synth/template parity was proven, service validity was not.

**Fix (scope-locked to the two stacks + their test).** The Cfn
override block and its comment are deleted from both
`infra/src/stacks/{seller,buyer}-lambda.ts` (not repaired — there is
no valid form of setting a reserved key); the Lambda runtime
injects `AWS_REGION` itself, so app/entrypoint reads
(`os.environ["AWS_REGION"]`, boto3 default resolution) are
behavior-neutral. Lambda env sets are now seller 5 keys and buyer
7 keys (the D7 sets minus `AWS_REGION`); the Fargate stacks keep
`AWS_REGION` (unreserved on ECS) and are untouched.
`infra/test/lambda-stacks.test.ts` drops the two `AWS::Region`
intrinsic assertions and adds, per stack, an assertion over the
**synthesized template JSON** that no `AWS::Lambda::Function`
`Environment.Variables` key belongs to the pinned 22-key reserved
set (AWS docs "Defined runtime environment variables" reserved list
plus legacy `AWS_SECURITY_TOKEN`; documented-unreserved `PATH` /
`LD_LIBRARY_PATH` / `PYTHONPATH` / `AWS_XRAY_*` excluded).

**Gate evidence (principal re-run, 2026-12-13).** Infra tests
`npm test --prefix infra`: `tests 66 / pass 66 / fail 0` (64
baseline + 2 reserved-key tests), exit 0. Gated synth
`LAMBDA_HOSTING=1 CDK_OUTDIR=cdk.out-lambda npm run synth --prefix
infra`: exit 0, 9 templates; post-fix template extraction shows
`AWS_REGION in env: False` for both functions (seller keys:
`CDP_CREDENTIALS_SECRET_ARN`, `DYNAMODB_COUPONS_TABLE`,
`DYNAMODB_PRODUCT_CATALOG_TABLE`, `SELLER_ADDRESS_SECRET_ARN`,
`SELLER_CATALOG_BACKEND`; buyer keys:
`COGNITO_USER_POOL_CLIENT_ID`, `COGNITO_USER_POOL_ID`,
`DYNAMODB_TASK_LEDGER_TABLE`, `LEDGER_BACKEND`,
`SELLER_ADDRESS_SECRET_ARN`, `SELLER_API_URL`, `X402_KMS_KEY_ID`)
and `grep -c '"AWS_REGION"'` = 0 on both Lambda templates. Python
gates after removing generated trees and `apps/web/node_modules`
(Plan 45 loop-1 / §3 step-6 sequencing — with the web
`node_modules` present the duplication gate reads the build
artifacts and fails spuriously): `./scripts/gates/check.sh` exit 0
(`PASS test / lint / complexity / deps / duplication / mutation`).
Independent QA verdict (author ≠ reviewer) is recorded on the fix
PR; merge/deploy remain coordinator-owned, never from this session.

## 9. Follow-up fix (2026-12-13) — Lambda images cannot start: no RIC in base, uvicorn CMD

> **Status: fix slice `slice/lambda-image-fix`; specifier CONFIRM
> under coordinator deploy authorization (same pre-approved pattern
> as the header and §8); no `.feature` delta, no new ACC id. No deploy
> from the fix session — the coordinator redeploys the two Lambda
> stacks on top post-merge (no destroy). This section supersedes D3's
> "one image per service serves both runtimes" for the Lambda side;
> all other D-pins stand.**

**Live failure.** After the §8 redeploy both stacks reached
`CREATE_COMPLETE`, but every invoke failed: the seller Lambda logs
show `Runtime.InvalidEntrypoint`. The buyer image carries the
identical fault.

**Root cause (double — both halves required).** (1) The Plan 45 base
`python:3.13-slim` ships no Lambda Runtime Interface Client and no
Lambda entrypoint; the container contract Lambda requires is the
RIC entrypoint (`/lambda-entrypoint.sh` in `public.ecr.aws/lambda/*`,
which consumes exactly one CMD argument — the handler string — then
execs `awslambdaric`, or `aws-lambda-rie` locally). (2) The image CMD
was the five-argument uvicorn server line; a Lambda image CMD must be
the handler (`app.handler`). CDK's `ImageConfig.Command`
`['app.handler']` override (D3) was already deployed and still could
not save the function: an override cannot conjure a RIC into a
non-Lambda base. **Why Plan 52 missed it:** the §3 step-5b smoke ran
Mangum in-process (`python /smoke/handler_smoke.py`) inside the
Fargate image — it proved ASGI translation while bypassing the
container runtime contract entirely. The fix is therefore verified at
that contract level (RIE) below, not in-process.

**Fix (scope-locked; Fargate-safe).**

- New separate Dockerfiles `infra/runtime/seller-lambda/Dockerfile`
  and `infra/runtime/buyer-lambda/Dockerfile`. The Fargate Dockerfiles
  and entrypoints are byte-untouched (proof below).
- Base: `public.ecr.aws/lambda/python:3.13@sha256:d36f671f53febfe40de813fd07a541df16961b3893b2f44cf09f4e623e188539`
  — the index digest pulled 2026-12-13 (amd64 manifest
  `sha256:0ceb269f8c135ed85cb1108994f42d4ab3837c6352447d558055a060b129ceec`;
  stacks are `X86_64`).
- Same source trees as the Fargate images, rooted at `/var/task` (the
  Lambda task root) with the same `PYTHONPATH` shape; the entrypoint
  `app.py` is copied from the Fargate runtime dirs, so there is
  exactly one entrypoint source per service and both keep the D4
  loader + `handler = Mangum(app)` unchanged.
- Same exact pip pins as the Fargate Dockerfiles, including
  `mangum==0.22.0`, **except `uvicorn` dropped**: Lambda invokes the
  handler in-process via the RIC — no HTTP server process exists for
  uvicorn to be — and zero app code imports it (grep-verified: the
  sole hit is a pyproject dependency declaration). The RIE runs below
  import and serve both apps with no uvicorn installed.
- `CMD ["app.handler"]` in both images; the CDK `cmd` override is
  retained at the same value (deploy-time pin, D7.3 assertion
  unchanged). `EXPOSE` dropped (no listener exists on Lambda).
- Non-root posture retained as **numeric** `USER 10001:10001` +
  `chown -R 10001:10001 /var/task`. Justification for differing from
  the Fargate named-user form: the Lambda base ships no shadow-utils
  (loop 1: first build failed `groupadd: command not found`, exit
  127) — installing a distro package just for a username is churn,
  and neither the RIC nor Python resolves the name (`HOME=/var/task`
  is set explicitly). `/tmp` is mode 1777 in the base, so the
  unprivileged RIC starts cleanly — proven below (`id -u` = 10001
  in-container, both smokes).
- Stacks: `AssetImageCode` file paths repointed at the new dirs and
  header comments corrected; env/IAM/routes unchanged from §8.
  `infra/test/lambda-stacks.test.ts` carries no asset-path assertions
  (the template exposes only the `ImageUri` intrinsic + CMD), so it
  stays byte-untouched.

**Gate evidence (2026-12-13).** Image builds: both OK
(`desafio2-seller-lambda:image-fix`,
`desafio2-buyer-lambda:image-fix`). RIE smokes — `docker run` +
`POST /2015-03-31/functions/function/invocations` with payload-2.0
events; dummy envs only (`SELLER_ADDRESS` preset → loader skip path;
no `*_SECRET_ARN` envs; no AWS calls on any smoked path):

- seller `GET /offers` → `200`, routes body:
  `{"statusCode": 200, "body":
  "{\"routes\":[{\"route\":\"/agregador/cupons\",\"price_usdc\":0.01,...` (seller address = the preset dummy).
- seller `GET /agregador/cupons` unsigned → `402` with a
  `payment-required` response header present (payload-2.0 casing is
  Mangum's; presence is the pin — same pin as §3 step 5b) and the
  x402 `accepts` body.
- buyer `POST /chat` without an Authorization header → app-level
  `401`, exact shape:
  `{"statusCode": 401, "body": "{\"detail\":\"Missing bearer token\"}",
  "headers": {"www-authenticate": "Bearer", ...}}` (in AWS the
  gateway JWT authorizer 401s first; this is the app-composition
  proof). Buyer `GET /chat` → `405` (parity bonus).
- Both containers: `INIT RTDONE(status: success)`;
  `docker exec … id -u` = `10001`.

Jest `npm test --prefix infra` (web built first per Plan 45 D5):
`tests 66 / pass 66 / fail 0`, exit 0. Python gates after removing
generated trees (`apps/web/node_modules`, `infra/cdk.out*`,
`infra/dist`, `infra/node_modules`): `./scripts/gates/check.sh`
exit 0 (`PASS test / lint / complexity / deps / duplication /
mutation`). Fargate proof: `git diff -- infra/runtime/seller-api
infra/runtime/buyer-api` is empty, and `git status` shows only the
two Lambda stacks modified + the two new `*-lambda` dirs + this
section. Loop ledger: 1 (cause: `groupadd` absent in Lambda base →
numeric USER, above). Independent QA verdict (author ≠ reviewer,
diff + RIE evidence only) is recorded on the fix PR; merge/deploy
remain coordinator-owned, never from this session. The coordinator
redeploys `SellerLambdaStack`/`BuyerLambdaStack` on top — the new
image assets replace the broken ones, no destroy anywhere.

## 10. Follow-up fix (2026-12-13) — buyer-payment role lacks Bedrock invoke permission

> **Status: fix slice `slice/buyer-bedrock-iam`; coordinator deploy
> authorization (same pre-approved pattern as §8/§9); no `.feature`
> delta, no new ACC id. No deploy from the fix session — the
> coordinator redeploys `KmsStack` on top post-merge (no destroy).**

**Live failure.** After the PR #56 model-ID fix, the deployed buyer
Lambda authenticated `POST /chat` failed with `AccessDeniedException`
on `bedrock:InvokeModelWithResponseStream` for
`foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`: the
buyer-payment role (`KmsStack`) never held a Bedrock permission. The
model ID itself is valid.

**Root cause.** Strands `BedrockModel` (the provider behind
`Agent(model="anthropic.claude-haiku-4-5-20251001-v1:0")`,
`apps/buyer-api/src/buyer_api/agent.py`) streams via the Converse
Stream API, which Bedrock authorizes as
`bedrock:InvokeModelWithResponseStream` on the foundation-model ARN.
Buyer prod code has no non-streaming path (no `structured_output` /
`converse` / `invoke_model` call in `apps/buyer-api/src`), so
`bedrock:InvokeModel` is deliberately NOT granted; a future
`structured_output` adoption would need it.

**Fix (scope-locked).** `infra/src/stacks/kms.ts` adds exactly one
statement to `buyerPaymentRole`: action
`bedrock:InvokeModelWithResponseStream` (alone; no `bedrock:*`, no
`*` resource) on
`arn:<partition>:bedrock:<region>::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
(empty account segment, partition/region pseudo-parameter refs via
`formatArn`). Because `Agent(model=<foundation-model-id>)` passes the
model ID directly, the foundation-model ARN suffices — no
inference-profile ARN. The grant lives on the role-defining stack, so
both consumers of the same role object are covered: the Fargate task
role (`BuyerApiStack`) and the Lambda execution role
(`BuyerLambdaStack`). `infra/test/lambda-stacks.test.ts` pins it:
exactly one bedrock-carrying statement, action deep-equal to the
single streaming action, exactly one resource containing the exact
`::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0` string,
no `*`, and whole-template absence of `bedrock:*` and
`"bedrock:InvokeModel"`.

**Gate evidence (2026-12-13).** Infra tests `npm test --prefix infra`
(web dist placeholder restored in-worktree for the asset synth):
`tests 74 / pass 74 / fail 0`, exit 0 (73 baseline + 1 new). Synthesized
statement: `{"Action":"bedrock:InvokeModelWithResponseStream","Effect":"Allow","Resource":{"Fn::Join":["",["arn:",{"Ref":"AWS::Partition"},":bedrock:",{"Ref":"AWS::Region"},"::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0"]]}}`.
Python gates after removing generated trees (`infra/node_modules`,
`infra/dist`, `apps/web/dist`): `./scripts/gates/check.sh` exit 0
(`PASS test / lint / complexity / deps / duplication / mutation`).
Template diff is additive-only (code+test: 2 files, +85 lines, zero
deletions; +62 lines for this section).
Loop ledger: 1 (cause: worktree lacks the gitignored `apps/web/dist`
build output the synth asset requires → minimal placeholder,
untracked). Independent QA verdict (author ≠ reviewer, diff + synth
evidence only): **PASS** A1–A5 — exact statement, additive-only,
both-consumers coverage verified in `buyer-api.ts`/`buyer-lambda.ts`,
enumerated mutants killed. Non-blocking residual: the test does not
explicitly assert the `AWS::Partition`/`AWS::Region` Refs (a
hardcoded-region literal mutant would survive; current source has no
region literal and synth confirms the refs). Merge/deploy remain
coordinator-owned, never from this session; the coordinator redeploys
`KmsStack` on top post-merge — no destroy anywhere.

## 11. Follow-up fix (2026-12-13) — buyer HTTP API preflight lacks CORS origins

> **Status: fix slice `slice/buyer-cors`; coordinator discretion under the
> standing deploy authorization (human reported the CORS bug live in the
> browser, 2026-12-13); no `.feature` delta, no new ACC id. No deploy from
> the fix session — the coordinator redeploys `BuyerLambdaStack` +
> `BuyerApiStack` on top post-merge (no destroy).**

**Live failure.** Browser `fetch` from the web origin to the deployed
buyer API (`POST /chat`) was blocked at preflight: the HTTP API had no
`corsPreflight` configured, so the `OPTIONS` response carried no
`Access-Control-Allow-Origin`.

**Audit (scope basis).** Both buyer HttpApis expose only
`POST /chat`, `PUT /settings`, `POST /admin/invites` — no browser `GET`
route exists (`GET /chat` is the ALB target-group health check, not an
HttpApi/browser route). The web app has a single fetch site
(`apps/web/src/apiClient.ts`, buyer base URL only, headers
`Authorization` + `Content-Type`, no response-header reads); the browser
never calls the seller directly, so the seller stacks get no CORS.

**Fix (scope-locked).** `infra/src/stacks/buyer-lambda.ts` and
`infra/src/stacks/buyer-api.ts` (verbatim parity, as with the JWT
authorizer) each pass `corsPreflight` to their `HttpApi`:
`allowOrigins` exactly
`[http://desafio2-web-826373215570.s3-website-us-east-1.amazonaws.com,
https://desafio2-web-826373215570.s3.amazonaws.com]` (no wildcard),
`allowMethods [POST, PUT, OPTIONS]`, `allowHeaders [Authorization,
Content-Type]`, `exposeHeaders []` (web code reads no response headers,
so nothing is exposed), `maxAge Duration.seconds(300)`.
`infra/test/lambda-stacks.test.ts` pins the synthesized
`CorsConfiguration` by whole-object deep-equal plus a no-`"*"` check on
both buyer templates, and asserts the seller Lambda Api carries no
`CorsConfiguration` property and the seller Fargate stack has zero
`ApiGatewayV2::Api` resources. Synthesized (both buyer APIs,
byte-identical):
`{"AllowHeaders":["Authorization","Content-Type"],"AllowMethods":["POST","PUT","OPTIONS"],"AllowOrigins":["http://desafio2-web-826373215570.s3-website-us-east-1.amazonaws.com","https://desafio2-web-826373215570.s3.amazonaws.com"],"ExposeHeaders":[],"MaxAge":300}`.

**Gate evidence (2026-12-13).** Infra `npm test --prefix infra` (web-dist
placeholder restored in-worktree for the asset synth): `tests 78 /
pass 78 / fail 0`, exit 0 (74 baseline + 4 new). `./scripts/gates/check.sh`
after removing generated trees (`infra/node_modules`, `infra/dist`,
`infra/package-lock.json`, `apps/web/dist`): exit 0 (`PASS test / lint /
complexity / deps / duplication / mutation`). Gauntlet: cleaner PASS (no
edits; verbatim duplication is the established parity pattern, drift
pinned by both tests against one expected const), architect PASS (no new
import edges; literal origins correctly avoid a buyer→web coupling),
hardender PASS (16 enumerated mutants — wildcard/dropped/extra origin,
method/header swaps, MaxAge change/removal, exposed header, one-stack
removal, seller CORS, credentials — all killed empirically, no test
edits needed), QA PASS C1–C4 (author ≠ reviewer, diff + synth evidence
only). Loop ledger: 1 (cause: first QA pass could not reproduce C4 in
the fresh worktree — missing gitignored `apps/web/dist` placeholder →
principal reran 78/78 + gates PASS, QA re-check C4 PASS; owner
principal/environment, not the coder). Residuals (non-blocking): the
pinned origins are literal legacy S3-website endpoints — if the web tier
moves to the CloudFront domain or a custom domain, preflight breaks
until both stacks are updated (future derivation slice); `ExposeHeaders:
[]` synthesizes as an empty list and is accepted. Merge/deploy remain
coordinator-owned, never from this session; the coordinator redeploys
`BuyerLambdaStack` + `BuyerApiStack` on top post-merge — no destroy
anywhere.

## 12. Follow-up fix (2026-12-13) — apps/web clean-checkout build fails on test-file `node:` imports

> **Status: fix slice `slice/web-tsconfig-build`; human gate approval for this exact scope recorded via coordinator brief 2026-12-13 (Plan 52 header precedent, §8–§11 pattern — not re-asked); this §12 text is the specifier's frozen working spec, appended by the principal before the coder starts, with the outcome paragraph appended after QA. No `.feature` delta, no new ACC id. No deploy from this session. Delivery: commit + push branch + PR on QA pass; never push `main`, never merge.**
>
> **Frozen-acceptance statement.** No ACC-001…066 scenario maps to build configuration (Plan 31/45/52 precedent: packaging/build shape has no Gherkin). The existing web unit tests (vitest) exercise already-landed UI behavior through their existing bindings only — this slice binds nothing new, changes zero behavior, and **proposes no `features/**` delta** (draft or otherwise; the human freeze gate on `features/**` is therefore not triggered). QA's verdict is on the binary command set in §12.4 below, clean-context.

**Live failure (premise, hosted CI run 49178894106 on PR #66).** Clean-checkout `npm run build` in `apps/web` fails `TS2307 Cannot find module 'node:fs'/'node:url'` in `src/favicon.test.ts`. Local builds passed only via hoisted transitive types (root-workspace `node_modules` from `infra`'s `@types/node`).

**Root cause (verified read-only in this worktree, 2026-12-13).**

| Fact | Evidence |
|---|---|
| Single config, tests pulled into build typecheck | `apps/web/tsconfig.json`: `"types": []`, `"include": ["src"]`, no `exclude` — `tsc --noEmit` (first half of `build`) typechecks `src/favicon.test.ts` and cannot resolve `node:fs`/`node:url` (imports at `favicon.test.ts:4-5`; the only `node:` imports in `apps/web/src`). |
| Scripts | `apps/web/package.json:7-10`: `"build": "tsc --noEmit && vite build"`, `"test": "vitest run"` (transpiles without typechecking), `"typecheck": "tsc --noEmit"` (today covers tests — and is equally broken clean). |
| No `@types/node` available clean | `apps/web/package-lock.json` contains **no** `node_modules/@types/node` entry (only peer-range mentions) — a standalone install has zero Node types anywhere. `@types/node` absent from `apps/web` devDeps. |
| Repo-vetted exact pin exists | `infra/package.json:16`: `"@types/node": "20.19.43"` exact, paired with `"typescript": "5.9.3"` exact — the identical TS pin `apps/web` already carries (`package.json:27`). Mainstream DefinitelyTyped `@types/node`. Root `engines.node >=20` aligns. |
| Lock convention | `apps/web/package-lock.json` **is tracked** (`apps/web/.gitignore` negates the root ignore; PR #61 `ed550f5` updated it alongside `package.json`). Root `package-lock.json` is gitignored and absent — there is no tracked root lock for a root `npm ci` to consume. |
| Test count (verified) | 9 files under `apps/web/src/**/*.test.{ts,tsx}`, `it()` counts: favicon 2, app-config 6, auth 8, auth-steps 4, id-token 10, AccountPanel 4, ChatPanel 17, CollapsiblePanel 5, SettingsPanel 4 = **60**. |

### 12.1 Decision D12.1 — tsconfig shape: build config stays `tsconfig.json`; test overlay added (ONE shape, frozen)

- **`apps/web/tsconfig.json` (modify: add `exclude` only).** `compilerOptions` byte-unchanged — including `"types": []` (production `src` has zero `node:`/`process`/`Buffer` usage; browser code must not acquire Node globals; the `vite-env.d.ts` triple-slash `vite/client` reference is unaffected by `types`). Add exactly:
  ```json
  "exclude": ["src/**/*.test.ts", "src/**/*.test.tsx"]
  ```
  `include` stays `["src"]`. The bare `tsc --noEmit` in `build` therefore typechecks production sources only. (Vite never needed this exclusion — it bundles only the graph reachable from `main.tsx`; the defect is purely the `tsc` half of `build`.)
- **Create `apps/web/tsconfig.test.json`** (new file, complete content pinned):
  ```json
  {
    "extends": "./tsconfig.json",
    "compilerOptions": { "types": ["node"] },
    "include": ["src"],
    "exclude": ["node_modules"]
  }
  ```
  The explicit `include`/`exclude` override the base's test exclusion (extends inherits `exclude` when the child omits it — the omission trap this shape forecloses). Result: the test program is a strict superset of the build program (same options + Node types + test files). All tests import from `vitest` explicitly (no globals needed); `@types/node` supplies `node:fs`/`node:url` module declarations. `vite.config.ts`/`vitest.config.ts` stay outside both programs (`include: ["src"]` unchanged) — pulling them in is scope creep, rejected.
- **Scripts (`apps/web/package.json`):** repoint ONLY `typecheck` → `"tsc --noEmit -p tsconfig.test.json"` (the superset run; a separate build-config run inside `typecheck` would be redundant — `build` proves the build config independently). `build` (`tsc --noEmit && vite build`), `test`, `dev`, `preview` strings **unchanged**.

*Rejected:* (a) Vite-template solution shape (`tsconfig.json` as `files: []` + references to `tsconfig.app.json`/`tsconfig.node.json`) — bare `tsc --noEmit` on a solution file typechecks nothing and exits 0 (vacuous-pass trap), forces repointing `build`, and creates a node-config surface for `vite.config.ts` this repo has never typechecked; (b) exclude-only single config — silently drops test typechecking (the regression gate that caught this defect class); (c) adding `"node"` to the build config's `types` — masks the defect by leaking Node globals into the browser build and still typechecks tests on every build; (d) editing `favicon.test.ts` or any CI workflow — out of manifest; the defect is configuration, not the test.

### 12.2 Decision D12.2 — `@types/node` pin

- Add `"@types/node": "20.19.43"` to `apps/web` **devDependencies** (exact `x.y.z`, no range/caret/`latest`; alphabetical position per file convention). Justification: the identical pin is already repo-vetted in `infra` against the identical `typescript 5.9.3` exact pin — no new version hunting, no float. Types-only package: never bundled, zero runtime effect.
- Regenerate **only** `apps/web/package-lock.json` (the tracked lock, PR #61 convention). Root `package-lock.json` must not be created/committed (gitignored; if a command generates one locally, delete it before handoff).
- The coder records the resolved version verbatim in the handoff (`npm ls @types/node --prefix apps/web` → `20.19.43`; lock entry `"version": "20.19.43"`). A registry miss/yank is a loop-back with evidence — never an in-loop float to another version.

### 12.3 Decision D12.3 — file manifest and scope guards

**Modify:** `apps/web/tsconfig.json` (+`exclude` only) · `apps/web/package.json` (`@types/node` pin + `typecheck` repoint only) · `apps/web/package-lock.json` (regen consequence of the pin only).
**Create:** `apps/web/tsconfig.test.json` (content pinned in D12.1).
**Principal only, post-QA:** this §12 outcome append in `docs/plans/52-lambda-hosting-variant.md` (the coder does not edit plan docs).

**Forbidden (byte-unchanged; QA diffs):** `apps/web/src/**` (incl. `favicon.test.ts`), `apps/web/vite.config.ts`, `apps/web/vitest.config.ts`, `apps/web/index.html`, `infra/**`, root `package.json`, root `package-lock.json` (must not enter the diff), `features/**`, `.github/**` / any CI workflow (no ci.yml workaround — the fix is config, not runner), `scripts/**`, root `pyproject.toml`/`uv.lock`, `AGENTS.md`, `kilo.json`, `.kilo/**`, `DONT-MODIFY-*`, all other `docs/plans/**`. Generated and removed before handoff, never committed: `node_modules/` (root + `apps/web`), `apps/web/dist/`.

### 12.4 Acceptance (binary exit; QA re-runs clean-context from diff + raw output + this section)

The brief's "npm ci (root workspace)" intent is the clean-checkout proof; the executable repo form pinned here is the standalone apps/web install (Plan 30 §11 precedent; no tracked root lock exists for a root `npm ci` to consume). Removing the root `node_modules` is load-bearing: it destroys the hoist that masked the defect locally (verified: `infra/node_modules` is not an ancestor of `apps/web`, so it cannot mask). All commands from repo root.

```bash
# 0. BASELINE before editing (records the defect on the unmodified tree):
rm -rf node_modules apps/web/node_modules apps/web/dist
npm ci --prefix apps/web --workspaces=false        # exit 0 (old lock: no @types/node anywhere)
npm run build --prefix apps/web                    # RECORD VERBATIM (expected: FAIL, TS2307 node:fs/node:url)
./scripts/gates/test.sh                            # RECORD baseline (expected exit 0)
./scripts/gates/check.sh                           # RECORD baseline failure set verbatim

# 1. Edit manifest only (D12.1–D12.3), then CLEAN-ROOM PROOF:
rm -rf node_modules apps/web/node_modules apps/web/dist
npm ci --prefix apps/web --workspaces=false        # exit 0 (new lock carries @types/node 20.19.43)
npm run build --prefix apps/web                    # exit 0
test -f apps/web/dist/index.html                   # exit 0
npm test --prefix apps/web                         # exit 0; RECORD VERBATIM summary
                                                   #   expect: Test Files 9 passed, Tests 60 passed (§1 verified count)
npm run typecheck --prefix apps/web                # exit 0
npm ls @types/node --prefix apps/web               # expect: 20.19.43 — RECORD VERBATIM

# 2. Inclusion probes (anti-vacuous-pass; the binding proof for D12.1):
(cd apps/web && npx tsc -p tsconfig.json --listFilesOnly) | grep -c 'favicon.test.ts'
                                                   # expect: 0 (grep count 0; grep exit 1 is the pass signal)
(cd apps/web && npx tsc -p tsconfig.test.json --listFilesOnly) | grep -q 'favicon.test.ts'
                                                   # exit 0 (test file IS in the test program)

# 3. Python gates at exit (generated trees removed first — Plan 52 §8 sequencing:
#    with apps/web/node_modules present the duplication gate reads build artifacts):
rm -rf node_modules apps/web/node_modules apps/web/dist
./scripts/gates/test.sh                            # exit 0
./scripts/gates/check.sh                           # exit + failure set RECORD VERBATIM;
                                                   #   failure set must be ⊆ §0 baseline (any NEW failure = loop-back)

# 4. Scope audit:
git status --porcelain
git diff --stat                                    # QA: D12.3 paths only; src/** diff EMPTY;
                                                   # no root lock, no node_modules/dist committed
```

Any deviation (exit code, test count ≠ 60, probe count, pin version, new gate failure) = loop-back to the coder. If the §0 baseline unexpectedly passes locally (transitive masking), the coder records that verbatim — causality then rests on the §2 probes, which are structural and masking-independent.

### 12.5 Hardender anticipation — SKIPPED for this slice

Zero Python lines change; zero TS logic lines change (config + script strings + lockfile only). The pinned mutation gate (mutmut) is Python-only and there is no pinned TS mutator (Plan 30 §11 precedent) — there is no mutant surface to kill. The Python mutation gate still runs untouched-green via §12.4 step 3. **Condition:** any `src/**` or Python diff appearing in review is logic-classified — loop-back, and the hardender question reopens with the specifier before proceeding. Cleaner (no duplicated `compilerOptions` — `extends` carries them) and architect (devDependency leaf, no import edges) still run; QA verdict is required (author ≠ reviewer, diff + raw gate output only).

### 12.6 Loop rule, risks, handoff

**Loop rule:** max **2 loop-backs per cause** → stop and escalate to the human with evidence (Plan 15 / Plan 52 D9). Thresholds (exits, 60-test count, probe counts, exact pin) are never renegotiated in-loop. Anticipated causes, each counted separately: extends/`exclude`-inheritance trap (§2 probe fails) · lockfile drift (root lock created or apps/web lock inconsistent with `package.json`) · `@types/node` 20.19.43 vs TS 5.9.3 incompatibility surfacing in the test program · Python gate new-failure from generated trees left present.

**Risks:** R12.1 — registry availability for the exact pin (mitigated: identical pin already resolved in-repo via `infra`); R12.2 — editor/IDE project selection now sees two configs (gates unaffected; scripts pin `-p` explicitly where it matters).

```
goal: slice/web-tsconfig-build (Plan 52 §12)
acceptance: none newly bound (no ACC maps, header statement); §12.4 binary set is the verdict
diff: <stat + paths; D12.3 manifest only; src/** diff empty; no root lock committed>
gates: <verbatim §0 baseline + §12.4 clean-room outputs incl. 60-test summary, probe counts,
        npm ls @types/node, test.sh exit, check.sh failure-set vs baseline>
loops: <n>/<cause>    pending: <text>
hardender: skipped per §12.5 (config-only) — or <reopened cause>
risks: R12.1 registry pin availability · R12.2 dual-config editor selection
delivery: branch push + PR to main on QA pass; never push main, never merge; NO deploy
```

**Gate evidence (APPEND AFTER QA — principal fills with verbatim clean-room outputs, QA verdict, and loop ledger):** Outcome (2026-12-13): D12.1–D12.3 landed exactly — `tsconfig.json` +test `exclude` only (`"types": []` kept), new `tsconfig.test.json` overlay (`extends`, `types:["node"]`, explicit include/exclude), `typecheck` repointed to `-p tsconfig.test.json`, `@types/node@20.19.43` exact devDep (`undici-types@6.21.0` transitive, both `dev:true`); lock +18 lines; `apps/web/src` diff EMPTY; no root lock; no `.github/**` touch. Clean-room (§12.4 §1): `npm ci --prefix apps/web --workspaces=false` exit 0 (362 pkgs) → `build` exit 0 (902 modules) → `dist/index.html` present → `npm test` exit 0 (`Test Files 9 passed (9)`, `Tests 60 passed (60)`) → `typecheck` exit 0 → `npm ls @types/node` `@types/node@20.19.43`. Probes (§12.4 §2): build config `grep -c favicon.test.ts` → `0` (grep exit 1); test config `grep -q` → exit 0. Baseline (§12.4 §0) passed locally via ancestor-checkout `@types/node` masking (nested worktree; local `npm ls` empty exit 1) — the §12.4-anticipated case; causality rests on the reproduced structural probes + hosted-CI premise (run 49178894106, PR #66). Gauntlet: cleaner PASS (no edits), architect PASS (types-only leaf, no forbidden edge; deps gate independently re-run PASS), hardender SKIP-CONFIRMED (diff ∩ mutmut scope = ∅), QA PASS C1–C5 (author ≠ reviewer, diff + raw output only; QA independently re-ran npm ci/build/test/typecheck/probes green). Loop ledger: 0 (no loop-back cause; coder step-cap resume is not a cause loop). Principal exit gates (hygiene clean: no `node_modules`/`dist`): `./scripts/gates/check.sh` exit 0 — `1831 passed, 20 skipped`; `PASS test / lint / complexity / deps / duplication / mutation` (mutation `survived=0 unchecked=0`). Residuals: hosted CI on the PR is the final clean-checkout confirmation; coordinator rebases held PR #66 on top post-merge (this slice touches no `ci.yml`). Delivery: branch `slice/web-tsconfig-build` push + PR to `main` on QA pass; never push `main`, never merge; NO deploy.

## 13. Follow-up fix (2026-12-13) — buyer Lambda + HTTP API integration timeout 29s → 120s

> **Status: fix slice `slice/buyer-integration-timeout`; human gate
> approval for this exact scope recorded via the overnight coordinator
> relay brief 2026-12-13 (Plan 52 header / §8–§12 precedent — the relay
> brief is the freeze act; merges/deploys are authorized by the human
> at coordinator level, this session: commit + push branch + PR on QA
> pass, never push `main`, never merge, NO deploy). This §13 text is
> the specifier's frozen working spec, appended before the coder
> starts; the outcome paragraph is appended after QA by the principal.
> No `.feature` delta, no new ACC id.**
>
> **Frozen-acceptance statement.** No ACC-001…066 scenario maps to an
> infra timeout knob (Plan 31 D6 / Plan 45 / Plan 52 §§11–12 precedent:
> hosting/synth shape has no Gherkin). This slice changes zero
> externally visible app behavior beyond the live failure below
> (longer buyer turns stop dying at the gateway), binds nothing new,
> and **proposes no `features/**` delta** (draft or otherwise; the
> human freeze gate on `features/**` is therefore not triggered). QA's
> verdict is on the binary command set in §13.4, clean-context.

**Live failure (coordinator-verified 2026-12-13).** After the S3
deploy, an authenticated multi-tool chat (aggregator + 4×
`shipping_quotes` paid calls in one turn) exceeded the 29s Lambda /
~30s HTTP API window and the gateway returned 503. Single-call turns
fit; multi-paid-tool turns do not (Plan 61 already recorded this
class as unbounded against the ceiling).

### 13.0 Verified inventory (re-verified cheaply in this worktree, 2026-12-13)

| Source | Verified fact |
|---|---|
| `infra/src/stacks/buyer-lambda.ts:82` | `timeout: Duration.seconds(29)` on the buyer `lambda.Function`. |
| `buyer-lambda.ts:130-136` | ONE shared `HttpLambdaIntegration` (`payloadFormatVersion …VERSION_2_0`, **no `timeout` prop**) reused by all 4 routes (`ChatRoute :138`, `SettingsRoute :144`, `InvitesRoute :155`, `TracesRoute :166`). "Every buyer integration" in this slice = this single instance. |
| `infra/src/stacks/seller-lambda.ts:45,76-82` | Seller Lambda `timeout: Duration.seconds(29)`; its integration likewise carries no `timeout` prop. **Unchanged by this slice** (§13.1). |
| Plan 52 D7 (:371) / R2 (:805-812) | 29s was pinned because the HTTP API integration timeout was assumed capped at 30s; the gateway truncation of long buyer turns was recorded, not solved. |
| Plan 61 §11 (:503-511, :569) | Buyer httpx `read=25s` sized against the 29s ceiling; multi-paid-tool turns (`25s × 2 invokes × N tools`) explicitly unbounded against 29s/30s. Unchanged by this slice (per-call budget untouched). |
| Toolchain / lock state | This worktree has **no `infra/node_modules`** and **no tracked `infra/package-lock.json`** (`git ls-files` empty; root `.gitignore:34` ignores `package-lock.json` globally; `infra/package.json` pins `aws-cdk-lib 2.279.0` exact). First install here is `npm install --prefix infra` (`npm ci` has no lock to consume); the generated lock is ignored/untracked, must never enter the diff, and is removed before gates (§13.4). Docker daemon verified running in this worktree. `jq 1.8.2` present. |
| CDK prop (coordinator-verified, coder re-verifies) | Coordinator verified `HttpLambdaIntegration` supports a `timeout` prop in the installed `aws-cdk-lib` `.d.ts`. This worktree has no `node_modules` yet — the coder verifies the prop name after install (§13.4 step 0; expected `timeout?: Duration`) and that synth yields `TimeoutInMillis=120000`. Absent prop = loop-back/escalate, never an invented Cfn override. |
| Synth preconditions (repo-form) | `npm test --prefix infra` synths every test stack: `AssetImageCode`/`ContainerImage.fromAsset` build at synth ⇒ **Docker daemon required** (Plan 52 R4 — no daemon, no green gate); `app-stacks.test.ts` instantiates `WebStack`, whose `BucketDeployment` stages `apps/web/dist` (`web.ts:49-53` + header) ⇒ `apps/web/dist` must exist before test/synth (absent in this fresh worktree — §§10–11 placeholder precedent, untracked, removed before gates). The gated synth includes `WebStack` too (§3 step 4). `lambda-stacks.test.ts` itself never instantiates `WebStack`, but `npm test` runs the whole suite. |
| `infra/test/lambda-stacks.test.ts` | `assertFunctionShape` (:223-245) pins `Timeout: 29` at :243 for **both** stacks (seller call :370-372 title "…, 29s, …"; buyer call :519-521 title "…, 29s, …"). `assertLambdaRoutes` (:186-220) pins integration type/payload/URI but **no `TimeoutInMillis`** — the omission mutant currently survives. |

### 13.1 Decision — scope-locked fix (buyer stack only)

1. **`infra/src/stacks/buyer-lambda.ts` ONLY (code change):**
   - Function `timeout: Duration.seconds(29)` → `Duration.seconds(120)`
     (:82).
   - The shared `HttpLambdaIntegration` (:130-136) gains
     `timeout: Duration.seconds(120)`; `payloadFormatVersion` and
     everything else byte-unchanged.
   - **Both move together:** Lambda 120s alone is pointless (the
     gateway cuts first at its integration timeout) and integration
     120s alone is pointless (the function kills itself at 29s).
2. **Seller Lambda byte-untouched** (`seller-lambda.ts`): stays 29s,
   no integration timeout added. Scope reason: the live failure is
   the buyer multi-tool turn; seller paid calls are single-call
   shapes already sized by Plan 61's per-call `read=25s`. Raising the
   seller is a separate, unrequested decision — not smuggled in.
3. **Fargate stacks byte-untouched** (§13.2 is verify + note only).
4. No app code, no env, no IAM, no routes, no CORS, no `apps/**`,
   no Python: the delta is two timeout literals in one stack file.

### 13.2 Fargate parity check — verify + note only (no change)

| File | Evidence (grep/read this session) |
|---|---|
| `fargate-api.ts:116-120` | `new elbv2.ApplicationLoadBalancer(scope, 'LoadBalancer', { vpc, internetFacing: true, vpcSubnets: … })` — **no `idleTimeout` prop** (or any timeout attribute). Listener/targets :122-138 carry only `healthCheck: { path, healthyHttpCodes }` (:128-131). |
| `seller-api.ts:37` | `healthCheck: { path: '/offers', matcher: '200' }` — the only timeout-adjacent knob; no idle setting. |
| `buyer-api.ts:51,96,127` | `healthCheck: { path: '/chat', matcher: '405' }`; buyer `HttpApi` + VPC link to the ALB — no idle-timeout or integration-timeout setting anywhere. |
| Whole `infra/src/stacks/` grep | `idleTimeout`/`IdleTimeout`: **zero hits** in `fargate-api.ts`, `seller-api.ts`, `buyer-api.ts` (only `healthCheck` fields at the lines above). |

**Frozen note:** no explicit ALB idle timeout is set on the Fargate
path, so the AWS/CDK default idle timeout (~60s at deploy) would
still cap long Fargate turns even after this slice. No Fargate change
is in scope (scope-locked; the Lambda variant is the live path). The
coder records this finding verbatim in the handoff (file:line table
above is the specifier's verification; the coder's grep output is
the gate evidence). If the coder finds any explicit idle setting not
listed here, that is a loop-back with evidence — record it, do not
"fix" it in this slice.

### 13.3 Decision — test parametrization (how seller stays 29, buyer becomes 120)

In `infra/test/lambda-stacks.test.ts` only:

1. **`assertFunctionShape` gains an explicit timeout parameter**
   (pinned shape — one shape, frozen):
   `assertFunctionShape(template, memory, timeoutSeconds, stack)`;
   the body asserts `props.Timeout === timeoutSeconds` (replacing the
   hardcoded `29` at :243). Call sites: seller
   `assertFunctionShape(template, 512, 29, 'SellerLambdaStack')`
   (:371, title at :370 unchanged — still "…, 29s, …"); buyer
   `assertFunctionShape(template, 1024, 120, 'BuyerLambdaStack')`
   (:520) with its title updated to "…, 120s, …" (:519).
   *Rejected:* splitting/duplicating the helper per stack (two
   helpers pinning the same shape drift independently — the exact
   trap parametrization exists to foreclose) and *rejected:* a
   mode-flag/env switch (ambient-state divergence, Plan 52 R5 class).
2. **Integration timeout rides `assertLambdaRoutes`** (pinned shape):
   the helper gains an optional trailing `expectedTimeoutInMillis?:
   number` parameter. Inside the existing per-integration loop: when
   the parameter is **provided**, assert
   `integration.Properties?.TimeoutInMillis === expectedTimeoutInMillis`
   for **every** `AWS::ApiGatewayV2::Integration` resource, preceded
   by a non-vacuity guard (`integrations.length >= 1` — an empty
   integration set must never pass the timeout branch vacuously);
   when **omitted** (seller calls), assert the property is absent
   (`'TimeoutInMillis' in (integration.Properties ?? {})` is false),
   pinning "seller unchanged" rather than merely not mentioning it.
   Buyer call site is the route test :477:
   `assertLambdaRoutes(template, 'BuyerLambdaStack', 120000)`.
   Seller call sites (:333 and any other) keep passing no third
   argument. No new test case is added and none removed: the
   `npm test` count after the change **equals the recorded baseline
   count** (§13.4 step 0) — a count change is a loop-back.
3. Everything else in the file byte-unchanged (env sets, IAM, CORS,
   JWT, reserved-key, SCP sweeps all stand).

**Manual mutant table (coder records kill evidence per row in the
handoff; §13.5):** (a) buyer `Timeout` stays 29 → buyer shape
assertion fails; (b) integration `timeout` prop omitted →
`TimeoutInMillis` absent ≠ 120000 fails; (c) helper parameters
miswired so seller gets 120 / buyer gets 29 → both shape assertions
fail; (d) integration timeout added to the **seller** integration →
seller absent-property assertion fails; (e) `120000` typo'd to
`12000`/`120` in either stack or test → equality assertions fail in
the matching direction. All five are killed by construction above;
the coder states the kill per row (reasoning + the failing/passing
assertion names), there is no TS mutator to run (§13.5).

### 13.4 Acceptance (binary exit; QA re-runs clean-context from diff + raw output + this section)

All commands from repo root. "Record verbatim" = paste raw output
into the handoff; a summary paraphrase is not evidence.

```bash
# 0. PRECONDITIONS + BASELINE — before any edit:
docker info >/dev/null                              # exit 0 (AssetImageCode builds at synth, R4)
test -f apps/web/dist/index.html || { mkdir -p apps/web/dist && printf '<!doctype html><title>placeholder</title>\n' > apps/web/dist/index.html; }
                                                  # untracked placeholder per §§10-11; RECORD which branch was taken
npm install --prefix infra                          # exit 0, one-time (no tracked infra lock — npm ci impossible here);
                                                  # generated infra/package-lock.json is gitignored: RECORD, never commit
grep -nF 'timeout?: Duration' infra/node_modules/aws-cdk-lib/aws-apigatewayv2-integrations/lib/http/lambda.d.ts
                                                  # expect: >= 1 hit — RECORD verbatim. Absent = STOP, loop-back/escalate (§13.6)
npm test --prefix infra                             # RECORD baseline verbatim (expect exit 0, all-green at the 29s pins);
                                                  # note the test count — §13.4 post-change count must EQUAL it
LAMBDA_HOSTING=1 CDK_OUTDIR=cdk.out-lambda npm run synth --prefix infra   # exit 0; expect 9 templates
ls infra/cdk.out-lambda/*.template.json | wc -l     # expect: 9
python3 - <<'PY' > /tmp/kilo/timeouts-before.txt
import json
for stack in ("BuyerLambdaStack", "SellerLambdaStack"):
    t = json.load(open(f"infra/cdk.out-lambda/{stack}.template.json"))
    for rid, r in sorted(t["Resources"].items()):
        if r["Type"] in ("AWS::Lambda::Function", "AWS::ApiGatewayV2::Integration"):
            p = r.get("Properties", {})
            print(stack, rid, r["Type"],
                  "Timeout=" + str(p.get("Timeout", "-")),
                  "TimeoutInMillis=" + str(p.get("TimeoutInMillis", "-")))
PY
cat /tmp/kilo/timeouts-before.txt                  # RECORD verbatim; expect buyer+seller Timeout=29, TimeoutInMillis=-

# 1. EDIT manifest only (§13.1 buyer-lambda.ts; §13.3 lambda-stacks.test.ts), then:
npm test --prefix infra                             # exit 0 with the new pins; RECORD verbatim summary;
                                                  # test count == step-0 baseline count (no case added/removed)
LAMBDA_HOSTING=1 CDK_OUTDIR=cdk.out-lambda npm run synth --prefix infra   # exit 0
python3 - <<'PY' > /tmp/kilo/timeouts-after.txt
import json
for stack in ("BuyerLambdaStack", "SellerLambdaStack"):
    t = json.load(open(f"infra/cdk.out-lambda/{stack}.template.json"))
    for rid, r in sorted(t["Resources"].items()):
        if r["Type"] in ("AWS::Lambda::Function", "AWS::ApiGatewayV2::Integration"):
            p = r.get("Properties", {})
            print(stack, rid, r["Type"],
                  "Timeout=" + str(p.get("Timeout", "-")),
                  "TimeoutInMillis=" + str(p.get("TimeoutInMillis", "-")))
PY
diff /tmp/kilo/timeouts-before.txt /tmp/kilo/timeouts-after.txt
                                                  # expect EXACTLY two changed lines, both BuyerLambdaStack:
                                                  #   Function  Timeout 29 -> 120
                                                  #   Integration TimeoutInMillis - -> 120000
                                                  # any other line (incl. ANY SellerLambdaStack line) = loop-back.
                                                  # (Template JSON is captured by the synth above; if the coder also
                                                  #  full-diffs templates, the only other permitted delta is an
                                                  #  ImageUri asset-hash suffix — anything else = loop-back.)
jq -e '[.Resources[] | select(.Type=="AWS::Lambda::Function") | .Properties.Timeout] == [120]' \
  infra/cdk.out-lambda/BuyerLambdaStack.template.json        # exit 0
jq -e '[.Resources[] | select(.Type=="AWS::ApiGatewayV2::Integration") | .Properties.TimeoutInMillis] == [120000]' \
  infra/cdk.out-lambda/BuyerLambdaStack.template.json        # exit 0 (every buyer integration; exactly the one shared instance today)
jq -e '[.Resources[] | select(.Type=="AWS::Lambda::Function") | .Properties.Timeout] == [29]
       and ([.Resources[] | select(.Type=="AWS::ApiGatewayV2::Integration") | .Properties.TimeoutInMillis] | all(. == null))' \
  infra/cdk.out-lambda/SellerLambdaStack.template.json       # exit 0 (seller template unchanged in timeout fields)

# 2. Fargate parity record (§13.2):
grep -rn 'idleTimeout\|IdleTimeout' infra/src/stacks/fargate-api.ts infra/src/stacks/seller-api.ts infra/src/stacks/buyer-api.ts
                                                  # expect: no hits (grep exit 1); RECORD verbatim with the §13.2 table

# 3. Repo gates at exit (hygiene first — Plan 45 loop-1 / §§8-11 sequencing:
#    generated trees poison pytest collection and the duplication gate):
rm -rf infra/node_modules infra/dist infra/cdk.out infra/cdk.out-lambda infra/package-lock.json apps/web/dist apps/web/node_modules
./scripts/gates/check.sh                            # exit 0 — PASS test / lint / complexity / deps / duplication / mutation
                                                  # (mutation must stay untouched-green: zero Python diff, §13.5)

# 4. Scope audit:
git status --porcelain
git diff --stat                                     # QA: buyer-lambda.ts + infra/test/lambda-stacks.test.ts ONLY
                                                  # (this §13 spec/outcome is principal-owned, never coder delta);
                                                  # seller-lambda.ts, fargate/seller/buyer-api.ts, features/**,
                                                  # apps/**, packages/** diffs EMPTY; no lock/dist/node_modules committed
```

Any deviation (exit code, test count ≠ baseline, any diff line
beyond the two buyer timeout lines, seller timeout fields changed,
new gate failure, out-of-manifest path) = loop-back to the coder.

### 13.5 Hardender anticipation — SKIPPED for this slice

Zero Python lines change; the TS delta is two config literals plus
test-helper parametrization/assertions (§12.5 precedent: config-only
slice). There is no pinned TS mutator in this repo, so there is no
mutant surface for a tool to kill; the Python mutation gate is
unaffected (zero Python diff) and still runs untouched-green via
§13.4 step 3. **Substitute (binding):** the manual mutant table in
§13.3 — the coder records per-row kill reasoning in the handoff
(29-vs-120 literals, omitted integration prop, seller/buyer
miswiring, seller-side addition, millis typos), and QA checks the
table against the assertions actually landed. **Condition:** any
logic-classified diff (anything beyond the two literals and the
§13.3 test shape) appearing in review is a loop-back, and the
hardender question reopens with the specifier before proceeding.

### 13.6 Loop rule, risks, manifest, handoff

**Loop rule:** max **2 loop-backs per cause** → stop and escalate to
the human with evidence (Plan 52 D9 / §12.6). Thresholds (exits,
counts, 120/120000 pins, diff shape) are never renegotiated in-loop.
Anticipated causes, each counted separately: `timeout` prop absent
under that name in installed lib 2.279.0 (step-0 grep fails — record
the actual `.d.ts` surface verbatim and escalate; do NOT invent a
Cfn property override in-loop) · Docker daemon down at synth ·
`apps/web/dist` placeholder missing (WebStack synth fails loudly —
environment cause, §§10–11 class) · generated trees left present
poisoning gates · full-template asset-hash churn beyond the
permitted suffix.

**Risks:**
- **R13.1 — Deploy-time rejection (the arbiter is the coordinator's
  live deploy, not this slice):** us-east-1 HTTP API may reject an
  integration timeout >30s at deploy (CFN/API validation). This spec
  invents no documented maximum either way: coordinator-verified
  facts are only that CDK exposes the prop and synth emits
  `TimeoutInMillis=120000`. This session is **synth-only, NO
  deploy**; if the coordinator's deploy rejects >30s, the coordinator
  surfaces it and a follow-up slice owns the alternative (a buyer
  turn-shape decision, its own spec — §4.4 class). Synth-green must
  never be reported as deploy-green.
- **R13.2 — Ceiling, not a guarantee:** 120s raises the truncation
  ceiling; a turn still exceeding 120s (Plan 61 per-call math is
  unbounded in N) dies the same 503 way, later. Per-call httpx
  `read=25s` is unchanged. Whether the observed multi-tool turn fits
  120s is proven only by the coordinator's post-deploy live chat.
- **R13.3 — Cost:** timeout is a ceiling, not a reservation — actual
  billed duration is unchanged for turns that already fit; the
  1024MB buyer function bills longer only when a turn now runs
  longer (the point of the fix). Fellow-scale, recorded not modeled.
- **R13.4 — Fargate path still capped** (§13.2 note): ~60s ALB
  default idle applies there; unchanged behavior, unchanged stack.
- **R13.5 — Seller stays 29s by scope:** a future multi-paid-call
  *seller-side* fan-out hitting 29s would need its own slice/record;
  not this one's failure mode (live-proven buyer-side).

**Manifest.** Modify: `infra/src/stacks/buyer-lambda.ts` (two timeout
literals) · `infra/test/lambda-stacks.test.ts` (§13.3 only).
Principal only, post-QA: this §13 outcome append (the coder does not
edit plan docs). **Forbidden (byte-unchanged; QA diffs):**
`infra/src/stacks/seller-lambda.ts`, `fargate-api.ts`, `seller-api.ts`,
`buyer-api.ts`, `main.ts`, all other `infra/src/**`, `infra/runtime/**`,
`infra/package.json` (zero new deps — the prop ships in pinned
`aws-cdk-lib 2.279.0`), `apps/**`, `packages/**`, `features/**`,
`tests/**`, `benchmarks/**`, root `pyproject.toml`/`uv.lock`,
`scripts/**`, `.kilo/**`, `AGENTS.md`, `kilo.json`, `DONT-MODIFY-*`,
all other `docs/plans/**`. Generated, removed before handoff, never
committed: `infra/node_modules/`, `infra/package-lock.json`,
`infra/dist/`, `infra/cdk.out*`, `apps/web/dist/` placeholder (§13.4).

```
goal: slice/buyer-integration-timeout (Plan 52 §13)
acceptance: none newly bound (no ACC maps, header statement); §13.4 binary set is the verdict
diff: <stat + paths; §13.6 manifest only (buyer-lambda.ts + lambda-stacks.test.ts); seller/Fargate diffs empty>
probes: <timeout prop .d.ts line verbatim; timeouts-before/after extraction + diff (two buyer lines only);
         jq Timeout/TimeoutInMillis assertions buyer+seller; Fargate idleTimeout grep (no hits)>
gates: <verbatim §13.4 step-0 baseline + step-1 npm test summary (count == baseline) + synth + check.sh exit 0>
loops: <n>/<cause>    pending: <text>
hardender: skipped per §13.5 (config-only; manual mutant table §13.3 rows a-e killed) — or <reopened cause>
risks: R13.1 deploy may reject >30s (coordinator deploy is arbiter) · R13.2 120s ceiling not guarantee · R13.4 Fargate still ~60s-capped
delivery: branch push + PR to main on QA pass; never push main, never merge; NO deploy from this session
```

**Gate evidence (APPEND AFTER QA — principal fills with verbatim outputs, QA verdict, and loop ledger):** *(falsified pre-QA at construct time — see §13.7; §13.0–13.6 stand as the record of the falsified assumption.)*

### 13.7 Loop-back 1 (cause: httpapi-integration-timeout-service-max-30s) — falsification, escalation

> **Status: ESCALATED to human/coordinator (2026-12-14). §13.4
> acceptance is UNREACHABLE-by-service-limit; no coder loop 2 on the
> knob. §13.0–13.6 are kept intact as the falsified-assumption record;
> this section supersedes their outcome only. No `.feature` delta, no
> new ACC id. No deploy. Coder reverts the §13 manifest edits to
> baseline (parallel dispatch — not this amendment's task).**

**(a) Evidence (verbatim — principal + coder verified this worktree).**

| # | Source | Verbatim evidence |
|---|---|---|
| 1 | Coder §13-exact implementation + `npm test --prefix infra` | Implemented exactly (Lambda 120s + `HttpLambdaIntegration` `timeout: Duration.seconds(120)`, tests per §13.3). Failure at `BuyerLambdaStack` CONSTRUCTION: `«IntegrationTimeoutMillisecondsSeconds» Integration timeout must be between 50 milliseconds and 29 seconds.` (`lambda-stacks.test.js` + `cognito-invites.test.js` abort; 44 pass / 2 fail files). Minified lib predicate: `props.timeout.toMilliseconds()>29e3` throws. `integration.d.ts:192-198`: "Must be between 50 milliseconds and 29 seconds. @default Duration.seconds(29)". |
| 2 | AWS CLI 2.39.5 `create-integration help` (principal-verified) | "--timeout-in-millis (integer) Custom timeout between 50 and 29,000 milliseconds for WebSocket APIs and between 50 and 30,000 milliseconds for HTTP APIs. The default timeout is 29 seconds for WebSocket APIs and 30 seconds for HTTP APIs." |
| 3 | Repo venv botocore `apigatewayv2` service model | `TimeoutInMillis` integer min 50 max 30000, documentation "value between [50-30000]" (both `Integration` and `CreateIntegrationRequest`). |

**Conclusion frozen:** HTTP API integration timeout HARD-CAPS at 30s
service-side (CDK is stricter still: 29s); `TimeoutInMillis=120000`
is undeployable via ANY mechanism (L2 prop, `CfnIntegration` direct,
escape hatch) — a `Cfn`-forced synth would be false-green (synth
passes, deploy rejects). Forced-`Cfn` is recorded as
considered-and-rejected on this evidence, not proposed as viable.
Raising Lambda alone to 120s is pointless per §13.1 both-move-together
logic (gateway-integration default 30s cuts first; today Lambda 29s
cuts first) — max honest knob-only gain ≈1s (Lambda 29→30s under the
30s integration default; see option 3).

**(b) Disposition.** §13.4 (`TimeoutInMillis==120000` synth) is
UNREACHABLE-by-service-limit. The slice escalates to
human/coordinator — **no coder loop 2 on the knob**. The coder
reverts the §13 manifest edits (`buyer-lambda.ts`,
`lambda-stacks.test.ts`) to baseline (parallel dispatch; not this
amendment's task).

**(c) Honest options for the human (recommendation first).**

1. **NEW spec slice for buyer turn-shape** (async 202+poll/SSE, or
   streaming route, or direct Function-URL invoke) — own spec per
   Plan 52 §4.4/R13.1, because multi-tool turns >30s need architecture,
   not a knob. *Recommended.*
2. **Accept the 30s ceiling** + Plan 61 mitigations already landed
   (pre-warm, httpx `read=25s`) and measure live turn durations
   before deciding any further work.
3. **Trivial Lambda 29→30s** (+~1s under the 30s integration default;
   pointless-ish, **not recommended**) unless the human wants it.

*Fargate parity (flagged, not asserted):* §13.2 stands (ALB default
~60s idle), but the buyer Fargate `HttpApi`+VPC-link integration
presumably also carries the 30s integration default — an unverified
sub-question for the option-1 follow-up spec; do not assert either
way from this slice.

**(d) Loop ledger.** Loop 1, coder step-cap (resumed — not a gate
bounce) · loop 1, cause `httpapi-integration-timeout-service-max-30s`
(this amendment) · max-2 rule → **escalate now rather than loop**.

**(e) Handoff — escalation.**

```
goal: slice/buyer-integration-timeout (Plan 52 §13, as amended by §13.7)
acceptance: none newly bound (no ACC maps); §13.4 UNREACHABLE-by-service-limit — escalated, no QA pass possible on the 120s pin
evidence: §13.7(a) verbatim — CDK construct throw (integration.d.ts:192-198, 29s) + AWS CLI 2.39.5 + botocore service model (30,000ms HTTP max); 120000 undeployable via any mechanism, forced-Cfn rejected as false-green
decision needed (human/coordinator): option 1 new turn-shape spec (RECOMMENDED) · option 2 accept 30s + measure · option 3 trivial Lambda 29→30s (not recommended); Fargate buyer integration-default 30s sub-question unverified (§13.7c)
loops: 1/coder-step-cap (resumed, not a bounce) · 1/httpapi-integration-timeout-service-max-30s → escalate now (max-2), no coder loop 2
pending: coder reverts §13 manifest edits to baseline (parallel dispatch); human picks §13.7(c) option
risks: R13.1 confirmed by service limit (deploy would reject 120000) · R13.2 multi-tool turns remain >30s-unbounded until a turn-shape slice lands
delivery: ESCALATED — no PR on the 120s knob; no deploy; never push main, never merge
```

**Outcome (2026-12-14, principal append post-QA):** The §13 knob is
falsified and reverted; baseline restored byte-identical. Coder
implemented §13.1/§13.3 exactly (baseline first: infra `npm test`
81/81, `timeout?: Duration` at `lambda.d.ts:27`); post-change
construction threw `IntegrationTimeoutMillisecondsSeconds … between
50 milliseconds and 29 seconds` (§13.7(a) row 1). Service max proven
independently by QA: AWS CLI 2.39.5 HTTP-API range 50–30,000ms +
botocore `IntegerWithLengthBetween50And30000` (Integration /
Create / Update). `TimeoutInMillis=120000` is undeployable via any
mechanism; forced-`Cfn` rejected as false-green. Coder reverted
`buyer-lambda.ts` + `lambda-stacks.test.ts` (infra diffs empty,
29s pins intact; post-revert infra 81/81). Gauntlet: cleaner PASS
(docs-only, no edits), architect PASS (deps 4/4 kept, exit 0,
independently re-run), hardender SKIP-CONFIRMED (diff ∩ mutmut =
∅; §13.3 mutant table moot post-revert), QA PASS-scoped Q1–Q5
(author ≠ reviewer; scoped = falsification + revert + escalation
sound, knob itself impossible — not a §13.4 pass). Loop ledger:
1/coder-step-cap (same session resumed, not a bounce) ·
1/`httpapi-integration-timeout-service-max-30s` → impossibility
proof preempts loop 2, escalated per §13.7(d). Principal gates on
the final tree: `./scripts/gates/check.sh` — `PASS test` (2110
passed, 20 skipped) `/ lint / complexity / deps / duplication /
mutation` (`survived=0 unchecked=0`). Fargate parity (§13.2)
stands: no explicit ALB `idleTimeout` anywhere (grep zero hits);
buyer Fargate `HttpApi` 30s-default sub-question remains
unverified for the follow-up spec. Delivery: docs-only PR carrying
this §13 record on QA pass per the coordinator brief (human
overnight authorization relayed); never push `main`, never merge,
**NO deploy** — nothing to redeploy, buyer stays 29s/30s-default.
Human/coordinator decision pending: §13.7(c) option 1 (new
turn-shape spec, recommended) / 2 (accept 30s + measure) / 3
(trivial Lambda 29→30s, not recommended).
