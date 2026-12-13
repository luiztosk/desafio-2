# Branding & visual identity — one identity for the pitch deck *and* the buyer chatbot

**Status:** research only (no code, CSS, or logo created by this document).
**Date:** 2026-12-13. **Branch:** `docs/branding-identity`.
**Human context (paraphrased from the brief):** the human wants **one
unified visual identity** spanning (a) the pitch presentation and (b) the
buyer chatbot frontend — in their words, “only the best visually in this
project” — and can later provide personal logos and visual references.
**First deliverable:** identify *exactly which pointers, assets, and
decisions* must be collected from the human before anyone designs the
identity system, so the human knows precisely what to hand over (§3 is
that checklist; it is the core of this document).

**Evidence discipline (ADR 0005 §4: a model summary never replaces gate
output — here, file evidence).** Items marked **[F]** were read firsthand
in this session; computed contrast ratios state their method (§1). Brand
literature is **[S]** — well-attested positions known via secondary
literature/reviews, cited by bibliographic record, not page-verified
quotations. The visual/type foundations for the deck itself live in the
companion document `presentation/research/design-foundations.md` (v2
token spec §5) and `presentation/research/trends.md`; this document does
not re-derive them — it audits the *second* surface (`apps/web`) against
them and designs the shared system both surfaces would consume.

Firsthand [F] in this session:

- `presentation/slides/assets/deck.css` (231 lines, read in full),
  `presentation/slides/index.html` (title/kicker, lines 1–60+),
  `presentation/research/design-foundations.md` (§§0–7, esp. §5.3 token
  table), `presentation/research/trends.md`.
- `apps/web/index.html`, `apps/web/package.json`, `apps/web/vite.config.ts`,
  `apps/web/src/main.tsx`, `apps/web/src/App.tsx`,
  `apps/web/src/components/{ChatPanel,TurnOutcomeView,SettingsPanel}.tsx`
  — read in full. **There is no CSS file anywhere under `apps/web/`**
  (glob-verified: no `*.css`); all styling is inline `style={{…}}` objects
  or browser defaults. That absence *is* a finding (§1).
- `docs/plans/54-frontend-reevaluation.md` (Gabriel Missio starter
  reference, P0/P1 sequencing) and `docs/plans/55-cognito-login-invites.md`
  §§0–1 (login slices in flight) — read for collision/sequencing facts.
- `docs/adr/0005-locked-agent-directives.md`, `AGENTS.md`.

---

## 1. Current-state divergence audit — two accidental identities

### 1.1 The unnamed identities (what each surface projects today)

**Deck — accidental identity: “night-settlement editorial artefact.”**
A cinematic, printed-artefact voice: near-black ink ground with blue/gold
radial glows and film grain (`deck.css:22-37`), oversized serif display
(104 px h1, `deck.css:106-120`) whose single italic word per headline is
gold-soft (`deck.css:113`), mono micro-labels in gold, hairline cards
with inner highlights, a dotted gold journey path behind every station
(`deck.css:53-66`), and an impress-style camera that flies between
stations (`deck.css:44-51`). It reads as *fintech-noir meets book
specimen* — premium, deliberate, crafted. (The v1 instincts are analysed
in `design-foundations.md` §0; the identity effect, not the mechanics,
is the point here.)

**Web chatbot — accidental identity: “browser-default debug console.”**
White page (no background is set anywhere — `main.tsx` imports no CSS),
black browser-default text, native unstyled buttons/inputs/selects,
square 1 px grey borders (`#ddd`/`#ccc`) on turn/commit boxes
(`ChatPanel.tsx:109`, `TurnOutcomeView.tsx:56`), a red-bordered error
banner (`App.tsx:210`, `border: "1px solid #a00"`), and a bare
`monospace` task id (`TurnOutcomeView.tsx:112`). There is no serif, no
brand colour, no radius, no shadow, no icon, no logo, no spacing system
— paddings/gaps are per-component literals (24/16/10/8/12 px). It reads
as *unbranded scaffolding left on camera*.

**The collision:** the pitch promises a crafted settlement artefact; the
live demo — the moment the audience actually watches the agent buy —
drops into a bare browser form. Evaluators experience a credibility
*downshift* exactly at the proof moment. Neither surface is “wrong” in
isolation; together they project *two unrelated projects*. That is the
problem a unified identity solves, and it is why the fix is a shared
token system (§4), not a restyle of either file alone.

**Accidental shared DNA worth keeping** (the identity already half-exists):
pt-BR user-facing copy on both surfaces; mono/tabular treatment for
identifiers and money (`deck.css:124,174`; web task-id
`TurnOutcomeView.tsx:112`); 1 px hairline borders as the only “decoration”
on both; no stock photography anywhere (`trends.md` deliberate
non-choice); offline/local assets only (deck: local files; web: Vite
bundle, no CDN fonts/icons in `package.json`/`index.html`).

### 1.2 Token-by-token divergence table [F]

