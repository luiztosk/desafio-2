# 59 — Trace panel backend + new-user default cap 0.05 USDC (spec-only)

> **Status: SPEC-ONLY. No code in this document. Human direction
> pre-approved 2026-12-13 via coordinator (see §0); any acceptance
> expansion is PROPOSED only (§4, flagged requires-human-freeze) —
> no coder in this slice writes or edits `features/**`.**
> Evidence base (re-checked 2026-12-13, anchors in §1):
> `apps/buyer-api/src/buyer_api/{stores,main,invites,auth,hooks,
> turn_runner}.py`; `packages/shared-python/src/shared_python/
> {ledger,in_memory_ledger,dynamo_ledger,schemas}.py` (READ-ONLY —
> `packages/**` is not touchable in this slice);
> `infra/src/main.ts`, `infra/src/stacks/{buyer-lambda,buyer-api,
> kms}.ts`, `infra/runtime/buyer-api/app.py` (composition root —
> also NOT touchable this slice); `infra/package.json`,
> `infra/test/{app-stacks,lambda-stacks}.test.ts`;
> `apps/buyer-api/tests/{test_chat,test_admin_invites}.py`,
> `tests/test_buyer_hardening.py`; `features/008-…feature` +
> `features/steps/buyer_steps.py`; `benchmarks/run.py` +
> `packages/shared-python/src/shared_python/cases.py`.
> Authority: ADR 0005 (frozen human acceptance before coding;
> pinned deterministic gates are the only truth), Plan 55 §D5
> admin patterns + §11 outcome, ADR 0001 (`compute_final_price`
> is the sole price oracle; `commit_order` carries no prices).
> Scope law: seller x402 surface untouched; buyer contract
> (`POST /chat`, `PUT /settings`) unchanged except the additive
> absent-settings default (§D-A) and `GET /admin/traces` (§D-C).
> **Zero-delta expected on ACC-001…078** (verified §1); new
> behavior gets proposed ids only (§4).

## 0. Human direction (2026-12-13, via coordinator)

1. **Default per-turn/per-task USDC spend for NEW users = 0.05.**
   Concept is "por tarefa" (one user message → agent loop →
   response); the frontend label is a sibling web slice — this
   backend slice owns the VALUE.
2. **Admin-scoped backend trace data** for a future frontend
   panel; admin-scoping confirmed acceptable (Plan 55 §D5
   pattern: gateway JWT + server-side `Admins` group check).
3. Authorization to implement after this spec within the
   gauntlet; **no new ACC ids may be written by anyone in this
   slice** — §4 proposals are flagged requires-human-freeze.

## 1. Current state (evidence, anchors re-checked 2026-12-13)

