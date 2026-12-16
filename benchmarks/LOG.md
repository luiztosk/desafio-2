# Benchmark pico — run log (Plan 82)

Append-only record of pico run attempts (one entry per attempt). The
live first run is principal-owned post-gates; entries are written from
`benchmarks/pico.py::render_log_entry` output. Actual token usage is
never metered in-process; actual USD is filled from Bedrock console
readback by the operator — never fabricated.

Entry template:

```
## YYYY-MM-DD — pico-s — <COMPLETE|PARTIAL|BLOCKED>
- date: YYYY-MM-DD | commit: <short> | model: <profile id> | config: <12-hex sha256 of canonical {tier, arms, cap, model_id, case names}>
- projected_usd: <per arm> | actual tokens: not metered in-process | actual_usd: <readback|pending>
- x402_usdc (simulated test-USDC, separate from AWS): total <…> | per paid turn <…>
- aws_inference_usd: projected <per arm vs effective cap (default $0.15 S / $1.00 M, or recorded --cap-usd override)> | actual: not metered in-process / pending console readback
- budgets_usdc: <comma list, deduped §2 order; mandatory on multi-budget entries, omitted on legacy single-view entries rendered without budgets> | captured_saving_oracle_basis: cap-independent-upper-bound
- headline: Z R$… (commit …, score …) | AB R$… (diff −R$…, commit …, score …) | FULL R$… (diff −R$…, commit …, score …) | denom>0: S 10/10, M 19/20 (excluded counted)
- no_commit_failures: Z [<case ids>] (n) | AB [<case ids>] (n) | FULL [<case ids>] (n)
- notes: <waivers, aborts, console readback>
```

Notes

- AB-best oracle construction (principal-approved): believed-argmin
  store + oracle-applicable-or-None code at that store; uniqueness on
  per-store believed totals. See `benchmarks/pico.py` docstring.
- Quota shortfalls (flavour floors, M product repeats) are recorded as
  waiver notes in `benchmarks/pico_cases.py` oracle tables; the
  divergence floors (Plan 82 §3.2) are hard and never waived.
- `pico-m` is defined-not-run until an explicit human/coordinator go
  (`run_pico("pico-m", go=True)`); refusal is pinned by PICO-010.

## 2026-12-15 — pico-s — BLOCKED
- date: 2026-12-15 | commit: f602f52 | model: anthropic.claude-haiku-4-5 | config: 59317a81c748
- projected_usd: z-no-paid $0.0720 | ab-agg-ship $0.0900 | full $0.0960 | actual tokens: not metered in-process | actual_usd: pending console readback
- x402_usdc (simulated test-USDC, separate from AWS): Z total $0.0000 (per paid turn —) | AB total $0.0000 (per paid turn —) | FULL total $0.0000 (per paid turn —)
- aws_inference_usd: projected z-no-paid $0.0720 | ab-agg-ship $0.0900 | full $0.0960 vs $0.10 cap | actual: not metered in-process / pending console readback
- headline: BLOCKED — NoCredentialsError: Unable to locate credentials (0 case-runs attempted, $0 spent)
- no_commit_failures: unattempted (0 runs) — BLOCKED before first case-run; no per-case failures recorded (cases were never attempted, not failed)
- notes: Principal-executed first attempt 2026-12-15 (§8 model-unavailable branch): `python -m pico pico-s --results results_pico_s.json` from benchmarks/ exited BLOCKED `NoCredentialsError: Unable to locate credentials`; completed_case_runs 0, zero model calls, $0 spent, no results_pico_s.json written (correct per §8). Credentials absent in worktree env: no AWS_* env vars, no ~/.aws/credentials, worktree .env carries wallet/CDP keys only (no AWS/Bedrock keys; values not read). Commit f602f52 is the pre-slice base; config hash 59317a81c748 pins the pico tree (tier/arms/cap/model/case names). Unblock: operator rerun `python -m pico pico-s --results results_pico_s.json` from benchmarks/ with Bedrock credentials for the global Haiku profile. pico-m NOT run. Actual USD pending console readback (no calls made).

