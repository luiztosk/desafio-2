# 30 — Web UI slice: buyer chat front door consumer (`apps/web`)

> **Status: DRAFT — awaiting the human freeze gate.** No coder starts from this
> document until the human freezes it (ADR 0005: frozen human acceptance before
> coding). Gherkin in §8 is **proposed text only**; `features/**` is untouched
> by this slice's specifier.
>
> Base: `671768e` (branch `slice/4-5-web`). Authority order for this slice:
> landed code (`apps/buyer-api`, `packages/shared-python`) > frozen
> `features/007-chat_access.feature` (ACC-053…057, 066) and
> `features/002-task_turns.feature` (ACC-058…061) > this spec >
> `docs/plans/07` / `docs/plans/10` (stale routes, see §0.1).
> ADR 0001: the checkout oracle is the sole source of truth for price;
> `commit_order` / `OrderCommit` carry no prices. This UI computes **no**
> price, shipping, discount, or spend client-side.

## 0. Goal and non-goals

**Goal.** Replace the `apps/web` stub with a minimal working consumer of the
landed buyer API: a chat panel (multi-turn, one session carried client-side)
plus a settings panel (per-turn spending cap, postal code, shipping method,
per-store `first_purchase` checkboxes), rendered from the exact landed
contract in §1, with honest generic error surfacing and a green build gate.

**Non-goals (this slice).** Any backend change (`apps/buyer-api/**`,
`packages/**`); full Cognito login flow; session list/history/trace fetching;
streaming; price/spend display computed in the browser; persistence of chat
or token across page reloads; new runtime dependencies; component-test
tooling (see §5).

### 0.1 Reconciliation with Plans 07 and 10 (both stale on routes)

| Plan 07 / 10 item | Landed reality | This spec |
|---|---|---|
| `POST /tasks`, `PATCH /tasks/{id}/cap`, `PATCH /profile`, `POST /tasks/{id}/run` (07 §4); `POST /sessions`, `POST /sessions/:id/messages`, `GET /sessions`, `GET /sessions/:id/trace`, `GET /offers` (10 §4) | Only `POST /chat` + `PUT /settings` exist (`apps/buyer-api/src/buyer_api/main.py:218,259`) | UI consumes **landed contract only** (§1). No `/sessions`, `/tasks`, `/profile`, trace, or offers calls |
| One task per session; session creation/configures ceiling (10 §2–3) | One **turn** per message; many tasks (`task_id`s) per session; fresh cap per turn (ACC-058) | `session_id` carried client-side; each send = one `POST /chat` = one fresh backend task |
| `commit_result()` widget with `spendTotal`, `paidDataUsed`, purchases w/ amounts (10 §3.5/§5.3) | Response carries `commits: OrderCommit[]` — `store`, `product_id`, `coupon_code` only, no prices (ADR 0001) | Read-only commit widget renders those three fields verbatim (§2.2). No spend/amount UI |
| Preflight `input_required`, live event stream, trace (10 §3.2–3.4) | Single synchronous response per turn; `status: clarification` + `outcome.clarification` string | Clarification rendered as assistant text (§2.2). No stream, no trace widget |
| Side menu = server session browser (10 §5.1) | No `GET` endpoints at all | In-memory client session list only; lost on reload (§3, G2) |
| Cognito Hosted UI login screen (07 §3) | Bearer-token authorizer only; no pool/client config in stub; backend default verifier fails closed (§1.1) | Demo bearer-token field this slice (§3, G5); login flow deferred |
| `Opções avançadas` writes a per-**task** cap (07 §3–4) | Cap is an **account setting** (`per_turn_spending_usdc`), re-read and copied to each new turn's ledger (ACC-055/060) | Settings panel writes the account setting via `PUT /settings`; copy under "applies from next message" (§2.3) |

## 1. Consumed API surface (verbatim from landed code)

There are exactly **two** endpoints. Every field below was read from source;
example JSON is taken from `apps/buyer-api/tests/test_chat.py` fixtures.

### 1.1 Auth (all requests)

- Header: `Authorization: Bearer <token>` — FastAPI `HTTPBearer(auto_error=False)`
  (`apps/buyer-api/src/buyer_api/auth.py:16`). No other auth mechanism, cookie,
  or API key exists.
- The app factory builds its authorizer from the injected `verify_fn`
  (`main.py:212`); the production default verifier raises
  `NotImplementedError` (`auth.py:42-45`), i.e. **fails closed with 401** until
  a composition root wires real JWKS verification. The UI must not assume any
  token works; it surfaces server 401s generically (§2.4).
