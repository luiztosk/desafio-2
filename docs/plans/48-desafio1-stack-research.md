# 48 — Desafio-1 stack research: inventory and map onto desafio-2 deploy (research-only)

> **Status: RESEARCH COMPLETE 2026-12-12 — read-only inventory of the
> human's Desafio-1 delivery, mapped onto desafio-2's pending AWS deploy.
> No implementation, no AWS calls, no code copied.** This document is the
> deliverable; it authorizes nothing by itself. Every deploy step in §4
> is an outline for the human's evening session, with human-decision
> points flagged `[HUMAN]`.
> Authority: ADR 0005 (pinned gates are the only truth; a model summary
> never replaces gate output — this doc claims no gate), Plan 31 (app
> stacks, synth-only), Plan 25 (seeding stack), Plan 36 (local stack).
> Provenance: `gauntlet_main`, research-only slice 2026-12-12;
> reference `luiztosk/scholarship-fde-agentic-payments-challenges`
> branch `fellow/luiz-henrique-desafio-1` @ `28ff96e` (2026-11-17),
> path `Desafio-1/luiz-henrique/`, fetched read-only via `gh api` tree
> + shallow sparse clone into worktree-local scratch `.ref-desafio1/`
> (deleted before delivery; nothing committed from the reference).

**Headline finding.** Desafio-1 has **no frontend hosting at all** — no
S3 site bucket, no CloudFront, no OAC, no Amplify Hosting — because the
Desafio-1 account carried an SCP blocking S3/CloudFront/OAC creation
(`docs/STACK.md:5-7`, `README.md:147-149`, `docs/REQUISITOS-PDF-E-AUDITORIA.md:73`).
The frontend ran locally (`http://localhost:3000`) against a deployed
backend. Desafio-2 is the inverse: its `WebStack` (S3 + CloudFront + OAC)
already synths cleanly (Plan 31 D4) but nothing is uploaded to it. So
for tonight's "probably CloudFront this round" deploy, desafio-2 is
*ahead* of the reference on hosting shape and *behind* it on everything
that makes a deploy real (pinned CLI, `cdk.json`, bootstrap, images,
secrets populated, deployment wiring). The reuse value of Desafio-1 is
its operator workflow (creds script, diff-then-deploy, check scripts,
destroy cleanup, cost discipline), not its hosting constructs — there
are none to reuse.

## 1. Desafio-1 inventory (evidence-based, file anchors in the reference)

All anchors are `Desafio-1/luiz-henrique/…` paths in the reference repo.

### 1.1 CDK app entrypoint and stack list

- **Entrypoint:** `infra/bin/desafio-1.ts` — loads `.env` via
  `infra/lib/env.ts` (`loadEnv()`, nearest `.env` walking up, `ENV_FILE`
  override), then instantiates one stack:
  `new Desafio1Stack(app, 'Desafio1Stack', { stackPrefix: 'luiz-henrique', env: { account: process.env.CDK_DEFAULT_ACCOUNT, region: 'us-east-1' } })`
  (`infra/bin/desafio-1.ts:14-21` — verified). Region is **hardcoded** `us-east-1`;
  account comes from the CDK default env (i.e. the active profile's
  account). No 12-digit account literal anywhere in `infra/lib` (grep-verified).
- **One CloudFormation stack, four nested Constructs** (not separate
  stacks): `infra/lib/desafio-1-stack.ts` composes `DatabaseStack`
  (5 DynamoDB tables), `ToolsStack` (3 Lambdas), `AgentStack`
  (AgentCore Runtime + ECR image), `ApiStack` (Cognito + API Gateway
  REST + WebSocket + 2 Lambdas), plus 8 `AwsCustomResource` catalog-seed
  items and 7 outputs (`ApiUrl`, `WebSocketUrl`, `CognitoUserPoolId`,
  `CognitoUserPoolClientId`, `AgentRuntimeArn`, `UsuariosTableName`,
  `EcrRepositoryUri`).
- **CDK config:** pinned CLI + lib both `2.160.0` (`infra/package.json`
  devDeps `aws-cdk: 2.160.0`, deps `aws-cdk-lib: 2.160.0`;
  `typescript ~5.5.0`, `tsx ^4.23.0`). Two `cdk.json` files (repo-root
  wrapper `cd infra && npx tsc && npx tsx bin/desafio-1.ts`; inner
  `infra/cdk.json` `npx tsc && npx tsx bin/desafio-1.ts`) — the
  classic `cdk init` layout. Synth: `cdk synth`; test: `jest`
  (`infra/test/desafio-1.test.ts`).
- **No `cdk bootstrap` mention** anywhere in README/docs/scripts
  (grep-verified) — bootstrap is assumed pre-done in the account. This
  is an assumption to verify tonight, not a step Desafio-1 documents.

### 1.2 Compute pattern

| Layer | Pattern | Anchor |
|---|---|---|
| Agent | **Bedrock AgentCore Runtime** (container, ARM64) running Strands + `BedrockModel`; runtime created via `CustomResource` provider Lambda calling the AgentCore control-plane SDK (`CreateAgentRuntime`/`Update`/`Delete`), because CloudFormation had no `AWS::BedrockAgentCore::AgentRuntime` resource | `infra/lib/agent-stack.ts`, `infra/lambda/agent-runtime/index.ts` |
| Agent image | `ecrAssets.DockerImageAsset` (CDK builds + pushes to ECR at deploy), `Platform.LINUX_ARM64`, directory `agent/` | `infra/lib/agent-stack.ts` (`AgentImage`) |
| Chat API | Lambda `NodejsFunction` (Node 20, 256 MB, 2 min) invoking the AgentCore runtime; entry `api/index.ts` | `infra/lib/api-stack.ts` (`ChatFn`) |
| Tools | 3 × Lambda `NodejsFunction` (Node 20): `listar_catalogo`, `registrar_intencao`, `realizar_compra`; entries `tools/<name>/index.ts` | `infra/lib/tools-stack.ts` |
| WebSocket | Lambda `NodejsFunction` + API Gateway WebSocket API (`$connect`/`$disconnect`/`$default`), stage `prod`, `autoDeploy: true`; noted **partial** (`$default` returns Internal server error) | `infra/lib/api-stack.ts` (`WebSocketFn`), `api/websocket/index.ts` |
| Frontend | Next.js 15 dev server locally on `:3000` — **not deployed** | `frontend/package.json`, `docs/STACK.md:53` |