| Piece | State today | Anchor |
|---|---|---|
| New-user default cap | `AccountSettings.per_turn_spending_usdc: float = 0.0` (D7 comment: JSON-number float; ledger consumes float) | `stores.py:23-25` |
| Absent-settings path | `_settings_snapshot` returns `AccountSettings()` when stored is `None`; partial-merge base is `AccountSettings()` | `main.py:184-198`, `main.py:210` |
| SettingsRequest default | `per_turn_spending_usdc: float = Field(default=0.0, ge=0)`, strict types; merge uses `model_fields_set` (`_present_or`) | `main.py:61-75`, `main.py:201-231` |
| Stored settings key | Per-account, keyed by token `sub` (`user-settings` table, RETAIN) | `stores.py:28-50`, `infra/src/main.ts:33-39` |
| Chat finalize order | `set_cap(task_id, float(snapshot.per_turn_spending_usdc))` before runner → `runner.run` → `_release_unsettled` → history append → response; runner exception propagates as 500 | `main.py:341-374` (cap `:344`, run `:364`, release `:365`) |
| Ledger protocol | Only `set_cap/reserve/settle/remaining` — no user/time/status/commits surface | `packages/.../ledger.py:5-9` |
| Task-ledger items | `pk=TASK#<task_id>`, `sk=LEDGER`, attrs `cap_usdc/spent_usdc/reserved_usdc/reservations{tool_use_id:amount}`, `remaining_usdc`; **no** `user_id`, `created_at`, `status`, commits, blocked; settled reservations are REMOVEd, tool names not retained | `dynamo_ledger.py:44-45,85,104,132-137`; table `infra/src/main.ts:25-32` (no GSI) |
| `OrderCommit` | `store`, `product_id`, `coupon_code` only; `extra="forbid"`; "No prices, no shipping" (ADR 0001) | `schemas.py:6-21`; serialization `_commit_payload`, `main.py:258-261` |
| Admin pattern (Plan 55 §D5) | `CognitoAuthorizer` dep (401 unauthenticated; `token_use=="id"` pin) → `_require_sub` 401 → `_is_admin_claims` groups-only-from-claims → generic 403 `"Forbidden"`; hashed audit `sha256(...)[:12]`, logger `buyer_api.invites`; seam `None` fails closed generic 500 | `auth.py:49-75`, `main.py:91-105,385-410`, `invites.py:18,60-73` |
| Composition root | `create_app(verify_fn=…, turn_runner=…, cognito_admin=…)` — no trace wiring possible without touching `infra/runtime/**` (out of scope) | `infra/runtime/buyer-api/app.py:165-173` |
| Ledger resolution precedent | `_resolve_ledger`: injected wins; `LEDGER_BACKEND=memory` → `InMemoryLedger`; `dynamo` → lazy boto3 Table via `_dynamo_client_for` + env `DYNAMODB_TASK_LEDGER_TABLE` (default `task-ledger`) | `main.py:278-307` |
| Routes + CORS today | Both stacks: `POST /chat`, `PUT /settings`, `POST /admin/invites` under same `HttpJwtAuthorizer`; `corsPreflight.allowMethods [POST, PUT, OPTIONS]` | `buyer-api.ts:96-161`, `buyer-lambda.ts:95-155` |
| Infra test harness | `tsc && node --test "dist/test/*.test.js"` (node:test, no jest) | `infra/package.json:7` |
| Infra pins to update | Route count `3` + exact route lists; CORS exact pin `EXPECTED_BUYER_CORS_CONFIGURATION` (`AllowMethods ['POST','PUT','OPTIONS']`) asserted on both buyer stacks | `app-stacks.test.ts:277,280-290`; `lambda-stacks.test.ts:283-315,434-445,771-778` |
| IAM — Fargate | `Table.fromTableName(task-ledger).grantReadWriteData(taskRole)` (shared `buyerPaymentRole`) — covers PutItem + Scan | `buyer-api.ts:74-77`, `kms.ts:36-44` |
| IAM — Lambda | **No explicit ledger grant in `buyer-lambda.ts`** (only seller-secret `grantRead` + Cognito-invite policy); today's test passes only because the full-app synth attaches the Fargate grant to the same shared role object | `buyer-lambda.ts:46-60`; shared role `kms.ts:36-44`; test `lambda-stacks.test.ts:604` |
| Root mirror convention | `tests/test_buyer_hardening.py` mirrors `apps/buyer-api/tests` killing predicates over the same public seams (mutmut collects root `tests/` + package tests) | `tests/test_buyer_hardening.py:1-9` |
| Pins of old 0.0 default (must flip) | `AccountSettings()` value `== 0.0`: `:2411`, `:2556`, `:2684` (empty `_settings_payload`), `:2940-2943` (unset-settings turn: snapshot `== AccountSettings()`, `remaining_at_entry == [0.0]`, `set_cap_calls == [(task_id, 0.0)]`). Float-**type** pins at `:2412,:2695` stay | `tests/test_buyer_hardening.py` (see §5) |
| Frozen features vs default | **No frozen scenario asserts the absent-settings 0.0 default.** Every chat-spending scenario seeds settings via `PUT /settings` first (ACC-055…, `buyer_steps.py:1604,1617,1677,1761,1870,2380`); `chat_expected_spending = 0.0` (`buyer_steps.py:292`) is only an overwritten fallback | `features/007-…feature`, `features/steps/buyer_steps.py` |
| Benchmarks vs default | **No reliance on absent-settings default.** `benchmarks/run.py:125,149` sets cap explicitly from `meta.task_cap_usdc`; cases pin explicit caps (`cases.py:43,56,69,82,95,108,121`); `CaseMetadata.task_cap_usdc` default is already `0.05` (`schemas.py:50`) | as cited |

Consequences that shape the decisions below:

1. Commits/blocked/user/time **cannot** be reconstructed from
   the ledger (protocol + item shape above). A buyer-api-owned
   trace record captured at turn finalize is the only honest
   source (§D-B).
