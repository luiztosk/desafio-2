# 71 — Frontend widget/layout: user widget + collapsible side panel, Nova conversa dedupe, chat readability

> **Status: FROZEN by human direction relayed 2026-12-13/14 (spec-lite,
> this document). Human direction verbatim substance:** the frontend is
> better but clunky. (1) The "Nova conversa" button looks identical to the
> previous-conversation buttons, and e2e found two "Nova conversa"
> buttons in the DOM. (2) The chat is TINY and almost
> indistinguishable/unreadable (layout proportions/typography). (3) The
> right-side panels should be a COLLAPSIBLE SIDE PANEL that unfolds when
> clicking a USER WIDGET (Desafio-1/Gabriel pattern: user name/email +
> account/interface buttons) — a side panel instead of floating/stacked
> panels.
>
> **Diff boundary: `apps/web/**` + this plan only.** No backend, infra,
> `features/*.feature`, root config, or dependency changes. No new
> dependencies. Delivery: commit + push + PR on QA pass, to `main` via PR
> only; never push/merge `main`; coordinator merges and publishes (no
> deploy from this slice). Sequence: coder → cleaner → QA
> (diff + raw gate evidence only, author ≠ reviewer, ADR 0005).

Evidence read: `AGENTS.md`; `docs/adr/0005-locked-agent-directives.md`;
`docs/plans/15-role-protocol.md`; `docs/plans/58-frontend-redesign.md`
(design system, dark-primary tokens, collapsible-panel contract);
`docs/plans/54-frontend-reevaluation.md` (Gabriel/Desafio-1 patterns,
bubble interface); current `apps/web/src/App.tsx`, `styles.css`,
`components/{ChatPanel,CollapsiblePanel,AccountPanel,SettingsPanel,
TracePanel}.tsx` and their tests.

Current-state defects this slice fixes (verified in-tree):

- `App.tsx` authenticated shell constrains the app to `max-width:1280px`
  (`styles.css` `.app-shell`) and always renders the sidebar column
  (`.app-sidebar` flex `1 1 340px`, max 400px), so the chat panel is a
  narrow column even when the user never opens settings/invites/traces.
- "Nova conversa" exists as (a) the nav action button in `ChatPanel.tsx`,
  (b) the default label of every new conversation (`createConversation`
  label, rendered as a list-item `<button>` with identical styling via
  `.conversation-nav button`), and (c) the error-banner button in
  `App.tsx` — duplicate accessible names and indistinguishable
  affordances.
- Small type: bubbles inherit 16px body text with `--space-sm 12px`
  padding, transcript capped at `min(60vh, 560px)`.

## D1. User widget (header)

New component `apps/web/src/components/UserWidget.tsx`:

```tsx
interface UserWidgetProps {
  email: string | null;   // unverified claims, cosmetic only (Plan 58 §D2 trust class)
  isAdmin: boolean;       // existing App flag, same source as the invites gate
  open: boolean;          // side-panel open state, owned by App
  onToggle: () => void;   // flips App state
}
```

DOM contract:

```html
<button type="button" class="user-widget" id="user-widget-toggle"
        aria-expanded="{open}" aria-controls="side-panel">
  <span class="user-widget-avatar" aria-hidden="true">{initials}</span>
  <span class="user-widget-identity">
    <span class="user-widget-email">{email ?? "Sessão ativa"}</span>
    {isAdmin ? <span class="status-badge">Administrador</span> : null}
  </span>
  <span class="user-widget-chevron" aria-hidden="true">⌄</span>
</button>
```

- Initials: pure helper in the same file, exported for tests —
  first letter of the email local part, uppercased (e.g.
  `user@example.com` → `U`); `null`/blank email → `?`. Never throws.
- Email source is the existing `accountEmail` state (UNVERIFIED claims,
  cosmetic display only): never sent, logged, or used for any gate.
  The dev-shim path (no JWT) yields `null` → `Sessão ativa` fallback,
  identical to today's AccountPanel fallback.
- The widget is the ONLY toggle for the side panel. It lives in
  `header.app-header`, right-aligned (`justify-content:space-between`
  already on the header; title left, widget right).

## D2. Collapsible side panel (replaces the stacked sidebar column)

App owns `const [sidePanelOpen, setSidePanelOpen] = useState(false)`
(default **closed** every page load — chat gets the full width).

