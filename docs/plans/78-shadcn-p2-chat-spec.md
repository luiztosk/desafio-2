# 78 — shadcn Plan 72 P2 chat spec: working spec, human-frozen with amendments

> **Status: SPEC-ONLY. No code in this document. Amendment loop 1,
> 2026-12-14: the human froze this spec with overrules on Q-P2-1
> (MessageScroller ADOPT) and Q-P2-4 (variant-owned bubble surfaces)
> — record in §12. ACC-108…114 and ACC-116 are FROZEN-BY-HUMAN
> 2026-12-14 as rewritten in §8. ACC-115 froze on the §11.2 second
> confirmations (F1/F2, §12.3) — freeze package COMPLETE, 2026-12-14.
> No coder slice starts before its
> ACCs are frozen; the coordinator writes
> `features/011-shadcn-chat-surface.feature` as its own gated act.
> Role: `gauntlet_specifier`, branch `docs/shadcn-p2-spec-adopt`,
> base `main` 5d161ee (043ce9d PR #116 P1.5 + #118 Plan 78 Rev 1 +
> #117 doc-sweep). Gauntlet step 1 (specifier → human approval →
> coder) for Plan 72 phase P2, loop-back 1 consumed by the freeze
> overrules (cause: specifier recommendations rejected by human —
> recorded, not renegotiated).**
> Authority: `AGENTS.md`; ADR 0005 (pinned deterministic gates are
> the only truth; frozen human acceptance before coding; author ≠
> reviewer; max 2 loop-backs per cause); Plan 72
> (`docs/plans/72-shadcn-chat-research.md` — §6 P2 row, decision
> record 2, P0+P1 outcome + architect addendum M-1/M-2/R1); Plan 63
> (`docs/plans/63-async-chat-turns.md` §20 S4 freeze, §21 outcome);
> Plan 70 (`docs/plans/70-visual-identity-brief.md` §5/§6;
> `design/identity/tokens.css`); Plan 67
> (`docs/plans/67-ws-streaming-research.md` §12 Q12 pointer+poll,
> §14 S5b — S5c frontend WS marshaled AFTER P2); Plan 19 (App
> changes in P2-3 are sequential, never parallel with P2-1/P2-2).

**Verdict one-liner (as frozen): P2 standardizes the chat surface
on shadcn-native patterns — MessageScroller owns scroll (P2-1),
bubbles are variant-owned per the upstream AI Elements pattern
(P2-1), composer becomes InputGroup (P2-2), and the side panel
becomes a Sheet with state lifted above the Dialog boundary plus
an avatar-menu launcher (P2-3, gated on §11.2). Where shadcn
behavior differs from ours, we adapt ours — §12.**

| # | Surface | Frozen proposal (§) | New npm dep |
|---|---|---|---|
| a | MessageScroller replaces hand-rolled follow-bottom | **ADOPT** (Q-P2-1 overrule): upstream defaults standardized — `autoScroll`, `last-anchor` opening, user-turn anchoring + peek, jump button; scroll-fade replicated as one sanctioned utility (§2) | `@shadcn/react` 0.3.1 exact |
| b | Chat bubbles / thinking rebuild | **Variant-owned** (Q-P2-4 overrule): user = `Bubble variant="muted"` end-aligned; assistant = bare `MessageContent` markdown (upstream pattern, no bubble chrome); error = `variant="destructive"`; thinking = status row (§3) | none |
| c | Sheet for settings/history surface | **ADOPT-WITH-ADAPTATION** (§4): Sheet drawer; all panel state lifted into always-mounted owners above the Dialog (§4.2) — contingent on F1 | none (Sheet vendored P1) |
| d | DropdownMenu for UserWidget | **ADOPT-WITH-ADAPTATION design presented** (§5): menu-as-launcher (avatar menu → Sheet sections, sign-out in menu) — contingent on F2; F1-only fallback keeps disclosure trigger (§5.3) | none (vendored P1) |
| e | New primitives to vendor | `message`, `bubble`, `message-scroller`, `input-group`, `input`, `textarea` (§6) | `@shadcn/react` only |

## 1. Verified current state (anchors re-checked 2026-12-14, base 5d161ee)

Unchanged from Rev 1 §1 unless noted: React 19.3.1 / `@types/react`
19.3.4 exact (P1.5); vendored `ui/**` = button/collapsible/sheet/
dropdown-menu (R1 byte-identical modulo `cn` import);
`CollapsiblePanel` wired with forceMount+hidden; transcript =
hand-rolled 48px-slack follow-bottom (`ChatPanel.tsx:137,249-301`);
composer native textarea + imperative 160px autosize; poll
contract frozen (Plan 63 §20 — thinking spans POST+poll, retry =
new POST, `ChatPanel` never sees `task_status`); bridge aliases
only (`--color-muted`→surface-card M-1, no `shadcn/tailwind.css`
import, bridge-test pinned); frozen ACC max 090 with 091…107
reserved (next free block ACC-108). Amendments to Rev 1 facts:

| Fact | Evidence |
|---|---|
| `@shadcn/react` **0.3.1** (MIT, ESM): peer `react >=19` ✅ 19.3.1, `@types/react >=19` ✅ 19.3.4; exports `./message-scroller` + `./questionnaire` (deep import only the former) | npm metadata fetched 2026-12-14 (Rev 1 §12) |
| Registry `message-scroller` styled wrapper (~110 lines): deps `cn` + `@shadcn/react`, `registryDependencies: [button]`; Viewport classes incl. `scroll-fade-b`, `data-pending-scroll:invisible`; Content `gap-8`; Item `content-visibility:auto` | registry JSON fetched 2026-12-14 |
| Upstream defaults (API ref fetched 2026-12-14): `autoScroll=false`, `defaultScrollPosition="end"`, `scrollEdgeThreshold=8`, `scrollPreviousItemPeek=64`; Viewport `role=region` `aria-label="Messages"` `tabIndex=0`; Content `role=log` `aria-relevant=additions` | `@shadcn/react` Message Scroller docs |
| Upstream **example pattern** (AI Elements Message page, fetched 2026-12-14): user turn = `Message align="end"` > `MessageContent` > `Bubble align="end" variant="muted"`; agent turn = `Message` > `MessageContent className="gap-2"` > bare markdown + `MessageFooter` actions. No avatars, no author header in the pattern | `ui.shadcn.com/docs/ai-elements/radix/message` |
| `scroll-fade-b` actual CSS ships in `shadcn@4.24.1/dist/tailwind.css` (fetched this run): `@property --scroll-fade-b/--scroll-fade-mask`, `@keyframes scroll-fade-reveal-b`, `@utility scroll-fade-b` with `#000` mask stops, size default `min(12%, calc(var(--spacing)*10))`, scroll-driven `animation-timeline: scroll(self y)` + static fallback. The same file also carries dead-for-us custom variants + shimmer (`oklch(from …)`) — whole-file import stays rejected | jsdelivr `shadcn@4.24.1/dist/tailwind.css` |
| Panel state shapes (read 2026-12-14): `SettingsPanel` 14 `useState` fields + load effect keyed `[resetEpoch]` (`SettingsPanel.tsx:56-145`); `TracePanel` `submitting/traces/panelError` + fetch effect (`TracePanel.tsx:59-111`); `AdminInvitePanel` `email/admin/submitting/message` (`AdminInvitePanel.tsx:24-27`); `AccountPanel` stateless (`AccountPanel.tsx` 28 lines) | this run |
| Duplication baseline (specifier re-run 2026-12-14 on this branch, same code tree as Rev 1): PASS 0.66% (193/29,210), tsx 0.45% | `scripts/gates/duplication.sh` exit 0 this run |

## 2. (a) MessageScroller — ADOPTED (Q-P2-1), standardized to upstream

Human ruling (§12): adopt now; our hand-rolled guesses yield to
upstream defaults/examples. The Rev 1 §2.4 parity config is
superseded where it guessed (48px slack, no-anchor parity):
adoption config below standardizes to the registry example + docs
guidance fetched this run.

### 2.1 Adoption configuration (coder pins)

| Knob | Frozen value | Source |
|---|---|---|
| `autoScroll` | `true` (deliberate enable) | Docs "Following the Live Edge": follow only while at live edge; wheel/touch/keyboard/jump release; `scrollToEnd`/Button re-engages. Our poll outcome arrival is a live-edge append |
| `defaultScrollPosition` | `"last-anchor"` | Docs "Opening Saved Threads" recommended default: opens at last meaningful turn, not absolute bottom. Plan 69 histories are saved threads. Falls back to `"end"` when no anchor/fits |
| `scrollAnchor` rows | every **turn item** (each turn item begins with the user message) | Registry Usage: `scrollAnchor={message.role === "user"}` — our turn unit anchors identically |
| `scrollPreviousItemPeek` | upstream default **64** (unset) | Docs default kept — no local guess |
| `scrollEdgeThreshold` | upstream default **8** (unset) | Supersedes Rev 1 parity 48 (§12) |
| `preserveScrollOnPrepend` | upstream default `true` (unset) | Kept for future history pagination |
| Provider identity | keyed remount per conversation (`key={activeConversation.id}` on the Provider wrapper) | `defaultScrollPosition` applies once on first non-empty render **per mount** — remount per switch makes last-anchor apply per conversation |
| Viewport `aria-label` | `"Mensagens"` (pt-BR override of upstream `"Messages"`) | User-facing copy exception (AGENTS.md); structure unchanged |
| Content `aria-busy` | `{sending}` | Docs: pass while a turn is in flight so the log announces the completed row, not the pending swap |
| Jump button | vendored `MessageScrollerButton` (direction `end`, upstream icon structure, sr-only children `"Ir para o fim"`) | Registry example includes it ("Scroll to end"); inert at edge natively |

Structure (registry Usage shape): `MessageScrollerProvider` >
`MessageScroller` > `MessageScrollerViewport` >
`MessageScrollerContent` > one `MessageScrollerItem` per turn
(`messageId={turn.id}`, `scrollAnchor`), turn content = user
Message + assistant Message (§3.1) inside the single item;
welcome empty-state = one non-anchor Item (no `messageId`) while
`turns` is empty. Thinking/error/outcome are states **inside**
the turn item's assistant slot — item identity (key =
`turn.id`, as today) stable across pending→terminal.

