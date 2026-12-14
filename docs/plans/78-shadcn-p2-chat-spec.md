# 78 — shadcn Plan 72 P2 chat spec: working spec for human freeze

> **Status: SPEC-ONLY. No code in this document. Every acceptance id
> in §8 is PROPOSED pending human freeze — no coder writes
> `features/**` from this document alone, and no P2 coder slice
> starts before the §11 human decisions are answered.**
> Role: `gauntlet_specifier`, branch `docs/shadcn-p2-spec`, base
> `main` 2108fb9 (PR #116 merged: P1.5 React 19.3.1 live; Plan 63
> §20/§21 S4 polling frozen and shipped; Plan 67 S5b worker emitter
> merged). This spec executes step 1 of the gauntlet sequence
> (specifier → human approval gate → coder) for Plan 72 phase P2.
> Authority: `AGENTS.md`; ADR 0005 (pinned deterministic gates are
> the only truth; frozen human acceptance before coding; author ≠
> reviewer; max 2 loop-backs per cause); Plan 72
> (`docs/plans/72-shadcn-chat-research.md` — §6 P2 row, decision
> record 2 §2.1 Q-D1/Q-D6, P0+P1 outcome incl. Sheet/DropdownMenu
> deferral reasons and architect addendum M-1/M-2/R1); Plan 63
> (`docs/plans/63-async-chat-turns.md` §20 S4 freeze, §21 S4
> outcome); Plan 70 (`docs/plans/70-visual-identity-brief.md` §5
> record 1 + §6 landing outcome; `design/identity/tokens.css`);
> Plan 67 (`docs/plans/67-ws-streaming-research.md` §12 Q12
> pointer+poll, §14 S5b freeze — S5c frontend WS marshaled AFTER
> P2 by fork agreement); Plan 19 (one human approval gate at a
> time across Agent Manager sessions).

**Verdict one-liner: P2 rebuilds the chat chrome over vendored
`message` + `bubble` (slice P2-1) and `input-group`/`input`/
`textarea` (slice P2-2) with authored-token surfaces preserved by
construction; MessageScroller is REJECTED for P2 (poll transport is
discrete — the scroller's streaming value does not apply, and its
defaults diverge from the pinned reader-place semantics); Sheet
wiring and DropdownMenu-for-UserWidget are REJECTED with the
recorded blockers confirmed still binding. Zero new npm
dependencies. The S5c WebSocket seam is reserved as a named,
presentational-only thinking-bubble slot so the later WS slice
touches no poll code.**

| # | Surface | Proposal (§) | New npm dep |
|---|---|---|---|
| a | MessageScroller vs hand-rolled follow-bottom | **Reject adoption in P2**; keep hand-rolled container; codify its contract as ACC-113; revisit triggers named (§2) | none (adoption would add `@shadcn/react` 0.3.1) |
| b | Chat bubbles / thinking / composer rebuild | **Adopt**: `message` + `bubble` shells (P2-1), `input-group` graph (P2-2); `AgentMarkdown`, chips, autosize, focus, poll lifecycle byte-preserved (§3) | none |
| c | Sheet for settings/history surface | **Reject wiring**; side panel stays mounted-hidden `aside`; vendored Sheet + probe test remain evidence (§4) | none |
| d | DropdownMenu for UserWidget | **Reject wiring**; disclosure pattern (`aria-expanded`/`aria-controls="side-panel"`) is the correct ARIA for an inline panel toggle; vendored menu + probe remain evidence (§5) | none |
| e | New primitives to vendor | `message`, `bubble`, `input-group`, `input`, `textarea` — exact registry snapshots in §6; evaluated-and-rejected list also in §6 | none |

## 1. Verified current state (anchors re-checked 2026-12-14, base 2108fb9)

| Fact | Evidence |
|---|---|
| React `19.3.1` + `@types/react` `19.3.4` exact-pinned (P1.5 merged); `@shadcn/react` peer `react >=19` + `@types/react >=19` is now satisfiable | `apps/web/package.json`; npm metadata fetched 2026-12-14 (§12) |
| Vendored `ui/**` today: `button`, `collapsible`, `sheet`, `dropdown-menu` — hand-vendored from registry JSON, bodies byte-identical to upstream modulo the `cn` import (architect R1 refetch-diff) | `apps/web/src/components/ui/*.tsx` headers; Plan 72 P0+P1 outcome R1 |
| `CollapsiblePanel` WIRED on `ui/collapsible`: `forceMount` + wrapper-owned `hidden` + explicit `aria-controls` — children stay mounted while collapsed; suite byte-unchanged | `CollapsiblePanel.tsx:51-58`; Plan 72 outcome |
| `Sheet` / `DropdownMenu` vendored + mount-probed, **wiring deferred** with recorded reasons (Dialog unmount/portal vs mounted-hidden law; menu `aria-controls` vs pinned contract) | `ui-primitives.test.tsx:2-10` header; Plan 72 outcome "Wiring decisions per surface" |
| Side panel: `aside#side-panel[hidden]` in `App.tsx:676-721`, children (Account incl. sole `Sair`, Settings, Invites, Traces) mounted exactly once; toggle is `UserWidget` button `aria-expanded` + `aria-controls="side-panel"`, `onToggle` exactly once per click | `App.tsx:676-721`, `UserWidget.tsx:36-54`, `App.test.tsx:364-399`, `UserWidget.test.tsx:54-84` |
| Chat transcript: hand-rolled scroll container — `div.transcript[aria-live=polite]`, `pinnedToBottomRef` with 48px slack (`FOLLOW_BOTTOM_SLACK_PX`), reset-to-pinned on conversation switch, `scrollTop = scrollHeight` effect on `[turns, sending, id]` | `ChatPanel.tsx:137,249-301,372-377` |
| Composer: native `textarea#chat-message` + imperative autosize capped at 160px, Enter-send / Shift+Enter-newline, focus effects on conversation switch and send-complete, plain submit button | `ChatPanel.tsx:265-331,426-447`; `styles.css:648-677` |
| Bubble surfaces are authored-token CSS: `.bubble` padding `var(--space-sm) var(--space-md)`, radius `var(--radius-bubble)`, user `--bubble-user-surface`, assistant `--bubble-assistant-surface`, error `--danger-surface`/`--danger`, avatars `--avatar-surface` | `styles.css:440-558` (read 2026-12-14) |
| Poll contract frozen (S4): discriminator is `task_status` only; thinking bubble spans POST+poll driven by `sending`; retry = NEW `POST /chat/tasks`; `ChatPanel` never sees `task_status` (receives `LocalTurn.response/failed/failureMessage`) | Plan 63 §20 pins 5/8, §21; `types.ts` `ChatTaskPollBody` union; `App.tsx:435-498` |
| Token bridge: `index.css` aliases only, `--color-muted` points directly at `var(--surface-card)` (M-1), radius self-maps removed (M-2), `shadcn/tailwind.css` NOT imported (pinned by test) | `index.css:1-96`; `shadcn-bridge.test.ts` |
| Duplication gate today: **PASS 0.66%** (193 duplicated / 29,210 lines, 140 files), tsx row 0.45% — specifier re-run 2026-12-14 (`scripts/gates/duplication.sh`, exit 0; verbatim in §10) | this session |
| Frozen ACC registry: `features/001…010` run ACC-001…090; ACC-091…096 (Plan 63), ACC-097 (Plan 62), ACC-098…102 (Plan 68), ACC-103…107 (Plan 69) are reserved/proposed elsewhere — next free block starts **ACC-108** | `features/*.feature` grep; Plan 69 §9 numbering note |
| Coder step cap is 25 steps (`gauntlet_coder` frontmatter) — every prior slice needed a cap loop-back at single-slice scope | `.kilo/agent/gauntlet_coder.md` |

