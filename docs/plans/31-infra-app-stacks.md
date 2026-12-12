# 31 — Phase 4.6 app stacks: seller-api, buyer-api chat, web hosting (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D6 as written;
> Q2 = HTTP API + JWT authorizer now; Q3 = zero new dependencies.**
> This spec is the slice's frozen acceptance (§4). No `.feature` file
> is changed by this document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance, author ≠
> reviewer), Plan 12 Phase 4 item 6 (`infra/` — `cdk synth` gate,
> deployment manual), Plan 25 (D5/D6 — the existing offline synth gate
> and seed pins this slice must not break; §5.2 deferred the app stacks
> "once 4.4/4.5 shapes frozen"), Plan 08 §2.5 + Plan 05 §D.1 (stack
> forms already decided), Plan 24/28 (landed buyer `/chat` + `/settings`,
> PRs #15/#16), Plan 27 (`DynamoLedger` env-reading rejected; env →
> table wiring belongs to the future composition root), Plan 19 §2
> (infra slices: `infra/**` disjoint).
> Provenance: `gauntlet_specifier`, 2026-12-11; loop count 0; branch
> `slice/infra-app-stacks` at base `671768e` (= `origin/main`, verified
> this session; clean tree); approved by the human 2026-12-11
> (persisted by `gauntlet_main`).

**Goal.** Scope Plan 12 Phase 4.6's second half to what is verifiable
offline today: CDK stacks for seller-api, buyer-api (chat), and web
hosting — plus the synth-only supporting stacks their wiring needs
(Cognito, KMS, Secrets Manager, per Plan 08 §2.5) — such that the
existing `npm run synth` gate emits the new templates alongside the
unchanged `Challenge2Stack`, infra tests pin every stack's shape, and
the repo test gate stays green. **Synth-verified only: no deployment,
no AWS calls** (the one-time `npm install` of the exact-pinned
dependencies excepted). Runtime packaging (Dockerfiles, entrypoint
shims, uv-workspace bundling) is explicitly deferred (§5); this slice
proposes the shim design (D2) but ships no runtime code.

