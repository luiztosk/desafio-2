# Numbers on slides — sources & reproducibility

Every figure in `slides/index.html`, traceable. Accessed/verified 2026-12-15
(KPI bar labels reframed 2026-12-15: with vs without paid tools; figures unchanged).

## KPI (Resultado station)

Computed deterministically from the shared oracle over the 7 benchmark
cases (`packages/shared-python` CASES × EXPECTED_COMMITS), recomputed
2026-12-15 on the current oracle (post catalog-v2 shipping-stakes change;
supersedes the 2026-12-13 figures):

| Case | Agente (R$) | Sem ferramentas (R$) | Δ |
|---|---:|---:|---:|
| china-vs-libre-standard-01310 | 180.29 | 180.29 | 0 |
| china-vs-libre-pickup-01310 | 175.14 | 175.14 | 0 |
| libre-first-purchase-coupon | 172.06 | 190.26 | −18.20 (PRIMEIRA30) |
| mara-stores-free-over-150 | 216.53 | 216.53 | 0 |
| cap-0.05-completes | 190.26 | 190.26 | 0 |
| cap-0.03-blocks-shipping | 190.26 | 190.26 | 0 |
| pickup-skips-shipping-quote | 175.14 | 175.14 | 0 |
| **Média** | **185.67** | **188.27** | **−2.60 (−1.4%)** |

- Baseline labeled on-slide as "sem ferramentas pagas (só etiqueta, mesma cesta)" — the enunciate's
  R$ 220 → R$ 202 example is illustrative, **not** our result; we do not use it.
- Secondary decision effect (freight): standard R$ 180.29 vs pickup
  R$ 175.14 on the china-vs-libre pair (Δ −5.15) + avoided 0.02 USDC quote.
- Reproduce: `uv run python` with `CASES`, `EXPECTED_COMMITS`,
  `compute_final_price` from `shared_python` (InvocationState from case
  metadata: postal_code/shipping_method/customer_profile) — same recipe the
  coordinator used; cupom-off via `model_copy(update={"coupon_code": None})`.
  Recount 2026-12-15: per-case agent / no-coupon pairs above; means
  185.67 / 188.27 (n=7), Δ −2.60 (−1.4%); PRIMEIRA30 case 172.06 vs 190.26
  (−18.20, −9.6%).
- Data: **simulated catalog** (240 seeded products / 13 coupons in
  `sim_data` after catalog v2; the oracle pricing snapshot itself holds
  104 products / 10 coupons), labeled on-slide.
- Slide-2 KPI card value: Nano-M oracle Z-column mean R$2,097.50 over 20
  cases (deterministic oracle via `benchmarks/pico_cases.py`
  PICO_ORACLE_TABLE_M / `build_oracle_table`; agent run pending — not an
  agent result). Distinct from the 7-case trilha means above (188.27/185.67)
  used on slide 4.

## Bench (pico-m budgets, reserve slides)

Source: `README.md` §"pico-m results" and raw rows in
`benchmarks/results_pico_m_budgets.json` (config `3a7f8d921d04`, model
`us.anthropic.claude-haiku-4-5-20251001-v1:0`, n=20 cases per cell).
KPI recipe: Z-oracle-filled definitions in
`docs/references/pico-kpi-reference-definitions.md`. Values supplied by the
presenter on 2026-12-16 and recounted against the README table. Simulated
catalog data; not a leaderboard.

| Budget | Arm | Commits | Avg final (filled) | Diff vs Z-oracle | Score | Captured saving | Pass rate |
|---:|---|---:|---:|---:|---:|---:|---:|
| — | **Z-oracle baseline** | — | **R$ 2.097,50** | R$ 0,00 | 0,00 | 0,00% | — |
| 0.05 | z-no-paid | 16/20 | R$ 2.097,50 | R$ 0,00 | 0,00 | 0,00% | 0% |
| 0.05 | ab-agg-ship | 20/20 | R$ 2.025,79 | −R$ 71,71 | 31,14 | 21,76% | 15% |
| 0.05 | full | 18/20 | R$ 1.931,32 | −R$ 166,18 | 58,37 | 50,43% | 25% |
| 0.10 | full | 20/20 | R$ 1.812,79 | −R$ 284,71 | 90,44 | 86,40% | 75% |
| 0.20 | full | 20/20 | R$ 1.802,20 | −R$ 295,30 | 94,12 | 89,61% | 90% |
| — | **oracle_best** | **20/20** | **R$ 1.767,96** | **−R$ 329,54** | **100,00** | **100,00%** | **100%** |