- Server 401 bodies (detail strings are server-generic; UI maps by status,
  §2.4): `{"detail": "Missing bearer token"}` (`auth.py:51-55`),
  `{"detail": "Invalid token: …"}` (`auth.py:59-63`),
  `{"detail": "Missing subject claim"}` (`main.py:68-76`, token valid but
  `sub` missing/empty/non-string).

### 1.2 `POST /chat`

Request (`main.py:46-48`, route `main.py:218`). Send header §1.1 always (omit
the header only if the token field is empty — §3 G5).

| Field | Type | Required | Rule |
|---|---|---|---|
| `message` | string | yes | Shopper text for this one turn. UI: trimmed, non-empty to enable send |
| `session_id` | string \| null | no (default null) | **Omit the key (or send null) to create a new session** (`main.py:87-88`). Send the exact `session_id` from the previous response to continue. **Never send `""`**: it is not `None`, resolves to unknown → 404 (`main.py:89-93`) |

Response (`main.py:181-192`; `TurnOutcome` at
`apps/buyer-api/src/buyer_api/turn_runner.py:54-63`). Verbatim example
(`test_chat.py:233-251`):

```json
{
  "task_id": "3f8a…-uuid",
  "session_id": "9b1c…-uuid",
  "status": "completed",
  "outcome": {
    "text": "ok",
    "clarification": null,
    "commits": [
      {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}
    ],
    "blocked": [
      {"blocked": "budget", "tool": "shipping_quotes", "required": 0.02, "remaining": 0.0}
    ]
  }
}
```

| Field | Type / nullability | UI rule |
|---|---|---|
| `task_id` | string, fresh per turn (ACC-058) | Display only (small mono caption); never reuse |
| `session_id` | string | **Adopt into client state**; sent on every subsequent turn of that conversation |
| `status` | `"completed" \| "clarification" \| "cancelled"` (`turn_runner.py:58`) | Drives rendering matrix §2.2. All three must render even though the production runner currently defaults to `completed` |
| `outcome.text` | string \| null (`turn_runner.py:59`) | Assistant bubble when non-null/non-empty |
| `outcome.clarification` | string \| null (`turn_runner.py:60`) | Prominent prompt when `status="clarification"` (§2.2) |
| `outcome.commits` | array of `OrderCommit` (`schemas.py:6-21`): `store: string`, `product_id: string`, `coupon_code: string \| null` (default null); extra fields forbidden server-side | Render each commit verbatim (§2.2). **No price/shipping/spend fields exist — do not invent or compute any** |
| `outcome.blocked` | array of objects, canonical shape `{"blocked": "budget", "tool": string, "required": number, "remaining": number}` (`apps/buyer-api/src/buyer_api/hooks.py:78-83`; example `test_chat.py:44-49`) | Render verbatim (§2.2). Element type is `list[dict]` server-side — tolerate unknown keys, never act on them |

`unsettled` reservations are **not** in the response (finalization is
server-internal, `main.py:248`); the UI never shows or computes them.

### 1.3 `PUT /settings`

Request (`SettingsRequest`, `main.py:51-65`, `strict=True` at `:60`; route
`main.py:259`). Header §1.1 always.

| Field | Type / nullability | Rule |
|---|---|---|
| `postal_code` | string \| null (default null) | Explicit `null` **clears**; absent keeps stored |
| `shipping_method` | `"pickup" \| "standard" \| "express" \| null` | Explicit `null` clears; absent keeps stored |
| `customer_profile` | object (dict), default `{}` | Present = **whole-dict replace** (not deep merge); absent keeps stored. UI sends `{"first_purchase": […store ids…]}` (§2.3) |
| `per_turn_spending_usdc` | JSON **number** (float), ≥ 0, default 0.0 | Strict: a numeric string (`"0.05"`), bool (`true`), or negative → **422, stored settings unchanged** (`test_chat.py:380-397`). UI must serialize a real JSON number, never a string |

**Partial-merge semantics** (`main.py:123-148`, by `model_fields_set`): a
field **present** in the body replaces the stored value (including explicit
`null` for `postal_code`/`shipping_method`); a field **absent** keeps the
stored value. Defaults when never saved (`apps/buyer-api/src/buyer_api/stores.py:16-25`):
`postal_code=null`, `shipping_method=null`, `customer_profile={}`,
`per_turn_spending_usdc=0.0` (zero cap disables paid tools; the UI shows the
saved echo, §2.3).

