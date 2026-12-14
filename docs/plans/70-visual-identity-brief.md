# 70 — Visual identity brief: root design tokens for human decision

> **Status: ANSWERED — human decision record 1 frozen (2026-12-14,
> §5): all 16 recommended paths taken, with Q11 = B (own mark provided:
> `logo.svg` + `logo_design.jpeg` spec sheet uploaded to
> `docs/references/`; assets transferred to this branch 2026-12-14 via
> coordinator, inventory in §1.3). Docs-only — no
> token file, no CSS, no code is created by this document.** Human
> direction (2026-12-14): **Plan 66 Q7 = YES — land root identity tokens
> BEFORE any `frontend-design` skill pilot (E1)**, so skill output maps
> to one canonical file. The human fills in the visual-identity
> decisions himself; this brief prepares everything he must decide, with
> the current-state inventory, mainstream references, and a numbered
> questionnaire whose **first option is always the recommendation**.
> Per ADR 0005 §3, no coder starts until these answers are frozen.
>
> Authority and evidence anchors read for this brief: `AGENTS.md`;
> `docs/adr/0005-locked-agent-directives.md`;
> `presentation/research/branding-identity.md` (38-pointer checklist §3,
> token architecture §4, decisions D1–D10 §6);
> `presentation/research/design-foundations.md` (§5.3 token table with
> computed contrast ratios, §5.1 type, §5.2 grid);
> `presentation/slides/assets/deck.css` (`:root` lines 4–19, OKLCH
> `@supports` lines 20–32) — **current canon**;
> `apps/web/src/styles.css` (`:root` lines 6–43, Plan 58 §D3 semantic
> mapping); `apps/web/index.html` (favicon line 3);
> `presentation/slides/index.html` (head lines 3–9);
> `docs/plans/58-frontend-redesign.md` (§D3 mapping, risks R1/R4,
> §Follow-ups root-governance item);
> `docs/plans/66-frontend-skills-gauntlet.md` (Q7 lines 389–393, §6.2
> trial design, §6.3 guardrail 2);
> `docs/plans/54-frontend-reevaluation.md` (§2 Gabriel Missio starter
> findings).

**How to answer (2 minutes of setup, then per-question ticks):**

1. Reply against the Q-ids (`Q3: A`, `Q7: keep stacks`, …) or fill the
   decision record in §5 and hand it back.
2. **"Don't care / delegate" is a valid answer** — it selects the
   recommended-first option in that question.
3. Free-text answers (`fill:`) accept a name, a link, or a file
   path. No secret values anywhere.
4. Nothing in §2 or §4 is a decision: every candidate value is labeled
   **PROPOSAL**. No hex in this brief is invented — every value shown
   either exists in-tree today or is explicitly marked as a to-be-frozen
   proposal requiring a contrast recompute (WCAG 2.2 method,
   `design-foundations.md` §2.4) before it may land.

**Sequencing this unlocks:** your answers freeze → coder slice lands
`design/identity/tokens.css` (single source, §4) → deck/web consume it →
*then* the Plan 66 E1 `frontend-design` pilot may run against that one
canonical file (Plan 66 §6.2/§6.3 guardrail 2).

---

## 1. Current-state inventory — every token today, and where it drifts

### 1.1 Deck canon: `presentation/slides/assets/deck.css`

`:root` hex block (lines 4–19) — **the current canonical values** — plus
the OKLCH parity block under `@supports` (lines 20–32). Contrast ratios
are the computed values from `design-foundations.md` §5.3 (WCAG 2.2,
foreground on `--ground #07090d`):

| Token | Hex (canonical) | OKLCH (`@supports`) | On `#07090d` | Role / binding rule |
|---|---|---|---|---|
| `--ground` | `#07090d` | `0.139 0.010 262` | — | page ground |
| `--ground-2` | `#0d1117` | `0.176 0.014 258` | 1.05 vs ground | raised ground |
| `--text` | `#e8e6df` | `0.925 0.010 94` | 15.96:1 AAA | primary text |
| `--text-2` | `#d6dae1` | `0.887 0.011 262` | 14.21:1 AAA | secondary text |
| `--muted` | `#9aa3ad` | `0.711 0.018 251` | 7.80:1 AAA | captions/meta only, ≥16px in deck |
| `--accent-text` | `#6aa2ff` | `0.715 0.149 260` | 7.80:1 AAA | meaning-bearing accent text |
| `--brand` | `#0052ff` | `0.528 0.263 263` | 3.46:1 — **graphic only** | fills/bars, never text |
| `--proof` | `#e8b64c` | `0.802 0.134 83` | 10.65:1 AAA | delta/proof; max 1 carrier per station |
| `--proof-soft` | `#f5d78a` | `0.887 0.102 89` | 14.20:1 AAA | italic `<em>`, favicon letter |
| `--card` | `rgba(255,255,255,0.045)` | *(hex-layer only)* | — | card fill over ground |
| `--line` | `rgba(255,255,255,0.09)` | *(hex-layer only)* | — | hairline border |
| `--serif` | `"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif` | — | — | display only, never <39px in deck |
| `--sans` | `"Avenir Next", "Segoe UI", system-ui, -apple-system, "Helvetica Neue", sans-serif` | — | — | body/UI |
| `--mono` | `ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace` | — | — | figures, hashes, prices (`tabular-nums`) |

**Hard-coded literals outside `:root` (not tokens today):** `#05070a`
(deep ground, body gradient end, line 42), `#fff`/`#ffffff` (strong text,
6+ repeats), `#79828e` (baseline-bar grey fill, line 213),
`rgba(0,82,255,0.16)` + `rgba(232,182,76,0.10)` (body glows),
`rgba(232,182,76,0.35)` (journey path), `rgba(106,162,255,0.45/0.07)`
(accent card), `rgba(13,17,23,0.92)` (presenter-notes panel), station
radius `22px`, checks radius `14px`, bar/kbd radius `6px`. The root
tokens file must decide, per literal: tokenize, or retire (§4).

**Deck-only surface rules that travel with the tokens:** radial glows +
film grain on `body` (explicitly *not* transplanted to web in Plan 58
§D3 — projector/print safety); print stylesheet stacks stations
(lines 283–289) with hex canonical on paper; camera motion 1.5s
`cubic-bezier(0.22,0.9,0.24,1)` (line 65), fragment reveals 0.55s
(lines 252–253); `prefers-reduced-motion` guard (lines 280–282).