2. Changing the dataclass default affects **only** absent
   settings: stored rows (keyed by `sub`) are untouched, and
   `_settings_snapshot`/`_merged_settings` both fall back to
   `AccountSettings()` (§D-A).
3. The Lambda variant's ledger access today is inherited from
   the Fargate stack's grant on the shared role object, not
   declared in its own stack (§D-D makes it explicit).

## D-A. Default cap: absent settings → 0.05 USDC

**Normative: change `AccountSettings.per_turn_spending_usdc`
default `0.0 → 0.05` (`stores.py:25`). The field type stays
`float`. No other default changes.**

- **"Decimal 0.05" wording (coordinator):** value semantics
  are `Decimal("0.05")` **at the ledger boundary** — both
  ledger impls already convert via `Decimal(str(cap))`
  (`in_memory_ledger.py:23`, `dynamo_ledger.py:63`), so
  `float 0.05` becomes the exact `Decimal("0.05")` there.
  The settings/store type stays `float` (D7 human gate:
  strict JSON float on `PUT /settings`, `main.py:64-75`;
  ledger consumes float). Changing the stored type to
  `Decimal` would ripple `PUT /settings` serialization and
  the strict-float pins — rejected.
- **`SettingsRequest` field default stays `0.0`** (`main.py:75`):
  partial-merge semantics are driven by `model_fields_set`
  (`main.py:211-230`) — an absent field is never read from the
  request default; the fallback is `float(base.per_turn_spending_usdc)`
  where `base` is stored settings or `AccountSettings()`.
  Changing the request default would be a behavioral no-op
  for merge and a misleading pin for explicit-construction
  tests (`SettingsRequest()` construction in hardening tests).
  **The coder must not change merge behavior** — only the
  dataclass default moves, and both fallback paths
  (`_settings_snapshot`, `_merged_settings` base) inherit it.
- **Existing stored settings unchanged.** A stored explicit
  `0.0` stays `0.0` — that is a deliberate user setting (zero
  disables paid tools, `stores.py:5-7`), **not** absent.
- Update the `stores.py:5-7` module docstring sentence and
  the `main.py:184-185` "D5 defaults" wording in the same
  change so no stale "zero per-turn spending" text survives
  (identifiers/text English per AGENTS.md; `0.05` is a value,
  not copy).
- **Tests pin (§5):** absent settings → snapshot effective
  `0.05` and ledger `set_cap` records `0.05` on `/chat` with
  no prior `PUT /settings`; stored `0.0` wins (cap `0.0`);
  stored custom value wins.

## D-B. Trace record + store (`buyer_api/traces.py`, new)

**Normative: new module `apps/buyer-api/src/buyer_api/traces.py`
containing `TraceStore` protocol, `InMemoryTraceStore`, and
`DynamoTraceStore`. No `packages/**` changes.**

### Record (one per completed turn)

Written at chat finalize in `main.chat`, **after**
`_release_unsettled` and before the response is returned.
Fields (exact):

| Field | Source |
|---|---|
| `task_id` | minted turn id (`main.py:343`) |
| `user_id` | token `sub` (`_require_sub`) |
| `created_at` | UTC ISO-8601 timestamp at finalize (`datetime.now(timezone.utc).isoformat()`) |
| `status` | `outcome.status` verbatim |
| `cap_usdc` | `float(snapshot.per_turn_spending_usdc)` (snapshot already taken pre-runner) |
| `spend_total_usdc` | `cap_usdc − ledger.remaining(task_id)`, computed **after** `_release_unsettled` (settled-spend aggregate; reservations released as cancelled are not spend) |
| `commits` | serialized `OrderCommit` payloads verbatim (`store`/`product_id`/`coupon_code` only — ADR 0001, `_commit_payload` shape) |
| `blocked` | `outcome.blocked` verbatim |

- **Message text and assistant text are NEVER recorded.**
  Justification: metadata-only minimization, even for admins.
  Panel debuggability comes from task/status/commits/blocked/
  spend; full message history already lives in session records
  (`stores.py:72`, `main.py:353,366-373`) and is not duplicated
  into a second, admin-readable store.
- **Runner exception path: no trace recorded** (exception
  propagates as today, `main.py:364`). Stated, not improvised.