Response (`_settings_payload`, `main.py:151-157`) — always all four fields,
fully merged (verbatim example, `test_chat.py:299-304`):

```json
{
  "postal_code": "01310-000",
  "shipping_method": "standard",
  "customer_profile": {"first_purchase": ["libre_store"]},
  "per_turn_spending_usdc": 0.05
}
```

An empty body `{}` is valid and returns the current merged echo unchanged
(`test_chat.py:306-313,370-377`) — the basis of gap G1's workaround in §3.

### 1.4 Error responses (UI-visible surface)

| Status | Body (verbatim server detail) | When | UI surfacing (§2.4) |
|---|---|---|---|
| 401 | `{"detail": "Missing bearer token" \| "Invalid token: …" \| "Missing subject claim"}` | §1.1 | Generic PT auth error; keep transcript + `session_id` |
| 403 | `{"detail": "Session not accessible"}` (`main.py:94-97`) | `session_id` owned by another account; **no data revealed** (ACC-066) | Generic PT error; offer new conversation (clears local `session_id`) |
| 404 | `{"detail": "Session not found"}` (`main.py:90-93`) | Unknown `session_id` | Generic PT error; clear local `session_id`, invite new conversation |
| 422 | FastAPI `{"detail": [{loc, msg, type, …}]}` | Body fails §1.2/§1.3 validation (e.g. spend as string) | Generic PT validation error + field names from `loc` tail; **stored settings unchanged server-side — UI must not mark the save as done** |
| 500 | framework body | Runner exception; per-session lock still released (`main.py:16-17`) | Generic PT retry error; user message stays, retry resends |
| network/`fetch` rejection | — | buyer unreachable/CORS-blocked | Same generic PT retry error as 500 |

The UI must never display anything beyond these generic bodies mapped to
fixed PT copy: no owner, settings, history, or cross-account data exists in
them and none may be inferred in the client (ACC-066 UI leg).

### 1.5 Negative surface (does not exist — UI must not call it)

No `GET /settings`, `GET /sessions`, `GET /sessions/:id`, trace, offers, or
health route exists on the buyer app (`main.py` registers only §1.2–1.3).
Consequences and decisions: §3.

## 2. UI scope

Layout: one page, two regions — chat panel (left/main) and settings panel
(side). All user-facing copy is **pt-BR** (§6); all identifiers, file names,
types, and comments are English.

### 2.1 Chat panel

- **Transcript**: chronological bubbles. User messages as sent; each turn's
  response appended once, in send order. Sending is **sequential**: while a
  `POST /chat` is in flight the composer is disabled (one turn at a time per
  conversation; the backend also serializes per session).
- **Session carrying**: before the first turn of a conversation, omit
  `session_id` (§1.2). Adopt the returned `session_id` and include it in every
  later turn of that conversation. On 403/404 the local `session_id` is
  cleared (§1.4) so the retry starts a fresh conversation.
- **New conversation** button: clears the current transcript view and
  `session_id` (next send omits it again) and registers a new entry in the
  in-memory session list (G2). PT label: "Nova conversa".
- **In-memory session list**: entries created this page-load only, labeled by
  first user message (truncated) — click reopens that conversation's
  in-memory transcript and resumes its `session_id`. Reload loses everything
  (G2); copy must not promise recovery.
- **Composer**: text input + send button in a `<form>` (Enter submits).
  Whitespace-only input does not send. Focus returns to the input after send.

### 2.2 Outcome rendering (per turn, read-only)

| `status` | Render |
|---|---|
| `completed` | `outcome.text` bubble (if non-null/non-empty); commit widget per commit; blocked list if non-empty |
| `clarification` | `outcome.clarification` as a prominent prompt (if non-null; else fall back to `outcome.text`); commit widget + blocked list if present. Chat stays fully usable — the reply is simply the next turn (ACC-059 leg) |
| `cancelled` | `outcome.text` bubble if present, plus a fixed PT "cancelled" badge; commit widget + blocked list if present |

- **Commit widget** (per `OrderCommit`, §1.2): rows `store`, `product_id`,
  `coupon_code` (PT "sem cupom" when `null`). Values rendered **verbatim** as
  text. No price, discount, shipping, total, or spend element exists anywhere
  in this UI (ADR 0001). The widget issues no request.
