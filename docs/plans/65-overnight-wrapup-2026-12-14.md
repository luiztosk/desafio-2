# 65 — Overnight wrap-up (2026-12-14): merged, deployed, pending, caveats

> **Status: coordinator wrap-up record, 2026-12-14.** Point-in-time state
> at `main` `cee0944`, successor to Plan 41 (format precedent). Authority:
> ADR 0005, Plan 12, Plan 19. This doc registers merged + deployed state,
> the numbered human queue, and the caveats register so the project can
> resume cold. `agent_manager list` remains the live source for session
> state; `./scripts/gates/check.sh` on `main` is the gate truth.
> Evidence classes are marked per claim: **verified** = re-derived in
> this session from `git`/`gh`; **coordinator-verified** = recorded by
> the coordinator from deploy/live probes, not re-derivable from the
> repo. No secret values appear here (names only, per Plan 41 §4).

## 1. Merged state of `main` (verified 2026-12-14)

- **Head:** `cee0944` — merge of PR #84 (trace panel UI, Plan 64),
  2026-12-14T03:21:41Z. **verified**
- **Recent merges:** PR #66 CI workflow `7c1838e` (2026-12-14T02:58:59Z,
  first parent `2848293` = PR #83 settings merge); PR #83 settings
  (`2848293`, 2026-12-14T02:56:42Z); PR #82 Plan 63 async spec; PR #81
  buyer timeout-knob falsification record (Plan 52 §13); PR #80 per-store
  S3 buyer (Plan 60); PR #79 paid-tool timeouts (Plan 61 §11); PR #78
  Haiku tool registration (Plan 61 F1+F2, issue #70); PR #77 free catalog
  route; PR #76 per-store S2 seller; PR #68 trace backend (Plan 59,
  2026-12-13T23:40:34Z). **verified**
- **Hosted CI:** run `49201970809` SUCCESS (Lint + Test + Build) —
  precisely: `pull_request` event, head `8468adc` (the PR #66 head),
  created 2026-12-14T02:57:41Z, i.e. on base `2848293`. Superseded by
  push runs on the merges themselves: `49202115350` on `7c1838e` and
  `49204791757` on `cee0944`, both SUCCESS — hosted CI is green at the
  current `main` head. **verified** (corrects the looser coordinator
  phrasing "run … on `2848293`": that sha is the base, not the head.)
- **Gate truth:** no fresh full `./scripts/gates/check.sh` run by this
  docs-only slice. Latest records are per-slice at delivery: PR #83
  exit 0 (test/lint/complexity/deps/duplication/mutation PASS; web
  66/66; infra 81/81) and PR #84 `CHECK_EXIT:0` (all six PASS; web
  96/96). Duplication at delivery of PR #84: **0.75%** vs the <0.8%
  gate — see §4. **verified** (from PR bodies).
- **Tag:** `stable-2026-12-14-chat` (annotated) → `df9a633` (PR #79
  merge, the commit before the S3 merge PR #80). Annotated message
  records: paid buyer completion pending KMS payer derivation
  (Plan 45 §4.4; the tag shorthand says "R4"). **verified**
- **Open issues:** #70 OPEN (Haiku `<function_calls>` leak — fix merged
  via PR #78/#79; stays open for the async follow-up, Plan 63); #73
  CLOSED by PR #83 (deploy pending, §3 item 1); #74 OPEN (config-flow
  browser e2e QA proposal, unfrozen — Plan 62 §6.6). **verified**