### 1.2 Web mirror: `apps/web/src/styles.css` (Plan 58 §D3, landed)

Header comment (lines 1–4) states the law: *sourced from `deck.css`
`:root` (dark-primary v0); `deck.css` is canonical and this block must
not drift from it; hex canonical, no OKLCH here.* The semantic mapping
(names are the web-facing layer the root file will own):

| Web token (`styles.css:6-43`) | Value | Source |
|---|---|---|
| `--surface-ground` / `--surface-ground-2` | `#07090d` / `#0d1117` | `--ground` / `--ground-2` |
| `--surface-card` | `rgba(255,255,255,0.045)` | `--card` |
| `--text-primary` / `--text-secondary` / `--text-muted` | `#e8e6df` / `#d6dae1` / `#9aa3ad` | `--text` / `--text-2` / `--muted` |
| `--accent-text` | `#6aa2ff` | `--accent-text` (7.80:1 AAA) |
| `--accent-brand` / `--text-on-brand` | `#0052ff` / `#ffffff` | `--brand` (graphic-only) + its AA pair (5.75:1) |
| `--proof` / `--proof-soft` | `#e8b64c` / `#f5d78a` | `--proof` / `--proof-soft` |
| `--border-hairline` / `--border-strong` | `rgba(255,255,255,0.09)` / `rgba(255,255,255,0.18)` | `--line` + derived alpha step (web-only) |
| `--danger` / `--danger-surface` | `#ff8a7a` / `rgba(255,138,122,0.10)` | derived: legacy `#a00` stepped in lightness, hue held (Plan 58 §D3 footnote) |
| `--warning-surface` / `--warning-border` | proof alpha `0.08` / `0.45` | proof tint (web-only) |
| `--clarification-surface` / `--clarification-border` | accent alpha `0.08` / `0.35` | accent tint (web-only) |
| `--bubble-user-surface` / `--bubble-assistant-surface` / `--avatar-surface` | white alpha `0.12` / `0.06` / `0.12` | card alpha steps (web-only) |
| `--font-display` / `--font-sans` / `--font-mono` | verbatim deck stacks | `--serif` / `--sans` / `--mono` |
| `--space-xs/sm/md/lg` | `8 / 16 / 24 / 32px` | 8px unit (foundations §5.2) |
| `--radius-sm/md/card/panel/bubble` | `8 / 12 / 16 / 16 / 16px` | web ladder; deck's 22/14/6 did not transfer |
| `--shadow-auth` / `--shadow-panel` | deck station shadow scaled (auth) / lighter (panel) | lines 41–42 |

Web type rules today: `body` sans 16px/1.5; `.app-title` serif 32px/1.15
weight 600 (recorded deviation from the deck ≥39px serif floor — UI
heading, not poster display); focus-visible ring 2px `--accent-text`.

### 1.3 Assets and surfaces — what exists, what does not

| Item | State today (verified 2026-12-14) |
|---|---|
| `design/identity/` | **Does not exist.** No root tokens file, no `assets-inbox/`, no `guidelines.md` (branding §5 Phase 5 pending; Plan 58 §Follow-ups) |
| Deck assets | `presentation/slides/assets/{deck.css, deck.js}` only. No favicon `<link>`, no logo `<img>`, no vendored fonts (`presentation/slides/index.html:3-9`) |
| Web favicon | Inline SVG data URI, `apps/web/index.html:3`: 64×64 tile `rx=14`, fill `%2307090d` (= ground), serif italic `A` 38px Georgia, fill `%23f5d78a` (= proof-soft). Typographic fallback (branding §5 Phase 2) — superseded decision-wise by human mark Q11=B (§1.3.1); tile remains shipped until landing slice wires the mark |
| Presentation assets | `presentation/assets/{README.md, uncle-bob-pajamas.jpg, uncle-bob-pajamas-source.md}`. `README.md` is the enunciate "Plano B" capture list (5 planned shots/video) — slots named, captures not yet dropped |
| Vendored fonts | **None.** Both surfaces are system-stack-only (metric lottery across machines, foundations §1.5) |
| **Human mark (Q11=B, in branch now)** | `docs/references/logo.svg` (1,075 B, 512 viewBox master) + `docs/references/logo_design.jpeg` (521 KB spec sheet, 4 panels). Inventory §1.3.1 below; landing home `design/identity/assets/` (§4.1) |
| Icon set | **None.** No SVG icon files anywhere. Web UI copy contains **zero emoji** (scan of `apps/web/src` 2026-12-14: no emoji codepoints in `.ts/.tsx`); iconography today is text glyphs only — `⌄` chevron (`CollapsiblePanel.tsx:36`), deck `✓` checks / `→` arrows. Avatars are initial-letter circles (`.avatar`, `styles.css:402-414`) |
| Project names in tabs | Two names, one project: deck `<title>Agentic Payments — Apresentação</title>` vs web `<title>desafio-2 — Agente x402</title>` (branding §1.2, still true) |
| Motion inventory | Deck: camera 1.5s bezier, fragments 0.55s/14px, bars 1.2s. Web: panel chevron `120ms ease-in-out` (`styles.css:201`), thinking dots `1.2s ease-in-out infinite` staggered 0/.2/.4s (lines 482–515). **No `--motion-*` tokens exist yet** — durations are literals in each file |

#### 1.3.1 Human mark inventory (inspected 2026-12-14)

Spec sheet title: *AUTONOMOUS AI AGENTIC PAYMENTS & CLOUD SYSTEMS
ENGINEERING — DESIGN SPECIFICATION & SYSTEMS MATRIX | STATE MACHINE &
SECURE PAYMENT ROUTING*. Four panels:

| Panel | What it shows | File exists? |
|---|---|---|
| 01 · SVG MASTER / DARK TECHNICAL | Full-color mark on dark: octagon-frame structure with horizontal flow line entering left, green rotated-diamond "verified state" gate center-frame, flow line + arrowhead exiting right, amber checkpoint dot at center. Legend: `#0D1117` Background · `#E6EDF3` Structure · `#2EA043` Verified State / Flow · amber Checkpoint Gate | **Yes — `logo.svg`** (512×512 viewBox; bg rect `#0D1117`; structure stroke `#E6EDF3` 18px; flow `#2EA043`; dot `#D29922` r14; bg-colored gap rects at crossings) |
| 02 · MONOCHROME (LIGHT) | All-black mark on white card | JPEG rendering only — **no mono SVG file** |
| 03 · REVERSE MONO (DARK) | All-white mark on dark card | JPEG rendering only — **no reverse SVG file** |
| 04 · LOW-RES & FAVICON SCALING | 32×32 cut and 16×16 cut renderings + note "Optimized geometry maintains structural legibility at micro favicon dimensions" | JPEG mock only — **no separate 16/32 SVG cuts** |