Slide mapping: `#/5` = 0,05 USDC arms (Z, AB, FULL); `#/6` = FULL across
0,05/0,10/0,20 caps. Both include the Z-oracle baseline and oracle_best
reference rows.

## On-chain proof

- Settle tx (seller-mediated, CDP facilitator):
  `0xe6ff196c79e34aa3bdbc3488c3d8d902af936f130193fbcb2f01880ec89ca88e`
  buyer `0x5D2f…86b24` → seller `0x965c…5e43`, 10,000 raw = **0.01 USDC**,
  Base Sepolia, 2026-12-12T21:25:55Z (Blockscout-verified).
- Failed x402.org attempts cost 0.00 (never broadcast — facilitator hot
  wallet drained; see Plan 42/41 caveats).

## Build tokens (ROI stations)

- Input tokens: **2.5B**, **95% cached**; output tokens: **20M**.
- Models via OpenRouter API: Muse Ember 1.1, DeepSeek V4.1 Flash,
  GLM-5.3 Flash.
- SOURCE: presenter-reported 2026-12-15 — NOT derivable from the repo tree
  (no token ledger in repo); treat as presenter telemetry. Run-cost figures
  cross-ref Plan 53 below (unchanged).

## Model pricing table (ROI slide)

What-if table on the ROI-1 slide ("e se pagássemos a API?"), presenter-supplied
OpenRouter pricing snapshot 2026-12-15; basis: 2B cached · 90M uncached ·
3M output tokens.

| Model | Cache/1M | Input/1M | Output/1M | Est. cost |
|---|---:|---:|---:|---:|
| DeepSeek V4.1 Flash | $0.001 | $0.02 | $0.20 | $4.40 |
| Muse Ember 1.1 | $0.002 | $0.07 | $0.35 | $11.35 |
| GLM 5.3 Flash | $0.0075 | $0.0375 | $0.125 | $18.75 (standard: $37.50–47.38) |
| Claude Haiku 5.5 | $0.01 | $0.10 | $0.50 | $30.50 (+ cache write) |

- SOURCE: presenter-supplied OpenRouter snapshot 2026-12-15 — NOT in the repo;
  verify before any external use.
- NOTE discrepancy: build telemetry (2.5B input / 95% cached / 20M output) vs
  table basis (2B cached / 90M uncached / 3M output) — both presenter-supplied,
  NOT reconciled by us; the table is a what-if on its stated basis, the
  telemetry totals are the actuals.

## Economics (ROI station)

From `docs/plans/53-unit-economics.md` (merged PR #43), sources therein:

- CDP facilitator: first 1,000 onchain settles/month free, then flat
  **US$ 0.001/tx** (gas included; Base Sepolia settlements $0).
- Gas snapshot: 85,700 gas × 0.005 Gwei × ETH US$ 1,468.45 ≈ US$ 0.00063/settle.
- Margins/call (Lambda hosting): aggregator $0.0090 (90%), delivery $0.0190
  (95%), store $0.0290 (97%); journey $0.060 → $0.057.
- Fixed-cost breakeven: **~39 jornadas/mês** (Lambda, ~$2.20/mo fixed) vs
  **~965** (Fargate+ALB baseline ~$55/mo).
- Benchmark cost (Plan 51, PR #42): full suite (35 case-runs, Haiku 4.5
  Bedrock $1.00/$5.00 per 1M in/out) ≈ **US$ 0.23**; smoke subset ≈ US$ 0.01.
  Prompt-cache minimum for Haiku 4.5 verified at **4,096 tokens**; our
  stable prefix (894–1,161 tok) is below it — padding not worth it
  (~$0.01/suite saving; breakeven 8 invocations/5-min window).
