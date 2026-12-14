# 62 — Config-load investigation: settings never load after login

> **Status: INVESTIGATION COMPLETE (research-only slice, 2026-12-13).
> No code changed.** Symptom (human, 2026-12-13): the frontend does
> not seem to load configurations after login/refresh. Coordinator
> preview (PUT-only backend, frontend adopts only the PUT echo) is
> **confirmed** by code audit, route inventory, and a deterministic
> local reproduction with fake auth (no deployed-stack mutation, no
> real user data). Findings filed as GitHub issues #73 (bug) and #74
> (QA/e2e proposal). This document is the evidence record, root
> cause, proposed fix shape, and e2e design; the fix itself needs
> its own spec + frozen acceptance + human gate (ADR 0005).
>
> Evidence base: `AGENTS.md`; `docs/adr/0005-locked-agent-directives.md`;
> `apps/buyer-api/src/buyer_api/main.py` (settings routes,
> `_settings_snapshot`/`_merged_settings`/`_settings_payload`) +
> `stores.py`; `apps/web/src/apiClient.ts`, `App.tsx`,
> `components/SettingsPanel.tsx`, `types.ts`;
> `infra/src/stacks/{buyer-api,buyer-lambda}.ts` (gateway routes);
> `infra/runtime/buyer-api/app.py` (production composition);
> `docs/plans/55-cognito-login-invites.md` §D3/§D6 (memory-only
> tokens, gate Q5); `docs/plans/58-frontend-redesign.md` §D2/§D4/§D6
> (SettingsPanel after redesign: collapsible wrapper, children stay
> mounted, dirty-only PUT + echo adoption frozen byte-compatible);
> `features/002` (ACC-058…061), `003` (ACC-008…014), `004`
> (ACC-015…024), `007` (ACC-053…057, 066), `008` (ACC-072…078);
> Plan 30 §8/§10 (ACC-067…071, ACC-070 dirty-only + echo adoption);
> challenge anchors in `DONT-MODIFY-desafio-agentic-payments-x402.md`
> L46, L48, L69–L72, L75–L81 (read-only, quoted verbatim where used).

## Verdict in one line

**Root cause: no settings-read path exists anywhere in the stack — the backend exposes only `PUT /settings` (no GET, gateway included) and the frontend's first truthful settings state is the PUT echo, so stored per-user settings are invisible after every login while chat enforcement silently keeps using them.**

## 1. Evidence

### 1.1 Backend route inventory (a)

`create_app` in `main.py` registers exactly four routes:

| Route | Handler | Settings-relevant? |
|---|---|---|
| `POST /chat` | `chat` | Reads settings server-side per turn via `_settings_snapshot` (fresh copy, defaults when unset — Plan 59 default cap 0.05) and copies the cap into the ledger **before** the runner |
| `PUT /settings` | `put_settings` | Partial-merges `_merged_settings(stored, payload)`, saves, returns `_settings_payload(saved)` (all four fields) |
| `POST /admin/invites` | `post_invite` | No |
| `GET /admin/traces` | `get_traces` | No (admin-only traces, Plan 59) |

There is **no `GET /settings`** (or any other settings read). The only
two readers of the store are `_settings_snapshot` (internal, per-turn)
and `put_settings` (read-then-merge for the echo). `_settings_payload`
exists solely as the PUT response shape.

Gateway parity: both buyer stacks register only `PUT /settings` under
the `HttpJwtAuthorizer` (`buyer-api.ts` SettingsRoute PUT;
`buyer-lambda.ts` SettingsRoute PUT). A future `GET /settings` must be
added in **both** stacks, not only in the FastAPI app.

### 1.2 Frontend initial state source on login (b)

`apiClient.ts` exports exactly three calls: `sendChatMessage`
(`POST /chat`), `saveSettings` (`PUT /settings`, dirty-fields-only
body), `createInvite` (`POST /admin/invites`). No loader exists; the
module header still describes the contract as "POST /chat, PUT
/settings".

`SettingsPanel.tsx` initial state is **blank, not defaulted and not
loaded**:

- `spendInput`/`postalInput`/`shippingInput` start as `""`;
  `firstPurchase` starts as `[]`; all dirty/cleared flags false.
- The `useEffect` on `resetEpoch` re-blanks every field. `App`
  bumps `tokenEpoch` on every login (`applySignedInToken`) and every
  sign-out/expiry (`clearSession`), so each login deterministically
  resets the panel to blank.