Findings for the landing slice (recorded, not decided here):

1. **Background converges:** mark bg `#0D1117` is exactly deck
   `--ground-2`. The mark sits natively on the identity ground.
2. **Mark palette is artwork, distinct from tokens:** structure
   `#E6EDF3` (16.02:1 on its bg — near deck paper `#e8e6df`, not equal),
   flow green `#2EA043` (**new hue** — "Verified State / Flow"; 5.61:1
   on `#0D1117`, AA as text but it is a graphic; candidate home = the
   state tier's verified/success step, PROPOSAL at landing with pair
   recompute), gate amber `#D29922` (7.50:1 — darker cousin of deck
   proof `#e8b64c` at 10.65:1, **not** the same value). Default rule:
   master used byte-identical; recoloring to token values only by
   explicit human say-so at landing (branding pointer A7 pattern).
3. **No wordmark/lockup in the sheet** (symbol only) and **no
   clearspace/min-size spec** beyond the 16/32 favicon note. Header
   lockup = mark + existing title text (Q12 pattern); clearspace rule
   is a landing-slice guideline, not invented here. Sheet title reads
   as a descriptive engineering label, not a wordmark — primary name
   stays `desafio-2` per Q12=A unless the human says otherwise.
4. **Derivations owed at landing** (mechanical, from master geometry):
   mono + reverse SVGs (recolor-only), true 16/32 favicon cuts
   (simplified strokes; legibility asserted by rendered evidence),
   deck title-station placement. None are created by this docs slice.

### 1.4 Drift points (what the root file must kill)

- **D-drift-1 — R4 copy drift (Plan 58 §Risks R4):** `styles.css` `:root`
  is a hand copy of `deck.css` values. Nothing mechanical enforces the
  "must not drift" header comment; drift is caught only by review.
  This is the drift Plan 66 Q7 exists to kill *before* skill pilots add
  a third writer.
- **D-drift-2 — OKLCH asymmetry:** deck ships hex + OKLCH `@supports`
  parity; web ships hex only (Plan 58 §D3 v0 stance). The day the root
  file lands, web gains (or loses) OKLCH parity — Q16 decides.
- **D-drift-3 — Web-only derived tokens:** `--border-strong`, `--danger*`,
  `--warning-*`, `--clarification-*`, bubble/avatar surfaces,
  `--text-on-brand` exist only in `styles.css` and are documented only
  in Plan 58 §D3's table. They are semantic steps of deck hues, but the
  deck does not know them. Root file must adopt them explicitly or
  retire them per-token.
- **D-drift-4 — Radius collapse:** deck uses 22 (station) / 16 (card) /
  14 (checks) / 6 (bar, kbd) / 999 (pill) as literals; web collapsed to
  `8/12/16` with card=panel=bubble=16. One ladder or two surface
  ladders — Q8.
- **D-drift-5 — Non-token literals in `deck.css`** (§1.1 list): `#fff`
  repeats, `#79828e`, `#05070a`, glow/path alphas, notes-panel fill.
  Any landing slice must tokenize or retire each — silently leaving
  them recreates D-drift-1 inside the deck.
- **D-drift-6 — Font-stack copy:** identical stack strings in both
  files; same hand-copy risk as colors. Favicon hard-codes a third
  variant (`Georgia,serif` only, no stack).
- **D-drift-7 — Favicon hex hard-code:** `%2307090d` / `%23f5d78a` in
  `index.html` duplicates ground/proof-soft values outside any CSS
  file. A token retune silently desyncs the tab icon unless the
  landing slice regenerates the data URI from the tokens (§4).

---

## 2. Reference set — mainstream anchors per decision area

Curated for quick human calibration. One line each: *why it is relevant
to this project*. **No value below is a decision** — references calibrate
taste; §3 questions + your answers decide. Candidate values remain
**PROPOSAL** until frozen with a contrast recompute.

### 2.1 Color systems & contrast method

| Reference | URL | Why relevant here |
|---|---|---|
| Radix Colors | https://www.radix-ui.com/colors | Multi-step semantic scales (ground/text/accent/state per step) — the shape §4's primitive→semantic tiers imitate |
| Material 3 color system | https://m3.material.io/styles/color/system/overview | Mainstream token-role model (`primary`/`surface`/`on-surface`…) — naming discipline for the semantic layer |
| WCAG 2.2 SC 1.4.3 Contrast (Minimum) | https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html | The binding floor method (AA 4.5:1 / AAA 7:1) already used for every ratio in §1 |
| MDN `oklch()` | https://developer.mozilla.org/en-US/docs/Web/CSS/color_value/oklch | Why deck ships hex-first + OKLCH under `@supports` (baseline-wide since May 2023); print stays hex |
| Okabe–Ito palette via Wong, *Nature Methods* 8 (2011) | https://doi.org/10.1038/nmeth.1618 | CVD-safe categorical hues if a third series/state color is ever needed — hue never sole carrier (already true here) |

### 2.2 Dark chat/product visual languages (sit-beside references)

| Reference | URL | Why relevant here |
|---|---|---|
| Linear | https://linear.app | Dark, dense-but-calm product UI; hairlines over shadows; the "comfortable density" calibration point for Q13 |
| Vercel Geist | https://vercel.com/geist | Token-first design system (color/type/spacing scales published) — the closest mainstream template for §4's file shape |
| Anthropic / Claude | https://www.anthropic.com · https://claude.ai | Warm-neutral dark chat voice; proof that a chat surface can carry serif display without decoration (Q6 calibration) |
| Gabriel Missio starter (fellowship reference) | https://github.com/gabrielmissio/aws-agentic-app-starter | The workshop chat starter mined in Plan 54 §2 (thinking bubble, tool badges, welcome/suggestions) — its *look* is Q-adjacent input for density/motion taste, patterns already borrowed, architecture deliberately not |

### 2.3 Typography pairings (offline-capable candidates)