```html
<aside class="side-panel" id="side-panel" aria-label="Painel do usuário" hidden={!open}>
  <div class="side-panel-header">
    <h2 class="side-panel-title">Painel</h2>
    <button type="button" class="btn-secondary side-panel-close"
            aria-label="Fechar painel" onClick={onClose}>Fechar</button>
  </div>
  <AccountPanel email={accountEmail} isAdmin={isAdmin} onSignOut={handleSignOut} />
  <CollapsiblePanel panelId="panel-settings" title="Configurações">…SettingsPanel…</CollapsiblePanel>
  {isAdmin ? <CollapsiblePanel panelId="panel-invites" title="Convidar usuário">…AdminInvitePanel…</CollapsiblePanel> : null}
  {isAdmin ? <CollapsiblePanel panelId="panel-traces" title="Traces (admin)">…TracePanel…</CollapsiblePanel> : null}
</aside>
```

Rules:

1. **Conta details move into the panel top**: `AccountPanel` renders
   directly (no `CollapsiblePanel` wrapper, no separate "Conta" stacked
   panel) as the identity/sign-out block at the top of the side panel.
   Sign-out **moves, never duplicates**: the sole `Sair` button in the
   authenticated DOM remains the `AccountPanel` one
   (`grep -c "Sair"` over `apps/web/src` still resolves to
   `AccountPanel.tsx` only), wired to the unchanged `handleSignOut`.
2. Settings / invites / traces keep their exact `CollapsiblePanel`
   wrappers, titles, `panelId`s, and DOM contract (Plan 58 §D2) — the
   sections may still collapse internally. Children stay **mounted
   while the side panel is closed** (`hidden` on the `<aside>`, never
   conditional unmount): SettingsPanel load-on-login and dirty state
   must behave exactly as today (Plan 58 §D2 rule 2, Plan 62 §6.5).
3. Desktop layout: `.app-main` is flex; `.chat-panel` flex-grows
   (`flex: 1 1 auto; min-width: 0`); the side panel when open is a
   fixed column `flex: 0 0 360px` (max-width 400px). When closed
   (`hidden`), it occupies no space and the chat takes the full width.
4. Mobile (`@media (max-width: 900px)`): the open side panel overlays
   (`position: fixed; top:0; right:0; height:100dvh; width:min(100vw,
   380px); z-index` above content; `overflow-y:auto`), full-width on
   narrow screens; the chat remains full-width underneath. No
   horizontal scroll at 360px (existing `min-width:0` rules preserved).
5. Inner panels inside the side panel render flat (CSS scoped under
   `.side-panel .panel`: transparent background, no card shadow,
   hairline separator) so the aside reads as ONE panel hosting
   sections, while the `CollapsiblePanel` DOM contract is unchanged.

## D3. "Nova conversa" dedupe + distinct affordances

Audit finding: three sources produced the same accessible name /
appearance — the nav action button, the default conversation label
rendered as a list button, and the error-banner button.

Frozen fix:

1. **Single canonical action**: the conversation-nav button is the only
   button whose accessible name is exactly `Nova conversa`, styled
   primary (`.btn-primary.conversation-new-button`, full width of the
   nav column). It keeps calling `onNewConversation` unchanged.
2. **Conversation-history items are visually + accessibly distinct**:
   list buttons get class `conversation-item` (secondary/ghost surface,
   left-aligned truncation) and `aria-label={"Abrir conversa: " +
   label + (status === "closed" ? " (encerrada)" : "")}` so their
   accessible name is never exactly `Nova conversa` even when a
   conversation's first message truncates to that text. The active item
   keeps `aria-current="true"` and gets a distinct active style
   (`.conversation-item[aria-current="true"]`: strong border/background).
   The global `.conversation-nav button` descendant rule is replaced by
   the two explicit classes (no button in the nav relies on it).
3. **Default empty label changes** so the visible list text no longer
   duplicates the action: `createConversation()` label becomes
   `Sem mensagens ainda` (first-message truncation in `App.tsx` still
   replaces it, unchanged semantics). Cosmetic copy only; conversation
   state shape unchanged.
4. **Error banner**: its new-conversation button keeps the same handler
   (`handleNewConversation`, `offerNewConversation` semantics
   unchanged) but its text becomes `Começar outra conversa` — a distinct
   accessible name, so the authenticated DOM never contains two
   `Nova conversa` buttons even with the banner visible.

## D4. Chat readability (layout + typography, CSS/class changes only)

Targets (minimums; coder may exceed slightly, must not undershoot):

- `.app-shell` max-width raised from 1280px to **≥1440px**
  (frozen value: `1440px`).
- `.chat-panel` flex grows (see §D2 rule 3); the conversation nav stays
  a slim column (`width: 208px; flex:none` desktop, full-width stacked
  ≤900px as today).
- `.transcript`: `max-height: min(72vh, 720px)` (was `min(60vh, 560px)`),
  padding `var(--space-md)`.