- **Blocked list**: one row per element. If the element matches the canonical
  shape (`blocked/tool/required/remaining` with number types), render those
  four values as labeled text. Otherwise render every key/value verbatim
  (`key: value` lines, values stringified). Never hide an entry, never
  transform amounts (no arithmetic, no currency formatting beyond showing the
  JSON number as-is), never treat blocked as a fatal error.
- `task_id` shown as a small caption under each outcome (diagnostics only).

### 2.3 Settings panel (`PUT /settings`, dirty-fields-only — see G1)

Fields, each with `<label>` (§6):

| UI control | Maps to | Send rule |
|---|---|---|
| Per-turn spending number input ("Gasto por mensagem (USDC)") | `per_turn_spending_usdc` | Dirty-only. Parse to a JSON **number** ≥ 0; empty = untouched (omit). Invalid (NaN/negative/non-numeric) → local PT validation message, **do not send** |
| Postal code text input ("CEP") | `postal_code` | Dirty-only; string as typed. Explicit clear action sends `null` |
| Shipping method select ("Forma de entrega") | `shipping_method` | Options: placeholder (unchanged), `pickup`, `standard`, `express`; explicit clear sends `null`. PT option labels, English values |
| Per-store checkboxes ("Já comprei nesta loja") | `customer_profile.first_purchase` | Whole `customer_profile` object is dirty when any box toggles; sends `{"first_purchase": [checked ids]}` |

- **Dirty-only sends (normative).** The save body contains **only fields the
  user edited since the last adopted echo**. Untouched fields are omitted, so
  partial merge (§1.3) preserves stored values the UI has never seen. This is
  what prevents an unloaded form from wiping saved settings (G1).
- **Checkbox values are catalog store ids**, read-only cited from
  `packages/sim-data/src/sim_data/catalog.py` (`stores` lists, e.g. `:8`) and
  display names from `packages/sim-data/src/sim_data/store_profiles.py:1-20`:
  `china_store` → "ChinaStore", `libre_store` → "TiendaLibre",
  `mara_stores` → "LojasMara" (display names verbatim per repo exception).
  Membership semantics: the oracle checks `store in customer_profile["first_purchase"]`
  (`packages/shared-python/src/shared_python/oracle.py:919-922`), so ids must
  be exactly these catalog ids. ⚠️ Plan 07 §6's `china_libre_mara` is a
  benchmark **scenario** literal (`schemas.py:43`, `cases.py:3-4`), **not** a
  store id — using it would silently never match. This spec supersedes it.
- ⚠️ `customer_profile` present = whole-dict replace (§1.3): saving
  checkboxes drops any other stored profile keys (e.g. `{"tier": …}` in
  `test_chat.py:292`). Accept for this slice; panel copy states the profile
  is managed here as first-purchase only.
- **On save success**: adopt the response echo (§1.3) as the new local
  settings state — all four fields, including never-edited ones — and clear
  all dirty flags. Form now shows true stored values. Show a fixed PT
  confirmation ("Configurações salvas").
- **On save error** (401/403/422/network): keep dirty state and user input;
  show §1.4 generic error; never claim saved.
- Copy under the spending field (PT): changing it applies from the **next
  message** (ACC-060 leg; a running turn is unaffected — there is no running
  turn while composing, so the copy is simply informational).

### 2.4 Error surfacing

Single dismissible error banner region (§6 `aria-live`), fixed PT copy per
class — never raw server JSON, never inferred details:

| Class | PT copy (user-facing) | Local state effect |
|---|---|---|
| 401 | "Não foi possível autenticar. Verifique o token e tente novamente." | None; transcript + session kept |
| 403 | "Esta conversa não está acessível." | Clear `session_id`; conversation marked closed; new-conversation action offered |
| 404 | "Conversa não encontrada." | Clear `session_id`; same as 403 |
| 422 | "Dados inválidos: <field names>." (field = last `loc` segment) | Input kept; for settings save, dirty flags kept |
| 500/network | "Algo deu errado. Tente novamente." | User message remains visible with a "Tentar novamente" retry that resends the identical payload (same `session_id` rule) |

## 3. Backend gaps — decisions (no `buyer_api` edits in this slice)

Each gap: options, then **recommendation** (human gate confirms or overrides).