| Reference | URL | Why relevant here |
|---|---|---|
| Inter | https://rsms.me/inter/ | OFL UI sans with tabular figures by default — candidate if vendoring (Q7) |
| IBM Plex (Sans + Mono) | https://www.ibm.com/plex/ | OFL superfamily: sans/mono share skeletons; strong pt-BR glyph coverage (foundations §5.1) |
| Source Serif 4 (Adobe) | https://github.com/adobe-fonts/source-serif | OFL screen+print serif with true italics — the foundations §5.1 display candidate |
| Fraunces | https://fonts.google.com/specimen/Fraunces | OFL characterful serif ("printed artefact" direction) — taste alternative for Q6, test at display sizes only |
| MDN `font-family` (system stacks) | https://developer.mozilla.org/en-US/docs/Web/CSS/font-family | The zero-file status quo: today's stacks, and their cross-machine metric lottery (foundations §1.5) |

### 2.4 Spacing, radius, shadow scales

| Reference | URL | Why relevant here |
|---|---|---|
| Material 3 spacing/layout | https://m3.material.io/foundations/layout/applying-layout/spacing | 4dp-multiples discipline — cross-check for our 8px unit (`--space-*` today) |
| Shopify Polaris tokens | https://polaris.shopify.com/tokens | Published spacing/radius/shadow token sets from a commerce product — closest domain cousin for a storefront chat |
| Foundations §5.2 (in-repo) | `presentation/research/design-foundations.md` | The 8px-unit field math our current `--space-*` already follows; deck margins 64/56/48 seed the component tier |

### 2.5 Iconography, motion, accessibility floor

| Reference | URL | Why relevant here |
|---|---|---|
| Lucide | https://lucide.dev | Open icon set (ISC — verify license text at vendoring) in the exact affordance shapes Q9 needs: send, chevron, retry, check, alert |
| MDN `prefers-reduced-motion` | https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion | The mandatory off-switch rule for thinking dots / panel transitions (Q10); deck already honors it |
| WCAG 2.2 SC 1.4.3 (again, §2.1) | https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html | Q14's floor: AA binding, AAA-target where today's tokens already achieve it |

---

## 3. Human questionnaire — 16 decisions (recommended option first)

Tick, write `Qn: X`, or say "don't care" (= option A, the recommendation).
`fill:` = free text (name / link / path). Taste-critical questions are
flagged ★ — the ones where evidence does not decide and your eye does.

### Color — brand, accent, proof

**Q1 ★ — Brand primary `#0052ff` (Base blue): keep, demote, or kill?**
Fails as text (3.46:1); today graphic-only (button fills, deck bars).
- **A (Recommended) — Keep as graphic-only fill.** Buttons/bars/marks
  only, never text or borders; `#ffffff` label on it (5.75:1 AA) travels
  with the token. Zero visual change at landing; hue retune later is a
  lightness step only (Munsell/OKLCH), never a new hue by fiat.
- B — Kill blue entirely; proof gold becomes the only accent (mono-accent
  system; button fills switch Albedo — PROPOSAL needs its own contrast
  pair computed before freeze).
- C — Keep *and* promote to text at large sizes only (≥24px, AA-large
  3:1) — e.g. giant numerals. Small text stays banned.
- `fill:` a named reference hue you want instead (screenshot/link OK).

**Q2 — Accent text**: today's `#6aa2ff` (7.80:1 AAA) vs the older
`#4d8dff` (6.23:1 AA-only).
- **A (Recommended) — Keep `#6aa2ff` (AAA step).** Links, focus ring,
  checkbox accent, deck kickers. The AAA step costs nothing visually
  at UI sizes and survives projector washout better (see Q5).
- B — Revert to `#4d8dff` (AA floor only) — slightly deeper blue;
  only coherent if Q14 picks AA-only floor.
- C — New accent-text step (PROPOSAL: any candidate ships with computed
  ratio ≥ your Q14 floor on `--ground` *and* on `--surface-card` stack).

**Q3 ★ — Proof gold `#e8b64c` / soft `#f5d78a`: what does gold mean?**
Today: deck proof/delta + one italic carrier per station; web =
commit-chip left border (settled purchase) + favicon letter.
- **A (Recommended) — Keep, narrowed to proof semantics.** Gold =
  "settled/proven money" only: commit chips, delta brackets, on-chain
  proof, favicon letter. Never decoration, never body text on web,
  max one carrier per view (foundations §5.3 rule travels).
- B — Demote to delta-only (deck charts); web drops gold (commit chip
  uses accent border instead — PROPOSAL, needs pair check).
- C — Kill gold; proof = accent blue family (single-hue system;
  highest change cost: deck stations, favicon, chips all retune).
- `fill:` if gold stays but should also mark something else (name it).

### Ground, surface & projector legibility

**Q4 — Ground commitment.** Evidence-forced note: a light web ground
needs darkened accent/proof steps that do not exist in today's tokens
(proof on paper = 1.50:1 — branding §1.3); inventing them is a redesign,
not a mapping.
- **A (Recommended) — Dark-primary both surfaces v1** (Plan 58 §D3,
  already shipped). Semantic layer built mapping-ready so a future
  light mapping is an addition, not a redesign. No
  `prefers-color-scheme` auto-switch.
- B — Dark deck + light web now (two semantic mappings in the landing
  slice; light steps are PROPOSALs needing full recompute).
- C — Light both (discards the deck's crafted dark identity; highest
  cost — not recommended by branding §4.5 or Plan 58).

**Q5 — Projector washout (Plan 58 R1) + surface contrast strengthening.**
Hairline borders (`0.09` alpha) and alpha cards lose presence on a
washed projector; text ratios are AAA and unaffected.
- **A (Recommended) — Land tokens value-identical; strengthen by token
  option, not by default.** The stronger border step already exists
  (`--border-strong 0.18`); landing slice exposes it, human projector
  check decides if hairline alpha rises (PROPOSAL: any new alpha ships
  with layered-stack pair ratios recomputed — card-over-ground-2 is
  the worst stack, Plan 58 §D3).
- B — Raise hairline alpha globally at landing (PROPOSAL value +
  recompute required before freeze).
- C — No strengthening ever; accept R1 residual risk for the demo.

### Typography

**Q6 ★ — Serif display voice: keep at UI scale?**
Deck law: serif ≥39px, italic gold-soft is the one emotional beat per
headline. Web deviation shipped: serif 32px app title, sans body.
- **A (Recommended) — Keep the split voice.** Serif = claim (deck
  headlines ≥39px; web title 32px), sans = evidence/body, mono =
  figures/hashes/money. This is the identity's main signal on both
  surfaces (foundations §1.5 pairing rationale).
