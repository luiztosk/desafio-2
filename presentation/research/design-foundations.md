# Design foundations — from print canon to a v2 design system for this deck

**Status:** research only (no slide/code changes). **Date:** 2026-12-13.
**Scope:** critique `presentation/slides/index.html` + `assets/deck.css` (v1,
branch `docs/presentation-deck`, PR #49) against established typography,
color, chart, and presentation-craft literature, and specify a decision-ready
v2 design system for *this* deck (7-minute enunciate format:
problema 1′ → solução 2′ → resultado 3′ → perguntas 1′; pt-BR content
unchanged — this is form, not message).

**Evidence discipline (per ADR 0005 §4: a summary never replaces gate
output).** Sources are marked **[F]** firsthand-consulted in this research
session or **[S]** known via reliable secondary literature/reviews and cited
by bibliographic record only. Where a number was *computed* for this deck
(contrast ratios, OKLCH conversions, measure estimates), the method and the
local computation are stated so a reviewer can recompute it. Book claims
marked [S] were not quoted from a physical copy in this session; treat them
as well-attested positions, not page-verified quotations.

Firsthand [F] in this session:

- WCAG 2.2 Understanding SC 1.4.3 (Contrast Minimum) — W3C WAI,
  <https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html>:
  AA = 4.5:1 normal text, 3:1 large text (≥18 pt / 14 pt bold ≈ 24 px /
  18.5 px); AAA = 7:1. Relative-luminance formula and the rationale
  (3:1 base × 1.5 for ~20/40 acuity = 4.5:1) are stated there.
- MDN, “`oklch()` CSS function” — <https://developer.mozilla.org/en-US/docs/Web/CSS/color_value/oklch>
  (modified 2026-08-27): OKLCH L is *perceived* lightness 0–1, C chroma,
  100% = 0.4; hue angles differ from HSL; widely available since May 2023;
  the linear-lightness step is the reason gradients/tints behave evenly.
- The v1 deck itself (`index.html`, `deck.css`, `deck.js`), `script.md`,
  `data.md`, `research/trends.md`, `README.md` — read in full. All v1
  dimensions/colours cited below are taken verbatim from those files.

Everything else is [S] unless noted. That distinction is deliberate: the
canon is old and stable, but honesty about *how* it was consulted matters
more than pretending to page-level verification.

---

## 0. What v1 is, in one paragraph (the artefact under critique)

Eight stations on one zoomable canvas (impress-style camera in `deck.js`:
`#world` transform transition 1.5 s `cubic-bezier(0.22, 0.9, 0.24, 1)`,
stations 1180 px / 1320 px wide, slight rotations −2°…+2°, scales 1–1.15,
overview jump at scale 3.6). Dark ink ground `#07090d`/`#0d1117`, paper
`#e8e6df`, Base blue `#0052ff` + soft `#4d8dff`, gold `#e8b64c` + soft
`#f5d78a`; serif display stack `"Iowan Old Style", "Palatino Linotype",
Palatino, Georgia, serif`, system sans, ui-monospace. Cards in a 3-col
grid (20 px gap), a 4-node flow with `→` arrows, fragment reveals
(4 flow nodes, 4 security checks), two animated KPI bars (100 % vs
98.6 %), film grain, a dotted gold journey path, HUD/progress, and a print
stylesheet. Timing: 6 min talk + 1 min Q&A across 8 stations plus
8 fragment clicks ≈ 15–16 advances in 360 s ≈ **one beat every ~23 s**
on average — but unevenly (Problema gets 60 s for one station; Resultado
gets 180 s for demo + KPI + proof).

The v1 instincts are good (restraint, serif display, tabular numerals,
captioned simulated data, reduced-motion support). The findings below are
about *systematising* what v1 does by feel — and fixing three measurable
defects: blue text contrast, ad-hoc type sizes, and a KPI bar pair whose
difference is physically invisible.

---

## 1. Typography & typesetting canon → CSS

### 1.1 Bringhurst — measure, leading, scale [S]

Robert Bringhurst, *The Elements of Typographic Style* (Hartley &
Marks, 1992; 4th ed. 2012) is the modern typesetter's canon. Three
usable rules:

- **Measure:** 45–75 characters per line for continuous text (Bringhurst:
  “the perfect rate is 66 characters”; fewer than 45 is hard work, more
  than 75 is punishing). For slides the analogue applies to *body and
  notes copy*, not to display lines (which are intentionally 1–3).
- **Leading (line-height):** proportional to measure and type size —
  roughly 120–145 % for set text; display type tightens toward 0.95–1.1.
- **Geometric scales:** size steps and page proportions should follow a
  consistent ratio (Bringhurst discusses 1.125 minor second through the
  golden ratio 1.618, and classic page canons); arbitrary jumps look
  arbitrary because the eye reads ratio, not pixels.

**v1 measured against Bringhurst** (computed this session from
`deck.css`; average glyph advance ≈ 0.5 em for sans, ≈ 0.48 em serif —
an estimate, stated as such):

| Role | v1 size | Where it lands | Measure estimate |
|---|---|---|---|
| h1 | 104 px / lh 1.02 | display ✓ | 1–3 lines, fine |
| h2 | 64 px / lh 1.08 | display ✓ | 2 lines, fine |
| big-number | 58 px | ≈ h2 but inconsistent | — |
| sub | 25 px / 1.5 | body-adjacent | full-width lines up to ~80 ch (manual `<br>` break saves it) |
| card p | 20 px / 1.55 | body | card ≈ 330 px ⇒ ~33 ch — **too short** for prose (acceptable for captions, tiring for sentences) |
| footnote | 18 px / default lh | body | 1180−116 ≈ 1064 px ⇒ **~118 ch — far over 75** |
| small/labels | 14–17 px, ls 0.18–0.22 em | micro-labels | tracking huge; see §1.4 |

Concrete defects:

1. **Footnote measure ~118 ch.** `presentation/data.md` honesty lines are
   the most information-dense text in the deck and they run edge-to-edge.
   Bringhurst's 45–75 ch cap ⇒ `max-width: 65ch` on `.footnote` (and
   `max-inline-size: 62ch` is the modern property name; `ch` is fine).
