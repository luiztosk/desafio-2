# 54 — Frontend re-evaluation: deployed buyer chat (`apps/web`)

> **Status: RESEARCH-ONLY. No code changed by this document.**
> Evidence base: `apps/web/**` at branch base `1418d22`, `docs/plans/30-web-ui.md`
> (note: the brief named `30-web-buyer-chat.md`; the landed file is
> `30-web-ui.md`), `docs/adr/0005-locked-agent-directives.md`,
> `infra/src/stacks/{web,cognito,buyer-lambda}.ts`, and the challenge
> statement `DONT-MODIFY-desafio-agentic-payments-x402.md` lines 46–48 and 71
> (read-only; quoted/paraphrased below, never edited).
> **Verdict: keep-and-harden — do not rebuild.** The component is a safe,
> honest two-endpoint consumer (Plan 30, ACC-067…071); its gaps are one real
> login flow, deployment-header/CORS truthfulness, and demo polish — not a
> rewrite. Refresh (React 19 / Tailwind / framework swap) buys no security
> property this challenge needs.

## 0. Challenge security pointers, front-loaded (the acceptance lens)

From the challenge statement (§"O que implementar" / "Entrega técnica"):

- **L48a — Cognito, public sign-up disabled, invite-only:** *"Use Amazon
  Cognito com cadastro público desabilitado e acesso somente por convite."*
- **L48b — Frontend login required + backend validates the access token on
  every route that starts tasks / sets the spend cap / triggers the buyer:**
  *"Exija login no frontend e valide o token de acesso em cada rota do
  backend que inicie tarefas, configure o teto de gasto ou acione o buyer."*
- **L48c — x402 clients reach seller offers + payment WITHOUT Cognito
  login:** *"Os clientes x402 devem conseguir consultar as ofertas do seller
  e pagar pelo recurso sem login no Cognito."*
- **L46 — Budget:** cap configured outside chat; *"Só o backend controla o
  teto. Mensagens do chat e argumentos do modelo não podem alterá-lo."*
  Suggested default 0.05 USDC; zero disables purchases.
- **L47 — Wallet/secrets:** validate network/asset/recipient/value before
  signing; private key never in plain env/files/Git/prompts/logs.
- **L71 — Access test:** direct buyer-API call without a token must return
  HTTP 401, create no task, start no purchase; repeat with an invited,
  authenticated account's token and show the task running.

Mapping of the current frontend/infra to each pointer (detail in §1):

| Pointer | Verdict | One-line evidence |
|---|---|---|
| L48a invite-only pool | **Compliant in infra, not wired in UI** | `infra/src/stacks/cognito.ts:14-16` `selfSignUpEnabled: false`; no UI consumes the pool (below) |
| L48b frontend login required | **GAP (the P0 gap)** | No login at all: a raw bearer-token paste field (`App.tsx:198-205`). Paste-able token ≠ login; no sign-in, no refresh, no sign-out |
| L48b backend validates token on task/cap/buyer routes | **Compliant by design, frontend-neutral** | Buyer app `auth.py:16,51-63` (401 before any store/runner touch) + gateway `HttpJwtAuthorizer` (`buyer-lambda.ts:84-114`). Frontend always sends `Authorization` when a token is present (`apiClient.ts:40-43`); empty token → header omitted → server 401 → generic UI error. The gate is server-side, correctly |
| L48c x402 seller access without Cognito | **Compliant (unaffected)** | Frontend never touches seller routes; nothing in `apps/web` requires Cognito to reach x402 offers. Preserve this: any future login gate must gate only the buyer chat, never seller reads |
| L46 backend-only spend cap | **Compliant, honestly rendered** | UI sends cap only via `PUT /settings` (`SettingsPanel.tsx:131`, API §1.3), adopts server echo (`:78-89`), computes nothing. Caveat §1.4: pre-first-save the form is blank, not the stored cap |
| L47 no secrets in frontend | **Compliant** | Grep-verified §1.3: no keys/wallet material; only public-by-design `VITE_BUYER_API_BASE_URL` |
| L71 unauthenticated ⇒ 401, no task | **Compliant server-side; UI leg is generic-error only** | `apiClient.ts:104-105` maps 401 → `ApiError(401)` → fixed pt-BR copy (`App.tsx:21-26`), transcript kept. No bypass, no retry-without-token path exists in the UI |

Nothing in the current frontend **violates** a pointer by doing something
forbidden; the single material gap is L48b's *"exija login no frontend"* —
deferred explicitly in Plan 30 §3 G5 as "demo bearer-token field this slice"
with the SDK left unused. That deferral is now the thing to close, because a
pasted-token textbox is not defensible as "login" in front of a reviewer
following L71's script (the reviewer must obtain a token somehow; today the
only way is out-of-band copy-paste).

## 1. Current-state audit (`apps/web`, file:line anchors)

Inventory: `src/App.tsx` (composition/token/sessions), `src/apiClient.ts`
(only network module), `src/types.ts`, `src/components/{ChatPanel,
TurnOutcomeView,SettingsPanel}.tsx`, `src/main.tsx`, `index.html`,
`vite.config.ts`, `package.json`, `tsconfig.json`. No CSS file, no router,
no state library — inline styles + React state (Plan 30 §4).