- Bubble text: `.bubble-text` and `.bubble-markdown` at **17px /
  line-height 1.65**; bubble padding `var(--space-sm) var(--space-md)`;
  `.bubble` max-width **85%** (was 78%); avatar 36px. Welcome bubble
  gets the same 17px/1.65 treatment. Composer textarea inherits the
  larger size via `font: inherit` once body/bubble scale is set
  (textarea itself keeps 16px+; do not shrink).
- No other visual identity changes: dark-primary tokens (Plan 58 §D3)
  are untouched; no new hues, no framework, no new dependencies.

## D5. Behavior preservation (any diff here is a slice defect)

- Bubbles/markdown safety: user text plain React text; assistant text
  via safe markdown only, no `rehype-raw`, default `urlTransform`,
  links `rel="noopener noreferrer"` (Plan 58 §D6.1–2). `ChatPanel.tsx`
  bubble internals, `TurnOutcomeView.tsx`, `AgentMarkdown.tsx` logic
  unchanged except the §D3 nav-button classes/labels in `ChatPanel`.
- Amplify auth state machine (`routeSignIn`, memory-only token,
  401→sign-in with transcript preserved, `resolveToken` send-time
  refresh, `tokenEpoch` semantics): unchanged (Plan 58 §D6.3).
  `setHeldToken`/`emailFromClaims` untouched.
- Settings: dirty-only PUT echo + load-on-login, `Gasto por tarefa`
  copy, controls disabled until loaded: unchanged (Plan 58 §D6.7).
- Invites + traces fetch logic: unchanged (restyle containers only);
  cosmetic admin gates from UNVERIFIED claims, backend is truth.
- DEV shim gate verbatim in `AuthScreen.tsx`; `apiClient.ts`/`types.ts`
  byte-untouched; no `localStorage`/`sessionStorage`/cookies anywhere;
  email never sent/logged/gating.

## D6. Test & acceptance checklist (binary; commands from `apps/web/`)

New/updated vitest tests (existing harness, no new deps):

- [ ] `components/UserWidget.test.tsx` (new): renders the email when
      provided; `Sessão ativa` fallback + `?` avatar when `null`;
      `Administrador` badge iff `isAdmin`; initials helper cases
      (`user@example.com` → `U`, blank/null → `?`); `aria-expanded`
      mirrors `open`, `aria-controls="side-panel"`; click calls
      `onToggle` exactly once.
- [ ] Side-panel placement: an App-level or widget-level test asserting
      the `Sair` button renders inside `#side-panel` (i.e. the
      authenticated DOM's single `Sair` is in the side panel, and no
      `Conta` collapsible panel exists outside it). Implementation may
      place this in `UserWidget.test.tsx` rendering the panel header
      composition, or an `App`-level test — but it must fail if `Sair`
      moves back into a stacked sidebar panel or is duplicated.
      (If App-level rendering proves impractical with the Amplify
      mocks, a structural test in `App.test.tsx` style already in the
      repo is acceptable; the assertion must be DOM-based, not a
      source-text grep.)
- [ ] `ChatPanel.test.tsx` **gains** (existing 17 tests pass
      unmodified otherwise): exactly one button with accessible name
      `Nova conversa`; conversation list items have distinct accessible
      names (`Abrir conversa: …`) and class `conversation-item`; the
      canonical button carries the primary class; `createConversation()`
      default label is `Sem mensagens ainda`; chat text (a turn's user
      and assistant text) is present in the transcript.
- [ ] Existing suites green unmodified: `AccountPanel.test.tsx`
      (component unchanged in contract), `CollapsiblePanel.test.tsx`,
      `SettingsPanel.test.tsx`, `TracePanel.test.tsx`, lib suites,
      `favicon.test.ts`, `production-csp.test.ts`, `App.test.tsx`,
      `apiClient.test.ts`.
- [ ] `npm test` exit 0; `npm run typecheck` exit 0; `npm run build`
      exit 0 (build runs `tsc` too).
- [ ] Source greps: exactly one `Sair` button source in
      `AccountPanel.tsx`; no `rehype-raw`/`dangerouslySetInnerHTML`;
      no `localStorage`/`sessionStorage` in `apps/web/src`;
      `apiClient.ts`/`types.ts` diff empty; slice diff =
      `apps/web/**` + this plan only.
- [ ] Bundle secret grep on built output finds NONE:
      `grep -RInE "BEGIN (RSA|EC|OPENSSH)|AKIA[0-9A-Z]{16}|mnemonic|private[_-]?key" apps/web/dist`
      → no matches (report raw output in handoff).