2. **No modular scale.** Consecutive ratios in v1: 104/64 = 1.625,
   64/58 = 1.10, 58/30 = 1.93, then 1.20, 1.14, 1.10, 1.11, 1.06, 1.06,
   1.07, 1.07. Sizes are individually plausible but collectively
   unprincipled — the classic symptom Bringhurst warns against. A
   reviewer cannot tell whether 25 px (sub) vs 22 px (checks) vs 20 px
   (card) is a system or a drift.
3. **Leading is fine where it exists** (1.5–1.55 body, 1.02–1.08 display)
   but `.footnote`, `.small` and HUD rely on browser defaults — the
   rhythm breaks exactly on the provenance lines.

### 1.2 Lupton — type as voice and hierarchy [S]

Ellen Lupton, *Thinking with Type* (Princeton Architectural Press, 2004;
2nd ed. 2010): typefaces have “voices”; hierarchy is created by *contrast
between* levels (size + weight + case + spacing), not by making everything
slightly bigger. Lupton's practical corollaries used here: (a) pair a
display serif with a neutral text sans only if the sans is quiet —
otherwise the pairing reads as two competing headlines; (b) uppercase
micro-labels need tracking compensation (they read smaller and lighter at
the same nominal size, so letterspacing ~0.15–0.25 em — v1's 0.18–0.22 em
is in range); (c) italics in a serif are a *tone* signal, which v1 already
exploits well (`<em>` in gold italic is the emotional beat of each h2).

### 1.3 Müller-Brockmann — the grid as order [S]

Josef Müller-Brockmann, *Grid Systems in Graphic Design* (Niggli, 1981):
the grid is “an ordering system” — fields, margins and gutters derived
from one unit, so that *any* element (caption, chart, footnote) lands on
the same skeleton in print or screen. Two transferable ideas for a
zooming canvas: (1) margins/gutters should be **multiples of a single
unit** (here: an 8 px baseline unit fits v1's 20 px body text at
lh 1.5 = 30 px ≈ 4 units); (2) the classic book canon (van de Graaf
construction: margins in ratio inner : top : outer : bottom = 2 : 3 : 4 : 6
[S, widely reproduced]) must be **adapted, not copied**, to landscape:
at 1280×800 (the `deck.js` reference frame, `k = min(w/1280, h/800)`) the
literal book canon would surrender ~33 % of height to the bottom margin —
correct for a portrait codex, wrong for a projected slide. §5 gives the
adapted field math.

### 1.4 Tschichold & the specimen tradition [S]

Jan Tschichold, *Die neue Typographie* (1931; Eng. *The New Typography*,
U. of California Press, 2006): asymmetry, sans-serif functionalism, rules
as structure. The specimen tradition (Bodoni/Giambattista Bodoni's
*Manuale*, 1818; Bauer foundry specimens) adds the display lesson: **a
high-contrast serif at large size is a poster voice, not a text voice** —
hairlines vanish at small sizes and under projection. v1's use (serif only
for h1/h2/big-number, never below 58 px) is exactly right and should be
kept as a rule: serif is never set below ~2× body size.

### 1.5 The Georgia/system stack, critiqued

v1: `--serif: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif`;
`--sans: "Avenir Next", "Segoe UI", system-ui …`. Problems (all concrete,
all fixable without downloads):

- **Metric instability across machines.** “Iowan Old Style” exists only on
  Apple platforms; “Palatino Linotype” only on Windows; Georgia everywhere
  but with different x-height feel. On the unknown presentation laptop the
  display face — the deck's main identity signal — is whichever fallback
  happens to exist. Müller-Brockmann grids assume the field, not the font,
  is stable; v1's hand-tuned `<br>` breaks assume the font *is* stable.
  Those two assumptions collide.
- **No tabular-proof text face guarantee:** `.big-number` uses serif with
  `tabular-nums`, but Georgia's figures/oldstyle behaviour varies; mono is
  correctly reserved for hashes/labels.
- **Offline-safe ≠ system-only.** The constraint is “no CDN at showtime”,
  not “no vendored font”. OFL fonts vendored as `woff2` in
  `presentation/slides/assets/fonts/` are offline-safe and *more*
  reproducible than the system lottery. Licence flags: SIL Open Font
  License 1.1 permits vendoring/redistribution with the licence text
  retained and prevents selling the font itself — all candidates below
  are OFL 1.1 (verify the exact licence file at vendor time; do not rely
  on this paragraph as legal advice):

| Candidate | Role | Why for *this* deck | Risk |
|---|---|---|---|
| **Source Serif 4** (SIL, OFL) | display/headlines | designed for screen+print, true italics, optical sizes; quieter than Bodoni-like faces | +~90 KB/weight woff2 |
| **Fraunces** (Undercase Type, OFL) | display alt | soft wonk axis = “printed artefact” direction (§5C) | characterful; test at 64–104 px |
| **Inter** (Rasmus Andersson, OFL) | text/UI | tabular figures by default, designed for UI at small sizes | ubiquitous — pair carefully |
| **IBM Plex Sans + Plex Mono** (IBM, OFL) | text + mono | one superfamily: sans/mono share skeletons; strong pt-BR glyph coverage | — |
| **Newsreader** (Production Type, OFL) | serif alt | newspaper voice for *result* stations | no heavy weights |
| Keep **Georgia/system** | zero-vendor fallback | zero risk, already shipped | metric lottery (above) |