### 1.1 Auth flow — where the token lives, refresh, 401 behavior

- **Storage: memory only.** `useState("")` in `App.tsx:61`; rendered as
  `type="password" autoComplete="off"` (`App.tsx:199-205`). Grep over
  `apps/web/src` finds **no** `localStorage`, `sessionStorage`, or
  `document.cookie` use anywhere. Reload = token gone (sessions too,
  `ChatPanel.tsx:101` copy says so honestly). This is the *safest* storage
  class (nothing for an XSS to steal), at the cost of re-pasting per reload.
- **Send path:** `apiClient.ts:40-43` trims and emits
  `Authorization: Bearer <token>` iff non-empty; attached to both endpoints
  (`apiClient.ts:90-96`). No other auth mechanism, no cookie, no API key.
- **Refresh handling: none.** No refresh token, no expiry check, no
  silent renewal, no `forceRefresh`. An expired token surfaces only as the
  generic 401 copy on the next send/save. There is no sign-out (nothing to
  sign out of).
- **401 behavior:** `apiClient.ts:104-105` discards the server `detail`
  body entirely (only status survives) → `App.tsx:21-26` shows fixed pt-BR
  *"Não foi possível autenticar…"*, keeps transcript + `session_id`, no
  redirect, no token clear, no loop. Correct per Plan 30 §2.4/ACC-071 — but
  note the copy says "verifique o token", which is paste-field language,
  not login language.
- **Dead auth dependency:** `package.json:12` declares
  `amazon-cognito-identity-js ^6.3.0`, imported **nowhere** (grep-verified).
  Likewise `axios ^1.7.0` (`package.json:13`) is unused dead weight
  (Plan 30 R4). Both widen supply-chain surface for zero function.
- **Pool exists, unwired:** deployed-shape infra creates an invite-only
  pool + public client (`cognito.ts:14-20`, `generateSecret: false`), but
  has **no** domain/Hosted-UI config, no OAuth callback/logout URLs, no
  identity pool (correctly), and the frontend has no pool id/client id.
  The gateway JWT authorizer is wired (`buyer-lambda.ts:84ff`); the
  app-level default verifier still fails closed
  (`apps/buyer-api/src/buyer_api/auth.py:42-45` `NotImplementedError`) —
  i.e. in the Lambda composition the gateway is the enforcer, in local
  composition the app 401s everything until a `verify_fn` is injected.
  **Not this document's scope to fix; recorded because the login UI must
  target whichever verifier will actually accept its token** (§4, P0-0).
- **Token-type trap (must verify before building login):** the challenge
  says *"token de acesso"* (access token). Gabriel's BFF notes the opposite
  convention for *his* gateway: a REST Cognito authorizer with no scopes
  expects an **ID token** and rejects access tokens
  (`gabrielmissio/aws-agentic-app-starter`, `chatbot-frontend/src/lib/api.ts`
  + `infra/src/stacks/bff-stack.ts`). Our app-level verifier docstring
  accepts "ID/access tokens" (`auth.py:23`). Which type each deployed layer
  (APIGW HTTP authorizer vs app) accepts must be pinned by test before the
  login slice picks `fetchAuthSession().tokens.idToken` vs `accessToken`.

### 1.2 XSS surface — currently the strongest property of the app

- **Plain-text rendering everywhere.** Model/tool output renders as JSX
  text children only: assistant text `<p>{text}</p>`
  (`TurnOutcomeView.tsx:96-98`), clarification `:90-92`, commits
  `:58-60`, blocked entries `:28-31,39-41`, user messages
  (`ChatPanel.tsx:112`), session labels, error copy. React auto-escapes
  text children; grep-verified **no** `dangerouslySetInnerHTML`, no
  `innerHTML`, no markdown parser, no `eval`/`new Function` in `src/`.