| Decision | Deck (`presentation/slides/assets/deck.css`) | Web (`apps/web/**`) | Divergence severity |
|---|---|---|---|
| **Ground** | Dark ink `#07090d`/`#0d1117` + radial blue/gold glows on `body` (`:22-25`) | Browser-default white; **no `background` set in any file** (`main.tsx:1-6`, `App.tsx:186-194`) | **Total inversion** — same hex on the other ground flips meaning (Albers, `design-foundations.md` §2.1) |
| **Text on ground** | Paper `#e8e6df` 15.96:1 AAA on ink (computed, §2.4 of foundations; re-verified §1.3 below) | Default black on white 21:1 — passes only because it is the browser default, not a decision | Accidental pass vs designed pass |
| **Brand/accent hues** | Base blue `#0052ff` + soft `#4d8dff`; gold `#e8b64c` + soft `#f5d78a` (`:1-15`); gold carries kickers, italics, numbers, arrows, checks, path, progress (`design-foundations.md` §2.4 finding 3: over-assigned) | **No brand hue exists.** Only functional greys/red: `#a00` error border (`App.tsx:210`), `#ddd` turn border (`ChatPanel.tsx:109`), `#ccc` commit border (`TurnOutcomeView.tsx:56`) | No shared hue at all |
| **Hues on the wrong ground** | — | Deck paper/muted on white = 1.25:1 / 2.56:1 (computed §1.3); gold on paper = 1.50:1 (foundations §5.6C) | Deck tokens **cannot** be copy-pasted into web; a semantic layer (§4) is mandatory |
| **Type voices** | 3 voices: serif display (`--serif`, 104/64/58 px, `:106-158`), system sans body 17–25 px (`:121-152`), mono micro-labels/figures (`:89-96,124`) | 1 voice: `system-ui,sans-serif` on the root only (`App.tsx:188`); browser-default h1/body sizes otherwise; generic `monospace` for task id (`TurnOutcomeView.tsx:112`) | Serif voice — the deck’s main identity signal — is **absent** in web |
| **Font loading** | System stacks only; metric lottery across machines (foundations §1.5) | System only; no `@font-face` anywhere | Shared constraint (offline) — the *only* aligned decision |
| **Corner radius** | Station 22 px, card/node 16 px, checks/notes 14 px, bars/kbd 6 px, pill 999 px (`:83,143,164,175,184,100`) | 0 px everywhere (no `borderRadius` in any inline style) | Square vs soft — opposite materiality |
| **Spacing rhythm** | Gaps/paddings 10–58 px, mostly 20/22/26/30 (`:80,138,144`); no single unit (foundations §5.2 proposes 8 px unit) | Literals 6/8/10/12/16/24 px per component (`App.tsx:189-192`, `SettingsPanel.tsx:175,193,212`) | Two ad-hoc rhythms; neither is a scale |
| **Borders/surfaces** | `rgba(255,255,255,0.09)` hairline + inner top highlight + soft shadow + `backdrop-filter: blur(6px)` station (`:82-85`) | Flat 1 px solid `#ddd`/`#ccc` boxes, no shadow, no fill differentiation (`ChatPanel.tsx:109`) | Depth language exists only in deck |
| **Iconography** | Text glyphs as icons: `✓` checks, `→` arrows (`:169,187-190`), dotted SVG journey path, SVG-noise grain (`:33-37`) | **None.** Text labels only (“Você:”, “Loja:”, “Cupom:” — `TurnOutcomeView.tsx:58-60`); no icons/avatar/logo in any component | Deck has a glyph system; web has none |
| **Mark/logo** | **None.** No `<img>`, no SVG logo, no favicon link (`slides/index.html:3-9`); identity is carried by type+colour alone | **None.** No `<img>`/icon/favicon (`index.html:3-5` has no icon link either); bare `<h1>desafio-2 — Agente x402</h1>` (`App.tsx:196`) | **Shared absence** — see §1.4 |
| **Name treatment** | `<title>Agentic Payments — Apresentação</title>` (`slides/index.html:6`) | `<title>desafio-2 — Agente x402</title>` (`apps/web/index.html:3`) | Two different names for one project in two browser tabs |
| **Motion** | Camera 1.5 s cubic-bezier, fragments 0.55 s/14 px rise, bars 1.2 s; `prefers-reduced-motion` + `body.no-motion` guards (`:48,194-196,222-224`) | **None.** `sending` disables the form silently (`ChatPanel.tsx:138-145`); no thinking indicator (Plan 54 §1.5) | Motion identity exists only in deck |
| **Buttons/inputs** | n/a (kbd chips styled, `:132-136`) | Native unstyled `<button>`/`<input>`/`<select>`; focus = browser default (Plan 54 §1.7 gap 4) | Web interactive states are undesigned |
| **Print** | Print stylesheet stacks stations for PDF handouts (`:225-231`) | n/a | Deck-only commitment today |
| **Dark/light** | Dark-committed; grain/path/HUD hidden in print | Implicit-light by omission | The §6/D2 question: commit, or dual-ground? |

### 1.3 Contrast spot-checks computed for this audit [F method]

Method: WCAG 2.2 relative-luminance formula (same as foundations §2.4;
Python, this session). Deck-side values agree with the foundations table.

| Pair | Ratio | Verdict |
|---|---|---|
| Web default black `#000` on white | 21.0:1 | AAA — by browser default, not by token |
| Web error border `#a00` on white | 7.75:1 | AAA as graphic; border is not text, but the red exists nowhere in deck |
| Web turn border `#ddd` on white | 1.36:1 | Graphic-only hairline; invisible on low-quality projectors |
| Deck paper `#e8e6df` on **white** (naïve transplant) | 1.25:1 | **Fail** — proves tokens must be semantic, not hex-copied |
| Deck muted `#9aa3ad` on white | 2.56:1 | Fail AA normal text |
| Deck gold `#e8b64c` on paper `#e8e6df` | 1.50:1 | Fail (also foundations §5.6C) |

Reading: the web surface is *accidentally accessible* (defaults) and
*accidentally invisible* as a brand; the deck surface is *deliberately
accessible on its own ground* and *instantly illegible if transplanted*.
A shared identity therefore cannot be “make web use deck hexes” — it
must be semantic tokens evaluated per ground (§4).

### 1.4 The shared absences (identity holes both surfaces share)

