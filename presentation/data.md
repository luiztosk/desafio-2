# Numbers on slides — sources & reproducibility

Every figure in `slides/index.html`, traceable. Accessed/verified 2026-12-15
(KPI bar labels reframed 2026-12-15: with vs without paid tools; figures unchanged).

## KPI (Resultado station)

Computed deterministically from the shared oracle over the 7 benchmark
cases (`packages/shared-python` CASES × EXPECTED_COMMITS), by the
coordinator on 2026-12-13:

| Case | Agente (R$) | Sem ferramentas (R$) | Δ |
|---|---:|---:|---:|
| china-vs-libre-standard-01310 | 205.15 | 205.15 | 0 |
| china-vs-libre-pickup-01310 | 200.00 | 200.00 | 0 |
| libre-first-purchase-coupon | 188.25 | 208.25 | −20.00 (PRIMEIRA30) |
| mara-stores-free-over-150 | 200.00 | 200.00 | 0 |
| cap-0.05-completes | 208.25 | 208.25 | 0 |
| cap-0.03-blocks-shipping | 208.25 | 208.25 | 0 |
| pickup-skips-shipping-quote | 200.00 | 200.00 | 0 |
| **Média** | **201.41** | **204.27** | **−2.86 (−1.4%)** |

- Baseline labeled on-slide as "sem ferramentas pagas (só etiqueta, mesma cesta)" — the enunciate's
  R$ 220 → R$ 202 example is illustrative, **not** our result; we do not use it.
- Secondary decision effect (freight): standard R$ 205.15 vs pickup
  R$ 200.00 on the china-vs-libre pair (Δ −5.15) + avoided 0.02 USDC quote.
- Reproduce: `uv run python` with `CASES`, `EXPECTED_COMMITS`,
  `compute_final_price` from `shared_python` (InvocationState from case
  metadata: postal_code/shipping_method/customer_profile) — same recipe the
  coordinator used; cupom-off via `model_copy(update={"coupon_code": None})`.
- Data: **simulated catalog** (104 products / 10 coupons), labeled on-slide.

## On-chain proof

- Settle tx (seller-mediated, CDP facilitator):
  `0xe6ff196c79e34aa3bdbc3488c3d8d902af936f130193fbcb2f01880ec89ca88e`
  buyer `0x5D2f…86b24` → seller `0x965c…5e43`, 10,000 raw = **0.01 USDC**,
  Base Sepolia, 2026-12-12T21:25:55Z (Blockscout-verified).
- Failed x402.org attempts cost 0.00 (never broadcast — facilitator hot
  wallet drained; see Plan 42/41 caveats).

## Build tokens (Como/ROI stations)

- Input tokens: **2.5B**, **95% cached**; output tokens: **20M**.
- Models via OpenRouter API: Muse Ember 1.1, DeepSeek V4.1 Flash,
  GLM-5.3 Flash.
- SOURCE: presenter-reported 2026-12-15 — NOT derivable from the repo tree
  (no token ledger in repo); treat as presenter telemetry. Run-cost figures
  cross-ref Plan 53 below (unchanged).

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
