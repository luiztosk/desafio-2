# 84 — Captured-saving score (display scale for pico/nano arms)

> Human-proposed 2026-12-16. Companion to Plan 82 (bench) and
> Plan 83 (landscape). Documentation only — computation lands with
> the first pico-S run results; the per-case 0–100 term already
> implemented in Plan 82 remains the internal scoring primitive.

## Definition

For each arm, over the committed subset (same subset as the
existing `_price_averages` KPI means):

```
captured_saving = 100 × (P_baseline − P_arm) / (P_baseline − P_optimum)
```

- `P_baseline` — mean final total of arm Z (sem ferramentas pagas:
  cheapest catalog list-price strategy, freight uncalculated).
- `P_arm` — mean final total of the arm (oracle-verified via
  `compute_final_price`, committed subset).
- `P_optimum` — mean oracle-best total (full tools, best store +
  best applicable coupon + shipping), computed offline per case.

Scale: **0 at baseline** (arm achieves nothing beyond Z),
**100 at oracle optimum** (arm captures the entire available
saving on every divergent case). Negative diffs in R$ remain the
primary columns; this score is the scale-free companion so arms
stay comparable when case prices move (catalog repricing,
different product mixes, S vs M tiers).

## Why

Money diffs (`−R$ x` vs Z) don't travel: a −R$ 20 saving reads
differently on a R$ 200 cart than on a R$ 3,000 one. Captured
saving normalizes by the saving that was actually available
(`P_baseline − P_optimum`, guaranteed > 0 per case by the
divergent-case filter), so the score answers "what fraction of
the attainable saving did this arm capture?" — the KPI question
the bench exists to answer.

Worked illustration (session 19fc140b pattern, R$): baseline
list-price best 857,43 (libre) → optimum total 728,87 (china,
TECH25 + frete) → denominator 128,56. An arm committing china
at 728,87 scores 100; mara at 853,44 scores
100 × (857,43 − 853,44) / 128,56 ≈ **3,1** — abundant discount
theatre, almost no captured saving.

## Honesty rules (bound to Plan 82/83)

- P_arm averages are over the **committed subset** (existing
  `_price_averages` semantics); **commit-rate is always displayed
  adjacent** to the score — a high captured-saving with a low
  commit-rate is visible, not hidden.
- The per-case 0–100 term score (Plan 82: no-commit = 0 term)
  remains the internal primitive; captured_saving is the
  display aggregate. Both are reported; neither replaces the
  R$ means.
- Denominator ≤ 0 cases cannot exist under the divergent-case
  filter (per-case Z > optimum by construction); aggregate
  denominator is the sum-positive mean gap — if a future case
  set violates this, the score is reported as `n/a (denom ≤ 0)`,
  never fabricated.
- Small-n caveat per Plan 83: at n=10/20 these are descriptive
  statistics of a synthetic divergent set, not population
  estimates (Wilson intervals on commit-rates; no significance
  claims).

## Compute-after-first-run

Captured-saving values are calculated from the first pico-S run
results (results_pico_s.json) once the cap/model patch lands and
the run executes; values are appended to Plan 82 §outcome and
benchmarks/LOG.md, not retrofitted into projections.

**Note (2026-12-16, first pico-s run):** ratio-of-means on the first
run reads **−170.7%** — Z reference mean 2154.11, optimum mean 1811.18,
FULL committed average 2739.38 from its single most-expensive committed
case (1/10 commits; Plan 82 §11). This is a subset-bias artifact (n=1
committed subset vs tier-wide baseline/optimum means), **not** negative
savings skill. Rule: report `captured_saving` only at/near-full commit;
below full commit the headline is the per-case commit-penalized score
(Plan 82 §4.1). Formula unchanged.