1. **No mark.** Neither surface has a logo, symbol, avatar, or favicon.
   Browser tabs show the generic globe/page icon; the deck’s PDF/print
   output has no imprint. Per Wheeler/Olins (§2), a mark is not
   mandatory — a strong typographic identity can carry a project — but
   the *absence must be a decision*, not a default. Today it is a
   default on both surfaces.
2. **No fonts.** Both surfaces rely on system stacks (offline-safe, per
   `trends.md`), so the identity’s type voice changes machine-to-machine
   (foundations §1.5 metric-lottery critique, deck side).
3. **No token file.** Deck tokens are `:root` literals in `deck.css:1-15`
   (plus hard-coded repeats: `#d6dae1` ×3, `#c9ced6`, `#fff` — foundations
   §5.3); web has no tokens at all. There is currently *nowhere* a shared
   identity could live — §4 proposes the home.

---

## 2. Brand foundations — what an identity system is made of

Literature positions below are [S] unless noted; they are the standard
canon a designer-agent would be expected to know, used here to structure
*decisions*, not to quote. In-repo anchors are [F].

### 2.1 Sources consulted (with what each contributes)

- **Alina Wheeler, *Designing Brand Identity* (5th ed., McGraw-Hill,
  2017) [S].** The practical bible: identity = strategy + design +
  application system (mark, colour, typography, imagery, voice, motion)
  governed by usage rules (clear space, minimum size, misuse/don’ts).
  Contribution here: the checklist shape of §2.2 and the application
  rules in §2.2 row 10.
- **Wally Olins, *On Brand* (Thames & Hudson, 2014) and *The Brand
  Handbook* (2008) [S].** Identity as *system and behaviour*, not a logo
  delivery: the mark is the smallest part; consistency across touchpoints
  is the brand. Contribution: the framing that deck+web divergence (§1)
  is one broken system, not two styling problems.
- **David Aaker, *Managing Brand Equity* (1991) / *Building Strong
  Brands* (1996) [S].** Brand identity as a *set of associations* the
  organisation wants to create/sustain (product, organisation,
  person, symbol associations), plus equity as accumulated recognition.
  Contribution: §3(d) — associations must be *chosen* by the human
  (adjectives, §3-D1), not inferred by an agent from a screenshot.
- **Jean-Noël Kapferer, *Strategic Brand Management* — the brand identity
  prism [S].** Six facets: **physique** (visible/objective traits),
  **personality** (character/tone), **culture** (values/principles),
  **relationship** (mode/object nature of the bond), **target**
  (customer/decoding audience), **self-image** (target’s mirror).
  Contribution: §3-D4 is a prism exercise — six one-line answers that
  force every downstream choice (a “physique” answer = colour/type/mark;
  a “personality” answer = voice/motion).
- **Maerz & Paul, *A Dictionary of Color* (McGraw-Hill, 1930) [S].**
  Colour *naming* precedes colour *specifying*: a hue with a stable name
  (“Base blue”, “settlement gold”) is discussable; a bare hex is not.
  Contribution: §4 names tokens semantically/professionally
  (`--proof`, `--brand`) and §3(B) asks for *named* references, not just
  hexes grabbed from a screenshot.
- **Josef Müller-Brockmann, *Grid Systems in Graphic Design* (Niggli,
  1981) [S]** — already load-bearing in `design-foundations.md` §1.3/§5.2
  for the deck field; here it also grounds the web layout grid once a
  `styles.css` exists (Plan 54 P1-2). **Pentagram’s published identity
  practice [S]** (case studies/guidelines convention: one governing idea,
  expressed as a *system* of tokens + rules, with explicit don’ts) is the
  reference *practice* Wheeler/Olins describe. **Don Norman**
  (affordances/signifiers, *The Design of Everyday Things* rev. 2013)
  [S] matters on the web side only: identity in a chatbot must preserve
  signifiers (what is clickable/sendable/editable must *look* like it) —
  a pretty token set that breaks button affordances is a regression.

### 2.2 Identity-components taxonomy → decisions, ownership, implications

**Owner key: H = human must decide/provide · D = designer-agent may
propose within H’s decision · H+D = human decides, agent drafts for
approval at the §5 gate.** Ownership follows ADR 0005 §3 (frozen human
acceptance before coding): anything the human owns is a §3 pointer or a
§6 decision point; agents never invent it.

