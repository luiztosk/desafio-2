# 72 — shadcn chat options ranked: adoption without raising thresholds

> **Status: RESEARCH-ONLY. No install, no code changed by this document.**
> Human decision (2026-12-14, recorded §2): Plan 66 Q4 **REOPENED** —
> the human prefers shadcn polish; build the case properly. Plan 66 Q1
> (Anthropic `frontend-design` skill A/B pilot) **DEFERRED**.
> Authority: `AGENTS.md`; ADR 0005 (`docs/adr/0005-locked-agent-directives.md`
> — pinned deterministic gates are the only truth, frozen human
> acceptance before coding, author ≠ reviewer); Plan 66
> (`docs/plans/66-frontend-skills-gauntlet.md` — Q4 rejection rationale
> §3.1/§6.1/§7, pinning doctrine §1/§4.1); Plan 70
> (`docs/plans/70-visual-identity-brief.md` — decision record 1 frozen
> 2026-12-14: Q15=A `design/identity/tokens.css` direct consumption,
> **Q16=A hex + OKLCH `@supports` parity**); Plan 54
> (`docs/plans/54-frontend-reevaluation.md` — Gabriel Missio patterns
> §2, safe-markdown law §3.2, React/Tailwind churn rejection §2.3);
> Plan 63 (`docs/plans/63-async-chat-turns.md` — future async shape:
> 202 + poll, thinking bubble across polls §6.7).
> External sources fetched 2026-12-14 (URLs + dates in §8). Version
> numbers below are the fetched registry/package values at research
> time — candidate pins to re-verify at freeze, never `@latest`.

**Verdict one-liner: cherry-pick bare shadcn primitives now (Sheet /
Collapsible / DropdownMenu / Button-family, Radix flavor), borrow
AI-Elements *patterns* for chat composition while keeping
`AgentMarkdown` + commit chips as authored children, bump React 18.3.1
→ 19 in its own slice (human-approved 2026-12-14, Amplify-unaffected
per §2.1 evidence) to unlock MessageScroller/`@shadcn/react`, and run
the approved assistant-ui ExternalStore trial (P3) — all behind a
narrow jscpd exclusion for vendored `components/ui/**`, exact pins, and
a token-alias bridge that leaves Plan 70 `tokens.css` the single source.**

## 1. Current stack facts the ranking is measured against (verified in-tree)

| Fact | Evidence |
|---|---|
| React `18.3.1` + react-dom `18.3.1`, Vite `5.4.21`, vitest `2.1.9`, TypeScript `5.9.3` — every dep exact-pinned, no `^`/`~` anywhere | `apps/web/package.json` (read 2026-12-14); `apps/web/package-lock.json` committed |
| **No Tailwind today.** One hand-written `apps/web/src/styles.css` (902 lines), imported by `apps/web/src/main.tsx:4`; semantic tokens `:root` lines 6–43 (Plan 58 §D3, hex-canonical, sourced from `deck.css`) | `apps/web/src/styles.css`, `main.tsx` |
| Root `design/identity/tokens.css` **does not exist yet** (Plan 70 record-1 landing slice pending; `design/` absent in-tree) | glob 2026-12-14; Plan 70 §1.3/§4.2 |
| Custom `CollapsiblePanel.tsx` (45 lines; children stay *mounted* while collapsed — dirty form state survives, lines 1–3) and `UserWidget.tsx` (56 lines; header button toggling the side panel) — the two panel/menu surfaces a primitive swap would touch | `apps/web/src/components/{CollapsiblePanel,UserWidget}.tsx` |
| Mobile side panel is already a fixed overlay (`position: fixed; right: 0; height: 100dvh` under `@media (max-width: 900px)`) — i.e. hand-rolled Sheet semantics in CSS | `styles.css:869-882` |
| Chat-owned logic already exists and is behavior-pinned: follow-bottom scroll with 48px slack (`ChatPanel.tsx:206-232`), textarea autosize to 160px (`:193-204`), Enter-send/Shift+Enter, focus management, suggestion chips | `apps/web/src/components/ChatPanel.tsx` |
| `AgentMarkdown.tsx` (36 lines): `react-markdown` 9.0.3 + `remark-gfm` 4.0.1 exact pins, assistant text only, no `rehype-raw`, default `urlTransform`, links `rel="noopener noreferrer"`; user text stays plain (Plan 54 §3.2 law) | `apps/web/src/components/AgentMarkdown.tsx`; `package.json:17-18` |
| Commits/blocked render **verbatim** as chips/rows (`OutcomeEntries.tsx`, shared with the admin trace panel, ADR 0001: no client-side price/spend computation); `TurnOutcomeView.tsx` composes markdown + chips + clarification callout | `apps/web/src/components/{OutcomeEntries,TurnOutcomeView}.tsx` |
| Auth/network choke point: `apiClient.ts` is the *only* network module (token in memory, `Authorization: Bearer` iff non-empty, `ApiError` status mapping); `AuthScreen` + `lib/auth*.ts` own sign-in. Plan 54 slice C froze `apiClient.ts`/`types.ts` **byte-untouched** for UI slices | `apps/web/src/apiClient.ts`; Plan 54 §7 |
| Duplication gate: `npx --yes jscpd@4.0.5 apps packages benchmarks --min-tokens 50 --threshold 0.8` with `--ignore "**/node_modules/**" --ignore "**/dist/**"` — landed at 0.75% after Plan 64 (Plan 65), i.e. ~0.05pt headroom | `scripts/gates/duplication.sh` (the exact gates config file) |
| Other gates are Python-scoped (`complexity.sh` = radon/CRAP <10; `deps.sh` = import-linter ADR 0004) — vendored TS does not enter them; web truth stays vitest/typecheck/build | `scripts/gates/{complexity,deps,check}.sh` |
| Future async shape (Plan 63, unfrozen): `POST /chat/tasks` → 202, owner-only poll; frontend keeps the thinking bubble across polls, 401 mid-poll resumes after re-sign-in, terminal `failed` fails the turn | Plan 63 §6.2/§6.7 |

## 2. Decisions recorded (human, 2026-12-14)

| Plan 66 question | Human decision | Effect on this document |
|---|---|---|
| **Q4 — shadcn stack migration?** | **REOPENED.** *"human prefers shadcn polish; build the case properly"* | Plan 66 §3.1/§6.1 SKIP verdict for E4 is superseded as a *blanket* rejection. This plan re-derives the case option-by-option against the gates (§5 is the accommodation the rejection lacked). Plan 54 §2.3's "no React-19/Tailwind churn as a refresh" is **not** silently reversed — §6 keeps React 18.3.1 pinned and treats any React-19 bump as its own named decision (Q-D3, §7) |
| **Q1 — Anthropic `frontend-design` A/B pilot?** | **DEFERRED** | No skill pilot is scheduled by this plan. If/when it runs, Plan 70 tokens landing (already Q7=YES in Plan 66) plus this plan's token bridge (§5.3) are its input contract — skill output still maps to `tokens.css` semantic names only (Plan 66 §6.3 guardrails stand) |
| Plan 70 Q16 (already frozen) | **A — hex + OKLCH `@supports` parity from day one** | The token bridge in §5.3 is designed *for* parity: shadcn vars alias Plan 70 semantic vars, so the OKLCH flip flows through automatically; raw values never duplicated |

### 2.1 Decision record 2 (human, 2026-12-14 — answers to §7)

Human verbatim instruction: *"qd2 trial, qd3 prefer bumping to react 19,
even if you have to replace components, as long as it is compatible with
cognito (do we have an amplify requisite?); qd4 tailwind v4; qd5 accept;
other questions you can do the recommended path"* (2026-12-14).

| Q-id | Human answer | Effect |
|---|---|---|
| Q-D1 cherry-pick course | **Recommended path** (= approve P0→P1→P2) | §6 phases proceed as ranked; specifier freezes P0/P1 slice specs next |
| Q-D2 assistant-ui trial (P3) | **YES — trial approved** | P3 runs as a bounded trial judged by a pre-registered A/B rule (Plan 66 §6.2 shape), sequenced with Plan 63 (Q-D6); approval authorizes the *trial*, adoption still needs its pre-registered readout |
| Q-D3 React 19 bump | **YES — prefer bumping to React 19, even if components must be replaced, conditional on Cognito/Amplify compatibility** | See §2.1.1 evidence: **compatible, no Amplify requisite blocks it**. The bump becomes its own frozen slice *before* P2 MessageScroller adoption; hand-rolled components (CollapsiblePanel, UserWidget, ChatPanel scroll logic) may be **replaced** by primitives/patterns/scroller where behavior tests pin the frozen semantics (§6 P1/P2 amended) |
| Q-D4 Tailwind | **v4** (recommended) | §5.4 stands: `@tailwindcss/vite`, reject v3 PostCSS |
| Q-D5 icons | **Accept** (recommended) | `lucide-react` exact-pinned package inside vendored `ui/**`; Plan 70 vendored SVG subset for authored chrome |
| Q-D6 sequencing | **Recommended path** | P0+P1 now (transport-free); P2 chat rebuild after Plan 63 S4 polling freezes — one chat rebuild, not two |

#### 2.1.1 Q-D3 condition answered: Cognito/Amplify compatibility with React 19

**Question asked:** *"do we have an amplify requisite?"* — i.e. does our
Cognito sign-in stack impose a React version constraint that blocks
the bump? **Answer: no.** Evidence (fetched 2026-12-14):