- **Numbering collision (flagged, needs human freeze decision):**
  Plan 60 §5 reserves **ACC-087…090** (budget degradation) for its S4
  freeze, and Plan 63 §11 accordingly starts its proposals at ACC-091.
  Plan 62 §6.6 independently proposes **ACC-087…** for config-load.
  Both cannot freeze as written: Plan 62's ids must be renumbered
  (after ACC-090/096, human's call) at freeze. **verified**

## 2. Functional state by area

- **Shared foundation:** oracle/sim-data 104 products / 10 coupons,
  per-store pricing landed S1–S3 (Plan 60; S4 freeze pending, §3 item
  3), ledger mutation-hardened, Dynamo dialect + G6 guard (Plan 41 §2
  unchanged).
- **Seller:** hybrid x402 facilitator gate (CDP facilitator path now
  wired), Dynamo-backed catalog/coupon reads with per-store pricing,
  free `GET /catalog/products/{id}` verified **200** on the deployed
  `SellerLambdaStack`, per-store subtotal presentation (PR #80 S3 code
  merged; its buyer-side deploy rides §3 item 1 — not separately
  verified in repo evidence). **verified** (merge) + **coordinator-verified** (live 200).
- **Buyer:** JWT authorizer live — unauthenticated **401** ✔;
  `/admin/traces` unauth **401** + non-admin **403** ✔ (trace backend
  deployed before the SSO expiry, §3 item 1); chat tools execute
  (Strands `@tool` registration, temperature=0 — Plan 61 F1+F2);
  explicit seller timeouts + timeout-blocked results (Plan 61 §11).
  Multi-tool turns can exceed the API Gateway 30s cap → **503 to the
  caller** (the 120s integration-timeout knob was falsified at deploy
  and reverted, Plan 52 §13 / PR #81); async turn shape is specified
  in Plan 63, pending human Q1–Q8 (§3 item 2). Settings read path
  (`GET /settings` + `DynamoSettingsStore`, PR #83) is **merged but
  not deployed** (§3 item 1). **verified** (merges) + **coordinator-verified** (live probes).
- **Web:** bubble UI, branding-token redesign, and Cognito login
  published manually on the S3 website bucket (HTTPS via REST
  `/index.html` — §4). **Not yet published:** settings load-on-login
  build (PR #83) and trace panel build (PR #84) — both pending the
  human SSO refresh (§3 item 1); PR #84 body states this explicitly.
  **coordinator-verified**.
- **Benchmarks:** evaluator + per-store pins (S3, PR #80); budget-KPI
  full/partial/blocked aggregates are part of the S4 freeze (§3
  item 3), not yet landed.
- **Infra (deployed, us-east-1, account …5570):** CDK bootstrap;
  `Challenge2Stack` (4 tables seeded 104 products / 10 coupons in
  per-store shape); `SecretsManagerStack` (`seller-address` +
  `cdp-credentials` populated; `facilitator-api-key` present but empty
  with **no consumer** — Plan 45 §4.5); `CognitoStack` (RETAIN +
  deletionProtection + Admins group + invitation template);
  `KmsStack` (Bedrock CRIS grants: 4 exact ARNs, no wildcards — §4);
  `SellerLambdaStack` (x402 gate, `/offers`); `BuyerLambdaStack` (JWT
  authorizer, chat, traces — settings routes pending). **`WebStack`
  NOT deployed** (CloudFront denied by SCP); frontend is manual S3
  hosting until then. **coordinator-verified**.
- **Live settle — PROVEN (supersedes Plan 41 §2 "no live settle yet"):**
  tx `0xe6ff196c…` (host seller via CDP) and tx `0x81ca97ce…`
  (deployed `SellerLambdaStack` via CDP). Prefixes only here; full
  hashes live in coordinator records. What remains unproven is the
  **paid buyer completion** through the production KMS signer — the
  executor's zero-address payer default stays until the KMS payer
  derivation slice (Plan 45 §4.4, §3 item 4). **coordinator-verified**.
- **Identity/bootstrap:** root user bootstrapped by the human (logged
  in, password changed); e2e test user exists (credentials in the
  human's `.env` only — never values in repo/chat/PRs). AWS SSO
  session expired ~2026-12-14T02:45Z; redeploy/publish blocked until
  the human refreshes (`aws login --profile desafio-2`). **coordinator-verified**.

## 3. Next steps — pending human queue (numbered, in order)

1. **SSO refresh → settings deploy + web publish + SQS probe**
   (owner: human, then coordinator; blocker: expired AWS SSO).
   Human: `aws login --profile desafio-2`. Coordinator then deploys
   `BuyerLambdaStack` and publishes the web builds. Precise state:
   the **trace backend** (PR #68, merged 2026-12-13T23:40:34Z) was
   deployed and live-verified (401/403) **before** the expiry; the
   **settings backend** (PR #83, merged 2026-12-14T02:56:42Z — after
   the ~02:45Z expiry) has **deploy PENDING** (PR #83 body: "No deploy
   in this PR"); **web publish PENDING** for both the settings-panel
   load build and the trace panel build (PR #84 body concurs).
   Includes the Plan 63 Q1 prerequisite: verify SQS is SCP-allowed
   (FIFO and standard) before any S2 slice. Finish with the deployed
   re-login smoke (Plan 62: stored settings now survive on Dynamo).
2. **Async Q1–Q8 decisions** (owner: human; Plan 63 §10 — Q1 option A
   conditional on the SQS probe in item 1, Q2 additive migration,
   Q3 S0 durable stores, Q4 claim-once, Q5 FIFO, Q6 worker numbers,
   Q7 failed-task traces, Q8 reload recovery). One gate at a time,
   coordinator-marshaled (Plan 19).
3. **S4 freeze: ACC-087…090 + budget-KPI cases** (owner: human freeze;
   Plan 60 §5/§6 — budget-degradation scenarios + full/partial/blocked
   KPI aggregates, then `features/` bindings). Must also resolve the
   §1 numbering collision: Plan 62 §6.6 config-load ids renumber at
   freeze (Plan 63 §11 already routes around them at ACC-091…).
4. **KMS signer payer-derivation slice** (owner: coordinator-spawned
   slice after freeze; Plan 45 §4.4) — real `payer` derivation
   replacing the zero-address default; this is the remaining blocker
   for the paid buyer completion proof (tag checkpoint records it).
5. **F3 strip-guard follow-up** (owner: slice; Plan 61 F3 —
   defense-in-depth reply-hygiene guard detecting leaked
   `<function_calls>` XML in replies; F1+F2 already merged).
6. **Public-repo ruleset + dotenvx trigger T1** (owner: human timing,
   expected week of 2026-12-15; Plan 41 §3.6 / Plan 19 §1 ruleset via
   `gh api`, verify a direct push fails server-side; then T1 fires
   the dotenvx pilot per Plan 43 §7).
7. **Phase 5 local A/B** (owner: human/coordinator; Plan 12) — after
   the above calls, when local model hosts are available.

## 4. Caveats register (do not rediscover these)

Carried forward from Plan 41 §4 where still live: secret hygiene
(names only, never values; e2e credentials human-`.env`-only);
mutation scope blind spot (root `tests/` only — root mirrors
mandatory); test-basename collisions (use `*_hardening`; global
`--import-mode=importlib` verified breaking); Agent Manager quirks
(branch-only start + prompt + verify busy; `replyTo` fallback; one
human gate at a time); push protection local-only until the repo is
public (§3 item 6); facilitator trust/availability (x402.org/CDP is a
testnet dependency — quote `invalidReason` first). Superseded:
"settle unproven" — settle is proven (§2); what remains pending is
paid buyer completion via KMS payer derivation (§3 item 4).

New / updated since Plan 41:

- **API Gateway 30s cap is a hard service ceiling, not a knob:**
  raising the HTTP API integration timeout to 120s synthesizes but
  is rejected at deploy (service max 30s); the knob was falsified
  and reverted (Plan 52 §13, PR #81). Consequence: multi-tool buyer
  turns exceeding 30s return **503** to the caller today — this is
  the live failure Plan 63 (async `202` + poll) exists to fix; do
  not retry timeout props as a fix.
- **CRIS destination-region IAM:** Bedrock cross-region inference
  needs grants on the **destination**-region foundation-model ARNs
  (us-east-2, us-west-2), not only the us-east-1 inference-profile
  ARNs — proven by a live `AccessDenied` on 2026-12-13; `KmsStack`
  now grants 4 exact ARNs, no wildcards (`infra/src/stacks/kms.ts`).
  A "missing permission" Bedrock error: check destination ARNs first.
- **Lambda reserved env keys + RIC base image:** Lambda reserves
  certain environment-variable names (setting them fails deployment),
  and custom-runtime images must carry the Runtime Interface Client
  (RIC) base — both learned at packaging/deploy time (Plan 45);
  synth-green does not prove either (Plan 52 §13 R13.1 lesson).
- **httpx 5s default read timeout:** the library default (5s) is
  exceeded by a single seller invoke; buyer paid calls use an
  explicit `httpx.Timeout(connect=5, read=25, write=10, pool=5)`
  (Plan 61 §11). New HTTP clients: set timeouts explicitly or
  expect spurious timeout-blocked results.
- **`uv` auto-loads `.env`:** local `uv` runs pick up the workspace
  `.env`, which can mask missing-explicit-env failures that only
  appear deployed (and vice versa) — a local green run is not proof
  the deployed env wiring is correct; deployed smokes must check
  the deployed environment, not the file.
- **Duplication margin razor-thin:** PR #84 landed at **0.75%** vs
  the <0.8% gate (`scripts/gates/duplication.sh`) — new verbatim-copy
  test fakes will tip it; prefer shared fakes (Plan 41 counted
  10 clones; the margin posture is unchanged, the number is worse).
- **SSO `login_session` vs CDK 2.1150 export-credentials bridge:**
  `aws login` SSO sessions expire (hit ~02:45Z on 2026-12-14) and
  block CDK deploys until the human refreshes
  (`aws login --profile desafio-2`); the pinned CDK version needs
  exported credentials bridged from the SSO session — an expired
  session looks like a CDK/auth code bug. Check `aws login` first.
- **S3 website endpoint is HTTP-only:** the website endpoint serves
  plain HTTP; the published frontend is served over HTTPS via the
  REST endpoint object (`/index.html`) — publishing to the website
  endpoint alone silently downgrades to HTTP. `WebStack`/CloudFront
  remains SCP-denied, so manual publish must use the REST path.
- **ACC numbering collision:** ACC-087…090 are reserved by Plan 60
  (S4 freeze, §3 item 3); Plan 62 §6.6's ACC-087… proposal must be
  renumbered at freeze, and Plan 63 §11 proposals sit at ACC-091… —
  coordinator to confirm the final map at the freeze gate.
- **`facilitator-api-key` has no consumer:** the secret exists
  (empty) in Secrets Manager with no code reading it (Plan 45 §4.5);
  do not wire reads speculatively — it waits for a consumer slice.

## 5. Session state at wrap-up

This wrap-up is a docs-only slice on branch `docs/wrapup-2026-12-14`
(PR-only integration, never merge, per Plan 19). All prior slice
sessions through PR #84 are merged/idle; no slice was running at
wrap-up time except this one. Resume cold: human refreshes SSO
(§3 item 1) → coordinator deploys `BuyerLambdaStack` + publishes web
→ deployed re-login smoke → SQS probe → Plan 63 Q1–Q8 gate (§3
item 2). `agent_manager list` is the live session source; this doc
is the point-in-time record at `cee0944`.