| # | Component | Decision it forces | Owner | Deck implication | Web implication |
|---|---|---|---|---|---|
| 1 | **Mark / symbol** | Does a symbol exist? If yes: geometry, variants (colour/mono/reverse), simplified favicon cut. If no: typographic mark fallback (§5 Phase 2) | **H** (provide or explicitly decline) | Title station + overview imprint; print footer | Favicon, header, login screen (Plan 55 slices) |
| 2 | **Wordmark** | Exact name text, casing, spacing; lockup with mark (stacked/horizontal) | **H** (text) + D (lockup draft) | Title station, HUD | `<title>`, header `<h1>`, login heading — today two names (§1.2) |
| 3 | **Colour system** | Ground(s), text, brand accent, proof/money accent, semantic (success/warn/error/info), muted — each *named*, each contrast-verified per ground (Albers) | **H** (references + keep/kill deck blue/gold) + D (token derivation) | §5.3 foundations tokens are the starting candidate | Semantic mapping onto light *or* dark ground (§6/D2); error `#a00` must join the system or retire |
| 4 | **Typography** | Display face, text face, mono face; licensing (owned? OFL-vendored? system-only?); scale + measures | **H** (licence + feel) + D (spec, per foundations §1.5/§5.1) | Serif-is-claim voice survives only if vendored or accepted as lottery | Same faces at UI sizes; mono for task_id/money stays |
| 5 | **Voice / tone** | Word choices in pt-BR UI copy: formal↔colloquial, technical↔plain; error/help microcopy register | **H** (samples/adjectives) + D | Kicker/headline register already set; keep | All labels/errors/suggestions (Plan 54 P1 welcome/suggestions copy) |
| 6 | **Iconography** | Glyph set (check/arrow/tool/commit/blocked), stroke/weight, licence (e.g. Lucide = ISC [S] — verify at adoption) | D (propose set) + **H** approve | Replace text `✓`/`→` glyphs with drawn set *only if* offline vectors vendored | Send/plus/retry/settings affordances; tool/commit/blocked badges (Plan 54 P1-3 shape) |
| 7 | **Imagery / photography direction** | Photos? illustration? none (diagrams-only)? texture (grain)? duotone/colour treatment | **H** (direction) + D | Grain stays/ goes (foundations §4.4 Mayer coherence); no stock per `trends.md` | Empty-state/welcome art only if H wants it; default = none |
| 8 | **Motion language** | Durations/easings, what animates (camera vs thinking indicator), reduced-motion behaviour | D within **H** constraints (E6) | Camera 1.5 s curve is the de-facto brand motion (`deck.css:48`) | Thinking indicator + turn transitions must reuse the same ease family, not invent one |
| 9 | **Sonic identity** | Sound logo/UI sounds | **H** — noted only | — | — (explicitly out of scope unless H raises it; listed so the taxonomy is complete) |
| 10 | **Application rules** | Clear space, minimum sizes, colour/ground pairings allowed, don’ts (stretch, recolour, busy grounds), print rules | D drafts + **H** approves at gate | Station margins/print stacking (`deck.css:225-231`) | Login/header/chat surfaces; favicon sizes |

Two consequences fall out immediately:

- **Rows 1–2 are 100% human-owned.** An agent asked to “make a logo” with
  no pointers would be inventing the human’s identity — exactly what
  ADR 0005 §3 forbids (acceptance is human-frozen; the model supplements,
  never originates, the requirement). Hence §3(a) exists and §5 Phase 2
  has a typographic-fallback path that invents *placement rules*, not a
  mark.
- **Row 3 is where deck and web diverge hardest** (§1.2: total ground
  inversion). The foundations §5.3 tokens (which *already* executed the
  Albers/WCAG audit for the deck) are the correct *starting candidate*
  for the shared system — but only after the human answers the
  keep/kill questions (§3-B3/B4) and the ground question (§6/D2).

---

## 3. THE POINTERS CHECKLIST — what we need from the human ★ core deliverable

**Headline count: 38 pointers**, in 6 groups (a–f) matching the brief.
Each item: **pointer** (fill-in format) · *why it matters* (one line).
Answering should take minutes: drop files where asked, paste names/hexes,
tick boxes, or write “none / don’t care” — an explicit “none” is a valid,
decision-grade answer (it selects the fallback in §4/§5). Labels are
pt-BR-friendly where the human will read them; internal identifiers stay
English per `AGENTS.md`.

**How to hand over:** reply inline against the P-ids (e.g. `A1: …`), or
drop files into the intake path concluded in §5 Phase 1
(`design/identity/assets-inbox/` — created only when pointers arrive, not
by this research doc). No secret values anywhere in replies.

### (a) Marks — 7 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| A1 | Personal/project logo files — *arquivos do logo (símbolo)*: path/link/upload them | A provided master mark ends all guessing; its absence selects the typographic fallback (§5) |
| A2 | Variants on hand: SVG vector (source?) · PNG transparent · colour · mono black/white · reverse-on-dark | Deck is dark, web ground is undecided (D2) — unusable variants force redraws or ugly recolouring |
| A3 | Wordmark exact text/casing — *texto exato (ex.: `desafio-2`, `Agente x402`, nome pessoal)* | Ends the two-names/two-tabs split (§1.2); casing in a lockup is unfixable by agents later |
| A4 | Primary brand name: project (`desafio-2`) vs product (`Agente x402`) vs personal name — circle one; subtitle line if any | Decides `<title>`, header, favicon label, and print imprint hierarchy |
| A5 | Personal mark vs project mark: same symbol for both, or personal-only (site/social) + project-only (deck/web)? | Prevents using a personal logo where a project mark was intended (or vice-versa) |
| A6 | Favicon-ready simplified cut exists? (16/32 px legible version) Y/N | A detailed logo at 16 px collapses to mush; needs a separate simplified cut (§3-E3) |
| A7 | Source/licence of the mark: yours? designer’s file (editable source: AI/Figma/SVG)? any “don’t use on …” restriction? | Determines whether agents may recolour/scale it or must use it byte-identical (Wheeler usage rules) |

### (b) Colour references — 6 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| B1 | 3–5 colour references: hex/CMYK/Pantone if you have them, else screenshots/photos/links whose colours you love | Named references (Maerz & Paul, §2.1) are specifiable; “make it blue-ish” is not |
| B2 | Must-avoid list: hues, brands, competitors whose colours must *not* appear | Prevents accidental competitor signalling (Aaker associations, §2.1) |
| B3 | Keep or kill deck blue `#0052ff` (Base blue)? — keep / kill / keep-as-graphic-only (foundations §5.3 proposal) | It is a borrowed ecosystem colour: homage vs coincidence must be the human’s call, and it fails as small text (3.46:1) |
| B4 | Keep or kill deck gold `#e8b64c` as the proof/settlement accent? — keep / kill / demote-to-delta-only | Gold currently means *everything* emphatic (foundations §2.4); its final semantics must be human-chosen |
| B5 | Reference brands/photos beyond colours: 2–3 links/screenshots of *whole interfaces* you want to sit beside | Calibrates density/radius/imagery, not just hue (Olins system thinking) |
| B6 | Any pre-existing palette you already own (personal site, employer/Compass constraints, course template)? paste values or “none” | An owned palette outranks an invented one; employer constraints must surface *before* design, not after |