- **Links: none rendered.** There is no `<a href>` built from model, tool,
  or catalog data anywhere, so the `javascript:`-URL / `window.opener`
  class of bugs is *absent by construction* today. The moment markdown
  links are introduced (§3/§4), this property must be re-earned
  deliberately (allowlisted URL transform + `rel="noopener noreferrer"`,
  as Gabriel's `AgentMarkdown.tsx` does).
- **Consequence:** today model output cannot restyle the page, inject
  markup, or steal the in-memory token — it can only be read. That is the
  right default for tool-output-bearing chat; OWASP's XSS guidance agrees
  (prefer safe text sinks; sanitizers only when HTML is a requirement).

### 1.3 Secrets exposure — none found (verified, not assumed)

- Grep over `apps/web/**` for `private.?key|secret|wallet|seed|mnemonic|
  AKIA|api[_-]?key|BEGIN` returns only the `type="password"` attribute
  (`App.tsx:201`). No wallet material, no seed phrase, no KMS id, no API
  key exists in source.
- The only build-time values are public-by-design: `VITE_BUYER_API_BASE_URL`
  (an API origin/prefix, `apiClient.ts:36-38`) — and, in the Vite *server*
  config only (never bundled), `VITE_BUYER_API_TARGET`
  (`vite.config.ts:9`). The `VITE_` prefix on the latter is a naming smell
  (it invites someone to read it via `import.meta.env` later) — rename
  candidate, not a leak.
- Current `main` has no built `apps/web/dist` in-tree to inspect; the
  deployed S3 bundle should be grepped at release time (script below, P0-4).
  Claim here is source-level: there is no code path that could embed a
  secret other than a future `VITE_*` env baked at build — which is why
  Plan 30 §3 G5 correctly rejected `VITE_DEV_BEARER_TOKEN` prefill.

### 1.4 Spend-cap UX truthfulness — honest, with one blank-form caveat

- **No client computation anywhere.** Grep-evident: no price/shipping/
  spend arithmetic, no oracle/catalog imports in `src/` (ADR 0001 honored).
  Commits render `store`/`product_id`/`coupon_code` verbatim
  (`TurnOutcomeView.tsx:58-60`); blocked `required`/`remaining` render via
  `String(number)` verbatim (`:30-31`) — no currency formatting, no totals.
- **Cap is a server-written setting, echoed back.** Dirty-only `PUT`
  (`SettingsPanel.tsx:118-151`), JSON number enforced (`:124-131`), on
  success the full server echo is adopted as panel state (`:78-89`,
  Plan 30 G1 option b). Copy is truthful: *"Alterar este valor vale a
  partir da próxima mensagem"* (`:190`, ACC-060 leg). On error, dirty
  state is kept and "saved" is never claimed (`:163-165`).
- **Caveat (accepted in Plan 30, still true):** before the first
  successful save in a page-load, the panel shows blanks — not the stored
  cap/CEP/method. A reviewer reading the empty cap field could misread
  "no cap" where the server default is 0.0 (purchases disabled). The UI
  does not *lie*, but it under-informs; closing it needs either the
  `PUT {}` read-through (Plan 30 G1c) or a backend `GET /settings`
  (touchpoint, §5). Do not "fix" by inventing a client-side default.
- **No remaining-budget display exists** — correctly, because the API
  returns none. Any future "you have $X left" widget must be fed by a
  backend field, never derived client-side (L46).

### 1.5 Errors, empty states, loading

- **Error taxonomy is complete and generic** (§1.4 of Plan 30 implemented):
  401/403/404/422-fields/500-network mapped in `apiClient.ts:104-117`,
  fixed pt-BR copy in `App.tsx:19-53`, 403/404 clear `session_id` and mark
  the conversation closed (`App.tsx:135-139`), retry resends the identical
  payload for 500/network only (`ChatPanel.tsx:117-125`). No raw server
  JSON ever reaches the DOM (ACC-066/071 honored).
- **Loading:** a single `sending` flag disables composer + send
  (`ChatPanel.tsx:138,142`) and a `saving` flag disables Salvar
  (`SettingsPanel.tsx:257`). There is **no** thinking/typing indicator —
  a long turn is a silent disabled form. This is the most visible demo-UX
  gap (§3).
- **Empty states:** none. No welcome message, no example prompts, no
  "what can I ask" affordance; a fresh page is two bordered boxes. For a
  7-minute presentation demo (challenge §Apresentação) this undersells —
  Gabriel's suggestions/welcome pattern (§2) is the cheap fix.
- **Settings local errors** exist (`SettingsPanel.tsx:126-128,154`) but
  render in bare `<p aria-live>` (`:261-262`); chat errors in a bordered
  banner (`App.tsx:210-220`). Adequate, unpolished.

### 1.6 Streaming — none (by frozen design, now the demo bottleneck)

- Exactly one synchronous `POST /chat` per turn (`apiClient.ts:119-129`);
  no polling, no SSE, no `EventSource`, no WebSocket (grep-verified).
  Plan 30 G3 accepted this because no backend stream route exists.
  Turns are strictly sequential (`App.tsx:97-99` guard; backend serializes
  per session). The UX cost is real (blank wait, no tool-call visibility,
  no partial answer) but the fix is a **backend** contract (streaming
  route) + frontend parser — a dedicated slice, not a polish item (§4 P1-3).

### 1.7 Accessibility basics — better than most demos, two gaps

Present: every input/select/checkbox has a `<label htmlFor>`
(`App.tsx:198`, `ChatPanel.tsx:131`, `SettingsPanel.tsx:176,194,213,241`);
real `<button type>`s; transcript and error regions `aria-live="polite"`
(`ChatPanel.tsx:105`, `App.tsx:210`); status badges are text, not
color-only (`TurnOutcomeView.tsx:99-103`); composer is a `<form>`
(Enter submits, `ChatPanel.tsx:130`); focus returns to the composer after
send (`:57-65,75`); conversation buttons carry `aria-current` (`:91-93`).

Gaps: (1) composer is a single-line `<input>` — no multiline, no
Shift+Enter convention, poor for the long shopping utterances the
benchmark uses; (2) no auto-scroll/follow logic (reader must scroll
manually; Gabriel's follow-slack pattern §2); (3) error banner is
`aria-live` but not `role="alert"`; (4) no visible `:focus-visible`
styling beyond browser default (acceptable per Plan 30 §6, but with
inline styles only there is no stylesheet to put it in — introducing
`styles.css` in the hardening slice should add it); (5) `lang="pt-BR"`
is correct (`index.html:2`).

### 1.8 Build / deploy shape — the proxy does not exist in production

- **Build:** `vite build` only (`package.json:7`); typechecking is a
  separate script (`:9`, `tsc --noEmit`) and is *not* part of `build` —
  a red typecheck can still ship a green build if CI runs only `build`.
  (Gabriel's starter runs `tsc --noEmit && vite build`,
  `chatbot-frontend/package.json` `"build"` — borrow that one-liner.)
- **Same-origin illusion:** default base `"/buyer-api"` (`apiClient.ts:37`)
  works only because `vite.config.ts:21-22` proxies it in `dev`/`preview`.
  A static `dist/` has **no proxy**: production correctness depends
  entirely on `VITE_BUYER_API_BASE_URL` being baked at build time pointing
  at the deployed buyer API (APIGW `execute-api` URL) — or on a same-origin
  gateway in front of S3. Neither is asserted anywhere in-tree; the
  deployed bundle's baked base URL is a release-checklist item (P0-4).
  Relatedly, a browser-direct call from the S3 origin to `execute-api`
  needs CORS (origin + `Authorization` header) on the API side — Plan 52
  left the browser-origin pick as a human decision (D6). Frontend cannot
  fix CORS; it can only be honest about depending on it.
- **Hosting:** IaC shape is private S3 + CloudFront OAC + SPA fallback
  (`infra/src/stacks/web.ts:25-55`), but the fellowship SCP denies
  CloudFront (Plan 52), so the *deployed* frontend is a manual S3 **website**
  bucket (public website endpoint, Plan 52 §"operator workaround"). Two
  consequences the re-evaluation must state plainly:
  1. **No security headers are possible** on S3 website hosting (no
     CloudFront response-headers policy): no CSP, no HSTS, no
     `X-Content-Type-Options`, no frame denial. Gabriel's starter ships
     exactly those via CloudFront (`frontend-stack.ts`
     `SecurityHeaders` policy) — unavailable to us under the SCP until
     hosting changes. Interim mitigation is limited to a `<meta>` CSP in
     `index.html` (script-src 'self' only; note meta CSP cannot do
     `frame-ancestors` and is trivially absent if the HTML is replaced —
     defense-in-depth, not a control).
  2. The bucket is public-read by construction of website hosting; there
     is no OAC. Acceptable for a public SPA bundle (it contains no
     secrets, §1.3), but it must be a *recorded* acceptance, not an
     accident.
- **Runtime config pattern (borrowable):** Gabriel injects config via a
  deploy-time `config.js` (`window.__APP_CONFIG__`) instead of build-time
  `VITE_*` baking (`chatbot-frontend/src/lib/app-config.ts`), so one
  bundle serves any environment by swapping a config file in the bucket.
  For our manual-S3 flow this removes the "rebuild to change API URL"
  footgun (§1.8 bullet 2) at near-zero cost — P0-3 candidate.

## 2. Gabriel reference findings

### 2.0 Identification and search log (evidence, not invention)

Queries run against the GitHub API on 2026-12-13 (`gh` authenticated as
`luiztosk`):

1. `gh search repos "chat" --owner luiztosk` → `[]` (no chat-named repo
   under luiztosk; full repo list inspected — 25 repos, none chat).
2. `gh api search/repositories?q=gabrielmissio` → workshop repo
   `gabrielmissio/Workshops-Agentic-Payments-2026-02` (the same workshop
   the challenge links at L43) plus profile repos.
3. `gh api users/gabrielmissio/repos?per_page=100` → 37 repos; the chat
   one is **`gabrielmissio/aws-agentic-app-starter`**:
   *"Agentic app scaffolding for AWS … Strands on Bedrock AgentCore
   Runtime, a React chat UI, a Lambda BFF, Cognito auth, durable
   conversations, guardrails, tracing and CDK"* (TypeScript).
4. `gh api search/repositories?q=agentic+payments+chat` → no fellow
   "Gabriel"; nearest fellow result was an unrelated Squad-7 repo
   (`IgorCauanAl/desafio-chatbot-mcp-agentic-payments-fde-squad7`, Python).
5. `gh api repos/luiztosk/scholarship-fde-agentic-payments-challenges/
   branches` → only `main` and `fellow/luiz-henrique-desafio-1`; no
   `gabriel*` fellow branch exists there. Code search for `gabriel` in
   that repo returned nothing.

Conclusion: "Gabriel" = **Gabriel Missio**, the workshop/fellowship
author already cited by the challenge itself. His chat reference is the
starter above (URLs below). No other Gabriel chat repo was found; if the
human meant a different Gabriel (e.g. a fellow's private branch), §5 D5
asks them to name it — nothing here depends on guessing.

Key files read (via GitHub contents API, raw):
`chatbot-frontend/{package.json,vite.config.ts,README.md}`,
`src/lib/{auth,api,bff-client,app-config,markdown,stream-parser}.ts`,
`src/components/{AuthScreen,ChatExperience,AgentMarkdown,ToolBadge,
ThinkingBubble}.tsx`, `infra/src/stacks/{auth-stack,frontend-stack}.ts`
in `gabrielmissio/aws-agentic-app-starter`.

### 2.1 Stack (for proportion, not imitation)

React **19.2** + Vite 8 + TypeScript 7, Tailwind 4 (Vite plugin),
`aws-amplify`/`@aws-amplify/auth` 6.20, `react-markdown` 10 + `remark-gfm`,
`lucide-react`, vitest 4. Backend: Lambda BFF (the *only* transport) →
Bedrock AgentCore (Strands) over SigV4; CDK infra; CloudFront+S3 frontend
with a deploy-time `config.js`. This is a full product scaffold; our buyer
is two REST endpoints behind an APIGW authorizer. **Borrow patterns, not
architecture**: no BFF, no AgentCore, no Identity Pool, no admin panel, no
MFA enrollment is needed or wanted here (SCP + challenge scope).

### 2.2 Patterns worth borrowing (mapped to our gaps)

| Gabriel pattern (file) | What it solves | Our §1 gap |
|---|---|---|
| **Embedded Amplify sign-in with challenge routing** — `AuthScreen.tsx` + pure `routeSignIn` in `lib/auth-steps.ts` (sign-in / confirm / `NEW_PASSWORD_REQUIRED` / TOTP), unit-tested without a browser; `isPublicSignUpEnabled()` mirrors the pool flag so invite-only renders *sign-in only* (`lib/auth.ts`) | L48b "login no frontend" done properly for invite-only pools: admin-created user → temporary password → forced change on first login | §1.1 (no login at all) |
| **No Identity Pool, no browser AWS creds** — Amplify configured with user pool only; browser carries a token to the BFF (`lib/auth.ts` comment, asserted absent in infra tests) | Keeps the browser incapable of composing trusted identity. Our equivalent already holds (Bearer to buyer-api only) — keep it | — (preserve) |
| **ID-token-to-authorizer discipline** — `fetchAuthSession()` → ID token, with the mismatch *explained in code* (`lib/api.ts`, `lib/bff-client.ts`) | Prevents the classic "valid login, 401 everywhere" failure | §1.1 token-type trap |
| **Runtime config over build-time env** — `window.__APP_CONFIG__` (`lib/app-config.ts`), `config.js` written by the frontend stack | One bundle, per-environment config; no rebuild-to-repoint | §1.8 baked-base-URL footgun |
| **CloudFront security-headers policy** — CSP `script-src 'self'`, `connect-src` pinned to execute-api + Cognito hosts only, HSTS, frame denial, referrer policy (`infra/.../frontend-stack.ts`) | Even with localStorage tokens (Amplify default), CSP closes the exfiltration path. **Unavailable to us on S3-website hosting** (§1.8) — borrow the *policy text* for the day CloudFront returns; use meta-CSP interim only | §1.8 |
| **Streaming chat UX** — SSE via BFF → `stream-parser.ts` (thinking-tag filter, tool-start status, *empty-reply* and *turn-limit* named errors so a truncated answer never looks complete); `ThinkingBubble.tsx` (animated dots); `ToolBadge.tsx` (tool name pill, localized, active=pulse); follow-slack auto-scroll + visual-viewport keyboard handling (`ChatExperience.tsx`) | Demo legibility: the audience sees thinking → tool → streamed answer, and failures are named, not silent | §1.5/§1.6 |
| **Safe markdown for agent text, plain text for user text** — `AgentMarkdown.tsx` (`react-markdown` + GFM, custom table/link components, `rel="noopener noreferrer"` on links) + `lib/markdown.ts` (streaming repairs: flattened-table re-chunking, unclosed-fence closing, complete-lines-only parsing). User messages deliberately stay unrendered text | Model tables/lists become readable without opening an XSS hole; user input never becomes a formatting surface | §1.2 (plain text today — safe but unreadable for tables) |
| **Server-backed conversations sidebar** — list titles only, fetch transcript on open, refresh *after* a turn (`conversations-api.ts`, README §Conversations) | Reload-surviving history | §1.5 (in-memory only; needs a backend GET — touchpoint) |
| **Suggestions + welcome bubble** (`ChatExperience.tsx` `SUGGESTIONS`, `welcome()`) | Cold-start demo affordance | §1.5 empty states |
| **Error-code localization** — server ships stable `code`, UI translates (`bff-client.ts` `ApiError{code,status,correlationId}`) | Errors stop depending on message prose; correlation id ties screen→logs | Partially have (status-mapped fixed copy is our equivalent) |
| **Test shape** — vitest component/lib tests incl. `markdown.test.ts`, `stream-parser.test.ts`, `auth-steps.test.ts` | Plan 30 Option A (no runner) was right for that slice; at the next size it stops being right | §4 P1-4 |

### 2.3 Patterns explicitly NOT to borrow

- **Lambda BFF / AgentCore transport**: our buyer-api *is* the BFF
  (authenticated, cap/ledger-owning). Adding a second hop adds SCP surface
  (Plan 52) for no contract gain.
- **MFA/TOTP enrollment, admin panel, groups UX**: challenge requires
  invite-only login, not MFA; admin invite tooling belongs to ops docs,
  not the buyer demo.
- **React 19 / Vite 8 / Tailwind 4 upgrade as a "refresh"**: no security
  or contract property improves; it churns the lockfile and every
  component for cosmetics. If a styling system is wanted, adopt it inside
  the hardening slice (§4 P1-2), on the current React 18.
- **Amplify's default localStorage token persistence**: Gabriel accepts it
  *behind a strict CSP*. We cannot ship that CSP on S3-website hosting
  today (§1.8), so our login slice should keep tokens **in memory**
  (Amplify can be configured to memory storage, or hold the session
  tokens in React state and use Amplify only for the sign-in calls) until
  headers exist. Trade-off recorded in §3.2.

## 3. Modern reference patterns (2026, mainstream only)

### 3.1 Streaming chat UI conventions

The converged shape (Gabriel's starter is representative; ChatGPT/
Claude-style UIs likewise): (a) optimistic user bubble + immediate
"thinking" affordance; (b) token streaming with markdown rendered only
from *complete* lines (partial last line as plain text) so tables/fences
don't flash broken; (c) tool calls as labeled pills/badges with an active
state, separate from prose; (d) follow-bottom auto-scroll that yields
when the reader scrolls up; (e) named terminal failures (empty reply,
truncated-by-limit, transport error with retry) instead of an empty or
half-finished bubble. Transport is fetch-streamed SSE (`fetch` +
`ReadableStream` reader, since `EventSource` cannot send the
`Authorization` header) — our `apiClient` would need a streaming sibling,
not a rewrite.

### 3.2 Safe markdown: prefer the AST renderer, sanitize only if HTML is required

- **`react-markdown` (remark/rehype → React elements) is safe by default**:
  it never uses `dangerouslySetInnerHTML`, escapes/discards raw HTML
  unless `rehype-raw` is added, and its default `urlTransform` allowlists
  `http/https/mailto/…` protocols — the documented XSS footguns are
  *overriding* `urlTransform` insecurely or adding unsafe plugins
  (react-markdown README §Security). Gabriel's usage (GFM plugin, custom
  components, link `target=_blank rel="noopener noreferrer"`) is the
  reference shape. Its README further recommends `rehype-sanitize` when
  even plugin output must be schema-constrained.
- **DOMPurify** is OWASP's recommended HTML sanitizer *when untrusted HTML
  must be rendered* (OWASP XSS Prevention Cheat Sheet §HTML Sanitization:
  `DOMPurify.sanitize(dirty)`, kept patched). It is the wrong tool here:
  we never need raw HTML from the model; an AST renderer that cannot
  emit one is strictly stronger than sanitizing HTML after the fact.
  Reserve DOMPurify for a future rich-HTML feature, if one ever appears.
- **Rule for this repo:** model text → `react-markdown`+`remark-gfm` (or
  stay plain-text); user text → plain text always; `rehype-raw` forbidden
  without a paired `rehype-sanitize` schema and a security review;
  links always `rel="noopener noreferrer"`.

### 3.3 Token storage trade-offs (the decision inside P0)

| Option | XSS exposure | Reload UX | Notes |
|---|---|---|---|
| **Memory only** (current paste field; Amplify sign-in with in-memory token hold) | None from storage — a script must already be running in-page to read state (and then the game is lost anyway) | Re-login per reload | Safest available without headers; refresh token never touches disk. **Recommended while hosting is S3-website (no CSP)** |
| Amplify default (localStorage) | Any XSS = token theft until expiry; mitigated by strict CSP (`script-src 'self'`, pinned `connect-src`) | Survives reload | Gabriel's choice *with* CloudFront headers. Adopt only together with headers (§5 D2) |
| `sessionStorage` | Same XSS class as localStorage, tab-scoped | Survives reload in tab | Middle ground, still script-readable; no security advantage worth the complexity |
| HttpOnly cookie + backend session | Not script-readable | Survives reload | Requires backend session/BFF changes — explicitly out of scope (contract stays) |

Mainstream guidance (OWASP JWT/cheat sheets, OAuth 2.0 Security BCP
RFC 9700) converges on: short-lived tokens, memory preferred for
script-accessible tokens, refresh handled by not exposing long-lived
material to page script. Our paste-field already implements the storage
half correctly; the login slice must not regress it casually to gain
reload convenience.

### 3.4 Cognito: Hosted UI vs embedded (Amplify) for an invite-only pool

- **Hosted UI** (redirect to Cognito domain, PKCE code flow): least
  credential-handling code, hosted MFA/consent pages, sign-up link simply
  *absent* when `selfSignUpEnabled=false`. Costs: full-page redirects
  (demo flow leaves the branded page), Web Domain + callback URL infra,
  branding limits, and tokens land in the SPA via URL/code exchange —
  storage question (§3.3) returns unchanged.
- **Embedded (Amplify `signIn`/`confirmSignIn`)**: in-page branded login
  (Gabriel's `AuthScreen`), first-login `NEW_PASSWORD_REQUIRED` handled
  inline, no redirects. Costs: the page handles passwords (normal for
  Amplify), challenge chaining must be implemented carefully (Gabriel's
  tested `routeSignIn` pure function is the pattern), and the deprecated
  `amazon-cognito-identity-js` currently in `package.json` should be
  *replaced* by `@aws-amplify/auth` v6, not used.
- **Recommendation for this challenge:** embedded Amplify, sign-in-only
  view (no sign-up form — pool flag mirrored client-side as in Gabriel's
  `isPublicSignUpEnabled`), memory-held tokens, ID/access type per the
  P0-0 verification. Hosted UI is the fallback if the human prefers zero
  credential code (§5 D1).

## 4. Recommendation: keep-and-harden (prioritized, effort in days)

Scope law for every item: **the backend auth contract stays** — Bearer
validation on `POST /chat` + `PUT /settings`, gateway authorizer, payload
shapes, and error taxonomy are untouched. Frontend-only unless marked
⟡backend/infra touchpoint (those need their own slices + freeze).

### P0 — security / contract truthfulness

| # | Change | Where | Effort |
|---|---|---|---|
| P0-0 | **Pin token type**: one test call each way (ID vs access token) against the deployed gateway+app composition; record which the authorizer accepts. Blocks P0-1 choice | evidence only | 0.5 d |
| P0-1 | **Real invite-only login**: embedded Amplify (`@aws-amplify/auth`, replacing unused `amazon-cognito-identity-js`): sign-in-only screen, `NEW_PASSWORD_REQUIRED` first-login flow, memory-held token, sign-out; paste-field removed. Runtime config supplies pool/client ids (P0-3). Copy: pt-BR; identifiers English | frontend + ⟡pool client OAuth/domain config if Hosted UI chosen instead (D1) | 2–3 d (embedded) / 1–2 d (Hosted UI) |
| P0-2 | **Remove dead deps** (`axios`, old cognito SDK if unused after P0-1) + regenerate lockfile; add the CSP `<meta>` interim (`script-src 'self'; object-src 'none'; base-uri 'self'`) with a comment recording it is *not* a substitute for headers | frontend | 0.25 d |
| P0-3 | **Runtime config**: `config.js` (`window.__APP_CONFIG__`) for API base + pool ids, replacing build-time `VITE_BUYER_API_BASE_URL` baking (keep build-time fallback for local dev) | frontend (+ deploy step writes `config.js`) | 0.5 d |
| P0-4 | **Release checks** (scripted, in PR template): grep built bundle for secret patterns; assert baked/served API base = deployed buyer origin; unauthenticated `POST /chat` + `PUT /settings` return 401 and create no task (L71 script, backend-executed) | process | 0.25 d |
| P0-5 | ⟡ **CORS truthfulness**: confirm/gate the deployed buyer API allows the S3-website origin with `Authorization` (Plan 52 D6 pick). Frontend change: none — recorded here so P0-1 isn't demoed against a browser-blocked API | ⟡infra/backend slice | 0.5–1 d (verify; fix only if broken) |

### P1 — UX / demo polish (the 7-minute presentation surface)

| # | Change | Where | Effort |
|---|---|---|---|
| P1-1 | **Safe markdown for assistant text** (`react-markdown`+`remark-gfm`, link hardening per §3.2; user text stays plain) + thinking indicator while `sending` | frontend | 0.5–1 d |
| P1-2 | **Composer/chat ergonomics**: `<textarea>` (Enter send, Shift+Enter newline), auto-resize, follow-bottom scroll, welcome bubble + 2–3 suggestion prompts (pt-BR copy, server spends nothing for suggestions — they're local), minimal `styles.css` (design tokens, `:focus-visible`) — *no framework swap* | frontend | 1–2 d |
| P1-3 | ⟡ **Streaming** (SSE turn stream + stream-parser + tool/status badges for commits/blocked): requires a backend streaming route — separate frozen slice; frontend parser alone estimated here | ⟡backend+frontend | 3–5 d total (defer until backend slice exists) |
| P1-4 | **Component tests** (vitest + Testing Library, exact pins): markdown safety fixtures (script/`javascript:` payloads render inert), 401/403/404/422 rendering, dirty-only settings body, login challenge routing (pure-function pattern). Supersedes Plan 30 Option A at this size | frontend | 1–2 d |

### P2 — nice-to-have

- Server-backed conversation list/history ⟡ (needs `GET` routes; 2–3 d backend + 0.5 d frontend). Until then the in-memory list + honest reload copy stands.
- Pre-filled settings on load via `PUT {}` read-through (Plan 30 G1c; 0.25 d) *or* ⟡`GET /settings` (preferred long-term; 0.5 d backend). Pick one in D4 — do not ship both.
- Remaining-budget/cap display ⟡ — only if/when the API returns ledger state (L46-honest); never client-derived.
- i18n switcher, dark mode, syntax highlighting: cosmetic; explicitly deprioritize for a security/demo deliverable.
- React 19/Vite/Tailwind major upgrades: only piggybacked on a future slice that already churns the lockfile for other reasons.

**Explicitly NOT touched (scope guard):** buyer seller APIs and their
routes; x402 seller surface (must stay Cognito-free, L48c); cap/ledger
semantics and payload shapes; `features/*.feature` text (new UI scenarios
via the normal freeze path, cf. Plan 30 §8/ACC-067…071); challenge
statement; infra stacks beyond the marked ⟡ items; any client-side price,
spend, or remaining-budget computation (ADR 0001).

## 5. Decision points for the human

- **D1 — Login mechanism:** embedded Amplify sign-in (recommended; branded,
  no redirects, ~2–3 d) vs Cognito Hosted UI (less code, redirect flow,
  ~1–2 d, + pool domain/callback infra)?
- **D2 — Token persistence:** memory-only until security headers exist
  (recommended under S3-website hosting) vs Amplify-default localStorage
  *conditional on* a hosting change that restores CSP?
- **D3 — Hosting acceptance:** record the manual S3-website deployment
  (public bucket, no headers) as an accepted demo posture, or prioritize
  a CloudFront-capable account path in infra? (SCP currently denies
  CloudFront — Plan 52.)
- **D4 — Settings prefill:** `PUT {}` read-through now vs a proper
  ⟡`GET /settings` backend slice?
- **D5 — "Gabriel" identity:** confirm Gabriel Missio's
  `aws-agentic-app-starter` (§2) is the intended reference — the only
  Gabriel chat repo found (search log §2.0). If a fellow's branch was
  meant, name it and §2 gets a supplement.
- **D6 — Streaming now or later:** fund the ⟡backend streaming slice
  before the presentation, or demo with P1-1/P1-2 polish only?

## 6. Sources

- Challenge pointers: `DONT-MODIFY-desafio-agentic-payments-x402.md:46-48,71`.
- Our code: `apps/web/{package.json,vite.config.ts,index.html,tsconfig.json}`,
  `apps/web/src/{App.tsx,apiClient.ts,types.ts,main.tsx}`,
  `apps/web/src/components/{ChatPanel,TurnOutcomeView,SettingsPanel}.tsx`;
  `docs/plans/30-web-ui.md` (§1 contract, §3 G1–G5, §8 ACC-067…071, §11 exit);
  `infra/src/stacks/{cognito.ts:14-20,web.ts:25-55,buyer-lambda.ts:84-114}`;
  `apps/buyer-api/src/buyer_api/auth.py:16,23,42-63`;
  `docs/plans/52-lambda-hosting-variant.md` (SCP denies CloudFront; S3-website
  workaround; browser-origin D6).
- Gabriel (all `github.com/gabrielmissio/aws-agentic-app-starter`):
  `chatbot-frontend/package.json`, `vite.config.ts`, `README.md`,
  `src/lib/{auth,api,bff-client,app-config,markdown,stream-parser}.ts`,
  `src/components/{AuthScreen,ChatExperience,AgentMarkdown,ToolBadge,ThinkingBubble}.tsx`,
  `infra/src/stacks/{auth-stack,frontend-stack}.ts`; search log §2.0.
- Mainstream references: react-markdown README §Security
  (`github.com/remarkjs/react-markdown` — safe by default, `urlTransform`,
  `rehype-sanitize`); OWASP XSS Prevention Cheat Sheet
  (`cheatsheetseries.owasp.org`) §HTML Sanitization (DOMPurify) and safe
  sinks; OWASP JWT Cheat Sheet / RFC 9700 OAuth Security BCP (token
  storage posture, §3.3). No secret values appear in this document.

## 7. Slice C outcome (2026-12-13, appended by gauntlet_main)

Plan 54 P1-1/P1-2 delivered on branch `slice/frontend-bubbles` as a PR to
`main` (no merge, no deploy by the slice session; coordinator publishes
the build after merge). `apps/web/**` only: bubble message interface
(user/assistant alignment, avatars, timestamps via optional
`LocalTurn.createdAt`, follow-bottom auto-scroll, textarea autosize,
thinking bubble with animated dots, error bubble reusing the failed
turn's retry), safe assistant markdown (`react-markdown` 9.0.3 +
`remark-gfm` 4.0.1 exact pins, no `rehype-raw`, links
`rel="noopener noreferrer"`; user text stays plain), commit/blocked
chips from the existing outcome shape (no invented amounts),
clarification callout, empty-state suggestion chips, and a11y basics
(`aria-live`, `role="status"` pending, focus management,
`:focus-visible`). Backend contract unchanged (sync `POST /chat`, no
streaming invented); slice-B auth/settings/invite semantics untouched
(`apiClient.ts`/`types.ts` byte-untouched). Gauntlet: coder → cleaner
(behavior-preserving dedupe + standalone lockfile sync) → QA PASS
(diff+evidence only). Loops: 0. Gates: web `npm test` 39 passed (22
pre-existing + 17 new component tests), typecheck 0, `npm run build`
green, bundle secret grep: no secret values (benign React
property-table tokens only); Python `scripts/gates/check.sh`: all six
PASS (`survived=0 unchecked=0`). Streaming (P1-3) remains a separate
backend slice, unfunded here.