| Package (installed pin) | How this app uses it | React peer constraint |
|---|---|---|
| `@aws-amplify/auth` **6.21.2** | Headless functions only: `signIn`, `confirmSignIn`, `fetchAuthSession`, `signOut` (`apps/web/src/lib/auth.ts:34-40`, mocked identically in `auth.test.ts`) | **None.** Fetched package metadata: `peerDependencies` = `@aws-amplify/core ^6.19.0` (+ optional react-native) — no `react` peer at all. The auth↔core coupling (`^6.19.0`) is React-independent and unchanged by the bump |
| `aws-amplify` **6.22.2** (umbrella) | `Amplify.configure` only (`auth.ts:92`) | **None.** No `peerDependencies` field in the fetched metadata |
| `@aws-amplify/ui-react` | **Not installed, not imported anywhere** (grep over `apps/web/src`: zero hits) | Irrelevant — and even its latest (6.15.8, fetched) allows `react ^19`, so it would not block either if ever adopted |

Rest of the bump surface (fetched peer ranges, 2026-12-14): `react-markdown`
9.0.3 peer `react >=18` ✅; `@testing-library/react` 16.1.0 peer
`^18.0.0 ‖ ^19.0.0` ✅; `@vitejs/plugin-react` 4.7.0 peers only on `vite`
✅; `vitest` 2.1.9 declares no react peer ✅. Only
`@types/react`/`@types/react-dom` must move 18→19 (exact pin,
re-verified at freeze; upstream radix-ui/assistant-ui already develop
against @types/react 19.3.x).

Honest boundary (peer ranges ≠ runtime proof): the bump slice must
still *prove* green — full vitest suite under jsdom on React 19,
`tsc --noEmit` with types-19, `vite build`, plus a grep confirming no
React-19-removed APIs are in use (main.tsx already uses
`createRoot`, never legacy render/string refs). Live Cognito sign-in
against the deployed pool stays a human-authorized post-deploy smoke
(Plan 63 §7 precedent), never a gate; the mocked auth suites are the
gate-shaped evidence. With that proof obligation recorded, the Q-D3
condition is satisfied on current evidence and `@shadcn/react`
(peer `react >=19`) becomes installable — MessageScroller moves from
blocked (§3.2) to P2-eligible.

## 3. The five options, evidence-based (fetched 2026-12-14)

> **Convergence correction to the brief's premise:** options (2) and (3)
> are no longer separate products upstream. Vercel's AI Elements at
> `elements.ai-sdk.dev` have been **migrated into shadcn/ui** as
> "AI Elements" patterns at `ui.shadcn.com/docs/ai-elements`
> ("Each one is a composition of shadcn/ui components that you copy
> into your project. There is no package to install. The code is
> yours" — fetched 2026-12-14). Legacy `elements.ai-sdk.dev` files
> (`conversation.tsx`, `message.tsx`, `prompt-input.tsx`, `task.tsx`,
> `tool.tsx`…) keep working in projects that copied them, and the
> migration map replaces them one-for-one (`conversation` → Chat /
> MessageScroller, `task`/`tool` → Trace-based patterns). §3.2 and
> §3.3 therefore evaluate *one converged upstream* from both angles
> the brief named. Vendoring legacy elements files would be adopting
> a superseded copy with no upstream future — recorded, not ranked.

### 3.1 Option 1 — assistant-ui (primitives + runtime, shadcn-based)

What it is (official docs, fetched 2026-12-14): a React chat library
with a **runtime** state machine (`AssistantRuntimeProvider` owns
messages, composer, run status, branching) and headless primitives
(`ThreadPrimitive`, `ComposerPrimitive`, `MessagePrimitive`…), plus
shadcn-registry element components (`Thread`, `ThreadList`, markdown,
tool-fallback, reasoning…) copied into `components/assistant-ui/`.
Two runtime cores matter here: `LocalRuntime` (library keeps state;
you supply one `run` adapter) and **`ExternalStoreRuntime`** (your
store keeps state; adapter supplies `messages`, `convertMessage`,
`onNew`/`onEdit`/`onReload`/`onCancel` handlers — capability-based:
missing handler = missing feature).

| Axis | Evidence |
|---|---|
| Stack reqs | `@assistant-ui/react` **0.15.40** (fetched `package.json`): peer `react ^18 ‖ ^19` ✅ **React 18.3.1 compatible** (upstream even ships a `test:peer-react18` script). Runtime deps are heavy: `radix-ui`, `zustand`, `zod`, `assistant-stream`, `@assistant-ui/core/store/tap`, `react-textarea-autosize`, `assistant-cloud`… The registry elements also assume a shadcn project (Tailwind + `components/ui` primitives: button/skeleton/dialog/tooltip/avatar/textarea/input per the manual-install page) and come in **two flavors**: Radix (existing projects) and Base UI (`base-*` styles receive Base-UI-flavored components; `npx shadcn init` now defaults to Base UI) — flavor must be pinned at init or components won't compile against our `ui/` |
| Bundle / duplication footprint | Largest of the five. The manual-install page lists **21 copied files** under `components/assistant-ui/elements/**` + hooks/utils for thread/thread-list alone (thread, thread-list, attachment×3, tooltip-icon-button, file, media-player, surfaces, markdown-text, reasoning×3, tool-fallback, tool-group, follow-up-suggestions, image, href, collapsible-root, hooks…), *plus* the npm runtime tree. Copied-source lines are in the low thousands before our adapters — zero chance under `<0.8%` without the §5.1 exclusion, and the exclusion must cover `components/assistant-ui/**` |
| Token model fit | Elements are styled with shadcn semantic utilities (`bg-background`, `text-foreground`…), so the §5.3 alias bridge works unchanged. No OKLCH-specific coupling: utilities resolve through whatever `--background` etc. alias to |
| Markdown / tool extensibility | ⚠️ Collision by default: assistant-ui ships its **own** `markdown-text` element (and generative-UI vocabulary with a markdown renderer). Our law (keep `AgentMarkdown`: react-markdown, no `rehype-raw`, user text plain — Plan 54 §3.2) survives **only if** the assistant message renderer is overridden to mount `TurnOutcomeView` (markdown + verbatim commit/blocked chips) as the message content. Tool-call *parts* (`tool-call`/`data-*` content parts, `onAddToolResult`) do not naturally model our sync outcome: commits are settled purchases rendered verbatim, not model tool calls awaiting results. Mapping them onto tool parts would be a semantic rewrite of ADR 0001 surface — don't; map a turn to text + custom parts and render chips in the overridden renderer |
| Async-poll / WS readiness | **Best of the five for Plan 63.** `ExternalStoreRuntime.onNew` is exactly "append user message → set running → await backend → append assistant": the Plan 63 poll loop (POST 202 → poll `queued|running` → completed/failed) lives inside `onNew`/`onResume`, `isRunning` drives the thinking bubble, 401-mid-poll = throw → existing session-expired path, resume-after-re-login = re-run with the in-memory task id. Streaming (`for await` chunk mutation) and WS/SSE transports are first-class docs patterns. `LocalRuntime` would *replace* App-owned conversation state — rejected for this repo; ExternalStore keeps `apiClient`/App as the single owner |
| License / maintenance / pinning | MIT (`LICENSE` fetched verbatim, © AgentbaseAI). Actively maintained (0.15.x line, AI SDK v7 docs). Pinning: npm deps exact-pinnable ✅; copied elements are fetched live from `r.assistant-ui.com/{name}.json` — pinnable only by vendoring a snapshot + recording registry URL/date/CLI version (§5.2), never by re-adding `@latest`-ish names at build time |

### 3.2 Option 2 — Vercel AI Elements (Message / Conversation / PromptInput / Task / Tool patterns)

What it is (fetched 2026-12-14, now at `ui.shadcn.com/docs/ai-elements`):
copy-paste **patterns**, not a package — Chat (= MessageScroller +
Message + Bubble + InputGroup), Message (Bubble + footer actions),
PromptInput (InputGroup + textarea + attach/send), Task and Tool
(both built on the `Trace` component with per-step collapsibles),
Reasoning, Suggestion, Queue, Plan, Confirmation, etc. The chatbot
template upstream is Next.js + AI SDK — a reference, not our stack.

| Axis | Evidence |
|---|---|
| Stack reqs | Requires the shadcn substrate (Tailwind + `components/ui`). **Hard blocker inside the Chat pattern:** `MessageScroller`'s behavior lives in the **`@shadcn/react` package (0.3.1 fetched): peer `react >=19`** — incompatible with our pinned 18.3.1. The styled `message-scroller` registry item depends on `cn` + `@shadcn/react` + a `button` registry dep (fetched registry JSON). Message/Bubble/PromptInput/Trace patterns themselves are Radix-flavored compositions and carry no such peer (radix-ui 1.8.4 peer is `^16.8 ‖ ^17 ‖ ^18 ‖ ^19` ✅) |
| Bundle / duplication footprint | Small per pattern (compositions of already-vendored primitives; the pattern code is written by us against `ui/` parts, docs give usage sketches, not a 20-file dump). MessageScroller wrapper ≈110 lines copied + the external `@shadcn/react` behavior package (not copied source, but an npm dep we cannot install on React 18) |
| Token model fit | Same shadcn semantic utilities → §5.3 bridge applies. Trace/Code-Block patterns additionally want a code-block component we don't otherwise need (our markdown renders code via `.bubble-markdown pre` CSS today) |
| Markdown / tool extensibility | Message pattern's reply slot is children-based ("The reply streams as markdown. Render it with **Streamdown**…" upstream) — ⚠️ Streamdown is a *different* streaming-markdown parser than our frozen `AgentMarkdown`. Substituting it re-opens Plan 54 §3.2 (safe-by-default AST rendering, no raw HTML) and needs its own security review; keeping `AgentMarkdown` as the child is trivially possible since patterns are compositions we write. Tool/Task patterns model **agent steps** (command ran, file read, approval) — our commits/blocked are not agent steps; forcing them into Trace lines mistranslates the ADR 0001 verbatim-chip surface. Borrow Trace *styling* for a future streaming-step surface (Plan 63 terminal states) if ever; do not re-skin chips as tool calls |
| Async-poll / WS readiness | No runtime: our Plan 63 poll loop stays ours (which is fine — §3.5). MessageScroller's follow-live-edge/anchor behaviors are designed for streaming replies; with a poll loop the "stream" is discrete state transitions (`queued→running→completed` swap the bubble content wholesale), so most scroller value (token-by-token follow) doesn't apply until/unless a real stream exists — reinforcing deferral |
| License / maintenance / pinning | MIT (shadcn-ui/ui). Patterns are docs pages — pinning = the snapshot date + registry item names recorded per §5.2. Maintenance risk is upstream *pattern drift* (elements.ai-sdk.dev → ui.shadcn.com migration just happened); vendored copies insulate us, at the cost of owning them |

### 3.3 Option 3 — official shadcn registry chat-adjacent components/blocks

What exists upstream today (fetched component index 2026-12-14):
`message`, `bubble`, `message-scroller`, `input-group`, `attachment`,
`trace`, `code-block`, `marker`, `questionnaire` components — plus the
AI-Elements patterns built on them (§3.2). The **blocks** catalog
(dashboard/sidebar/login/signup…) contains **no chat block**; the
sidebar blocks are admin-shell shapes, not conversation surfaces.

| Axis | Evidence |
|---|---|
| Stack reqs | Tailwind v4 (current registry `new-york-v4` style; `components.json` leaves `tailwind.config` blank for v4) + unified `radix-ui` package (fetched button/dialog registry JSON: dependencies `cn`, `radix-ui` — the per-primitive `@radix-ui/react-*` packages are superseded by the unified package per the CLI `migrate radix` docs). MessageScroller inherits the `@shadcn/react` React ≥19 peer (§3.2) |
| Bundle / duplication footprint | Per-item small: `button.tsx` ≈60 copied lines, `dialog.tsx` ≈150 (counted from fetched registry JSON); `message`/`bubble` are similar-scale wrappers. Each item also pulls `registryDependencies` (e.g. message-scroller → button) — vendor graph must be recorded (§5.2), not discovered at add-time |
| Token model fit | `bg-background text-foreground`, `--radius` derived scale (`calc(var(--radius) * 0.6)`…) — bridgeable per §5.3, with one named collision to resolve in the slice spec: shadcn's derived `--radius-sm/md/lg` names overlap our Plan 58 `--radius-sm/md/card/panel/bubble` ladder with *different* values. §5.3 maps explicitly instead of copying the derived scale |
| Markdown / tool extensibility | Message/Bubble are pure layout shells (children) — `AgentMarkdown` and `OutcomeEntries` chips mount unchanged inside them ✅. This is the cleanest markdown story of the five |
| Async-poll / WS readiness | None built in (presentational). Compatible with any transport because it owns none |
| License / maintenance / pinning | MIT; registry items are live JSON at `ui.shadcn.com/r/styles/{style}/{name}.json` — pin by snapshot (§5.2). `components.json` fields `style`, `tailwind.baseColor`, `tailwind.cssVariables` are **immutable after init** (official docs) — the init decision is a one-way door to freeze deliberately |

### 3.4 Option 4 — community registries (21st.dev, Magic UI-style blocks)

What exists (fetched 2026-12-14): 21st.dev lists an "AI Chats" category
(**248** community components — e.g. chat inputs, message loading,
streaming text, tool-call sections) plus thousands of marketing/UI
blocks; Magic UI is a copy-paste collection "geared towards creating
landing pages and user-facing marketing materials" (its component list
has no chat runtime/primitives; its AI-agent surface is a **paid Pro
template**, $199 one-time, fetched 2026-12-14).