- [ ] Python hygiene + gates at exit: remove `apps/web/node_modules`
      and `apps/web/dist` (and any infra build trees only if created),
      then `./scripts/gates/check.sh` from repo root: all six gates
      PASS. `git status` clean of generated trees.

Human visual check is NOT a gate claim: the coordinator screenshots
before/after layout post-merge; verdicts recorded verbatim.

## Risks

- **R1 — Duplicate identity text.** Email/badge now render in the widget
  and again in the panel's AccountPanel block. Accepted (Desafio-1
  pattern; widget is collapsed-state identity, panel block is the
  management surface). Tests must use `getAllByText` where both render.
- **R2 — Side panel `hidden` + focus.** Toggling closed while focus is
  inside a settings field drops focus to `body` (native `hidden`
  behavior, same accepted trade-off as Plan 58 R3). No focus trap
  invented here.
- **R3 — Mobile overlay covers chat.** Intended slide-over behavior;
  the widget toggle stays visible in the header to close/reopen.
- **R4 — Label change ripple.** `Sem mensagens ainda` is cosmetic; any
  external e2e selecting the first conversation by the old label text
  must select by the `Abrir conversa:` accessible name instead
  (coordinator owns e2e updates; noted in handoff).

## Handoff (spec boundary — filled by the specifier)

```
goal: Plan 71 — user widget + collapsible side panel, Nova conversa
      dedupe, chat readability (apps/web/** only)
acceptance: §D6 binary checklist; zero Gherkin delta (features/
      untouched, ACC ids unchanged); human direction 2026-12-13/14 is
      the frozen acceptance for this slice
diff: docs/plans/71-frontend-widget-layout.md only (spec); coder diff
      must be apps/web/** + this plan
gates: N/A at spec time; coder exit = §D6 (vitest + typecheck + build
      + bundle grep + Python check.sh after hygiene)
loops: 0
pending: coder → cleaner → QA (diff + raw evidence only) → commit/push/
      PR on QA pass (never main/merge, no deploy)
risks: R1–R4 above
```

## Outcome (2026-12-14, appended by gauntlet_main)

Implemented under the human direction relayed 2026-12-13/14 on branch
`slice/frontend-widget-layout`, delivered as a PR to `main` (no merge, no
deploy by the slice session; coordinator merges and publishes).
`apps/web/**` + this plan only: `UserWidget` in the header (avatar
initials, email/`Sessão ativa`, `Administrador` badge iff admin,
`aria-expanded`/`aria-controls="side-panel"`), one collapsible side
panel (default closed; `AccountPanel` direct inside panel top with the
sole `Sair`; settings/invites/traces sections unchanged, children
mounted while hidden; mobile fixed slide-over), "Nova conversa" dedupe
(single canonical `btn-primary` action; history items are
`conversation-item` ghost buttons named `Abrir conversa: …`; default
empty label `Sem mensagens ainda`; error banner `Começar outra
conversa`), and chat readability (shell 1440px, chat flex-grows, hidden
panel yields full width, transcript `min(72vh, 720px)`, bubbles
85%/17px/1.65, avatar 36px). Frozen surfaces byte-untouched:
`apiClient.ts`/`types.ts`/`package.json`/lockfile, auth machine, safe
markdown, DEV shim, settings/invite/trace logic. Gauntlet: specifier
(this plan) → coder (step-cap resume; RED-first new tests) → cleaner
PASS (CSS duplicate removal in the mobile `.side-panel` block + test
line rewraps; duplication gate PASS, tsx/css clones pre-existing only)
→ QA PASS (diff + independent rerun; `App.test.tsx` query adaptations
for the removed `Conta` toggle / default-hidden panel verified
non-weakening). Web gates: `npm test` 116 passed (14 files),
typecheck 0, build green, bundle secret grep: no matches. Python
gates at exit (after `rm -rf apps/web/node_modules apps/web/dist`
hygiene): `scripts/gates/check.sh` all six PASS
(`survived=0 unchecked=0`). Loops: coder step-cap resume ×1 (cause:
step cap, not a gate failure); gate/QA loops 0. Human visual
before/after screenshot check post-merge by coordinator is not a gate
claim. Coordinator note (R4): external e2e selecting conversations by
the old `Nova conversa` list label must switch to the
`Abrir conversa:` accessible name.

Renumbering note (2026-12-14, coordinator merge-gate): this spec was
written and delivered as Plan 70, then renumbered to Plan 71 because
the Plan 70 number was taken by the visual-identity brief
(`docs/plans/70-visual-identity-brief.md`, merged in PR #95). All
self-references now read Plan 71; references to other plans
(58/54/55/64…) are unchanged.