- **Trace recording failure must NEVER break `/chat`:** wrap
  `record()` so any exception is swallowed with one generic
  log line (logger `buyer_api.traces`, no exception text, no
  `sub`). Observability is not on the turn-critical path.
  Endpoint **read** failures instead fail closed (§D-C).

### Store shape

- `TraceStore` protocol (buyer-api-owned, structural):
  `record(trace: dict) -> None`;
  `list_traces(*, user_id: str | None, limit: int) -> list[dict]`
  returning newest-first, already truncated to `limit`.
- `DynamoTraceStore` over the **same** `task-ledger` table:
  `put_item` with `pk=TASK#<task_id>`, `sk="TRACE"`, all record
  fields as attributes. `cost` numbers stored as Dynamo
  numbers via `Decimal(str(...))` conversion at the store
  boundary (mirror ledger precedent); read back as `float`.
- `InMemoryTraceStore`: dict by `task_id` + lock, same
  newest-first ordering on `created_at` (insertion order is
  not sufficient — sort explicitly; ties broken by `task_id`
  descending for determinism in tests).

### Wiring (composition root is NOT touched)

- `create_app` gains `trace_store=None` injection.
- Default resolution lives in `create_app` and mirrors
  `_resolve_ledger` env logic (`main.py:278-307`):
  injected store wins; `LEDGER_BACKEND=memory` (default) →
  `InMemoryTraceStore`; `dynamo` → `DynamoTraceStore` on the
  **same** lazy Table client/table name
  (`_dynamo_client_for(env, dynamo_client, table_name)`);
  unknown backend → same `ValueError` posture as ledger
  resolution (fail at factory build, never silently memory
  in a dynamo deployment).
- Importing `buyer_api.main`/`traces` never imports boto3 at
  module load (lazy dynamo branch only — `main.py:282,305`
  precedent). No new dependency declarations.

## D-C. Endpoint: `GET /admin/traces` (admin-only)

### Contract

| Aspect | Normative shape |
|---|---|
| Route | `GET /admin/traces` on buyer app factory; gateway route under same `HttpJwtAuthorizer` in both buyer stacks (§D-D) |
| Query | `user_id` optional, exact `sub` match; empty or whitespace-only → **422**. `limit` default `20`, min `1`, max `100`; out-of-range or non-integer → **422** (FastAPI `Query(ge=1, le=100)`; non-integer parses as 422 by framework) |
| Order | Auth dep **401** (`CognitoAuthorizer`, `token_use=="id"` pin) → `_require_sub` **401** → admin-group **403** generic (`"Forbidden"`, groups only from validated claims) → handler. **Note:** FastAPI query validation 422 precedes the handler 403 (invites precedent: strict-body 422 before handler 403, Plan 55 §11) — recorded, not fought |
| Non-admin store access | **Store must NOT be read** for a non-admin (or unauthenticated/missing-sub) caller — asserted via counting fake (§5) |
| Response 200 | `{"traces": [{task_id, user_id, created_at, status, cap_usdc, spend_total_usdc, commits, blocked}], "count": <len(traces)>, "limit": <effective limit>, "user_id": <filter or null>}`, newest-first by `created_at` |
| Store fault | Generic **500** `"Trace service unavailable"`; exception text never echoed (invites `main.py:154-159` posture) |

### Privacy posture (decided explicitly)

- The response **does contain the raw `user_id` (`sub`)** —
  to **Admins only**, behind gateway JWT + server-side group
  check. This is the panel's purpose (per-user trace lookup);
  `sub` is an opaque pool id, not an email.
- **Audit log never contains a raw `sub`.** One structured
  line per read attempt: logger `buyer_api.traces`;
  `sha256(actor_sub)[:12]` actor fingerprint;
  `sha256(filter_user_id)[:12]` when a filter is present
  (else `filter=none`); `count`; outcome (`ok` / `forbidden` /
  `failed`). No message text, no commits content, no token
  material in any log line (L47 posture, Plan 55 §D5.1).

### Commits honesty (ADR 0001)

`commits` carry **no tool/amount fields** — commits have no
prices by construction (`schemas.py:7-8`), and per-tool
amounts are not retained by the ledger after settle
(`dynamo_ledger.py:132-137` REMOVE). `spend_total_usdc` is
the honest aggregate. The plan does not invent per-tool
attribution the data cannot support.

### Dynamo listing reality (MVP-scale, stated honestly)