### (c) Typography — 6 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| C1 | Licensed fonts you own: family names + licence scope (*pode embutir na web? quantos usuários?*) | Unlicensed embedding is a legal blocker; scope decides vendoring legality (foundations §1.5) |
| C2 | OFL vendoring acceptable? (SIL OFL 1.1: Source Serif 4 / IBM Plex Sans+Mono per foundations §5.1 — or prefer system stacks?) | OFFLINE-safe either way; vendoring kills the metric lottery, system-only keeps zero files |
| C3 | Feel references: 2–3 names/screenshots — serif specimen vibe (old-style/humanist/high-contrast?) · sans character (neutral/technical/friendly?) | Lupton “type as voice” (foundations §1.2): two references pin the voice better than any adjective list |
| C4 | Must-have glyphs confirm: `ç ã õ â ê` + `R$` + tabular numerals for money/hashes — tick all that apply | pt-BR correctness and money legibility are binary; a subsetted font missing `ç` fails visibly |
| C5 | Numerals policy: mono/tabular for prices, hashes, task ids (keep from both surfaces)? Y/N | Already accidental shared DNA (§1.1); confirming it makes it a rule, not a habit |
| C6 | Wordmark typeface separate from text faces? (logo font ≠ UI font) Y/N + name if so | Wordmarks set in text faces look unintentional; a separate display face is a common Wheeler pattern |