- B — Serif on deck only; web headings go sans (web loses the voice;
  favicon `A` stays serif as the sole carrier — incoherent, listed
  for completeness).
- C — Sans-only everywhere (deck headlines retune to sans; retires
  the serif system — highest identity cost).

**Q7 — Faces: system stacks today vs vendored OFL?**
Today: identical system stacks in both files (zero files, offline-safe,
metric lottery on unknown machines). Vendoring = woff2 subset(s) in-repo
with `font-display: swap`, stacks kept as fallback, pt-BR glyphs
(`ç ã õ â ê`, `R$`, tabular numerals) verified in the exact build.
- **A (Recommended) — Keep system stacks in the landing slice** (token
  landing stays a pure governance change: zero visual delta, zero new
  files). Vendoring becomes its own frozen follow-up slice if wanted.
- B — Vendor now, in the landing slice: Source Serif 4 (display) +
  Inter *or* IBM Plex Sans/Mono (body/mono) — OFL 1.1, license texts
  in-repo, subset to Latin Extended-A. Kills the metric lottery at
  landing cost.
- C — Vendor serif only (display stability where it matters most:
  deck headlines + web title + favicon); sans/mono stay system.
- `fill:` font name(s) you already own/are licensed for, if any
  (branding pointer C1) — an owned licensed face outranks all above.

### Scale — spacing, radius, shadow

**Q8 — Scale ladders: keep today's web ladder, unify with deck, or
re-derive?** Today: space `8/16/24/32`; radius web `8/12/16` vs deck
literals `22/16/14/6/999`; shadows `auth`/`panel` as in §1.2.
- **A (Recommended) — Keep web ladder; deck radii enter as component
  tokens** (`--cmp-deck-station-radius: 22px` etc. — PROPOSAL names,
  values verbatim from `deck.css`). Landing changes zero rendered
  pixels; unification, if ever wanted, is a later visual slice.
- B — One unified radius ladder both surfaces (PROPOSAL ladder +
  per-surface mapping; touches deck station geometry — rehearsal risk).
- C — Re-derive from a reference (§2.4) — only with a named reference
  in `fill:` and a rendered-pixel diff accepted knowingly.

### Iconography & motion

**Q9 — Iconography: text glyphs, vendored SVG set, or emoji?**
Fact first: web UI copy today has **zero emoji** (§1.3 scan); glyphs
only (`⌄`, deck `✓`/`→`). Emoji in UI chrome render inconsistently
across OSes and drag in a color-font dependency — against the offline
law they are not recommended at any option below.
- **A (Recommended) — Adopt a small inline SVG set, vendored-pinned**
  (candidate: Lucide subset — send, chevron-down, retry/refresh,
  check, alert-triangle; ISC license verified at vendoring; subset
  files in `design/identity/assets/`). Glyph `⌄` retires first;
  emoji stays banned from UI chrome by rule.
- B — Stay glyph/text-only (zero new files; chevron/checks remain
  font-dependent text — the metric-lottery caveat applies to glyphs).
- C — Emoji for assistant/user content moments only (never chrome,
  never state carriers) — recorded so the ban's scope is explicit.
- `fill:` an icon set you already own/license (branding pointer F4).

**Q10 — Motion tokens: freeze today's literals, extend, or freeze?**
Today: chevron `120ms ease-in-out`, thinking dots `1.2s ease-in-out`
infinite (stagger 0/.2/.4s), panel show/hide instant (`hidden` attr);
deck camera `1.5s cubic-bezier(0.22,0.9,0.24,1)`, fragments `0.55s`.
- **A (Recommended) — Tokenize today's values verbatim** as
  `--motion-*` (duration/easing pairs per surface), `prefers-reduced-motion`
  guard mandatory (dots become static, transitions instant — Plan 66
  §3.3 already lists this as an adopt-by-freeze candidate). Panel
  expand/collapse stays instant in v1.
- B — A + panel transition (PROPOSAL: short height/opacity ease mirroring
  the 120ms chevron family; must ship with reduced-motion instant path).
- C — No motion tokens; literals stay per-file (recreates D-drift-1
  for motion — not recommended).

### Mark, name & favicon

**Q11 ★ — Mark/logo: keep the typographic tile, provide your own, or
wordmark-only?** Today: no symbol exists anywhere; web favicon is the
serif italic `A` tile (branding §5 Phase-2 fallback — placement rules,
no invented symbol). Deck has no favicon at all.
- **A (Recommended) — Keep typographic tile for v1 landing** (value-
  identical governance slice; favicon data URI regenerated from tokens
  per D-drift-7). If you later provide mark files, they enter via
  `design/identity/assets/` as a frozen follow-up — agents invent none.
- B — Provide your mark now: `fill:` path/link to source files
  (SVG master + mono/reverse variants + 16/32px cut — branding
  pointers A1/A2/A6). Landing slice wires it to both surfaces.
- C — Wordmark-only system (name set in display face; favicon = first
  letter tile without the rounded square, or no favicon on deck).
- `fill:` personal-vs-project mark scope if B (branding pointer A5).

**Q12 — Name/title unification.** Two tab titles today (§1.3).
- **A (Recommended) — One pattern, both surfaces:** project primary +
  product subtitle — web keeps `desafio-2 — Agente x402`; deck title
  aligns to the same pattern (exact string is your fill below; deck
  copy is pt-BR user-facing text, frozen verbatim once chosen).
- B — Keep both titles as-is (two names, zero cost, known split).
- C — Personal name primary everywhere (PROPOSAL string in `fill:`).
- `fill:` exact title strings if A or C.

### Density & accessibility floor

**Q13 ★ — Chat density: comfortable (today) vs compact?**
Today: bubbles padding `16px 12px`, list gap `14px`, transcript padding
`24px`, panels `24px` — comfortable, demo-legible at distance.
- **A (Recommended) — Comfortable (keep).** Matches projector/demo use
  and Linear-calibrated restraint (§2.2); density tokens exist so a
  compact variant later is a value change, not a refactor.
- B — Compact chat (PROPOSAL: denser gaps/paddings via `--space-*`
  steps only — e.g. transcript/bubble rhythm drops one step; laptop-
  first, projector-second trade-off accepted knowingly).
- C — Comfortable deck / compact web split (two density mappings).

