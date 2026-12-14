# Design identity guidelines

## Canonical source law

- `design/identity/tokens.css` is the canonical source for visual
  identity tokens and the **only** file allowed raw hex / `oklch()`
  values. Consumers (`apps/web/src/styles.css`,
  `presentation/slides/assets/deck.css`) import it and must not carry
  local copies, raw hex, or `oklch()` literals.
- Token names are frozen at landing. Renaming a token is a breaking
  change for both consumers.
- Print canonical is hex. OKLCH parity loads only under `@supports`
  for screen.

## Tiers

- **Tier 1 — primitives** (`--color-*`): raw hex/OKLCH color steps.
  Consumed by the semantic tier only.
- **Tier 2 — semantic** (`--surface-*`, `--text-*`, `--accent-*`,
  `--proof*`, `--border-*`, state and bubble/avatar surfaces):
  surface jobs, bound via `var()` to primitives where a primitive
  exists; alpha tokens keep `rgba()` literals.
- **Tier 3 — component** (`--cmp-*`): one-component bindings,
  currently deck-only (`--cmp-deck-*`).
- **Scale**: `--font-*`, `--space-*`, `--radius-*`, `--shadow-*`,
  `--motion-*` (verbatim values; motion tokens pair duration/easing
  as today's literals, Q10=A).

## Contrast recompute rule

- Header of `tokens.css` carries the contrast pairs on
  `--surface-ground` (Plan 70 §1.1: text-primary 15.96,
  text-secondary 14.21, text-muted 7.80, accent-text 7.80,
  proof 10.65, proof-soft 14.20; brand 3.46:1 graphic-only).
- **Recompute on any value change** (WCAG 2.2) before landing.
  `--accent-brand` is graphic-only, never text.

## Green candidate (unused)

- `--color-verified` / `--state-verified` /
  `--state-verified-surface` are CANDIDATE tokens sourced from the
  logo mark flow color. They are **unused until human confirms**;
  no component may consume them. The mark artwork is distinct from
  tokens. Gold (`--proof`) keeps proof semantics unchanged.

## Mark usage

- Master `design/identity/assets/logo.svg` is byte-identical to
  `docs/references/logo.svg` (human mark, Q11=B); do not edit it.
- Mechanical derivations in `design/identity/assets/` (geometry and
  viewBox unchanged): `logo-mono.svg` (all-black on white),
  `logo-reverse-mono.svg` (all-white on dark),
  `favicon-32.svg` / `favicon-16.svg` (32/16 sized master cuts).
  Web favicon is `apps/web/public/favicon.svg` (copy of
  `favicon-32.svg`).
- Clearspace: **no clearspace spec exists yet** — keep padding
  around the mark at least the mark's stroke width.

## Iconography note

- No emoji in UI chrome (Q9). An inline SVG icon subset is a
  follow-up, not part of the tokens landing slice.