| Axis | Evidence |
|---|---|
| Stack reqs | Unknown per item: community publishes assume their author's stack (mostly Next.js + Tailwind v4 + shadcn) with per-item variance; no registry-wide peer contract to verify against React 18.3.1/Vite 5.4.21 without reading every item's source |
| Bundle / duplication footprint | Unbounded and unaudited per item; typical chat-block copies drag in animation deps (`motion` etc.) a security/demo SPA doesn't need |
| Token model fit | Assumes upstream OKLCH semantic vars; would need the same §5.3 aliasing *plus* per-item class archaeology |
| Markdown / tool extensibility | Demo-grade: streaming-text/typing effects often bypass safe-markdown discipline (raw HTML/text sinks) — each item is a fresh Plan 54 §3.2 audit |
| Async-poll / WS readiness | Generally none (visual components); a poll loop would still be ours |
| License / maintenance / pinning | ⚠️ **The disqualifier.** Per-author licenses/maintenance vary; views/install counts are discovery signals, not vetting (Plan 66 §2.2 flag applies verbatim). No version-pinned artifact story: a 21st item is a living page, Magic UI Pro is a paid template license. Nothing here can be gate evidence |

### 3.5 Option 5 — bare shadcn primitives assembled manually (Sheet / Dialog / Menu / ScrollArea / Input / Button)

What it is: vendor only the Radix-flavored primitives we have named
surfaces for — `sheet` (mobile side panel), `collapsible` (panel
bodies), `dropdown-menu` (UserWidget menu), `scroll-area` (transcript
scrollbar), `button`/`input`/`textarea`/`badge`/`avatar`/`separator`/
`label` — and compose them with our existing `ChatPanel` logic
(follow-bottom, autosize, focus) untouched.