### (d) Personality — 7 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| D1 | Target personality: pick **3–5 adjectives** (suggestions: *preciso, calmo, ousado, artesanal, técnico, acolhedor, premium, brincalhão, sóbrio, direto*) + free additions | Aaker associations must be human-chosen (§2.1); every token/motion choice downstream traces to this list |
| D2 | Anti-personality: **3 adjectives to avoid** (what must this *never* feel like?) | Don’ts are half of an identity system (Wheeler); negatives prevent generic-AI-startup drift |
| D3 | Primary audience: evaluators/instructor · clients · end shoppers · fellow engineers — rank 1–2 | Kapferer “target” facet: evaluator-first design optimises different things than shopper-first |
| D4 | Kapferer prism, one line each: **physique** (looks like…) · **personality** (sounds like…) · **culture** (values…) · **relationship** (I am to the user a…) · **target** (for…) · **self-image** (user sees themselves as…) | Six forced one-liners expose contradictions (e.g. “premium physique + playful personality”) *before* design |
| D5 | Gabriel starter visual language (Plan 54 §2): adopt / adapt / ignore as web reference? | Plan 54 already mined it for *patterns*; its *look* may or may not be wanted — conflating the two is a silent scope risk |
| D6 | Adjacent brands to learn from / differentiate from (names or links; cf. B2 must-avoid) | Positioning is relational (Kapferer/Olins); “unlike X” is actionable design input |
| D7 | Chatbot voice samples: 1–2 lines you’d happily ship (“Pode deixar — encontrei…”) or register choice: formal ↔ colloquial · technical ↔ plain | Voice row (§2.2 #5) needs at least one human-approved sample; agents otherwise invent the product’s speaking character |

### (e) Constraints — 6 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| E1 | Accessibility floor: WCAG AA (4.5:1 normal) · AAA target (7:1, foundations §5.3 deck proposal) — pick floor | Decides how light the accent-text token must be (e.g. `#4d8dff` 6.23:1 passes AA, fails AAA) |
| E2 | Print handout needed? (deck prints today, `deck.css:225-231`) · B/W-safe needed? Y/N each | Print forces hex-canonical tokens and kills glow/grain dependence (projector-washout risk, foundations §4.4) |
| E3 | Favicon/app-icon needs: sizes ticked — 16 · 32 · 180 (apple-touch) · 192 · 512 (PWA) | Determines required mark cuts (A6) and test surfaces; neither surface has a favicon today |
| E4 | Ground commitment: dark-only · light-only · dark-deck + light-web · dual-mode (`prefers-color-scheme`) — pick | The single most expensive decision (§1.2 inversion): it decides whether §4 ships 1 semantic mapping or 2 |
| E5 | Offline / no-CDN commitment kept for both surfaces? Y/N | Already true on both (`trends.md`); confirming it forbids Google-Fonts-style solutions at design time |
| E6 | Web motion allowed? (thinking indicator, transitions) · reduced-motion mandatory? Y/N | Deck motion guard exists (`deck.css:222-224`); web must inherit the rule, not rediscover it |

### (f) Assets already existing somewhere — 6 pointers

| ID | Pointer (preencha) | Why it matters |
|---|---|---|
| F1 | Desafio-1 frontend visuals: repo/path or screenshots (Plan 48 §1.4 precedent: Amplify `Authenticator` there) | Reuse beats invention; continuity across challenge phases is itself an identity signal |
| F2 | Personal site / social avatars / profile art: where (links/files)? | A6/A5 answers often already exist here; social avatars are pre-tested favicon cuts |
| F3 | Existing photos/illustrations/textures (incl. the deck grain recipe — keep as owned asset?) | Undocumented assets get reinvented at higher cost and lower quality |
| F4 | Icon set owned/licensed already? (name + licence) or “none — propose open set” | Icon licensing errors surface at publication, the worst moment |
| F5 | Any imposed template (course/employer/presentation template) that constrains deck or web? name + link | Hidden template constraints invalidate otherwise-good designs at integration |
| F6 | Gabriel starter *screenshots* (visual look, cf. D5): can you provide/link the deployed look, or shall the agent fetch from `gabrielmissio/aws-agentic-app-starter` (Plan 54 §2.0)? | §2 of Plan 54 documented patterns, not pixels; D5 needs pixels to be decidable |

**Total: 7 + 6 + 6 + 7 + 6 + 6 = 38 pointers.** Explicit “none/don’t
care” answers are first-class: A1=“none” selects the typographic-mark
fallback (§5 Phase 2); B3/B4=“don’t care” delegates to the foundations
§5.3 proposal (blue graphic-only, gold proof-only) at the §5 gate.

---

## 4. Shared design-token architecture proposal

*Proposal only — no token file is created by this research doc (tokens
are design (§5 Phase 2), and ADR 0005 §3 requires the human freeze
first).*

### 4.1 Single source of truth, neutral home

**Recommended home: `design/identity/` at repo root**, containing:

```
design/identity/
  tokens.css        ← canonical token source (the ONLY file with raw hex/OKLCH)
  assets/           ← human-provided marks/icons when §3 pointers arrive
  guidelines.md     ← application rules (§2.2 row 10); created in Phase 2
```

Rationale, and rejected alternatives:

- **Not under `presentation/`**: the deck would own the system and
  `apps/web` importing from `presentation/…` inverts the dependency
  story (web is a product surface, not a deck accessory).
- **Not under `apps/web/src/`**: symmetric problem — the deck importing
  from an app directory is worse.
- **Root `design/identity/`** is path-neutral, matches the repo’s
  top-level layout (`apps/`, `packages/`, `infra/`, `docs/`,
  `presentation/`), and is importable by both consumers with plain
  relative paths — no build tooling, no package ceremony:
  - Web (Vite): `import "../../design/identity/tokens.css"` from
    `apps/web/src/main.tsx` (Vite bundles it; Plan 54 P1-2’s minimal
    `styles.css` becomes the *consumer*, tokens stay neutral).
  - Deck (static, offline): `<link rel="stylesheet" href="../../design/identity/tokens.css">`
    before `assets/deck.css` in `presentation/slides/index.html` —
    works from `file://` and any static host, zero CDN.
- ADR 0004 monorepo note [F]: a future `packages/design-tokens/` npm
  package was considered and rejected for v0 — it would add build/publish
  ceremony for what is, today, one CSS file with two consumers. The
  plain directory can be promoted later without changing token names.

### 4.2 Token tiers & naming convention

Three tiers (Wheeler-systems practice in token form [S]; naming is a
*proposal* for the Phase-2 freeze):

| Tier | Role | Naming pattern | Examples (proposed) |
|---|---|---|---|
| **1 Primitive** | Raw values; the only tier allowed raw hex/OKLCH | `--{family}-{step}` | `--color-ink-900`, `--color-paper-50`, `--color-blue-brand`, `--color-gold-proof`, `--color-blue-accent-text` |
| **2 Semantic** | Intent per surface; components/deck reference *only* this tier | `--{role}-{property}` | `--surface-ground`, `--text-primary`, `--text-muted`, `--accent-brand`, `--accent-text`, `--proof`, `--border-hairline`, `--danger`, `--success` |
| **3 Component** | Per-component bindings (chat bubbles, deck cards) | `--cmp-{component}-{part}` | `--cmp-chat-turn-border`, `--cmp-deck-card-radius` |

Rules: components never use primitives directly; surfaces never use raw
hex (anti-drift check, §4.5); semantic names describe *job*, not hue
(`--proof`, not `--gold` — hue can be retuned without renaming 40 usages).

### 4.3 OKLCH + hex fallback policy (extends foundations §5.3)

- **Hex first, OKLCH under `@supports`** — foundations §2.3/§5.3 already
  computed the pairing (OKLCH primary spec, hex fallback, baseline-wide
  since May 2023 [F via MDN in foundations]). Canonical line pattern:
  `--token: #hex; @supports (color: oklch(0 0 0)) { --token: oklch(…); }`
- **Print canonical = hex.** The print stylesheet path
  (`deck.css:225-231`) must resolve identically on paper; OKLCH is a
  screen enhancement, never the only path.
- **Step lightness, hold hue** (Munsell/Ostwald via OKLCH, foundations
  §2.2): retunes change `L`, categorical hues stay put.
- Every semantic text token ships with its computed contrast ratio on
  its ground in the tokens file header comment (foundations §2.4 method)
  — ratios are re-validated when values change (§4.5).

### 4.4 Token-diff sketch: deck today → v2A candidate → web today → shared name

v2A column = `design-foundations.md` §5.3 tokens (the deck v2 slice in
flight designs against these — §5 collision note). Web column anchors
are §1.2 file evidence.

| Shared semantic (proposed) | Deck today (`deck.css:1-15`) | v2A candidate (foundations §5.3) | Web today | Action |
|---|---|---|---|---|
| `--surface-ground` | `--ink: #07090d` | `--ground` same hex | *(browser white, unset)* | Deck keeps value; web adopts via semantic mapping per D2 |
| `--surface-ground-2` | `--ink-2: #0d1117` | `--ground-2` same | *(unset)* | As above |
| `--text-primary` | `--paper: #e8e6df` | `--text` same | *(default black)* | Semantic inversion handled by mapping, never hex copy (§1.3) |
| `--text-secondary` | hard-coded `#d6dae1` ×3 (`:152,183,219`) | `--text-2` promoted | *(default black)* | Tokenise the hard-codes |
| `--text-muted` | `--muted: #9aa3ad` | `--muted` same (≥16 px only) | *(unset)* | Rule travels with token |
| `--accent-text` | `--blue-soft: #4d8dff` (6.23:1, AA) | `--accent-text: #6aa2ff` (7.80:1 AAA) | *(none)* | Adopt v2A value if E1=AAA; keep AA value if E1=AA |
| `--accent-brand` (graphic only) | `--blue: #0052ff` (3.46:1 — never text) | `--brand` same, graphic-only rule | *(none)* | Conditional on B3 answer |
| `--proof` | `--gold: #e8b64c` (over-assigned) | `--proof` same hex, demoted to delta/proof only | *(none)* | Conditional on B4; semantics narrowed either way |
| `--proof-soft` | `--gold-soft: #f5d78a` | `--proof-soft` same | *(none)* | `<em>`/footnote-strong carrier only |
| `--border-hairline` | `--line: rgba(255,255,255,0.09)` | *(unchanged in §5.3)* | `#ddd`/`#ccc` literals | One semantic, per-ground value |
| `--danger` | *(none)* | *(series-3 Okabe–Ito note only)* | `#a00` (`App.tsx:210`) | Web’s one brand-adjacent colour joins the system; needs a deck-side decision too |
| `--font-display` / `--font-text` / `--font-mono` | `--serif/--sans/--mono` system stacks (`:12-14`) | OFL-vendored proposal (§5.1) or kept stacks | `system-ui` (`App.tsx:188`) + `monospace` (`TurnOutcomeView.tsx:112`) | Conditional on C1/C2; names align either way |
| `--radius-*`, `--space-*` | literals 6/14/16/22/999; gaps 20/22/26… | 8 px unit + 12-col field (§5.2) | literals 0/8/10/12/16/24 | New scale tokens in Phase 2; deck values seed the scale |
| `--motion-*` | 1.5 s / 0.55 s / 1.2 s durations + bezier (`:48,175,194`) | same curve endorsed (§5.5) | *(none)* | Web thinking/transition reuse; reduced-motion guard mandatory (E6) |

### 4.5 Dark-ground commitment vs light-mode question

- **Deck:** dark-committed (§1.2). Foundations direction C (dual-ground
  light stations) exists but is ranked last for a timed projected pitch
  (foundations §5.6). Proposal: **dark stays the identity’s primary
  ground.**
- **Web:** light-by-omission today. Three coherent options — human picks
  at §6/D2 (E4): **(i)** dark-primary both surfaces (maximum unity,
  projector-friendly, but login/chat in dark is a commitment for
  long reading sessions); **(ii)** dark deck + light web via *one*
  semantic layer with two mappings (primitives shared, semantic values
  per ground — the architecture in §4.2 supports this with a
  `[data-theme="light"]` block, switched deliberately, never by hex
  transplant); **(iii)** light both (discards the deck’s crafted dark
  identity — highest cost, not recommended).
- **Recommendation (for the gate, not a ruling):** (i) v0, with the
  semantic tier built mapping-ready so (ii) is a mapping addition, not
  a redesign. `prefers-color-scheme` auto-switching is explicitly
  deferred until the human asks (E4) — auto-dark-mode in a demo is a
  projector gamble.
- **Anti-drift checks (Phase-5 governance, §5):** a grep gate failing on
  raw hex/`oklch(` outside `design/identity/tokens.css` in
  `apps/web/src/**` and `presentation/slides/**`; a contrast re-check
  script for changed text tokens; token names frozen by the Phase-2
  gate (renames are breaking changes for both consumers).

---

## 5. Process & sequencing — research → pointers → identity v0 → application

Phases are gated per ADR 0005 §3 (human freeze before application code)
and Plan 19 (one human approval gate at a time across sessions; shared
files are never parallel-edited). Effort = agent/designer days + human
minutes, stated separately because they gate differently.

| Phase | Work | Human effort | Agent effort | Gate / exit |
|---|---|---|---|---|
| **0 — Research** | This document (§§1–4 audit + taxonomy + token proposal) | read (~15 min) | done (this slice) | Human reads; §6 decisions queued |
| **1 — Pointer collection** | Human answers §3 (38 pointers) + §6 decisions; files dropped in `design/identity/assets-inbox/` | **30–60 min** | 0.25 d intake/file-check (formats, licences noted) | Pointers frozen — the identity brief. *No design before this gate.* |
| **2 — Identity v0** | Tokens file (§4 tiers, values from foundations §5.3 + pointers), placement rules (mark/wordmark lockup, clear space, min sizes, don’ts), **typographic-mark fallback if A1=“none”** (wordmark set in display face + rules — placement system, *not* an invented symbol) | review ~30 min | 1–2 d (designer-agent spec + coder tokens file + contrast checks) | **Human freeze of v0** (ADR 0005 §3). Exit: tokens.css + guidelines.md merged |
| **3 — Deck application (v2B)** | Apply v0 to deck on top of the v2A token slice: import tokens.css, retire literals, mark placement on title/overview, print re-check | rehearsal 20 min | 1 d (CSS-level; foundations §5.6 B-effort M if grid rebuild included, S if tokens-only) | Deck gates + projector test (foundations §6 blockers carry over) |
| **4 — Web application** | Plan 54 P1-2 minimal `styles.css` *consuming* tokens + P1-1 thinking indicator (motion tokens) + login screens (Plan 55 slices B/C inherit identity) | demo review 20 min | 1–2 d incremental on Plan 54/55 slices (not a separate restyle slice) | Web gates (typecheck/build + Plan 54 P1-4 tests as they land) |
| **5 — Governance** | Anti-drift grep (§4.5) in gates, guidelines.md upkeep, asset intake rules | — | 0.25 d + trivial CI/gate wiring | Drift = red gate, loops back per ADR 0005 §2 |

### Collision / timing flags (read before scheduling Phases 2–4) ⚠

- **`slice/presentation-v2a` runs NOW on deck tokens** (branch exists in
  this repo [F: `git branch` listing]). It edits `deck.css`/`index.html`
  against foundations §5.3 values. Identity Phase 2 must therefore
  **consume §5.3 as its candidate input** (§4.4) and Phase 3 must
  **sequence after v2A lands** — two simultaneous editors of
  `deck.css`/token literals guarantee merge pain (Plan 19 path-disjoint
  rule). Until v2A merges, the shared tokens file must not be created
  in parallel against v1 literals.
- **`slice/frontend-login-ui` runs on `apps/web`** (Plan 55 slice B; also
  `slice/cognito-login-backend` for slice A). Both edit the same
  components §1 audited (`App.tsx`, `ChatPanel.tsx`, …). Identity Phase 4
  must sequence **with/after** the login UI slice — ideally the login
  slice *introduces* the minimal `styles.css` (Plan 54 P1-2) and identity
  tokens land as its `:root` values, rather than a competing restyle
  branch fighting inline-style removals.
- **Plan 54 P0 before P1, identity rides P1.** Login (P0-1), dead-dep
  removal (P0-2), runtime config (P0-3) are contract/security work; the
  identity must not delay or bundle with them. Phase 4 explicitly
  attaches to P1-1/P1-2 (markdown-safe polish + composer ergonomics),
  which Plan 55 §6 already sequences after B.
- **One human gate at a time** (Plan 19): Phase 1 (pointers) is the
  current gate. v2A and login-ui freezes in their sessions must marshal
  through the coordinator, not queue three approvals on the human.

---

## 6. Decision points for the human (numbered; binary where possible)

Answer alongside §3 (ids cross-reference). Defaults shown = the
foundations/§4 proposal if the human prefers to delegate.

1. **D1 — Primary name:** `desafio-2` · `Agente x402` · personal name?
   (A3/A4) *Default if delegated: project name `desafio-2`, product
   subtitle “Agente x402”.*
2. **D2 — Ground commitment:** dark-only both · dark deck + light web ·
   light both? (E4) *Default: dark-primary v0, semantic layer
   mapping-ready (§4.5).*
3. **D3 — Keep Base blue `#0052ff`?** keep · graphic-only · kill (B3).
   *Default: graphic-only, never small text.*
4. **D4 — Keep gold `#e8b64c`?** keep-as-proof · demote · kill (B4).
   *Default: proof/delta semantics only.*
5. **D5 — Fonts:** vendor OFL (Source Serif 4 + IBM Plex) · accept
   system-stack lottery? (C2) *Default: vendor OFL — foundations §5.1.*
6. **D6 — Gabriel visual language:** adopt · adapt · ignore (D5/F6)?
   *No default — needs the screenshots (F6) to be decidable.*
7. **D7 — Personal mark usage:** provided mark may appear on deck + web ·
   project-only · none-provided → typographic fallback (A1/A5)?
   *Default on “none”: typographic system, no invented symbol (§5 P2).*
8. **D8 — Token home approved?** `design/identity/tokens.css` (§4.1) ·
   alternative path? *Default: as recommended.*
9. **D9 — Accessibility floor:** AA · AAA-target (E1)? *Default:
   AAA-target for identity text tokens (foundations §5.3), AA floor
   elsewhere.*
10. **D10 — Print handout co-equal?** screen-first (print = fallback) ·
    print-artefact co-equal (foundations direction C)? *Default:
    screen-first.*

---

## 7. Sources & handoff

- **Code [F]:** `presentation/slides/assets/deck.css`, `presentation/slides/index.html`,
  `apps/web/{index.html,package.json,vite.config.ts,src/main.tsx,src/App.tsx,src/components/*.tsx}` —
  line anchors inline (§1). No CSS file exists under `apps/web/` (glob-verified).
- **In-repo research [F]:** `presentation/research/design-foundations.md`
  (§2.4 contrast table, §5.1 type, §5.2 grid, §5.3 tokens, §5.6 directions),
  `presentation/research/trends.md` (offline constraint, quality bar).
- **Plans [F]:** `docs/plans/54-frontend-reevaluation.md` (P0/P1, Gabriel §2),
  `docs/plans/55-cognito-login-invites.md` (slices A/B/C), `docs/plans/19-agent-manager-worktrees.md`
  (parallel rules), `docs/adr/0005-locked-agent-directives.md` (§§2–4 gates/freeze).
- **Brand literature [S]:** Wheeler (2017), Olins (2014/2008), Aaker
  (1991/1996), Kapferer prism (*Strategic Brand Management*, eds. through
  2020s), Maerz & Paul (1930), Müller-Brockmann (1981), Lupton (2010),
  Bringhurst (2012), Norman (2013), Pentagram identity practice
  (published case/guideline conventions). WCAG 2.2 / MDN OKLCH were
  consulted firsthand *in the foundations research* and are reused here
  by computed value, not re-derived.
- **Computed this session [F method]:** §1.3 contrast ratios (WCAG 2.2
  luminance formula; Python). Deck-side ratios cross-check foundations
  §2.4 exactly.

**Handoff (template per role protocol):** goal = pointers checklist +
token architecture for one deck+web identity · acceptance = human
answers §3/§6 (gate, Phase 1) · diff = this doc only · gates = docs-only
slice (no code gates apply; evidence = file anchors above) · loop count
0 · pending = human pointers (38) + D1–D10 · risks = v2A/login-ui
collisions (§5 flags), metric-lottery fonts until D5, projector washout
until tested on hardware · next = Phase 1 intake, then Phase 2 identity
v0 *after* v2A lands.

*End of research. Companion docs: `design-foundations.md` (deck form),
`trends.md` (deck format/tooling), Plan 54 (web hardening programme),
Plan 55 (login slices). No logo was created and none was invented; no
code or CSS was changed by this document.*