## 2. (a) MessageScroller evaluation — REJECT for P2, with evidence

### 2.1 What the registry component is (fetched 2026-12-14)

`message-scroller` registry item (`new-york-v4`): styled wrapper
(~110 lines) over the headless `@shadcn/react/message-scroller`
parts (`Provider`/`Root`/`Viewport`/`Content`/`Item`/`Button` +
three hooks). npm `@shadcn/react` **0.3.1** (MIT, ESM, 56 KB
unpacked, exports `./message-scroller` + `./questionnaire`): peer
`react >=19`, `@types/react >=19` — **satisfied** by the P1.5 pins
(React 19.3.1 / types 19.3.4). Registry deps: `cn`,
`@shadcn/react`; `registryDependencies: [button]` (already vendored).

Provider defaults (API reference fetched 2026-12-14):
`autoScroll=false` (follow-live-edge must be opted into),
`defaultScrollPosition="end"`, `scrollEdgeThreshold=8` (px from an
edge that still counts as at-edge), `scrollPreviousItemPeek=64`.
Viewport defaults: `role="region"`, `aria-label="Messages"`
(English, overridable prop), `tabIndex=0`. Content defaults:
`role="log"`, `aria-relevant="additions"`. Styled viewport classes
include `scroll-fade-b` (a `shadcn/tailwind.css` utility — that
file is deliberately NOT imported here, bridge test pin) and
`data-pending-scroll:invisible` (viewport hidden until the opening
position is applied). Items ship `content-visibility:auto`.

### 2.2 Behavior delta vs the current hand-rolled container

| Behavior | Current (pinned by code + ACC-113 proposal) | MessageScroller equivalent | Verdict |
|---|---|---|---|
| Open a conversation | Always at latest turn (bottom): pinned ref reset on switch, `scrollTop=scrollHeight` (`ChatPanel.tsx:278-291`) | `defaultScrollPosition="end"` (default) — **identical**; upstream-recommended `"last-anchor"` would open at the last user turn — a UX change | Parity available at default; `"last-anchor"` is a separate product decision, not P2 chrome |
| Follow while sending/reading | Follows only while within 48px of bottom (`pinnedToBottomRef`); scrolling up releases; **sending a new message while scrolled up does not yank** (effect early-returns) | `autoScroll=true` follows only at live edge (threshold 8px); **new anchored turn repositions the viewport** to the anchor (+64px peek) even mid-read | **Divergent**: current send-while-reading preserves place; scroller anchor semantics move the reader. Adopting-with-anchors changes pinned reader-place; adopting-without-anchors disables the flagship behavior |
| Reply arrival | One discrete swap (poll terminal body) → pinned ? scroll to bottom : stay | `autoScroll` follow-growth — designed for token-by-token streaming; our transports are discrete (poll body) or status-only (S5c progress frames, Plan 67 §14) | **No streaming leg exists to follow.** Plan 72 §3.2 already priced this: "most scroller value doesn't apply until/unless a real stream exists" |
| Prepend / load earlier | None (whole history hydrates at once, `projectHistory`) | `preserveScrollOnPrepend` (default true) | Feature with no consumer |
| Jump-to-latest affordance | None (scroll manually; follow-bottom resumes within 48px) | `MessageScrollerButton` (smooth-scrolls to end, re-engages follow) | New UI surface + pt-BR copy + ACC — specifiable, but it is a behavior addition, not polish on existing chrome |
| Live region | `aria-live="polite"` on `.transcript` (test-pinned, `ChatPanel.test.tsx:343-347`) + thinking `role="status"` | Content `role="log"` (implicit polite, additions only); thinking row becomes a log addition | Announcement semantics change; pinned attribute test must be rewritten with justification |
| Edge slack | 48px (`FOLLOW_BOTTOM_SLACK_PX`) | `scrollEdgeThreshold=8` default (configurable) | Configurable to 48 — parity possible |
| Keyboard scroll | Native (transcript is a plain scrolling div) | Viewport `tabIndex=0` focusable region — arguably better | Minor gain, available only with adoption |

### 2.3 Cost side

- **New npm dependency** `@shadcn/react@0.3.1` exact pin (small,
  MIT, deep-import `./message-scroller` tree-shakes the rest) +
  vendored `message-scroller.tsx` in `ui/**` (duplication-excluded).
- **Adaptation beyond the P1 fidelity standard**: `scroll-fade-b`
  is inert without `shadcn/tailwind.css` (rejected import, §1) —
  vendoring verbatim ships a dead class, stripping it breaks the
  R1 "identical modulo cn import" standard P1 set. Either way the
  provenance record gains a deviation.
- **Test impact**: jsdom has no layout engine and no
  `IntersectionObserver`/`ResizeObserver` by default; the
  primitive's visibility/pending-scroll machinery
  (`data-pending-scroll` hiding, edge tracking) cannot settle
  under jsdom without observer mocks. Every `ChatPanel` render
  test then depends on mock fidelity, and scroll geometry — the
  whole point of the component — remains untestable in jsdom
  either way (today's geometry is likewise untested there;
  ACC-113 is a browser-probe scenario, §8). Net: adoption trades
  simple untested math for mock-mediated untested machinery.
- **Viewport-hidden risk**: `data-pending-scroll:invisible` on
  first non-empty render — with client-hydrated transcripts
  (Plan 69 stubs → detail fetch), the "first non-empty render"
  repositions mid-session in ways the current reset-on-switch
  does not. Specifying this correctly is a behavior slice of its
  own.

### 2.4 Verdict and revisit triggers

**REJECT MessageScroller adoption in P2.** The eligibility blocker
(P1.5) is gone, but eligibility is not a mandate: with a discrete
poll transport there is no stream to follow, no prepend to
preserve, and no jump-to-latest surface specified; the parity
configuration (no anchors, `autoScroll`, threshold 48, stripped
fade class, observer mocks) keeps the dep cost and drops the
flagship semantics — the worst cell of the matrix. The hand-rolled
container's contract is instead **frozen as ACC-113** (§8) so any
future adoption must meet a parity bar, and the P2-1 rebuild keeps
the transcript container a single authored wrapper (`ChatPanel`
owns `transcriptRef` + follow logic) so a later scroller slice is
a drop-in replacement of one boundary, not a rewrite.