- **G1 — No `GET /settings`: saved settings cannot be prefilled on load.**
  Options: (a) local defaults only, never prefilled; (b) **dirty-only saves +
  adopt the `PUT` echo after first successful save** (§2.3) — first save
  teaches the UI the full stored state, later saves are prefilled and honest;
  (c) fire `PUT {}` on load/token-set as a read-through-echo (idempotent
  keep-all, `test_chat.py:370-377`, but a write-shaped request on page load).
  **RECOMMENDED: (b).** (c) is acceptable only if the human explicitly wants
  prefill-on-load this slice; (a) is rejected (form would permanently lie).
- **G2 — No session list/history `GET`: server-side session browser is
  impossible.** Options: (a) in-memory client session list only (§2.1), lost
  on reload; (b) single conversation, no list. **RECOMMENDED: (a)** — matches
  Plan 10's side-menu intent at zero backend cost, with reload-loss copy.
  Switching conversations never calls the server; resume = sending with the
  remembered `session_id`.
- **G3 — No trace/streaming route.** One synchronous response per turn (§1.2).
  **RECOMMENDED: accept** — render the single outcome (§2.2); no trace
  widget, no polling, no SSE. Plan 10 §5.3 trace UI is deferred until a
  backend route exists.
- **G4 — No CORS middleware in `create_app` (`main.py:216-267` registers
  none): a browser on the Vite origin cannot call a cross-origin buyer API.**
  Options: (a) **Vite dev/preview proxy** — browser calls same-origin
  `/buyer-api/...`, Vite proxies to the buyer target (§4); (b) backend CORS
  (forbidden this slice). **RECOMMENDED: (a)** for local/demo; production
  deployment must eventually put UI and API same-origin (gateway) or add
  backend CORS in a later slice — recorded as risk R2.
- **G5 — Auth token acquisition.** Stub facts: `amazon-cognito-identity-js`
  is a declared but unused dependency (`apps/web/package.json:13`); no pool
  id, client id, region, or Hosted-UI config exists anywhere; buyer default
  verifier fails closed (§1.1), so a real login flow cannot succeed end-to-end
  until backend composition wires JWKS (out of scope). Options: (a) **demo
  bearer-token field** — password-type input held in React state only
  (memory; never `localStorage`), sent per §1.1, omitted when empty; (b) full
  Cognito flow via the existing SDK (needs env config + invite-only user
  provisioning + backend verifier — a multi-slice effort); (c) non-functional
  login stub (rejected: dishonest UI). **RECOMMENDED: (a)**, with: token field
  labeled "Token de acesso"; optional demo prefill from
  `VITE_DEV_BEARER_TOKEN` **rejected for this slice** (any `VITE_*` value is
  baked into the public bundle; if the human wants it for local demo only, it
  must stay in an uncommitted `.env.local` — recorded as open question Q2).
  Full Cognito login is an explicit non-goal; the SDK dependency stays unused.

## 4. Data fetching and configuration (existing deps only)

**RECOMMENDED: React state + `fetch`.** Coder uses `useState`/`useReducer`
(turns list, sessions map, settings + dirty set) and the browser `fetch` API
in one small client module. Rationale: two endpoints, no interceptors,
caching, or retry policy needed; `axios` (`package.json:14`, unused) adds a
runtime dependency surface for zero dialect gain — it stays declared-but-unused
this slice (removal deferred, R4). **No new runtime deps.** The only added
devDependencies are type-only (§5).

API base URL resolution (client module, normative):

1. `import.meta.env.VITE_BUYER_API_BASE_URL` if set (absolute URL or path) —
   used verbatim as prefix for `/chat` and `/settings`.
2. Default: `"/buyer-api"` (same-origin), relying on the Vite proxy:
   `server.proxy` (and `preview.proxy`) maps `/buyer-api` → target
   `VITE_BUYER_API_TARGET` (default `http://localhost:8000`), stripping the
   prefix. No buyer port is pinned in landed code (no `uvicorn` run config in
   `apps/buyer-api/pyproject.toml`); `localhost:8000` is the repo's smoke-test
   convention (`docs/plans/09-test-plan.md:216`) and is overridable.
3. No secrets in config: no token, pool id, or credential may be committed;
   `.env.example` (if added) contains only empty placeholders with English
   comments.

Types mirror §1 exactly in one `types.ts` (`ChatRequest`, `ChatResponse`,
`TurnOutcomeView`, `OrderCommitView`, `BlockedEntry` as known-keys + index
signature, `SettingsPayload`, `SettingsPatch` with optional fields). The
client maps failures to a typed `ApiError {status, fields?}` per §1.4;
components never see raw `Response` objects.

