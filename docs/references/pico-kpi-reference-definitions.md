# pico KPI reference definitions (z_reference vs Z-oracle vs oracle_best)

Recorded 2026-12-16 for the `pico`/`nano` benchmark (`benchmarks/pico.py`,
Plan 82). Three different price references exist; do not conflate them.

| Reference | Per-case computation | Shipping | Used for |
|---|---|---|---|
| `z_reference_total` | `min(price_s)` — cheapest catalog list price across stores | **Excluded** | Current Plan 82 §4.1 score term (`z_reference_total - oracle_best_total`) and `diff_vs_z_brl`; `z_reference_mean_committed` |
| Z-oracle (`commits.z.total`, `z_oracle_from_table`) | Commit at the store with the lowest catalog list price, then price that commit with the oracle total for the case CEP/method | **Included** | Corrected Z baseline (human-ruled 2026-12-16); `captured_saving_baseline_brl` (over the cell's committed subset); proposed primary KPI baseline with non-commits filled with Z-oracle |
| `oracle_best_total` | FULL-best commit: best store + best applicable coupon + shipping, via `compute_final_price` | **Included** | Score upper bound and captured-saving denominator (`Z-oracle - oracle_best`) |

## pico-m reference means (20 cases, config `3a7f8d921d04`)

- Mean `z_reference_total`: **R$ 2,093.0705** (freight-free list reference)
- Mean Z-oracle (`commits.z.total`): **R$ 2,097.5030** (min-list store + oracle shipping)
- Mean `oracle_best_total`: **R$ 1,767.9600** (FULL-best incl. shipping)

The two Z figures differ on 7/20 delivery cases where shipping is nonzero;
pickup cases are identical. On the `z_reference_total` basis one case
(`pico-prod_1021el6j4-20000-std`, 157.32 vs 171.09) has denominator `<= 0`
and is excluded from the current score (`n_score_cases = 19/20`). On the
Z-oracle basis all 20 cases have positive denominator
(`Z-oracle - oracle_best`, minimum R$ 15.73).

## Current vs Z-oracle-filled averages

Current `benchmarks/pico.py` behavior:

- `avg_final_total_brl` = mean `compute_final_price(last_commit, inv)` over
  the **committed subset only** (no fill-in for no-commit cases).
- `diff_vs_z_brl` = that avg minus mean `z_reference_total` over the same
  committed subset.
- `score` = `100 × mean(term over n_score_cases)`, where `term =
  clamp((z_reference_total - actual_total) / (z_reference_total -
  oracle_best_total), 0, 1)`; no-commit contributes `term = 0`.
- `captured_saving_pct` = `100 × (P_baseline - P_arm) / (P_baseline -
  P_optimum)` over the committed subset, with `P_baseline` = mean Z-oracle
  over that subset and `P_optimum` = mean `oracle_best_total` over that
  subset.

Z-oracle-filled alternative KPI (shown to the human on 2026-12-16):

- `filled_total(case) = actual_total(case)` when the arm committed,
  otherwise `Z-oracle(case)`.
- `avg_final_filled = mean(filled_total over all 20 cases)`.
- `diff_vs_z_oracle = avg_final_filled - mean(Z-oracle over all 20 cases)`.
- `term_z_oracle = clamp((Z-oracle - filled_total) / (Z-oracle -
  oracle_best_total), 0, 1)`; no-commit gives `term = 0`.
- `score_z_oracle = 100 × mean(term_z_oracle over the 20 positive-denominator
  cases)`.
- `captured_saving_z_oracle = 100 × (mean(Z-oracle) - avg_final_filled) /
  (mean(Z-oracle) - mean(oracle_best_total))`.

This removes the committed-subset skew from `avg_final_total_brl` (e.g. the
Z cell no longer appears to improve from R$ 2,213.22 to R$ 2,029.50 merely
because it committed fewer expensive cases): under the filled basis every Z
cell averages R$ 2,097.50 regardless of commit count, while commit-rate and
score still expose the missing commits.