Deleted by adoption: `FOLLOW_BOTTOM_SLACK_PX`, `pinnedToBottomRef`,
`transcriptRef` scroll effects (ChatPanel no longer owns scroll),
`.transcript` overflow/max-height rules (viewport is vendored;
card chrome — border/radius/background/padding — stays on the
outer wrapper div per scroll-fade docs guidance: "put the
background and border on a wrapper and `scroll-fade` on the inner
scroller"). Spacing standardizes to vendored Content `gap-8`
(deletes `.bubble-list` 14px gap rules).

### 2.2 scroll-fade handling — sanctioned minimal adaptation

`scroll-fade-b` ships only via `shadcn/tailwind.css`. Whole-file
import stays **rejected** (dead custom variants, shimmer
`oklch(from …)` literals, `#000` hexes — breaks zero-raw pins,
Plan 72 §5.3). Sanctioned adaptation: replicate **only** the
bottom-edge utility into `apps/web/src/index.css` from the fetched
`shadcn@4.24.1/dist/tailwind.css` source — `@property
--scroll-fade-b`, `@property --scroll-fade-mask`, `@keyframes
scroll-fade-reveal-b`, `@utility scroll-fade-b` — with the single
substitution **`#000` → `black`** (mask keyword, luminance-
identical, zero-hex law intact; `transparent` is already a
keyword upstream). Bridge test: the no-`shadcn/tailwind.css`-import
pin **stays**; add pins: `scroll-fade-b` utility present in
`index.css`, zero `#hex`/`oklch(` still holds. Coder evidence:
dist-CSS grep finds `scroll-fade-reveal-b` keyframes + mask
(Plan 72 dist-verified precedent) — if Tailwind tree-shakes the
`@theme inline` keyframes, hoist them top-level (same values).

### 2.3 Test impact (accepted, specified)

jsdom lacks layout + `IntersectionObserver`/`ResizeObserver`:
P2-1 adds observer stubs to the ChatPanel test setup (coder-owned,
scoped to that suite's setup) and pins DOM/attribute behavior
(`role=log`, `data-slot`, item counts) via attribute queries —
visibility-dependent `getByRole` on the viewport region is
avoided where `data-pending-scroll:invisible` could hide it under
jsdom (existing class-pin style). Scroll *geometry* (last-anchor
landing, live-edge follow, jump button) is verified by QA browser
probe (ACC-113, §9) — never claimed from jsdom.

## 3. (b) Chat surface rebuild — variant-owned (Q-P2-4)

Standardization target = upstream AI Elements Message pattern
(fetched this run, §1): the person's text is a muted Bubble
end-aligned; the agent's reply is bare markdown in
`MessageContent` with actions in `MessageFooter`. We adapt ours
to it: turn avatars and author-meta rows (our guesses) are
dropped; variant surfaces consume the existing token bridge.

### 3.1 Element mapping (current → frozen P2)

| Current | P2 (upstream pattern) | Notes |
|---|---|---|
| user `article.bubble-row-user` + avatar + `.bubble.bubble-user` + meta | `Message align="end"` (`aria-label="Você"` kept) > `MessageContent` > `Bubble align="end" variant="muted"` > `BubbleContent` > `p.bubble-text` (plain text child unchanged) | `muted` = upstream example's user variant verbatim. `.bubble-text` slimmed to `white-space:pre-wrap; margin:0` (size/leading now inherited `text-sm`/`leading-relaxed` from BubbleContent) |
| assistant `AssistantBubble` shell + avatar + `.bubble.bubble-assistant` | `Message` (`aria-label="Agente"`) > `MessageContent className="gap-2"` > `TurnOutcomeView` **bare** (markdown + clarification + chips + blocked, file byte-untouched) | `.bubble-markdown` font-size/line-height overrides deleted in `styles.css` (text inherits `text-sm`); structural markdown styles (lists/code/links/tables) retained |
| error bubble `.bubble-error` + plain retry button | `Message` > `MessageContent` > `Bubble variant="destructive"` > `BubbleContent` > error copy; `MessageFooter` > `ui/button variant="secondary"` text `Tentar novamente` (upstream actions live in footer) | Copy + `onRetry(turn.id)` + disabled semantics unchanged; `.retry-button`/`.bubble-error` CSS retired |
| thinking `.bubble-thinking` bubble | `Message` > `MessageContent` > `div.thinking-status[role="status"][aria-label="Pensando…"]` > sr-only text (or S5c text, §3.5) + dots | `.bubble-thinking` class retired → `thinking-status` (dots/motion-token styles retained); test pin repointed (§3.4) |
| author/timestamp meta row (`.bubble-meta`) | author row dropped; `<time dateTime>` (iff `createdAt`) rendered in `MessageFooter` as muted `text-xs` | Timestamp pin preserved; author identity carried by alignment + `aria-label` (upstream pattern) |
| turn avatars (`.avatar` V/A circles) | **dropped** (upstream pattern has none); `.avatar` rule deleted | `UserWidget` header avatar (`.user-widget-avatar`) untouched |
| welcome bubble + suggestion chips | welcome stays authored inside its scroller Item; chips unchanged authored | No `suggestion` registry item (404, Rev 1) |

One shared turn shell parameterized by role/state (existing
`AssistantBubble` precedent grown, not copy-pasted branches —
duplication discipline §10). `Message`/`Bubble` are `div`
primitives: `aria-label`s pass through props (tag-agnostic pins).

### 3.2 Variant → token-bridge mapping (zero raw values)

| Variant use | Bridge resolution |
|---|---|
| user `muted` | `bg-muted` → `--color-muted: var(--surface-card)` (M-1 direct mapping, `index.css:96`) |
| error `destructive` | `bg-destructive/10`, `text-destructive` → `--destructive: var(--danger)` (`index.css:83`) |
| radius | `rounded-xl` → `--radius-xl: var(--radius-card)` = 16px = former `--radius-bubble` (`index.css:64`) |
| menu popover (P2-3) | `bg-popover` → `--popover: var(--surface-ground-2)` |
| proof gold | unchanged: `.commit-chip` border `var(--proof)` in `styles.css` (proof-only semantics, Plan 70 Q1) |
| brand blue | focus rings/selection/links via `--ring`/`--primary` bridges only — never a bubble fill (`muted`, not upstream `default`) |

### 3.3 Poll-state → UI mapping (unchanged law, new chrome)

Identical to Rev 1 §3.3 (Plan 63 §20 pin 5): `sending` thinking
row spans POST+poll (`queued`/`running` indistinguishable — by
design); transient poll errors change nothing visually; terminal
`completed` swaps the assistant slot to bare outcome content;
`failed`/404/other → destructive error bubble with frozen copy
precedence; 401 → session-expired handling in App (untouched);
retry → `onRetry` → new POST. `ChatPanel` still never sees
`task_status`. Frozen zero-diff for P2-1/P2-2: `apiClient.ts`,
`lib/chatPolling.ts`, `types.ts` poll union, `App.tsx` lifecycle,
`components/TurnOutcomeView.tsx`, `AgentMarkdown.tsx`.

### 3.4 Test pins: preserved vs justified changes

Behavioral assertions (text/roles/labels/handlers/disabled/copy
precedence) never weaken. DOM-shape pins change as follows, each
justified by the variant-owned redesign (coder records in handoff):

- **Preserved:** plain-text user literal (§3.3 law), timestamp
  `<time>` iff `createdAt`, safe-markdown suite (strong/list/link
  `rel`, raw-HTML drop, `javascript:` block), chips ×2 incl.
  `sem cupom`, clarification, blocked incl. unknown keys,
  cancelled badge, thinking only-while-sending (role/status/text),
  chips click/disabled, error+retry handler, failureMessage
  precedence, `Você`/`Agente` labels, `Nova conversa`, nav pins,
  `projectHistory` suite.
- **Changed (justified):** `.bubble-user`/`.bubble-assistant`/
  `.bubble-error`/`.bubble-thinking` class selectors →
  `data-variant`/`data-align`/`thinking-status` attribute queries;
  `.transcript[aria-live=polite]` → Content `[role="log"]` +
  `aria-busy` while sending (ACC-114); avatar presence assertions
  (none exist today — verified) n/a; observer stubs added (§2.3).

### 3.5 S5c seam (unchanged place, new home)

The `thinkingStatusText` optional slot (Rev 1 §3.5) now lives in
the thinking status row inside the turn's scroller Item:
`undefined` in P2 = dots exactly as today; S5c later passes
progress text there (visible line replaces dots). Terminal frames
still only trigger the existing poll fetch (Q12) — progress never
renders outcome content, poll path untouched by P2 and S5c alike.

### 3.6 Composer (P2-2, unchanged from Rev 1 §3.6)

Vendor `input-group` graph (`button`✓, `input`, `textarea`);
`InputGroupTextarea` (`id="chat-message"`, rows/handlers/ref/
imperative autosize byte-preserved, className `field-sizing-fixed
composer-input`); `InputGroupAddon align="block-end"` +
`InputGroupButton type="submit"` text `Enviar`; label/sibling and
disabled logic unchanged; upstream addon `querySelector("input")`
focus quirk accepted unpatched (vendored logic pristine).

## 4. (c) Sheet — ADOPT-WITH-ADAPTATION (state lifted above Dialog)

Re-adjudicated under the freeze principle: Dialog's unmount-on-
close is native behavior we adapt to by lifting every piece of
panel state **above** the Sheet boundary into always-mounted
owners. What unmounts on close is then only presentational DOM.

### 4.1 Target structure

`Sheet open={sheetOpen} onOpenChange` (controlled, App-owned) >
`SheetTrigger asChild` (F1-only path, §5.3) >
`SheetContent side="right"` (vendored default drawer) with
`SheetTitle` ("Painel do usuário", the current aside header text)
+ sections: Account (AccountPanel), Settings (`CollapsiblePanel`
wrapping the controlled settings form), admin Invites, admin
Traces — same copy/order as today's aside. Escape / overlay click
/ vendored close button close natively (Radix semantics accepted).

### 4.2 State lifting (the adaptation, exact)

Owners mount once per authenticated shell, **above** `Sheet` in
the tree (Sheet Root stays mounted; only Content unmounts), so
open/close never resets them:

| Panel | Lifted state (into owner hook) | Preserved semantics |
|---|---|---|
| `SettingsPanel` | all 14 `useState` fields (`SettingsPanel.tsx:56-71`) + load effect keyed `[resetEpoch]` + `adoptEcho` + save/validation handlers → `useSettingsState(token, resolveToken, resetEpoch, onError)` hook; `SettingsPanel` becomes controlled presentational (props = hook value+handlers) | Load-on-login once per epoch (R1 blank-form guard, 401 routing, dirty-only patch, echo adoption — logic byte-preserved in the hook); dirty drafts survive close/reopen; `loadState` lifted ⇒ reopen shows loaded form, no refetch, no disabled flash |
| `AdminInvitePanel` | `email/admin/submitting/message` → owner hook, panel controlled | Typed invite draft survives close |
| `TracePanel` | `traces/panelError/submitting` + fetch effect → owner hook (deps as today, fetch-on-login — verify at coder time against `TracePanel.tsx:111` effect) | No refetch-on-open; fetched data persists |
| `AccountPanel` | stateless — nothing to lift | — |
| `CollapsiblePanel` (inside Sheet) | **not lifted**: section open-state resets on reopen | Accepted cosmetic delta (Dialog-native freshness); documented, no data loss |

Behavior preserved by construction is the **dirty-state law**
(renamed §7.1): no user input, fetched data, or in-flight save
state is lost by closing the panel; only DOM presence/focus
while closed changes (focus/caret reset on reopen — cosmetic).

Pinned tests changing (justified in coder handoff): `App.test`
aside/`[hidden]` sequence → Sheet open/close sequence (`dialog`
role, Escape-close, sole-`Sair` count 1 when open / 0 in DOM when
closed); `SettingsPanel.test` rewired through owner+presentational
composition with **identical behavioral assertions** (dirty-only
patch body, echo adoption, R1 guard, invalid-spend copy, 401);
`CollapsiblePanel.test` untouched (component unchanged).

**Contingent on F1 (§11.2):** desktop inline panel → modal
overlay drawer is a user-visible interaction-model change
beyond cosmetics. If F1 is declined, §4 falls back entirely
(aside + Rev 1 ACC-115, §12).

## 5. (d) DropdownMenu — menu-as-launcher design (contingent on F2)

Re-adjudicated under the freeze principle. The only sound
adaptation puts genuine menu commands in the menu (panel forms
inside `role="menu"` remain invalid — rejected variants in Rev 1
§5 stand): **UserWidget becomes the avatar-menu trigger; the menu
launches Sheet sections; sign-out lives in the menu.**

### 5.1 Design (coder pins, active only if F2 confirmed)

- `DropdownMenu` (controlled by App alongside sheet state) >
  `DropdownMenuTrigger asChild` wrapping the existing UserWidget
  button — avatar initials, email/`Sessão ativa`, `Administrador`
  badge **preserved inside the trigger** (visual identity pin:
  `UserWidget.test` render assertions for email/badge/avatar
  unchanged).
- `DropdownMenuContent` (vendored, bridge `bg-popover`):
  `DropdownMenuLabel` (email + badge), `DropdownMenuSeparator`,
  items `Configurações` → open Sheet + focus `#panel-settings-toggle`;
  `Traces` (admin only) → `#panel-traces-toggle`; `Convidar
  usuário` (admin only) → `#panel-invites-toggle`; separator;
  `Sair` → `handleSignOut` (App-owned, sole sign-out — location
  amended from side-panel to menu). Focus-after-open via
  `requestAnimationFrame` post-open-state (coder detail).
- `AccountPanel` **deleted** (absorbed: label duplicates its
  email/badge; sign-out is the menu item) — dead-code removal
  rides the cleaner gate.
- Radix menu semantics accepted natively: opens on pointer/
  keyboard (ArrowDown), focus to first item, Escape/outside-click
  close + focus return to trigger, typeahead, `aria-haspopup=
  "menu"`, `aria-controls` → content id while open.

### 5.2 Exactly which pinned tests/laws change (F2 footprint)

| Pin/law | Change |
|---|---|
| `UserWidget` `aria-expanded` + `aria-controls="side-panel"` (both states), `onToggle` exactly-once-per-click | **Retired** → Radix trigger semantics (`aria-haspopup`, expanded, controls-when-open); toggle-once pin replaced by menu open/close pins |
| `App.test` toggle→`#side-panel[hidden]` sequence; sole `Sair` inside `#side-panel` (present while hidden) | **Retired** → menu-open `Sair` (exactly one, in menu) + Sheet sequence (§4.2); `Sair` DOM count 0 while menu+sheet closed |
| Sole-sign-out law | **Location amended** (panel → menu); singularity + App-owned handler unchanged |
| Mounted-hidden law | Superseded by §7.1 state-persistence (lifting) regardless of F2 |

### 5.3 Fallback tree

F1 confirmed + F2 declined ⇒ UserWidget stays a button but becomes
`SheetTrigger asChild` (controlled `sheetOpen`): click-toggle-once
preserved, `aria-haspopup="dialog"` + Radix `aria-expanded`/
controls-while-open replace the `side-panel` pin, `AccountPanel`
(sole `Sair`) lives in the Sheet. F1 declined ⇒ §4/§5 both fall
back (Rev 1 aside + disclosure; ACC-115 Rev 1 text, §12).

**Contingent on F2 (§11.2):** disclosure→menu changes the open
path (one click → menu + item), focus behavior, and sign-out
location — user-visible beyond cosmetics.

## 6. (e) Vendoring list — exact snapshots, deps re-verified

Style frozen `new-york-v4`; CLI 4.24.1; fetched 2026-12-14
(re-verify at coder slice start; provenance header per file).
Adaptations sanctioned: (A) `cn` import → `@/lib/utils`;
(B) `@/registry/new-york-v4/ui/*` → `@/components/ui/*`;
(C) `bubble` `tinted` variant stripped (dead; `oklch(` literals);
(D) `scroll-fade-b` utility replicated in `index.css`,
`#000`→`black` (§2.2). Anything further is a review finding.

| Item | Registry URL | npm / registryDeps | Lines ≈ | Adaptations |
|---|---|---|---|---|
| `message` | `…/r/styles/new-york-v4/message.json` | `cn` / — | 55 | (A) |
| `bubble` | `…/bubble.json` | `cn`, `radix-ui`, `cva` / — | 130 | (A)+(C) |
| `message-scroller` | `…/message-scroller.json` | `cn`, **`@shadcn/react`** / `button` | 110 | (A)(B); `scroll-fade-b` class KEPT (utility replicated, file pristine) |
| `input-group` | `…/input-group.json` | `cn`, `cva` / `button`,`input`,`textarea` | 180 | (A)(B) |
| `input` | `…/input.json` | `cn` / — | 25 | (A) (graph-required) |
| `textarea` | `…/textarea.json` | `cn` / — | 20 | (A) |

**npm deps: +`@shadcn/react` 0.3.1 exact** (sole addition; Rev 1
zero-new-deps claim withdrawn, §12). Peer re-verified: `react
>=19` ✅ pinned 19.3.1, `@types/react >=19` ✅ 19.3.4. Bridge test
`EXACT_PINNED` += `@shadcn/react`; `UI_ITEMS` += the six new items.

**Duplication:** all six land in `components/ui/**` (excluded,
zero gated lines, ~520 lines). Authored exposure: P2-1 shell +
scroller wiring minus deletions (follow logic, `.bubble*` CSS) —
net small; P2-3 state-lifting moves code (hook extraction is
line-neutral-ish, may *reduce* duplication via controlled panels).
Baseline PASS 0.66% (§1) ⇒ ~40 duplicated lines headroom; cleaner
loop counted per cause; exclusion/threshold never renegotiated.

Evaluated-not-vendored (unchanged): `scroll-area`, `suggestion`
(404), `skeleton`/`spinner` (tokenized dots), `badge`, `avatar`
(turn avatars dropped per upstream pattern; header avatar is
authored), `separator`/`label` (no new surface), `dialog`
(Sheet covers modal).

## 7. Laws preserved / amended (binding on all coder slices)

1. **State-persistence law (AMENDED — replaces mounted-hidden).**
   No user input, dirty flag, fetched panel data, or save state
   is lost when the panel closes; mechanism = state lifted into
   always-mounted owners above the Sheet (§4.2). DOM-presence-
   while-closed is no longer required; `CollapsiblePanel` section
   open-state reset on reopen is the one accepted cosmetic delta.
   *Contingent on F1; if declined, mounted-hidden stands verbatim.*
2. **Sole sign-out (stays sole; location per §5.3 tree).** Exactly
   one `Sair`, always App-owned `handleSignOut`; never duplicated
   in trigger/menu/sheet simultaneously.
3. **Auth choke-points byte-frozen.** Zero diff: `apiClient.ts`,
   `lib/auth.ts`, `lib/auth-steps.ts`, `lib/id-token.ts`,
   `lib/app-config.ts`, `components/AuthScreen.tsx` (sha256
   prefixes `a1c2459c`/`8913ffac`/`74884c83`/`425da128`/`ec4eb639`/
   `7c4dfe87`); `lib/chatPolling.ts` + `types.ts` poll union +
   `TurnOutcomeView.tsx`/`AgentMarkdown.tsx` zero-diff through
   P2-1/P2-2 (P2-3 may touch `App.tsx` wiring + panel files only).
   No `fetch(`/`Authorization`/token strings in `ui/**`.
4. **Token bridge zero raw values.** Variants consume bridge
   aliases (§3.2); sanctioned exception-shape: replicated
   `scroll-fade-b` uses `black`/`transparent` keywords, no hex,
   no `oklch(`; no whole-`shadcn/tailwind.css` import. Proof gold
   stays commit-chip-only; brand blue never a bubble fill.
5. **Markdown law.** User plain text; assistant only via
   `AgentMarkdown` (no `rehype-raw`/Streamdown/assistant-ui);
   commits/blocked verbatim (ADR 0001).
6. **Poll contract.** `task_status` sole discriminator; thinking
   spans POST+poll; transient errors invisible; retry = new POST.
   Scroll ownership moves to MessageScroller upstream semantics
   (ACC-113 native).
7. **Gate discipline.** Exact pins (incl. new `@shadcn/react`);
   `components.json` frozen; duplication 0.8/50 unchanged; web
   truth = vitest + typecheck + build + bundle secret grep NONE.

## 8. Acceptance — FROZEN-BY-HUMAN 2026-12-14 (ACC-115 contingent)

Numbering as Rev 1 (ACC-108…116; frozen max ACC-090, 091…107
reserved elsewhere). **Frozen as rewritten below:** ACC-108…114,
ACC-116. **ACC-115 rewritten, freezes on §11.2 F1/F2** (fallback
Rev 1 text in §12). Candidate file
`features/011-shadcn-chat-surface.feature` — coordinator writes it
as its own gated act from this frozen text; coder never writes
`features/**`. Harness: vitest suites (§3.4) + QA browser probe
(ACC-113 geometry, ACC-115 focus/sheet behavior).

| id | Scenario (frozen observable behavior) | Slice |
|---|---|---|
| ACC-108 | User text plain (markup escaped), end-aligned `muted`-variant bubble, authored "Você" | P2-1 |
| ACC-109 | Assistant reply bare in message content: safe markdown, verbatim chips (incl. `sem cupom`), blocked, clarification | P2-1 |
| ACC-110 | Non-terminal task ⇒ thinking status row (`Pensando…`, `role=status`); composer + chips disabled | P2-1 |
| ACC-111 | Completion replaces thinking with outcome content + commits | P2-1 |
| ACC-112 | Terminal failure ⇒ `destructive` error bubble, frozen copy, footer retry; retry re-enters pending with single user bubble | P2-1 |
| ACC-113 | **Native scroller:** saved thread opens at last user turn (+peek); send anchors new turn near top; at live edge replies stay followed (`autoScroll`); scrolled up ⇒ position held, jump-to-end button active; activating it resumes following | P2-1 |
| ACC-114 | **Native live region:** Content `role=log` additions-only, `aria-busy` while sending; thinking keeps `role=status` | P2-1 |
| ACC-115 | **Contingent (§11.2):** settings draft survives Sheet close/reopen (lifted state); exactly one `Sair`; panel opens as overlay sheet; trigger/menu semantics per confirmed path | P2-3 |
| ACC-116 | Composer: Enter sends / Shift+Enter newline / autosize cap / disabled rules / chip sends (as Rev 1) | P2-2 |

```gherkin
# FROZEN-BY-HUMAN 2026-12-14 (Plan 78 amendment loop 1) —
# candidate features/011-shadcn-chat-surface.feature
# Sources: Plan 72 P2; Plan 63 §20 (UI leg); upstream AI Elements
# Message + Message Scroller examples (fetched 2026-12-14).
Feature: shadcn chat surface (Plan 72 P2)

  @ACC-108
  Scenario: User text is plain, in a muted end-aligned bubble
    Given a signed-in user sends the literal text "<b>Olá</b> **negrito**"
    When the user bubble renders
    Then the bubble shows that literal text authored "Você"
    And no bold or HTML element is created from the user text
    And the bubble carries the muted variant surface

  @ACC-109
  Scenario: Assistant outcome renders verbatim as bare content
    Given the agent replied with text, a commit, a blocked entry and a clarification
    When the assistant message renders
    Then the markdown is rendered safely with external links rel="noopener noreferrer"
    And the commit chip shows store, product and coupon verbatim ("sem cupom" when absent)
    And blocked entries and the clarification callout are shown verbatim and distinctly

  @ACC-110
  Scenario: Thinking state spans the async task
    Given the user sends a message
    And the created task is still queued or running
    Then a "Pensando…" status region is visible
    And the composer and the suggestion chips are disabled

  @ACC-111
  Scenario: Completion replaces thinking with the outcome
    Given a thinking indicator is visible for a pending turn
    When the task completes
    Then the thinking indicator is gone
    And the assistant outcome with its commit chips is visible

  @ACC-112
  Scenario: Terminal failure shows the destructive error bubble and retry re-sends
    Given a pending turn whose task failed terminally
    When the error bubble renders
    Then it shows "Algo deu errado ao concluir sua mensagem. Tente novamente."
    And a "Tentar novamente" button is available
    When the user activates retry
    Then the same user bubble returns to the thinking state
    And no second user bubble is appended

  @ACC-113
  Scenario: Upstream reader place (anchoring, last-anchor, live edge)
    Given a saved conversation with more turns than fit the transcript viewport
    When the user opens the conversation
    Then the last user turn is shown near the top with the previous turn peeking above
    When the user sends a new message
    Then the new turn anchors near the top and the pending reply is visible below it
    When the reply completes while the reader is at the live edge
    Then the latest content is followed into view
    When the user scrolls up and another reply completes
    Then the viewport stays where the user left it
    And a jump-to-end control is active
    When the user activates the jump-to-end control
    Then the latest content is shown and following resumes

  @ACC-114
  Scenario: Transcript announcements (log region)
    Given transcript content is a log with additions-only announcements
    When an assistant turn completes while sending was in flight
    Then the completed content is announced without moving focus
    And while sending, the region is busy-marked
    And the thinking indicator keeps role="status"

  @ACC-115
  Scenario: Panel state survives Sheet close (contingent on §11.2 F1/F2)
    Given the user typed an unsaved settings value
    When the panel is closed and reopened
    Then the unsaved value is still present
    And exactly one "Sair" control exists in the opened surface
    And the panel presents as an overlay sheet, not an inline region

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

## 9. Screenshot plan (baselines reset — no pixel parity)

The pre-P2 implementation **is** the BEFORE; shadcn-native is the
target. No pixel-parity obligation (supersedes Rev 1 §9).
Reviewers/QA judge pattern fidelity + identity discipline —
screenshot evidence is non-gating (Plan 66 §5 shape).

- **Viewports:** 1280×800 + 390×844, host `google-chrome` headless.
- **States:** login; empty chat (welcome is a scroller Item);
  populated transcript (muted user bubble, bare assistant
  markdown + proof chip); thinking row mid-poll; destructive
  error + footer retry; mid-scroll transcript (jump button
  active, scroll-fade visible); Sheet open (desktop overlay +
  mobile drawer). Authenticated states via DEV-token shim +
  local vite; populated-outcome state needs local buyer-api or a
  written QA waiver (Plan 72 precedent).
- **Judgment:** upstream pattern fidelity (muted user / bare
  assistant / destructive error / gap-8 rhythm), proof-gold only
  on chips, zero solid-brand fill, focus order into Sheet/menu,
  no preflight casualties.

## 10. Sequencing, slices, risks, budgets

| Slice | Contents | ACCs | Deps/files |
|---|---|---|---|
| **P2-1** | Vendor `message`, `bubble`, `message-scroller`; `+@shadcn/react 0.3.1` exact; scroll-fade utility replication; scroller transcript (anchor/last-anchor/live-edge/jump button); variant-owned turn rebuild; delete follow-bottom + retired CSS; observer stubs | 108…114 | `ChatPanel.tsx`, `styles.css`, `index.css`, `ui/**`, `package.json`, tests |
| **P2-2** | Composer InputGroup graph (§3.6) | 116 | `ChatPanel.tsx` (sequential after P2-1), `ui/**`, tests |
| **P2-3** | Sheet + state lifting (§4.2); menu launcher or SheetTrigger per §5.3 tree; `AccountPanel` disposition | 115 | `App.tsx`, panel components, `UserWidget.tsx`, tests — **gated on §11.2 F1/F2 answers** |
| **S5c** (after P2) | Frontend WS; progress text into §3.5 slot; terminal pointer → existing poll | (Plan 67) | seam only |

MessageScroller belongs in **P2-1**: the turn Item boundary is the
same rebuild boundary — scroller-after-bubbles would rebuild the
transcript DOM twice. P2-2/P2-3 sequential (shared files, Plan 19).
S5c marshaled after P2 per fork agreement; seam §3.5 untouched by
poll code in all slices. Each slice: full gauntlet (cleaner →
architect → hardender → QA, reviewer ≠ author, raw gate output),
vitest + typecheck + build + secret grep; loop budget 2/cause.

**Risks:** (R1) jsdom observer mocks masking real scroller faults
— mitigated by ACC-113 browser probe as the geometry truth.
(R2) scroll-fade keyframes tree-shaken — dist-CSS grep evidence
pinned (§2.2). (R3) state-lifting regressions (settings load
effect deps, resetEpoch semantics) — `SettingsPanel.test`
assertions preserved verbatim through the hook split.
(R4) last-anchor on conversation switch before history resolves —
Provider keyed per conversation + first-non-empty application
(§2.1); QA probe covers switch-to-saved-thread.
(R5) duplication margin (~40 lines, §6) — deletions offset
additions; cleaner loop counted, threshold never renegotiated.

**Spec-slice gates:** docs-only; full `check.sh` not meaningful
(no code touched — stated, not fake-run). Evidence: this diff
(new branch, single file), Rev 1 duplication PASS 0.66% (same code
tree), QA completeness review pending.

## 11. Decisions

### 11.1 Answered by the human freeze (recorded §12)

Q-P2-1 ADOPT scroller (overrule); Q-P2-2/Q-P2-3 re-adjudicated in
§4/§5 under the adapt principle; Q-P2-4 variant-owned (overrule);
Q-P2-5 ACC freeze — done in §8 except ACC-115's contingency;
Q-P2-6 screenshots approved-as-reset (§9).

### 11.2 Second confirmation required (user-visible law beyond cosmetics) — CONFIRMED 2026-12-14 (see §12.3)

- **F1 — Sheet replaces the inline desktop side panel with a
  modal overlay drawer.** Chat becomes inert behind it, focus
  moves in/traps, desktop layout restructures (mobile already
  overlay — unchanged). *If declined:* §4 falls back; aside +
  mounted-hidden + Rev 1 ACC-115 stand; P2-3 shrinks to nothing.
- **F2 — UserWidget disclosure becomes an avatar-menu launcher.**
  One-click toggle → menu + item selection, focus-into-menu
  semantics, Escape/outside-click close; sole `Sair` relocates
  from side panel into the menu (singularity preserved);
  `aria-controls="side-panel"` retired. *If declined (F1
  confirmed):* §5.3 SheetTrigger disclosure fallback applies.

Nothing else in P2 awaits confirmation: scroller reader-place
change (ACC-113) and bubble visual redesign are already
freeze-confirmed by Q-P2-1/Q-P2-4 (§12).

## 12. Freeze record (human decisions, 2026-12-14)

Verbatim human substance relayed by the coordinator:

> Q-P2-1 MessageScroller ADOPT now — "consider their defaults as
> ours might be guesses, a lot feels wrong about current impl;
> look into shadcn examples, how they style things, we need
> standardizing". Q-P2-4 VARIANT-OWNED REDESIGN for bubbles.
> Freeze package principle: "use shadcn components; if they break
> something, adapt to them, don't distort their behavior — they
> are a lot more aligned and polished than we can hope to achieve
> by guesses."

Dispositions: Q-P2-1 adopted with upstream-standardized config
(§2 — Rev 1 §2.4 parity values 48px/no-anchor superseded by
upstream defaults 8px/anchor/last-anchor per the ruling);
Q-P2-4 adopted as §3 variant-owned mapping to the upstream
example; Q-P2-2/Q-P2-3 re-adjudicated under the same principle in
§4/§5 (adaptation on our side), with F1/F2 flagged for second
confirmation because they change user-visible interaction laws.

**Rev 1 claims withdrawn by this amendment:** (1) MessageScroller
rejection + parity-only adoption path; (2) ghost-variant bubble
parity construction (§3.2 Rev 1) — pixel parity is no longer an
obligation anywhere in P2 (§9 reset); (3) zero-new-npm-deps —
`@shadcn/react` 0.3.1 joins (peer re-verified); (4) mounted-hidden
as an unamended law — replaced by state-persistence (§7.1) if F1
confirms; (5) screenshot pixel-parity framing.

**Fallback ACC-115 (Rev 1 text, active only if F1 declined):**
"Given the user typed an unsaved settings value / When the side
panel is closed and reopened via the user widget / Then the
unsaved value is still present / And the widget keeps
aria-expanded and aria-controls=\"side-panel\" / And exactly one
\"Sair\" button exists, inside the side panel".

### 12.3 Freeze complete — F1/F2 second confirmations (2026-12-14)

The human confirmed both §11.2 flagged items (verbatim labels):

> F1 Sheet overlay ADOPTED (modal drawer desktop; state-persistence
> law via lifted state; ACC-115 as rewritten freezes). F2
> avatar-menu ADOPTED (DropdownMenu launcher; sole Sair in menu;
> aria-controls retired).

Consequences, effective 2026-12-14: **ACC-115 is
FROZEN-BY-HUMAN** as rewritten in §8 (written to
`features/011-shadcn-chat-surface.feature` from §8 verbatim, sole
edit: the scenario title's contingency marker dropped now that F1
confirms it); **P2-3 is unlocked** (Sheet + state lifting +
menu-as-launcher per §4/§5 as designed); the fallback texts above
(Rev 1 ACC-115, §5.3 tree) are retained as **historical record
only** — inactive unless a future human gate reopens them. Freeze
package COMPLETE: ACC-108…116 frozen (011 immutable after its
commit; any later change requires a new human freeze gate).

## Handoff

```
goal: Plan 78 amendment loop 1 — record human freeze (Q-P2-1 scroller ADOPT standardized upstream, Q-P2-4 variant-owned bubbles) and re-adjudicate Sheet/DropdownMenu under adapt-to-shadcn principle
acceptance: ACC-108…114 + ACC-116 FROZEN-BY-HUMAN 2026-12-14 as rewritten (§8); ACC-115 rewritten, contingent on §11.2 F1/F2 second confirmations; frozen ACC-001…090 zero-delta
diff: docs/plans/78-shadcn-p2-chat-spec.md only (branch docs/shadcn-p2-spec-adopt off main 5d161ee; new PR, never force-push merged docs/shadcn-p2-spec, never merge)
gates: docs-only amendment — check.sh not fake-run (no code touched); duplication evidence carried from Rev 1 PASS 0.66% (same code tree); QA completeness review pending
loops: 1 (freeze overrules this specifier's Q-P2-1/Q-P2-4 recommendations; recorded §12, 1 remaining per cause)
pending: freeze COMPLETE 2026-12-14 (§12.3: F1/F2 adopted, ACC-115 frozen, features/011 written from §8) → P2-1 (scroller+bubbles, +@shadcn/react) → P2-2 (composer) → P2-3 (Sheet/menu, unlocked) → S5c after P2 (seam §3.5)
risks: jsdom observer mocks vs ACC-113 browser-probe truth (R1) · scroll-fade keyframes dist-verification (R2) · settings hook-lift regression surface (R3) · duplication margin ~40 lines, cleaner-counted (R5)
headline: freeze adopted upstream as the standard — scroller owns scroll, variants own surfaces, ours adapts (lifted panel state, replicated scroll-fade, menu-as-launcher); only F1/F2 interaction-model changes await second confirmation
```