## 5. Test strategy — Option A chosen (no new test runner this slice)

**RECOMMENDED (chosen): Option A.** Minimum gates, all from `apps/web`:

```bash
npm run build       # vite build (package.json:7) — does NOT typecheck
npm run typecheck   # tsc --noEmit — added by this slice, see below
```

- **tsconfig**: add a minimal `apps/web/tsconfig.json` (strict, `jsx:
  "react-jsx"`, `moduleResolution: "bundler"`, `types` empty) and pin
  `@types/react` + `@types/react-dom` (matching React 18.3, exact versions as
  resolved into the lockfile) as **devDependencies**, plus the `typecheck`
  script. Rationale: `vite build` transpiles without type checking; today
  there is no `tsconfig.json` and no `@types/*` at all (`package.json:16-20`),
  so type errors in the new client/types code would pass the build silently.
  All inside `apps/web/**`. `build` stays plain `vite build`.
- **Lockfile**: no lockfile exists under `apps/web` today (tracked files:
  `index.html`, `package.json`, `src/App.tsx`, `src/main.tsx`,
  `vite.config.ts`). This slice **generates and commits
  `apps/web/package-lock.json`** (first install resolves the existing `^`
  ranges; afterwards `npm ci` must reproduce). Offline note: install needs
  npm registry access at coding time — if unavailable, coder loops back
  rather than hand-editing the lockfile.
- **Walkthrough fixtures (manual, offline, mock `fetch`)**: reviewer
  (clean context, author ≠ reviewer) runs `npm run dev`, stubs `fetch` with
  the §1 JSON fixtures — F1 completed w/ commit + canonical blocked; F2
  clarification; F3 cancelled; F4 401/403/404/422/500 per §1.4; F5 settings
  echo adoption (§2.3); F6 dirty-only body assertion (intercept and print the
  outgoing `PUT` body) — and records outcomes in the PR. **No live server, no
  network call, no committed mock code** (stub snippet lives in the PR text,
  not the tree).
- **Option B (rejected/deferred)**: add `vitest` + `jsdom` +
  `@testing-library/react` with exact pins and committed lockfile. Rejected
  for this slice: new runner + DOM env + registry install churn to test a
  two-endpoint consumer whose contract is already pinned by backend tests
  (`test_chat.py`); revisit as a follow-up slice if the UI grows logic (§8
  proposals would then get a binding home). Recorded as open question Q4.

## 6. Accessibility and i18n

- **Language decision: pt-BR user-facing copy, English internal text.**
  Justification: `index.html` already declares `lang="pt-BR"` (`:2`), the stub
  copy is PT (`src/App.tsx:4-5`), Plans 07/10 specify PT screens, and frozen
  shopper utterances are PT — user-facing strings fall under the repo's
  user-facing exception. All identifiers, comments, file names, and this spec
  stay English. Display names `ChinaStore`/`TiendaLibre`/`LojasMara`, coupon
  codes, product ids, and store ids are verbatim data, never translated.
- Every input/select has a `<label htmlFor>`; every button is a real
  `<button type=…>`; checkbox rows are `<label><input type=checkbox> name</label>`.
- Transcript + error banner in `aria-live="polite"` regions; status badges are
  text, not color-only. Composer is a `<form>` (Enter sends, native focus
  order). Visible `:focus-visible` outline (browser default acceptable).
  No custom CSS framework; inline/system styles like the stub are acceptable.

## 7. Files in scope for the coder

| Path | Action |
|---|---|
| `apps/web/src/App.tsx` | Replace stub: composition, token state, sessions/settings state |
| `apps/web/src/types.ts` | New: §1 JSON types |
| `apps/web/src/apiClient.ts` | New: §4 base URL, `fetch`, §1.4 error mapping |
| `apps/web/src/components/ChatPanel.tsx` | New: transcript, composer, session list (§2.1) |
| `apps/web/src/components/TurnOutcomeView.tsx` | New: §2.2 rendering (status/commit/blocked) |
| `apps/web/src/components/SettingsPanel.tsx` | New: §2.3 form + checkboxes + dirty tracking |
| `apps/web/vite.config.ts` | Add §4 proxy (keep `react()` plugin) |
| `apps/web/tsconfig.json` | New: §5 minimal strict config |
| `apps/web/package.json` | Add `typecheck` script + exact-pinned `@types/react`, `@types/react-dom` devDeps only |
| `apps/web/package-lock.json` | New: generated by install, committed (§5) |
| `apps/web/index.html`, `apps/web/src/main.tsx` | Unchanged expected (`lang=pt-BR` already correct) |