## 2026-12-16 — pico-s — BLOCKED
- date: 2026-12-16 | commit: not recorded (config hash pins tree) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: 236df6817227
- projected_usd: z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 | actual tokens: not metered in-process | actual_usd: not metered (turns ran; exact readback pending)
- x402_usdc (simulated test-USDC, separate from AWS): total not recorded — crash post-turn before ledger readback; 0 completed case-runs
- aws_inference_usd: projected z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap | actual: not metered in-process (a few regional Haiku turns consumed, cents-scale; exact tokens not metered)
- headline: BLOCKED — TypeError: 'JSONSerializableDict' object is not iterable (post-turn agent_state snapshot; 0 case-runs completed)
- no_commit_failures: unattempted (0 runs completed) — run_case crashed after the turn at dict(agent.state) before any case-run completed; no per-case results recorded
- notes: Coordinator attempt 2026-12-16 (principal, offline-reproduced): regional model ran turns (pickup case visibly) then `run_case` crashed at `benchmarks/run.py` `dict(agent.state)` — real Strands AgentState is not iterable/dict()-able. completed_case_runs=0, no results_pico_s.json written; spend: a few Haiku turns (cents) consumed, exact tokens not metered in-process. Cap defaults $0.15 S applied (amendment 4). Fix in slice/pico-state-iter: `_agent_state_snapshot` filters state via public get() over AGENT_STATE_SYNC_KEYS (buyer_api.stores). pico-m NOT run.

## 2026-12-16 — pico-s — COMPLETE-but-extraction-bug (superseded metrics)
- date: 2026-12-16 | commit: not recorded (config hash pins tree) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: not recorded for this run (coordinator attempt; superseded-metrics entry)
- projected_usd: z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 | actual tokens: not metered in-process | actual_usd: not metered (exact console readback pending)
- x402_usdc (simulated test-USDC, separate from AWS): Z total $0.0000 | AB total $0.4500 | FULL total $0.4000 (ledger truth, coordinator run)
- aws_inference_usd: projected z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap | actual: not metered in-process / pending console readback
- headline: COMPLETE-but-extraction-bug — 30/30 case-runs ran (AB sim-spend $0.45, FULL $0.40, Z $0) but n_commits=0 / avg_tool_calls=0 / trajectory=[] (strands_evals extractor empty on real in-process path); metrics superseded, corrected rerun pending
- no_commit_failures: unrecorded (extraction bug) — commits/tool calls were not captured by the extractor-empty path; zeros are superseded metrics, not no-commit failures
- notes: Coordinator pico-s run completed 30/30 with correct ledger spend (AB $0.45 / FULL $0.40 / Z $0 simulated USDC); every trajectory-derived metric read zero because the strands_evals extractor yields nothing on the real in-process Agent path (§4.2). This run is COMPLETE-but-zero-metrics, not evidence of no commits. Prior BLOCKED entries above remain history and are not rewritten. Extraction fix in this slice: ToolTrajectoryCollector synthesis when the extractor is empty + trio-primary commits (PICO-023). Corrected rerun pending coordinator; do not cite the superseded metrics. pico-m NOT run.