There is **no ECS, no EC2, no ALB, no VPC, no NAT Gateway** anywhere
(`docs/STACK.md:53-54` states this explicitly; grep confirms zero
`aws-ecs`/`aws-ec2`/`ElasticLoadBalancing` imports in `infra/lib`).
The whole backend is serverless/API-managed: Lambda + API Gateway +
AgentCore + DynamoDB + Cognito.

### 1.3 Container build

- Single Dockerfile: `agent/Dockerfile` — multi-stage `node:20-slim`
  (builder `npm ci` + `tsc`; runtime `npm ci --omit=dev`, copy built
  `index.js`, `PORT=8080`, `CMD ["node","index.js"]`).
- Build is **CDK-driven**: `DockerImageAsset` builds for `LINUX_ARM64`
  during `cdk deploy` (requires Docker running locally — README
  prerequisite `README.md:124`). There is no separate ECR-push script
  and no CI. Agent deps: `bedrock-agentcore`, `@strands-agents/sdk`,
  `@aws-sdk/client-lambda`, `zod` (`agent/package.json`).

### 1.4 Frontend hosting — none (the gap this research was hunting)

- **No `FrontendStack`, no S3 website bucket, no CloudFront
  distribution, no OAC, no Amplify Hosting** — grep over
  `infra/` + `frontend/` for `CloudFront|Distribution|BucketDeployment|
  S3Bucket|AmplifyHosting|FrontendStack` returns exactly one hit: the
  comment in `desafio-1-stack.ts:48-49` ("local:3000 in development;
  S3+CloudFront in the future"). `docs/STACK.md:53` confirms: "Não
  existem neste repositório: `FrontendStack`, S3 de site, CloudFront,
  OAC, VPC, NAT Gateway, Amplify Hosting ou streaming."
- **Why:** the Desafio-1 account had an **SCP blocking
  S3/CloudFront/OAC** (`README.md:147-149`: "A conta tem SCP que
  bloqueia esses recursos"; `docs/OPERATIONS.md:28`; audit §5). The
  deviation was recorded, not worked around.
- **What the frontend actually is:** Next.js App Router static export
  (`frontend/next.config.js`: `output: 'export'`) — an exportable
  static site that *could* go behind CloudFront with no code change,
  plus Amplify Auth (`@aws-amplify/ui-react` `Authenticator`,
  `hideSignUp`). Config is runtime-fetched public JSON:
  `frontend/app/page.tsx:31` `fetch('/config.json')` →
  `{apiUrl, userPoolId, userPoolClientId, region}` — values are public
  identifiers (API URL, pool/client IDs), committed in
  `frontend/public/config.json` and regenerable from
  `cdk-outputs.json` by `scripts/dev-frontend-local.sh`. This
  `config.json` pattern is the one genuinely reusable hosting-adjacent
  idea (see §3).
- **CORS is pinned to the local origin:** `frontendUrl =
  'http://localhost:3000'` hardcoded in `desafio-1-stack.ts:49`,
  propagated to API Gateway CORS preflight + gateway responses and to
  the chat Lambda env (`FRONTEND_URL`). Moving to a CloudFront domain
  would require changing this one constant (plus custom-domain/ACM
  decisions) — recorded as the known single-point change.

### 1.5 API routing

- **API Gateway REST** (`apigw.RestApi`, stage `prod`): `POST /chat`
  and `GET /conversas`, both behind `CognitoUserPoolsAuthorizer`
  (`AuthorizationType.COGNITO`, identity source
  `method.request.header.Authorization`) (`infra/lib/api-stack.ts`).
  CORS: preflight + explicit gateway responses for
  Unauthorized/AccessDenied/Default4XX/Default5XX (error responses
  otherwise lose CORS headers — a detail worth copying).
- **API Gateway WebSocket** (v2): `$connect`/`$disconnect`/`$default`
  → WebSocket Lambda; token in query string, validated by the Lambda
  against the pool. Partial in practice (`$default` fails).
- **No CloudFront in front of the API, no ALB, no custom domain.**
  Browser → API Gateway directly. No WAF, no ACM, no Route 53.

### 1.6 Auth

- **Cognito User Pool** (`<prefix>users`), `selfSignUpEnabled: false`
  (admin-create only → `AllowAdminCreateUserOnly`), email sign-in
  alias, auto-verify email, custom invitation email template
  (`infra/lib/api-stack.ts`). Client: `USER_PASSWORD_AUTH` +
  `USER_SRP_AUTH`, **`generateSecret: false`**.
- **No Cognito domain / Hosted UI in CDK** — the frontend uses Amplify
  `Authenticator` with the pool client directly. Users are created
  **outside CDK** by scripts reading `.env` (`TEST_EMAIL`/`TEST_PASSWORD`):
  `scripts/create-test-user.sh` (test user + initial balance row) and
  `scripts/invite-user.sh` (instructor invite, `RESEND` if exists).
  The password never enters the synthesized template (deploy-findings
  P3 note) — the pattern desafio-2's Plan 31 §5.5 already prescribes.

### 1.7 Data

- **5 DynamoDB tables, all `PAY_PER_REQUEST`, all `RemovalPolicy.DESTROY`**
  (`infra/lib/database-stack.ts`), prefixed `luiz-henrique-`:
  `usuarios` (pk `usuario_id`), `conversas` (pk `conversa_id`,
  sk `usuario_id`, GSI `usuario_id-index`), `intencoes` (pk
  `intencao_id`, GSI on `usuario_id`/`status`), `catalogo` (pk `id`),
  `conexoes` (pk `connection_id`, TTL `expira_em`). Seeding: 8 catalog
  items via `AwsCustomResource` `putItem` at deploy
  (`desafio-1-stack.ts:62-79`) — idempotent on re-deploy.
- **No S3 data bucket, no other stores.** Encryption: CDK/DynamoDB
  defaults (no explicit `TableEncryption` pin; no PITR except default
  off on `usuarios`).

### 1.8 Secrets — none managed by infra; env-file discipline instead

- **No Secrets Manager, no SSM Parameter Store, no KMS key** in
  Desafio-1 (grep-verified: zero `aws-secretsmanager`/`aws-ssm`/`aws-kms`
  imports). Configuration lives in a gitignored `.env`
  (`.env.example` committed with placeholders only): `AWS_PROFILE`,
  `AWS_REGION`, `BEDROCK_MODEL_ID`, `TEST_EMAIL`, `TEST_PASSWORD`
  (names only here; values never in repo). CDK reads `.env` at synth
  via `env.ts` and bakes *non-secret* values (model ID, table names,
  `LIMITE_INICIAL_CENTAVOS=50000`) into Lambda env.
- **Secret-safety audit (this research, names/patterns only):** tree-wide
  grep for live-shaped secrets (`AKIA…`/`ASIA…`, `BEGIN … PRIVATE KEY`,
  literal `"password": "…"`) over the sparse clone returned **zero
  hits**. One historical finding is documented *by the reference
  itself* (`docs/archive/deploy-findings.md` §Secrets audit): a
  Cognito test-user password was once committed in
  `tests/postman-collection.json` (commit `d62e14e`) and an older
  variant in `.env.example` (`f00f725`); it was removed from tracked
  files, rotated in Cognito, and remains only in git history (not
  rewritten). Current tree: `tests/postman-collection.json` references
  the password by description only ("defined in the local environment
  from `TEST_PASSWORD` in `.env`"); `.env.example` carries
  `TEST_PASSWORD=<user password>` placeholder. **No apparent live
  secret values in the current reference tree** — reported per brief
  as file:line redacted: none found; the historical incident is
  cited by commit ID from the reference's own audit doc.
- `frontend/public/config.json` (committed) contains only public
  identifiers (API URL, pool ID, client ID, region) — the reference
  explicitly classifies these as non-secret (`docs/OPERATIONS.md`,
  `README.md:107`). desafio-2 should treat its own CfnOutputs the same
  way (pool IDs/client IDs are already outputs in `CognitoStack`).

### 1.9 Observability — CDK defaults + operator scripts, no explicit constructs

- **No explicit log groups, retention, access logging, or tracing** in
  CDK (grep for `LogGroup|retention|accessLog|XRay` in `infra/lib`:
  zero hits). Lambda/AgentCore use service-default CloudWatch Logs;
  runtime role carries `AWSLambdaBasicExecutionRole`.
- Operator visibility is script-based: `scripts/check-logs.sh`
  (lists `/aws/bedrock-agentcore/*` and `/aws/lambda/luiz-henrique-*`
  groups, recent streams + last-24h events), `scripts/check-model.sh`
  (reads `cdk-outputs.json`, calls `get-agent-runtime`, prints status +
  `BEDROCK_MODEL_ID` — control-plane read, **zero Bedrock cost**).
- Known operational gotcha recorded: the AgentCore log group is
  `/aws/bedrock-agentcore/runtimes/<id>-DEFAULT` and is undiscoverable
  from the console link; `check:model` supplies the live ID.

### 1.10 Deploy workflow (scripts/CI/manual)

- **No CI/CD at all** — no `.github/` in the delivery path (verified:
  `ls .github` absent; no `*.yml` workflows). Deploy is manual,
  operator-run, from the repo root:
  ```bash
  aws sso login --profile desafio-1
  eval "$(bash scripts/aws-creds.sh)"        # SSO session -> exported env keys
  npm run diff                                # review before applying
  npm run deploy:api-agent                    # cdk deploy --require-approval never --outputs-file cdk-outputs.json
  ```
  (`package.json` root scripts; `scripts/aws-creds.sh` wraps
  `aws configure export-credentials --format env` for the `desafio-1`
  IAM Identity Center profile — needed because the JS SDK does not
  resolve the new `login_session` profile on its own.)
- **Prerequisites (README §2.2.1):** AWS CLI v2 + SSO profile `desafio-1`,
  Node 20+, **Docker running** (CDK builds the ARM64 agent image),
  permissions to create the stack's resource types.
- **Post-deploy:** `npm run check:model` (confirm live model, no cost),
  `npm run check:logs`, `npm run test:agent` (integration against the
  deployed stack: 401, balance, idempotency, `GET /conversas`).
- **Destroy:** `npm run destroy` = `cdk destroy --force` +
  `scripts/destroy-cleanup.sh` removing known orphans (log groups, IAM
  roles, API Gateway resources, `$LATEST` versions) — because a plain
  CDK destroy does not clean the custom-resource-created AgentCore
  runtime's leftovers. Explicit warning: never destroy unreviewed in a
  shared fellow account (prefix-filtered cleanup).
- **Frontend local run** (evaluation path): `cd frontend && npm install
  && npm run dev` on port 3000; `scripts/dev-frontend-local.sh`
  regenerates `public/config.json` from `cdk-outputs.json` first.

### 1.11 Regions/accounts assumptions and cost notes

- **Region `us-east-1` everywhere**, hardcoded in `bin/desafio-1.ts`,
  `scripts/aws-creds.sh`, AgentCore/Bedrock ARN literals in
  `agent-stack.ts` (model regions list `us-east-1/2`, `us-west-2` for
  global inference profiles). Account = `CDK_DEFAULT_ACCOUNT` (active
  SSO profile); account ID values were scrubbed from tracked files and
  history (deploy-findings §8) — a good precedent: desafio-2's pinned
  table names/secrets are account-free by construction already.
- **Cost discipline is documented, not automated:** account budget
  **US$20** (≈US$5 spent at last review, `docs/OPERATIONS.md:3`);
  serverless-only footprint (no VPC/NAT/ALB hourly charges — the
  explicit reason VPC-class resources are banned in AGENTS.md §2);
  `cdk diff` is the cost gate ("if CloudFront/NAT/VPC appears, stop");
  ECR old image versions accumulate (noted); Bedrock cost avoided by
  using control-plane reads for verification. No AWS Budgets alarm is
  recorded as created in-repo (audit §3: "🟡 budget mentioned; no
  record of alarm created").

## 2. Desafio-2 current infra state (for the map)

Verified this session in this worktree (`main` @ `d3bcab6` base):

| Piece | State | Anchor |
|---|---|---|
| Entrypoint | `infra/src/main.ts` instantiates 7 stacks: `Challenge2Stack` (4 DynamoDB tables, byte-untouched since Plan 25) + `SecretsManagerStack` + `CognitoStack` + `KmsStack` + `SellerApiStack` + `BuyerApiStack` + `WebStack`. **No `cdk.json`, no pinned `aws-cdk` CLI dep** — synth is `tsc && node dist/src/main.js` via `aws-cdk-lib` only (`infra/package.json`); machine-global CLI is `2.1148.0`, skewed vs lib `2.279.0` (Plan 25 §1). | `infra/src/main.ts`, `infra/package.json` |
| Data stack | `Challenge2Stack`: `task-ledger` (RETAIN), `user-settings` (RETAIN), `product-catalog`/`coupons` (DESTROY), all `PAY_PER_REQUEST`, AWS-managed encryption; outputs incl. `SeedBundleSha256` pin; seed script `--dry-run` exercised, write mode dormant (operator-run post-deploy). | `infra/src/main.ts:19-67`, Plan 25 D1/D4 |
| App stacks | `SellerApiStack`/`BuyerApiStack` = ECS Fargate (`cpu 256`/`512 MiB`, `desiredCount 1`, internet-facing ALB `:80`) on **constructed public-only VPCs** (`natGateways: 0`, ≤2 AZs — no VPC lookup, offline-synth safe). Buyer adds HTTP API (API GW v2) + JWT authorizer (`POST /chat`, `PUT /settings`) → ALB VPC link, wired to the real `CognitoStack` pool. `CognitoStack`: pool (`AllowAdminCreateUserOnly`), client `generateSecret: false`. `KmsStack`: `ECC_SECG_P256K1`/`SIGN_VERIFY` key + `buyer-payment` role (`kms:Sign` only). `SecretsManagerStack`: 3 valueless secrets (`challenge2/seller-address`, `challenge2/facilitator-api-key`, `challenge2/cdp-credentials`), zero `SecretString` in templates. | `infra/src/stacks/*.ts`, Plan 31 D1–D4 |
| Container image | **Synth placeholder only:** `ecs.ContainerImage.fromRegistry('public.ecr.aws/amazonlinux/amazonlinux:2023-minimal')` with a loud MUST-NOT-DEPLOY comment. No Dockerfile under `apps/**` or `infra/src/**`; `infra/runtime/` shims do not exist yet (Plan 31 D2 proposed, §5.2 deferred). | `infra/src/stacks/fargate-api.ts:52-58` |
| Web hosting | `WebStack`: private S3 bucket (`DESTROY`, no `autoDeleteObjects`) + CloudFront `Distribution` with **OAC** (`S3BucketOrigin.withOriginAccessControl`), `defaultRootObject: index.html`, HTTPS redirect, SPA fallback (403/404 → 200 `/index.html`). **No `BucketDeployment`, no upload** — `apps/web/dist` did not exist at Plan 31 time and upload was deferred (§5.7). Outputs: `WebsiteBucketName`, `DistributionDomainName`. | `infra/src/stacks/web.ts`, Plan 31 D4 |
| Local stack | `infra/local/docker-compose.yml` (Plan 36, landed): DynamoDB Local + seller/buyer/web + one-shot `init` (create tables + seed via compiled mapping/snapshot, explicit endpoint). Local Dockerfiles (`Dockerfile.seller/buyer/web/init`) exist **for local only** — they must not be copied into a production image (fakes inside). | `infra/local/`, Plan 36 |
| Web app | Vite 5 + React 18 (`apps/web`); `npm run build` = `vite build`; dev/preview proxy `/buyer-api/*` → buyer target (default `http://localhost:8000`, `VITE_BUYER_API_TARGET`) stripping the prefix. No committed `dist/`. Cognito JS SDK already a web dependency (`amazon-cognito-identity-js`). | `apps/web/vite.config.ts`, `apps/web/package.json` |
| Env/secrets | `.env.example` (names only): `AWS_REGION=us-east-1`, `COGNITO_*`, `SELLER_ADDRESS`, `X402_KMS_KEY_ID`, `DYNAMODB_*_TABLE`, `SELLER_API_BASE_URL`, `STRANDS_MODEL`, plus Plan 36 local section and Plan 40/42 facilitator/CDP names. Container wiring (Plan 31 D3): `SELLER_ADDRESS` via container `secrets` (valueFrom secret ARN, never literal env); `X402_KMS_KEY_ID` plain env ← KMS output; `TASK_LEDGER_TABLE`/`USER_SETTINGS_TABLE` literals; `SELLER_API_URL`← seller output. Secrets ship **empty** — operator populates before deploy (Plan 31 §5.6/R7). | `.env.example`, Plan 31 D3 |

## 3. Map: reuse vs new for tonight's desafio-2 deploy

### 3.1 Reuse directly from the Desafio-1 pattern (workflow, not constructs)

1. **SSO creds export script.** Desafio-1's `scripts/aws-creds.sh`
   (`aws configure export-credentials --profile <p> --format env` +
   region exports, eval'd by every npm script) solves the
   `login_session`profile problem for JS SDKs. Desafio-2's CDK lib
   synth is offline, but `cdk deploy`/`diff` and the seed write-mode
   (Node SDK) hit the same wall. **Reuse the pattern** (adapt profile
   name/region; add under `infra/scripts/` or `scripts/` per a future
   slice — tonight it can be an operator one-liner, not a commit).
2. **Diff-then-deploy with `--outputs-file`.** `npm run diff` →
   review → `cdk deploy --require-approval never --outputs-file
   cdk-outputs.json` is the exact operator loop desafio-2 lacks today
   (its `deploy` script is bare `npx cdk deploy --all`, no outputs file,
   no creds wrapper). The outputs file is what operator scripts
   (user creation, seeding, smokes) read.
3. **Check scripts over console archaeology.** `check:model` /
   `check:logs` equivalents for desafio-2: a read-only script that
   reads `cdk-outputs.json`, prints stack outputs (pool IDs, table
   names, distribution domain, API URLs), and lists recent CloudWatch
   log groups for the two Lambdas… (desafio-2 has Fargate services, so:
   ECS service status + task log groups). Cheap to write tonight as an
   operator script; formalize later.
4. **User creation outside CDK.** Desafio-1's
   `create-test-user.sh`/`invite-user.sh` (`.env`-fed, outputs-fed,
   password never in template) is precisely Plan 31 §5.5's deferred
   `bootstrap_cognito.py`. Reuse the *shape*; the Python Cognito
   admin-create call in desafio-2 will be boto3, not CLI JSON parsing.
5. **`config.json` runtime-config pattern for the frontend.**
   Desafio-1's committed-but-public `frontend/public/config.json`
   (`apiUrl`, `userPoolId`, `userPoolClientId`, `region`) fetched at
   boot is the simplest honest way to point a CloudFront-hosted SPA at
   deployed identifiers without a rebuild per deploy. Desafio-2's web
   app currently hardcodes nothing (Vite proxy in dev); for the
   CloudFront deploy it needs *some* config channel — build-time
   `VITE_*` env baked at `vite build` time, or a runtime
   `public/config.json` written from CDK outputs post-deploy (the
   Desafio-1 script does exactly this). `[HUMAN]` picks one tonight;
   the runtime-file option avoids rebuilding on every output change
   but adds a second upload step (§3.3).
6. **Destroy hygiene.** Desafio-1's destroy = `cdk destroy --force` +
   prefix-filtered orphan cleanup script. Desafio-2's RETAIN tables
   (`task-ledger`, `user-settings`) and SecretsManager secrets will
   survive a stack destroy *by design*; KMS key has explicit RETAIN.
   Tonight's runbook should name what survives and what "destroy"
   therefore does **not** undo. (Desafio-1 destroyed everything —
   `RemovalPolicy.DESTROY` on all tables — the opposite posture;
   desafio-2's RETAIN choices are deliberate per Plan 25 D1/R6 and
   stay.)
7. **Cost gate via `cdk diff`.** Desafio-1's rule ("if an unexpected
   paid resource appears in diff, stop") transfers verbatim. For
   desafio-2 the expected-costly resources are *known and intended*
   (2 ALBs, 2 VPCs, CloudFront, Cognito, KMS, Secrets Manager) — the
   diff review checks they are the *only* surprises.

### 3.2 New work desafio-2 needs that Desafio-1 never had (or never solved)

1. **Real container images (blocking dependency).** Desafio-1's CDK
   built its agent image itself (`DockerImageAsset` at deploy). Desafio-2
   intentionally deferred this: the placeholder
   `amazonlinux:2023-minimal` image **must not be deployed** (Plan 31
   §5.1/R2) and the packaging slice (`slice/runtime-packaging`, in
   flight in a sibling worktree) owns the `infra/runtime/` shims +
   Dockerfiles + uv-workspace bundling, plus the buyer 4.4c-b
   composition root (real `turn_runner`, real Cognito `verify_fn`,
   `DynamoLedger(table_name=<env>)`). **Tonight's full deploy is gated
   on that slice landing.** A data-only deploy (Challenge2Stack +
   seed) and a hosting-only deploy (WebStack) are possible without it;
   the API stacks are not honestly deployable until then. `[HUMAN]`
   decides tonight's scope accordingly (§4 step 0).
2. **Frontend upload to S3/CloudFront.** Neither repo has done this.
   Desafio-2 needs: `apps/web` production build (`vite build` →
   `dist/`), then either a CDK `BucketDeployment` (requires wiring the
   asset into `WebStack` — deferred Plan 31 §5.7, now unblocked because
   the build output will exist) or an operator `aws s3 sync` +
   CloudFront invalidation. `BucketDeployment` is the durable answer;
   the manual sync is the tonight answer if the wiring slice hasn't
   landed. `[HUMAN]` picks.
3. **Buyer API reachability from CloudFront.** Desafio-1's browser
   called API Gateway directly (REST + Cognito authorizer, CORS pinned
   to `localhost:3000`). Desafio-2's buyer sits behind HTTP API + JWT
   authorizer → VPC link → ALB → Fargate. For the hosted SPA, the
   browser needs an `https` origin that (a) matches the HTTP API
   execute-api domain (CORS is handled by the HTTP API's own CORS
   config if set — currently the synthesized HTTP API has **no CORS
   configuration pinned in Plan 31**; verify at diff time), and
   (b) sends the Cognito Bearer token. Alternative shape: a second
   CloudFront behavior proxying `/buyer-api/*` to the HTTP API origin
   (same-origin, no CORS) — the production analogue of the Vite dev
   proxy. Desafio-1 offers no precedent; this is a `[HUMAN]` design
   pick with real consequences (custom domain/ACM vs execute-api
   domain; SPA-fallback interplay). Simplest honest tonight path:
   SPA calls the HTTP API execute-api URL directly with the pool
   client config from `config.json`, CORS set to the distribution
   domain. Record the pick in the deploy slice's spec, not at the
   keyboard.
4. **Pinned CDK CLI + `cdk.json` + bootstrap.** Desafio-1 pinned
   `aws-cdk` CLI `2.160.0` + lib in lockstep and had both `cdk.json`
   files. Desafio-2 has neither (Plan 25 D5 rationale: global CLI
   `2.1148.0` skewed vs lib `2.279.0`). Tonight's deploy needs an
   explicit decision: pin CLI `2.279.0` as an infra devDependency +
   add `cdk.json` (`app: "npx tsc && node dist/src/main.js"` shape),
   **or** drive deploy via the lib-only synth + `aws cloudformation`
   … (the former is what everyone including Desafio-1 does; recommend
   it). `[HUMAN]` approval needed because it touches
   `infra/package.json` pins (exact-pin policy, ADR 0005) — a wiring
   slice, not an operator improvisation. Bootstrap: verify
   `cdk bootstrap` has run for the target account/region (Desafio-1
   assumed it; desafio-2 has never deployed, so assume **not**
   bootstrapped until checked — `[HUMAN]` step in §4).
5. **Secret population (operator precondition).** Desafio-1 had no
   Secrets Manager; desafio-2's three secrets ship empty by design
   (Plan 31 D3/§5.6). `challenge2/seller-address` **must** be populated
   before the seller/buyer tasks start, because the code default is
   the zero address (payments directed at `0x00…00` fail expensively,
   not loudly — Plan 31 R7). Facilitator key + CDP credentials have no
   consumer in landed code yet (Plan 31 §5.6) — populate or explicitly
   defer per service at deploy time. Values never in repo/logs/template.
6. **ECS/ALB runtime tuning deferred with packaging:** health checks
   (the synthesized ALB uses CDK defaults against a container port
   with no `/health` route in either app — the local stack documented
   the same absence, Plan 36 D2), task-role permissions beyond the
   execution-role secret grants (Plan 31 §5.4: KMS-sign task-role
   grants, DynamoDB access for the ledger/settings stores), log
   configuration. All of this lands with the packaging/composition
   slice; tonight it is a named gap, not a surprise.

### 3.3 Where CloudFront+S3 slots in desafio-2 (concrete)

```
Browser
  └─ https://<DistributionDomainName>            (WebStack, exists synth-only)
       ├─ GET /            → S3 (OAC, private)   apps/web/dist (vite build) — owner: §3.2.2
       ├─ GET /config.json → S3                  runtime config from outputs — owner: §3.1.5 [HUMAN pick]
       └─ POST /chat, PUT /settings → ???        owner: §3.2.3 [HUMAN pick]
            ├─ (a) direct: https://<httpApiId>.execute-api.us-east-1.amazonaws.com
            │        + JWT authorizer + HTTP-API CORS = distribution domain
            └─ (b) proxied: CloudFront behavior /buyer-api/* → HTTP API origin
                     (same-origin; mirrors the Vite dev proxy; still needs the
                      authorizer to pass the Bearer header through)
```

Preconditions already satisfied by the synthesized `WebStack`: private
bucket (block-all default), OAC single-origin, HTTPS redirect, SPA
fallback 403/404 → 200 `/index.html`, `DESTROY` removal (build output
is regenerable). Missing: content (upload mechanism), config channel,
API path decision, cache policy review (CDK `Distribution` default
behavior uses managed `CACHING_OPTIMIZED` unless overridden — fine for
hashed Vite assets; `index.html` caching deserves a `[HUMAN]` glance
at diff time since SPA deploys commonly want metadata `max-age=0` on
the root object — not pinned in Plan 31, do not invent silently).

Also note what CloudFront does **not** need here: no ACM certificate,
no custom domain, no Route 53 — the default `*.cloudfront.net` domain
plus direct execute-api calls is a complete honest shape for an
internal/eval deploy (Desafio-1 shipped the backend the same way,
without any custom domain).

## 4. Evening runbook outline (ordered; every human-decision point flagged)

> This is an outline for tonight's operator session, **not** an
> authorized deploy plan. Steps marked `[HUMAN]` require an explicit
> human decision/approval at that point (ADR 0005: responsibility and
> sign-off remain human; a model summary never substitutes). Nothing
> below was executed during this research.

0. **Scope decision `[HUMAN]`** — Given §3.2.1, choose tonight's scope:
   (i) data + hosting deploy only (Challenge2Stack + seed + WebStack +
   Cognito/KMS/Secrets stacks as shapes), API stacks deferred until
   `slice/runtime-packaging` lands; or (ii) full deploy *after* that
   slice merges; or (iii) local-stack rehearsal only (Plan 36 compose)
   against real AWS sign-in for creds verification. The placeholder
   image must never be deployed as the application (Plan 31 §5.1) —
   option (ii) before packaging lands is invalid, full stop.
1. **Sign-in verification** `[HUMAN]` — `aws sso login --profile <p>`
   (or the account's current auth flow), then
   `eval "$(bash scripts/aws-creds.sh)"` (Desafio-1 pattern, §3.1.1) in
   every deploy shell; confirm `aws sts get-caller-identity` shows the
   intended account and `AWS_REGION=us-east-1`. Verify no SCP blocks
   the resource types to be created — Desafio-1's account blocked
   S3/CloudFront/OAC entirely (§1.4); if tonight's account has the
   same SCP, WebStack deploy fails at CloudFormation and the fallback
   is Desafio-1's recorded deviation (local frontend). Check this
   *before* step 4, not during.
2. **Bootstrap check** `[HUMAN]` — confirm `cdk bootstrap` has run for
   the account/region (Desafio-1 assumed it; desafio-2 has never
   deployed). If the CLI pin decision (§3.2.4) is taken, bootstrap with
   the pinned CLI; bootstrap is a one-time account mutation — human
   approval required.
3. **Synth (offline gate)** — `cd infra && npm install` (exact pins;
   one-time network) → `npm run synth` → exit 0, seven templates in
   `cdk.out/`. Re-run the Plan 31 §4 greps (table counts, placeholder
   image present-as-placeholder, zero `SecretString`, zero
   `CDKBucketDeployment`). This is the ADR-0005 gate output for the
   evening; a model summary does not replace it. If the pinned-CLI
   wiring landed, `npx cdk synth` from `cdk.json` is the equivalent —
   same templates, same greps.
4. **Diff review** `[HUMAN]` — `cdk diff` (with creds exported, outputs
   to a file if the wiring allows). Human reviews: resource inventory
   vs §2 table (expect: 4 DynamoDB, 3 secrets, 1 pool, 1 KMS key,
   2× VPC/ECS/ALB, 1× HTTP API + authorizer + 2 routes, 1 bucket +
   1 distribution + 1 OAC, nothing else), the placeholder-image trap
   (today's diff *will* show `amazonlinux:2023-minimal` — that is the
   known blocker from step 0, not a surprise), and the cost-bearing
   set (ALBs hourly; everything else pay-per-use). No diff approval,
   no deploy.
5. **Secret population** `[HUMAN]` — populate (values via console/CLI
   from the operator's password manager, never via repo/env files in
   git): `challenge2/seller-address` (required before any API task
   starts; zero-address default is the Plan 31 R7 trap),
   `challenge2/facilitator-api-key` / `challenge2/cdp-credentials`
   (required only if/when a consumer lands; otherwise explicit defer).
   Confirm with a metadata-only read (ARN/existence), never by printing
   values into logs/transcripts.
6. **Deploy order** `[HUMAN]` per stack/batch — CDK computes the
   cross-stack order (R6: Secrets/Cognito/KMS before the APIs that
   import them); suggested operator order matching the computed
   dependency graph:
   1. `Challenge2Stack` (tables) — then seed write-mode
      (`npm run seed:dry-run` first, then the operator write run;
      104 products / 10 coupons expected).
   2. `SecretsManagerStack`, `CognitoStack`, `KmsStack` (supporting shapes).
   3. `SellerApiStack`, then `BuyerApiStack` — **only if step 0 chose
      full scope and packaging has landed**; otherwise stop here.
   4. `WebStack` — then content upload (§3.2.2 mechanism `[HUMAN]` pick)
      + invalidation; then `config.json` write if that channel was picked.
   Deploys are manual, operator-run, never CI (Plan 05 §D.2 / Plan 31
   §5.1). `--require-approval never` only after the step-4 diff is
   approved, per stack/batch.
7. **Bootstrap test user** `[HUMAN]` — create the Cognito test/instructor
   user outside CDK (Desafio-1 pattern §3.1.4): pool/client IDs from
   `cdk-outputs.json`, password from the operator's local `.env`
   (gitignored) or prompt — never committed, never in template.
8. **Smoke URLs** (in order; expected results pinned):
   - `https://<DistributionDomainName>/` → 200 HTML shell (SPA).
   - Buyer API unauthenticated: `POST /chat` without Bearer → 401
     (authorizer fails closed; the app-level behavior is pinned by
     landed tests, ACC-053/054).
   - Seller (if deployed): `GET /offers` → 200, three paid routes;
     unpaid paid route → 402 + `PAYMENT-REQUIRED` header (shape pinned
     by landed tests). **No live money movement in a smoke** — paid
     happy-path against a real facilitator is the live-smoke slice's
     territory (Plan 36 §9.2), not tonight's.
   - `GET /conversas`-equivalent: n/a — desafio-2 buyer exposes
     `/chat` + `/settings` only (Plan 31 stale-route reconciliation);
     smoke `PUT /settings` with the test Bearer → 200 echoed settings.
   - Logs: list ECS service task status + CloudWatch log groups
     terminated by the Fargate services (Desafio-1 `check:logs`
     pattern); confirm no placeholder-image tasks are running.
9. **Teardown note** `[HUMAN]` — record before destroying anything:
   RETAIN survivals (`task-ledger`, `user-settings`, KMS key, 3
   secrets) persist past `cdk destroy` by design (Plan 25 D1, Plan 31
   D1). A "clean slate" requires explicit console/CLI removal of the
   retained resources — Desafio-1's destroy-cleanup script is the
   pattern, its all-DESTROY posture is **not** the template.

## 5. Divergences and risks carried from Desafio-1 patterns (flag, don't copy blindly)

- **R-A — Hardcoded region + `frontendUrl` literals (Desafio-1).**
  `region: 'us-east-1'` in `bin/desafio-1.ts` and
  `frontendUrl = 'http://localhost:3000'` in `desafio-1-stack.ts:49`
  are fine for a single-account fellow delivery but are exactly the
  literals that break when the same stack is re-pointed (CloudFront
  domain, different region). Desafio-2 already avoids the account
  literal (env-agnostic stacks, pseudo-parameters) — keep it that way;
  the web/API origin decision (§3.2.3) should be a stack prop/output,
  not a literal someone edits at 21:00.
- **R-B — Committed `config.json` with live identifiers (Desafio-1).**
  Public IDs are not secrets (the reference says so, correctly), but a
  *committed* copy drifts from the deployed stack on every redeploy —
  Desafio-1 mitigated with a regeneration script and a checked-in
  snapshot that happened to match. Desafio-2's equivalent risk: a
  hand-copied `config.json`/`.env` value silently pointing the hosted
  SPA at a destroyed stack. If the runtime-config channel is picked
  (§3.1.5), generate it from `cdk-outputs.json` in the deploy step —
  never hand-edit, never commit the generated file.
- **R-C — Secrets in history (Desafio-1 incident, already remediated
  there).** The `d62e14e` Postman-collection password is the cautionary
  tale: even "test" credentials committed once stay in history forever
  until the account is rotated. Desafio-2's posture is stricter and
  correct (valueless secrets, `.env` names-only, secret-scan hook
  Plan 44) — the tonight-relevant rule is step 5/7 discipline: values
  enter via console/CLI from a password manager, full stop. (No live
  secret *values* were found in the current reference tree; see §1.8.)
- **R-D — SCP blindness (Desafio-1's blocker).** Desafio-2's `WebStack`
  assumes S3/CloudFront/OAC creation is permitted. Desafio-1 proved a
  fellow account can deny exactly those. The runbook checks this first
  (§4 step 1) because discovering it mid-deploy burns the evening.
  Symmetric risk: an SCP permitting CloudFront but denying ECS/ALB
  would block the API stacks instead — the diff review (step 4) is
  where the resource-type list gets confirmed against policy.
- **R-E — Silent model fallback (Desafio-1).** Without `.env` at synth,
  Desafio-1's CDK silently substituted Nova 2 Lite for Haiku 4.5
  (`optionalEnv` default; README §2.2.3 warns). Desafio-2 has the
  analogous trap with sharper teeth: an unpopulated `seller-address`
  secret silently yields the zero address (Plan 31 R7). Both are
  "works, wrong" failures — the check-script pattern (§3.1.3) exists
  precisely to catch them post-deploy; tonight's smoke (§4 step 8)
  includes the seller-address/readback verification for this reason.
- **R-F — Partial WebSocket shipped as-is (Desafio-1).** `$default`
  failing in production behind a working `$connect` is the kind of
  half-surface desafio-2 should not replicate: the buyer's HTTP API
  ships exactly the two landed routes (`POST /chat`, `PUT /settings`)
  and nothing speculative (Plan 31 D1/D6 pins `/tasks` absence the
  same way). Keep tonight's scope to landed surfaces.
- **R-G — `ecr:GetAuthorizationToken` on `*` (Desafio-1, documented).**
  Unavoidable in AWS (the action has no resource scope) and explicitly
  documented there; desafio-2's CDK-managed ECR (when packaging lands
  via `DockerImageAsset`/`fromAsset`) will need the same grant with the
  same one-line justification — record it then, don't cargo-cult it now.
- **R-H — No bootstrap document (Desafio-1).** The reference never
  recorded its bootstrap state, so tonight's operator cannot learn
  from it whether desafio-2's account needs `cdk bootstrap`. §4 step 2
  treats it as unknown-until-checked. After tonight, record the answer
  in the deploy slice's handoff so the next deploy doesn't re-ask.

## 6. What this research did not do (scope honesty)

- **No AWS calls** of any kind (no sign-in, no STS, no console). Account
  SCP state, bootstrap state, and existing resources in tonight's
  account are **unknown** from this desk — §4 steps 1–2 exist because
  of that.
- **No code read beyond the delivery path** needed for the inventory
  (agent/tool business logic, tests, and presentation assets were
  skimmed only where they pin infra facts: IAM grants, env names,
  smoke shapes). Frontend component code was not inventoried.
- **Reference state is the branch tip** @ `28ff96e` (2026-11-17,
  `v0.0.5` lineage). The *live* Desafio-1 deployment may have drifted
  since (the reference's own `check:model` discipline exists for that
  reason); nothing here claims live-state truth about Desafio-1.
- **Secret values: none printed, none found in the current tree**
  (§1.8). Names, patterns, commit IDs from the reference's own audit
  doc only.
- **Desafio-2 packaging state is as of this worktree's base.** The
  sibling `slice/runtime-packaging` worktree may land mid-evening;
  §3.2.1/§4 step 0 are written to be re-checked against whatever it
  merges, not against this snapshot.

## 7. Handoff

```
goal: research-only inventory of Desafio-1 delivery stack + map onto desafio-2 deploy (this doc)
acceptance: none bound (no ACC maps to infra research; ADR 0005 item 3 — QA verdict is human review of this doc)
diff: docs/plans/48-desafio1-stack-research.md only (research-only slice; no code, no AWS calls)
gates: N/A (research slice; no gate claimed. Verification = this doc's file anchors re-checkable against the reference branch tip)
loops: 0
pending: human evening decisions — scope (§4 step 0), CLI pin + cdk.json wiring slice (§3.2.4), web upload mechanism (§3.2.2), API path shape (§3.2.3), config channel (§3.1.5); packaging slice is the blocking dependency for API stacks (§3.2.1)
risks: R-A..R-H (§5); headline: Desafio-1 has no CloudFront/S3 hosting to copy (SCP-blocked there) — desafio-2 WebStack is ahead on shape, behind on deploy wiring
```