**Forbidden**: `apps/buyer-api/**`, `packages/**`, `features/**`, `infra/**`,
root `pyproject.toml`/`uv.lock`, `scripts/**`, any other `docs/plans/**`
(including this file), `DONT-MODIFY-desafio-agentic-payments-x402.md`, root
`package.json` (none exists), and any price/spend computation anywhere.

## 8. Acceptance mapping and proposed Gherkin (PROPOSED-FREEZE — text only)

**Honest mapping.** Frozen scenarios bind API behavior, executed by backend
tests (`apps/buyer-api/tests/test_chat.py`); this UI slice directly evidences
**none** of ACC-001…066. Indirect support (UI legs it must not break):
ACC-053/054 (sends without/with bad token surface generic 401, no bypass),
ACC-055 (panel-set cap is what the backend copies; UI only sends message +
session), ACC-056 (save requires auth; UI save error never claims success),
ACC-057 (UI never sends identity/settings in chat — settings travel only via
`PUT /settings`), ACC-058 (UI adopts fresh `session_id`/`task_id` per turn),
ACC-059 (clarification turn renders and chat continues), ACC-060 (save
completes before next send; copy says "next message"), ACC-061 (settings are
per-account server-side; UI adopts echo per token — token switch = new local
state, dirty cleared), ACC-066 (403/404 generic, no client-side inference).
Everything else: not applicable.

**Proposed UI scenarios for human freeze** (do not apply to `features/` until
frozen and assigned ids/home by the human; suggested home if approved:
`features/008-web-ui.feature`, bindings a future test slice):

```gherkin
# PROPOSED-FREEZE — draft deltas, not applied. Ids assigned at freeze review.
Feature: Web UI consumes the buyer chat contract
  As a shopper
  I want the chat and settings panels to drive my turns
  So that the landed /chat and /settings contract is exercised verbatim

  @PROPOSED-FREEZE
  Scenario: First message creates the conversation, later messages continue it
    Given the token field holds a valid token
    When the shopper sends a first message
    Then the request carries no session_id (or null)
    And the UI adopts the returned session_id
    When the shopper sends a second message in the same conversation
    Then the request carries that session_id
    And starting a new conversation omits session_id again

  @PROPOSED-FREEZE
  Scenario: Clarification and cancelled outcomes render and stay usable
    Given a turn responded with status "clarification" and a clarification text
    When the outcome renders
    Then the clarification text is shown as the assistant prompt
    And the shopper can send the next message in the same session

  @PROPOSED-FREEZE
  Scenario: Commits and blocked entries render verbatim, with no prices
    Given a completed turn with one commit and one blocked budget entry
    When the outcome renders
    Then store, product_id and coupon_code are shown exactly as received
    And the blocked tool, required and remaining are shown exactly as received
    And no price, shipping, discount or spend value is shown or computed

  @PROPOSED-FREEZE
  Scenario: Settings save sends only edited fields and adopts the echo
    Given stored settings the UI has not loaded
    When the shopper edits only the per-turn spending and saves
    Then the PUT /settings body contains only per_turn_spending_usdc as a JSON number
    And the panel then shows the returned echo for all fields
    And an invalid spending value is rejected locally and never sent

  @PROPOSED-FREEZE
  Scenario: Auth and session errors surface generically
    Given a 403 response for a foreign session_id
    When the error renders
    Then a generic message is shown with no other-account data
    And the next send omits session_id
```

## 9. Exit criteria, risks, and open questions

**Exit criteria (coder + clean-context reviewer):**

1. `npm run build` from `apps/web` exits 0; `npm run typecheck` exits 0.
2. `apps/web/package-lock.json` committed and consistent (`npm ci` works).
3. `bash scripts/gates/test.sh` from repo root: PASS or baseline-identical
   (record both runs; this slice must not change Python behavior).
4. `git diff --stat` touches only §7 paths; zero diff under `apps/buyer-api`,
   `packages`, `features`, `infra`, root config.
5. §5 fixture walkthrough F1–F6 recorded in the PR; reviewer ≠ author.
6. No `fetch` to any route outside §1; no price arithmetic in `apps/web/src`
   (grep-evident: no oracle/catalog imports, no spend math).

