# Presentation — operating instructions for agents

This file governs every edit under `presentation/` (deck, script, audit
docs, assets). It is binding on any agent session touching this tree:
if a change cannot satisfy a rule below, stop and escalate instead of
shipping it quietly. Slides and `script.md` are pt-BR (audience
language); this file and `gauntlet.md` are English (repo rule).

## 1. Condensed slides

- One claim per slide. If a station needs two claims, split it or
  demote one claim to speaker notes.
- Hard caps per station: at most 6 short bullets (prose blocks) and at
  most 90 visible words, counting **all** visible station text tokens
  — kicker, headline, card labels, footnotes, and code-excerpt tokens
  included. Counting method: whitespace `\S+` split over visible text;
  HTML comments and the `data-notes` attribute are excluded.
- Design new content to 85 tokens or fewer, leaving margin under the
  90 hard cap for late wording fixes.
- Detail belongs off-slide: spoken explanation goes to `script.md`;
  audit trails, recounts, and evidence go to `gauntlet.md` / `data.md`.
  A slide is an index card, never a document page (wall-of-text slides
  fail the caps above by construction).
- 7-minute timebox, fixed beats: problema 1′ → solução 2′ →
  resultado 3′ → perguntas 1′. Reserve beats (como, mutação,
  segurança) live in perguntas / appendix time and must not displace
  the demo or KPI beats.
- Overflow remedy is always subtraction: cut words, or move the
  content into `data-notes` / `script.md` / appendix. Never squeeze
  font size, line-height, or margins to force text onto a station.

## 2. Time budgeting

- Budget rendering, screenshots, and revision loops **upfront**:
  plan at least the iterations shoot → view → fix → re-shoot before
  starting, and reserve wall-clock for each loop in the slice budget.
- If time runs short, cut content (drop a station, a card, bullets) —
  never cut verification. An unverified slide is unfinished work, not
  a smaller deliverable.

## 3. Code excerpts

- Every excerpt carries a header line directly above the block:
  `path:line-range` of the source file (repo-relative path).
- Use a language-tagged block (`class="language-python"` for Python)
  inside a plain container (e.g. `div.excerpt`); never reuse a text
  card class for code.
- At most 12 lines per excerpt, ellipsis lines included. Mutation/change
  excerpts: at most 4 lines. General excerpts: at most 12 lines.
  Rationale (human tightening 2026-12-15): mutation demos must stay
  glanceable; one changed line and its immediate context only. Omissions
  inside an excerpt are a single ellipsis-only line — never blank
  lines, comments, or "..." inline fragments.
- Mutation points use ONE accent scheme on gray base code, identical
  deck-wide: `.excerpt .mp` (green, bold) wraps only the tokens
  mutmut may rewrite (comparisons, constants, operators), token by
  token — never whole lines. `.excerpt .mp-bad` (red on dark red)
  marks only the single surviving mutant's flipped token.
- Verify excerpt text **and** line numbers against the current tree
  at edit time by reading the source file. Never copy an excerpt from
  a plan doc, a PR body, or memory without re-reading the source.

## 4. Screenshots are mandatory

- Serve the deck zero-dependency from the **repo root**:

  ```bash
  python3 -m http.server 8000 --directory .
  # open http://localhost:8000/presentation/slides/
  ```

  Serving from `presentation/slides/` 404s
  `../../../design/identity/tokens.css`, which silently breaks deck
  styling. Repo-root serving is the supported method.
- Screenshot **every changed slide** headless. Record, in the PR
  body (or slice handoff): binary + version, viewport (≥1280×800;
  1600×1000 preferred), URL including station hash (`#/n`), and date.
- View each captured image yourself (Read tool). Fix
  overflow/clipping/contrast/overlap in the HTML/CSS and re-shoot
  until the shot is clean. "Rendered without error" is not evidence;
  the viewed image is.
- Known-good binary on this host: `google-chrome` 154 headless
  (`--headless=new --disable-gpu --no-sandbox --hide-scrollbars
  --window-size=1600,1000 --virtual-time-budget=...`). The host
  `chromium` binary is broken here (libav). Fallback: the Playwright
  bundled chromium (`chromium_headless_shell-*` under
  `~/.cache/ms-playwright/`).
- Fragment stations: reveal all fragments before capture, or design
  the station fragment-free (the mutation stations are frag-free).
- Never skip screenshots silently. If a shot cannot be produced,
  record the blocker honestly in the PR body with what was tried.

## 5. Numbers and language

- Recount every number before it goes on a slide, using the methods
  in `gauntlet.md` §Recounts (grep / AST-parse commands recorded
  there). Never reuse a stale figure from an older deck, plan, or PR.
- Slides and `script.md`: pt-BR. `AGENT.md` and `gauntlet.md`:
  English. Keep pt-BR only for timebox labels (e.g. "problema 1′")
  and quoted audience examples.

## Pre-PR checklist

- [ ] Each changed station: one claim, ≤6 bullets, ≤85 visible
      tokens counted with the §1 method (report the count).
- [ ] Every excerpt: `path:line-range` header, language tag,
      ≤12 lines (≤4 for mutation/change excerpts), `.mp` green on
      mutation points only (`.mp-bad` red only for a surviving
      mutant token), re-read from the live tree.
- [ ] Every changed slide screenshotted from repo-root serving,
      each image viewed, defects fixed and re-shot until clean;
      binary/version/viewport/URL/date recorded.
- [ ] Every number recounted with the `gauntlet.md` methods.
- [ ] No demo/KPI beat displaced; no font-squeezing anywhere.
- [ ] Only `presentation/**` touched; nothing committed without an
      explicit human go-ahead.