Revisit triggers (any one re-opens evaluation in its own spec):
(1) a token-streaming transport for assistant text lands (not S5c
status frames — streamed *answer text*); (2) history pagination /
load-earlier is specified; (3) a jump-to-latest affordance is
specified as product behavior; (4) transcript scale makes
`content-visibility` perf measurable in this app.

If the human overrules and adopts anyway, the freeze must pin:
`defaultScrollPosition="end"`, `autoScroll`, no `scrollAnchor`
rows (parity mode), `scrollEdgeThreshold=48`, pt-BR viewport
`aria-label` + button children, `scroll-fade-b` stripped with
provenance deviation recorded, observer mocks in the test setup,
and ACC-113 rewritten to scroller semantics — all as a separate
slice after P2-1/P2-2, never bundled into the chrome rebuild.

## 3. (b) Chat surface rebuild over vendored primitives (executable detail)

### 3.1 DOM mapping (current → P2, per element)

Styling authority follows the established P1 mechanic
(`index.css` header law): Tailwind v4 utilities emit into cascade
layers; authored `styles.css` is unlayered and wins where specific.
P2 therefore keeps every authored class name below (test pins in
§3.4 query them) and uses the vendored shells for structure,
alignment, and `data-slot` semantics — visual parity by
construction, screenshot-verified (§9).

| Current (`ChatPanel.tsx`) | P2 replacement | Notes |
|---|---|---|
| `li.turn` (authored) | **unchanged** `li.turn` | List semantics (`ol.bubble-list`) preserved exactly |
| user `article.bubble-row-user[aria-label=Você]` + `span.avatar` + `div.bubble.bubble-user` + meta + `p.bubble-text` | `Message align="end"` (div, `data-slot=message`) carrying `className="bubble-row bubble-row-user"`, `aria-label="Você"`; `MessageAvatar className="avatar"` with the `V` letter; `Bubble variant="ghost" align="end" className="bubble bubble-user"`; `BubbleContent` as the inner content box; meta + `p.bubble-text` children **unchanged** | `Message` is a `div` (primitive hardcodes the tag) — the pin queries `[aria-label="Você"]`, tag-agnostic. `ghost` variant makes `BubbleContent` transparent/padding-less so the authored `.bubble` surface (padding `16px 24px`, radius, `--bubble-user-surface`, tail radius) shows through — see §3.2 |
| `AssistantBubble` (authored shell: article + avatar `A` + bubble div + meta `Agente`) | Same shell rebuilt on `Message align="start"` + `MessageAvatar className="avatar"` + `Bubble variant="ghost" className="bubble bubble-assistant"` + `BubbleContent`; `TurnOutcomeView` child **byte-unchanged** | One shared shell function (existing `AssistantBubble` precedent) parameterized by align/variant — no copy-pasted user/assistant branches (duplication discipline, §10) |
| error bubble (`bubble bubble-assistant bubble-error` + `p.error-text` + plain retry `<button>`) | Same shell with `bubble-error` class retained on `Bubble`; retry becomes `ui/button` `variant="secondary"` keeping `className="retry-button"`, `type="button"`, `disabled={sending}`, `onClick={onRetry(turn.id)}` | `Button` is already vendored/wired elsewhere (P1); copy `Tentar novamente` unchanged |
| thinking bubble (`bubble-thinking`, `role="status"`, `aria-label="Pensando…"`, sr-only text + 3 dots) | Same shell, `showAuthor={false}` parity; `BubbleContent` carries `bubble-thinking` class + `role`/`aria-label` props; dots markup **unchanged**; **new optional `thinkingStatusText` seam** (§3.5) | `sending`-driven only; see poll-state mapping §3.3 |
| welcome bubble + `ul.suggestion-chips` (empty state) | **unchanged authored markup** | No `suggestion` registry item exists (fetched 404, §12); three static chips do not justify a pattern vendor (§6) |
| conversation nav (`Nova conversa` already `ui/button`) | **unchanged** | P1 wiring stands |
| composer `form.composer` > label + native `textarea#chat-message` + plain send button | P2-2 (§3.6): `InputGroup` graph inside the same form | Separate slice |

### 3.2 Bubble variant ruling (surfaces stay token-authored)

Upstream `bubble` variants paint `BubbleContent` directly:
`default` = `bg-primary` (solid `--accent-brand` `#0052ff` — the
Plan 70 Q1 graphic-only blue would become the largest fill on
screen; **rejected for user bubbles**), `secondary`/`muted` =
card surfaces (dimmer than the current user `--bubble-user-surface`
alpha step), `tinted` = relative-`oklch(from …)` utilities
(stripped at vendoring, §6), `destructive` ≈ but not equal to the
current `--danger-surface`/`--danger` pair. **Ruling: every P2
bubble uses `variant="ghost"`** (content transparent, no padding,
no radius of its own) with the authored `.bubble*` classes owning
surface/padding/radius/border/tail — pixel parity by construction.
The vendored shell still earns its place: `Message` alignment
(`group/message` + `data-[align=end]:flex-row-reverse`), `Bubble`
`max-w`/self-end bookkeeping, `BubbleContent` focus-visible
treatment for interactive children (retry button, markdown links),
and one consistent DOM shape for S5c/future patterns. A
variant-owned-surface redesign (deleting `.bubble*` rules) is a
visual-change slice requiring its own screenshot gate — offered as
human decision Q-P2-4, **not** the P2 recommendation.

### 3.3 Poll-state → UI mapping (the S4 contract, restated for the rebuild)

`ChatPanel` consumes only `LocalTurn` (`response`, `failed`,
`failureMessage`) + global `sending` — it never sees `task_status`.
The rebuild preserves this mapping **exactly** (Plan 63 §20 pin 5):

| Backend/App state | UI (unchanged by P2) |
|---|---|
| Send: pending turn appended (or reset on retry), `sending=true` | User bubble appears immediately; thinking bubble visible; composer + chips disabled |
| POST 202 / poll `queued` / poll `running` (non-terminal, ids-only bodies) | Thinking bubble persists (same element across polls — no flicker, no per-status text in P2) |
| Poll transient error (`ApiError(0)` network / 500 store fault) | **No UI change** — still thinking; next backoff tick continues |
| Poll `completed` (`task_status:"completed"`) | Thinking replaced by outcome bubble: `TurnOutcomeView` verbatim (safe markdown, clarification callout, verbatim commit chips incl. `sem cupom` fallback, blocked rows, cancelled badge) |
| Poll `failed` / 404 / other-terminal / cap | Error bubble; copy precedence `failureMessage ?? "Não foi possível enviar…"` with the three frozen S4 pt-BR strings (§20/§21) |
| Poll 401 | Loop stops, session-expired sign-in; turn left pending (no bubble change in P2 scope) |
| Retry click | `onRetry(turn.id)` → App `performTurn` → **new POST** (new task; copy never promises resume) |

