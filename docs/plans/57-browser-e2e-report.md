# 57 — Browser E2E verification report (deployed bubble UI)

> **Status: REPORT-ONLY. No code changed by this slice.**
> Date: 2026-12-13. Target: deployed stack, no local servers
> (`https://desafio2-web-826373215570.s3.amazonaws.com/index.html`).
> Expected UI shape per `docs/plans/54-frontend-reevaluation.md` §7
> (bubble UI, PR #61): bubble transcript, textarea composer, thinking
> bubble, suggestion chips, safe assistant markdown.
> Overall: **functional GO** (login → chat round-trip → sign-out, deployed
> CORS fix verified from a real browser origin); **strict zero-console-error
> criterion NO-GO** due to one low-severity favicon defect (D1).

## Method

- New isolated Chromium instance: `google-chrome --headless=new`,
  `--remote-debugging-port=9223` (9222 left untouched),
  `--user-data-dir=<worktree>/.e2e-profile` (scratch profile, created for
  this slice and deleted at cleanup). The human's main browser/profile was
  never used. CDP-driven via `puppeteer-core` connected to the 9223
  browser endpoint. (The first launch exited after an exploratory
  disconnect and was relaunched on the same isolated scratch profile;
  all step evidence below comes from the final single-session run, plus
  the cold-load exploration noted in Step 1.)
- Dedicated deployed-pool test user signed in with the permanent password
  already set for `E2E_TEST_USERNAME` / `E2E_TEST_PASSWORD` from the
  worktree `.env`. Credential values were read only inside the automation
  process, were scrubbed from every captured string, and appear nowhere
  in this report, logs, or screenshots (screenshot taken only after
  login completed, with the password field absent from the DOM).
- Viewport 1280×900. One chat message sent (Bedrock token spend:
  fractions of a cent, authorized).

## Step results (go / no-go per step)

| Step | Verdict | Evidence |
|---|---|---|
| 1. Load + login screen | **GO** | Cold load HTTP 200 (exploration run); flow run HTTP 304 (warm cache in the same scratch profile). Title `desafio-2 — Agente x402`. Sign-in form rendered (no blank page): `input#sign-in-email` (type email, `autocomplete=username`), `input#sign-in-password` (type password, `autocomplete=current-password`), submit button `Entrar`. Headings: title + `Entrar`. |
| 2. Sign in → authenticated chat UI | **GO** | Submitted `Entrar`; within ~2 s the login form was replaced (no forced-change challenge). Password field absent. Chat UI present: `div.transcript` (`aria-live=polite`) with welcome text `Olá! Envie uma mensagem para começar.`, three `button.suggestion-chip` (`Olá! Como você pode me ajudar?`, `Quero comprar um produto. Por onde eu começo?`, `O que você consegue fazer?`), composer `textarea#chat-message` in `form.composer`, `Enviar` send button (disabled while empty), `Sair` and `Nova conversa` buttons, settings panel (`Configurações`). |
| 3. Send message → assistant bubble | **GO** (assertion = non-empty assistant bubble ≤150 s) | Sent `Qual cupom tem o maior desconto? Responda curto.` via composer + Enter. Thinking bubble observed: **yes** — `div` with `role=status`, class `bubble bubble-assistant bubble-thinking`, `aria-label=Pensando…`, text `Pensando…`, composer disabled while pending. Assistant reply arrived and composer re-enabled at ~3 s poll. No error bubble. Final assistant text (first 200 chars): `Preciso verificar os cupons disponíveis. Deixa eu checar isso para você.\n\nInfelizmente, não tenho uma ferramenta direta para listar cupons e seus descontos. Para descobrir qual cupom tem o maior desco` (full bubble 416 chars, then asks which coupon the user would like to use). Answer-quality note: D2. |
| 4. Zero console errors / failed requests | **NO-GO (strict)** — single low defect | Console: exactly **1 error** in the whole flow, at load phase: `Failed to load resource: the server responded with a status of 403 (Forbidden)` for `GET …/favicon.ico` → 403. Failed requests: **0**. HTTP responses ≥400: only that same favicon 403. **No CORS/preflight failures and no API 4xx/5xx** — all authenticated browser-origin calls succeeded, confirming the deployed CORS fix (PR #62). See D1. |
| 5. Screenshot + sign out | **GO** | Pre-screenshot DOM check: no password field present. Screenshot `.e2e-shots/final-state.png` (scratch, not committed), 116463 bytes, SHA-256 `dd36efc19e1c53e02c572a32a9b4db301f6113a928145b515765d20a703c2264` (independently re-hashed after capture and matched). Visually verified: user/assistant bubbles with avatars and timestamp, safe-markdown rendering (bold numbered list), composer, settings panel; no credentials visible. Clicked `Sair`; login screen returned (`#sign-in-email` present, body `Entrar / E-mail / Senha / Entrar`). |
| 6. Cleanup | **GO** | Chromium stopped/exited; `.e2e-profile`, `.e2e-shots`, `.e2e-runner` deleted. Verified afterwards: port 9223 not listening and no process using the 9223 debug port or the scratch profile remains. Screenshot retained only as the hash above. |

## Console / network summary

- Console events (whole flow): 0 warnings/errors other than the single
  load-phase resource error listed in Step 4. No `pageerror` events.
- Request failures (`requestfailed`): 0.
- HTTP ≥400 responses: 1 — `GET https://desafio2-web-826373215570.s3.amazonaws.com/favicon.ico`
  → 403 (load phase only). No buyer-API, Cognito, or Bedrock-facing
  browser request failed or returned an error status; URLs are reported
  without query strings and no token material was captured in logs.

## Defects (reported, not fixed in this slice)

- **D1 — Low — favicon 403 breaks the zero-console-error criterion.**
  A cold load requests `/favicon.ico` from the S3 website origin and
  receives 403, producing the flow's only console error. No functional
  impact observed, but any "zero console errors" release gate will fail
  until a favicon is served (or the request is otherwise satisfied).
- **D2 — Low — assistant does not answer the coupon-ranking question.**
  To `Qual cupom tem o maior desconto? Responda curto.` the assistant
  replied (non-empty bubble, so Step 3 passes) that it has no direct
  tool to list coupons/discounts and suggested checking email/the site
  promotions section, then asked which coupon the user wants to use.
  If coupon listing is within the intended tool inventory, this is a
  functional gap for this class of question; if it is by design, it is
  an honest non-answer rather than an error.

## Observations (info, not defects)

- The post-login DOM contains two `Nova conversa` buttons; only one is
  visible at 1280×900 in the screenshot (consistent with a responsive
  duplicate). No user-visible duplication observed.
- The screenshot confirms the §7 bubble shape end-to-end (aligned
  user/assistant bubbles, thinking state was captured in DOM polling,
  chips in the empty state, markdown rendered safely for assistant text
  while user text remains plain).

## Limitations

- Single viewport (1280×900), single chat turn, single run. The 304 in
  the flow run is the scratch profile's warm cache after the cold-load
  exploration, which returned 200; both renders asserted the login
  screen correctly.
- This report verifies the deployed UI/auth/CORS path only; it makes no
  claim about backend behavior beyond the one observed chat reply.
