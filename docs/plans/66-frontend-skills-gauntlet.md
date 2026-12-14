# 66 — Frontend skills × gauntlet compatibility study

> **Status: RESEARCH-ONLY. No skill installed, no code changed by this
> document.** Human question (2026-12-13, relayed 2026-12-14): research
> frontend skills and how compatible they are with the gauntlet — step up
> the frontend game (design, not just CSS/colors).
> Authority: `AGENTS.md`; ADR 0005 (`docs/adr/0005-locked-agent-directives.md`
> — values-not-disciplines, pinned deterministic gates are the only truth,
> frozen human acceptance before coding, author ≠ reviewer in clean
> context); Plan 15 (`docs/plans/15-role-protocol.md` — role sequence,
> step caps, max 2 loop-backs per cause);
> frontend history: Plan 54 (re-evaluation + §7 bubbles slice C, PR #61),
> Plan 58 (branding-token redesign), Plan 62 (config-load defect invisible
> to every existing layer + browser-e2e design, issue #74), Plan 64
> (trace panel UI), Plan 65 (wrap-up: duplication margin 0.75% vs <0.8%
> gate). Cast: `.kilo/agent/gauntlet_*.md` (7 files, read 2026-12-14).
> External sources fetched 2026-12-14 (URLs in §7). Install counts are
> skills.sh directory values at fetch time — a discovery signal, not a
> quality verdict (counts across unrelated skills cluster suspiciously;
> see §2.4 flag).

**Verdict one-liner: pilot two pinned skills in narrow roles — Anthropic
`frontend-design` for specifier/coder design-pass on free axes, and Vercel
`web-design-guidelines` as a non-gating reviewer checklist — and skip
shadcn/ui (skill+MCP) and installed `react-best-practices` for this stack;
visual quality stays human-judged evidence (chromium-cdp screenshots),
never a promoted gate without a calibrated A/B + successor ADR.**

Current frontend facts the study is measured against (verified in-tree):
`apps/web` = React 18.3.1 + Vite 5.4.21 + vitest 2.1.9, all exact pins,
no Tailwind, no Next.js, no router, no component library, no state
library (`apps/web/package.json`); styling is one `styles.css` carrying
Plan 58 §D3 dark-primary semantic tokens sourced from
`presentation/slides/assets/deck.css` (hex canonical, AAA pairs computed
in `presentation/research/design-foundations.md` §5.3; root
`design/identity/tokens.css` governance is a pending Phase-5 follow-up,
Plan 58 §Follow-ups); behavior is frozen per slice in the plan doc
(Plan 58 §D6 byte-untouched list, Plan 64 §D1–D6) and pinned by vitest/
jsdom suites (96 tests at PR #84, Plan 64 outcome).

## 1. How skills load in this environment (the pinning lever)

Kilo discovers skills as `skills/<name>/SKILL.md` (or `skill/<name>/SKILL.md`)
inside any config directory — project `.kilo/skills/` included — plus
`skills.paths` / `skills.urls` in `kilo.json` (kilo-config skill,
fetched 2026-12-14). Two install models exist for every external skill
below, and gauntlet admits only one:

| Model | Mechanism | Gauntlet verdict |
|---|---|---|
| **Vendored pin (adoptable)** | Copy the skill folder into `.kilo/skills/<name>/` at a recorded upstream commit SHA, LICENSE included; diff is reviewable, version is git-visible, every worktree/session loads the identical bytes | Compatible with ADR 0005 item 2 (pinned toolset) |
| **Runtime latest (reject)** | `npx skills add …` / `pnpm dlx skills add …` into a machine-local/global dir, or an MCP server launched as `npx <pkg>@latest …` | Unpinned drift: behavior changes without a diff, differs per machine/worktree, cannot be gate evidence. Rejected wherever upstream docs suggest it |

This single decision removes most drift risk before any content
analysis: a skill under gauntlet is a pinned text artifact, reviewed
like a lockfile entry, upgraded only by an explicit vendor-update diff.

## 2. Inventory

### 2.1 Locally available (this environment, today)

| Skill / agent | What it is | Invocation model | Frontend relevance |
|---|---|---|---|
| `frontend-specialist` subagent type | Prebuilt Task subagent ("Frontend developer expert in React, TypeScript, and modern CSS"); **not** a `.kilo/agent/*` gauntlet role — no gauntlet permission table, step cap file, or handoff discipline of its own | `task` tool `subagent_type: frontend-specialist`, spawned by `gauntlet_main` | Can *implement* a frozen frontend slice; persona is generic (no Plan 58 tokens, no ADR 0005 limits baked in) — see §4 role row |
| `chromium-cdp` skill (`~/.agents/skills/chromium-cdp/`) | Headless Chromium (systemd user unit, CDP port 9222): navigate, `Runtime.evaluate`, DOM box models, `Input` dispatch, `Page.captureScreenshot` via WebSocket (`chrome-remote-interface` / puppeteer-core) | `skill` tool on demand; scripts run from `/tmp`, zero project deps | The only local **visual-QA** instrument; §5 |
| `aws-auth` skill | Cognito user pools, hosted/embedded sign-in flows | `skill` tool | Login-flow patterns; already consumed by Plan 55 work, not a design skill |
| `launch-with-aws` skill | Uploads app source to an AWS service, generates a Blocks migration snapshot to download/overlay | `skill` tool + confirmation gates; uploads code to a third-party service | **Conflicts by construction** (source upload, deploy authority, framework rewrite) — skip for this repo (§2.2 note) |
| `kilo-config` skill (builtin) | Kilo config/agent/skill discovery reference | `skill` tool | How adopted skills would be vendored (§1) |
| `amazon-bedrock`, `aws-*` (24 more) | AWS service skills; several mention agents/x402 payments | `skill` tool | Not design skills. `amazon-bedrock` x402/AgentCore coverage is seller-side, untouched by frontend design choices |
| Gauntlet cast (`.kilo/agent/`) | `gauntlet_main` primary/120 steps; specifier all/15; coder subagent/25; cleaner subagent/15; architect subagent/10 report-only; hardender subagent/60 tests-only; qa subagent/15 read-only (Plan 15 table) | `task` subagents in clean context; reviewers get diff + raw `/gates` + frozen ids only | The roles every adopted skill must slot into without breaking author ≠ reviewer (§3 matrix) |

**Honest negative:** this environment ships **no design/aesthetic skill**
locally — nothing that makes layout/typography choices. The gap the
human question names is real: Plan 54 slice C and Plan 58 succeeded by
freezing design decisions in plan docs (specifier-written), not by any
skill. A skill's only legitimate job here is raising the quality of
those frozen decisions and of their implementation on the axes the
spec leaves free.

### 2.2 External mainstream candidates (official sources fetched)

| # | Skill | Source (official) | Install model | License / maintenance | Pinning story |
|---|---|---|---|---|---|
| E1 | **Anthropic `frontend-design`** | `github.com/anthropics/skills` → `skills/frontend-design/SKILL.md` (208k★ repo at fetch; skills.sh lists ~1.3M installs) | Single `SKILL.md` + `LICENSE.txt`; upstream suggests plugin-marketplace or `npx skills add` — we would **vendor-pin** (§1) | Apache-2.0 (`LICENSE.txt` fetched verbatim); Anthropic-maintained example skill, repo disclaimer: demonstration/educational, "test thoroughly in your own environment" | No version field in frontmatter (`name`/`description`/`license` only) → pin = upstream commit SHA recorded at vendoring; upgrade = explicit diff |
| E2 | **Vercel `web-design-guidelines`** | `github.com/vercel-labs/agent-skills` → `skills/web-design-guidelines/` (+ bundled `references/command.md`, 100+ rules) | `npx skills add vercel-labs/agent-skills` upstream; we would **vendor-pin** | MIT (repo license); Vercel-maintained, skills.sh ~982k installs | **Exemplary:** the skill pins its rules snapshot to upstream commit `434b7f9…` with SHA-256 `d246b026…` and documents the update procedure in-skill. The bar every other candidate should meet |
| E3 | **Vercel `react-best-practices`** (`vercel-react-best-practices`) | Same repo → `skills/react-best-practices/` (70 rules / 8 categories + per-rule files + compiled `REFERENCE.md`) | Same as E2 | MIT; Vercel-maintained, skills.sh ~989k installs | Repo-`main` vendoring + recorded SHA; rule files are many/small (token cost if loaded whole, §3) |
| E4 | **shadcn/ui skill + MCP server** | `ui.shadcn.com/docs/skills` and `/docs/registry/mcp` (`github.com/shadcn-ui/ui`, ~130k★) | Skill: `pnpm dlx skills add shadcn/ui`, **activates only when `components.json` exists**, runs `shadcn info --json` per interaction. MCP: `npx shadcn@latest mcp` bridging registries → CLI installs component source into the project | MIT (`LICENSE.md` fetched); actively maintained by shadcn/Vercel | Skill itself vendor-pinnable, but its *subject matter* is unpinnable: MCP command is `@latest` by design, registry items are fetched live, and components are source-copied files — the opposite of a pinned artifact |
| E5 | **Next.js-flavored Vercel skills** (`composition-patterns`, `react-view-transitions`, `deploy-to-vercel`, `vercel-optimize`, `react-native-guidelines`) | Same `vercel-labs/agent-skills` repo (README fetched) | Same as E2 | MIT | Stack mismatch: this repo has no Next.js/RSC/routing to compose, transition, or deploy — listed for completeness, not candidates |

**Flagged, not evaluated (skip without a human naming one):** the
skills.sh leaderboard also surfaces `impeccable` (`pbakaus/impeccable`,
~487k), `design-taste-frontend` / `high-end-visual-design`
(`leonxlnx/taste-skill`, ~901k/459k), `ui-ux-pro-max`
(`nextlevelbuilder/ui-ux-pro-max-skill`, ~512k), `emil-design-eng`
(~537k). These are single-author/small-org, fast-moving collections;
install counts in this directory are not discriminating evidence
(unrelated skills cluster at similar magnitudes, and several counts
appear padded by directory-wide batches). Direct fetch of
`pbakaus/impeccable` `SKILL.md` at the guessed path returned 404 — i.e.
even locating the canonical artifact took a second step. None is
adopted on leaderboard numbers; if the human wants one trialed, it
enters through the same §6 trial design as a named alternative, with
its pin/license/maintenance recorded first.

### 2.3 What each candidate actually does (content, not marketing)

- **E1 `frontend-design`** — a design-lead persona: ground choices in
  the subject/audience/job; typography carries personality; visual
  structure is information (numbered markers only for real sequences);
  motion only when it answers an action. Process: **two passes** —
  (1) a compact design plan (4–6 named hex palette, typefaces+roles,
  layout concept in prose + ASCII wireframes, principles), (2) review
  that plan against the brief for "generic default" tells (it lists
  six AI-default clusters: cream+terracotta, near-black+acid accent,
  broadsheet hairlines, identical-card SaaS kit, tracked ALL-CAPS
  eyebrows, `→` link suffixes…), revise, *then* build. Restraint +
  self-critique, including screenshots "if your environment supports
  it". Copy discipline: active voice, CTA named for its outcome,
  failure/emptiness as direction not mood. Load-bearing clause for
  gauntlet: *"Where the brief pins down a visual direction, follow it
  exactly — the brief's own words always win."*
- **E2 `web-design-guidelines`** — a **review** skill: read the bundled
  `command.md`, audit given files against 100+ rules (a11y/aria/
  keyboard, `:focus-visible`, forms/autocomplete/validation,
  `prefers-reduced-motion`, typography incl. `tabular-nums`, image
  dimensions/lazy/alt, layout-thrashing/perf, URL-reflects-state,
  dark-mode `color-scheme`, touch targets, `Intl` locale formatting),
  emit terse `file:line` findings. It does not design; it audits.
- **E3 `react-best-practices`** — 70 performance rules in priority
  order (waterfalls → bundle → server/RSC → client fetching → rerender
  → rendering → JS micro → advanced). Roughly half presuppose Next.js
  (RSC serialization, `next/dynamic`, SWR, `React.cache`, server
  actions); a Vite SPA subset is framework-free (`bundle-barrel-imports`,
  `rerender-derived-state`, `rerender-move-effect-to-event`,
  `rendering-conditional-render`, passive listeners…).
- **E4 shadcn/ui** — project-aware component-library operation: reads
  `components.json` (framework, Tailwind version, aliases, base
  library radix/base/aria, icon library), enforces composition rules
  (`FieldGroup`, `ToggleGroup`, semantic colors), and installs real
  component source via CLI/MCP. It is a *stack adoption*, not a
  prompt: Tailwind + OKLCH CSS-variable theming + copied Radix-based
  components become the project.

## 3. Compatibility with gauntlet (conflicts first)

### 3.1 Where each candidate helps vs conflicts

| Axis (gauntlet constraint) | E1 frontend-design | E2 web-design-guidelines | E3 react-best-practices | E4 shadcn (+MCP) |
|---|---|---|---|---|
| **Frozen acceptance before coding** (ADR 0005 §3; Plan 58/64 freeze design in the plan doc) | Helps: its pass-1 design plan is exactly a spec artifact — specifier can attach it to the plan *before* freeze. Conflicts only if its "take aesthetic risk / invent a palette" is read as coder freedom: bounded by its own brief-wins clause + §3.2 guardrails | Neutral-positive: findings against *already-frozen* items are loop-back evidence; findings proposing new rules are specifier input to a freeze delta, never instant acceptance | Neutral: perf rules rarely belong in acceptance for this app size | **Conflicts:** adopting the library *is* an unfrozen architecture decision (Plan 54 §2.3 explicitly rejected Tailwind/React-major churn as buying no security property) |
| **Pinned gates are the only truth** (visual quality is not gate-measurable) |design-brain help, zero gate claim: its two-pass plan + screenshot self-critique must terminate in the *existing* gates (vitest/jsdom, greps, `/gates`), with screenshots downgraded to evidence (§5) — a coder's self-critique is **not** a verdict (author ≠ reviewer) | Findings are advisory `file:line` evidence; promoting any rule to a gate requires freezing it into the slice checklist (binary, testable) first — most of the 100+ rules are not binary as written | Same: only rules frozen as checklist items gate; the rest is advice | MCP `@latest` + live registry fetches are unpinnable by construction → **direct ADR 0005 §2 violation** |
| **Exact-pin dependency policy** (`apps/web/package.json`: every dep pinned; Plan 58/64 slices added **zero** deps) | No deps (prose only) | No deps (prose only) | No deps as a skill; but several rules *prescribe* deps this repo refuses (SWR, better-all) | **Conflicts hard:** Tailwind, Radix, lucide, `class-variance-authority`, `tailwind-merge`… = lockfile churn + supply-chain surface Plan 54 P0-2 was removing |
| **Duplication gate <0.8%** (Plan 65: landed at 0.75%; jscpd artifact trap, Plan 58 §D7 hygiene) | No code shipped | No code shipped | No code shipped | **Conflicts:** source-copied components are duplication-gate poison; Plan 64 already needed a cleaner extraction loop at this margin |
| **Branding tokens** (Plan 58 §D3: `deck.css` canonical, hex, AAA pairs; root `tokens.css` Phase 5 pending) | Helps if mapped: pass-1 palette/token plan must be expressed **as semantic Plan-58 tokens**, never new hex (new hex = specifier proposal + contrast recompute + freeze — Plan 58's `--danger` precedent) | Mostly aligned (it demands contrast/focus/tabular checks this repo already freezes); a few rules conflict (§3.3 filtered subset) | Neutral | **Conflicts:** OKLCH semantic-token theming vs hex-canonical `deck.css` source of truth; two token systems = guaranteed drift (Plan 58 R4 already tracks one) |
| **Dependency direction** (ADR 0004; architect owns; sends only via `apiClient`, Amplify only via `lib/auth` — Plan 64 architect PASS) | Neutral (no imports) | Neutral | Neutral as prose; harmful if followed into new fetchers | **Conflicts:** CLI adds components with their own imports/data assumptions, bypassing the apiClient/auth choke points |
| **Step/token budgets** (coder 25 steps; Qwen ~32–64K effective, ADR 0005 §6) | One `SKILL.md`, moderate length; load only on design-bearing slices | Bundled `command.md` is the big one — load per review, not always-on; output is terse | `REFERENCE.md` + 70 rule files: loading whole is the most expensive option here; subset-only or skip | Skill runs `shadcn info` + CLI/MCP round-trips per interaction — machine/network dependent, not budget-shaped |
| **Copy/language law** (internal English; user-facing pt-BR frozen verbatim, Plan 58 §D4) | Copy *mechanism* transfers (active voice, outcome-named CTAs); language does not — strings stay pt-BR and spec-frozen; skill must never invent English UI copy | `Intl`/locale rules align; quote/ellipsis typography rules would need pt-BR mapping before freezing | Neutral | Component copy/templates are English-first — another freeze bypass |

### 3.2 The visual-quality truth problem (stated plainly)

Gauntlet's truth is pinned deterministic gates. **Visual quality —
hierarchy, taste, "does this look designed" — has no deterministic
oracle in this repo**, and no skill creates one. What *is* checkable
and already frozen per slice: token values present/absent (grep),
retired values absent (Plan 58 §D7), aria/role/label semantics (jsdom),
exact strings, contrast pairs (computed from `deck.css` ratios),
no-new-hues, bundle secret grep. A design skill improves the *inputs*
to those checks (better pass-1 plan, fewer generic defaults,
screenshot-assisted critique) and improves the *free axes* inside a
frozen spec; it cannot certify the output. Any adoption that lets a
model's screenshot verdict substitute for `/gates` output, or lets
"the skill says it's good" pass QA, violates ADR 0005 §§2–4 — Plan 58
already set the precedent: *"Human visual check is not a gate claim…
recorded verbatim, never paraphrased into a pass."*

### 3.3 Filtered subset (if E2 is ever frozen item-by-item)

Adopt-by-freeze candidates (already half-present in Plan 58/64):
visible `:focus-visible`, labels+autocomplete, `aria-invalid`+describedby
on error, `prefers-reduced-motion` for the thinking-dots animation,
`tabular-nums`/mono for amounts, image/icon dimensions, touch target
sizes, `Intl.NumberFormat` *if* amounts ever format (today: verbatim
`String(number)` by ADR 0001 truthfulness — formatting stays a spec
decision, not a guideline import). **Explicitly not adopted:**
URL-reflects-state (Plan 58 §D2: panel state is React-only, no URL
state), localStorage schema rules (memory-only tokens, Plan 55),
dark-mode auto-switch (Plan 58 §D3: no `prefers-color-scheme` in v0).

## 4. Compatibility matrix per gauntlet role

Sequence (Plan 15): specifier → human freeze → coder → cleaner →
architect → hardender → qa → human sign-off. `H` = helps, `C` =
conflicts if misapplied, `—` = no role.

| Role (steps) | E1 frontend-design | E2 web-design-guidelines | E3 react-best-practices | Local `frontend-specialist` / `chromium-cdp` |
|---|---|---|---|---|
| `gauntlet_main` (120) | — (sequences; never authors design) | Receives findings as handoff evidence; routes loop-backs per cause | — | `frontend-specialist`: may spawn **as coder substitute** only (below). `chromium-cdp`: attaches screenshot bundle to frontend handoffs (§5) |
| `gauntlet_specifier` (15) | **H — primary fit:** pass-1 token/type/layout plan becomes a plan-doc section; pass-2 "generic-default" review is a freeze-quality checklist. Bounded: palette = Plan-58 semantic tokens; new hex only as a costed proposal | H: source of *proposed* checklist items for freeze (filtered §3.3) | H (weak): applicable-subset rules as perf checklist items when a slice touches rendering | — |
| `gauntlet_coder` (25) | **H, bounded:** on axes the frozen spec leaves free (micro-spacing, empty/error moments, motion-on-action), with brief-wins clause; **C** if used to re-litigate frozen axes or self-certify via own screenshots | H: pre-submit self-audit against frozen items only | H (weak): `bundle-barrel`, derived-state, no-effect rules on touched components; **C** if it pulls SWR/async-fetch patterns into the frozen `apiClient` contract | `frontend-specialist` as coder: same frozen spec + same gates, clean context, then gauntlet cleaner/architect/qa review it — author ≠ reviewer preserved by invocation separation, **different session**. **C:** persona has no baked-in deny-list/step discipline; term-limited pilot only (§6), never reviewer of its own diff |
| `gauntlet_cleaner` (15) | — (behavior-preserving; design change is not cleanup) | — (findings that require behavior change loop to coder, not cleaner) | H (weak): dead-code/rerender cleanups that are provably behavior-preserving | — |
| `gauntlet_architect` (10, report-only) | — | H: guideline-driven proposals that add layers/deps/routes are architecture questions → architect reports, human decides | H: dependency-adding advice (SWR, better-all) is an architecture veto candidate, report-only | — |
| `gauntlet_hardender` (60, tests-only) | — | H (indirect): frozen guideline items (focus, aria, labels) become mutation-killing jsdom tests — survivors loop to coder via specifier, hardender never edits `apps/**` | — | — |
| `gauntlet_qa` (15, read-only) | Screenshot bundle is input evidence, never the verdict | **H — primary fit, bounded:** runs the audit as *supplemental evidence* attached to the handoff; verdict remains frozen-acceptance-only. Findings mapping to frozen items → loop-back (counted per cause); new-rule findings → specifier freeze proposal | — | `chromium-cdp` screenshots: QA reviews them in clean context; coder-produced screenshots are author evidence, not self-certification |

### 4.1 Invocation protocol (proposed, per adopted skill)

- **E1 `frontend-design` — human-triggered, design-bearing slices
  only.** Trigger conditions: new surface, redesign, or a slice whose
  frozen spec explicitly leaves ≥1 design axis free. Forbidden on
  Plan-58-style slices where the spec pins every axis (byte-untouched
  components): there the skill spends tokens to re-derive frozen
  decisions. Loaded by specifier (pass 1+2, output lands in the plan
  doc) and by coder (implementation on free axes). Never loaded by
  cleaner/architect/hardender/qa as a verdict input.
- **E2 `web-design-guidelines` — optional evidence pass, frontend
  slices.** Invoked by `gauntlet_main` at QA time (or coder pre-submit
  against frozen items); bundled `command.md` loaded for that pass
  only. Output `file:line` list attached verbatim to the handoff.
  Findings never auto-loop: principal triages each finding to
  (a) frozen-item violation → loop-back to coder, counted per cause
  (max 2, Plan 15); (b) new rule → specifier freeze proposal;
  (c) inapplicable-by-design (§3.3 list) → recorded and dropped.
- **E3 / E4 — not invoked.** No protocol needed for a skip; §6 Q4 is
  the reopening path for E4 (stack migration decision, human-owned).
- **Pinning:** vendored under `.kilo/skills/<name>/` with upstream
  commit SHA + license recorded in the skill folder or plan doc;
  loads via Kilo skill discovery (§1). Upgrade = vendor-update diff
  reviewed like a dependency bump; a skill whose text changed
  mid-slice invalidates that slice's A/B comparability (§6).

## 5. Visual QA harness options within gauntlet

### 5.1 `chromium-cdp` screenshots as evidence (available today, zero deps)

The local skill drives an already-running headless Chromium (port 9222,
user systemd unit): navigate to the Vite preview/dev build,
`Page.captureScreenshot`, plus `Runtime.evaluate` DOM probes and
`DOM.getBoxModel` geometry. What it can honestly produce per frontend
slice, attached to the handoff for QA + the human:

- **Screenshot bundle (human-judged):** auth card centered, app shell
  at desktop + 360px widths, panels collapsed/expanded, chat bubbles,
  error state — the exact checks Plan 58 §D7 deferred to "human visual
  check… not a gate claim". This formalizes that precedent instead of
  leaving it to ad-hoc coordinator screenshots (Plan 58 outcome).
- **Structural probes (deterministic-ish, supplemental):** computed
  token values (`getComputedStyle` on `:root` vars), `aria-expanded`/
  `hidden` states, bounding-box overlap and horizontal-overflow at
  360px, focus-visible presence after keyboard nav. These are real
  browser-layout facts jsdom cannot see — the class of defect Plan 62
  proved invisible below the browser (settings-load-after-login;
  weekend screenshot would not have caught it either — only a browser
  *flow* does, §5.3).

### 5.2 Pixel/structural assertions — honest limits

- **Pixel-diff snapshots are brittle here:** bubble timestamps, the
  animated thinking dots, scrollbar presence, font antialiasing, and
  the 800x600 default CDP viewport all produce noise unrelated to
  design intent. A pixel gate today would be a flake generator, and a
  flake generator inside `/gates` destroys gate trust (ADR 0005 §2).
- **Model-judged screenshots are weaker still:** a QA model critiquing
  its own stack's screenshot drifts toward whatever the invoked skill
  praises (E1's anti-default list becomes a rubber stamp). Screenshots
  are therefore *evidence for the human and for clean-context QA
  readings*, never a binary verdict — same status Plan 64's bundle
  grep output has in handoffs.
- **Auth seam:** screenshots of the authenticated shell need the DEV
  shim / fake session (Plan 62 variant (i) seams already exist);
  never real credentials in harness scripts (repo secret law).

### 5.3 Options ranked

| Option | Cost | Gate-shaped? | Verdict |
|---|---|---|---|
| jsdom/vitest component tests (existing) | Already paid; 96 tests | **Yes** — behavior/DOM semantics | Keep as the gate (unchanged) |
| `chromium-cdp` screenshot + structural bundle | ~0 (local skill, `/tmp` scripts, no deps) | No — evidence | **Adopt as handoff evidence** on frontend slices (§6 trial measures it) |
| Browser *flow* e2e (Plan 62 §3 †-step: login → settings → reload → same values) | Slice-sized; seams exist (fake `verify_fn`, DEV shim) | Can be, once frozen (issue #74, unfrozen ACC ids — Plan 65 numbering collision must be resolved at freeze) | **Pursue separately** — it tests behavior jsdom cannot, which no design skill substitutes for |
| Playwright `toHaveScreenshot` visual gate | New exact-pin dep + browser download + artifact hygiene (Plan 58 trap) + calibration | Only after calibration evidence | **Defer** — revisit only if the CDP pilot shows pixel diffs would be stable; adoption then needs an ADR-grade decision, not a skill install |

## 6. Recommendation and measured trial design

### 6.1 Per-skill verdict

| Skill | Verdict | Role / invocation | Why (one line) |
|---|---|---|---|
| E1 Anthropic `frontend-design` | **PILOT** | Specifier (pass 1+2 into plan doc) + coder (free axes); human-triggered, design-bearing slices only; vendored-pin | Only candidate whose method *is* our freeze flow, and the only one that self-subordinates to a pinned brief |
| E2 Vercel `web-design-guidelines` | **PILOT** | QA-time evidence pass via `gauntlet_main`; findings triaged per §4.1; vendored-pin (its own SHA-256 snapshot discipline) | 100-rule audit is useful exactly where gauntlet is blind (a11y/focus/forms detail) — as long as it never becomes the verdict |
| E3 Vercel `react-best-practices` | **SKIP as installed skill** | Borrow ≤4 framework-free rules manually into a spec checklist when a slice touches rendering | Half the skill presupposes Next.js/RSC/SWR this repo deliberately lacks; full load is the priciest token option for a 15-component SPA |
| E4 shadcn/ui skill + MCP | **SKIP** | Reopen only via a human stack-migration decision (Plan 54 §2.3 rejected it once) | Requires Tailwind + component-source copying + `@latest` MCP — conflicts with exact pins, duplication gate, token canon, and dependency direction simultaneously |
| Local `frontend-specialist` | **PILOT (bounded)** | Coder-substitute on one trial slice (§6.2 arm C, optional); never reviewer of its own diff | Real React/CSS competence, but an unpinned generic persona outside the gauntlet permission/step discipline |
| Local `chromium-cdp` | **ADOPT as evidence** | Screenshot+structural bundle on frontend slices, produced for QA/human handoff | Already installed, zero deps, formalizes Plan 58's manual visual check |
| `impeccable` / taste-skill / `ui-ux-pro-max` etc. | **SKIP (flagged)** | Named-alternative entry only via §6.2 with pin/license recorded first | Single-author fast-moving collections; leaderboard counts are not vetting (§2.2) |
| Playwright visual gate | **DEFER** | Revisit after CDP pilot calibration | New dep + brittle pixels today (§5.2) |

### 6.2 Trial slice plan (measured A/B, one variable at a time)

**Slice choice (human picks at the freeze gate):** the next small
frontend slice with ≥1 genuinely free design axis and frozen behavior —
e.g. an empty-state/suggestion polish or trace-panel density pass —
sized ≤1 coder slice (Plan 64 was the size ceiling). Excluded:
Plan-58-style byte-untouched restyles (no free axis → skill cannot
show value) and any slice touching auth/settings semantics
(Plan 62/63 territory, higher blast radius than a design trial).

**Arms** (same frozen spec, same Plan-58 tokens, same §D-checklist,
same gate commands; two worktrees, sequential, coordinator-marshaled
per Plan 19 — one human gate at a time):

- **Arm A (baseline):** `gauntlet_specifier` → `gauntlet_coder` →
  cleaner → architect → qa, skill-free (today's process).
- **Arm B (E1 trial):** identical, except the specifier and coder load
  vendored-pinned E1; specifier's pass-1 plan + pass-2 revision note
  land in the slice plan doc. (E2 audit runs on *both* arms at QA as
  evidence-only — that pilots E2's output quality without confounding
  the E1 comparison.)
- **Arm C (optional, only if human wants it):** Arm B with
  `frontend-specialist` as coder. Run only after A/B readout.

**Blinded scoring (human, ~15 min):** coordinator strips arm labels,
shuffles the two screenshot bundles + diffs; human scores each on:

| Rubric axis (0–2 each) | Anchor |
|---|---|
| Token adherence | 2 = zero non-Plan-58 hex/values (grep-verifiable), 0 = invented palette |
| Hierarchy & type | 2 = clear primary/secondary, type roles used as spec'd |
| Spacing/layout coherence | 2 = token scale only, no ad-hoc literals, no overflow at 360px |
| A11y basics | 2 = focus-visible, labels, aria states, contrast pairs intact |
| Restraint | 2 = no new hues/deps/components; motion only on action |
| Copy truthfulness | 2 = frozen pt-BR strings verbatim, no client-side computation language |

**Pre-registered decision rule** (recorded before arm B starts; no
post-hoc threshold edits — ADR 0005 spirit): adopt E1 for
design-bearing slices iff **all** hold: (a) human rubric median B ≥ A
and B > A on at least one axis with no axis worse; (b) both arms'
`/gates` exit 0; (c) B's coder steps ≤ A's +5 and loop count ≤ A's +1;
(d) duplication ≤0.8% and diff adds zero deps. Any failure → E1 stays
unadopted, trial outcome appended to this plan, loop closed. E2
adoption judged separately on finding precision (fraction of findings
the human triages as real+frozen-worthy vs noise) across both arms.

**Risks priced into the trial:** skill drift (mitigated by vendored
pin, §1 — trial must record the SHA); token cost (counted in (c));
style incoherence with branding (rubric axis 1 + §3.1 guardrail: E1
palette talk is translated to Plan-58 semantic tokens by the
specifier, never emitted as raw hex into `styles.css`); author≠reviewer
(coder screenshots are evidence; QA + human verdicts stay clean-context).

### 6.3 Guardrails (apply to any adopted skill, trial included)

1. Brief wins: frozen plan > skill prose, always (E1's own clause).
2. Tokens: colors/type/spacing only via Plan-58 semantic names; a new
   value is a specifier proposal + WCAG-pair recompute + human freeze
   (Plan 58 §D3 `--danger` precedent), never a skill emission. Root
   `design/identity/tokens.css` (Phase 5) remains the only future
   canonical home — skills do not create it.
3. Zero new dependencies, zero `package.json` churn, from any skill.
4. No URL state, no storage state, no `rehype-raw`, no console logging
   of user/token values — guideline/skill suggestions are filtered
   through Plan 58 §D2/§D6 + Plan 64 §D4 laws (§3.3 list).
5. User-facing copy stays pt-BR and spec-frozen verbatim; skill copy
   advice applies to mechanism only.
6. Screenshot/model verdicts never replace `/gates` output (ADR 0005
   §2); human visual verdicts recorded verbatim (Plan 58 precedent).

## 7. Decision questions for the human

- **Q1 — Pilot E1?** Approve the §6.2 A/B (vendored-pin Anthropic
  `frontend-design`, specifier+coder, design-bearing slices only) on
  the next eligible slice, or skip skills entirely and keep
  specifier-written design plans (Plan 58 style) as the only method?
- **Q2 — Which slice is the trial?** Name the small, behavior-frozen
  slice with a free design axis (empty-state/polish class), or defer
  the trial until one exists.
- **Q3 — Pilot E2 as QA evidence?** Approve the guidelines audit as a
  non-gating handoff attachment (triage protocol §4.1), accepting the
  `command.md` load cost per frontend slice?
- **Q4 — shadcn stack migration?** Reopen Plan 54's rejection of
  Tailwind/component-library adoption (a stack decision with lockfile,
  token-canon, and duplication-gate consequences), or close it again
  and keep E4 skipped?
- **Q5 — `frontend-specialist` arm C?** Worth one bounded coder-slot
  trial under gauntlet review, or keep `gauntlet_coder` the only
  frontend implementer?
- **Q6 — Visual evidence standard?** Adopt the `chromium-cdp`
  screenshot+structural bundle as the standard frontend handoff
  attachment (human-judged, non-gating), or keep Plan 58's ad-hoc
  coordinator screenshot?
- **Q7 — Token governance coupling?** Land root
  `design/identity/tokens.css` (branding Phase 5, Plan 58 follow-up)
  *before* any E1 pilot, so skill output maps to one canonical file —
  or trial against the current `deck.css`→`styles.css` copy with its
  known drift risk (Plan 58 R4)?

## 8. Sources

- Internal: `AGENTS.md`; `docs/adr/0005-locked-agent-directives.md`;
  `docs/plans/15-role-protocol.md`; `docs/plans/54-frontend-reevaluation.md`
  (§§1–4, §7 slice-C outcome); `docs/plans/58-frontend-redesign.md`
  (§D1–§D7, risks, outcome); `docs/plans/61-haiku-toolcall-leak.md`
  (§1 symptom in chat UI — a visible-UI defect whose root cause was
  non-UI: screenshot QA shows symptoms, behavior gates find causes);
  `docs/plans/62-config-load-investigation.md` (§3 e2e design, §4
  coverage verdict, issue #74); `docs/plans/64-trace-panel-ui.md`
  (§§D1–D6, outcome incl. duplication loop-back);
  `docs/plans/65-overnight-wrapup-2026-12-14.md` (§4 duplication margin,
  ACC numbering collision); `apps/web/package.json` (exact pins);
  `.kilo/agent/gauntlet_*.md` frontmatter (steps/permissions);
  `presentation/research/design-foundations.md` §5.3 +
  `presentation/research/branding-identity.md` §§4–6 (token canon).
- Local environment: system-prompt skill catalog + Task subagent roster
  (`frontend-specialist` present); `chromium-cdp` skill
  (`~/.agents/skills/chromium-cdp/SKILL.md`, loaded and read);
  `launch-with-aws` skill (loaded: upload+migration model, §2.1 verdict);
  `kilo-config` skill (loaded: `.kilo/skills/<name>/SKILL.md` discovery,
  `skills.paths`/`skills.urls`).
- External (fetched 2026-12-14):
  - Anthropic `frontend-design`:
    `https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md`
    (two-pass method, anti-default list, brief-wins clause) and
    `…/frontend-design/LICENSE.txt` (Apache-2.0); repo README
    `https://github.com/anthropics/skills` (demo/educational disclaimer,
    marketplace/`npx skills` install model).
  - Vercel agent skills: `https://github.com/vercel-labs/agent-skills`
    (skill roster, MIT, 35.9k★);
    `…/skills/web-design-guidelines/SKILL.md` (upstream pin
    `434b7f9…`, SHA-256 `d246b026…`, update procedure);
    `…/skills/react-best-practices/SKILL.md` (70 rules, categories,
    Next/RSC/SWR presuppositions).
  - shadcn/ui: `https://ui.shadcn.com/docs/skills` (`components.json`
    activation, `shadcn info --json`, `pnpm dlx skills add shadcn/ui`);
    `https://ui.shadcn.com/docs/registry/mcp` (`npx shadcn@latest mcp`);
    `https://raw.githubusercontent.com/shadcn-ui/ui/main/LICENSE.md` (MIT).
  - Directory: `https://skills.sh/` (Kilo listed as a supported agent;
    install counts for E1/E2/E3 and the flagged single-author skills,
    §2.2 — treated as discovery signal only).
  - Negative fetch, recorded honestly: `pbakaus/impeccable` `SKILL.md`
    at the guessed raw path returned 404 (2026-12-14) — not evaluated.

## Handoff

```
goal: RESEARCH-ONLY frontend-skills × gauntlet compatibility study
  (human question 2026-12-13: step up frontend design game) -> Plan 66
acceptance: none bound for code (ADR 0005 §3 — this doc authorizes no
  install; verdicts are pilot/skip recommendations + trial design)
diff: docs/plans/66-frontend-skills-gauntlet.md only (branch
  docs/frontend-skills-research; commit+push+PR per brief, never merge)
gates: N/A (docs-only research slice; claims anchored to in-tree files
  read 2026-12-14 + fetched official sources listed in §8)
loops: 0
pending: human answers Q1-Q7 (§7) -> if pilot approved: vendor-pin E1
  (+E2) at recorded SHAs, freeze trial slice spec, run §6.2 A/B arms,
  append outcome to this plan; token governance (Q7) sequenced by human
risks: visual quality has no gate oracle (§3.2) — adoption must not let
  skill/screenshot verdicts substitute for /gates output; E4-class stack
  adoption would break exact-pin/duplication/token laws simultaneously
headline: PILOT vendored-pin Anthropic frontend-design (specifier+coder,
  design-bearing slices) + Vercel web-design-guidelines as non-gating QA
  evidence; SKIP shadcn/MCP + installed react-best-practices; ADOPT
  chromium-cdp screenshots as handoff evidence only
```