- Sequential `Scan` pages over `task-ledger` filtering
  `sk = TRACE` (+ `user_id = <filter>` when given), followed
  by in-process sort `created_at` desc and truncation to
  `limit`.
- **Concrete scan budget (normative requirement):** listing
  must stop after a bounded budget of **10,000 scanned items**
  (configurable constant in `traces.py`, e.g.
  `MAX_SCAN_ITEMS = 10_000`); on budget exhaustion return
  what was collected so far, correctly sorted/truncated —
  never an unbounded scan, never a 500 for "too much data".
  The coder names the exact constant; the bound is the spec.
- This is MVP-scale correct. A GSI on `created_at` is future
  work requiring infra + `packages/**` decisions **outside
  this slice** — recorded, not built.

## D-D. Infra (both buyer stacks)

1. **Route:** `GET /admin/traces` `HttpRoute` on
   `BuyerLambdaStack` and `BuyerApiStack`, bound to the
   existing `HttpJwtAuthorizer` (same integration per stack,
   mirroring `InvitesRoute`). **Authorizer configuration
   unchanged** (issuer, `jwtAudience`, identity source).
2. **CORS:** add `CorsHttpMethod.GET` to `corsPreflight.allowMethods`
   in both stacks (existing origins/headers/expose/maxAge
   unchanged; no wildcard).