**Risks.** R1 backend composition still fails closed (§1.1/G5): live demo
needs JWKS wiring in a backend slice. R2 proxy is dev-only; production needs
same-origin gateway or backend CORS (G4). R3 first-ever `package-lock.json`
freezes today's `^` ranges — review resolved versions at install. R4 unused
`axios`/`amazon-cognito-identity-js` deps remain (dead weight, documented).
R5 `customer_profile` whole-replace can drop unknown keys (§2.3) until G1
echo exists. R6 in-memory sessions/token vanish on reload (accepted, G2/G5).

**Open questions for the human freeze gate.** Q1: confirm G1(b) dirty+echo vs
G1(c) `PUT {}` prefetch. Q2: token field only (recommended) vs also allowing
uncommitted `.env.local` demo prefill. Q3: confirm pt-BR copy (§6). Q4:
confirm test Option A (§5) vs Option B now. Q5: freeze §8 scenarios (assign
ACC ids + feature home + binding slice) or defer. Q6: confirm store-id list
(`china_store`/`libre_store`/`mara_stores`) over Plan 07's scenario literals.

## 10. Human freeze record (2026-12-11, principal gauntlet_main)

Human gate answers (via question tool, one gate for this slice):

- **Bundle approved (recommended)** — landed contract only; G1 dirty-fields-only
  + echo adoption; G2/G3 in-memory sessions, no trace/streaming; G4 Vite
  `/buyer-api` proxy; G5 in-memory demo token field, Cognito login deferred;
  store ids `china_store`/`libre_store`/`mara_stores`; React state + `fetch`;
  pt-BR copy / English identifiers; verbatim commits/blocked, no pricing.
- **Test strategy: Option A** — `npm run build` + `npm run typecheck`
  (minimal tsconfig, pinned `@types/react(-dom)`, committed lockfile) +
  offline mock-fetch walkthrough F1–F6. No vitest this slice.
- **§8 scenarios FROZEN** by the human. Principal assigns (next free ids after
  ACC-066): ACC-067 first-message-creates/later-messages-continue;
  ACC-068 clarification/cancelled render-and-continue;
  ACC-069 commits/blocked verbatim, no prices; ACC-070 settings dirty-only +
  echo adoption; ACC-071 auth/session errors generic. Suggested home
  `features/008-web-ui.feature` — **not edited in this slice** (scope guard
  `features/**` untouched); writing the feature file + bindings is a separate
  human-gated step. QA for this slice judges against this plan + Plan 30 §9 exit.
- Coding may proceed: `apps/web/**` + this plan only (Plan 30 §7 table).

## 11. Exit record (2026-12-11, principal gauntlet_main)

Gauntlet sequence completed, **loops 0 per cause at every role**:

- **coder** — implemented §7 table; `npm run build` exit 0, `npm run typecheck`
  exit 0, `npm ci --workspaces=false` exit 0 (root `package.json` workspaces
  exist contrary to §7 assumption — standalone install used; architect flags
  the workspace lockfile disposition as a separate human-gated decision).
- **cleaner** — zero edits (0 TSX clones confirmed by read; build+typecheck
  re-run exit 0).
- **architect** — PASS (leaf consumer, acyclic, contract types mirror landed
  buyer API; workspace hazard + store-catalog drift recorded non-blocking).
- **hardender** — no TS mutation scope claimed (pinned mutmut is Python-only;
  zero Python lines touched); mutation gate PASS survived=0; test gate PASS.
- **qa** — PASS on ACC-067…071 + indirect ACC-053…061,066; F1–F6 walkthrough
  PASS (executed `apiClient` harness + code-path render tracing, Option A).
- **Repo gates (principal, verbatim summary):** `check.sh` exit 1 — PASS test,
  PASS deps, PASS mutation; FAIL lint (28 ruff), complexity (4 CRAP≥10 in
  `benchmarks/`), duplication (repo-wide) — all baseline-identical to the
  Plan 24 §11 pre-slice record; this slice changes no Python.
- `origin/main` advanced during the slice (PR #13); fast-forward merged and
  gates re-run before PR (see PR body for post-merge verbatim output).
- Pending human-gated follow-ups (not this slice): `features/008-web-ui.feature`
  + bindings for ACC-067…071; root-workspace lockfile disposition; backend
  JWKS composition (R1) before any live demo.
