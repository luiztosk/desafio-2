# 64 — Trace panel UI (admin) — frontend consumption of `GET /admin/traces`

> **Status: FROZEN for this slice by human direction relayed 2026-12-14
> (overnight coordinator): admin-scoped trace panel in the frontend is
> acceptable. Endpoint contract is the live backend (Plan 59 §D-C,
> PR #68): `GET /admin/traces?user_id=<exact sub>&limit=1..100`
> (default 20); 200 `{traces:[{task_id,user_id,created_at,status,
> cap_usdc,spend_total_usdc,commits:[{store,product_id,coupon_code}],
> blocked}],count,limit,user_id}`; 401 unauthenticated, generic 403
> non-admin, 422 validation, generic 500 store fault; **no message
> text anywhere**. This slice consumes that contract verbatim —
> backend/infra untouched. No `features/**` edits (zero Gherkin
> delta; frozen ACC ids unchanged). Authority: ADR 0005 (frozen
> acceptance before coding — this plan is the slice acceptance;
> pinned gates are the only truth), Plan 58 (panel conventions),
> Plan 59 §D-C (endpoint). Diff boundary: `apps/web/**` + this plan
> only. No new dependencies.**

Baseline anchors (re-checked 2026-12-14):
`App.tsx` sidebar stacks `CollapsiblePanel` Conta / Configurações /
Convidar usuário (`isAdmin ? ... : null`, `isAdmin` from
`hasAdminGroup(decodeIdTokenClaims(token))` — UNVERIFIED claims,
cosmetic only, Plan 55 §D5.3); `AdminInvitePanel` is the admin-only
panel precedent (`{token, onError}`, 401 → `onError`, 403/422 local
fixed copy, no console calls); `SettingsPanel` is the
`resolveToken` send-time-refresh precedent; `apiClient.requestJson`
maps 401/403/404/422(fields)/500/other→`ApiError(500)`, fetch
reject → `ApiError(0)`; `TurnOutcomeView` commit/blocked rendering
(`Loja:/Produto:/Cupom:`, `sem cupom`, canonical-or-verbatim blocked
rows, `.commit-chip`/`.blocked-row` classes) is the rendering
convention to mirror; `handlePanelError` in App routes 401 to the
session-expired sign-in flow and every other status to the generic
banner (whose 403 copy is conversation-scoped — traces 403 must
therefore stay panel-local, never `onError`).

## D1. Panel shell and visibility (cosmetic gate)

- New `apps/web/src/components/TracePanel.tsx`; App renders it
  **iff `isAdmin`** (same unverified-claims flag as invites),
  wrapped in `CollapsiblePanel` with `panelId="panel-traces"`,
  title exactly **`Traces (admin)`**, collapsed by default
  (wrapper default; no `defaultOpen`), children stay mounted while
  collapsed (wrapper rule, Plan 58 §D2). Sidebar order: Conta →
  Configurações → Convidar usuário → Traces (admin).
- The gate is cosmetic: backend 401/403 is the truth (Plan 59
  §D-C). A non-admin DOM must contain no trace panel, no trace
  controls, and make no trace request.
- Props mirror siblings: `{ token: string,
  resolveToken?: () => Promise<string>,
  onError: (error: ApiError) => void }`. Token resolution at fetch
  time mirrors `SettingsPanel`: prefer a non-empty fresh
  `resolveToken()` result, swallow its rejection, fall back to the
  held `token` prop. Panel state (`user_id`, `limit`, results,
  messages) is local React state only — no storage, no URL state,
  no auto-fetch on mount or on expand.

## D2. Controls and client-side validation (UX only)

- Form (submit = fetch; no fetch without an explicit Buscar):
  - `user_id` text input, `id="trace-user-id"`, label exactly
    **`ID do usuário (sub)`**, `autoComplete="off"`.
  - `limit` number input, `id="trace-limit"`, label exactly
    **`Limite`**, default value `20`, `min="1"`, `max="100"`,
    `step="1"`, `inputMode="numeric"`.
  - Submit button `type="submit"`, class `btn-primary`, text
    exactly **`Buscar`**; disabled while a fetch is in flight
    (double-submit guard mirrors `AdminInvitePanel`).
- Validation runs before any request; failures make **no call**:
  - `user_id.trim() === ""` → field error exactly
    **`Informe o ID do usuário.`**
  - `limit` not an integer in `1..100` (blank, non-numeric,
    fractional, `0`, `>100`, negative — strict parse of the
    trimmed input) → field error exactly
    **`Limite inválido. Use um número inteiro entre 1 e 100.`**
  - These bounds mirror the backend `Query(ge=1, le=100)` as UX
    only; the backend 422 remains possible and is handled in §D4.
  - The submitted `user_id` is the trimmed value (exact `sub`
    match server-side); the submitted `limit` is the parsed
    integer.
- Errors render in an `aria-live="polite"` region (`role="alert"`
  for errors, `AdminInvitePanel` pattern) and the offending input
  gets `aria-invalid="true"` + `aria-describedby` pointing at the
  message element. Labels use `htmlFor` (existing `.field`
  convention). Clearing/changing a field may clear its error;
  a stale result list is cleared on a new submit attempt.

## D3. Data path (`apiClient` + `types`)

- `types.ts` gains (English identifiers; wire names verbatim):
  - `TraceRecordView { task_id: string; user_id: string;
    created_at: string; status: string; cap_usdc: number;
    spend_total_usdc: number; commits: OrderCommitView[];
    blocked: BlockedEntry[] }`
  - `AdminTracesQuery { user_id: string; limit: number }`
  - `AdminTracesResponse { traces: TraceRecordView[];
    count: number; limit: number; user_id: string | null }`
- `apiClient.ts` gains
  `loadAdminTraces(token, query): Promise<AdminTracesResponse>`
  implemented over the existing `requestJson` (`GET
  /admin/traces`), query built with `URLSearchParams` so
  `user_id` and `limit` are percent-encoded (never string-
  concatenated raw). Both params are always sent (UI requires
  `user_id`; `limit` always has the effective integer).
- No other endpoint, payload, or error-mapping change; `requestJson`
  semantics (401/403/422-fields/500/0) are reused unchanged.

## D4. Rendering and error taxonomy (honest copy)

Success (200): render `traces` in returned (newest-first) order.
Each trace row shows, verbatim from the record:

- `created_at` verbatim text;
- `status` verbatim (`.status-badge` span);
- cap/spend with the existing USDC suffix convention (the only
  existing convention is the `(USDC)` label/`String(number)`
  echo): lines **`Teto: <cap_usdc> USDC`** and
  **`Gasto: <spend_total_usdc> USDC`** using `String(value)` —
  no rounding, no arithmetic, no computed remaining (ADR 0001:
  no client-side spend computation);
- `task_id` in the existing `.task-id` mono element;
- commits as `.commit-list`/`.commit-chip` verbatim chips
  mirroring `TurnOutcomeView`: `Loja: {store}`,
  `Produto: {product_id}`, `Cupom: {coupon_code ?? "sem cupom"}`;
  empty commits render nothing;
- blocked as `.blocked-list`/`.blocked-row` verbatim, mirroring
  `TurnOutcomeView.BlockedRow`: canonical
  `blocked/tool/required/remaining` spans when those typed values
  hold, otherwise every key rendered `key: <JSON-stringified
  value>`; empty blocked renders nothing.
- Empty result (`traces.length === 0`) → exactly
  **`Nenhum trace encontrado`**.

Errors (local panel message unless noted; never raw server JSON,
never exception text):

| Class | Behavior |
|---|---|
| 401 | `props.onError(apiError)` exactly once (App session-expired flow, Plan 55 §D6); no local generic message. |
| 403 | local error exactly **`Apenas administradores`** (cosmetic gate should prevent reaching it; handled anyway). Must **not** call `onError` (App banner 403 copy is conversation-scoped). |
| 422 | local field error from `apiError.fields`: `Dados inválidos: <fields joined ", ">.` when fields are present, else `Dados inválidos.` (mirrors App `toUiError` 422 pattern). |
| 500 / 0 / other | local exactly **`Algo deu errado. Tente novamente.`** (existing generic copy). |

- **Never log**: no `console.*` anywhere in the new code; email,
  token, and `user_id` values are never logged or rendered
  anywhere except the admin's own typed input and the returned
  trace fields above. `user_id` per-row is not rendered (the
  exact filter already scopes the list). No message/assistant
  text exists in this contract and none is invented.
- A11y: toggle `aria-expanded`/`aria-controls` come from
  `CollapsiblePanel`; inputs labelled (§D2); messages announced
  via the live region; focus-visible styles already global.
  Collapsing with focus inside drops focus per native `hidden`
  (accepted, Plan 58 R3 — no focus machinery invented).

## D5. Styles

Minimal additions to `styles.css` only: a trace list/row shape
reusing existing tokens (hairline border, radius, card surface,
spacing scale) — no new hues, no retired light values (Plan 58
§D3 list stays absent), commit/blocked/status/task classes reused
as-is. No other restyle; sibling components byte-untouched except
`App.tsx` (gate + wiring), `apiClient.ts` (one function),
`types.ts` (three types).

## D6. Tests (binary acceptance; vitest, existing harness)

All must pass; any FAIL loops back (ADR 0005 §2). Commands from
`apps/web/` unless stated.

- [ ] `components/TracePanel.test.tsx` (mocked `loadAdminTraces`
      via the `SettingsPanel.test.tsx` `vi.mock("../apiClient")`
      pattern, `ApiError` kept real):
  - no fetch on mount; no fetch on blank/whitespace `user_id`
    (inline copy §D2, mock not called);
  - `limit` bounds: default `20` sent; `0`, `101`, `abc`, `2.5`,
    blank → inline copy §D2, mock not called; `1` and `100` sent;
  - submitted args are trimmed `user_id` + integer `limit`, token
    from `resolveToken` when it yields a fresh value, held-token
    fallback when it rejects/yields empty;
  - row rendering: `created_at`/`status`/`task_id` verbatim,
    `Teto: 0.05 USDC` / `Gasto: 0.01 USDC` lines, commit chips
    (`Loja:`/`Produto:`/`Cupom:` + `sem cupom` for null), blocked
    canonical row and unknown-shape verbatim row;
  - empty `traces` → `Nenhum trace encontrado`;
  - error taxonomy: 401 → `onError` called once with the
    `ApiError(401)`, no local generic copy; 403 → `Apenas
    administradores`, `onError` not called; 422 with fields →
    `Dados inválidos: user_id.`; 500 and 0 → generic copy;
  - submit button disabled while in flight (double-submit makes
    one call).
- [ ] Panel visibility by claims (App-level, dev-shim path):
  render `App` with mocked `../apiClient` settings load, enter a
  crafted JWT via the dev-token input — Admins group → toggle
  button `Traces (admin)` present (collapsed,
  `aria-expanded="false"`); non-admin groups → absent; missing /
  malformed (opaque) token claims → absent. (Existing
  `lib/id-token.test.ts` `hasAdminGroup` legs stay green.) If
  mounting `App` proves infeasible in jsdom, the coder records
  the concrete blocker in the handoff and falls back to a harness
  composing the same real `decodeIdTokenClaims`/`hasAdminGroup`
  gate `App` uses — QA judges the evidence either way.
- [ ] `apiClient` encoding test (`src/apiClient.test.ts`, stubbed
      global `fetch`): `loadAdminTraces` requests
      `/admin/traces` with `URLSearchParams`-decoded `user_id`
      equal to a hostile value (spaces, `&`, `=`) and `limit=7`,
      `Authorization: Bearer <token>` header, `GET` method; a 422
      body maps to `ApiError(422, fields)` via the existing path.
- [ ] Existing suites stay green unmodified (`ChatPanel`,
      `CollapsiblePanel`, `AccountPanel`, `SettingsPanel`, lib
      suites, favicon): `npm test` exit 0; `npm run typecheck`
      exit 0; `npm run build` exit 0.
- [ ] Bundle secret grep on built output finds **NONE**:
      `grep -RInE "BEGIN (RSA|EC|OPENSSH)|AKIA[0-9A-Z]{16}|mnemonic|private[_-]?key" apps/web/dist`
      → no matches (report raw output in handoff).
- [ ] Source greps: no `console.` in `TracePanel.tsx` traced to
      logging user/token values (target: zero `console.` calls in
      the new component); `rehype-raw`/`dangerouslySetInnerHTML`
      still absent from `apps/web/src`; retired Plan 58 light
      values still absent; `git diff --stat` shows `apps/web/**`
      + this plan only.
- [ ] Python gates at exit (hygiene first — Plan 58 §D7 / Plan 52
      §3: remove `apps/web/node_modules apps/web/dist` before the
      run, jscpd artifact trap): `./scripts/gates/check.sh` all
      six gates PASS.

Out of scope (recorded): backend/infra changes (contract frozen,
PR #68), listing without `user_id` (backend allows omitting it;
this UI always sends the exact-sub filter per human direction),
pagination beyond `limit`, polling/auto-refresh, trace detail
view, message text of any kind, GSI/scale work (Plan 59 R2).
Deploy/publish after merge is the coordinator step (AWS SSO
currently expired; publish pending human re-login — code merge
is independent). Delivery: commit + push `slice/trace-panel-ui`
+ PR to `main` on QA pass; never push `main`, never merge, NO
deploy from this session.

## Handoff (specifier-lite boundary)

```
goal: admin trace panel UI consuming GET /admin/traces (Plan 64)
acceptance: this plan §D6 binary checklist; zero Gherkin delta
  (features/ untouched, ACC ids unchanged); endpoint contract
  Plan 59 §D-C frozen (PR #68)
diff: docs/plans/64-trace-panel-ui.md only (spec; no code yet)
gates: N/A (spec); coder exit = web test/typecheck/build/bundle-grep
  + ./scripts/gates/check.sh after hygiene rm
loops: 0
pending: coder -> cleaner -> architect/hardender as applicable -> qa
  (diff + raw gate evidence only); delivery PR on QA pass
risks: App-level visibility test feasibility in jsdom (fallback in
  §D6); 401-mid-panel unmounts the panel by design (App flow);
  traces rows carry raw sub server-side to admins only (Plan 59 R3,
  accepted) — UI additionally never logs it
```

## Outcome (2026-12-14, appended by gauntlet_main)

Implemented per §D1–§D6 on branch `slice/trace-panel-ui`:
`TracePanel` (`Traces (admin)`, panel-traces, collapsed default,
`isAdmin`-only cosmetic gate in App, fetch on `Buscar` only),
`loadAdminTraces` over `requestJson` with `URLSearchParams`
encoding, `TraceRecordView`/`AdminTracesQuery`/
`AdminTracesResponse` types, verbatim row rendering, honest
401/403/422/500 taxonomy, zero `console.*`; `apps/web/**` + this
plan only, `features/**` untouched (zero Gherkin delta).

Gauntlet: specifier-lite (this plan) → coder → cleaner →
architect → QA, with two closed loop-backs (1 per cause):
loop 1 coder (native number-input validation blocked the §D2
limit copy → form `noValidate`; rerun green); loop 1 cleaner
(duplication FAIL 1.12% > 0.8% → behavior-preserving extraction
of `stringifyValue`/`BlockedRow`/`CommitList`/`BlockedList` into
`components/OutcomeEntries.tsx`, consumed by both `TracePanel`
and `TurnOutcomeView`, plus `App.test.tsx` helper dedup).
Deviation from §D5 recorded: `TurnOutcomeView.tsx` is touched by
the gate-forced extraction only; QA ratified rendered
DOM/classes/text/keys identical to HEAD and `ChatPanel.test.tsx`
17/17 passes unmodified. Architect PASS (all new TS import edges
KEPT, no cycles, Amplify only via `lib/auth`, sends only via
`apiClient`). Hardender mutation evidence: pinned mutation gate
PASS (`survived=0` — Python surface untouched by this diff);
web branch coverage pinned by the 96-test suite + QA probes.

QA PASS (clean context, independent rerun): `npm test` 12 files /
96 tests, typecheck exit 0, build exit 0, bundle secret grep no
matches; Python gates after hygiene
(`rm -rf apps/web/node_modules apps/web/dist`):
`./scripts/gates/check.sh` all six PASS, `CHECK_EXIT:0`
(duplication total 0.75%).

Delivery: commit + push `slice/trace-panel-ui` + PR to `main`
under the human direction relayed 2026-12-14. Never push `main`,
never merge, NO deploy (publish after merge is the
coordinator/human step; AWS SSO currently expired, publish
pending human re-login).