**Q14 — Accessibility floor (binding).**
- **A (Recommended) — AA floor + AAA-target:** every rendered
  text/background pair ≥4.5:1 (AA, binding gate-shaped claim), and
  identity text tokens (primary/secondary/accent-text/proof) held at
  ≥7:1 (AAA) as today — the foundations §5.3 stance. Color never sole
  carrier (badges keep text, toggles keep `aria-expanded`).
- B — AA only (4.5:1 everywhere; permits `#4d8dff`-class steps —
  coherent only with Q2=B).
- C — AAA everywhere including muted/meta (forces `--muted` lighter
  than today — PROPOSAL step + recompute; helper text gets louder).

### Governance — home, mechanism, color-space parity

**Q15 — Token home + consumption mechanism (Plan 66 Q7 = YES already
given; this settles *how*).** Recommended home per branding §4.1:
`design/identity/tokens.css` — path-neutral, importable by Vite (web)
and `<link>` (deck, works from `file://`), promotable to a package later
without renaming tokens.
- **A (Recommended) — `design/identity/tokens.css` + direct consumption**
  (Option A in §4.2: web `import` in `main.tsx`, deck `<link>` before
  `deck.css`; `styles.css` `:root` copy deleted). Single source,
  duplication surface *shrinks* (see §4.2 gate note).
- B — Same home + copy-script (Option B: generated `:root` block) —
  only if a consumer cannot import; generated-file exclusion from the
  duplication gate becomes its own decision.
- C — Same home + CSS `@import` from both consumers (Option C) —
  single source but cascade-order fragile; fallback only.
- `fill:` alternative path if you reject `design/identity/`.

**Q16 — Color-space parity at landing: hex + OKLCH, or hex-only v1?**
Deck already ships both (§1.1); web v0 shipped hex-only (Plan 58 §D3).
Print canonical is hex either way.
- **A (Recommended) — Hex + OKLCH `@supports` parity from day one** in
  the root file (deck values verbatim; web gains parity for free via
  the shared file; alpha tokens stay hex-layer as today).
- B — Hex-only v1 (Plan 58 stance kept); OKLCH parity added when a
  consumer actually needs it.

---

## 4. Proposed root `tokens.css` structure + migration path

*Structure proposal only — the file is created by the coder slice after
your §3 answers freeze (ADR 0005 §3). Values shown are today's in-tree
values carried verbatim where Q-recommendations say "keep"; anything
else is labeled PROPOSAL.*

### 4.1 Layers (branding §4.2 tiers, adapted to plan-58 names)

```
design/identity/
  tokens.css        ← ONLY file allowed raw hex / oklch() values
  assets/           ← human mark (Q11=B: logo.svg master + spec-sheet variations, §1.3.1) + Q9 icon subset, when landing slice creates them
  guidelines.md     ← application rules; created with the landing slice
```

| Tier | Naming | Owns | Consumed by |
|---|---|---|---|
| **1 Primitive** | `--{family}-{step}` | Raw hex/OKLCH steps (ink/paper/blue/gold steps) | Semantic tier only |
| **2 Semantic** | `--{role}-{property}` | Jobs per surface: **ground/surface** (`--surface-ground`, `--surface-ground-2`, `--surface-card`), **text** (`--text-primary/secondary/muted`, `--text-on-brand`), **accent** (`--accent-text`, `--accent-brand`), **proof** (`--proof`, `--proof-soft`), **state** (`--danger`, `--warning-*`, `--clarification-*`, `--success` PROPOSAL-if-Q-needs), **border** (`--border-hairline/strong`) | Web + deck components |
| **3 Component** | `--cmp-{surface}-{part}` | Surface bindings: `--cmp-bubble-{user,assistant}-surface`, `--cmp-avatar-surface`, `--cmp-deck-{station,card,checks}-radius`, deck glow/path alphas *or retired* (your Q8) | The one component each |
| **Scale** | `--space-*`, `--radius-*`, `--shadow-*`, `--font-*`, `--motion-*` | 8px-unit spacing, radius ladder, shadows, type stacks, motion durations/easings (Q10) | Everyone |