pt-BR coverage: all candidates above include Latin Extended-A; confirm
`ç ã õ â ê` and the `R$` glyph in the exact vendor build (subset) before
adopting.

**Serif/sans pairing rationale (decision):** keep the v1 *concept*
(serif = claim/voice, sans = evidence/body, mono = proof/figures) — it is
Lupton-correct — but fix the *implementation*: either (a) vendor one OFL
serif + one OFL sans (+ mono) with `font-display: swap` and `@font-face`
fallbacks ending in the current system stack, or (b) accept the lottery
and remove hand `<br>`s in favour of `text-wrap: balance` on h1/h2 so
reflow is graceful on any fallback. §5 recommends (a) for direction B/C,
(b) is the conservative floor.

---

## 2. Colour canon → palette system

### 2.1 Albers — relativity first [S]

Josef Albers, *Interaction of Color* (Yale U. Press, 1963; revised ed.
2013): “colour deceives continually” — a colour's identity is its
*behaviour on its ground*. Direct consequence for this deck: **never
evaluate a token in isolation; evaluate every text/data colour on the
actual near-black ground and on the card fill** (`rgba(255,255,255,0.045)`
over `#07090d`). v1's blue was almost certainly chosen as a brand swatch
(Base blue) and then used as *text* (card `h3` labels, progress gradient)
without that Albers test. The numbers below are that test.

### 2.2 Itten, Munsell, Ostwald, Chevreul [S]

- Johannes Itten, *Kunst der Farbe* (1961): seven contrasts (light–dark,
  hue, saturation, complementary, warm–cool, simultaneous, qualitative).
  v1 is essentially **light–dark + warm–cool**: cold blue vs warm gold on
  near-black — a legitimate Itten pairing, and the reason the deck reads
  as “fintech cold, settlement warm”. The weakness is *quantity*: gold is
  used for kickers, italics, numbers, arrows, checks, path, progress —
  i.e. for everything emphatic — so its qualitative contrast saturates.
  Itten's remedy: reserve the warm accent for the *one* claim per station.
- Munsell (A. H. Munsell, 1905ff.) and Ostwald (1917ff.) systems:
  value/chroma/hue organised so equal steps look equal. Their CSS
  descendant is OKLCH (§2.3). Lesson: build tints by changing *perceived
  lightness* (OKLCH L), not by adding white in sRGB (which shifts hue —
  v1's `#4d8dff` “soft blue” is exactly an sRGB white-mix and its hue has
  drifted: OKLCH H 263° → 261°, C 0.263 → 0.182, computed below).
- Chevreul (1839) simultaneous contrast: adjacent colours push each
  other apart. On the dark ground, saturated blue `#0052ff` looks
  *more* electric than the same hex on white, and gold's warmth is
  amplified — v1 benefits from this accidentally. It also means the
  blue→gold bar gradient (§3) shifts apparent lightness along its length
  (Helmholtz–Kohlrausch effect [S]): hue gradients are not neutral
  containers for data.

### 2.3 Modern layer: WCAG math + OKLCH [F]

- **WCAG 2.2 SC 1.4.3** [F, §header]: AA 4.5:1 (normal) / 3:1 (large);
  AAA 7:1. Formula: relative luminance from linearised sRGB.
- **CSS Color 4 OKLCH** [F, MDN]: perceptually-uniform-ish L/C/H;
  `L` steps look even across hues (unlike HSL `L`). Browser support is
  baseline-wide since May 2023 [F, MDN] — on the presentation laptop, ship
  hex fallback first, `oklch()` second (`@supports` or cascade order).
- **Colour-vision deficiency:** Okabe & Ito's palette (Masataka Okabe &
  Kei Ito, 2002/Society for Information Display — widely reproduced [S];
  also in Bang Wong, “Points of view: Color blindness”, *Nature Methods*
  8, 441 (2011), DOI:10.1038/nmeth.1618 [S]) and Paul Tol's qualitative
  schemes (2012, <https://personal.sron.nl/~pault/> [S]) exist so that
  *categorical* encodings survive deuteranopia/protanopia. For this deck
  only two series are ever plotted, hue is never the sole carrier
  (labels + values are always printed) — so the binding constraint is
  luminance contrast, not hue separation. Still, *if* a third series is
  added (e.g. per-case bars, §3), its colours must come from Okabe–Ito/Tol
  lightened for the dark ground, not invented.

### 2.4 Audit: current palette, computed

Method (this session, Python, WCAG 2.2 formula from the [F] source above;
OKLCH via the standard sRGB→linear→OKLab transform): ratios are foreground
on `--ink #07090d` (worst case) and on `--ink-2 #0d1117`.

| Token | Hex | OKLCH (computed) | vs `#07090d` | vs `#0d1117` | WCAG verdict |
|---|---|---|---|---|---|
| ink | `#07090d` | 0.139 0.010 262° | — | — | ground |
| paper | `#e8e6df` | 0.925 0.010 94° | 15.96 | 15.15 | AAA ✓ |
| muted | `#9aa3ad` | 0.711 0.018 251° | 7.80 | 7.40 | AAA ✓ (small text ok) |
| body `#d6dae1` | `#d6dae1` | 0.887 0.011 262° | 14.21 | 13.50 | AAA ✓ |
| **blue** | **`#0052ff`** | **0.528 0.263 263°** | **3.46** | **3.29** | **AA-large only ✗ normal text** |
| blue-soft | `#4d8dff` | 0.658 0.182 261° | 6.23 | 5.92 | AA ✓ / AAA ✗ |
| gold | `#e8b64c` | 0.802 0.134 83° | 10.65 | 10.12 | AAA ✓ |
| gold-soft | `#f5d78a` | 0.887 0.102 89° | 14.20 | 13.49 | AAA ✓ |
| ink on gold (phase pill) | `#07090d`/`#e8b64c` | — | 10.65 | — | AAA ✓ |
| white on blue | `#ffffff`/`#0052ff` | — | 5.75 | — | AA ✓ (if ever used) |

**Findings:**

1. **The brand blue fails as text.** `#0052ff` at 3.46:1 passes AA only
   for large text; v1 sets it at 14 px uppercase (card `h3`, `.n` numerals
   use gold, but `h3` uses blue-soft — see next) and in gradient fills.
   Albers + WCAG agree: keep `#0052ff` as a *fill/graphic brand mark*,
   never as small text. Text-blue must be blue-soft or lighter.
2. **Blue-soft passes AA (6.23:1) but not AAA (7:1)** — acceptable for
   14 px labels under AA, but the deck's *provenance* lines (`.footnote`,
   gold-soft on ink = 14.2:1 ✓) show the deck already aims higher for
   text it cares about. §5 lightens text-blue to ≥7:1 where it carries
   meaning alone.