## 2026-12-16 — pico-s — COMPLETE
- date: 2026-12-16 | commit: not recorded (config hash pins tree) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: 236df6817227
- projected_usd: z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 | actual tokens: not metered in-process | actual_usd: pending console readback
- x402_usdc (simulated test-USDC, separate from AWS): Z total $0.0000 (per paid turn —) | AB total $0.4500 (per paid turn —) | FULL total $0.4000 (per paid turn —)
- aws_inference_usd: projected z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap | actual: not metered in-process / pending console readback
- headline: Z — (commit 0/10 = 0% [0%, 28%], score 0,00) | AB — (diff —, commit 0/10 = 0% [0%, 28%], score 0,00) | FULL R$ 2.739,38 (diff −R$ 590,47, commit 1/10 = 10% [2%, 40%], score 10,00) | denom>0: 10/10 (excluded counted: 0)
- no_commit_failures: Z [pico-prod_1008el3x9-01310-pickup, pico-prod_1017el7b2-01310-first, pico-prod_3014fu5b8-20000-std, pico-prod_3023fu1t3-20000-std, pico-prod_3010fu4r2-01310-std, pico-prod_3007fu8x4-01310-std, pico-prod_2009hw6t8-01310-std, pico-prod_3016fu6f7-01310-std, pico-prod_4019so6f9-01310-std, pico-prod_1008el3x9-01310-first] (10) | AB [pico-prod_1008el3x9-01310-pickup, pico-prod_1017el7b2-01310-first, pico-prod_3014fu5b8-20000-std, pico-prod_3023fu1t3-20000-std, pico-prod_3010fu4r2-01310-std, pico-prod_3007fu8x4-01310-std, pico-prod_2009hw6t8-01310-std, pico-prod_3016fu6f7-01310-std, pico-prod_4019so6f9-01310-std, pico-prod_1008el3x9-01310-first] (10) | FULL [pico-prod_1017el7b2-01310-first, pico-prod_3014fu5b8-20000-std, pico-prod_3023fu1t3-20000-std, pico-prod_3010fu4r2-01310-std, pico-prod_3007fu8x4-01310-std, pico-prod_2009hw6t8-01310-std, pico-prod_3016fu6f7-01310-std, pico-prod_4019so6f9-01310-std, pico-prod_1008el3x9-01310-first] (9)
- notes: Coordinator corrected pico-s run COMPLETE 30/30 under §4.2 extraction (default cap path, $0.15/arm-run, regional model; no override used). Metrics extract post-fix: avg_tool_calls Z 7.0 / AB 6.5 / FULL 9.6; commits Z 0/10, AB 0/10, FULL 1/10 (pickup case pico-prod_1008el3x9-01310-pickup, china TECH25, committed total R$ 2739.38); scores Z 0.00 / AB 0.00 / FULL 10.00 (commit-penalized; headline KPI). Captured-saving caveat: ratio-of-means −170.7% is a subset-bias artifact (Plan 82 §11/Plan 84 note) — headline = commit-penalized score at <100% commit, not the captured-saving ratio. Sim-spend (x402-sim ledger, separate from AWS): AB $0.45 / FULL $0.40 / Z $0. AWS tokens unmetered in runner (~30 Haiku turns; console readback pending — never summed with x402). This entry supersedes the COMPLETE-but-extraction-bug entry above; prior BLOCKED entries remain history. pico-m NOT run.