## 1. Context and verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `git` (this session) | HEAD `671768e` "Merge pull request #16", branch `slice/infra-app-stacks`, clean tree. Base = `origin/main`. |
| `infra/src/main.ts` | Single env-agnostic `Challenge2Stack`: 4 DynamoDB tables (`task-ledger` pk/sk `RETAIN`, `user-settings` `user_id` `RETAIN`, `product-catalog` `product_id` `DESTROY`, `coupons` `coupon_code` `DESTROY`) + outputs incl. `SeedProductCount=104`, `SeedCouponCount=10`, `SeedBundleSha256` hash pin. Per Plan 25 D5/D6 this stack, its synth, and its seed tests **must stay green and unchanged** (D1 pins how). |
| `infra/package.json` | Exact pins already landed: `aws-cdk-lib 2.279.0`, `constructs 10.8.1`, `typescript 5.9.3`, `@types/node 20.19.43`, `@aws-sdk/client-dynamodb 3.1189.0`. Scripts: `build`/`synth`/`test`/`seed:dry-run`/`deploy` (deploy untouched, never a gate). **`infra/node_modules` is ABSENT in this worktree** — one-time `npm install` from the exact pins is a gate step (§4). node `v24.22.3`. |
| `infra/tsconfig.json` | `outDir: "dist"`, `rootDir: "."`, `include: ["src/**/*.ts", "test/**/*.ts"]`, `types: ["node"]` — new `src/**` and `test/**` files are picked up with **no tsconfig change**. |
| `infra/test/` | Only `seed-mapping.test.ts` (Plan 25 D6). Untouched by this slice (D6). The `test` script's glob (`dist/test/*.test.js`) discovers a new top-level test file automatically — **no `package.json` change**. |
| Plan 08 §2.5 + Plan 05 §D.1 | Deployment forms **already decided** — this spec follows them, it does not reinvent: `SellerApiStack` ECS Fargate (Plan 05: "+ ALB"; Plan 08 allows Lambda+API GW alternative), public, no Cognito; `BuyerApiStack` ECS Fargate + ALB + API Gateway with Cognito authorizer; `WebStack` S3 + CloudFront; `CognitoStack` (`admin_create_user_only`); `KMSStack` (`ECC_SECG_P256K1`, `SIGN_VERIFY`, `kms:Sign` only to the `buyer-payment` role); `SecretsManagerStack` (`SELLER_ADDRESS`, facilitator key, CDP creds — never env/Git). |
| **Stale-route reconciliation (recorded)** | Plan 08 §2.5 / Plan 05 §D.1 name buyer routes `POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`. **No `/tasks` routes exist in landed code**: Plans 24/28 (PRs #15/#16) landed `POST /chat` + `PUT /settings` behind `CognitoAuthorizer` `verify_fn` injection. Plan 08 §2.2 itself flagged the contract choice (Plan 10 sessions vs tasks); Plan 24 froze chat. **This slice's API-Gateway surface matches the landed `/chat` + `/settings`; `/tasks` resources are not invented** (D1/D6 assert their absence). Amending Plan 08/05 prose is outside this slice (docs plans other than this one are not coder territory). |
| `apps/seller-api/src/seller_api/main.py` (READ-ONLY) | Module-level `app = create_app()` **exists** (last line). Env read: `SELLER_ADDRESS` (default zero address), `FACILITATOR_URL` (`HttpFacilitatorAdapter`, default = x402 lib's CDP URL). Routes: `GET /offers` free; `GET /agregador/cupons`, `POST /loja/cupons/aplicaveis`, `POST /entregas/cotacoes` paid x402. Depends on `shared-python` + `sim-data` (uv workspace path deps). |
| `apps/buyer-api/src/buyer_api/main.py` (READ-ONLY) | **No module-level app.** `create_app(*, verify_fn=None, settings_store=None, session_store=None, ledger=None, turn_runner REQUIRED, remaining_credits=1000)`; defaults are in-memory stores/ledger; auth fails closed (401) when `verify_fn=None`. Production `turn_runner` composition (sub-slice 4.4c-b) **not landed**. Env anywhere in buyer (grep-verified this session): only `signer.py` reads `X402_KMS_KEY_ID` and `SELLER_ADDRESS`; `paid.py` takes an injected `base_url` (no env). Per Plan 27, `DynamoLedger` defaults `table_name="task-ledger"` and env-reading in its constructor was explicitly **rejected** — env → table wiring belongs to the future composition root (D3). |
| `apps/web` (parallel session owns `apps/web/**` — disjoint; do not depend on its output) | Vite + React 18 placeholder `App.tsx` only; **no `dist/` build output exists** (verified); `package.json` build = `vite build`. |
| Docker / packaging | **No Dockerfile anywhere in `apps/**` or `infra/**`** (verified). Python apps depend on workspace path packages (`shared-python`, seller also `sim-data`) — runtime packaging is nontrivial and is deferred (§5), with the shim design proposed in D2. |
| Synth constraints (inherited, Plan 25 R5) | Env-agnostic stacks, no context/VPC lookups, no credentials → synth fully offline. Constructs that stage assets at synth (Docker builds, `Code.fromAsset` on missing dirs, `BucketDeployment` `Source.asset` on absent `apps/web/dist`, default-VPC lookups) break offline synth — D2/D4 audit every chosen construct for synth-time behavior. |
| Coder permissions (process note) | `.kilo/agent/gauntlet_coder.md` frontmatter denies `infra/**` at prompt level (Plan 15: per-path denies are not enforced on subagents; separation is via clean-context review + brief scoping). Recorded as risk R5; this spec does not edit `.kilo/**`. |

## 2. Decisions

### D1 — Stack decomposition: `Challenge2Stack` untouched; six new stacks

**`Challenge2Stack` stays byte-untouched — code and template.** Its
class in `infra/src/main.ts` is not edited, moved, or decomposed
(Plan 08's `DynamoDBStack` name is **not** adopted: renaming/re-homing
the tables would change the template file name and break Plan 25's
pinned facts). `main.ts` changes are additive only: new imports plus
instantiations after the existing `Challenge2Stack` line (QA verifies
by diff: no hunk touches the class). No new stack cross-references
`Challenge2Stack` outputs, so CDK adds no `Export` names to its
template — its synthesized template is identical to the Plan 25 shape
(D5 greps pin this).

New stacks (construct/stack IDs pinned; Plan 08 §2.5 names kept):

| Stack ID | Contents (synth-only shapes; runtime deferred per §5) |
|---|---|
| `SellerApiStack` | VPC + ECS cluster + Fargate task definition + Fargate service + ALB/listener. Image/env per D2/D3. Output: `SellerApiUrl`. |
| `BuyerApiStack` | VPC + ECS cluster + Fargate task definition + Fargate service + ALB/listener + HTTP API (API Gateway v2) with JWT authorizer on `POST /chat` and `PUT /settings`, integrated to the ALB listener. Output: `BuyerApiUrl`. |
| `WebStack` | S3 bucket + CloudFront distribution with Origin Access Control. Outputs: `WebsiteBucketName`, `DistributionDomainName`. |
| `CognitoStack` | User Pool (`selfSignUpEnabled: false` → `AllowAdminCreateUserOnly: true` in template; no public signup) + User Pool Client (`generateSecret: false`). Outputs: `UserPoolId`, `UserPoolClientId`. |
| `KmsStack` | Asymmetric key (`ECC_SECG_P256K1`, `SIGN_VERIFY`, rotation unset — rotation is invalid for asymmetric keys) + `buyer-payment` role (task-role trust `ecs-tasks.amazonaws.com`, physical `roleName: 'buyer-payment'`); key policy grants `kms:Sign` to that role only. Outputs: `KeyId`, `KeyArn`, `BuyerPaymentRoleArn`. Removal policy `RETAIN` explicit. |
| `SecretsManagerStack` | Three secrets, **no values**: `challenge2/seller-address`, `challenge2/facilitator-api-key`, `challenge2/cdp-credentials`. Outputs: `SellerAddressSecretArn`, `FacilitatorApiKeySecretArn`, `CdpCredentialsSecretArn` (ARNs/names only — never values). |

**Include-vs-defer call:** Cognito is **included** because the buyer
authorizer needs a real pool reference form that synths offline — an
imported fake ARN (`UserPool.fromUserPoolArn` with a placeholder
string) would be fake wiring of exactly the kind Plan 25 removed.
KMS and Secrets are **included** for the same reason: D3's env wiring
references their generated IDs/ARNs, and all three stacks are pure
lookup-free, asset-free constructs (D2 audit) that complete the Plan
08 §2.5 shape at zero synth risk.

Cross-stack references (synth-safe; deployment-order coupling recorded
as risk R6): `BuyerApiStack` → `CognitoStack` (pool ID/client ID for
the JWT authorizer), → `KmsStack` (`KeyId` env), → `SecretsManagerStack`
(`SELLER_ADDRESS` secret), → `SellerApiStack` (`SellerApiUrl` env);
`SellerApiStack` → `SecretsManagerStack` (`SELLER_ADDRESS` secret).
Stacks expose their constructs as public readonly props
(`CognitoStack.userPool`/`userPoolClient`, `KmsStack.key`/
`buyerPaymentRole`, `SellerApiStack.listener`/`apiUrl`, the three
`Secret` objects) consumed via typed stack props — no stringly-typed
imports.

Outputs carry no secret values and no live values: at synth every URL
is a CloudFormation intrinsic (`Fn::GetAtt` DNS name / API URL), which
is the honest synth form.

*Rejected alternatives:* decomposing `Challenge2Stack` into a
`DynamoDBStack` (breaks Plan 25 template pins — rejected); deferring
Cognito/KMS/Secrets with placeholder-string references (fake wiring —
rejected); creating `/tasks` routes per Plan 08 (contradicts landed
Plan 24 code — rejected, see §1 reconciliation).

### D2 — Compute form: ECS Fargate for both APIs; packaging deferred, shim proposed

Both APIs run as **ECS Fargate services behind an ALB** (Plan 05 §D.1
primary form for both; Plan 08 §2.5 primary). Pinned shape per API
stack: constructed `ec2.Vpc` (`natGateways: 0`, max 2 AZs, public
subnets only — see audit), cluster, task definition
(`cpu: 256`, `memoryLimitMiB: 512`, container name `seller-api` resp.
`buyer-api`, port `8080`), Fargate service (`desiredCount: 1`,
`assignPublicIp: true`), internet-facing ALB with an HTTP `:80`
listener forwarding to the service. ALB health-check tuning is
deferred with runtime (§5) — synth defaults only.

**Container image (synth placeholder, loud):**
`ecs.ContainerImage.fromRegistry('public.ecr.aws/amazonlinux/amazonlinux:2023-minimal')`
with an in-code comment pinning its status: *synth placeholder until
the infra-local Dockerfile lands (§5) — MUST NOT be deployed as the
application*. `fromRegistry` performs no lookup, no asset staging, and
no credentials at synth (the string is formatted into the template
verbatim). Wiring the real image is the packaging slice's job.

**Synth-safety audit (every construct used, per Plan 25 R5):**

| Construct | Synth-time behavior | Verdict |
|---|---|---|
| `ec2.Vpc` (constructed, not `Vpc.fromLookup`) | Pure template resources; no context lookup | Safe offline. `fromLookup` is **forbidden** (default-VPC lookup breaks offline synth — risk R3). |
| `ecs.ContainerImage.fromRegistry(...)` | No staging, no Docker, no lookup | Safe. `fromAsset`/`fromDockerfile` would stage a build context at synth — rejected this slice. |
| `ecs.FargateService` + ALB/listener on the constructed VPC | Template only | Safe. |
| `apigwv2.HttpApi` + `HttpJwtAuthorizer` (issuer from `Stack.of(pool).region` pseudo-parameter + cross-stack pool ID) | `Fn::ImportValue` placeholders | Safe offline. |
| `cognito.UserPool`/`UserPoolClient`, `kms.Key`/`iam.Role`, `secretsmanager.Secret` (no value) | Template only; secrets carry no `SecretString` | Safe; no secret material in any template. |
| `s3.Bucket` + `cloudfront.Distribution` + OAC | Template only; **no** `BucketDeployment`, **no** `Source.asset` | Safe (`apps/web/dist` absent — D4). |
| Lambda `Code.fromAsset`, asset bundling | Stages/copies or Docker-builds at synth | **Not used anywhere in this slice.** |

**Infra-local adapter shim — proposed (deferred files, §5):** when the
packaging slice lands, entrypoints live under `infra/runtime/` (never
`apps/**`), preserving each app's exact import semantics:

- `infra/runtime/seller-api/main.py`: `from seller_api.main import app`
  then serve that module-level object (`uvicorn` on `0.0.0.0:8080`).
  No factory call — the object already exists.
- `infra/runtime/buyer-api/main.py`: **cannot be completed today** —
  `create_app` requires `turn_runner`, whose production composition
  (4.4c-b) has not landed, and there is no module-level `app` to
  import. Proposed shape, blocked on 4.4c-b:
  `from buyer_api.main import create_app` + a composition root that
  builds the production `TurnRunner`, injects `verify_fn` (Cognito
  verification against the `CognitoStack` issuer/client from env),
  and passes `DynamoLedger(table_name=<env>)` explicitly (Plan 27:
  env reading stays in the composition root, never in the ledger
  constructor). Until 4.4c-b lands, the buyer runtime entrypoint does
  not exist and the placeholder image is the only honest form.
- Packaging (same deferred slice): Dockerfile(s) under
  `infra/runtime/<service>/` whose build context copies the uv
  workspace packages the apps import (`shared-python`, `sim-data` for
  seller) — no `apps/**` edits needed or permitted.

Fargate (not Lambda) is also what keeps this slice at **zero new
dependencies**: FastAPI runs under `uvicorn` in the container, so no
ASGI adapter (mangum) and no Python asset bundling are needed. All
CDK modules used (`aws-ec2`, `aws-ecs`, `aws-elasticloadbalancingv2`,
`aws-apigatewayv2`, `aws-apigatewayv2-integrations`, `aws-cognito`,
`aws-kms`, `aws-secretsmanager`, `aws-s3`, `aws-cloudfront`) ship
inside the pinned `aws-cdk-lib 2.279.0` monolith package; the coder
verifies module resolution at the §4 `npm install` + `tsc` step
(missing module = loud failure, never silent).

*Rejected alternatives:* Lambda + API Gateway for seller (Plan 08's
parenthetical) — requires `Code.fromAsset` bundling of the uv
workspace plus an ASGI adapter dependency, both synth-hostile or new
pins — rejected; real `fromAsset` Docker images this slice — needs
Dockerfiles (apps edits forbidden; packaging nontrivial) and stages
assets at synth — rejected; default-VPC lookup — breaks offline
synth — rejected.

### D3 — Env/config wiring (names only; no secret values anywhere)

Form rule: **public, code-defaulted config stays plain env or is
omitted; generated IDs cross stacks via `Fn::ImportValue`; secret
values enter only through container `secrets` (value-from-secret-ARN),
never as literal template strings.**

Seller container (`seller-api`):

| Env var | Form | Source / rationale |
|---|---|---|
| `SELLER_ADDRESS` | container **secret** (valueFrom `SellerAddressSecretArn`) | Code reads env `SELLER_ADDRESS`. Plan 05 §D.1 mandates the seller address live in Secrets Manager, "never in env vars" — **tension recorded**: the *name* is an env var, the *value* is injected from Secrets Manager at runtime, satisfying both Plan 05 and the landed code. The secret ships empty; an operator populates it before any deploy (risk R7). |
| `FACILITATOR_URL` | **omitted** | Code defaults to the x402 lib's CDP URL when unset. Infra hardcoding an external facilitator URL would invent a pin the code does not make. |

Buyer container (`buyer-api`):

| Env var | Form | Source / rationale |
|---|---|---|
| `X402_KMS_KEY_ID` | plain env ← `KmsStack` `KeyId` output (cross-stack) | Read by `signer.py` (default `""`). Real KMS use is deferred (§5); the wiring is present and honest. |
| `SELLER_ADDRESS` | container **secret** (same secret as seller) | Read by `signer.py`. Single source of truth, same as seller. |
| `TASK_LEDGER_TABLE` | plain env, literal `'task-ledger'` | **Future-wiring placeholder — read by nothing today.** `DynamoLedger` defaults to this exact literal (Plan 27); the 4.4c-b composition root will pass it explicitly. Literal (not cross-stack import) is deliberate: it preserves `Challenge2Stack`'s untouched template (D1) and matches the code default byte-for-byte. |
| `USER_SETTINGS_TABLE` | plain env, literal `'user-settings'` | **Future-wiring placeholder — read by nothing today.** Same rationale; physical name pinned by Plan 25 D1. |
| `SELLER_API_URL` | plain env ← `SellerApiStack` `SellerApiUrl` output (cross-stack) | **Future-wiring placeholder — read by nothing today.** `paid.py` takes an injected `base_url`; the 4.4c-b composition root will inject this value. |

Session/turn-runner/settings composition envs are **not** invented:
anything beyond the table above has no landed reader and no named
future owner in a plan (4.4c-b will name its own when it lands).

IAM wiring pinned at synth level: ECS **execution roles** get
`grantRead` on exactly the secrets their service consumes (seller:
seller-address; buyer: seller-address). Everything else (task-role
permissions, KMS-sign grants beyond the key policy in D1, Cognito
calls) is deferred to the packaging/composition slices (§5).

*Rejected alternatives:* plain-env `SELLER_ADDRESS` with a literal
address (violates Plan 05 §D.1; embeds a value in the template —
rejected); `FACILITATOR_URL` literal env (invents an external pin —
rejected); cross-stack imports of the DynamoDB table names (adds
`Export` names to the untouched `Challenge2Stack` template for zero
behavioral gain — rejected in favor of the pinned literals above);
per-stack duplicated secrets (two seller-address truths — rejected).

### D4 — Web hosting: S3 + CloudFront + OAC, no asset, no upload

`WebStack`: private S3 bucket (CDK default block-all public access;
`removalPolicy: DESTROY` — build output is regenerable; **no**
`autoDeleteObjects`, hence no custom-resource Lambda) + `Distribution`
with an S3 origin behind Origin Access Control, `defaultRootObject:
'index.html'`, viewer protocol `REDIRECT_TO_HTTPS`, and SPA fallback
error responses (`403` and `404` → `200 /index.html`). The synthesized
template must contain exactly one `AWS::CloudFront::OriginAccessControl`
and **no** bucket-deployment custom resource.

Upload is **explicitly deferred**: `BucketDeployment`/`Source.asset`
on `apps/web/dist` is rejected for this slice because `dist/` does not
exist and is owned by the parallel `apps/web` session (path-disjoint,
§1). When that session lands a build, a later wiring change adds the
deployment resource against the now-existing artifact — recorded in
§5, including the precondition.

*Rejected alternatives:* `BucketDeployment` with `Source.asset` now
(synth stages a missing directory — breaks the offline gate and
depends on parallel-session output — rejected); public S3 website
hosting (no OAC, weaker posture than Plan 08's CloudFront form —
rejected).

### D5 — Synth gate extension; Plan 25 pins unchanged

The existing gate is extended, not replaced: `npm run synth`
(`tsc && node dist/src/main.js`, Plan 25 D5) now instantiates all
seven stacks and writes seven templates under `infra/cdk.out/`.
`Challenge2Stack.template.json` keeps every Plan 25 §4 fact: exactly
4 `AWS::DynamoDB::Table`, the four physical names, `PAY_PER_REQUEST`
×4, `SeedProductCount=104`, `SeedCouponCount=10`, and the pinned
64-hex `SeedBundleSha256` value — byte-for-byte at the value level,
because the class and its inputs are untouched (D1) and nothing
cross-references its outputs. QA additionally checks the `main.ts`
diff is additive-only (§4).

New-template facts (grep-able, §4): per API stack exactly 1
`AWS::ECS::Cluster`, 1 `AWS::ECS::TaskDefinition`, 1 `AWS::ECS::Service`,
1 `AWS::ElasticLoadBalancingV2::LoadBalancer`, 1 listener; buyer
exactly 1 `AWS::ApiGatewayV2::Api`, 1 `AWS::ApiGatewayV2::Authorizer`,
2 `AWS::ApiGatewayV2::Route` (`/chat`, `/settings` present, `/tasks`
absent); web exactly 1 bucket, 1 distribution, 1 OAC, 0
bucket-deployment resources; Cognito exactly 1 user pool (with
`AllowAdminCreateUserOnly: true`) and 1 client; KMS exactly 1 key
with `ECC_SECG_P256K1` + `SIGN_VERIFY`; Secrets exactly 3 secrets and
0 `SecretString` occurrences (no values in template, ever). CDK-internal
resource counts (VPC internals, integration plumbing) are pinned by
the D6 tests at implementation time, not by §4 greps — the spec pins
what the spec creates; the tests pin what CDK derives.

*Rejected alternatives:* replacing the synth script with
`npx cdk synth` + pinned CLI/`cdk.json` (carried deferral from Plan
25 §5 — a later wiring slice; rejected here because it would change
the blessed gate mid-slice); asserting whole-template byte equality
for `Challenge2Stack` in §4 (no baseline artifact is checked in;
Plan 25's value-level greps + additive-diff review are the binary
pin — rejected as unverifiable).

### D6 — Tests: one new file, zero new dependencies

`infra/test/app-stacks.test.ts` (`node:test` + `node:assert/strict` +
`aws-cdk-lib/assertions` `Template.fromStack` — part of the pinned
`aws-cdk-lib`, no new deps). The test builds its own `App`, instantiates
all six new stacks with the same cross-stack wiring as `main.ts`
(imports stack modules only — never `main.ts`, which would synth to
disk; Plan 25 D5 precedent), and asserts binarily:

1. **Challenge2Stack untouched (contract):** no assertion needed in
   this file — covered by §4 greps + additive-diff review (D5). The
   existing `seed-mapping.test.ts` runs unmodified under `npm test`.
2. **Seller:** 1 each of Cluster/TaskDefinition/Service/LoadBalancer/
   Listener; container image is the pinned placeholder string;
   container `Secrets` contains `SELLER_ADDRESS` sourced from the
   secrets stack (valueFrom is an `Fn::ImportValue`/secret ref, never
   a literal); container `Environment` does **not** contain
   `SELLER_ADDRESS` or `FACILITATOR_URL`; output `SellerApiUrl`
   present.
3. **Buyer:** 1 each of Cluster/TaskDefinition/Service/LoadBalancer/
   HttpApi/Authorizer; exactly 2 Routes whose `RouteKey`s are
   `POST /chat` and `PUT /settings` (no `/tasks` substring anywhere
   in the template JSON); authorizer is a JWT authorizer referencing
   the Cognito stack (issuer-class intrinsic, no literal pool ARN);
   buyer env contains `X402_KMS_KEY_ID` (cross-stack ref),
   `TASK_LEDGER_TABLE` = `'task-ledger'`, `USER_SETTINGS_TABLE` =
   `'user-settings'`, `SELLER_API_URL` (cross-stack ref);
   `SELLER_ADDRESS` in container `Secrets`, not `Environment`; output
   `BuyerApiUrl` present.
4. **Web:** 1 Bucket, 1 Distribution, 1 OriginAccessControl; default
   root object `index.html`; 403/404 → 200 SPA error responses;
   **zero** `Custom::CDKBucketDeployment` resources; outputs
   `WebsiteBucketName` + `DistributionDomainName` present.
5. **Cognito:** 1 UserPool with `AllowAdminCreateUserOnly: true`;
   1 UserPoolClient with no secret; outputs `UserPoolId` +
   `UserPoolClientId` present.
6. **KMS:** 1 Key with `KeySpec: ECC_SECG_P256K1` and
   `KeyUsage: SIGN_VERIFY`; key policy grants `kms:Sign` to the
   `buyer-payment` role principal and to no other principal; role
   `roleName` = `'buyer-payment'`; outputs `KeyId`/`KeyArn`/
   `BuyerPaymentRoleArn` present.
7. **Secrets:** exactly 3 `AWS::SecretsManager::Secret` with the
   pinned `Name`s; **no** `SecretString` property on any of them; the
   three ARN outputs present.
8. **Cross-cutting:** no stack template contains a literal
   `SecretString`, a `/tasks` route, or a VPC-lookup context key
   (assert no `vpc-id`/`availability-zones` context references —
   constructed VPCs only).

Model-written tests supplement this spec; they are not a substitute
for §4's commands (ADR 0005 item 3).

**Scope guards (slice diff):** `infra/**` + this spec only.
READ-ONLY: `apps/**` entrypoints, `packages/**`. Forbidden:
`features/**` (no Gherkin delta; no ACC-001…066 maps to infra —
Plan 25 D6 statement carries), root configs (`pyproject.toml`,
`uv.lock`, `.gitignore`, `kilo.json`, `AGENTS.md`), `scripts/gates/**`,
`.kilo/**`, `docs/plans/**` other than this spec. No AWS deploy,
credentials, or secret values anywhere; network use is limited to
the one-time `cd infra && npm install`. Loop-back per Plan 15: 2
failed loops for the same cause → stop and escalate to the human;
thresholds are never renegotiated inside a loop.

## 3. File manifest (exact coder file list)

Create (all under `infra/**`):

| Path | Content |
|---|---|
| `infra/src/stacks/secrets.ts` | `SecretsManagerStack` (D1/D3): 3 valueless secrets, ARN outputs, public `Secret` props. |
| `infra/src/stacks/cognito.ts` | `CognitoStack` (D1): pool (`selfSignUpEnabled: false`) + client, ID outputs, public pool/client props. |
| `infra/src/stacks/kms.ts` | `KmsStack` (D1): ECC_SECG_P256K1/SIGN_VERIFY key + `buyer-payment` role + key policy, outputs. |
| `infra/src/stacks/seller-api.ts` | `SellerApiStack` (D1–D3): VPC/cluster/task/service/ALB, placeholder image with loud comment, `SELLER_ADDRESS` secret wiring, execution-role `grantRead`, `SellerApiUrl` output. |
| `infra/src/stacks/buyer-api.ts` | `BuyerApiStack` (D1–D3): VPC/cluster/task/service/ALB + HTTP API + JWT authorizer + `/chat`/`/settings` routes to ALB listener, D3 env table verbatim, `BuyerApiUrl` output. |
| `infra/src/stacks/web.ts` | `WebStack` (D4): bucket + distribution + OAC + SPA errors; no deployment resource. |
| `infra/test/app-stacks.test.ts` | D6 assertions (`node:test` + `Template.fromStack`). |

Modify:

| Path | Change |
|---|---|
| `infra/src/main.ts` | **Additive only:** stack-module imports + 6 instantiations (with prop wiring) after the existing `Challenge2Stack` instantiation. The `Challenge2Stack` class body and its instantiation line are byte-unchanged. |

Explicitly untouched: `infra/package.json` (scripts and pins verbatim;
**zero new dependencies** — Q3), `infra/tsconfig.json`,
`infra/src/seed/**`, `infra/test/seed-mapping.test.ts`,
`infra/scripts/**`, the `deploy` script.

Generated locally, ignored/untracked, **not** part of the diff:
`infra/package-lock.json`, `infra/node_modules/`, `infra/dist/`,
`infra/cdk.out/`. No other files. In particular: no `cdk.json`, no
Dockerfile, no `infra/runtime/**` shim files (proposed in D2, created
by the packaging slice), no `features/**` edit, no `apps/**` edit.

## 4. Acceptance / verification (binary exit)

All commands verbatim; every one must exit 0 (QA runs the same set
clean-context; divergence = loop back to the coder):

```bash
# from repo root (worktree):
cd infra && npm install          # one-time network use (D6 scope guard); node_modules absent pre-slice
npm test                         # seed-mapping (untouched) + app-stacks D6 assertions
npm run synth                    # exit 0; writes 7 templates to cdk.out/
# Plan 25 pins unchanged:
grep -c 'AWS::DynamoDB::Table' cdk.out/Challenge2Stack.template.json        # expect: 4
grep -c 'SeedBundleSha256' cdk.out/Challenge2Stack.template.json            # expect: >= 1 (Outputs)
grep -c 'SeedProductCount' cdk.out/Challenge2Stack.template.json            # expect: >= 1
# Seller:
grep -c 'AWS::ECS::TaskDefinition' cdk.out/SellerApiStack.template.json     # expect: 1
grep -c 'AWS::ElasticLoadBalancingV2::LoadBalancer' cdk.out/SellerApiStack.template.json  # expect: 1
grep -c 'amazonlinux:2023-minimal' cdk.out/SellerApiStack.template.json     # expect: >= 1 (synth placeholder image)
grep -c 'SELLER_ADDRESS' cdk.out/SellerApiStack.template.json               # expect: >= 1 (secret-sourced)
! grep -q 'FACILITATOR_URL' cdk.out/SellerApiStack.template.json            # expect: exit 0 (omitted; lib default)
# Buyer:
grep -c 'AWS::ApiGatewayV2::Api' cdk.out/BuyerApiStack.template.json        # expect: 1
grep -c 'AWS::ApiGatewayV2::Route' cdk.out/BuyerApiStack.template.json      # expect: 2
grep -c '/chat' cdk.out/BuyerApiStack.template.json                         # expect: >= 1
grep -c '/settings' cdk.out/BuyerApiStack.template.json                     # expect: >= 1
! grep -q '/tasks' cdk.out/BuyerApiStack.template.json                      # expect: exit 0 (stale-route reconciliation)
grep -c 'X402_KMS_KEY_ID' cdk.out/BuyerApiStack.template.json               # expect: >= 1
grep -c 'TASK_LEDGER_TABLE' cdk.out/BuyerApiStack.template.json             # expect: >= 1
grep -c 'USER_SETTINGS_TABLE' cdk.out/BuyerApiStack.template.json           # expect: >= 1
grep -c 'SELLER_API_URL' cdk.out/BuyerApiStack.template.json                # expect: >= 1
# Web:
grep -c 'AWS::S3::Bucket' cdk.out/WebStack.template.json                    # expect: 1
grep -c 'AWS::CloudFront::Distribution' cdk.out/WebStack.template.json      # expect: 1
grep -c 'AWS::CloudFront::OriginAccessControl' cdk.out/WebStack.template.json  # expect: 1
! grep -q 'CDKBucketDeployment' cdk.out/WebStack.template.json              # expect: exit 0 (no asset staging)
# Cognito / KMS / Secrets:
grep -c 'AWS::Cognito::UserPool' cdk.out/CognitoStack.template.json         # expect: 1
grep -c 'AllowAdminCreateUserOnly' cdk.out/CognitoStack.template.json       # expect: >= 1
grep -c 'AWS::KMS::Key' cdk.out/KmsStack.template.json                      # expect: 1
grep -c 'ECC_SECG_P256K1' cdk.out/KmsStack.template.json                     # expect: >= 1
grep -c 'SIGN_VERIFY' cdk.out/KmsStack.template.json                        # expect: >= 1
grep -c 'AWS::SecretsManager::Secret' cdk.out/SecretsManagerStack.template.json  # expect: 3
! grep -q 'SecretString' cdk.out/SecretsManagerStack.template.json          # expect: exit 0 (no secret values)
# No secret values in ANY new template:
! grep -q 'SecretString' cdk.out/SellerApiStack.template.json cdk.out/BuyerApiStack.template.json cdk.out/WebStack.template.json
cd ..                          # back to repo root
./scripts/gates/test.sh        # repo gate: PASS
git diff --stat                # QA: infra/** + docs/plans/31 only; main.ts additive-only
```

Additionally at QA: `./scripts/gates/check.sh` must show **no new
failures vs the pre-slice baseline** recorded at slice start (this
slice adds no Python surface; any new failure is a bounce).

Expected template facts (QA greps, not just eyeballs): §4 above, plus
per D5. The `Challenge2Stack` template must additionally still contain
the four physical table names and `"BillingMode": "PAY_PER_REQUEST"`
×4 (Plan 25 §4 verbatim checks remain in force).

## 5. Out of scope and deferred wiring (explicit)

1. **Real deployment (later slice):** pinned `aws-cdk` CLI +
   `cdk.json` replacing/augmenting the synth script, `cdk bootstrap`,
   manual `cdk deploy` by a human operator (Plan 05 §D.2 — never CI).
   The untouched `deploy` npm script belongs to that future. **The
   placeholder container image (D2) must never be deployed as the
   application** — deploying before the packaging slice yields an ALB
   fronting a stock OS image.
2. **Runtime packaging (later slice):** infra-local Dockerfiles +
   `infra/runtime/**` entrypoint shims per D2's proposed design
   (seller module-level `app`; buyer factory behind the 4.4c-b
   composition root), uv-workspace copying, ALB health-check tuning.
   No ASGI adapter dependency is anticipated (uvicorn in-container).
3. **Buyer composition root (sub-slice 4.4c-b, already planned):**
   production `turn_runner`, Cognito `verify_fn` construction against
   the `CognitoStack` issuer/client, `DynamoLedger`/`DynamoSettings`
   wiring consuming D3's `TASK_LEDGER_TABLE`/`USER_SETTINGS_TABLE`
   literals, `SELLER_API_URL` injection into `paid.py`. The envs exist
   as named placeholders; nothing reads them today (D3 honesty note).
4. **KMS signer wiring:** `signer.py` actual KMS client use + buyers'
   task-role permissions beyond the D1 key policy (which already
   restricts `kms:Sign` to the `buyer-payment` role). The role exists;
   no service assumes it yet.
5. **Cognito consumption:** user creation (`bootstrap_cognito.py`,
   Plan 08 §2.6), web Hosted UI wiring (Plan 05 §D.1), token flows for
   the web client — all later slices. This slice creates the pool and
   client shapes only.
6. **Secret population (operator step, pre-deploy precondition):**
   `challenge2/seller-address`, `challenge2/facilitator-api-key`, and
   `challenge2/cdp-credentials` ship empty. The facilitator key and
   CDP credentials have **no consumer in landed code today** (seller
   reads only `FACILITATOR_URL`, omitted per D3 — the x402 lib owns
   facilitator auth config); wiring them is later work. Deploying
   with `seller-address` unpopulated would run the stack on the
   code's zero-address default — fail-visible in review, broken in
   production; recorded here so the deploy slice gates on it.
7. **Web content upload:** `BucketDeployment` against `apps/web/dist`
   once the parallel `apps/web` session lands a build (precondition:
   the directory exists and is owned by a landed build, not staged by
   this slice).
8. **Real seeding:** Plan 25 §5.5 unchanged (write mode after deploy).
9. **Lockfile:** committing `package-lock.json` requires a root
   `.gitignore` change — coordinator/human territory (Plan 25 §5.6
   carried).
10. **`/tasks` surface:** permanently superseded by landed
    `/chat` + `/settings` (§1 reconciliation). Reviving it requires a
    new buyer contract + new spec, not an infra edit.

## 6. Risks

- **R1 — Asset-staging trap (mitigated by design):** every construct
  in D2's audit avoids synth-time staging; the one-slice failure mode
  that remains is a coder reaching for `fromAsset`/`BucketDeployment`
  out of habit. §4's negative greps (`CDKBucketDeployment`, offline
  exit 0 with no `apps/web/dist`) catch it binarily.
- **R2 — Placeholder image mistaken for the app:** the D2 registry
  image synths a complete-looking Fargate service. Mitigated by the
  loud in-code comment, this spec's §5.1, and the manual-only deploy
  rule (no CI deploys). Residual risk accepted for a synth-only slice;
  the packaging slice replaces the string, and D6 pins the exact
  placeholder so any silent swap is visible in review.
- **R3 — VPC lookup trap:** `Vpc.fromLookup(...)` (the CDK default
  snippet) needs context/AWS calls and breaks offline synth. D2 pins
  constructed VPCs; D6.8 asserts no lookup context keys in templates.
- **R4 — Buyer has no app object:** the buyer runtime entrypoint is
  structurally blocked on 4.4c-b's `turn_runner` composition (D2).
  This slice synths the buyer *shape* honestly rather than inventing
  a fake factory call in infra. If 4.4c-b slips, the buyer stack
  remains undeployable-by-design — the spec says so in §5.3 instead
  of hiding it.
- **R5 — Coder `infra/**` prompt-level deny (process):** the coder
  agent's frontmatter denies `infra/**`, but per-path denies are not
  enforced on subagents (Plan 15); the brief scopes the coder to this
  slice's manifest and QA reviews clean-context. Recorded so nobody
  mistakes the deny for a hard gate — and nobody "fixes" it by editing
  `.kilo/**` inside this slice.
- **R6 — Cross-stack coupling:** buyer depends on Cognito/KMS/Secrets/
  seller exports; seller depends on Secrets. Synth is unaffected;
  deploys must respect the dependency order CDK computes. Acceptable
  and standard; recorded because Plan 25's single-stack shape had no
  such coupling.
- **R7 — Unpopulated secrets:** see §5.6. The zero-address code
  default makes an unpopulated deploy fail *expensively* (payments
  directed at the zero address) rather than loudly. The deploy slice
  must gate on secret population; this slice only records the trap.
- **R8 — Parallel `apps/web` session:** owns `apps/web/**`; this
  slice neither reads its output nor touches its files (D4). If it
  lands mid-slice, nothing here changes — `dist/` appearing does not
  alter any pinned fact.
- **R9 — Transitive float:** exact pins cover direct deps; transitive
  resolution floats until a lockfile commits (Plan 25 R2 carried).
  CDK-internal template shapes (VPC internals) are pinned by D6 tests
  at the exact `aws-cdk-lib 2.279.0` pin; a future bump re-pins
  deliberately.

## 7. Open questions for the human gate

Recommendation first on each; approving the spec = approving D1–D6 as
written (human freeze act, ADR 0005 item 3).

- **Q1 — Adopt D1–D6 as recommended?** Including: `Challenge2Stack`
  byte-untouched (additive-only `main.ts`); six new stacks with
  Cognito/KMS/Secrets **included** synth-only (not deferred); ECS
  Fargate + ALB for both APIs with the `fromRegistry` placeholder
  image and packaging/shims deferred (§5.1–5.2); D3's env table with
  its three honestly-labeled future-wiring placeholders; no Gherkin
  delta (QA verdict on §4). *Recommend: approve as written.*
  Alternative: defer Cognito/KMS/Secrets to a later slice and ship
  three stacks — smaller diff, but the buyer authorizer then needs a
  fake pool reference or an auth-less HTTP API, both worse than the
  included synth-only stacks.
- **Q2 — Buyer auth surface now, or ALB-only?** *Recommend: as D1/D3 —
  HTTP API + JWT authorizer on `POST /chat` + `PUT /settings` now*,
  wired to the real `CognitoStack` pool (synth-complete Plan 08 §2.5
  shape; the API Gateway is the stated home of the Cognito authorizer
  in both Plan 05 §D.1 and Plan 08 §2.5). The `verify_fn` consumption
  of that pool stays deferred to 4.4c-b (§5.3) — infra presenting the
  authorizer does not pretend the app verifies tokens through it yet.
  Alternative: ALB-only buyer this slice, API Gateway deferred —
  leaves the authorizer entirely absent from the synthesized shape
  and re-opens §2.5.
- **Q3 — Zero new dependencies confirmed?** *Recommend: yes* — every
  module used ships in the pinned `aws-cdk-lib 2.279.0`; Fargate +
  in-container uvicorn (deferred packaging) needs no mangum/ASGI
  adapter and no new Python pins; tests use `node:test` +
  `aws-cdk-lib/assertions` only. `infra/package.json` is therefore
  untouched by this slice. Alternative: approve a named new pin
  (e.g. a Lambda ASGI adapter) only if the human prefers the Lambda
  compute form over D2's Fargate — which would also reopen Q1's
  compute choice.