Frozen for P2: `apiClient.ts` create/poll functions, `lib/chatPolling.ts`,
the `types.ts` poll union, and `App.tsx` `performTurn` are **zero-diff**
(§7) — P2-1/P2-2 touch `ChatPanel.tsx`, `styles.css`, `ui/**`,
`index.css` only if a bridge gap is proven (none expected, §6), and
tests. `ChatPanelProps` shape is unchanged (the §3.5 seam is
optional-prop-only and unwired in P2).

### 3.4 Test pins that must survive (or change only with written justification)

Existing suites are the acceptance harness for the rebuild;
each pin below was verified in-tree 2026-12-14. A pin may change
only where the DOM legitimately changed, with the justification
recorded in the coder handoff (Plan 63 §20 pin-10 discipline) —
behavioral assertions (text, roles, labels, handlers, disabled
states) may never weaken.

- Plain-text user bubble: literal `<script>` payload renders as
  text, no `script` element (`ChatPanel.test.tsx:81-90`)
- Timestamp `<time dateTime>` iff `createdAt` present (`:92-107`)
- Safe assistant markdown: `strong`, list, link `target=_blank`
  `rel="noopener noreferrer"`, raw HTML dropped, `javascript:` href
  blocked (`:109-164`) — the Plan 54 §3.2 law, through
  `AgentMarkdown` inside the new shell
- Commit chips verbatim ×2 incl. coupon + `sem cupom` (`:166-196`);
  clarification callout + label (`:198-219`); blocked verbatim incl.
  unknown-shape keys (`:221-263`); cancelled badge (`:265-272`)
- Thinking bubble only while `sending`: `.bubble-thinking` +
  `[role="status"]` + `Pensando…` (`:274-285`)
- Suggestion chips: click → `onSend(prompt)` exactly once; disabled
  while sending (`:287-300`)
- Error bubble + retry → `onRetry("turn-1")`; `failureMessage`
  precedence over default copy (`:302-334`)
- Transcript `aria-live="polite"` (`.transcript` element **kept** —
  scroller rejected, so this pin survives byte-unchanged), bubble
  `aria-label`s `Você`/`Agente`, conversation-note copy (`:336-353`)
- `Nova conversa` exactly-one button, primary classes,
  `type="button"` (`:358-413`); conversation item labels/classes
- `projectHistory` pairing suite (`:426-512`) — untouched (no
  state-shape change in P2)

### 3.5 S5c WebSocket seam (reserved, not built)

Per fork agreement S5c (frontend WS consumption) is marshaled
**after** P2 (Plan 67 §12 Q12: terminal outcome stays
pointer+poll; §14: progress frames carry tool-status text only).
P2 leaves exactly one clean seam, presentational only:

- The thinking-bubble branch of the assistant shell accepts an
  optional `thinkingStatusText?: string` (ChatPanel-internal
  component prop; `ChatPanelProps` gains the same optional prop,
  **never passed by App in P2**). When `undefined` (all of P2),
  rendering is byte-identical to today (sr-only `Pensando…` + dots).
  When S5c passes text, the sr-only label is replaced by the
  visible status line and dots are dropped — the Plan 67 §12/S5c
  sketch ("status text replaces static dots" inside the existing
  thinking bubble) with zero structural change.
- S5c's later touch list is thereby bounded to: `App.tsx` (WS
  subscription beside the poll, same cancel-ref discipline),
  the `thinkingStatusText` wiring, and its own tests. The poll
  path (`chatPolling.ts`, `apiClient` get/poll, `performTurn`
  outcome handling) stays untouched by S5c exactly as by P2 —
  progress frames **never** render outcome content; terminal
  frames only trigger the existing poll fetch (Q12).

### 3.6 Composer (slice P2-2 detail)

Vendor the complete registry graph `input-group` →
(`button` already vendored, `input`, `textarea`) — no partial
graphs (§6). Composition inside the existing
`<form className="composer" onSubmit>`:

- `<label htmlFor="chat-message" className="composer-label">Mensagem</label>`
  — unchanged sibling (a11y pin: label association survives).