3. **Gold is over-assigned** (Itten, §2.2): kicker, phase pill, italic
   em, node numbers, arrows, check marks, path, progress end, accent-card
   border + heading, footnote `<strong>`. When everything is gold,
   nothing is. Reserve gold for *settlement/proof* semantics; kickers
   and navigation should be paper/muted, which also fixes the simultaneous-
   contrast shouting (§2.2 Chevreul).
4. **OKLCH opportunity:** v1 hexes converted above show the palette is
   already near a clean two-hue system (text hues ≈ 262°, gold ≈ 83–89°,
   both low-chroma neutrals for text). A v2 token set can hold hue
   constant and step only L — which is precisely what Munsell/Ostwald
   taught and OKLCH makes one line of CSS (§5).

---

## 3. Charts & graphs canon → KPI and architecture visuals

### 3.1 The canon in usable form [S unless noted]

- **Tufte**, *The Visual Display of Quantitative Information* (Graphics
  Press, 1983): **data-ink ratio** (ink devoted to data ÷ total ink —
  erase chartjunk), **lie factor** (size of effect in graphic ÷ size in
  data; >1.05 exaggeration to avoid), **small multiples** (same
  structure, repeated, comparable at a glance).
- **Bertin**, *Sémiologie graphique* (1971; Eng. *Semiology of Graphics*,
  U. Wisconsin Press, 1983): visual variables ranked by perceptual
  accuracy — **position > length > angle/area > hue**. A bar chart is a
  *position+length* encoding (top tier); a pie/gradient is near the
  bottom. Colour (hue) is for *categories*, never for ordered magnitude.
- **Cleveland & McGill** (1985, “Graphical Perception”, *JASA* 80,
  graphical-perception experiments [S]): elementary tasks ranked — position along a
  common scale is judged most accurately, then length, then angle/slope,
  then area. Corollary: two bars on a common zero baseline are read by
  *length difference*, so a 1.4 % difference is genuinely near the
  discrimination threshold at slide size.
- **Ware**, *Information Visualization: Perception for Design* (Morgan
  Kaufmann, 2nd ed. 2004) and **Munzner**, *Visualization Analysis &
  Design* (CRC, 2014): use the most accurate effective channel for the
  task; annotate directly (labels at the mark) instead of legends;
  nested model — busywork encodings lose to task-matched ones.
- **Few**, *Show Me the Numbers* (Analytics Press, 2004): bullet/dot
  graphs with a qualitative range bar and a measure marker beat decorated
  bars; always show the *difference* explicitly when the difference is
  the message.

### 3.2 Critique: the KPI bars (Resultado station)

v1: two horizontal bars, widths 100 % vs 98.6 % (R$ 188,27 vs R$ 185,67),
`--w` custom property, gradient fills (grey for baseline; blue→gold for
agent), values at right, labels at left. Against the canon:

1. **The difference is invisible by construction.** Δ = 1.4 % of track.
   On a ~400 px track that is **5.6 px** (computed §header method). The
   animation (1.2 s width transition) makes the eye hunt for a difference
   the encoding cannot show. Tufte lie factor ≈ 1.0 (honest zero
   baseline ✓) but *discriminability* ≈ 0 — honesty without legibility.
   Cleveland & McGill predict exactly this failure for length-difference
   tasks at 1.4 %.
2. **The gradient is chartjunk with a misleading variable.** Blue→gold
   encodes nothing (present time? brand?) while Bertin ranks hue last
   for quantity — and Helmholtz–Kohlrausch (§2.2) makes the gold end look
   *longer/brighter* than the blue end at equal width. The grey baseline
   bar is the honest one; the hero bar is decorated.
3. **No scale, no delta mark.** Values are printed (good direct labelling
   ✓) but the *message* (−R$ 2,60 média; −R$ 18,20 no caso
   `libre-first-purchase-coupon`) is not drawn. Few's rule applies: when
   the delta is the story, draw the delta.
4. **Means hide the distribution.** `data.md` shows 6 of 7 cases are Δ=0
   and one case is Δ=−R$ 18,20. Two mean bars assert “the agent is 1.4 %
   cheaper” — a Tufte small-multiple (7 aligned case rows, one highlighted)
   tells the true, more interesting story in the same ink.

