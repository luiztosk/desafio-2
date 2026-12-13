# Trend research — why this deck looks the way it does

Accessed 2026-12-13. Goal: fresh, cinematic, not blocky-academic — with a
hard constraint of **offline reliability** on presentation day (no CDN).

## References found

1. **impress.js** (github.com/impress/impress.js) — Prezi-inspired zooming
   canvas: steps positioned in 2D/3D space (`data-x/y/z`, rotate, scale),
   camera flies between them. Exactly the "timeline that zooms in and out"
   the human asked for. **Adopted as the core model** (custom reimplementation,
   zero dependencies — impress.js itself is a single JS file, but vendoring
   our own ~200-line engine keeps full control of fragments/notes/HUD).
2. **reveal.js** (revealjs.com) — dominant HTML deck framework; patterns
   borrowed: **fragments** (stepped reveals within a slide), **speaker view**
   (notes + timer, key `S`), **overview mode** (whole deck at a glance, key
   `O`/Esc), hash routing (`#/n`), auto-animate philosophy (elements move
   instead of cutting). Not adopted wholesale: framework weight + CDN risk.
3. **Prezi / zooming-canvas narrative** (via impress.js lineage) — one
   continuous spatial metaphor: the audience sees the whole journey map,
   then dives into each station. Our closing station deliberately zooms
   back out to the full path (problem → solution → result) before Q&A.
4. **Modern product-keynote direction** (2025–26 mainstream decks):
   dark surfaces, one accent color, oversized serif/display type, hairline
   rules, tabular numerals for data, generous negative space, motion that
   explains (bars grow, path draws) rather than decorates. Implemented as:
   ink-navy near-black + Base blue + warm gold (USDC/settle accent),
   Georgia serif display + system sans + mono for hashes/figures, film
   grain overlay for materiality.

## Deliberate non-choices

- **No runtime CDN** (fonts/libraries): presentation machines lie; everything
  is local files. System font stacks chosen to degrade gracefully.
- **No stock photos / gradients-as-content**: diagrams and data are live HTML
  (architecture flow nodes, animated KPI bars) so numbers stay editable.
- **No scroll-jacking**: keyboard/click/touch step navigation only; wheel
  scrolling intentionally not hijacked (laptop trackpads happen mid-talk).
- **Reduced motion honored**: `prefers-reduced-motion` disables flights.

## Quality bar ("business-card standard")

Per the human's Bateman-scene instruction, materiality details that signal
craft: 1px hairline borders with inner top highlight, layered radial glows,
serif italics for the emotional beat of each headline, mono-spaced figures,
a dotted gold journey path drawn through every station, and a printed
stylesheet that stacks stations cleanly for PDF handouts.