- `InputGroup` (role=group) containing:
  - `InputGroupTextarea` with `id="chat-message"`, `rows={3}`,
    `value`/`onChange`/`onKeyDown`/`disabled` **unchanged**,
    `ref` → the same `inputRef`, and className overrides
    `field-sizing-fixed composer-input` — `field-sizing-fixed`
    (twMerge-resolved over ui/Textarea's `field-sizing-content`)
    keeps the imperative autosize effect authoritative (160px cap,
    `ChatPanel.tsx:265-273` logic byte-preserved); `composer-input`
    authored class keeps min/max-height, padding, border, surface.
  - `InputGroupAddon align="block-end"` containing
    `InputGroupButton type="submit" variant="outline" size="sm"
    className="send-button"` with text `Enviar`,
    `disabled={sending || draft.trim() === ""}` unchanged.
    (`type="submit"` is explicit — the vendored default is
    `button`; Enter-to-send still flows through the textarea
    keydown handler, unchanged.)
- `.composer` layout CSS updates in `styles.css` only (form becomes
  label-row + full-width group); `InputGroup`'s group focus ring
  (`has-[[data-slot=input-group-control]:focus-visible]`) replaces
  the bare textarea focus treatment — screenshot-judged (§9).
- Known upstream quirk, accepted not patched: `InputGroupAddon`'s
  click-to-focus handler queries `querySelector("input")`, which
  does not match a textarea — clicking the addon away from the
  button is a no-op; clicking the textarea focuses natively.
  Vendored logic stays pristine (provenance fidelity, §6).
- `data-disabled` plumbing on `InputGroup` is styling-only; the
  coder may set it from `sending` or omit — behavior is pinned by
  the textarea/button `disabled` props either way.

Out of P2-2: attachments, mic/send-icon buttons, character counts,
`PromptInput` extras — no such surfaces exist; inventing none.

## 4. (c) Sheet wiring adjudication — REJECT (blocker confirmed binding)

Recorded P1 blocker (Plan 72 outcome): Radix Dialog (Sheet)
unmounts content on close and renders via portal overlay — breaks
the side panel's mounted-while-hidden dirty-state law and the
desktop inline layout, both pinned by `App.test.tsx`.

Re-verified 2026-12-14: the law is unchanged and load-bearing —
`aside#side-panel[hidden]` mounts Account/Settings/Invites/Traces
exactly once (`App.tsx:676-721`); `SettingsPanel` dirty state
survives panel hide/collapse (its suite + `CollapsiblePanel`
forceMount precedent); the sole `Sair` lives inside the panel
(`App.test.tsx:364-399`); desktop layout is an inline flex sibling,
mobile is a CSS fixed overlay (Plan 72 §1; `styles.css` media
block). A Sheet swap would: unmount dirty forms on close (data
loss), move the panel into a portal (every `side-panel` pin
breaks), force modal overlay semantics on desktop (chat becomes
inert while settings are open — a product change nobody asked
for), and trap focus into settings on open. The `forceMount`
escape hatch that saved `Collapsible` does not rescue Dialog:
keeping content mounted in a portal still yields fixed-overlay
positioning, modal scroll-lock/focus-trap behavior, and
desktop-inline loss — fighting all three means overriding the
primitive's reason to exist.

| Option | Disposition |
|---|---|
| Sheet replaces `aside#side-panel` (desktop + mobile) | **Reject** — breaks mounted-hidden + desktop-inline laws above |
| Sheet only on mobile, aside on desktop (two mounts) | **Reject** — duplicates every panel (two `SettingsPanel` instances, duplicate ids, split dirty state); violates mount-once |
| Keep aside; Sheet for a future genuinely modal, stateless, fresh-mount surface (e.g. a future confirm dialog) | **Acceptable future use** — not P2; no such surface is specified today |
| `forceMount` + modal=false inline hacks | **Reject** — fragile a11y, fights vendored classes, still portal-fixed |

**Disposition: no Sheet wiring in P2.** `ui/sheet.tsx` stays
vendored with its mount probe (`ui-primitives.test.tsx`) as
evidence-backed readiness for a future modal surface. Settings and
history surfaces are unchanged: settings remain the mounted-hidden
panel; conversation history remains the in-chat nav list (no
history drawer exists or is specified).

## 5. (d) DropdownMenu for UserWidget adjudication — REJECT (disclosure is correct ARIA)

Recorded P1 blocker: Radix menu trigger's `aria-controls` points
at the menu content id only when open (omitted when closed),
conflicting with the pinned `aria-controls="side-panel"`.

Re-verified 2026-12-14: the conflict is not cosmetic, it is
semantic. `UserWidget` is a **disclosure toggle for a region**
(`button[aria-expanded][aria-controls=side-panel]` →
`aside#side-panel`), which is the correct APG pattern for what
this button does. A Radix `DropdownMenu` models something else:
`aria-haspopup="menu"`, `role="menu"` content in a portal,
`menuitem` children, focus moved into the menu on open,
Escape/outside-click auto-close, typeahead. The side panel
contains forms and panels (settings inputs, invite form, traces,
sign-out) — none of which are menuitems; wrapping them in
`role="menu"` is an ARIA violation, menu focus management would
yank focus out of the composer on every toggle, and
outside-click-close would silently change the toggle-only
behavior pinned in `App.test.tsx:386-399`. The `CollapsiblePanel`
precedent (wrapper-forced `aria-controls` on the trigger) does
not transfer: there, Radix's controlled element **is** the body
being disclosed; here the menu content and the disclosed panel
would be two different elements sharing one attribute — assistive
tech would announce the wrong relationship. Forcing
`aria-controls="side-panel"` onto a menu trigger whose menu
lives in a portal lies to AT in both states.

| Option | Disposition |
|---|---|
| `DropdownMenu` trigger replaces UserWidget button; panel inside menu content | **Reject** — wrong pattern, breaks `aria-controls`/`onToggle`-once pins, focus theft, invalid menu semantics for forms |
| DropdownMenu with forced `aria-controls="side-panel"` | **Reject** — announced relationship is false (§5 text) |
| Keep plain disclosure button (restyle via `ui/button` only if a future slice wants it, semantics untouched) | **Accept (status quo)** — P2 does not touch UserWidget at all |
| Future genuine menu surface (e.g. per-conversation actions) | Vendored menu is ready; spec its own slice when the surface exists |

**Disposition: no DropdownMenu wiring in P2.** `ui/dropdown-menu.tsx`
+ probe stay as-is. The sole-`Sair`-inside-panel law is additionally
protected by this rejection (menu redesigns commonly relocate
sign-out into the menu — that would break the pinned law).

## 6. (e) New primitives to vendor — exact snapshots and duplication impact

Registry items carry no npm version; pinning = style + URL +
CLI version + fetch date (Plan 72 §5.2.4), re-verified by the coder
at slice start and recorded in each file's provenance header
(item, registry URL, "hand-vendored from registry JSON (shadcn CLI
4.24.1 pinned devDependency)", fetch date, registryDependencies).
Style frozen: `new-york-v4` (Radix flavor, `components.json`
unchanged). Fetch date for the snapshots below: **2026-12-14**
(specifier session). Adaptation standard (P1 R1): bodies identical
to upstream modulo (A) `cn` import `from "cn"` → `from "@/lib/utils"`,
(B) registry-internal imports `@/registry/new-york-v4/ui/*` →
`@/components/ui/*`, and the single documented deviation in
`bubble` (C). Any further deviation is a review finding.

| Item | Registry URL (style `new-york-v4`) | npm deps / registryDeps | File → `components/ui/` | Est. lines | Adaptations |
|---|---|---|---|---|---|
| `message` | `https://ui.shadcn.com/r/styles/new-york-v4/message.json` | `cn` / none listed | `message.tsx` | ~55 | (A) |
| `bubble` | `https://ui.shadcn.com/r/styles/new-york-v4/bubble.json` | `cn`, `radix-ui` (Slot), `class-variance-authority` / none listed | `bubble.tsx` | ~130 | (A) + **(C) strip the `tinted` variant** (relative-`oklch(from var(--primary)…)` classes; unused in P2; keeps the zero-raw-value bridge posture — the class strings contain no hex but are `oklch(` literals by the letter of the grep law; stripping a dead variant is recorded here as the one sanctioned body deviation) |
| `input-group` | `https://ui.shadcn.com/r/styles/new-york-v4/input-group.json` | `cn`, `class-variance-authority` / **`button`, `input`, `textarea`** | `input-group.tsx` | ~180 | (A)(B) |
| `input` | `https://ui.shadcn.com/r/styles/new-york-v4/input.json` | `cn` / none listed | `input.tsx` | ~25 | (A) — graph-required by `input-group`; `InputGroupInput` unused by P2 composer (complete-graph vendoring over partial-graph edits) |
| `textarea` | `https://ui.shadcn.com/r/styles/new-york-v4/textarea.json` | `cn` / none listed | `textarea.tsx` | ~20 | (A) |

**New npm dependencies: none.** `radix-ui` 1.8.4,
`class-variance-authority` 0.7.1, `clsx` 2.1.1, `tailwind-merge`
3.7.3, `lucide-react` 1.91.0 are already exact-pinned. (If Q-P2-1
is overruled toward adoption: `+ @shadcn/react` **0.3.1** exact —
peer `react >=19` ✅ 19.3.1, `@types/react >=19` ✅ 19.3.4 — plus
vendored `message-scroller.tsx` ~110 lines, registryDeps `[button]`.)

**Duplication-gate impact estimate:** vendored files land under
`components/ui/**`, already excluded by the path-narrow jscpd
ignore (threshold/min-tokens unchanged) → **zero gated lines**
from vendoring itself (~410 lines excluded). Gated exposure is
authored wrappers only: net `ChatPanel.tsx` delta estimated
+90…140 lines (shell parameterization replaces two hand-rolled
shells; composer swaps native elements for composed ones) written
as single-shell parameterization, not per-branch copies — at
`--min-tokens 50`, sub-50-token shell snippets do not register as
clones. Baseline today (specifier re-run, §1/§10): 0.66% total,
tsx row 0.45% → ≈40 duplicated lines of headroom to the 0.8%
total gate. The cleaner loop exists for exactly this margin
(Plan 15, counted per cause); widening the exclusion is forbidden
(Plan 72 §5.1 rule 2). `shadcn-bridge.test.ts` UI_ITEMS list must
be extended with the five new items (coder test change, justified
by the vendoring itself) — its RAW_HEX check passes post-strip;
its `fetch(`/`Authorization` prohibitions apply unchanged.

**Evaluated, not vendored in P2:** `scroll-area` (Radix viewport
ref is internal — the follow-bottom logic needs the scroller
element; custom thumb buys nothing over the styled native
scrollbar, and ScrollArea is observer-managed under jsdom like
§2.3), `suggestion` (no such registry item — 404 fetched; chips
stay authored), `skeleton`/`spinner` (thinking dots are
tokenized motion already), `badge` (`.status-badge` authored;
no new surface), `avatar` (initial-letter `.avatar` authored;
`MessageAvatar` covers chat avatars), `separator`/`label` (no new
surface), `dialog` (Sheet covers the modal case if ever needed).

## 7. Laws preserved (binding on both coder slices)

1. **Mounted-hidden dirty-state law.** `aside#side-panel[hidden]`
   children mounted exactly once; `CollapsiblePanel` bodies
   `forceMount` + `hidden`. P2 touches neither (§4) — existing
   pins (`App.test.tsx:364-399`, `CollapsiblePanel.test.tsx`)
   must pass byte-unchanged.
2. **Sole sign-out.** The only `Sair` button stays inside
   `#side-panel` (`AccountPanel`); no sign-out affordance in
   header, chat chrome, or any menu (§5).
3. **Auth choke-points byte-frozen.** Zero diff required on:
   `apps/web/src/apiClient.ts`, `lib/auth.ts`, `lib/auth-steps.ts`,
   `lib/id-token.ts`, `lib/app-config.ts`,
   `components/AuthScreen.tsx` (sha256 prefixes at spec time, in
   that order: `a1c2459c`, `8913ffac`, `74884c83`, `425da128`,
   `ec4eb639`, `7c4dfe87` — coder evidence = empty `git diff` on
   those paths). Additionally
   frozen **for P2**: `lib/chatPolling.ts`, the `types.ts` poll
   union, `App.tsx` poll lifecycle. No `fetch(`/`Authorization`/
   token strings under `components/ui/**` (bridge test).
   Data flows only through existing App callbacks
   (`onSend`/`onRetry`/`onSelectConversation`).
4. **Token bridge zero raw values.** Raw hex/`oklch(` only in
   `design/identity/tokens.css`; `index.css` aliases `var()` only;
   `ui/**` utilities only (bubble `tinted` stripped, §6). No new
   bridge vars expected: `bubble`/`message`/`input-group` consume
   existing `--color-*` aliases (`--secondary`, `--muted`→surface,
   `--input`, `--ring`, radius ladder via `--radius-xl`→card).
   `--proof` gold keeps proof-only semantics (commit-chip border
   stays `var(--proof)` in `styles.css`); `--accent-brand` blue
   never becomes text or a bubble fill (§3.2).
5. **Markdown law (Plan 54 §3.2).** User text plain React children
   (never parsed); assistant text only via `AgentMarkdown`
   (react-markdown, no `rehype-raw`, default `urlTransform`); no
   Streamdown, no assistant-ui markdown. `TurnOutcomeView` +
   `OutcomeEntries` render commits/blocked **verbatim** (ADR 0001:
   no client-side spend computation) — byte-untouched files.
6. **Poll contract (Plan 63 §20).** `task_status` is the only
   discriminator; non-terminal = thinking; transient poll errors
   never fail the turn; retry = new POST; memory-only (nothing
   persisted). P2 changes none of it (§3.3).
7. **Gate discipline.** Exact pins; `components.json` frozen
   values unchanged; duplication threshold 0.8 / min-tokens 50
   unchanged; web truth = vitest + typecheck + build + bundle
   secret grep NONE (Plan 72 §5.5 evidence shape).

## 8. Frozen-acceptance DELTAS — PROPOSED (requires human freeze)

**No `.feature` file is written by this spec.** Numbering: frozen
max is ACC-090 (`features/010-budget-degradation.feature`);
ACC-091…107 are reserved/proposed by Plans 63/62/68/69 (§1). This
spec proposes **ACC-108…116** (9 scenarios) in candidate file
`features/011-shadcn-chat-surface.feature` (name proposed; human
may renumber at freeze). Scenarios are UI-observable; implementation
harness is the existing vitest/jsdom suites (§3.4 pins) plus QA
browser probes for the one layout-dependent scenario (ACC-113) —
jsdom cannot assert scroll geometry, and the spec does not pretend
otherwise. Frozen ACC-001…090 stay zero-delta unless the human
freeze explicitly binds otherwise.

| Proposed id | Scenario (observable UI) | Slice |
|---|---|---|
| ACC-108 | User message renders as plain text (markup escaped, no markdown) in an end-aligned bubble authored "Você" | P2-1 |
| ACC-109 | Assistant reply renders safe markdown + verbatim commit chips (incl. `sem cupom`), blocked rows, clarification callout | P2-1 |
| ACC-110 | While the async task is non-terminal, thinking indicator (`Pensando…`, `role="status"`) shows; composer and suggestion chips disabled | P2-1 |
| ACC-111 | On task completion the thinking indicator is replaced by the outcome bubble with its commits visible | P2-1 |
| ACC-112 | On terminal failure the error bubble shows the frozen copy with a retry button; activating retry re-enters the pending/thinking state with a single user bubble | P2-1 |
| ACC-113 | Reader place: opening a conversation shows its latest turn; sending while at the bottom keeps the latest visible; after scrolling up, a newly completed reply does not move the viewport | P2-1 (pins rejected-scroller parity) |
| ACC-114 | Transcript is a polite live region; new assistant bubbles are announced; thinking remains a status announcement | P2-1 |
| ACC-115 | Side-panel laws unchanged: closed panel children stay mounted (settings draft survives toggle), toggle `aria-expanded`/`aria-controls="side-panel"`, sole `Sair` inside the panel | regression pin (both slices) |
| ACC-116 | Composer: Enter sends, Shift+Enter inserts newline, autosize capped, send disabled when empty/while sending, suggestion chip sends through the same path | P2-2 |

```gherkin
# PROPOSED ONLY — candidate features/011-shadcn-chat-surface.feature
# (human freeze required; numbering ACC-108..116 proposed 2026-12-14)
# Sources: Plan 72 P2 scope; Plan 63 §20 poll contract (UI leg);
# Plan 70 token surfaces. Implementation: apps/web vitest suites +
# QA browser probe (google-chrome headless, fixed viewport §9).
Feature: shadcn chat surface (Plan 72 P2)

  @ACC-108
  Scenario: User text is plain, never parsed as markdown
    Given a signed-in user sends the literal text "<b>Olá</b> **negrito**"
    When the user bubble renders
    Then the bubble shows that literal text authored "Você"
    And no bold or HTML element is created from the user text

  @ACC-109
  Scenario: Assistant outcome renders verbatim inside the bubble
    Given the agent replied with text, a commit, a blocked entry and a clarification
    When the assistant bubble renders
    Then the markdown is rendered safely with external links rel="noopener noreferrer"
    And the commit chip shows store, product and coupon verbatim ("sem cupom" when absent)
    And blocked entries and the clarification callout are shown verbatim and distinctly

  @ACC-110
  Scenario: Thinking state spans the async task
    Given the user sends a message
    And the created task is still queued or running
    Then a "Pensando…" status indicator is visible
    And the composer and the suggestion chips are disabled

  @ACC-111
  Scenario: Completion replaces thinking with the outcome
    Given a thinking indicator is visible for a pending turn
    When the task completes
    Then the thinking indicator is gone
    And the assistant outcome bubble with its commit chips is visible

  @ACC-112
  Scenario: Terminal failure shows the error bubble and retry re-sends
    Given a pending turn whose task failed terminally
    When the error bubble renders
    Then it shows "Algo deu errado ao concluir sua mensagem. Tente novamente."
    And a "Tentar novamente" button is available
    When the user activates retry
    Then the same user bubble returns to the thinking state
    And no second user bubble is appended

  @ACC-113
  Scenario: Reader place is preserved (follow-bottom parity)
    Given a conversation with more turns than fit the transcript viewport
    When the user opens the conversation
    Then the latest turn is visible
    When the user scrolls up and a pending reply completes
    Then the viewport stays where the user left it
    And when the user returns near the bottom, new turns are followed again

  @ACC-114
  Scenario: Transcript announcements
    Given the transcript is a polite live region
    When an assistant bubble is appended
    Then the new content is announced without moving focus
    And the thinking indicator keeps role="status"

  @ACC-115
  Scenario: Side panel laws survive P2 (mounted-hidden, sole sign-out)
    Given the user typed an unsaved settings value
    When the side panel is closed and reopened via the user widget
    Then the unsaved value is still present
    And the widget keeps aria-expanded and aria-controls="side-panel"
    And exactly one "Sair" button exists, inside the side panel

  @ACC-116
  Scenario: Composer behavior after the InputGroup rebuild
    Given the empty composer
    When the user presses Enter
    Then nothing is sent and the send button stays disabled
    When the user types text and presses Enter
    Then the message is sent through the same path as a typed send
    And Shift+Enter inserts a newline instead of sending
    And clicking a suggestion chip sends that prompt
```

## 9. Screenshot plan (evidence, never a gate claim)

Precedent: Plan 70 §6 (login max pixel delta 5/255, mean 0.005;
deck control band), Plan 72 P1 (preflight casualty found by
screenshot, fixed same-slice). Reviewers/QA judge before/after
pairs; no pixel threshold gates the slice (Plan 66 §5 shape).

- **States:** (1) login (unauthenticated — reachable with no
  backend); (2) authenticated shell, empty conversation (welcome +
  suggestion chips); (3) populated transcript (user plain bubble,
  assistant markdown + commit chip, timestamp); (4) thinking state
  (send with pending poll — dev-token shim + local vite reaches
  error/thinking legs without a backend); (5) error bubble + retry;
  (6) side panel open (settings mounted) — regression visual.
- **Fixed viewports:** desktop **1280×800** and mobile **390×844**
  (exercises the ≤900px side-panel overlay media block), same
  window size before/after, host `google-chrome` headless
  (coordinator-confirmed working in this environment).
- **Baseline:** `main` 2108fb9 (pre-P2) shots captured by QA before
  the coder slice merges; after-shots on the slice tree. Authenticated
  states use the existing `import.meta.env.DEV` dev-token shim
  (`App.tsx:40-41` gate) against local `vite dev`; the populated
  outcome state (3) additionally needs a local buyer-api or is
  waived **in writing** by QA with the reason recorded (never
  silently skipped — Plan 72 P1 "screenshot-delta owed" precedent).
- **Judgment:** human/QA eyeballs pair deltas for: bubble surfaces
  (user vs assistant alpha steps intact), proof-gold only on chip
  border, no solid-brand fill, composer group ring, no preflight
  casualties (headings/paragraphs per Plan 72 addendum audit).

## 10. Sequencing, risks, budgets

**Order:** human freeze (§11) → **P2-1** chat bubbles + thinking
(vendor `message`, `bubble`; `ChatPanel` shell rebuild; ACC-108…115)
→ **P2-2** composer (vendor `input-group` graph; ACC-116) →
coordinator-marshaled **S5c** frontend WS (seam §3.5). P2-1/P2-2 are
sequential (both touch `ChatPanel.tsx` — never parallel sessions on
one file, Plan 19 path-disjoint rule). Sheet/DropdownMenu/scroller
rejections are non-slices. P3 assistant-ui trial (Plan 72) is out of
scope here and stays separately sequenced by the coordinator.

Each coder slice runs the gauntlet (cleaner → architect →
hardender → QA) with reviewer ≠ author on raw gate output;
vitest + typecheck + build + bundle secret grep NONE per slice,
plus the aggregate `./scripts/gates/check.sh` at the principal's
discretion on the final tree. Split rationale: coder cap is >25
steps; every prior slice looped back on cap at comparable scope
(§1). Loop budget: max 2 per cause (ADR 0005 / Plan 15) — a third
failure of the same cause escalates with a handoff, never a
threshold renegotiation.

**Duplication watch (verbatim baseline, specifier re-run
2026-12-14, `scripts/gates/duplication.sh` exit 0):**

```
Found 22 clones.  Total: 140 files, 29210 lines, 193 duplicated (0.66%)
tsx row: 22 files, 4397 lines, 20 duplicated (0.45%)  →  duplication gate: PASS
```

Headroom ≈ 40 duplicated lines to 0.8% at today's denominator
(stale 0.76% citations in Plan 63 §21 predate the React-19/S5b
tree growth — this run supersedes them). Vendored `ui/**` adds
zero gated lines (§6); authored shell parameterization is the
only exposure, cleaner loop-backs counted per cause.

**Risks:** (R1) cascade-layer surprise — a vendored utility beats
an authored rule where specificity/layering differs from the P1
precedent → mitigated by §3.1 class retention + §9 screenshot
pairs + computed-style spot checks at QA. (R2) `Bubble`
`max-w-[80%]` vs authored `.bubble` 85% — authored wins (unlayered),
QA verifies long-word wrapping (`overflow-wrap:anywhere` kept).
(R3) `InputGroupTextarea` `field-sizing-content` leaking past the
override → pinned `field-sizing-fixed` + autosize effect (§3.6),
ACC-116 + screenshot. (R4) Bubble `tinted` strip drifting from
upstream on re-vendor → provenance header records the deviation;
R1-style body refetch-diff at re-vendor time. (R5) S5c pressure to
"just wire WS progress now" — forbidden by sequencing; seam only.

**Spec-slice gates (this document):** docs-only diff — no code
paths change, so the Python gate suite is not meaningful evidence
for this slice (stated, not fake-run; the specifier session has no
`apps/web/node_modules` install and check.sh's mutation stage
measures Python it cannot affect). Evidence actually run:
duplication baseline above (PASS 0.66%, exit 0 — it scans
`apps/ packages/ benchmarks/`, so it measures the tree the coder
inherits), `git diff` hygiene (new file only), and QA completeness
review of this spec. Coder slices run the full gates.

## 11. Open human decisions (freeze gate — recommendation first per item)

- **Q-P2-1 — MessageScroller: reject-for-P2 (recommended) vs adopt
  now?** Recommend **reject** (§2): no streaming leg, divergent
  reader-place defaults, jsdom observer-mock cost, adaptation
  deviation. Adoption path if overruled is fully specified in
  §2.4 (parity config, separate slice after P2-2). *Freeze answer
  needed either way — ACC-113's wording depends on it.*
- **Q-P2-2 — Sheet: confirm no wiring in P2?** Recommend **confirm
  reject** (§4): mounted-hidden + desktop-inline laws are pinned
  behavior, not accidents; vendored Sheet stays ready for a future
  modal surface.
- **Q-P2-3 — DropdownMenu for UserWidget: confirm reject?**
  Recommend **confirm reject** (§5): disclosure is the correct
  ARIA pattern here; the menu would break pinned contracts and
  mislabel the relationship to assistive tech.
- **Q-P2-4 — Bubble surfaces: ghost-variant + authored-token
  parity (recommended) vs variant-owned surfaces redesign?**
  Recommend **parity**: zero visual delta by construction (§3.2);
  the redesign (solid/variant fills, `.bubble*` deletion) is a
  separate visual slice with its own screenshot gate if wanted.
- **Q-P2-5 — Freeze ACC-108…116 as proposed** (candidate file
  `features/011-shadcn-chat-surface.feature`, renumbering allowed)?
  Recommend **freeze as written**; the coordinator then writes the
  feature file + steps as its own gated act — never the coder.
- **Q-P2-6 — Screenshot viewports/states (§9) approved?**
  Recommend **yes**: 1280×800 + 390×844, six states, outcome-state
  waiver only in writing if the local backend is unavailable.

## 12. Sources (fetched/read 2026-12-14)

- Internal: `AGENTS.md`; `docs/adr/0005-locked-agent-directives.md`;
  `docs/plans/72-shadcn-chat-research.md` (esp. §5.1–5.5, §6 P2 row,
  decision record 2, P0+P1 outcome + architect addendum);
  `docs/plans/63-async-chat-turns.md` §20/§21;
  `docs/plans/70-visual-identity-brief.md` §5/§6;
  `docs/plans/67-ws-streaming-research.md` §12 Q12, §14;
  `apps/web/package.json`, `components.json`,
  `src/{index.css,styles.css,types.ts,App.tsx}`,
  `src/components/{ChatPanel,CollapsiblePanel,UserWidget}.tsx` +
  suites, `src/components/ui/*` + `ui-primitives.test.tsx`,
  `src/{tokens,shadcn-bridge}.test.ts`;
  `scripts/gates/duplication.sh` (run, §10); `features/001…010`
  (ACC registry grep).
- shadcn registry JSON (fetched this session):
  `https://ui.shadcn.com/r/styles/new-york-v4/{message-scroller,bubble,message,input-group,input,textarea}.json`
  (deps + `registryDependencies` + file bodies/sizes);
  `…/suggestion.json` → **404** (no such item).
- `@shadcn/react` 0.3.1 npm metadata
  (`https://registry.npmjs.org/@shadcn/react/latest`): MIT, ESM,
  peer `react >=19` / `@types/react >=19`, exports
  `./message-scroller` + `./questionnaire`.
- MessageScroller docs (fetched this session):
  `https://ui.shadcn.com/docs/components/radix/message-scroller`
  (anchoring, peek, live-edge, opening positions, a11y defaults)
  and `https://ui.shadcn.com/docs/react/message-scroller`
  (Provider prop defaults: `autoScroll=false`,
  `defaultScrollPosition="end"`, `scrollEdgeThreshold=8`,
  `scrollPreviousItemPeek=64`; Viewport/Content/Item/Button API).

## Handoff

```
goal: shadcn Plan 72 P2 working spec for human freeze (docs/plans/78-shadcn-p2-chat-spec.md) — MessageScroller rejected-for-P2 with evidence, chat rebuild over vendored message/bubble (P2-1) + input-group graph (P2-2), Sheet + DropdownMenu wiring rejected, S5c WS seam reserved
acceptance: none bound for code (ADR 0005 §3 — human freeze of §11 Q-P2-1..6 precedes any coder slice; ACC-108…116 PROPOSED in §8, NOT written to features/**; frozen ACC-001…090 zero-delta)
diff: docs/plans/78-shadcn-p2-chat-spec.md only (branch docs/shadcn-p2-spec; commit+push+PR per coordinator brief, never merge)
gates: docs-only spec slice — full check.sh not meaningful (no code paths touched; not fake-run); duplication baseline run by specifier: PASS 0.66% (193/29210, tsx 0.45%), exit 0; QA completeness review pending
loops: 0
pending: human freeze gate Q-P2-1..6 (§11) → coordinator writes features/011 from ACC-108…116 if frozen → P2-1 coder (message+bubble) → P2-2 coder (input-group graph) → S5c marshaled after P2 (seam §3.5); P3 assistant-ui trial separately sequenced
risks: cascade-layer/visual parity rides on §9 screenshots (R1/R2) · bubble tinted-strip deviation must be recorded at vendoring (R4) · duplication headroom ≈40 lines — authored wrappers only, threshold never renegotiated · scroller adoption if overruled needs its own parity slice (§2.4), never bundled
headline: P2 = chrome rebuild, zero new deps, zero poll/auth/token diffs — primitives adopted where they model the surface (bubble/message/input-group), rejected where the pattern itself conflicts (scroller anchoring vs pinned reader-place, Dialog vs mounted-hidden, menu vs disclosure)
```