Skeleton (**PROPOSAL** — names/order for your approval in Q15; values =
today's verbatim, so landing is pixel-identical):

```css
/* design/identity/tokens.css — canonical visual identity tokens.
   ONLY file allowed raw hex/oklch values. Consumers: apps/web (Vite
   import), presentation deck (<link>). Print canonical = hex.
   Contrast pairs (WCAG 2.2, on --surface-ground): text-primary 15.96,
   text-secondary 14.21, text-muted 7.80, accent-text 7.80, proof 10.65,
   proof-soft 14.20 — recompute on ANY value change (Plan 70 §1.1). */
:root {
  /* Tier 1 — primitives (hex canonical) */
  --color-ink-900: #07090d;  --color-ink-800: #0d1117;
  --color-paper-50: #e8e6df; --color-paper-100: #d6dae1;
  --color-grey-muted: #9aa3ad; --color-blue-text: #6aa2ff;
  --color-blue-brand: #0052ff; --color-gold-proof: #e8b64c;
  --color-gold-soft: #f5d78a;
  /* Tier 2 — semantic (web names = Plan 58 §D3, kept) */
  --surface-ground: var(--color-ink-900);
  --surface-ground-2: var(--color-ink-800);
  --surface-card: rgba(255, 255, 255, 0.045);
  --text-primary: var(--color-paper-50);
  --text-secondary: var(--color-paper-100);
  --text-muted: var(--color-grey-muted);
  --accent-text: var(--color-blue-text);
  --accent-brand: var(--color-blue-brand);   /* graphic only — never text */
  --text-on-brand: #ffffff;
  --proof: var(--color-gold-proof);
  --proof-soft: var(--color-gold-soft);
  --border-hairline: rgba(255, 255, 255, 0.09);
  --border-strong: rgba(255, 255, 255, 0.18);
  /* state tier: --danger/--warning-*/--clarification-*, bubble/avatar
     surfaces — values verbatim from styles.css:18-28 (Q3/Q-inventory) */
  /* Scale tier: --font-*, --space-*, --radius-*, --shadow-*, --motion-*
     — values verbatim from styles.css:29-42 + deck literals per Q8/Q10 */
}
@supports (color: oklch(0 0 0)) { /* OKLCH parity per Q16 — deck values verbatim */ }
```

Deck-side mapping note: `deck.css` keeps its local names (`--ground`,
`--serif`, …) as *aliases* bound to semantic tier, or migrates to
semantic names directly — coder-slice detail, frozen with Q15; either
way raw hex lives only in `tokens.css` (the `#fff`/`#79828e`/`#05070a`
literals of D-drift-5 are tokenized as component/primitive steps or
retired with your Q8 answer).

### 4.2 Migration mechanisms (single source; duplication-gate implications)

Duplication context: the jscpd gate runs at **<0.8%** and landed at
0.75% after Plan 64 (Plan 65) — headroom is thin, and generated trees
(`node_modules`/`dist`) must be removed before gate runs or the gate
reads artifacts and false-fails (Plan 58 §D7 hygiene). The hand-copied
`:root` block in `styles.css` is exactly the clone surface a second
writer (skill pilot, Q9/Q11 slices) would grow.

| Option | Mechanism | Duplication/copy risk | Verdict |
|---|---|---|---|
| **A (Recommended, Q15=A)** | Web: `import "../../design/identity/tokens.css"` before `styles.css` in `main.tsx`; `:root` copy **deleted** from `styles.css`. Deck: `<link>` to tokens before `deck.css` in `index.html`. | Removes the copy entirely — clone surface *shrinks*; one file to audit | Adopt |
| B | Build/copy script generates the `:root` block into `styles.css` (checked in, `DO NOT EDIT` header) | Generated copy re-creates clone surface; usable only with a duplication-gate exclusion for the generated file (= gate-policy change, separate decision + ADR-grade care) | Only if A is blocked |
| C | CSS `@import` of `tokens.css` from both consumers | No copy (gate-safe), but `@import` must precede all other rules and behaves differently across Vite bundling vs static `file://` deck hosting — cascade fragility | Fallback |

**Anti-drift governance landing with the file** (branding §4.5/Phase 5):
grep gate failing on raw hex/`oklch(` outside `design/identity/tokens.css`
in `apps/web/src/**` and `presentation/slides/**`; changed text-token
values require the contrast-pair comment recompute (header carries the
ratios); token names frozen at your freeze — renames are breaking
changes for both consumers. Favicon data URI is regenerated from token
values in the same slice (D-drift-7), with the existing favicon test
extended to assert the token-derived fills.

**Landing sequence (for the coder slice your answers will freeze):**
1. §3 answers frozen (this brief's §5 record) → specifier turns them
   into the landing slice spec (values verbatim per Q1–Q16 defaults).
2. Create `design/identity/tokens.css` (+ `guidelines.md` stub) per §4.1.
3. Web slice: import tokens, delete `styles.css` `:root` copy, extend
   favicon test; deck slice (sequenced, path-disjoint per Plan 19):
   `<link>` tokens, alias/tokenize literals (D-drift-5), zero rendered
   pixel delta asserted by screenshot evidence (Plan 66 §5 handoff
   bundle — evidence, never a gate claim).
4. Gates: web tests/typecheck/build + bundle secret grep; Python
   `/gates` after artifact hygiene; anti-drift grep green.
5. *Then* Plan 66 E1 pilot (`frontend-design`) is unblocked — its
   output maps to this one canonical file (Plan 66 Q7).

---

## 5. Decision record template (fill in and hand back)

Copy this block, answer per Q-id, return it (or reply `Qn: …` inline —
equivalent). One record per freeze; amendments append a dated record,
never edit history (ADR 0005 §3 freeze discipline).

```
VISUAL IDENTITY DECISIONS — record 1
date: ____  answers-against: docs/plans/70-visual-identity-brief.md §3

Q1  brand blue #0052ff ......... A keep-graphic-only | B kill | C large-text | fill: ____
Q2  accent-text step ........... A #6aa2ff AAA      | B #4d8dff AA  | C fill: ____
Q3  proof gold semantics ....... A proof-only       | B delta-only  | C kill | fill: ____
Q4  ground commitment .......... A dark-primary     | B dark+light  | C light
Q5  projector strengthening .... A token-option     | B raise-alpha | C none
Q6  serif display voice ........ A keep split       | B deck-only   | C sans-only
Q7  typefaces .................. A system stacks    | B vendor OFL  | C serif-only | fill: ____
Q8  scale ladders .............. A keep+component   | B unified     | C fill: ____
Q9  iconography ................ A SVG set          | B glyphs-only | C emoji-content-only | fill: ____
Q10 motion tokens .............. A tokenize-verbatim| B +panel-ease | C none
Q11 mark/favicon ............... A typographic-tile | B own-mark    | C wordmark-only | fill: ____
Q12 name/titles ................ A unify-pattern    | B keep-both   | C personal | fill: ____
Q13 chat density ............... A comfortable      | B compact     | C split
Q14 accessibility floor ........ A AA+AAA-target    | B AA-only     | C AAA-all
Q15 token home/mechanism ....... A direct-import    | B copy-script | C @import | fill: ____
Q16 OKLCH parity ............... A hex+OKLCH        | B hex-only-v1

palette references (links/names, §2 or own): ____
must-avoid list (hues/brands): ____
notes / verbatim quotes: ____
```

| Q-id | Human answer (verbatim) | Date | Notes |
|---|---|---|---|
| Q1 | A — take recommended path | 2026-12-14 | keep `#0052ff` graphic-only |
| Q2 | A — take recommended path | 2026-12-14 | `#6aa2ff` AAA step kept |
| Q3 | A — take recommended path | 2026-12-14 | gold = proof semantics only |
| Q4 | A — take recommended path | 2026-12-14 | dark-primary both surfaces v1 |
| Q5 | A — take recommended path | 2026-12-14 | token-option strengthening; projector check human-side |
| Q6 | A — take recommended path | 2026-12-14 | serif-voice split kept |
| Q7 | A — take recommended path | 2026-12-14 | system stacks at landing; vendoring = follow-up slice |
| Q8 | A — take recommended path | 2026-12-14 | keep web ladder; deck radii as component tokens |
| Q9 | A — take recommended path | 2026-12-14 | vendored-pinned inline SVG set (Lucide subset candidate); no emoji in chrome |
| Q10 | A — take recommended path | 2026-12-14 | tokenize today's motion literals verbatim; reduced-motion mandatory |
| Q11 | **B — own mark provided** (overrides recommended A) | 2026-12-14 | `logo.svg` master + `logo_design.jpeg` spec sheet (4 panels: dark master / mono-light / reverse-dark / 16+32 favicon cuts — inventory §1.3.1) transferred to this branch via `docs/references/` 2026-12-14; landing home `design/identity/assets/`. Landing slice derives mono/reverse SVGs + favicon cuts from master; mark used byte-identical unless human says recolor |
| Q12 | A — take recommended path | 2026-12-14 | unify title pattern; exact deck title string frozen in landing spec |
| Q13 | A — take recommended path | 2026-12-14 | comfortable density kept |
| Q14 | A — take recommended path | 2026-12-14 | AA binding floor + AAA-target identity tokens |
| Q15 | A — take recommended path | 2026-12-14 | `design/identity/tokens.css` + direct consumption (Option A, §4.2) |
| Q16 | A — take recommended path | 2026-12-14 | hex + OKLCH `@supports` parity from day one |

Record 1 (copy-paste form, filled): Q1 A · Q2 A · Q3 A · Q4 A · Q5 A ·
Q6 A · Q7 A · Q8 A · Q9 A · Q10 A · **Q11 B (own mark provided)** ·
Q12 A · Q13 A · Q14 A · Q15 A · Q16 A. Human verbatim instruction:
*"all questions looking good, you can take recommended paths for all
16. ive uploaded svg logo and a jpeg spec sheet with variations to
@docs/references/ so do the best you can with that"* (2026-12-14).

---

## Handoff

```
goal: DOCS-ONLY visual identity brief (Plan 70) — current-state token
      inventory + mainstream reference set + 16-question human
      questionnaire + proposed root tokens.css structure/migration +
      decision record template; human fills in decisions himself
acceptance: human answers §3 Q1-Q16 (Plan 66 Q7 YES already given:
      root tokens land before any E1 skill pilot); NO code/token file
      created by this doc (ADR 0005 §3)
diff: docs/plans/70-visual-identity-brief.md only (branch
      docs/identity-token-brief; commit+push+PR per brief, never merge)
gates: N/A (docs-only brief; claims anchored to in-tree files read
      2026-12-14 — deck.css current canon, styles.css Plan 58 mapping,
      favicon/titles, emoji scan zero hits in apps/web/src)
loops: 0
questionnaire count: 16 (Q1-Q16; taste-critical ★: Q1, Q3, Q6, Q11, Q13)
pending: decision record 1 FROZEN (all-A + Q11=B own mark; assets in
      branch via docs/references/, landing home design/identity/assets/)
      -> specifier landing-slice spec (incl. §1.3.1 derivations: mono/
      reverse SVGs, 16/32 favicon cuts, green verified-state token
      PROPOSAL + pair recompute) ->
      coder tokens.css slice (Q15=A direct consumption) -> cleaner/
      architect/hardender/qa on gate output -> Plan 66 E1 pilot unblocked
risks: R4 copy-drift grows with every new writer until landing
      (mitigated by Q15=A single source); projector washout R1 stays
      human-checked, not a gate (Q5); any non-A answer on Q1/Q2/Q3/Q4
      needs PROPOSAL pair recompute before freeze — values are never
      invented inside a code slice
headline: dark-primary canon is evidence-forced today (AAA pairs);
      this brief freezes NOTHING — it makes the human's 16 answers
      quick, informed, and binding
```

---

## 6. Landing outcome (2026-12-14, slice/identity-tokens)

Record 1 (§5) executed exactly: Q1–Q10, Q12–Q16 = A, Q11 = B (own mark).

- **Canonical file:** `design/identity/tokens.css` is the ONLY file
  allowed raw hex/`oklch()` — primitive/semantic/component/scale
  tiers per §4.1, hex + OKLCH `@supports` parity at primitive level
  (Q16=A), motion tokens verbatim (Q10=A), deck radii/glows/paths as
  `--cmp-deck-*` component tokens (Q8=A). `design/identity/guidelines.md`
  stub landed with the application laws.
- **Consumption (Q15=A direct):** web `styles.css` line 1
  `@import "../../../design/identity/tokens.css"` (local `:root`
  copy deleted; Vite resolves outside-root import with zero config
  change — build-proven); deck `deck.css` line 1 same relative
  `@import` (works from `file://`; local `:root`/`@supports` deleted,
  deck aliases `--ground/--serif/…` bound in tokens.css, every hard
  literal tokenized). Anti-drift: `apps/web/src/tokens.test.ts`
  asserts zero raw hex / zero `oklch(` in both consumers + exactly
  one tokens import each — the mechanical kill for D-drift-1.
- **Mark (Q11=B):** `design/identity/assets/logo.svg` byte-identical
  to `docs/references/logo.svg` (cmp-verified); mono (black/white)
  + reverse-mono (white/dark) derivations are recolor-only, geometry
  unchanged (spec-sheet panels 02/03); `favicon-32.svg`/`favicon-16.svg`
  cuts (width/height attrs, 512 viewBox, colors/geometry unchanged);
  web tab icon now `/favicon.svg` (32 cut in `apps/web/public/`),
  updated `favicon.test.ts` contract. Master colors stay artwork —
  byte-identical regardless of tokens.
- **Green (`#2EA043`) NOT adopted:** §5 Q2/Q3 never adopted it; §1.3.1
  leaves it PROPOSAL. Gold `#e8b64c` keeps proof-only semantics
  (Q3=A). Green lands ONLY as unused candidate `--state-verified`
  (+ `--color-verified` primitive with OKLCH parity) — zero consumers
  (grep-proven); adoption needs an explicit human say-so + pair
  recompute (5.61:1 on `#0D1117` recorded in §1.3.1).
- **Follow-ups NOT in this slice (recorded, not silently dropped):**
  Q12=A title-pattern unification (deck `<title>` unchanged here —
  out of landing-slice touch scope); Q9=A Lucide inline-SVG subset
  vendoring (guidelines note; glyphs remain); projector-strengthening
  human check (Q5=A token-option — `--border-strong` exposed in
  tokens); chat-surface screenshot (login + deck-title evidence
  captured pre/post; chat needs auth/backend — coordinator re-shoots
  post-merge).
- **Gauntlet evidence:** coder → cleaner (zero edits; duplication
  FAIL diagnosed as preserved `.vite` artifact cache, resolved by
  hygiene rerun) → QA independent PASS. Web: 15 files / 122 tests
  green, typecheck 0, build 0, bundle secret grep NONE (real
  secret-material patterns; broad `password=` false-positives on
  minified Amplify). Python aggregate: `PASS test / lint /
  complexity / deps / duplication (0.71%) / mutation`, exit 0.
  Screenshots: login max pixel delta 5/255 (mean 0.005); deck
  new-vs-original diff inside the original-vs-original
  nondeterminism band (film grain/camera) — controlled comparison,
  visually identical title station.