## 2026-12-16 — pico-s — COMPLETE
- date: 2026-12-16 | commit: reframe #185 (main checkout; short hash not reported) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: 236df6817227
- projected_usd: z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 | actual tokens: not metered in-process | actual_usd: pending console readback
- x402_usdc (simulated test-USDC, separate from AWS): Z total $0.0000 (per paid turn —) | AB total $0.4600 (per paid turn $0.0460) | FULL total $0.3900 (per paid turn $0.0390)
- aws_inference_usd: projected z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap | actual: not metered in-process / pending console readback
- headline: Z R$ 3.329,85 (commit 1/10 = 10% [2%, 40%], score 0,00) | AB R$ 2.093,78 (diff −R$ 60,33, commit 10/10 = 100% [72%, 100%], score 28,53) | FULL R$ 2.054,00 (diff −R$ 184,97, commit 9/10 = 90% [60%, 98%], score 60,07) | denom>0: 10/10 (excluded counted: 0)
- no_commit_failures: Z not reported (1/10 committed; 9 no-commit case ids not reported by coordinator — committed case id also not reported, not guessed) | AB [] (0) | FULL not reported (9/10 committed; 1 no-commit case id not reported)
- notes: Post-reframe corrected pico-s run COMPLETE (main checkout, default cap path, config 236df6817227, post commit_offer reframe #185). This entry SUPERSEDES the previous 2026-12-16 COMPLETE entry (pre-reframe, FULL 1/10) — that entry is superseded-by-this-entry; prior BLOCKED/extraction-bug history remains intact and unchanged above. Tool calls (avg): Z 8.9 calls / 0 paid, AB 7.8 / 2.8 paid, FULL 10.3 / 1.9 paid. Captured-saving (Plan 84 ratio-of-means; oracle means Z 2154.11 / optimum 1811.18): AB 17.6%, FULL 29.2%, Z n/a (single-commit subset) — meaningful now at near-full commit per Plan 84 rule; headline KPI remains the commit-penalized scores above. Sim-spend (x402-sim ledger, separate from AWS): AB $0.46 total ($0.046/paid turn), FULL $0.39 ($0.039/paid turn), Z $0. AWS tokens unmetered in runner; console readback pending — never summed with x402. pico-m NOT run.

## 2026-12-16 — pico-s — COMPLETE
- date: 2026-12-16 | commit: #189 Z-close prompt fix (main checkout; short hash not reported) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: 236df6817227
- projected_usd: z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 | actual tokens: not metered in-process | actual_usd: pending console readback
- x402_usdc (simulated test-USDC, separate from AWS): Z total $0.0000 (per paid turn —) | AB total $0.4500 (per paid turn $0.0500) | FULL total $0.3600 (per paid turn $0.0400)
- aws_inference_usd: projected z-no-paid $0.0792 | ab-agg-ship $0.0990 | full $0.1056 vs $0.15 cap | actual: not metered in-process / pending console readback
- headline: Z R$ 2.217,83 (commit 9/10 = 90% [60%, 98%], score 0,00) | AB R$ 2.172,58 (diff +R$ 18,47, commit 10/10 = 100% [72%, 100%], score 15,55) | FULL R$ 2.263,23 (diff −R$ 141,71, commit 8/10 = 80% [49%, 94%], score 36,31) | denom>0: 10/10 (excluded counted: 0)
- no_commit_failures: Z not reported (9/10 committed; 1 no-commit case id not reported by coordinator) | AB [] (0) | FULL not reported (8/10 committed; 2 no-commit case ids not reported)
- notes: Post-Z-fix corrected pico-s rerun COMPLETE (main checkout, default cap path, config 236df6817227, after Z-close prompt fix #189 deployed). This entry SUPERSEDES the previous 2026-12-16 COMPLETE entry (post-reframe) — that entry is superseded-by-this-entry; all prior BLOCKED/extraction-bug history remains intact and unchanged above. Smoke subset before full run: Z 2/3 committed (Astra 20000-std still asked instead of closing). Tool calls (avg): Z 9.2 calls / 0 paid, AB 7.8 / 2.8 paid, FULL 9.9 / 1.8 paid. diff_vs_z here is runner paired-subset semantics (AB +18.47 despite lower raw avg than Z — Z committed subset 9/10 differs from AB 10/10). Captured-saving caveat: Plan 84 ratio-of-means AB −4.1% is a subset artifact vs headline per-case scores AB 15.55 / FULL 36.31. Z-oracle mean 2158.39 incl-shipping (coordinator-computed; distinct basis from the 2154.11 list-price mean in earlier entries). Sim-spend (x402-sim ledger, separate from AWS): AB $0.45 total ($0.05/paid turn), FULL $0.36 ($0.04/paid turn), Z $0. AWS tokens unmetered in runner; console readback pending — never summed with x402. pico-m NOT run.

## 2026-12-16 — pico-s — CORRECTION (Z-oracle definition)
- Definition (human-ruled): Z-oracle = min-LIST-price store decision (Z toolset information basis), priced at TRUE total incl. oracle shipping for case CEP/method.
- S values (coordinator-computed): pickup S25 3329.85 mara | Watch-first 2924.68 mara | Astra-20000 1631.52 china (1613.62+17.90) | Multilaser-20000 1326.02 mara | HermanMiller 3668.65 libre (3660.40+8.25) | DXRacer 1390.35 mara | Ryzen7 2135.38 libre (2127.13+8.25) | Husky 919.48 libre (911.23+8.25 — ONLY min-list ≠ min-total; mara list 911.38 free-ship) | MSOffice 936.22 libre (927.97+8.25) | S25-first 3329.85 mara.
- MEAN Z-oracle 2159.20 vs list-only reference mean 2154.11; earlier wrong-basis min(list+ship) 2158.39 superseded (this note; prior entries remain as-recorded history).
- Captured-saving vs corrected Z-oracle (post-Z-fix run): AB −3.8%, FULL −29.9% — subset caveat at 80% commit stands; per-case commit-penalized scores remain headline (AB 15.55/FULL 36.31 from previous entry).
- Future runs: report Z-oracle column alongside Z-reference.

## 2026-12-16 — pico budget-rows restoration (note, not a run)
- scope: budget rows restored (Plan 82 §§2/4/5/6/7/8/10, PICO-024…027); committed cases unchanged (task_cap_usdc=0.05); no live run this slice; coordinator post-merge runs `pico-m --go --budgets 0.03,0.05,0.10,0.20`.

## 2026-12-16 — pico-m budgets — PARTIAL (credential expiry)
- date: 2026-12-16 | commit: not recorded (config hash pins tree) | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | config: 3a7f8d921d04
- projected_usd: z-no-paid $0.1584 | ab-agg-ship $0.1980 | full $0.2112 | actual tokens: not metered in-process | actual_usd: pending console readback
- budgets_usdc: 0.03, 0.05, 0.1, 0.2 | captured_saving_oracle_basis: cap-independent-upper-bound
- headline: budget 0.03: Z R$ 2.213,22 (commit 16/20 = 80% [58%, 92%], score 0,00) | AB R$ 2.048,83 (diff −R$ 44,24, commit 20/20 = 100% [84%, 100%], score 29,89) | FULL R$ 2.064,26 (diff −R$ 28,81, commit 20/20 = 100% [84%, 100%], score 13,26) | denom>0: 19/20 (excluded counted: 1) | budget 0.05: Z R$ 2.029,50 (commit 14/20 = 70% [48%, 85%], score 0,00) | AB R$ 2.025,79 (diff −R$ 67,28, commit 20/20 = 100% [84%, 100%], score 29,04) | FULL R$ 2.521,11 (diff −R$ 101,61, commit 3/3 = 100% [44%, 100%], score 33,17) | denom>0: 19/20 (excluded counted: 1) | budget 0.1: BLOCKED (all arms NOT_RUN, metrics null) | budget 0.2: BLOCKED (all arms NOT_RUN, metrics null)
- budget 0.03 (COMPLETE): z-no-paid [COMPLETE] n_cases=20 n_commits=16 commit_rate=0.8 avg_final_total_brl=2213.22 diff_vs_z_brl=0.0 score=0.0 captured_saving_pct=0.0 captured_saving_baseline_brl=2213.22 captured_saving_optimum_brl=1876.5025 avg_tool_calls=8.15 avg_paid_calls=0 spend_per_paid_turn_usdc=None total_spend_usdc=0.0 captured_saving_oracle_basis='cap-independent-upper-bound' | ab-agg-ship [COMPLETE] n_cases=20 n_commits=20 commit_rate=1.0 avg_final_total_brl=2048.8285 diff_vs_z_brl=-44.241999999999734 score=29.894048673044015 captured_saving_pct=14.770303116740475 captured_saving_baseline_brl=2097.503 captured_saving_optimum_brl=1767.96 avg_tool_calls=7.2 avg_paid_calls=1.55 spend_per_paid_turn_usdc=0.02875000000000001 total_spend_usdc=0.4600000000000002 captured_saving_oracle_basis='cap-independent-upper-bound' | full [COMPLETE] n_cases=20 n_commits=20 commit_rate=1.0 avg_final_total_brl=2064.2605 diff_vs_z_brl=-28.809999999999945 score=13.25893537121213 captured_saving_pct=10.08745444448836 captured_saving_baseline_brl=2097.503 captured_saving_optimum_brl=1767.96 avg_tool_calls=9.8 avg_paid_calls=1.7 spend_per_paid_turn_usdc=0.028947368421052645 total_spend_usdc=0.5500000000000003 captured_saving_oracle_basis='cap-independent-upper-bound'
- budget 0.05 (PARTIAL): z-no-paid [COMPLETE] n_cases=20 n_commits=14 commit_rate=0.7 avg_final_total_brl=2029.5014285714285 diff_vs_z_brl=0.0 score=0.0 captured_saving_pct=0.0 captured_saving_baseline_brl=2029.5014285714285 captured_saving_optimum_brl=1713.6285714285714 avg_tool_calls=8.05 avg_paid_calls=0 spend_per_paid_turn_usdc=None total_spend_usdc=0.0 captured_saving_oracle_basis='cap-independent-upper-bound' | ab-agg-ship [COMPLETE] n_cases=20 n_commits=20 commit_rate=1.0 avg_final_total_brl=2025.7925 diff_vs_z_brl=-67.27799999999979 score=29.039354529436466 captured_saving_pct=21.760589665081678 captured_saving_baseline_brl=2097.503 captured_saving_optimum_brl=1767.96 avg_tool_calls=7.25 avg_paid_calls=2.3 spend_per_paid_turn_usdc=0.047500000000000014 total_spend_usdc=0.7600000000000002 captured_saving_oracle_basis='cap-independent-upper-bound' | full [PARTIAL] n_cases=3 n_commits=3 commit_rate=1.0 avg_final_total_brl=2521.1099999999997 diff_vs_z_brl=-101.60666666666702 score=33.1657744701223 captured_saving_pct=22.290679523132052 captured_saving_baseline_brl=2628.6833333333334 captured_saving_optimum_brl=2146.09 avg_tool_calls=8.666666666666666 avg_paid_calls=1.3333333333333333 spend_per_paid_turn_usdc=0.04 total_spend_usdc=0.08 captured_saving_oracle_basis='cap-independent-upper-bound'
- budget 0.1 (BLOCKED): all arms NOT_RUN (metrics null, cases 0) — never attempted after credential expiry abort
- budget 0.2 (BLOCKED): all arms NOT_RUN (metrics null, cases 0) — never attempted after credential expiry abort
- no_commit_failures: budget 0.03: z-no-paid [pico-prod_3014fu5b8-20000-std, pico-prod_1021el6j4-20000-std, pico-prod_1008el3x9-01310-std, pico-prod_3007fu8x4-01310-first] (4) | ab-agg-ship [] (0) | full [] (0) | budget 0.05: z-no-paid [pico-prod_3014fu5b8-20000-std, pico-prod_1008el3x9-01310-first, pico-prod_1021el6j4-20000-std, pico-prod_1008el3x9-01310-std, pico-prod_3010fu4r2-01310-first, pico-prod_3007fu8x4-01310-first] (6) | ab-agg-ship [] (0) | full [] (0)
- notes: Coordinator pico-m budgets run PARTIAL: completed_case_runs=100/240; top error verbatim from json: 'EventLoopException: Credentials were refreshed, but the refreshed credentials are still expired.'. Budget 0.03 COMPLETE (all arms); budget 0.05 PARTIAL — FULL cell aborted after 3/20 cases (metrics over the 3-case completed subset only: avg/score are DO-NOT-COMPARE vs full-tier cells). Budgets 0.10/0.20 BLOCKED NOT_RUN (never attempted). Sim-spend above is x402-sim ledger USDC, separate from AWS: AWS tokens unmetered in runner (~100 Haiku turns ran; console readback pending — never summed with x402). Resume: human SSO re-login, then coordinator rerun `pico-m --go --budgets 0.03,0.05,0.10,0.20`. pico-s entries above unchanged.