### 3.3 Critique: the flow diagram (Solução station)

Four equal cards + `→` glyphs, revealed one fragment at a time. Strengths:
left→right reading, numbering, one idea per click (Mayer segmenting, §4).
Defects: equal boxes imply equal weight/time though node 02 (teto) is the
*claim* and 01 is throat-clearing; arrows as text glyphs sit on no grid
line (§1.3); the payment sub-steps (402 → sign → retry → settle) — the
novel mechanism — are compressed into one node's prose. Bertin/Munzner:
the diagram is a *process* encoding, so position along the path is the
variable; making the teto node visually dominant (wider field, gold rule,
held longer) would encode emphasis honestly instead of relying on the
speaker's voice alone.

### 3.4 v2 chart rules (decision-ready)

1. **Zero baseline for bars, always; no exception for “small” differences.**
   If Δ < ~5 % of scale, *do not* rely on bar lengths: draw a **dumbbell/dot
   plot on a magnified inset scale with the break marked**, or — better
   for this deck — draw the **delta as a bracket segment** (−R$ 2,60)
   between two end-aligned ticks.
2. **Direct labelling, no legends.** Series name + value at the mark
   (v1 already does this ✓ — keep it; delete the left label column when
   space is needed, never the values).
3. **Hue is categorical only.** Baseline = neutral grey (Plex/muted step);
   agent = single flat hue (blue step), *no gradient*. Gold reserved for
   the delta/proof annotation, not the bar body.
4. **Show the distribution when n is tiny.** n=7 cases ⇒ small multiples:
   7 rows, common scale, Δ=0 rows in muted, the PRIMEIRA30 row in gold
   with its −R$ 18,20 bracket. That *is* the Resultado story.
5. **Reference lines beat axes.** One dashed reference at the baseline
   mean (R$ 188,27) with its label; gridlines max. 2, hairlines (Tufte:
   erase non-data ink).
6. **Every chart caption states n and source on-slide** (v1 footnote
   pattern ✓ — keep, at ≤65 ch per §1.1).

---

## 4. Presentation-craft canon → station pacing (6 min constraint)

### 4.1 Duarte — story shape [S]