- The panel's only truthful-values path is `adoptEcho(echo)` after a
  **successful** `saveSettings` in the current page session — it sets
  all four inputs from the PUT echo and clears dirty flags.
- The redesigned shell (Plan 58) changes none of this: the
  `CollapsiblePanel` wrapper keeps children mounted-but-hidden, and
  the settings logic is frozen byte-compatible ("dirty-only PUT,
  echo adoption" — Plan 58 §D6 item 7). Collapsed-by-default hides
  the panel; it is not the cause — opening it shows blanks.

Rendered consequences on a fresh login: spend-cap input empty;
postal code empty; shipping select on the `""` placeholder
("keep current" copy) instead of the stored method; all
first-purchase checkboxes unchecked. The backend default
(`AccountSettings.per_turn_spending_usdc = 0.05`, `stores.py`) is
never shown either — blank does not mean "0.05", it means "unknown".

### 1.3 Refresh behavior under memory-only tokens (c)

Plan 55 §D3/§D6 (human gate Q5: memory-only tokens accepted): tokens
live in React state, Amplify persistence is cleaned up at configure
time (`configureAuth()` in `App.tsx`, `lib/auth.ts`), the app never
restores a session at boot, and `authView` boots at `"signIn"`. So a
page reload returning to the sign-in screen is **by design**, not
part of the bug. The bug leg is the second half: after re-login,
`applySignedInToken` bumps the epoch, the panel re-blanks, and no
load ever runs — the symptom "does not load configs after
login/refresh" is exactly this composition.

### 1.4 Deterministic local reproduction

Fake `verify_fn` (`token-a` → `user-a`, `token_use: "id"`),
in-memory settings store and ledger, spy runner recording the real
`TurnRequest`; run with `uv run python` against the buyer app only.
No network, no LLM, no AWS, no `.env` values read.

```
== route inventory (OpenAPI) ==
/admin/invites ['post']
/admin/traces ['get']
/chat ['post']
/settings ['put']

== seed stored settings via PUT ==
200 {'postal_code': '01310-000', 'shipping_method': 'express',
     'customer_profile': {'first_purchase': ['libre_store', 'mara_stores']},
     'per_turn_spending_usdc': 0.03}

== read them back (what the frontend would need on login) ==
GET /settings (authenticated)   -> 405 Method Not Allowed
GET /settings (no auth)         -> 405 Method Not Allowed

== chat enforcement uses the stored cap despite the blank UI ==
POST /chat -> 200
runner snapshot: postal=01310-000 shipping=express
                 profile={'first_purchase': ['libre_store', 'mara_stores']} cap=0.03
ledger remaining at runner entry == 0.03

== API-level keep-all echo (the UI never asks) ==
PUT {} -> 200 full merged echo (all stored values preserved)

== post-relogin profile edit from blank initial [] ==
PUT {customer_profile: {first_purchase: ['china_store']}} -> 200
stored profile now: {'first_purchase': ['china_store']}   # libre/mara dropped

== partial-merge safe leg ==
PUT {postal_code: '20040-020'} -> other fields preserved

== zero-cap semantics ==
PUT {per_turn_spending_usdc: 0.0} -> stored 0.0; next chat snapshot cap == 0.0
```

### 1.5 Exact UX failure decomposition (d)

| Interaction after re-login | Stored data fate | Why (code) |
|---|---|---|
| Open panel, press Salvar untouched | **Safe** — client blocks ("no changes" local error, empty patch never sent) | `SettingsPanel.handleSave`: empty patch → local error return |
| Edit only postal code / shipping / cap, save | **Safe** server-side — partial merge preserves unseen fields; echo adoption then reveals all stored values truthfully for the rest of the page session | `_merged_settings` present-fields-replace; `adoptEcho` |
| Toggle **any** first-purchase checkbox, save | **CLOBBER** — `customer_profile` is whole-dict replace from the visible list, which starts at `[]`; previously stored stores not re-checked are dropped (reproduction §1.4) | `handleSave` sends `{first_purchase: [...firstPurchase]}`; `_present_or` replaces the dict wholesale |
| View/understand the governing ceiling | **Invisible** — stored cap (incl. a stored `0` = purchases disabled) renders blank; user cannot distinguish "0.05 default", "0.03 stored", "0 stored" | blank initial state; no loader |
| Chat while panel shows blank | **Enforcement intact** — backend re-reads the store per turn; displayed blank never reaches the ledger | `_settings_snapshot` + `set_cap` before runner (`main.py` chat handler) |

So: stored cap invisible (yes), display resets to blank rather than
to a default (yes — not even the 0.05 default is shown), overwrite
risk on save is **real but narrow** — precisely the
`customer_profile` whole-replace leg, fed by the blank initial
checkbox state. The cap/postal/shipping legs are protected by
dirty-only omission + server partial merge, which is the Plan 30
G1(b) design working as intended **within** a session where the
echo has been adopted; the load gap is what breaks its premise
("preserves stored values this UI never saw" — the UI also never
*shows* them, so the profile leg cannot preserve what it cannot
see).

### 1.6 Adjacent finding: production store wiring

`infra/runtime/buyer-api/app.py` (shared by both the Fargate and
Lambda Dockerfiles) calls `create_app(verify_fn=..., turn_runner=...,
cognito_admin=...)` with **no `settings_store`**, so the factory
default `InMemorySettingsStore` is used in production: settings
survive only for the life of the process carrying the request. The
`user-settings` DynamoDB table is provisioned RETAIN
(`infra/src/main.ts`) but no DynamoDB settings-store implementation
exists in `apps/buyer-api` (the `SettingsStore` protocol in
`stores.py` has only the in-memory implementation). This is
adjacent to, not the root cause of, the reported symptom (the read
path is missing even within one process), but the fix slice must
decide durability explicitly: a GET that reads a process-local
store still loses settings across cold starts/instances, and the
e2e "re-login persists" leg (§3) is only meaningful if GET and PUT
share a store whose lifetime the test asserts.

## 2. Proposed fix shape (for the fix slice's spec; not this slice)

1. **Backend:** `GET /settings` in `create_app`, same auth
   dependency + `_require_sub` as PUT (401 before any store read —
   L71 pattern), returning `_settings_payload(_settings_snapshot(
   resolved_settings, sub))`: stored values when present, the D5
   defaults (null postal/shipping, empty profile, 0.05 cap) when
   unset. Own-user only — the `sub` comes from validated claims,
   never from the request (ACC-066 isolation property).
2. **Gateway:** register `GET /settings` under the same
   `HttpJwtAuthorizer` in both stacks (`buyer-api.ts`,
   `buyer-lambda.ts`), mirroring the PUT `SettingsRoute`.
3. **Frontend:** `loadSettings(token)` in `apiClient.ts` (same
   `requestJson` error taxonomy); `SettingsPanel` loads on
   mount/`resetEpoch` using the existing `resolveToken` refresh and
   adopts via the existing `adoptEcho`; 401 on load routes through
   the existing `onError` → session-expired handling in `App`.
   Dirty-only PUT semantics stay byte-compatible (Plan 58 §D6).
   Guard the submit path while loading/not-yet-loaded so a blank
   form can never be saved over stored values (the profile
   whole-replace hazard, §1.5) — e.g. disable Salvar until the load
   settles, failed loads keep the panel in its current blank-but-
   blocked state rather than silently editable.
4. **Zero-cap preservation (L46):** a stored/explicit `0.0` must
   round-trip and render as `0` — never coerced to blank or to the
   0.05 default (ACC-020 semantics: zero disables purchases).
5. **Store durability decision (from §1.6):** confirm the deployed
   composition injects the intended `SettingsStore`; if durable
   per-user persistence is required for the deployed smoke (§3),
   implement the DynamoDB-backed store against the existing
   `SettingsStore` protocol (table already provisioned) as an
   explicit slice decision — do not let the GET silently paper over
   process-local storage.
6. **Frozen acceptance before coding (ADR 0005; human gate assigns
   ids after ACC-078):** own-user GET returns stored values;
   unset-account GET returns defaults; unauthenticated GET → 401
   with no store read; cross-account GET never returns another
   account's settings; zero-cap round-trip renders `0`; frontend
   load-on-login adopts all four fields; profile edit after load
   preserves previously stored stores.

Requirement anchors: L46 (ceiling configured outside chat,
backend-controlled — *"Zero desativa compras"*); L48 (token
validated on every route that configures the ceiling);
L71/L72 (access test + budget records identify the ceiling
configured outside chat). Verbatim challenge text stays in the
read-only file; quotes here are anchors, not edits.

## 3. E2E design (issue #74)

One deterministic browser flow; the load-bearing step is marked †.

1. Sign in (DEV-shim token locally; fake session in harness).
2. Open Configurações → stored cap/postal/shipping/profile visible
   (seeded via API beforehand).
3. Edit the per-task cap to a distinctive value (0.03) → Salvar →
   success copy + echo adopted.
4. Reload → sign-in screen (memory-only, expected) → sign in again.
5. † Reopen Configurações → the 0.03 cap and all other stored
   fields still shown. **This step fails on today's code** (blank)
   and is the regression proof for issue #73.
6. Chat respects the configured cap: insufficient-ceiling leg per
   enunciate L80 — with the panel-set 0.03 cap, after a 0.03 spend
   the additional 0.02 consultation is blocked **pre-signing** even
   if the chat asks to spend more; blocked entry renders verbatim,
   no commit for the blocked call (ACC-016/021/060 ledger
   semantics, now driven from the panel value end-to-end).
7. Invite panel: present for an admin session, absent otherwise;
   (fake-seam) submit smoke only.
8. Sign out → sign-in screen; chat unreachable without fresh login
   (backend 401 remains truth, ACC-077).

**Variants.** (i) *Deterministic local (preferred, gate-shaped):*
Vite dev/preview against a locally composed buyer app (fake
`verify_fn`/store/spy runner through the existing `create_app`
seams; DEV shim gate in `AuthScreen` already exists for the
unconfigured case) or an equivalent jsdom harness driving `App` +
`apiClient` against that app. No LLM (canned reserve/block
outcomes), no AWS, binary exit. (ii) *Deployed smoke (one, manual):*
throwaway invited user on the deployed stack through steps 1–5, 8;
recorded in the slice handoff as operator verification, never as
gate output (Plan 55 §5 precedent) — and only meaningful once §1.6's
durability question is answered.

**Panels/flows covered:** Conta (email/sign-out leg), Configurações
(load †, edit, echo, persistence, zero-cap render), chat (cap
enforcement + blocked rendering), Convidar usuário (admin-gated
visibility leg). Out of scope: seller surface (must stay
unauthenticated, ACC-078), real Cognito password flows, LLM quality.

## 4. Requirement-coverage value assessment

Existing coverage audit (no duplicate claims):

| Source | What it proves | Why it cannot see this bug |
|---|---|---|
| ACC-008/012 (003) | Backend re-reads panel settings per task/new session | Seeds via API/store; asserts chat-time reads, never a read-back surface |
| ACC-055/057 (007) | Turn runs under configured cap; invocation built fresh from settings | Same seeding direction (write → chat), no UI load leg |
| ACC-056 (007) | Panel save requires auth; stored per account; chat never mutates settings | Save-direction only — the PUT that works today |
| ACC-058/060/061 (002) | Fresh cap per task; change applies next task; settings persist across sessions | "Persist across sessions" is asserted at the store/chat level, UI-visible load never required — arguably the nearest miss: the *user-visible* half of ACC-061 persistence is untested |
| ACC-066 (007) | Cross-account isolation (403, no reveal) | Chat-leg; no settings-read surface exists to leak through (yet — the new GET needs its own leg, §2.6) |
| ACC-015…024 (004) | Ledger/hook cap mechanics incl. zero cap (ACC-020), insufficient-cap block (ACC-016/021) | Below the UI entirely |
| ACC-067…071 (Plan 30; ACC-070 dirty-only + echo adoption) | Frontend save semantics within a page session | Echo adoption is exactly the masking path: after any save the panel looks correct until reload |
| ACC-072…078 (008) | Invites (072–075), first-login password (076), sign-out (077), seller openness (078) | No settings-load or re-login-persistence scenario |

Requirement mapping for the proposed e2e (added value column):

| Enunciate | Existing | Added by §3 e2e |
|---|---|---|
| L46 configure ceiling outside chat; zero disables | ACC-020/024 (ledger) | Configure-in-panel → reload → same ceiling, zero renders as 0 |
| L48 token validated on ceiling routes | ACC-053…056 | New GET 401 leg through the real composition |
| L69 free public seller info | ACC-078 + seller ACCs | Untouched (scope guard) |
| L71 access test 401/200 | ACC-053/054 | Browser leg after sign-out/re-login |
| L72 budget records identify configured ceiling | ACC-055/057/061 | Ceiling identifiable **by the user** after re-login |
| L75–L81, esp. L80 insufficient ceiling (0.05 vs 0.03; 0.02 blocked pre-signing) | ACC-016/021/060 | Panel-set value drives the block end-to-end |

**Verdict: high added coverage value, low duplication.** This bug
class (missing read path masked by write-echo adoption) is
structurally invisible to every existing layer: backend ACCs never
need a read surface, frontend ACC-070 passes *because* the echo
works, and no browser-composition test exists. The local variant is
cheap and deterministic because the seams (fake `verify_fn`, DEV
shim, spy runner, vitest/jsdom harness) already exist. Recommendation:
adopt — first increment can be component-level load-adoption tests
(frontend unit + backend GET legs under the new frozen ids), with
the §3 browser flow as the durable regression guard; per ADR 0005
the model-written tests supplement, never replace, the frozen
acceptance.

## 5. Risks / open questions for the freeze gate

- **R1 — Load-vs-edit race:** a slow GET landing after the user
  starts typing must not clobber dirty input (adopt only when no
  field is dirty, or disable Salvar until load settles — fix-slice
  decision, §2.3).
- **R2 — Durability (§1.6):** if the deployed store stays
  process-local, the deployed smoke can pass by luck (same warm
  instance) and fail intermittently; the gate should decide the
  store scope before the smoke is promised.
- **R3 — Defaults semantics:** unset-account GET returning 0.05
  makes the panel show 0.05 for never-configured users — correct
  (backend default, Plan 59 §D-A) but it changes today's blank
  first-run UX; copy stays "por tarefa" (Plan 58 §D4), no new words
  needed.
- **R4 — E2E harness weight:** full browser runner vs jsdom
  composition is a cost decision for the freeze (issue #74);
  either way the † step must drive the real `App` composition and
  a real store round-trip, not a mock that re-implements the echo.

## Handoff

```
goal: INVESTIGATION slice — confirm/deny config-not-loaded-after-login; file bug + QA issues; evidence doc. No code changes.
acceptance: symptom verified end-to-end (route inventory + frontend state audit + local fake-auth repro, §1.4); fix shape + e2e design + coverage verdict recorded (§§2–4); issues #73 (bug) + #74 (QA/e2e) filed on luiztosk/desafio-2
diff: docs/plans/62-config-load-investigation.md only (branch docs/config-load-investigation; PR, no merge)
gates: N/A (research-only; verification = code anchors + repro output in §1.4, re-runnable with uv run python against create_app + fake verify_fn)
loops: 0
root cause: no settings-read path exists — backend/gateway expose PUT /settings only and the frontend adopts settings solely from the PUT echo, so stored settings are invisible after every login (chat enforcement unaffected; profile whole-replace edit can clobber unseen stored stores)
coverage verdict: HIGH added value, low duplication — no existing ACC can see this bug class; local deterministic e2e variant recommended (issue #74)
pending: human gate to freeze fix acceptance ids (after ACC-078) + store-durability decision (§1.6); fix slice (backend GET + both gateway stacks + frontend load) and e2e slice sequenced after freeze (ADR 0005)
risks: R1 load/edit race, R2 process-local prod store, R3 first-run default-display change, R4 e2e harness weight (§5)
```

## 6. Fix slice spec (issue #73) — durability decision + acceptance proposal

> Written by gauntlet_specifier investigation (2026-12-14, transcribed
> by gauntlet_main after the specifier hit its step cap before writing);
> human authorization for this slice is the overnight coordinator relay
> (issue → fix flow; PR delivery, no merge/deploy). `features/*.feature`
> is **not** edited by this slice: the ACC ids below are a proposal for
> the coordinator/human freeze gate (ADR 0005). Note: ACC-079…086 are
> already taken by `features/009-per-store-pricing.feature`, so the next
> free working ids are **ACC-097…**.

> **Collision-resolution note (2026-12-14, human freeze relay):**
> ACC-087..090 are frozen to Plan 60 budget degradation
> (`features/010-budget-degradation.feature`), ACC-091..096 are
> reserved by Plan 63 proposals, and the config-load proposal in
> this document is renumbered to **ACC-097…**. It remains proposed
> pending its own freeze; no feature file is written for the
> config ACCs.

### 6.1 Durability DECISION: DynamoSettingsStore over `user-settings`

**Decision: implement `DynamoSettingsStore`** against the existing
RETAIN `user-settings` table (PK `user_id` (S) = token `sub`,
`infra/src/main.ts:33-39`), and inject it in production via the
env-driven composition (§6.3). Rationale: today's production
composition (`infra/runtime/buyer-api/app.py:165-169`) injects no
`settings_store`, so `create_app` falls back to process-local
`InMemorySettingsStore` — settings die on Lambda freeze/thaw, Fargate
replacement, and multi-instance balancing, making any GET-only fix
pass a warm-instance smoke by luck (R2). The table is already
provisioned; the `LEDGER_BACKEND`/`_dynamo_client_for` lazy-boto3
precedent (`main.py:287-366`, `traces.py` Decimal helpers) gives the
exact shape to mirror. **Rejected:** in-memory-only GET (papers over
process-local storage; the coordinator-deployed BuyerLambda makes
in-memory durability meaningless).

### 6.2 Backend contract

- `GET /settings` in `create_app`, adjacent to `PUT /settings`: same
  `auth_dependency` (`CognitoAuthorizer`: gateway JWT + backend verify,
  `token_use == "id"` at `auth.py:69`) + `_require_sub` (401 before any
  store read). No `sub`/query parameter is ever accepted.
- Returns `_settings_payload(_settings_snapshot(resolved_settings, sub))`:
  stored values when present; `AccountSettings` defaults when unset
  (`postal_code=None`, `shipping_method=None`, `customer_profile={}`,
  `per_turn_spending_usdc=0.05`). A stored/explicit `0.0` round-trips
  as `0.0` — never coerced to blank or to `0.05` (L46, ACC-020).
- `DynamoSettingsStore` lives in `stores.py` beside
  `InMemorySettingsStore`; no boto3 import at module level. Table is
  structural: `get_item(Key={"user_id": sub}, ConsistentRead=True)`,
  `put_item(Item=...)` full replace. Item fields: `user_id`,
  `postal_code`, `shipping_method`, `customer_profile` (deep-copied,
  numbers recursively `Decimal(str(...))`, bool preserved),
  `per_turn_spending_usdc` as `Decimal(str(float))`. `get`: missing
  item → `None`; partial item → defaults for absent fields; explicit
  null postal/shipping preserved; Decimal read-back → `float`.
  `save` returns the saved settings (callers already partial-merge via
  `_merged_settings` — exact `InMemorySettingsStore` semantics).

### 6.3 Composition (pinned precedence)

New `_resolve_settings_store(settings_store, *, ledger=None,
settings_table=None, environ=None)` + keyword-only
`create_app(..., settings_table=None)` (mirrors the trace-store seam):

1. injected `settings_store` wins;
2. injected `settings_table` → `DynamoSettingsStore(settings_table)`;
3. injected `ledger` → `InMemorySettingsStore` (test precedent);
4. `LEDGER_BACKEND` memory/unset → `InMemorySettingsStore`;
5. `LEDGER_BACKEND=dynamo` → `DynamoSettingsStore` over its **own**
   `user-settings` Table via `_dynamo_client_for(env, None, ...)` with
   `DYNAMODB_USER_SETTINGS_TABLE` (default `"user-settings"`).

The ledger `dynamo_client` is **never** reused for settings: it is a
`task-ledger` (`pk`/`sk`) fake in existing composition tests
(`FakeDynamoTable.get_item` expects `Key={pk, sk}`, no `put_item`) and
writing `user_id` items into that schema would be wrong in production.
`create_app` resolves the ledger **before** settings so unknown-backend
`ValueError` and factory-boom behavior are unchanged. Allowed named
test adjustments (inject `settings_store=InMemorySettingsStore()` in
the test body only, assertions unchanged):
`test_c_dynamo_end_to_end_via_fake` and `test_g_factory_via_create_app`
(`apps/buyer-api/tests/test_ledger_composition.py`),
`test_ledger_composition_dynamo_via_create_app_and_fake` and
`test_tracemirror_create_app_dynamo_single_table_factory_call`
(`tests/test_buyer_hardening.py`). `infra/runtime/buyer-api/app.py` is
untouched: stacks already set `LEDGER_BACKEND=dynamo`, so the env path
(5) wires production. `.env.example` already carries
`DYNAMODB_USER_SETTINGS_TABLE` (line 20) — no new env names.

### 6.4 Gateway + infra grants

- `GET /settings` `HttpRoute` (construct id `SettingsGetRoute`) in
  **both** `buyer-api.ts` and `buyer-lambda.ts` under the same
  `HttpJwtAuthorizer`, mirroring PUT `SettingsRoute`. CORS already
  allows GET — unchanged.
- Both stacks: env `DYNAMODB_USER_SETTINGS_TABLE: 'user-settings'`;
  least-privilege grant
  `dynamodb.Table.fromTableName(this, 'UserSettingsTable', 'user-settings').grantReadWriteData(<buyer role>)`
  (Fargate: `taskDefinition.taskRole`; Lambda: shared `role`),
  mirroring the existing `task-ledger` grant.

### 6.5 Frontend contract (R1-safe)

- `loadSettings(token)` in `apiClient.ts`: GET via the existing
  `requestJson`/`ApiError` taxonomy, no body.
- `SettingsPanel` gains `loadState: "loading" | "loaded" | "failed"`.
  One effect on `[resetEpoch]`: blank all fields (existing behavior),
  set `loading`, clear messages, load with the token resolved exactly
  like the save path (`resolveToken()` when present/non-empty, catch →
  prop token), with a cleanup-cancelled flag discarding stale
  responses.
- **While `loadState !== "loaded"`, every input/select/checkbox,
  Limpar button, and Salvar is `disabled`**, and `handleSave`
  early-returns unless `loaded`. This closes R1 by construction: no
  blank form can be submitted or edited over stored values.
- Success → existing `adoptEcho(payload)` + `loaded` (zero renders
  `"0"` via the existing `String(...)`). `401` → `failed` +
  `onError(ApiError)` (App expires the session, existing path).
  Non-401 failure → `failed` + panel-local honest copy only (no
  `onError`): `Não foi possível carregar suas configurações. Saia e
  entre novamente para tentar outra vez.` No retry button; recovery
  is the next `resetEpoch` (re-login). Dirty-only PUT semantics are
  byte-unchanged; the first-purchase checkbox now operates on the
  loaded list, so the §1.4 clobber cannot recur.
- Test harness: `SettingsPanel.test.tsx` mock gains
  `loadSettings: vi.fn()` with resolved defaults in `beforeEach`;
  existing copy/save tests await load settlement before interacting
  (their save-call assertions are unchanged).

### 6.6 Proposed frozen acceptance (ACC-097…, pending human freeze)

Own-user GET returns stored values; unset-account GET returns
defaults (null/null/`{}`/0.05); no-token and bad-`token_use` GET → 401
with **no store read** (spy store); cross-account GET never returns
another account's settings; zero-cap round-trip (backend) and renders
`0` (frontend); store parity memory vs dynamo-fake (missing → `None`,
save/get incl. nulls/profile/zero, overwrite, partial item);
frontend load-on-login populates all four fields;
checkbox-toggle-after-load preserves previously stored stores
(§1.4 regression); load failure shows the honest error and blocks
save (inputs disabled); 401-on-load expires the session; gateway GET
route registered in both stacks + env/grant pins (infra jest).

### 6.7 Scope + TDD order

Touch only: `apps/buyer-api/**`, `apps/web/**`,
`infra/src/stacks/buyer-*.ts`, `infra/test/**`, root `tests/` mirrors,
this Plan 62 append, `.env.example` names only (none new). Never
seller/packages/benchmarks/`features/` text (flag ACC needs instead).
Coder order: (1) failing backend test — authenticated GET → 405 today
(§1.4) + red dynamo-fake store tests; (2) failing frontend tests —
load populates, checkbox-after-load preserves, inputs disabled
pre-load; record repro-before evidence; (3) backend GET +
`DynamoSettingsStore` + composition + infra; (4) `loadSettings` +
panel load; (5) the four named test injections (§6.3); (6) full gates.

```
goal: FIX slice issue #73 — GET /settings + DynamoSettingsStore + frontend load-on-login (Plan 62 §6 spec)
acceptance: proposed ACC-097… (human freeze gate; features/ untouched this slice)
diff: pending coder
gates: pending coder
loops: 0
pending: human/coordinator freeze of ACC-097… + the four named composition-test injections (§6.3)
risks: R1 closed by disabled-until-loaded (§6.5); R2 closed by Dynamo decision (§6.1); R3 first-run shows 0.05 default (intended, Plan 59)
```

## 7. Fix slice outcome (issue #73, gauntlet complete)

> Executed 2026-12-14 on branch `slice/settings-load` under the
> overnight coordinator relay (issue → fix flow; PR delivery, no
> merge, no deploy — coordinator deploys BuyerLambda + publishes web).
> Sequence: specifier → gauntlet_main transcription (§6) → coder
> (repro-first TDD, resumed twice at its step cap) → cleaner →
> architect → hardender → QA. Downstream roles received diff + raw
> gate output only.

**Repro-before (recorded by coder, pre-implementation):** backend
authenticated `GET /settings` → `405 Method Not Allowed`
(§1.4 inverted proof target), 22 new tests red; frontend 6 new load
legs red (load populates / checkbox clobber / disabled / failure /
401). **Repro-after (QA independent public-HTTP run):** unset GET →
200 defaults (`null/null/{}/0.05`); PUT-seeded GET returns stored
values exactly; cross-user GET → defaults only; zero-cap `0.0`
round-trips and reaches the chat snapshot; no-token / access-token /
missing-sub GET → 401 with zero spy-store reads; dynamo-fake parity
(missing → `None`, `Decimal("0.0")` preserved, partial item →
defaults) confirmed.

**Durability decision (§6.1):** `DynamoSettingsStore` over the
existing RETAIN `user-settings` table, injected in production by the
env-driven composition (`LEDGER_BACKEND=dynamo` + own
`DYNAMODB_USER_SETTINGS_TABLE` table; ledger client never reused).
In-memory remains for local/tests. Both buyer stacks gained the
`GET /settings` route, the env var, and a least-privilege
`grantReadWriteData` on `user-settings` for the buyer role.

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test / PASS lint / PASS complexity / PASS deps / PASS
duplication / mutation survived=0 unchecked=0 PASS`. TS suites:
web 66/66 + typecheck, infra 81/81. Frozen suite (QA):
`uv run pytest features -q` → 76 passed, 20 skipped (pre-existing).
First gate run failed duplication (0.84% > 0.8%, new stores/traces
clone — cleaner deduped by importing the traces helpers, PASS
0.74%) and mutation (16 survived / 12 unchecked, all in new code —
hardender killed all; root-mirror pins in `tests/` are load-bearing
under mutmut). Architect PASS (deps 4/4 kept; private-helper debt
flagged non-blocking). QA verdict: **PASS**, 0 loop-backs to coder.

**Loops:** duplication 1 (cleaner, first pass); mutation 1
(hardender apps-only pins → mirrored to root `tests/`); coder
test-side fixes 3 (sentinel helper, save-regression value pin after
load adoption, ruff literal). No cause reached the 2-loop cap.

```
goal: FIX slice issue #73 — GET /settings + DynamoSettingsStore + frontend load-on-login (Plan 62 §6 spec)
acceptance: proposed ACC-097… (§6.6) verified by QA through public interfaces; frozen ACC-001…086 green (76 passed/20 skipped); features/ untouched — human freeze of ACC-097… still pending
diff: apps/buyer-api (main/stores + test_settings_load.py + composition injections), apps/web (apiClient/SettingsPanel+tests), infra buyer stacks+tests, tests/test_buyer_hardening.py mirrors, this plan — PR on slice/settings-load, no merge, no deploy
gates: check.sh exit 0 — PASS test/lint/complexity/deps/duplication/mutation (survived=0 unchecked=0); web 66/66+typecheck; infra 81/81
loops: duplication 1 (cleaner), mutation 1 (hardender mirror), coder test-side 3; QA bounce 0
pending: human/coordinator freeze ACC-097… into features/ (separate gate); coordinator deploys BuyerLambda + publishes web + deployed smoke (§3 of §3-variant-ii, incl. re-login persistence leg now meaningful on Dynamo)
risks: Dynamo parity proven vs fake table, not live AWS; web load legs mock apiClient (mitigated by QA backend HTTP run); duplication margin 0.74% vs 0.8% ceiling — watch next slices; stores->traces private-helper import flagged by architect as debt (extract to neutral module when next touched)
```