| Axis | Evidence |
|---|---|
| Stack reqs | Tailwind v4 + unified `radix-ui` 1.8.4 (peer `^18 ‖ ^19` ✅) + `cn` + `class-variance-authority` + `lucide-react` (fetched registry deps for button/dialog; lucide also matches Plan 70 Q9=A vendored-SVG direction — note Plan 70 chose a vendored Lucide *subset* in `design/identity/assets/`, so icons may come from there for app chrome, lucide-react package only where vendored `ui/` files import icons, e.g. dialog close `XIcon`, message-scroller `ArrowDownIcon`) |
| Bundle / duplication footprint | Smallest controllable: button ≈60 lines, dialog ≈150 (fetched); sheet/dialog-family similar. We choose the vendor list slice by slice; nothing arrives uninvited |
| Token model fit | §5.3 bridge as-is. ⚠️ Named semantics to preserve: `CollapsiblePanel` keeps children **mounted** while collapsed (dirty state law, `CollapsiblePanel.tsx:1-3` + test). Radix `Collapsible` content unmounts by default (`forceMount` exists on some primitives; Trace's collapsible exposes `keepMounted` upstream) — the swap must pin mounted-while-collapsed with the existing test or keep our wrapper around the primitive. Mobile `Sheet` replaces the CSS-overlay panel (`styles.css:869-882`) — focus-trap/Escape/outside-click come free, which is the polish the human asked for |
| Markdown / tool extensibility | Neutral-positive: primitives don't touch message rendering. `AgentMarkdown`, chips, `TurnOutcomeView` stay byte-identical |
| Async-poll / WS readiness | Neutral: poll loop (Plan 63) is ours regardless; `ScrollArea` only restyles the transcript scrollbar (follow logic stays in `ChatPanel` — do **not** swap in MessageScroller semantics under the primitive banner) |
| License / maintenance / pinning | MIT; per-item registry JSON snapshot-pinnable (§5.2); unified `radix-ui` exact-pinnable ✅ |

## 4. Comparison matrix

| Axis | 1 assistant-ui | 2 AI Elements patterns | 3 Official registry chat parts | 4 Community | 5 Bare primitives |
|---|---|---|---|---|---|
| React 18.3.1 | ✅ peer `^18‖^19` | ⚠️ patterns ✅ / MessageScroller ❌ (`@shadcn/react` ≥19) | ⚠️ same scroller blocker; rest ✅ | ❓ per-item unknown | ✅ `radix-ui` peer `^18‖^19` |
| Tailwind needed | v4 (elements assume shadcn substrate) | v4 | v4 (`new-york-v4`) | usually v4/Next | v4 |
| Copied-source footprint | 21+ files, low-thousands lines | small compositions | ≈60–150 lines/item | unbounded | ≈60–150 lines/item, our choice |
| Duplication-gate strategy | exclude `assistant-ui/**` | exclude `ui/**` only | exclude `ui/**` | n/a (not vendored) | exclude `ui/**` |
| `AgentMarkdown` survives | only via renderer override (own markdown-text by default) | ✅ as Message child (decline Streamdown) | ✅ children shells | ❓ per-item audit | ✅ untouched |
| Commit chips verbatim | only via renderer override | ✅ children (decline Trace re-skin) | ✅ children | ❓ | ✅ untouched |
| Plan 63 poll fit | ✅✅ ExternalStore `onNew`/`isRunning` | ✅ loop stays ours | ✅ loop stays ours | ✅ loop stays ours | ✅ loop stays ours |
| Streaming future | ✅ first-class | ✅ scroller (React 19-gated) | ⚠️ scroller gated | ❓ | ❓ manual |
| License/pin story | MIT; snapshot-pin copies | MIT; snapshot-pin | MIT; snapshot-pin | ❌ per-author/paid | MIT; snapshot-pin |
| **Rank (this stack)** | **2** | **3** (patterns, minus scroller) | **3** (same converged upstream) | **5 — inspiration only** | **1** |

Ranking rationale in one paragraph: rank decides *adoption order on
React 18.3.1*, not upstream quality. Primitives (5) win because every
item is React-18-safe, small, and maps to a surface we already own.
Assistant-ui (1) ranks second because it is the only option whose
runtime genuinely fits Plan 63 — but it is a behavior adoption (state
machine + 21 files + dep tree), not a styling one, so it enters as its
own frozen slice, not as polish. AI Elements / official chat parts
(2)+(3) rank third as a converged borrow-source: Message/Bubble/
PromptInput *compositions* are good and children-shaped, while their
flagship Chat pattern is blocked by the React ≥19 scroller peer.
Community (4) is never vendored source on this repo's evidence rules.

## 5. Gate accommodation design (core deliverable — adopt without raising thresholds)

No threshold anywhere changes: duplication stays `<0.8%` /
`--min-tokens 50`, CRAP ceiling stays `<10`, exact-pin policy stays,
frozen acceptance still precedes code (ADR 0005 §§2–3). What changes
is *where vendored bytes live* and *how they are pinned* — the same
doctrine Plan 66 §1 applied to skills (vendored pin adoptable, runtime
latest rejected), applied to component source.

### 5.1 Duplication exclusion for vendored components (mechanism found)

Exact file: **`scripts/gates/duplication.sh`** (read 2026-12-14). The
mechanism already in use is repeated `--ignore "<glob>"` flags
(`**/node_modules/**`, `**/dist/**`) on the pinned `jscpd@4.0.5`
invocation. Accommodation = add narrow ignore globs for the vendored
roots only:

```bash
# scripts/gates/duplication.sh (proposed diff — slice-scoped, threshold untouched)
npx --yes jscpd@4.0.5 apps packages benchmarks \
  --min-tokens 50 --threshold 0.8 --reporters console \
  --ignore "**/node_modules/**" --ignore "**/dist/**" \
  --ignore "**/apps/web/src/components/ui/**"
# + if/when adopted, likewise:
#   --ignore "**/apps/web/src/components/assistant-ui/**"
```

Rules that keep this honest (freeze with the first adopting slice):

1. **Threshold and `--min-tokens` do not move.** Authored code
   (`ChatPanel`, wrappers, adapters) stays fully gated at `<0.8%`
   (Plan 65 margin: 0.75% — wrappers must be written lean; the cleaner
   loop exists for exactly this, Plan 64 precedent).
2. **Exclusion is path-narrow**, scoped to the vendored roots above —
   never `apps/**`, never a backup copy of authored code under `ui/`.
   An architect-role check (ADR 0004 direction) verifies `ui/**`
   contains only vendored files + their recorded provenance (§5.2);
   a hand-written component placed there to dodge the gate is a
   finding, not a loophole.
3. **Only duplication is excluded.** Vendored files still typecheck
   (`tsc --noEmit`), build (`vite build`), and run under vitest where
   imported; authored *wrappers* around them carry the behavior tests
   (mounted-while-collapsed, menu aria, sheet focus — §6 phases).
   Python gates (`complexity.sh`, `deps.sh`) never scanned TS and
   still don't.
4. Artifact hygiene unchanged: `node_modules`/`dist` removed before
   gate runs (Plan 58 §D7), or jscpd reads build output.

### 5.2 Dependency pinning policy (exact versions, pinned CLI, no `@latest`)

1. **CLI pinned as a devDependency, invoked locally.** Add exact-pin
   `"shadcn": "4.24.1"` (fetched `packages/shadcn/package.json`
   version, MIT) to `apps/web/package.json` devDependencies and run
   `npx shadcn@4.24.1 …` / the local bin — **never** the upstream
   docs' `shadcn@latest`, never the MCP server (`npx shadcn@latest
   mcp` is the `@latest`-by-design path Plan 66 §2.2/E4 rejected under
   ADR 0005 §2; no MCP entry lands in `.kilo/` config). Upgrading the
   CLI = an explicit pin-bump diff, reviewed like a lockfile change.
2. **Every added npm dep exact-pinned** (repo law, `package.json`
   today): candidates at research time — `radix-ui` `1.8.4`, `cn`,
   `class-variance-authority`, `lucide-react`, `tailwindcss` +
   `@tailwindcss/vite` (see §5.4) — each re-verified at freeze (exact
   current version + peer ranges recorded in the slice plan), then
   committed in `apps/web/package-lock.json`. No `^` ranges even
   where upstream docs print them (assistant-ui's manual page shows
   `@assistant-ui/react@^0.15.40` — we would pin `0.15.40`).
3. **`components.json` is a frozen config artifact.** Created once by
   `shadcn init` with: `style` (Radix flavor — `new-york-v4` family,
   explicitly *not* a `base-*` Base-UI style, so assistant-ui/registry
   items compile against Radix `ui/`), `tailwind.baseColor` (value
   irrelevant once §5.3 aliases win — pick `neutral` and say so),
   `tailwind.cssVariables: true`, aliases (`@/components/ui` etc. +
   tsconfig `@/*` paths, Vite resolve alias), `rsc: false` (Vite SPA,
   no RSC). Remember: `style`/`baseColor`/`cssVariables` are
   **immutable after init** upstream — changing them means delete +
   re-vendor, which is why this init is its own frozen slice (§6 P1).
4. **Vendored snapshot provenance.** Each adopting slice records, in
   its plan doc: registry item name(s) + full registry URL
   (`https://ui.shadcn.com/r/styles/new-york-v4/{name}.json`) +
   CLI version + fetch date + the `registryDependencies` graph
   (e.g. dialog → button). Re-vendoring/upgrading = diff against the
   snapshot, reviewed like Plan 66's skill vendor-update. The copied
   files are ours thereafter (shadcn model: "The code is yours").

### 5.3 Token bridge (Plan 70 `tokens.css` remains the single source)

Prerequisite fact: `design/identity/tokens.css` does not exist yet
(§1) — the Plan 70 landing slice (Q15=A direct consumption) lands
first, and this bridge is built on its semantic names
(`--surface-ground`, `--text-primary`, `--accent-brand`, `--proof`,
`--border-hairline/strong`, `--danger`, bubble/avatar surfaces,
`--font-*`, `--space-*`, `--radius-*`…). The bridge adds **aliases
only — zero raw hex/oklch outside `tokens.css`** (Plan 70 §4.2
anti-drift grep extends to `components/ui/**` trivially: vendored
files contain utilities, never literals).

New file `apps/web/src/index.css`, imported in `main.tsx` **after**
tokens, **before** `styles.css`:

```css
/* apps/web/src/index.css — shadcn token bridge (Plan 72 §5.3).
   Aliases ONLY: raw hex/oklch live solely in
   design/identity/tokens.css (Plan 70 Q15=A/Q16=A). */
@import "tailwindcss";
@import "shadcn/tailwind.css";        /* eject-able later (CLI eject) */

@theme inline {
  --color-background: var(--background);
  --color-foreground: var(--foreground);
  --color-card: var(--card);
  --color-card-foreground: var(--card-foreground);
  --color-popover: var(--popover);
  --color-popover-foreground: var(--popover-foreground);
  --color-primary: var(--primary);
  --color-primary-foreground: var(--primary-foreground);
  --color-secondary: var(--secondary);
  --color-secondary-foreground: var(--secondary-foreground);
  --color-muted: var(--muted);
  --color-muted-foreground: var(--muted-foreground);
  --color-accent: var(--accent);
  --color-accent-foreground: var(--accent-foreground);
  --color-destructive: var(--destructive);
  --color-border: var(--border);
  --color-input: var(--input);
  --color-ring: var(--ring);
  --color-sidebar: var(--sidebar);
  --color-sidebar-foreground: var(--sidebar-foreground);
  --color-sidebar-primary: var(--sidebar-primary);
  --color-sidebar-primary-foreground: var(--sidebar-primary-foreground);
  --color-sidebar-accent: var(--sidebar-accent);
  --color-sidebar-accent-foreground: var(--sidebar-accent-foreground);
  --color-sidebar-border: var(--sidebar-border);
  --color-sidebar-ring: var(--sidebar-ring);
}

:root {
  --background: var(--surface-ground);
  --foreground: var(--text-primary);
  --card: var(--surface-card);
  --card-foreground: var(--text-primary);
  --popover: var(--surface-ground-2);
  --popover-foreground: var(--text-primary);
  --primary: var(--accent-brand);          /* #0052ff graphic-only stays graphic-only */
  --primary-foreground: var(--text-on-brand);
  --secondary: var(--surface-card);
  --secondary-foreground: var(--text-primary);
  --muted: var(--surface-card);
  --muted-foreground: var(--text-muted);
  --accent: var(--bubble-user-surface);
  --accent-foreground: var(--text-primary);
  --destructive: var(--danger);
  --border: var(--border-hairline);
  --input: var(--border-strong);
  --ring: var(--accent-text);              /* AAA focus ring, Plan 58 */
  --sidebar: var(--surface-ground-2);
  --sidebar-foreground: var(--text-primary);
  --sidebar-primary: var(--accent-brand);
  --sidebar-primary-foreground: var(--text-on-brand);
  --sidebar-accent: var(--bubble-user-surface);
  --sidebar-accent-foreground: var(--text-primary);
  --sidebar-border: var(--border-hairline);
  --sidebar-ring: var(--accent-text);
  --radius: var(--radius-md);              /* 12px web ladder anchor (Plan 70 Q8=A) */
}
```

Mapping notes frozen with the bridge slice (not silently inherited):

- **OKLCH parity (Q16=A) flows through free:** `tokens.css` defines
  hex first + OKLCH under `@supports`; aliases reference semantic
  names, so both layers flip together. Deck/print are untouched
  (deck consumes `tokens.css` directly, never this bridge).
- **Proof gold has no shadcn slot** — and must not gain one by
  `(warning)` aliasing. Gold = settled-proof semantics only (Plan 70
  Q3=A): commit-chip borders keep `var(--proof)` in `styles.css`.
  If a vendored component wants a warning color, that is a Plan 70
  token proposal + contrast recompute, not a bridge invention.
- **Radius collision:** do *not* copy shadcn's derived
  `--radius-sm/md/lg/xl… = calc(var(--radius) * k)` scale over our
  names. The bridge sets only `--radius` (anchored to our `--radius-md`);
  any derived token a vendored file needs is mapped explicitly in
  `@theme inline` to our ladder values in the slice spec.
- **No `.dark` class machinery:** dark-primary is the only theme
  (Plan 70 Q4=A); `:root` aliases above *are* the dark values.
  `@custom-variant dark` is omitted unless a vendored file's
  `dark:` utilities are deliberately adopted (recorded either way).
- **Contrast re-verification:** every aliased pair that becomes
  text-bearing (e.g. `--muted-foreground` on `--muted`) gets its
  WCAG ratio recomputed at freeze from `tokens.css` values (Plan 70
  header-comment discipline); pairs already AAA in Plan 70 §1.1
  carry over, new stacks (popover-over-card) do not inherit by fiat.

### 5.4 Tailwind integration point for Vite (v4 plugin, not v3 PostCSS)

Decision: **Tailwind v4 via `@tailwindcss/vite`** — the current
upstream path (shadcn Vite docs fetched 2026-12-14: `pnpm add
tailwindcss @tailwindcss/vite`, `@import "tailwindcss"`, plugin in
`vite.config.ts`).

| | v4 `@tailwindcss/vite` (recommended) | v3 PostCSS (rejected for new adoption) |
|---|---|---|
| Wiring | One plugin line in existing `vite.config.ts` (`plugins: [react(), tailwindcss(), productionCsp()]` — the CSP plugin stays untouched); `@import` in the new `index.css`; `components.json` leaves `tailwind.config` blank | `postcss.config` + `tailwind.config.js/ts` + autoprefixer; `components.json` points at the config file |
| Version fit today | `@tailwindcss/vite` **4.3.5** (fetched): peer `vite ^5.2.0 ‖ ^6 ‖ ^7 ‖ ^8` ✅ our **5.4.21** qualifies with no Vite bump; `tailwindcss` 4.3.5 exact-pin candidate | v3 is legacy for new presets: current registry items target v4 (`new-york-v4`, `@theme inline` tokens, `shadcn/tailwind.css` utilities like `data-open:`) — v3 would fight every vendored file |
| Build implications | Tailwind scans sources at build; preflight (CSS reset) enters the bundle — **the one real collision risk** with hand-written `styles.css` (margins/ornaments it resets). Mitigations frozen in P1: import order tokens → tailwind → `styles.css` (authored CSS last/wins where specific), screenshot evidence bundle (Plan 66 §5, human-judged, non-gating) before/after, and any preflight casualty is a recorded fix in the same slice — never a silent restyle. Dev HMR/CSP plugin unaffected (`style-src 'self' 'unsafe-inline'` already in the production meta CSP, `vite.config.ts:24-25`; verify utilities inject no inline `<style>` at runtime in prod mode — Vite plugin emits a static stylesheet, which is the point) | Extra config surface (postcss/autoprefixer versions to pin) for zero upstream-current benefit |

No Vite upgrade is required by any option in §3 except the deferred
MessageScroller/React-19 path. `vite.config.ts` diff in P1 is the
plugin line + the `@` resolve alias (shadcn convention; tsconfig
`paths` in both `tsconfig.json` and the app config, per upstream Vite
docs) — the `/buyer-api` proxy and production-CSP plugin lines are
byte-untouched.

### 5.5 Auth choke-point safety (component swaps cannot bypass it)

Frozen rules for every adopting slice (architect verifies; grep-shaped):

1. `apps/web/src/apiClient.ts`, `apps/web/src/lib/auth*.ts`,
   `apps/web/src/lib/id-token.ts`, and `app-config.ts` are
   **byte-untouched** by component adoption (Plan 54 §7 precedent).
   Vendored `ui/**` files import only `radix-ui`/`cn`/`cva`/
   `lucide-react`/tokens — a `fetch(` or `Authorization` string under
   `components/ui/**` fails review on sight.
2. Data still flows **only** through callbacks the app already owns:
   composer submit → `ChatPanel.props.onSend` → `App` →
   `sendChatMessage(token, …)` (`apiClient.ts:122-131`). If
   assistant-ui is ever adopted (§6 P3 gate), its runtime adapter
   receives that same callback (`onNew` → existing `onSend` path) —
   the runtime never sees the token, never fetches directly
   (ExternalStoreRuntime contract, §3.1).
3. `AuthScreen` is **not** restyled by a login block or Dialog swap in
   any phase here (shadcn login blocks exist upstream — deliberately
   unused: Plan 55 auth semantics + pt-BR frozen copy + challenge
   routing are behavior, not chrome). Dialog/Sheet, if adopted, serve
   panels/menus only.
4. User text stays plain React children; assistant text stays behind
   `AgentMarkdown` (no Streamdown, no community streaming-text sinks)
   — Plan 54 §3.2 law survives every option in §3 by construction or
   by the named override.
5. Dependency-direction evidence per slice: import list of every new
   authored file shown in the handoff (diff + raw gate output to
   reviewers, ADR 0005 §4 — never the coder's summary).

## 6. Ranked recommendation + phased migration

**Recommendation: cherry-pick primitives (Option 5) now; borrow
Option 2/3 patterns (incl. MessageScroller after the approved React 19
bump, P1.5); run the approved assistant-ui trial (Option 1, Q-D2)
tied to Plan 63; never vendor Option 4 — per decision record 2 (§2.1).**
Not adopt-full (the Chat/MessageScroller flagship is React-19-gated
and Streamdown-coupled; assistant-ui-full drags a second markdown
system and a state-machine migration into a polish budget), not
patterns-only (primitives are the actual polish — focus traps,
Escape handling, menu keyboarding — that hand-rolled CSS/JSX gets
wrong at the margins).

| Phase | Scope | Gate/accommodation delivered | Effort (coder slices) |
|---|---|---|---|
| **P0 — Token bridge** (after Plan 70 landing) | Land `design/identity/tokens.css` (Plan 70 slice, Q15=A) → add `apps/web/src/index.css` alias bridge (§5.3) + Tailwind v4 plugin wiring (§5.4), **zero component swaps**, zero visual delta claim checked by screenshot evidence | Duplication ignore added (empty `ui/` yet — harmless); pins: `tailwindcss`, `@tailwindcss/vite` exact; contrast pairs for new stacks recorded | 0.5–1 d |
| **P1 — Primitives for panels/menus** | `shadcn init` frozen config (§5.2: Radix flavor, cssVariables, aliases) → vendor `button`, `sheet`, `collapsible`, `dropdown-menu`, `input`, `textarea`, `label`, `badge`, `separator`, `avatar`, `scroll-area` (final list frozen per slice) → swap: mobile side panel → `Sheet`; `CollapsiblePanel` → primitive (**replacement authorized Q-D3** — mounted-while-collapsed law now pinned by test against the primitive, or keep wrapper if `forceMount`-style semantics can't honor it); `UserWidget` → `DropdownMenu` trigger (identity button semantics + `aria-expanded/controls` preserved). `AuthScreen`, `apiClient`, chat bubbles untouched | Provenance record per item (§5.2.4); authored wrappers carry vitest (focus return, Escape close, dirty-state survival, aria); cleaner pass at the 0.75% duplication reality | 2–3 d (split per surface if needed) |
| **P1.5 — React 19 bump** (new, Q-D3 approved) | Exact-pin bump `react`/`react-dom` 18.3.1 → 19.x + `@types/react(-dom)` 18→19 (versions re-verified at freeze); grep proof for removed APIs; **no other change in the slice** (one variable at a time) | Full web suite + typecheck + build green on 19 *before* any scroller adoption; Amplify-auth suites green (mocked seam §2.1.1); lockfile churn reviewed as its own diff | 0.5–1 d |
| **P2 — Chat composition (patterns + scroller)** (after Plan 63 S4, Q-D6) | Rebuild bubble/composer chrome from Message/Bubble/InputGroup *patterns* (§3.2/§3.3) as authored components, now including **MessageScroller** (eligible post-P1.5: `@shadcn/react` peer `>=19` satisfied): user bubble = Bubble pattern (plain-text child), assistant = `AgentMarkdown` + `OutcomeEntries` chips unchanged inside Message pattern; composer = InputGroup pattern + our autosize/focus logic; suggestion chips = `Suggestion` pattern shape with frozen pt-BR copy. Hand-rolled follow-bottom (ChatPanel) may be replaced by scroller follow/anchor semantics where tests pin reader-place + focus behavior | Screenshot bundle before/after (evidence, Plan 66 §5); markdown-safety fixtures stay green (Plan 54 P1-4 tests) | 2–4 d |
| **P3 — assistant-ui trial** (Q-D2 approved) | Bounded `ExternalStoreRuntime` trial vs the P2 baseline: adapter over existing App state, `onNew` = POST-202-then-poll (Plan 63 §6.7), renderer override mounting `TurnOutcomeView`, `ui/` flavor confirmed Radix. Judged by the pre-registered A/B rule (Plan 66 §6.2 shape: blinded human rubric + both arms' gates exit 0 + step/loop caps), frozen before arm B starts. Approval (Q-D2) authorizes the trial only — adoption follows the readout | `assistant-ui/**` duplication ignore added *in this slice only*; exact pins for the runtime tree | 3–5 d trial (adopt/reject by the pre-registered rule) |

Risks priced in (each phase names its mitigation; none is a reason to
raise a threshold):

- **Preflight collision (P0/P1):** Tailwind v4 reset vs 902-line
  hand-written CSS. Mitigation: import order + before/after screenshot
  evidence + same-slice fixes; a pixel claim is never a gate claim
  (Plan 66 §3.2).
- **One-way `components.json` doors (P1):** style/baseColor/
  cssVariables immutable after init. Mitigation: init values frozen
  in the P1 spec *before* the coder runs `init` (Radix flavor is the
  load-bearing choice — Base-UI default would strand assistant-ui
  and current registry items).
- **React-19 bump blast radius (P1.5):** approved (Q-D3), but it is
  still a lockfile-wide change (Plan 54 §2.3's caution now spent by
  explicit human decision, not by drift). Mitigation: P1.5 is a
  one-variable slice — bump + types only, suite/typecheck/build must
  go green before P2 touches the scroller; Amplify compatibility is
  evidence-backed (§2.1.1: headless auth carries no react peer), with
  the mocked auth suites as gate evidence and live Cognito as a
  human-authorized smoke, never a gate. "Replace components" is
  authorized, but replacement ≠ semantic loss: mounted-while-collapsed,
  follow/reader-place, and focus behaviors stay test-pinned whoever
  owns the DOM.
- **Second markdown system (P2/P3):** Streamdown / assistant-ui
  markdown-text must not enter by default. Mitigation: §5.5 rule 4;
  Plan 54 §3.2 fixtures gate any renderer swap.
- **Duplication margin (all phases):** authored wrappers at 0.75%
  baseline. Mitigation: lean wrappers, cleaner loop-back counted per
  cause (Plan 15, max 2), exclusion never widened post-hoc to hide
  authored clones.
- **Supply chain (P1+):** each new dep is a pinned, lockfile-visible
  decision (the Plan 54 P0-2 dead-dep removal direction, reversed
  only item-by-item with justification in the slice spec).

## 7. Decision questions for the human

> **ALL ANSWERED 2026-12-14 — see decision record 2 (§2.1):** Q-D1
> recommended (cherry-pick P0→P1→P2) · Q-D2 trial YES · Q-D3 React 19
> YES (Amplify-compatible, §2.1.1) · Q-D4 Tailwind v4 · Q-D5 accept
> lucide-react in `ui/` · Q-D6 recommended sequencing (P0+P1 now, P2
> after Plan 63 S4). Original question texts retained below as asked.

- **Q-D1 — Approve the cherry-pick course (P0→P1→P2) as ranked?**
  *Recommend: yes* — primitives now, patterns next, runtime later.
  Alternative: patterns-only (no vendored source at all; keep
  hand-rolled panels) — cheapest, but forfeits the focus/menu/scroll
  polish that motivated reopening Q4.
- **Q-D2 — assistant-ui trial (P3):** approve a bounded ExternalStore
  trial sequenced with Plan 63's async slices, judged by a
  pre-registered A/B rule (Plan 66 §6.2 shape), or close the runtime
  question and keep App-owned state permanently?
- **Q-D3 — React 19 bump for MessageScroller?** *Recommend: no, not
  for one primitive.* Revisit only if a future slice already churns
  the lockfile for other reasons (Plan 54 §2.3 precedent); the
  scroller pattern can be re-evaluated then with fresh peer evidence.
- **Q-D4 — Tailwind v4 plugin (§5.4) vs staying CSS-only?** The
  primitives are unusable without it; approving P1 implies approving
  the plugin + preflight-risk handling. *Recommend: approve v4
  plugin; reject v3 PostCSS* (legacy target, §5.4 table).
- **Q-D5 — Icon source:** vendored `ui/` files import `lucide-react`
  (dialog close, scroller arrow…). Accept the exact-pinned package
  for those files alongside Plan 70 Q9=A's vendored SVG subset for
  app chrome, or require icon imports inside `ui/` to be rewritten to
  the subset (extra authored diff in vendored files — provenance
  record must then say "modified copy", complicating §5.2.4)?
  *Recommend: accept the package inside `ui/`; subset for authored
  chrome.*
- **Q-D6 — Sequencing vs Plan 63:** run P0–P2 polish first (sync
  transport), or hold chat-surface work until the async poll slices
  land so P2/P3 compose once? *Recommend: P0+P1 now (transport-free),
  P2 after Plan 63 S4 frontend polling freezes — one chat rebuild,
  not two.*

## 8. Sources (fetched 2026-12-14 unless noted)

- Internal: `AGENTS.md`; `docs/adr/0005-locked-agent-directives.md`;
  `docs/plans/66-frontend-skills-gauntlet.md` (§1 pinning doctrine,
  §2.2 E4, §3.1 Q4 rationale, §6.1 verdict, §7 Q1/Q4);
  `docs/plans/70-visual-identity-brief.md` (§1 token inventory,
  §4.1–4.2 structure/migration, §5 record 1: Q15=A, Q16=A);
  `docs/plans/54-frontend-reevaluation.md` (§2 Gabriel patterns,
  §2.3 non-borrows, §3.2 markdown law, §7 slice-C outcome);
  `docs/plans/63-async-chat-turns.md` (§6.2/§6.7 async frontend shape);
  `apps/web/package.json` + `apps/web/package-lock.json` (exact pins);
  `apps/web/src/{main.tsx,apiClient.ts,styles.css}`,
  `apps/web/src/components/{ChatPanel,AgentMarkdown,TurnOutcomeView,
  OutcomeEntries,CollapsiblePanel,UserWidget}.tsx`;
  `apps/web/vite.config.ts` (proxy + production CSP plugin);
  `scripts/gates/{duplication,check,complexity,deps}.sh` (gate configs).
- assistant-ui (official): `https://www.assistant-ui.com/docs/manual-installation`
  (21-file element list, flavor rule, `^`-range install lines);
  `…/docs/concepts/runtime` (Local vs ExternalStore cores);
  `…/docs/runtimes/pick-a-runtime` (framework runtimes + custom paths);
  `…/docs/runtimes/custom/external-store` (adapter contract, handlers,
  streaming, queue);
  `…/docs/tools/generative-ui` (vocabulary renderer, markdown override);
  `https://raw.githubusercontent.com/assistant-ui/assistant-ui/main/packages/react/package.json`
  (@assistant-ui/react 0.15.40, peer `react ^18 ‖ ^19`, dep tree);
  `…/assistant-ui/main/LICENSE` (MIT).
- shadcn/ui + AI Elements (official, fetched 2026-12-14):
  `https://ui.shadcn.com/docs/installation/vite` (Tailwind v4 plugin
  path, tsconfig aliases);
  `…/docs/theming` (semantic token convention, `@theme inline` mapping,
  `--radius` derived scale);
  `…/docs/components-json` (immutable `style`/`baseColor`/
  `cssVariables`, aliases, registries);
  `…/docs/cli` (init/add/view options, `migrate radix` → unified
  `radix-ui`, `eject`);
  `…/docs/ai-elements` (patterns, elements.ai-sdk.dev migration map);
  `…/docs/ai-elements/base/{chat,message,prompt-input,task,tool}`
  (Chat = MessageScroller composition; Message markdown/Streamdown
  note; Task/Tool on Trace);
  `…/docs/components/base/message-scroller` (behavior in
  `@shadcn/react`, a11y/performance contract);
  `…/docs/components/radix/dialog` + `…/radix/sheet` (composition,
  Radix API reference);
  registry JSON `https://ui.shadcn.com/r/styles/new-york-v4/{button,dialog,message-scroller}.json`
  (deps `cn`/`radix-ui`/`@shadcn/react`, copied-file sizes);
  `https://ui.shadcn.com/blocks` (no chat block upstream);
  `https://raw.githubusercontent.com/shadcn-ui/ui/main/packages/shadcn/package.json`
  (CLI `shadcn` 4.24.1, MIT, node ≥20.18.1);
  `https://registry.npmjs.org/@shadcn/react/latest` (0.3.1, peer
  `react >=19` — the MessageScroller blocker);
  `https://registry.npmjs.org/radix-ui/latest` (1.8.4, peer
  `^16.8 ‖ ^17 ‖ ^18 ‖ ^19`).
- Tailwind (official): `https://tailwindcss.com/docs/installation/using-vite`
  (v4.3 plugin install); `https://registry.npmjs.org/@tailwindcss/vite/latest`
  (4.3.5, peer `vite ^5.2.0 ‖ ^6 ‖ ^7 ‖ ^8`);
  `https://registry.npmjs.org/tailwindcss/latest` (4.3.5).
- Community (fetched 2026-12-14): `https://21st.dev/community/components`
  (AI Chats category = 248 items, per-author publishes);
  `https://magicui.design/docs` (landing-page philosophy, component
  list without chat primitives, Pro templates $199).
- React-19 bump compatibility (fetched 2026-12-14, §2.1.1):
  `https://registry.npmjs.org/@aws-amplify/auth/6.21.2` (peer =
  `@aws-amplify/core ^6.19.0` only, no react peer);
  `https://registry.npmjs.org/aws-amplify/6.22.2` (no peerDependencies);
  `npm view` peer ranges for `react-markdown@9.0.3` (`react >=18`),
  `@testing-library/react@16.1.0` (`^18 ‖ ^19`),
  `@vitejs/plugin-react@4.7.0` (vite-only peers), `vitest@2.1.9`
  (no react peer), `@aws-amplify/ui-react` latest 6.15.8 (unused here;
  peer allows `^19` regardless).

## Handoff

```
goal: RESEARCH-ONLY shadcn chat-options ranking with gate-accommodation
  design (Plan 66 Q4 REOPENED by human 2026-12-14; Q1 skill pilot
  DEFERRED — both recorded §2) -> Plan 72
acceptance: none bound for code (ADR 0005 §3 — this doc authorizes no
  install; P0-P3 slices each freeze their own acceptance before coding)
diff: docs/plans/72-shadcn-chat-research.md only (branch
  docs/shadcn-chat-research; commit+push+PR per brief, never merge)
gates: N/A (docs-only research slice; claims anchored to in-tree files
  read 2026-12-14 + official sources fetched 2026-12-14 in §8;
  duplication gate config quoted from scripts/gates/duplication.sh)
loops: 0
pending: decision record 2 FROZEN 2026-12-14 (§2.1: Q-D1 recommended,
  Q-D2 trial YES, Q-D3 React 19 YES — Amplify-compatible §2.1.1, Q-D4
  Tailwind v4, Q-D5 accept, Q-D6 recommended sequencing) -> Plan 70
  tokens landing (P0 prerequisite, record 1 already frozen) ->
  specifier P0/P1/P1.5 slice specs (pin re-verification at freeze;
  components.json init values frozen before any `shadcn init`;
  React-19 bump proven green before P2 scroller adoption)
risks: Tailwind v4 preflight vs hand-written styles.css needs
  same-slice evidence (§5.4); assistant-ui/Streamdown markdown must
  not displace AgentMarkdown (Plan 54 §3.2 law, §5.5 rule 4);
  React-19 bump is lockfile-wide — one-variable slice P1.5, green
  suite/typecheck/build before scroller lands (§6 risks)
headline: RANKING 1 bare primitives (adopt now) · 2 assistant-ui
  ExternalStore runtime (trial APPROVED Q-D2, best Plan 63 fit) · 3
  AI-Elements/official patterns + MessageScroller (eligible after
  approved React 19 bump P1.5; Amplify carries no react peer) · 4
  community (inspiration only) — GATE ACCOMMODATION: narrow jscpd
  --ignore for vendored components/ui/** in
  scripts/gates/duplication.sh, threshold 0.8% untouched for authored
  code, exact pins + pinned CLI 4.24.1, token-alias bridge over Plan
  70 tokens.css
```

---

## P0+P1 outcome (2026-12-14, slice/shadcn-p0-p1)

Executed per decision record 2 (§2.1: Q-D1 recommended P0→P1, Q-D4
Tailwind v4, Q-D5 lucide-react accept). No React 19 bump (P1.5 is a
separate slice), no P2/P3, no frontend-design skill loaded. Coder
summary below is non-evidence (ADR 0005 §4): reviewers/QA judge the
diff + gate outputs quoted here.

### Exact pins installed (+ peer verification at install time)

Verified with `npm view` before installing, then installed exact
(no `^`/`~` anywhere) into `apps/web/package.json` +
`apps/web/package-lock.json` (tracked lock regenerated via
`npm install --workspaces=false` inside `apps/web`; the workspace
root lockfile is gitignored in this repo):

| Package | Pin | Peer check |
|---|---|---|
| `tailwindcss` | 4.3.5 | — |
| `@tailwindcss/vite` | 4.3.5 | peer `vite ^5.2.0 \|\| ^6 \|\| ^7 \|\| ^8` — installed vite 5.4.21 qualifies, no Vite bump |
| `radix-ui` | 1.8.4 | peer react `^16.8 \|\| ^17 \|\| ^18 \|\| ^19` — react 18.3.1 qualifies |
| `lucide-react` | 1.91.0 | peer react `^16.5.1 \|\| ^17 \|\| ^18 \|\| ^19` — qualifies (Q-D5) |
| `class-variance-authority` | 0.7.1 | — |
| `clsx` | 2.1.1 | — |
| `tailwind-merge` | 3.7.3 | — |
| `shadcn` (devDependency) | 4.24.1 | CLI pin per §5.2.1; run only via local bin / `npx shadcn@4.24.1`, never `@latest`, no MCP entry anywhere |

**Vendoring path taken: hand-vendored from registry JSON.**
`shadcn init` is interactive; instead `components.json` was
hand-written to the frozen values below and the four items copied
from fetched registry JSON. The pinned CLI is present for future
re-vendor diffs (`node_modules/.bin/shadcn --version` → 4.24.1).

### components.json frozen values (`apps/web/components.json`)

`style: new-york-v4` (Radix flavor, explicitly NOT `base-*`),
`rsc: false`, `tsx: true`, `tailwind.config: ""`,
`tailwind.css: src/index.css`, `tailwind.baseColor: neutral`
(irrelevant once bridge aliases win, recorded per §5.2.3),
`tailwind.cssVariables: true`, `tailwind.prefix: ""`, aliases
`components=@/components`, `ui=@/components/ui`, `lib=@/lib`,
`utils=@/lib/utils`, `hooks=@/hooks`, `iconLibrary: lucide`.

### Provenance table (per vendored file, header in each file)

Fetches 2026-12-14 from `https://ui.shadcn.com/r/styles/new-york-v4/{name}.json`;
each file header carries item name, registry URL, "hand-vendored
from registry JSON (shadcn CLI 4.24.1 pinned devDependency)",
fetch date, and registryDependencies. The registry JSONs carry NO
`registryDependencies` field (absent = none) for any of the four;
their `dependencies` lists are:

| Item | File | Registry dependencies (per JSON) | registryDependencies |
|---|---|---|---|
| button | `src/components/ui/button.tsx` | cn, radix-ui (+ upstream `class-variance-authority` import) | none listed |
| sheet | `src/components/ui/sheet.tsx` | cn, radix-ui | none listed |
| collapsible | `src/components/ui/collapsible.tsx` | radix-ui | none listed |
| dropdown-menu | `src/components/ui/dropdown-menu.tsx` | cn, radix-ui (separator composes Radix primitive directly — no separate separator item needed) | none listed |

### Adaptations (only these)

- `cn` import `from "cn"` → `from "@/lib/utils"` in button/sheet/
  dropdown-menu; new authored `apps/web/src/lib/utils.ts` exports
  `cn = twMerge(clsx(...))`. Collapsible needs no cn (no adaptation;
  its upstream `React.ComponentProps` type refs compile as-is —
  typecheck exit 0, no React import added).
- `vite.config.ts`: `tailwindcss()` plugin in order
  `[react(), tailwindcss(), productionCsp()]` + `@` alias to `./src`
  (`path.resolve`). Proxy + productionCsp byte-untouched otherwise.
  Build-forced fix: `@tailwindcss/vite` is ESM-only while Vite 5
  bundles the `.ts` config as CJS (`ESM file cannot be loaded by
  require`) — config became async with
  `await import("@tailwindcss/vite")`; filename and the pinned
  `plugins: [react(), tailwindcss(), productionCsp()]` substring
  unchanged.
- `tsconfig.json` + `tsconfig.test.json`: `baseUrl: "."` +
  `paths: {"@/*": ["./src/*"]}` (existing `types` preserved).
- `vitest.config.ts`: mirrored `@` resolve alias (vitest does not
  inherit the Vite config alias; vendored `@/lib/utils` failed to
  resolve under vitest without it).
- `index.css` header comment initially contained `data-*/…`, whose
  `*/` closed the CSS comment early (Tailwind parser error at
  build) — reworded; no semantic change.

### Token bridge + import order (§5.3/§5.4)

New `apps/web/src/index.css`: `@import "tailwindcss";` then
`@theme inline` mapping every `--color-*` (incl. sidebar set) to its
bridge var, radius utilities mapped explicitly onto the Plan 70
ladder (`--radius-xs/sm → var(--radius-sm)`, `--radius-md →
var(--radius-md)`, `lg/xl → var(--radius-card)`, `2xl →
var(--radius-panel)`; shadcn's derived calc scale NOT copied over
our names), then `:root` aliases (`--background:
var(--surface-ground)`, `--primary: var(--accent-brand)`, `--ring:
var(--accent-text)`, `--radius: var(--radius-md)`, full §5.3 table).
Zero raw hex / zero `oklch(` / zero raw literals (var() refs only;
grep NONE). No `.dark` machinery; `--proof` not aliased to warning.
`main.tsx` imports `./index.css` BEFORE `./styles.css`; styles.css
line 1 still `@import`s tokens.css (tokens.test.ts contract
intact, styles.css otherwise untouched). Tailwind v4 emits
theme/preflight/utilities in cascade layers and authored
styles.css is unlayered/later, so authored CSS wins where specific
— the §5.4 preflight mitigation, with the screenshot-delta
evidence still owed at QA (below).
**`shadcn/tailwind.css` deliberately NOT imported** (decision
recorded in the index.css header): in CLI 4.24.1 it provides only
data-variant/scroll-fade/shimmer utilities, none used by the four
vendored files, and it carries its own raw literals. Consequence:
upstream `animate-in/out`, `fade-*`, `slide-*`, `zoom-*` classes in
sheet/dropdown-menu are inert (no tw-animate-css in the frozen pin
list) — presentation-only, behavior unaffected.

### Wiring decisions per surface

- **CollapsiblePanel → ui/collapsible: WIRED.** Controlled
  `open`/`onOpenChange`; `Collapsible asChild` on `section.panel`;
  `CollapsibleTrigger asChild` with explicit
  `aria-controls={\`${panelId}-body\`}` (Radix omits it when closed;
  wrapper supplies it — trigger props spread after Radix's own);
  button keeps `#{panelId}-toggle.panel-toggle[type=button]` +
  title + `span.panel-chevron ⌄`; `CollapsibleContent forceMount
  id={\`${panelId}-body`} className="panel-body" hidden={!open}`
  (wrapper `hidden` spreads after Radix's; forceMount keeps
  children mounted — dirty-state law verified in jsdom by the
  untouched test). **`CollapsiblePanel.test.tsx` passes
  BYTE-UNCHANGED (5/5).**
- **Button: WIRED.** ChatPanel “Nova conversa” →
  `ui/button` variant `default`, classes
  `btn-primary conversation-new-button` preserved, text/type/onClick
  unchanged, no other ChatPanel logic touched (follow-bottom/
  autosize/focus intact, suite green). App error-banner buttons →
  `ui/button` variant `secondary` with `btn-secondary` preserved
  (copy/handlers unchanged).
- **Sheet: vendored + mount-tested, wiring DEFERRED (recorded
  reason).** Radix Dialog (Sheet) unmounts content on close and
  renders via portal overlay — that breaks the side panel's
  mounted-while-hidden dirty-state law (SettingsPanel/TracePanel
  stay mounted under `aside#side-panel[hidden]`) and the desktop
  inline layout, both pinned by `App.test.tsx`. Forcing it would
  duplicate/unmount panels. `ui-primitives.test.tsx` proves the
  vendored sheet compiles/mounts: trigger click → dialog in DOM,
  Escape → `onOpenChange(false)`.
- **DropdownMenu: vendored + mount-tested, wiring DEFERRED
  (recorded reason).** `UserWidget`'s pinned contract
  (`aria-expanded`, `aria-controls="side-panel"`, `onToggle`
  exactly once per click — `UserWidget.test.tsx`, `App.test.tsx`)
  conflicts with Radix menu semantics (trigger `aria-controls`
  points at menu content id only when open; menu/portal/focus
  semantics do not model an inline side panel). The probe opens
  via ArrowDown (Radix source-verified path; jsdom PointerEvent
  does not carry `button` reliably for the pointerdown path) and
  renders its menuitem, `aria-expanded="true"`.
- Vendored-but-unwired is therefore evidence-backed, not silent
  dead code; panels mount exactly once under the existing aside.

### Gate accommodation

`scripts/gates/duplication.sh` diff: added exactly
`--ignore "**/apps/web/src/components/ui/**"` + comment citing
§5.1. Threshold 0.8, `--min-tokens 50`, `jscpd@4.0.5` UNCHANGED;
authored wrappers remain fully gated. Both runs verbatim:
1. Artifact-contaminated run (dual node_modules trees present):
   `Found 12575 clones` / `ERROR: jscpd found too many duplicates
   (27.46%) over threshold (0.8%)` / `duplication gate: FAIL
   (jscpd exit 1)` scanning 24,774 files — recognized artifact
   false-fail (Plan 58 §D7 / Plan 70 §6 precedent: `.vite`-only
   hygiene was insufficient; node_modules trees were being read).
2. Clean rerun after `rm -rf apps/web/node_modules apps/web/dist
   node_modules`: `Found 23 clones` / `Total: 135 files … 203
   (0.75%)` / `duplication gate: PASS` (exit 0). tsx row
   30 (0.79%) within threshold on its own row.

### Auth choke-point proof (§5.5)

`git diff -- apps/web/src/apiClient.ts
apps/web/src/components/AuthScreen.tsx apps/web/src/lib/auth.ts
apps/web/src/lib/auth-steps.ts apps/web/src/lib/id-token.ts
apps/web/src/lib/app-config.ts` → **empty** (plus
`apps/web/src/lib/*.test.ts` untouched; `tokens.test.ts`,
`CollapsiblePanel.test.tsx`, `UserWidget.test.tsx` byte-unchanged).
Greps: `fetch(`/`Authorization`/`token` under `components/ui/**`
→ NONE; hex/`oklch(` in `index.css` and `ui/**` → NONE (sheet
`bg-black/50` is a Tailwind utility class, not a raw literal —
reported honestly). Bundle secret grep on `apps/web/dist` for
`AKIA…` / `BEGIN … PRIVATE KEY` / `aws_secret` → **NONE**;
`password=` occurrences in bundled JS → 0 (no minified-Amplify
false positives this run; an earlier wrong-relative-path grep was
caught and rerun correctly from repo root).

### Test changes (each justified)

- `production-csp.test.ts` (1 expectation): plugin-list literal
  updated to `plugins: [react(), tailwindcss(), productionCsp()]`
  — the config genuinely changed in P0; CSP literal/count/
  build-only assertions unchanged.
- `vitest.config.ts`: `@` alias mirror (see Adaptations) — no test
  expectations changed.
- NEW `apps/web/src/shadcn-bridge.test.ts` (12 tests, node env):
  bridge spot-checks, zero hex/oklch, exact pins + shadcn ==
  4.24.1, components.json frozen values, vite plugin wiring, ui
  provenance headers + no fetch/Authorization under ui/**.
- NEW `apps/web/src/components/ui-primitives.test.tsx` (2 tests,
  jsdom): Sheet mount + Escape-close, DropdownMenu open + item —
  the deferred-wiring evidence above.
- All other existing tests byte-unchanged.

### Verbatim gate results (apps/web)

- `npm test`: **Test Files 17 passed (17) / Tests 140 passed
  (140)**, Duration 3.61s. (Stderr carries one upstream React 18
  Radix Slot `forwardRef` dev warning from the Sheet probe —
  vendored code, behavior correct; see risks.)
- `npm run typecheck`: exit 0, no diagnostics.
- `npm run build`: exit 0 — `dist/assets/index-*.css 38.27 kB
  (gzip 8.16 kB)`, `dist/assets/index-*.js 524.22 kB (gzip
  159.04 kB)`, `✓ built in ~3s`, plus the advisory >500 kB chunk
  warning (exit unaffected).
- Duplication: clean rerun **PASS 0.75%** (above).

### Risks / residual

- **Preflight visual delta owed at QA:** Tailwind preflight vs the
  902-line authored styles.css is mitigated by import order +
  unlayered authored CSS, but NO pixel claim is made here —
  before/after screenshot evidence (Plan 66 §5 shape,
  human-judged, non-gating) must be captured at QA. Login view
  needs no auth; chat surface needs auth/backend (coordinator
  re-shoot precedent, Plan 70 §6).
- `animate-in/out` etc. inert without tw-animate-css (above).
- React 18 dev-only Radix Slot ref warning in the Sheet probe
  stderr (upstream vendored behavior; not “fixed” by editing
  vendored logic).
- >500 kB JS chunk advisory warning on build (not a failure).
- Hygiene state: `apps/web/node_modules`, `apps/web/dist`, and
  root `node_modules` were removed for the clean duplication run
  — **QA must `npm install` in `apps/web` before running
  test/typecheck/build.**
- `rounded-md` etc. now resolve through the bridge radius mapping
  (12px ladder) rather than Tailwind defaults — intentional per
  the §5.3 collision rule; visual confirmation rides with the QA
  screenshot bundle.

#### Architect loop-back addendum (2026-12-14, M-1/M-2/M-3 + R1)

- **M-2 (radius; dist-CSS evidence, pre-fix):** the built CSS
  emitted BOTH `--radius-md:var(--radius-md)` (×1, cyclic —
  guaranteed-invalid if it won) and `--radius-md: 12px` (×1,
  tokens.css, later/unlayered so it won by cascade order); same
  pair for `--radius-sm` (cyclic vs `8px`); `.rounded-md` rule:
  `.rounded-md{border-radius:var(--radius-md)}`. So it resolved
  to 12px in practice but the cyclic definition was formally
  broken/fragile. **Fix in `index.css` only:** removed the
  self-mapping `--radius-sm: var(--radius-sm)` /
  `--radius-md: var(--radius-md)` @theme-inline lines (no copied
  calc scale). Post-fix dist evidence: cyclic definitions **0**
  (cyclic-pattern grep empty); remaining definitions are
  Tailwind's layered defaults (`--radius-md:.375rem`,
  `--radius-sm:.25rem`) plus tokens.css's later unlayered
  `--radius-md: 12px` / `--radius-sm: 8px`, which win → rounded-md
  = 12px, rounded-sm = 8px (Plan 70 ladder) as intended.
- **M-1 (muted collision):** vendored ui uses only
  `text-muted-foreground` (sheet/dropdown), no `bg-muted`/
  `text-muted` utility — but the token path was still wrong:
  pre-fix dist carried `--muted:var(--surface-card)` (bridge)
  then `--muted: var(--text-muted)` (tokens deck alias, later —
  wins), so `--color-muted: var(--muted)` would have resolved to
  text grey. **Fix in `index.css` only:** `@theme inline`
  `--color-muted` now points directly at `var(--surface-card)`
  (drops the `--muted` hop) and the bridge `:root --muted` line
  is removed (tokens.css owns the `--muted` name; deviation from
  the §5.3 table forced by the collision, documented in the
  index.css header). Post-fix dist: `--muted:` definitions = only
  tokens' `var(--text-muted)`; no `--color-muted` emission (no
  bg-muted/text-muted utility used — @theme inline substitutes at
  use site). `--card` overlap identical-valued/benign (one-line
  note per architect): kept as-is.
- **M-3 (dark: utilities):** vendored button/dropdown-menu contain
  `dark:` utilities; Tailwind v4's default dark variant is the
  `prefers-color-scheme` media query (no `.dark` class machinery
  added, §5.3 compliant); in light-scheme browsers those classes
  simply don't apply and bridge aliases still resolve to the dark
  tokens — recorded deliberately.
- **R1 (vendored-vs-upstream body fidelity):** refetched all four
  registry JSONs 2026-12-14, stripped provenance headers from the
  vendored files, normalized the cn import to upstream form
  (`@/lib/utils` → `cn`), and diffed bodies against upstream
  `files[0].content`: button **identical** (2,382 chars, exact),
  sheet **identical** (4,178 chars, exact), collapsible
  **identical** (795 chars, exact), dropdown-menu **identical**
  (8,408 chars, exact). Per-file result: only-import-adaptation
  in button/sheet/dropdown-menu (the cn path), none in
  collapsible; zero logic diffs anywhere.
- Rebuild after M-1/M-2 fixes: exit 0 (same >500 kB chunk advisory).
- **Screenshot preflight casualty (PR-evidence stage, post-QA):**
  before/after login shots showed the byte-untouched AuthScreen bare
  `<h2>Entrar</h2>` lost UA heading styles (`styles.css` set only
  `margin-top: 0`; Tailwind preflight resets the rest) — restored in
  `styles.css` only (`font-size: 1.5em; font-weight: 700;
  margin-bottom: 0.83em`, em units, no raw values; AuthScreen.tsx
  still byte-untouched). Bare-`<p>` audit: panel/auth-error bare
  paragraphs lose UA 1em margins under preflight but carry no
  authored rule and were not in the evidenced shot — reported, not
  restyled (one-casualty scope). Pixel delta after fix: main
  re-shoots `after-login.png` (before shot kept).
- **Auth-`<p>` parity (loop-back 2):** re-shot delta 2.33→1.54 after
  the h2 fix left only the AuthScreen note/error bare `<p>`s'
  collapsed UA `margin-block: 1em` — restored via `.auth-screen p`
  in styles.css (hits only those two paragraphs); panel bare-`<p>`
  residual stands for P2.

