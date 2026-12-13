# 58 — Frontend redesign: branding tokens, collapsible panels, spend-cap copy, favicon

> **Status: DRAFT for human freeze (specifier, 2026-12-13). No code in this
> document.** Implements the human direction of 2026-12-13 (frontend is
> crude: unstyled login top-left, default typography, no layout/panels).
> Per ADR 0005 §3 the coder starts only after the human freezes this plan.
> **Diff boundary for the coding slice: `apps/web/**` only (+ this plan,
> already written).** No root `design/identity/` in this slice (§D3),
> no backend/infra/scripts/features changes, no new dependencies.
>
> Evidence anchors read for this spec: `AGENTS.md`;
> `docs/adr/0005-locked-agent-directives.md`;
> `docs/plans/54-frontend-reevaluation.md` (§2 Gabriel findings, §4 P1,
> §7 slice-C outcome: PR #61 bubble interface);
> `docs/plans/55-cognito-login-invites.md` (§D6 flow contract lines
> 395–431, §D3 memory tokens lines 219–230);
> `presentation/research/branding-identity.md` (§§4–6, esp. §4.5
> dark-primary recommendation lines 431–435);
> `presentation/research/design-foundations.md` §5.3 token table
> (lines 525–555); `presentation/slides/assets/deck.css:4-19` (`:root`);
> `apps/web/src/{App.tsx,styles.css,main.tsx}`,
> `apps/web/src/components/{AuthScreen,ChatPanel,SettingsPanel,
> AdminInvitePanel,TurnOutcomeView,AgentMarkdown}.tsx`,
> `apps/web/src/lib/id-token.ts`, `apps/web/index.html`,
> `apps/web/package.json` (React 18.3.1, react-markdown 9.0.3,
> remark-gfm 4.0.1, vitest 2.1.9 — all exact pins, unchanged here).

Problem in one line: the authenticated/app shell and the login are
browser-default inline styles (`App.tsx:100-106` `pageStyle`,
`AuthScreen.tsx:48` `maxWidth:360` top-left, native controls),
`styles.css:6-25` carries an invented light palette unrelated to the
deck identity, the three side panels always render expanded, and the
spend cap is labelled per-message when the backend field is per-turn
(one user message → one agent-loop task → one response).

Out of scope (recorded, not deferred silently — §Follow-ups): trace
panel UI (backend sibling defines the endpoint first), backend spend-cap
default change, streaming (Plan 54 P1-3 backend slice), framework/React
upgrades, root token governance.

## D1. Layout structure

Two shells, both driven by classes in `styles.css` (remove `pageStyle`
and every layout inline style in `App.tsx`, `AuthScreen.tsx`,
`SettingsPanel.tsx`, `AdminInvitePanel.tsx`):

**Unauthenticated (sign-in / new-password): centered auth card.**

```
.auth-shell            min-height:100vh; display:grid; place-items:center; padding:24px
└── .auth-card         width:min(400px,100%); padding:var(--space-lg)
    ├── h1.app-title   "desafio-2 — Agente x402" (exact existing text,
    │                   centered, serif — §D3 type rule)
    └── AuthScreen     <section class="auth-screen"> (h2 Entrar /
                        Definir nova senha, forms, DEV shim — §D6)
```

Mobile: `.auth-shell` padding 16px, card padding `--space-md`.

**Authenticated: header + chat main + sidebar stack.**

```
.app-shell             max-width:1280px; margin:0 auto; padding:24px (16px ≤900px)
├── header.app-header  h1.app-title (left) — NO Sair button here (§D2)
├── .error-banner      (only when App error ≠ null; replaces inline #a00 box)
└── main.app-main      display:flex; gap:24px; align-items:flex-start
    ├── ChatPanel      flex:2 1 520px — main area, always open (§D2)
    └── .app-sidebar   flex:1 1 340px; max-width:400px; column; gap:16px
        ├── CollapsiblePanel "Conta"            (AccountPanel, §D2)
        ├── CollapsiblePanel "Configurações"    (SettingsPanel form)
        └── CollapsiblePanel "Convidar usuário" (AdminInvitePanel form,
                                                  admins only — gate §D6)
```

Responsive: `@media (max-width: 900px)` — `.app-main` becomes one
column; `.app-sidebar` width 100%, max-width none; DOM order is the
stack order (chat → Conta → Configurações → Convidar). No horizontal
scroll at 360px: `.app-shell`/`main` children `min-width:0`,
`.chat-panel` keeps its existing `min-width:300px` → drop to `0` under
the breakpoint via the existing `.chat-panel` rule adjustment.

## D2. Collapsible panels, account panel, sign-out relocation

**Decision: chat is not collapsible in this slice** (always rendered —
it is the main area). Settings, Invites, and Account start **collapsed**
every page load. Nothing persists: open/closed is React state only —
no `localStorage`, `sessionStorage`, cookie, or URL state anywhere.

New component `apps/web/src/components/CollapsiblePanel.tsx`:

```tsx
interface CollapsiblePanelProps {
  panelId: string;            // "panel-account" | "panel-settings" | "panel-invites"
  title: string;              // pt-BR heading copy, exact strings below
  defaultOpen?: boolean;      // default false; no call site passes true here
  children: ReactNode;
}
```

DOM contract (identical shape for all three panels):

```html
<section class="panel" aria-label="{title}">
  <h2 class="panel-heading">
    <button type="button" class="panel-toggle" id="{panelId}-toggle"
            aria-expanded="false" aria-controls="{panelId}-body">
      {title}<span class="panel-chevron" aria-hidden="true">⌄</span>
    </button>
  </h2>
  <div class="panel-body" id="{panelId}-body" hidden>
    {children}
  </div>
</section>
```

Rules (each is test-pinned in §D7):

1. Internal `useState(defaultOpen ?? false)`; toggle flips it;
   `aria-expanded` always mirrors state; chevron is decorative
   (`aria-expanded="true"` → `transform:rotate(0)`, collapsed →
   `rotate(-90deg)`) and never the sole state indicator.
2. **Children stay mounted while collapsed** (`hidden` attribute on
   the body div, CSS `.panel-body[hidden]{display:none}`) — collapsing
   Settings mid-edit must not lose dirty input; state resets only via
   the existing `resetEpoch` effect on token change. Unmount-on-collapse
   is a defect in this slice.
3. Heading ownership moves to the wrapper: `SettingsPanel` and
   `AdminInvitePanel` lose their own `<section>` + `<h2>` (wrapper
   supplies both; `aria-label` values preserved: `Configurações`,
   `Convidar usuário`). Their forms, field ids, and logic are
   untouched (§D6).
4. ChatPanel, TurnOutcomeView, AgentMarkdown `.tsx` files are
   **byte-untouched**; the bubble interface is restyled purely through
   `styles.css` class definitions (§D3).

**Account panel** — new `apps/web/src/components/AccountPanel.tsx`,
minimal honest content, nothing invented:

```tsx
interface AccountPanelProps {
  email: string | null;   // from UNVERIFIED claims, cosmetic only (below)
  isAdmin: boolean;       // existing App flag, same source as invites gate
  onSignOut: () => void;  // existing App handleSignOut, relocated verbatim
}
```

Body, in order: (a) email line when `email !== null`
(`<p class="account-email">{email}</p>`), otherwise the line
`Sessão ativa`; (b) badge `Administrador` (`.status-badge` restyled)
iff `isAdmin`; (c) the sign-out button `Sair` (`.btn-secondary`).

**Sign-out decision: MOVE, do not duplicate.** The header `Sair`
button (`App.tsx:391-393`) is deleted; the sole `Sair` in the
authenticated DOM is the AccountPanel one, wired to the unchanged
`handleSignOut`. Rationale: one control, one handler, no duplicate
accessible names; the `Conta` toggle is always visible, so the path
remains one click away. Trade-off recorded in §Risks (collapsed by
default hides sign-out behind the toggle).

Email source (the only new claim read in this slice): `App` already
decodes claims in `setHeldToken` (`App.tsx:131-134`). Extend that one
function — and only that function — to also compute
`setAccountEmail(emailFromClaims(claims))`, where `emailFromClaims`
is added to `apps/web/src/lib/id-token.ts` beside the existing
helpers (their behavior unchanged): returns the `email` claim iff it
is a non-empty string after trim, else `null`; never throws. Same
trust class as `hasAdminGroup` (Plan 55 §D5.3): cosmetic display of
the user's own session identity on their own screen; never sent,
never logged, never used for any gate. Clearance is automatic:
sign-out/expiry call `setHeldToken(null)` → claims `null` → email
`null`. The dev-shim path (opaque token, no JWT) yields `null` →
`Sessão ativa` fallback. No `sub`, token fragment, or expiry is ever
rendered.

## D3. Token application inside `apps/web` (dark-primary v0)

**Decision: dark-primary mapping v0** (branding §4.5 recommendation,
lines 431–435). Rationale: every deck text token is already computed
AAA on the dark ground (foundations §5.3: text 15.96:1, accent-text
7.80:1, proof 10.65:1), while a light web ground would need darkened
accent/proof steps that do not exist in the source tokens (proof on
paper = 1.50:1 — branding §1.3) — inventing them here would violate
"no invented palette". Semantic names below are mapping-ready: a
future light theme becomes a second `:root` mapping, not a redesign.
No `prefers-color-scheme` auto-switch in this slice.

**Home:** a replacement `:root` block at the top of
`apps/web/src/styles.css` (the file already exists; `main.tsx`
already imports it). This slice must **not** create the root
`design/identity/tokens.css` (Phase-5 governance, §Follow-ups); the
header comment of the block records the source verbatim-normative:

```css
/* Web semantic tokens — sourced from presentation/slides/assets/deck.css
   :root (dark-primary v0, Plan 58 §D3). Root design/identity/tokens.css
   governance is a Phase-5 follow-up; until then deck.css is canonical
   and this block must not drift from it. Hex canonical; no OKLCH here. */
```

Hex only in web v0 (OKLCH parity arrives with the root tokens file).
Alpha derivations below are white/proof/accent tints **of source
tokens**, documented as semantic steps — no new hues.

| Source token (`deck.css:5-15`) | Web semantic token | Value | Usage in `apps/web` |
|---|---|---|---|
| `--ground` | `--surface-ground` | `#07090d` | `body`/app-shell bg; text-input bg |
| `--ground-2` | `--surface-ground-2` | `#0d1117` | transcript bg |
| `--card` | `--surface-card` | `rgba(255,255,255,0.045)` | panel + auth-card bg; assistant/welcome bubble base |
| `--text` | `--text-primary` | `#e8e6df` | all primary text (15.96:1 AAA on ground) |
| `--text-2` | `--text-secondary` | `#d6dae1` | secondary emphasis text (14.21:1) |
| `--muted` | `--text-muted` | `#9aa3ad` | helper/meta text only, never sole carrier of critical info (7.80:1; ≥14px) |
| `--accent-text` | `--accent-text` | `#6aa2ff` | markdown links, focus ring, checkbox accent (7.80:1 AAA) |
| `--brand` | `--accent-brand` | `#0052ff` | **graphic fill only**: primary-button bg (Enviar/Entrar/Salvar/Enviar convite). Never text, never borders. |
| — (pair of above) | `--text-on-brand` | `#ffffff` | label on `--accent-brand` fills only (5.75:1 AA, foundations §5.3) |
| `--proof` | `--proof` | `#e8b64c` | **proof/delta graphic only**: commit-chip left border (§D3 below). Never web text in v0. |
| `--proof-soft` | `--proof-soft` | `#f5d78a` | favicon letter fill only (§D5) |
| `--line` | `--border-hairline` | `rgba(255,255,255,0.09)` | panel/bubble/transcript/card borders |
| derived alpha step | `--border-strong` | `rgba(255,255,255,0.18)` | input/select/chip borders |
| derived danger step* | `--danger` / `--danger-surface` | `#ff8a7a` / `rgba(255,138,122,0.10)` | error banner + error bubble border/surface; text stays `--text-primary` |
| proof alpha tint | `--warning-surface` / `--warning-border` | `rgba(232,182,76,0.08)` / `rgba(232,182,76,0.45)` | blocked-row surface/border (graphic; text primary) |
| accent alpha tint | `--clarification-surface` / `--clarification-border` | `rgba(106,162,255,0.08)` / `rgba(106,162,255,0.35)` | clarification callout |
| card alpha steps | `--bubble-user-surface` / `--bubble-assistant-surface` / `--avatar-surface` | `rgba(255,255,255,0.12)` / `rgba(255,255,255,0.06)` / `rgba(255,255,255,0.12)` | bubble + avatar differentiation on `--surface-ground-2` |
| `--serif` / `--sans` / `--mono` (deck.css:16-18, verbatim stacks) | `--font-display` / `--font-sans` / `--font-mono` | same stack strings | display / UI / identifiers+money (tabular via existing mono use) |

\* `--danger`: the legacy web `#a00` on the dark ground fails AA as
text/border ink; `#ff8a7a` is the same hue stepped in lightness per
the foundations §5.3 method (hold hue, step L) — a semantic
adaptation, not a new hue. Changing any alpha/derived value requires
recomputing its pair ratios by the WCAG 2.2 method of foundations
§2.4 before landing.

Contrast floor (binding): **AA 4.5:1 for every text/background pair
actually rendered, including layered surfaces** (card alpha over
ground-2 is the worst stack; primary/secondary text stay ≥7:1 there,
muted stays ≥4.5:1). `--accent-brand` never carries small text
(3.46:1 — graphic-only rule travels with the token). Gold is never
body text in web v0. Color is never the sole carrier (badges keep
text labels, toggles keep `aria-expanded`).

**Scale tokens** (8px unit, foundations §5.2; replaces the ad-hoc
`--space-xs/sm/md` literals): `--space-xs:8px; --space-sm:16px;
--space-md:24px; --space-lg:32px`. Radii: `--radius-sm:8px`
(clarification stays 8), `--radius-md:12px` (inputs, buttons,
transcript), `--radius-card:16px` (cards/chips/bubbles — deck card
radius), `--radius-panel:16px`, `--radius-bubble:16px` (existing
bubble tail radii 4px kept). Shadows (deck station shadow, scaled):
`--shadow-auth: 0 24px 64px rgba(0,0,0,0.45), inset 0 1px 0
rgba(255,255,255,0.06)`; `--shadow-panel: 0 12px 32px
rgba(0,0,0,0.35)`.

**Type rules:** `body{font-family:var(--font-sans); font-size:16px;
line-height:1.5; color:var(--text-primary);
background:var(--surface-ground); margin:0}` (no global `*` reset —
bubble margins stay class-controlled). `.app-title` uses
`--font-display`, 32px/1.15, weight 600 — recorded deviation from the
deck's ≥39px serif floor: web titles are UI headings, not poster
display; the serif voice survives at UI scale, body stays sans.
Panel toggles: sans 17px/600, `--text-primary`. Labels: sans 600,
block. Helper/meta: 14px `--text-muted`. Task-id: `--font-mono`,
12px, muted (existing element, size bumped from 11px).

**Component restyle notes** (classes only; §D6 freezes the `.tsx`
logic): panels/auth-card = `--surface-card` + hairline + panel
radius + shadow-panel/auth + `--space-md`/`--space-lg` padding;
text inputs/selects = ground bg + `--border-strong` + radius-md +
`width:100%` inside `.field` wrappers (`.field{margin-bottom:
var(--space-sm)}`, `.field label{display:block; margin-bottom:6px;
font-weight:600}`), checkbox `accent-color:var(--accent-text)`;
`.btn-primary` = accent-brand fill + `--text-on-brand` (submit
buttons in Auth/Settings/Invites, `.send-button`); `.btn-secondary`
= card surface + hairline + primary text (Sair, Limpar…, Fechar,
suggestion chips keep chip class + secondary tokens); conversation
nav buttons styled via `.conversation-nav button` descendant rules
(zero `ChatPanel.tsx` edits); focus-visible outline 2px
`--accent-text` + 2px offset, selector list extended to
`input,select` (currently button/textarea/a only); markdown links
(`.bubble-markdown a`) = `--accent-text` + underline; commit chips
get `border-left:3px solid var(--proof)` (sole proof-graphic carrier
in chat — a settled purchase is the proof moment); status badge =
card surface + strong border + primary text; fieldset/legend get
hairline border + radius-md + 600 legend.

**Retired values (must be absent from `apps/web/src` after the
slice):** light surfaces/inks `#fff`/`#ffffff` as surfaces (the
single `--text-on-brand` token value excepted), `#f7f7f7`, `#ececec`,
`#d9d9d9`, `#222`, `#666`, `#555`, borders `#ddd`, `#ccc`, error
`#a00`, `#fdf0f0`, warning `#fdf6e0`/`#d9c27a`, clarification
`#f0f3f8`, and every `--color-*` token name from the current
`styles.css:6-25` (all usages migrated to the semantic names above).

No radial glows / grain transplant from the deck in v0 (predictable
text contrast, projector-safe, print-safe); the dark ground + hairline
+ shadow carries the identity.

## D4. Spend-cap copy: "por tarefa" (label/copy only)

Exact user-facing strings (pt-BR, exceptions class 2 — end-user copy):

- **Label** (`SettingsPanel.tsx:192`, replaces
  `Gasto por mensagem (USDC)`):
  **``Gasto por tarefa (USDC)``**
- **Helper** (replaces `Alterar este valor vale a partir da próxima
  mensagem.` at `:206`; rendered `<p id="spend-cap-help"
  class="field-help">`, input gains
  `aria-describedby="spend-cap-help"`):
  **``Teto de gasto por tarefa: cada mensagem sua inicia uma tarefa — o ciclo do agente até a resposta — e este valor limita o gasto de toda a tarefa. Alterações valem a partir da próxima mensagem.``**

Semantics locked: one task = one user message → agent loop → one
response; the cap ceilings that whole task; a changed value applies
from the next message (today's backend behavior, ACC-060 leg — copy
evolution only). Everything else about the field is byte-preserved:
`id="spend-cap"`, `htmlFor`, number parsing, dirty-only `PUT` body
with the real JSON number under `per_turn_spending_usdc`, server-echo
adoption, empty = untouched/omit, error keeps dirty state (§D6).
Zero-delta evidence: no `features/*.feature` text references the old
UI label (grep: `por mensagem`/`Gasto` absent from `features/*.feature`;
the API field name in step code is untouched). The backend default
(0.05) is a sibling slice — this slice invents no client default and
changes no value.

## D5. Favicon (inline SVG data URI)

Add exactly one line to the `<head>` of `apps/web/index.html`
(before `<title>` or immediately after it; no other head change,
`lang="pt-BR"` and `/config.js` script untouched):

```html
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%2307090d'/%3E%3Ctext x='32' y='45' font-family='Georgia,serif' font-size='38' font-style='italic' fill='%23f5d78a' text-anchor='middle'%3EA%3C/text%3E%3C/svg%3E" />
```

Typographic mark (branding §5 Phase-2 fallback: no human mark has
been provided, so no symbol is invented — dark `--surface-ground`
tile, serif italic `A` for *Agente x402* in `--proof-soft`). Inline
data URI only: no external fetch, no `.ico`/PNG binary, no new file
under `apps/web/public/`.

## D6. What stays frozen (behavior byte-preserved)

Any diff touching these behaviors is a slice defect; only the
whitelisted surface edits in §D1–§D3/§D5 may surround them.

1. **Bubble interface (PR #61) functionally**: alignment, avatars,
   timestamps, follow-bottom, autosize, thinking/error bubbles,
   suggestion chips, commit/blocked/clarification rendering —
   `ChatPanel.tsx`, `TurnOutcomeView.tsx`, `AgentMarkdown.tsx`
   byte-untouched; restyle via `styles.css` only.
2. **Safe-markdown discipline**: `react-markdown` + `remark-gfm`
   only, **no `rehype-raw`**, default `urlTransform` kept, links
   `target="_blank" rel="noopener noreferrer"`, user text plain React
   text children (never through `AgentMarkdown`).
3. **Plan 55 §D6 auth behavior**: Amplify state machine
   `signIn → newPassword → authenticated` via pure `routeSignIn`;
   memory-only ID token in React state (reload ⇒ sign-in screen);
   API 401 → clear session → sign-in with
   `Sua sessão expirou. Entre novamente.` (transcript preserved);
   `resolveToken` send-time refresh; `tokenEpoch` reset semantics.
   `App.tsx` logic functions are untouched except the single
   `setHeldToken` extension in §D2 and layout JSX.
4. **DEV shim**: the `import.meta.env.DEV && props.devTokenEnabled`
   gate in `AuthScreen.tsx` stays verbatim (tree-shaken in
   production); `devTokenEnabled` computation in `App` untouched.
5. **Invite cosmetic gate**: `AdminInvitePanel` rendered iff
   `isAdmin` from UNVERIFIED claims; backend 401/403 is the truth;
   fixed pt-BR outcome copy unchanged.
6. **Contracts byte-untouched**: `apps/web/src/apiClient.ts` and
   `apps/web/src/types.ts` (zero diff), `lib/auth.ts` /
   `lib/auth-steps.ts` (zero diff), `package.json` dependencies and
   lockfile (no new deps — this slice needs none), all payload
   shapes and the error taxonomy.
7. **Settings save semantics** (§D4): dirty-only `PUT`, echo
   adoption, no client-side price/spend/remaining computation
   anywhere (ADR 0001; `compute_final_price` remains sole oracle,
   `commit_order` carries no prices — commits render verbatim).

## D7. Test & acceptance checklist (binary)

All items must pass; any FAIL loops back (ADR 0005 §2). Commands run
from `apps/web/` unless stated.

**New vitest tests** (existing harness, jsdom pattern of
`ChatPanel.test.tsx`; no new deps):

- [ ] `components/CollapsiblePanel.test.tsx`: default render is
      collapsed (`aria-expanded="false"`, body `hidden`, toggle
      accessible name = title); click → expanded (`true`, body
      visible); second click → collapsed again; **mounted-state
      probe**: a stateful child input keeps its typed value across
      collapse→expand (proves §D2 rule 2).
- [ ] `components/AccountPanel.test.tsx`: email rendered when
      provided; `Sessão ativa` fallback when `null`;
      `Administrador` badge iff `isAdmin`; clicking `Sair` calls
      `onSignOut` exactly once. Plus `lib/id-token.test.ts` gains
      `emailFromClaims` cases: string email → value; missing /
      non-string / `null` claims → `null`.
- [ ] `components/SettingsPanel.test.tsx` (new file): label
      `Gasto por tarefa (USDC)` resolves via `getByLabelText`;
      rendered text contains the exact §D4 helper and does **not**
      contain `por mensagem`; regression: with mocked
      `saveSettings` (`../apiClient`) resolving a full echo, typing
      `0.25` and submitting calls it with dirty-only patch
      `{per_turn_spending_usdc: 0.25}` and adopts the echo.
- [ ] Favicon test (`src/favicon.test.ts`, node env): reads
      `apps/web/index.html`; asserts `rel="icon"`,
      `data:image/svg+xml`, `%2307090d`, and no `href="http` icon.
- [ ] Bubbles preserved: existing `ChatPanel.test.tsx` (17 tests)
      passes **unmodified**; existing lib suites
      (`auth-steps`, `auth`, `app-config`, `id-token`) pass.
- [ ] `npm test` exit 0 (all pre-existing + new);
      `npm run typecheck` exit 0; `npm run build` exit 0.

**Source greps (expectations binary):**

- [ ] `por mensagem` absent from `apps/web/src` (helper's
      `próxima mensagem` is allowed and required).
- [ ] Retired light values (§D3 list) absent from
      `apps/web/src`; no `--color-` token remains.
- [ ] `rehype-raw` and `dangerouslySetInnerHTML` absent from
      `apps/web/src`; `apiClient.ts`/`types.ts` diff empty
      (`git diff --stat` shows `apps/web/**` only for the slice).
- [ ] `Sair` text occurs exactly once in `apps/web/src`
      (in `AccountPanel.tsx`); DEV gate line present verbatim in
      `AuthScreen.tsx`.
- [ ] Bundle secret grep on the built output finds **NONE**:
      `grep -RInE "BEGIN (RSA|EC|OPENSSH)|AKIA[0-9A-Z]{16}|mnemonic|private[_-]?key" apps/web/dist`
      → no matches (benign React property-table tokens are not
      secret values; report the raw output in the handoff).

**Python gates at exit (hygiene first, Plan 52 §3 step 6 / §6 —
the jscpd artifact trap: with `node_modules` present the duplication
gate reads build artifacts and false-fails):**

- [ ] Remove generated trees before the gate run:
      `rm -rf apps/web/node_modules apps/web/dist` (plus
      `infra/node_modules infra/dist infra/cdk.out infra/cdk.out-lambda`
      **iff** any step created them — this slice must not).
- [ ] `./scripts/gates/check.sh` from repo root: all six gates PASS
      (test, lint, complexity, deps, duplication, mutation).
- [ ] `git status` clean of generated trees; slice diff =
      `apps/web/**` only (plan file itself excluded-by-birth).

Human visual check is **not** a gate claim: centered auth card,
dark readability, collapsed-by-default panels, and mobile stacking
are eyeballed by the human/coordinator after deploy; verdicts are
recorded verbatim, never paraphrased into a pass.

## Risks

- **R1 — Projector washout on dark.** Hairline borders and alpha
  cards lose presence on a washed projector (foundations §4.4).
  Mitigated by AAA text ratios; residual risk accepted for the demo,
  human projector check pending (not a gate).
- **R2 — Sign-out discoverability.** `Sair` now lives inside the
  default-collapsed Conta panel (§D2 trade-off). Mitigation: toggle
  is the first sidebar panel, always visible, pt-BR labelled.
- **R3 — Focus inside a collapsing panel.** Collapsing while focus
  is in a field drops focus to `body` (native `hidden` behavior).
  Accepted; no focus-trap machinery invented in this slice.
- **R4 — Token duplication drift.** `styles.css` `:root` copies
  `deck.css` values until the root tokens file lands (§Follow-ups).
  Mitigated by the source comment + §D3 table; drift is a review
  catch, Phase-5 grep gate is the durable fix.
- **R5 — Refactor churn vs frozen behavior.** Moving panel headings
  into the wrapper and swapping every token name touches many
  lines; §D6's byte-untouched list + unmodified bubble tests are
  the containment. Any temptation to "improve" logic during the
  restyle is out of scope by definition.

## Follow-ups (explicitly out of this slice)

- **Trace panel UI** — backend sibling slice defines the trace
  endpoint/contract first; a later frontend slice adds a
  collapsible `Rastreio` panel consuming it. No endpoint, shape, or
  placeholder UI is invented here.
- **Backend spend-cap default** — sibling backend slice owns the
  0.05 default; §D4 copy already speaks per-task truthfully.
- **Root `design/identity/tokens.css` governance (branding Phase 5)** —
  canonical tokens file consumed by deck + web, OKLCH parity,
  anti-drift grep gate, optional light mapping if the human asks
  (branding §4.5/§6-D2). Until then §D3's source comment governs.
- **Streaming** (Plan 54 P1-3) — separate backend+frontend slice,
  unchanged deferral; sync `POST /chat` untouched here.

## Handoff (spec boundary — filled by the specifier)

```
goal: DRAFT plan 58 — frontend redesign spec (branding tokens in apps/web,
      collapsible panels + account/sign-out relocation, "por tarefa" copy,
      inline favicon); this doc only, no code
proposed feature ids: NONE — zero Gherkin delta proposed; copy-only label
      change with zero-delta evidence in §D4 (ACC-001…078 untouched,
      features/ not edited)
draft delta locations: docs/plans/58-frontend-redesign.md (this file) — NOT
      frozen; human freeze required before any coder starts (ADR 0005 §3)
diff: docs/plans/58-frontend-redesign.md only
gates: N/A (spec-only slice; coder acceptance = §D7 binary checklist incl.
      web typecheck/build/bundle-grep + Python gates after hygiene rm)
loops: 0
open questions for the human: freeze this plan as-is? (single binary gate;
      decisions D1–D5 each carry their rationale inline — a "no" on any
      decision returns it here, not to the coder)
risks: R1–R5 above; headline: dark-primary is forced by existing AAA token
      ratios (light mapping would invent darkened steps), and sign-out
      moves (not duplicates) into the collapsed-by-default Conta panel
pending: human freeze → coder slice on apps/web/** only → reviewer on
      gate output (author ≠ reviewer) → coordinator publishes build
```

## Outcome (2026-12-13, appended by gauntlet_main)

Implemented under the human direction of 2026-12-13 (scope freeze; zero
Gherkin delta, `features/` untouched) on branch
`slice/frontend-redesign`, delivered as a PR to `main` (no merge, no
deploy by the slice session; coordinator publishes). `apps/web/**` only
(+ this plan): dark-primary semantic tokens sourced from `deck.css`
(§D3), centered auth card, collapsible Conta/Configurações/Convidar
panels (chat always open, children mounted-but-hidden, sign-out moved
into Conta, email from unverified claims via `emailFromClaims`),
`Gasto por tarefa (USDC)` label + helper (§D4, semantics unchanged),
inline SVG favicon (§D5). Frozen: ChatPanel/TurnOutcomeView/
AgentMarkdown/apiClient/types/lib/auth/lib/auth-steps/package.json/
lockfile byte-untouched; no `rehype-raw`; DEV shim gate verbatim.
Gauntlet: specifier → coder (loop 1: step-cap resume) → cleaner PASS
(1-line AccountPanel dedup, jscpd tsx/css 0 clones) → architect PASS
(deps 4 contracts KEPT) → hardender PASS (+3 killing tests) → QA PASS
(diff+evidence, independent rerun). Web gates: `npm test` 60 passed
(9 files; ChatPanel.test.tsx 17 unmodified), typecheck 0, build green,
bundle secret grep: no matches. Python gates at exit (after
`rm -rf apps/web/node_modules apps/web/dist` hygiene, Plan 52 §3):
`scripts/gates/check.sh` all six PASS (`survived=0 unchecked=0`).
Human visual check post-merge by coordinator (screenshot) is not a
gate claim. Trace panel UI remains a follow-up (backend sibling
defines the endpoint first).