3. **IAM — no new actions beyond the ledger grant:**
   - Fargate: existing `grantReadWriteData` on `task-ledger`
     (`buyer-api.ts:76-77`) already covers TRACE `put_item` +
     `Scan` — verified, no change.
   - Lambda: **add an explicit task-ledger grant in
     `buyer-lambda.ts`** (decision: the Lambda variant must be
     correct standalone, not by inheritance from a sibling
     stack's grant on the shared role object). Mirror the
     Fargate form: `Table.fromTableName(this, 'TaskLedgerTable', 'task-ledger').grantReadWriteData(role)`.
   - No Cognito actions, no new tables, no GSI.
4. Seller stacks untouched. `KmsStack` untouched.

## D-E. Test plan (no live AWS/Cognito; fakes only)

### Buyer pytest (`apps/buyer-api/tests/` + root mirror)

| Leg | Assertion set |
|---|---|
| Default cap (§D-A) | Absent settings → `/chat` snapshot `per_turn_spending_usdc == 0.05` and ledger `set_cap` called with `0.05` (recording runner/ledger, no prior `PUT`); stored explicit `0.0` → cap `0.0`; stored custom (e.g. `0.07`) → cap unchanged. White-box: `AccountSettings().per_turn_spending_usdc == 0.05` and `isinstance(..., float)` |
| Endpoint 200 (§D-C) | Admin + seeded traces → exact response shape; newest-first order; `user_id` filter exact-match (non-matching excluded); `limit` truncation and default `20`; `count`/`limit`/`user_id` echo fields |
| Endpoint denials | Non-admin → 403 generic `"Forbidden"` **and counting fake proves store was not read**; unauthenticated → 401; missing/empty `sub` → 401; `access` token_use → 401 (pin covers new route via shared dep) |
| Endpoint validation | `limit=0`, `limit=101`, `limit=abc` → 422; `user_id=""` / whitespace → 422 |
| Endpoint fault | Exploding trace store → 500 generic `"Trace service unavailable"`, response contains no exception text |
| Chat integration (§D-B) | Fake runner outcome with commits + blocked → trace recorded with those payloads verbatim, `spend_total_usdc == cap − remaining` after release (settled spend only); no `message`/`text` keys anywhere in the stored trace; exploding trace store → `/chat` still **200** with normal response body |
| Store units | `InMemoryTraceStore` ordering/truncation/filter; `DynamoTraceStore` against a fake Table: `put_item` key `pk=TASK#<id>, sk=TRACE`; `Scan` pagination + filter + budget stop (budget exhaustion returns collected-so-far, no raise) |

Root mirror (`tests/test_buyer_hardening.py` — the mutmut-collected
mirror, §1 convention): flip the four old-default pins
(`:2411` → `0.05`, `:2556` → `0.05`, `:2684` empty payload →
`0.05`, `:2940-2943` unset-turn `set_cap`/`remaining_at_entry`
→ `0.05` and rename/restate the test so its name no longer
claims zero-cap); **keep** float-type pins (`:2412`, `:2695`)
and the `SettingsRequest()` default pin (`:2694` stays `0.0`
per §D-A). Add mirror legs for the endpoint denials (403 with
store-not-read via counting fake) and exploding-store `/chat`
200, mirroring the buyer-side predicates over the same seams.

### Infra tests (`infra/test/`, node:test harness)

- Both buyer templates: exactly **4** routes; exact route-key
  set now `['GET /admin/traces', 'POST /admin/invites',
  'POST /chat', 'PUT /settings']` (update `app-stacks.test.ts:277,284-288`
  and `lambda-stacks.test.ts:434-445`); every route still
  carries the JWT authorizer (existing loop assertions extend
  automatically — verify they iterate all routes).
- `EXPECTED_BUYER_CORS_CONFIGURATION.AllowMethods` →
  `['GET', 'POST', 'PUT', 'OPTIONS']` (`lambda-stacks.test.ts:285`),
  asserted on both buyer stacks via existing
  `assertBuyerCorsConfiguration`; seller stacks unchanged.
- Lambda template now carries the task-ledger grant
  (`task-ledger` + `dynamodb:PutItem`/`Scan` present in the
  buyer-lambda policy JSON standalone).

### Gates

`./scripts/gates/check.sh` exit 0 (behavior + mutation +
coverage + CRAP < 10 + import direction) **and** infra
`npm test` green. No live AWS/Cognito/LLM calls in any gate;
a model summary never replaces gate output (ADR 0005).

## D-F. Out of scope, touch list, delivery

**Touch list (only):**

- `apps/buyer-api/**` (new `traces.py`, `stores.py` default,
  `main.py` wiring + endpoint, tests)
- `infra/src/stacks/buyer-lambda.ts`, `infra/src/stacks/buyer-api.ts`
- `infra/test/**`
- `docs/plans/59-trace-panel-backend.md` (this doc)
- Root test mirrors: `tests/test_buyer_hardening.py` (named
  pins §D-E; any further root file only if re-grep proves it
  pins the old default)

**Explicitly NOT touched:** `apps/web/**` (frontend panel +
"por tarefa" label are a sibling slice), seller app/stacks,
`packages/**`, `features/**` (frozen — §4 proposals only),
`infra/runtime/**` (composition root; §D-B wiring lives in
`create_app` by design), `benchmarks/**`, `infra/src/main.ts`,
`KmsStack`, `DONT-MODIFY-desafio-agentic-payments-x402.md`.

**Benchmark economics:** unchanged (§1 — explicit caps
everywhere; nothing relies on the absent-settings default).
No pin outside touch scope is needed; if the coder's re-grep
finds one, it is flagged to the coordinator, never silently
changed.

**Delivery:** on QA pass under coordinator/human authorization
(pre-approved §0): commit + push `slice/trace-panel-backend`
+ PR to `main`. **Never push `main`, never merge, no deploy**
(deploy remains a coordinator/human step).

## 4. Gherkin delta proposal — PROPOSED ONLY (requires human freeze)

**No `.feature` file is written or edited in this slice.**
The specifier proposes, for a future human freeze review
(continuing the sequence after ACC-078 in
`features/008-cognito_login_and_invites.feature`):

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-079 | New user with no saved settings chats → effective per-turn cap is 0.05 USDC (ledger `set_cap` 0.05) | Human direction §0.1; prose leg of `features/007` ACC-055 concept |
| ACC-080 | Admin lists traces → newest-first, `user_id` filter + `limit` honored, commits carry no prices | §D-C; ADR 0001 |
| ACC-081 | Non-admin/unauthenticated trace read → 403/401, trace store not read, no trace content revealed | Plan 55 §D5 pattern; ACC-066 posture |
| ACC-082 | Trace-store failure during `/chat` finalize → chat still returns 200 (recording is off the critical path) | §D-B failure posture |

Human freezes (edits/approves) any of these before a future
coding slice binds them. Zero-delta on ACC-001…078 is the
gate requirement for this slice (verified §1: no frozen
binding asserts the absent 0.0 default — if the full gate
proves otherwise, stop and flag for freeze review; do not
edit `features/**`).

## 5. Risks & recorded trade-offs

- **R1 — Stored-0.0 vs absent confusion.** Users who
  explicitly saved `0.0` keep zero paid tools (§D-A);
  only never-saved accounts gain `0.05`. Accepted and
  test-pinned both directions.
- **R2 — Scan-based listing cost.** Bounded by the §D-C
  budget requirement (10,000 scanned items); beyond MVP
  scale a GSI is required (future slice, infra+packages).
  The bound is honest: truncated results, never an error.
- **R3 — Raw `sub` in admin responses.** Deliberate (§D-C):
  admins only, opaque pool id; logs stay fingerprint-only.
  Revisit if the Admins group ever widens beyond
  operator/instructor (Plan 55 R4 precedent).
- **R4 — Trace-write latency on `/chat`.** One `put_item`
  per completed turn, off the response-critical path on
  failure (§D-B). No async queue in this slice.
- **R5 — Lambda grant inheritance removed.** §D-D adds the
  explicit grant; first Lambda synth diff will show a new
  policy on the shared role — expected, reviewable, no new
  resource types (SCP posture unchanged).
- **R6 — Query-validation 422 precedes 403** for malformed
  `limit`/`user_id` from a non-admin (FastAPI framework
  order, Plan 55 §11 precedent). Accepted; the store-not-read
  property still holds on every path.

## 6. Human gate note

Direction pre-approved 2026-12-13 (§0): default `0.05` for
new users (backend owns the value; frontend label is a
sibling slice) and admin-scoped trace backend. **Any ACC
expansion is PROPOSED only (§4, ACC-079…082, requires human
freeze); this slice writes no feature files.** Changing any
D-A…D-F decision is a new gate decision, not coder
improvisation.

## 7. Handoff

```
goal: trace panel backend (GET /admin/traces + TRACE records at chat finalize) + absent-settings default cap 0.05 — spec: docs/plans/59 (this doc)
acceptance: ACC-001…078 zero-delta (verified §1); ACC-079…082 PROPOSED only, requires human freeze (§4); gates: ./scripts/gates/check.sh exit 0 + infra npm test
diff: docs/plans/59-trace-panel-backend.md only (spec-only; no code)
gates: N/A (no gate claimed for a spec; verification = anchors §1 re-checkable in worktree)
loops: 0
pending: human/coordinator approval → coder implements per §D-A..D-F touch list; frontend panel is a sibling web slice; deploy remains coordinator/human step
risks: R1–R6 (§5); headline: traces cannot be reconstructed from task-ledger (no user/time/status/commits retained) — buyer-api-owned sk=TRACE records are the only honest source
```

## 8. Slice outcome (coder, scoped runs only)

Implemented per §D-A..§D-F (no `features/**`, `packages/**`,
`apps/web/**`, seller, runtime, or benchmark changes):

- §D-A: `AccountSettings.per_turn_spending_usdc` default
  `0.0 → 0.05` (type stays `float`; `SettingsRequest` default
  stays `0.0`; stored explicit `0.0` still wins). Root-mirror
  pins flipped at the former :2411/:2556/:2684/:2940–2945 and
  the unset-settings test renamed (no longer claims zero-cap);
  float-type pins and the `SettingsRequest()` pin kept at 0.0.
- §D-B: new `buyer_api/traces.py` (`TraceStore` protocol,
  `InMemoryTraceStore`, `DynamoTraceStore` with `sk=TRACE`,
  `Decimal(str(...))` write / float read-back, bounded scan
  `MAX_SCAN_ITEMS = 10_000`). `create_app(trace_store=...)` with
  ledger-mirroring resolution: injected ledger ⇒ in-memory
  traces (no boto3 construction); dynamo backend reuses the
  ledger's already-resolved Table (single factory call).
  `/chat` records `{task_id, user_id, created_at, status,
  cap_usdc, spend_total_usdc, commits, blocked}` after
  `_release_unsettled`; recording failure is swallowed with one
  generic log line and `/chat` still returns 200. Message and
  assistant text are never recorded.
- §D-C: `GET /admin/traces` (admin-only): auth 401 → sub 401 →
  generic 403 (store not read, audit `forbidden`) → blank
  `user_id` 422 (audit `invalid`) → store fault generic 500
  `"Trace service unavailable"` (audit `failed`) → 200
  `{traces, count, limit, user_id}` newest-first (audit `ok`).
  Audit lines are fingerprint-only (`buyer_api.traces`); raw
  `sub` appears only in admin responses. Framework `limit`
  validation 422 precedes the handler (R6, accepted).
- §D-D: both buyer stacks gain `GET /admin/traces`
  (`TracesRoute`, same JWT authorizer) and CORS
  `AllowMethods ['GET','POST','PUT','OPTIONS']`;
  `buyer-lambda.ts` gains the explicit
  `task-ledger` `grantReadWriteData(role)` mirroring
  `buyer-api.ts` (Fargate IAM unchanged). Infra tests updated:
  route count 4 + exact route lists on both stacks, CORS pin,
  and a standalone-App assertion pinning the Lambda ledger
  grant without `BuyerApiStack` (shared-role grants synthesize
  into the Kms template, so the pin synths Lambda-only).

Scoped coder runs (verbatim tails; aggregate gates pending):

```
a. .venv/bin/python -m pytest apps/buyer-api/tests/test_admin_traces.py apps/buyer-api/tests/test_chat.py apps/buyer-api/tests/test_admin_invites.py apps/buyer-api/tests/test_ledger_composition.py -q
   126 passed in 4.14s
b. .venv/bin/python -m pytest tests/test_buyer_hardening.py -q
   358 passed in 3.19s
c. .venv/bin/python -m ruff check apps/buyer-api/src/buyer_api/traces.py apps/buyer-api/src/buyer_api/main.py apps/buyer-api/src/buyer_api/stores.py apps/buyer-api/tests/test_admin_traces.py tests/test_buyer_hardening.py
   All checks passed!
d. npm test (infra/)
   ℹ tests 79  ℹ pass 79  ℹ fail 0
```

Local note: infra gate d initially failed in this worktree
because the gitignored `apps/web/dist` build artifact was
absent (CDK `CannotFindAsset` at WebStack synth, before any
buyer assertion); a placeholder `index.html` was created
under that ignored path for the local run only (no tracked
file changed). A first version of the Lambda-grant assertion
also failed because shared-role grants synthesize into the
Kms template, not the BuyerLambda template; the shipped
assertion uses the standalone-App pin described above.

Final aggregate gates (`./scripts/gates/check.sh`: behavior +
mutation + coverage + CRAP + import direction) are run by
the principal/downstream roles — pending, not claimed here.
ACC-079…082 remain PROPOSED only (human freeze); no feature
files were written. No commit made by the coder.

## 9. Gauntlet completion (principal, 2026-12-13)

Sequence: specifier → coder → cleaner → architect → hardender →
QA, with one loop-back (below). Cleaner fixed two CRAP failures
by behavior-preserving extraction (`DynamoTraceStore.list_traces`
14.01 → 6.0; `_resolve_trace_store` 10.27 → 5.0; touched-scope
max 8.0 after fix, duplication PASS). Architect PASS (4 import
contracts KEPT, no boto3 at module load). Hardender PASS after
adding mirror/buyer pins (traces 152/152, stores 10/10 killed).

Loop 1 (cause: equivalent mutants `main.x_create_app` `_19/_23`):
the `dynamo_client=` kwarg at the `create_app` call site was
proven dead in every reachable execution; coder removed it
(helper signature/fallback unchanged), cleaner recheck PASS,
architect CONFIRM PASS, hardender re-run: `buyer_api.main`
405 killed / 0 survived. Loop closed at 1/2.

QA PASS (clean context, public interfaces only): frozen suite
`pytest features/` 68 passed / 20 skipped (all pre-existing
unbound baseline skips, none counted as pass) / 0 failed —
zero-delta on ACC-001…078; independent TestClient probes ALL
PASS (absent→0.05, stored 0.0 wins, admin 200 shape/order,
403/401/422 legs, store-not-read, exploding-store postures);
infra `npm test` 79/79.

Principal aggregate gates (verbatim summary):

```
PASS test
PASS lint
PASS complexity
PASS deps
PASS duplication
PASS mutation
CHECK_EXIT:0        (mutation: survived=0 unchecked=0)
infra npm test: tests 79, pass 79, fail 0 (exit 0)
```

Delivery: commit + push `slice/trace-panel-backend` + PR to
`main` under the pre-approved human direction (§0). Never
push `main`, never merge, NO deploy (coordinator deploys
BuyerLambda on top). ACC-079…082 remain PROPOSED only,
requires human freeze. Frontend panel + "por tarefa" label
remain the sibling web slice.