Nancy Duarte, *slide:ology* (O'Reilly, 2008) and *Resonate* (Wiley, 2010):
structure every talk as **What is / What could be / New bliss** (the
“shape of your story” zigzag between present pain and future state);
STAR (Situation–Tension–Action–Resolution) for narrative beats; the
“3-minute rule” cousin — no idea should need >3 min to land. Mapping:
v1's enunciate spine problema→solução→resultado *is* Duarte's arc —
the v2 job is inside-station tension: each station should open on the
current state (armadilha/etiqueta) and resolve to the new state within
its own clicks, so the 1′/2′/3′ budgets each contain a complete micro-arc
instead of front-loading exposition.

### 4.2 Reynolds — restraint and signal [S]

Garr Reynolds, *Presentation Zen* (New Riders, 2008): signal-to-noise —
delete everything that is not the signal; the slide is a *backdrop* for
the speaker, so text the audience can read silently will be read silently
(and the speaker ignored). Big type, few words, one visual idea per
slide. v2 mapping: card paragraphs at 20 px/33 ch (§1.1) are *reading
text* — Reynolds would move that prose to speaker notes (`data-notes`
already exists ✓) and leave on-slide only the claim + figure. Concrete
budget: **≤ 25 words visible per station** outside labels/values,
with the 20-word headline doing the work.

### 4.3 Kosslyn — evidence-based load [S]

Stephen Kosslyn, *Clear and to the Point* (Oxford U. Press, 2007):
working memory holds ~3–4 chunks; slides should respect it — headline =
message (not topic), one graph per idea, externalise comparisons (put
both numbers adjacent, which v1's bar labels do ✓). v2 mapping: the
Resultado station currently asks for 3 chunks at once (mean KPI, PRIMEIRA30
case, on-chain proof) in one view — at the 3-minute budget that is
defensible *only* if fragments sequence them (KPI → case → proof), i.e.
fragment discipline becomes a load-management tool, not decoration.

### 4.4 Mayer — multimedia learning [S]

Richard Mayer's principles (e.g. *Multimedia Learning*, Cambridge,
2001/2009; summarised in many reviews): **coherence** (delete extraneous
material — grain, path, gradients are candidates), **signalling**
(cues that guide attention — gold must be *sparse* to signal, §2.4),
**segmenting** (learner-paced chunks — fragments ✓), **spatial/temporal
contiguity** (label adjacent to mark ✓ in v1 bars). Mayer also warns
against the *seductive details* effect: beautiful irrelevancies (film
grain over data) measurably hurt recall of the point. The grain at 5 %
opacity likely passes, but it should be the first thing cut if a
projector washes out (see §6 blockers).

### 4.5 What each prescribes for *this* deck's pacing

| Station (budget) | Duarte | Reynolds | Kosslyn/Mayer | v2 prescription |
|---|---|---|---|---|
| Título 0:20 | promise, no setup | one line, huge type ✓ | 1 chunk | keep; delete hint line from slide → add to notes/HUD |
| Problema 1:00 | pain quantified | ≤25 words | baseline number adjacent to claim | headline + R$ 188,27 as the *visual* (huge numeral), cards → notes |
| Solução 2:00 | 4-beat micro-arc | segmenting: 1 node/click ✓ | signal the teto node | teto node wider/gold-ruled; prices as mono chips, not prose |
| Resultado 3:00 | proof peak | delta is the signal | 3 chunks sequenced by fragments | fragment 1: means dumbbell; 2: case small-multiples; 3: tx proof |
| Economia/Segurança (reserve) | tension→resolution | checklist = signal ✓ | coherence: cut to 3 checks | keep fragments; slim to Duarte STAR answers for Q&A |
| Mapa final | new bliss zoom-out ✓ | whole journey in one frame | signalling: path = progress | keep overview; path becomes the *only* gold line (signalling restored) |

Fragment economics: v1 has 8 fragments + 8 stations = 16 advances/360 s.
If Resultado gains 2 fragments (§3.4 small multiples), pacing must steal
time from Problema cards (Reynolds cut above) — total clicks stay ≤16,
or the 6-minute budget slips. That trade is stated here so a v2
implementer does not discover it on stage.

---

## 5. Synthesis — v2 design system spec (decision-ready, no code)

Tokens below are *specifications to implement*, not code. Hex fallbacks are
computed sRGB equivalents of the OKLCH tokens (method §2.4); ship hex
first, OKLCH under `@supports`, per MDN baseline [F].

### 5.1 Type system (Bringhurst scale, Lupton voices)

- **Scale:** ratio **1.25** (major third) anchored at body 20 px —
  a Bringhurst geometric scale, gentler than v1's 1.625 jump and immune
  to the 1.06–1.10 micro-drift. Steps (computed): 12.8 → 16 → **20** →
  25 → 31.25 → 39 → 48.8 → **61** → 76.3 → **95.4**.
  - caption/micro: 16 px, uppercase, ls 0.18 em (labels only)
  - body/card: 20 px, lh 1.5 (30 px = 3.75 × 8 px baseline units — snap
    to 32 px lh 1.6 if strict 8-pt baseline is adopted; pick one and hold)
  - lead/sub: 25 px, lh 1.45, measure ≤ 62 ch
  - h3/card-title: 25 px sans 600 (promote from mono-micro; mono reserved
    for values/hashes/proof)
  - h2: 61 px serif, lh 1.08, `text-wrap: balance`
  - h1: 95 px serif, lh 1.04, `text-wrap: balance` (replaces hand `<br>`s)
  - big-number: 61 px serif (same step as h2 — hierarchy by voice, not size)
- **Measure rules:** prose/footnote `max-width: 65ch`; cards hold
  captions (≤ ~35 ch ok) *or* move prose to notes (Reynolds §4.2);
  never set serif below 39 px (specimen hairline rule, §1.4).
- **Voices (Lupton):** serif = claim (italic gold-soft *only* on the
  single `<em>` per headline ✓ v1 pattern, now a rule); sans = evidence;
  mono (`font-variant-numeric: tabular-nums`) = figures, hashes, prices,
  ticks. Pairing: vendor OFL (§1.5) — Serif: Source Serif 4; Sans:
  IBM Plex Sans; Mono: IBM Plex Mono (or ui-monospace fallback kept last).
  If vendoring is rejected, keep system stacks + `text-wrap: balance`.

### 5.2 Grid (Müller-Brockmann fields, landscape-adapted)

Reference frame 1280×800 (`deck.js`). Station field derived as follows —
**adaptation stated honestly:** take Müller-Brockmann's “one unit” idea
and the 12-column field (not the book canon's portrait margins, §1.3):

- Baseline unit **u = 8 px**. All padding/margins/gaps are multiples of u.
- Station inline margin: **64 px (8u)**; block-start **56 px (7u)**;
  block-end **48 px (6u)** (bottom lighter than book canon — slides are
  argued top-down, handouts read top-down).
- Content width at 1180 px station: 1180 − 128 = **1052 px**.
  12 columns, gutter 24 px (3u) ⇒ column = (1052 − 11×24)/12 = **65.7 px**
  → use CSS grid `repeat(12, 1fr)` with `gap: 24px` and let the browser
  divide (no pixel-perfect fake precision).
- Card layouts map to spans, not ad-hoc fractions: 3-col cards = span 4
  each; KPI row = span 5 / 3 / 4 (replacing `1.35fr 1fr 1fr`);
  flow = 4 × span 3 with arrow cells absorbed into gutters (delete the
  `→` divs; draw the connector as a grid-span rule — opt. direction B).
- Vertical rhythm: headline block, then content, then footnote pinned by
  margin-top in u-multiples (24/32 px), footnote measure-capped (§5.1).
- Journey path: keep, but route it *through the central gutter line*
  (y = 50 % of frame) so the camera travel and the field share one axis —
  signalling (Mayer) restored: the path is progress, nothing else.

### 5.3 Colour tokens (OKLCH primary, hex fallback, contrast table)

Design moves: (1) hold two hues (blue ≈ 262°, gold ≈ 85°) and step only L
(Munsell/Ostwald via OKLCH [F]); (2) **no text below 4.5:1, meaning-bearing
text ≥ 7:1** (AA floor, AAA target per WCAG [F]); (3) gold demoted to
proof/delta semantics (§2.4); brand `#0052ff` retained only as graphic
fill, never text.

| Token | OKLCH | Hex fallback (computed equiv.) | On `#07090d` | Role / contrast rule |
|---|---|---|---|---|
| `--ground` | `0.139 0.010 262` | `#07090d` | — | unchanged v1 ink |
| `--ground-2` | `0.176 0.014 258` | `#0d1117` | 1.05 vs ground | unchanged; card edge by border, not fill contrast |
| `--text` | `0.925 0.010 94` | `#e8e6df` | 15.96 AAA | body/headlines |
| `--text-2` | `0.887 0.011 262` | `#d6dae1` | 14.21 AAA | card body (promote to token; v1 hard-codes it 3×) |
| `--muted` | `0.711 0.018 251` | `#9aa3ad` | 7.80 AAA | captions/source lines only (≥16 px) |
| `--accent-text` (was blue-soft) | `0.715 0.149 260` | `#6aa2ff` | **7.80 AAA** | label/headline-accent text — *replaces* `#4d8dff` (6.23, AA-only) |
| `--brand` (graphic only) | `0.528 0.263 263` | `#0052ff` | 3.46 — **never text** | fills, progress start, logo-ish marks; white on it = 5.75 AA if labelled |
| `--proof` (was gold) | `0.802 0.134 83` | `#e8b64c` | 10.65 AAA | delta, tx proof, `<em>` *or* kicker accent — pick per station, max 1 carrier/station |
| `--proof-soft` | `0.887 0.102 89` | `#f5d78a` | 14.20 AAA | italic `<em>`, footnote `<strong>` |
| `--warn`/series-3 (if needed) | Okabe–Ito sky lightened: `0.735 0.117 236` | `#56b4e9` | 8.64 AAA | third series only; source Okabe–Ito `#56B4E9` [S] — verify CVD sim before use |

Computations for `--accent-text`: `#6aa2ff` = OKLCH 0.715/0.149/260°,
7.80:1 on ink (computed §2.4 method) — i.e. one OKLCH L-step (+0.057)
buys AAA while keeping hue. CVD note: blue-vs-gold separation is
blue–yellow opponent axis — the safest axis for the common deuteranopia/
protanopia [S] — *plus* every coloured element is also labelled in text,
so hue is never the sole carrier (WCAG 1.4.1 Use of Color, by construction).

Print: hex tokens print as-is; OKLCH under `@supports` must not be the
only path (print stylesheet currently stacks stations — keep hex
canonical for paper).

### 5.4 Chart rules (from §3.4, restated as spec)

Zero baseline; delta bracket drawn; direct labels; flat fills (no
gradients in data ink); baseline series = muted grey step
(`#79828e`, 5.12:1 on ink — graphic, paired with printed value so text
rule satisfied by the label, not the bar); agent series = `--accent`
fill (graphic); delta/proof = `--proof`. n=7 case small-multiples for
Resultado (7 aligned rows, common scale, PRIMEIRA30 row proof-coloured
with −R$ 18,20 bracket). One dashed reference line at the baseline mean,
labelled. Caption: n, “dados simulados”, source — ≤65 ch, `--muted` ≥16 px.

### 5.5 Motion principles (print rhythm → camera)

v1 motion: camera 1.5 s `cubic-bezier(0.22,0.9,0.24,1)`, fragments 0.55 s
ease + 14 px rise, bars 1.2 s same bezier + 0.25 s delay. Principles:

- **Keep the impress camera** (trends.md research [in-repo] + Duarte
  spatial arc §4.1 both endorse it for this story); rotations ≤2° already
  respect legibility — do not increase.
- **Rhythm = leading.** Treat the bezier as a breathing analogue: fast
  attack, long settle (v1's curve does this ✓). Cap camera at 1.5 s —
  at ~16 advances that is already 24 s of flight in a 360 s talk (7 %);
  longer flights steal words (Reynolds signal budget).
- **Fragments rise ≤ 16 px / 0.55 s** (v1 ✓); bars animate *once* on
  station entry, never replay on revisit (current `.active .bar` ✓ keep).
- **Reduced motion is a feature, keep first-class:** `body.no-motion` +
  `@media (prefers-reduced-motion)` already disable flights ✓ — v2 must
  not add any animation lacking an off-switch (grain is static ✓; any
  path-draw animation in direction C needs the same guard).
- Overview zoom (scale 3.6) held ≥ 2 s before Q&A so the map registers
  as Duarte's “new bliss” wide shot, not a transition glitch.

### 5.6 Ranked iteration directions

**A — Conservative polish (recommended first slice).** Tokens + type
scale snap + measure caps + chart fixes, zero structural change.
CSS-level: replace size literals with the §5.1 scale (12.8/16/20/25/31/39/
49/61/76/95); `--accent-text: #6aa2ff` (+OKLCH); promote `#d6dae1` to
`--text-2`; `.footnote{max-width:65ch}`; flat bar fills + delta bracket
via existing `.bar-row` (add a `::after` bracket or sibling element);
kicker colour → `--muted` except phase pill. Effort: **S** (one CSS-file
slice + one HTML annotation pass; no JS change; rehearsal-stable).
Risk: minimal. This direction alone fixes all three measurable defects
(§0).

**B — Expressive redesign (grid-true).** Rebuild stations on the §5.2
12-col field; vendor OFL fonts (§5.1); Resultado becomes case
small-multiples (§5.4 rule 4); flow becomes a position-encoded diagram
(teto node span 4, others span 2–3 + gutter rules). CSS-level: grid
spans replace `.cols{1fr 1fr 1fr}` hacks; `@font-face` woff2 (Source
Serif 4 + Plex Sans/Mono, OFL); small-multiple rows as repeated
`.bar-row` markup generated from `data.md` table. Effort: **M**
(HTML restructure of 3 stations + font vendoring/subsetting + print
re-check). Risk: reflow on unknown projector → mitigate with
`text-wrap: balance` + vendored metrics (that is the point), and keep a
system-stack fallback test on a clean browser profile.

**C — Print-artefact maximalist.** Bodoni/Fraunces display specimens,
van-de-Graaf field (adapted §5.2), ink-on-paper light stations alternating
with dark (Albers: same gold behaves oppositely on paper — must recompute
all paper-ground ratios; `#e8b64c` on `#e8e6df` = 1.50:1 computed §2.4
method ⇒ needs a darkened proof step on paper, e.g. OKLCH L 0.55 step),
grain promoted to a designed texture, handout PDF as a co-equal artefact.
Effort: **L** (dual-ground token system, print stylesheet redesign,
projector wash-out testing). Risk: highest; payoff is memorability, not
clarity. Only if the pitch context rewards artefact over legibility —
the enunciate's 6-minute Q&A format argues against it as default.

**Ranking rationale:** A < B < C in risk-adjusted value for a timed,
projected, Q&A-heavy pitch. A makes the deck *correct*; B makes it
*systematic*; C makes it *collectible*. Do A unconditionally; B if a
second rehearsal cycle exists; C only as a deliberate brand bet.

---

## 6. Constraints, blockers, and what was *not* done

- **Research-only honoured:** no files under `presentation/slides/`
  modified; this doc is the sole deliverable (+ PR plumbing). pt-BR slide
  content untouched (form, not message).
- **Offline/licensing:** §5.1 OFL candidates must have their exact
  licence files and pt-BR glyph coverage verified at vendoring time —
  flagged, not asserted as done. System-stack fallback remains shippable
  at every step.
- **Accessibility floor:** all §5.3 text tokens ≥ 7:1 on the dark ground
  (AAA); paper-ground direction C would require recomputation (1.50:1
  trap noted §5.6C). `prefers-reduced-motion` behaviour preserved (§5.5).
  CVD: hue never sole carrier; blue–yellow axis preferred [S].
- **Method limits:** measure estimates use 0.5 em average advance
  (stated approximation); contrast/OKLCH numbers are exact under the
  WCAG/MDN formulas but assume sRGB rendering — projector gamma can only
  be tested on the actual projector (hence grain/print fallbacks, §4.4).
  Book positions marked [S] are secondary-sourced; page-level quotation
  requires physical/library copies (§7 reading order doubles as the
  verification path).
- **Blockers to v2 implementation:** (1) human choice among directions
  A/B/C (this doc recommends A→B); (2) font vendoring decision +
  licensing check; (3) projector test for the dark ground + grain;
  (4) slide-copy decisions flagged in §4.5 (moving card prose to notes)
  need the presenter's rehearsal, not an agent's assumption.

---

## 7. Annotated bibliography — top 12, in reading order *for this deck*

Order = “what to read first, and why for *this* 7-minute deck”, not
historical order. [F]/[S] as in the header.

1. **Bringhurst, *The Elements of Typographic Style* (4th ed., 2012) [S].**
   Read ch. on measure/leading/scale first — it directly caps the
   footnote, legitimises the 1.25 scale, and gives the vocabulary
   (`ch`, golden/geometric ratios) the v2 tokens use.
2. **Tufte, *The Visual Display of Quantitative Information* (1983) [S].**
   Data-ink + lie factor + small multiples = the entire §3.4 chart spec
   in 100 pages; the n=7 case chart is a Tufte exercise.
3. **Reynolds, *Presentation Zen* (2008) [S].** Signal-to-noise and the
   “slide as backdrop” rule justify moving card prose to notes — the
   single highest-leverage pacing change available (§4.2).
4. **Duarte, *Resonate* (2010) [S].** What-is / what-could-be arc maps
   1:1 onto problema→solução→resultado; read the shape-of-story chapter
   before touching station order.
5. **Albers, *Interaction of Color* (1963/2013) [S].** Relativity is the
   licence for §2.4's audit method (test on the ground, not the swatch)
   and for direction C's dual-ground caution.
6. **Cleveland & McGill, “Graphical Perception” experiments (1985) [S].**
   The empirical reason a 1.4 % bar difference cannot carry the KPI —
   converts §3.2 from taste to measurement.
7. **Müller-Brockmann, *Grid Systems* (1981) [S].** Fields/margins/“one
   unit” discipline behind §5.2; read for the *method* (derive, don't
   decorate), adapt the portrait canon honestly to landscape.
8. **Wong, “Points of view: Color blindness”, *Nature Methods* 8 (2011),
   DOI:10.1038/nmeth.1618 [S], with Okabe & Ito's palette.** Small,
   citable, gives CVD-safe categorical colours if a third series appears.
9. **Kosslyn, *Clear and to the Point* (2007) [S].** Working-memory-based
   slide rules (headline-as-message, chunking) — the evidence check on
   Duarte/Reynolds advice.
10. **Lupton, *Thinking with Type* (2nd ed. 2010) [S].** Voice/hierarchy
    framing for serif-is-claim pairing and tracking rules (§1.2, §1.5).
11. **Bertin, *Semiology of Graphics* (Eng. 1983) [S].** Position >
    length > hue ranking — the theory under rules 1–3 of §5.4; worth one
    careful read on visual variables before any diagram work.
12. **Mayer, *Multimedia Learning* (2009) [S] — coherence/signalling/
    segmenting principles.** Read last, as the *constraint* chapter:
    it is what licenses deleting grain, gradients, and prose from slides
    without losing the audience.

*Foundational but unranked (background):* Tschichold (1931/2006) for the
functionalist lineage (§1.4); Itten (1961) for contrast taxonomy (§2.2);
Ware (2004) / Munzner (2014) encyclopaedias behind §3.1; Few (2004) for
bullet-graph/delta practice. CSS Color 4 + WCAG 2.2 are [F] primary
sources already consulted above and need no secondary mediation.

---

*End of research. Companion artefact: `presentation/research/trends.md`
(format/tooling research) — this document covers visual/form foundations;
the two are designed to be read together before any v2 slice is frozen.*
