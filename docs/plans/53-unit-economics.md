# Plan 53 — Unit economics and cost report

**Status:** research-only cost consolidation for presentation. No runs, no
model calls, no AWS or on-chain spend were performed to produce this plan.
It extends `docs/plans/51-benchmark-cost-estimate.md` (Plan 51, token-cost
model) with facilitator/gas economics (Plans 40/42), hosting variants
(Plan 45 Fargate baseline; Lambda/API-Gateway variant in flight,
`slice/lambda-hosting`), and current-deployment actuals from the infra
stacks in `infra/src/`.

**Access date for every external price: 2026-12-13.** Each price cites its
source URL in §8. Where a vendor page is client-rendered and a figure could
not be extracted verbatim, the plan says so instead of guessing.

**Testnet vs mainnet is stated on every number.** Today everything settles
on Base Sepolia testnet: test ETH and test USDC have $0 real value, so the
facilitator fee and gas are $0 in real terms at any volume. All
"production" figures below are a clearly-labelled *mainnet hypothetical*:
same code, same prices, Base mainnet economics.

---

## 1. Executive answer (one page)

### Bottom line per paid buyer call

Revenue is buyer-paid USDC per settled call, from the seller routes in
`apps/seller-api/src/seller_api/main.py` (mirrored in
`TOOL_PRICES_USDC`, `apps/buyer-api/src/buyer_api/hooks.py`):
aggregator coupon lookup **0.01 USDC**, per-store applicable coupons
**0.03 USDC**, delivery quote **0.02 USDC**. USDC ≈ USD 1:1 is assumed
throughout (LOW/MID/HIGH for the peg: ±0.1% — immaterial at these prices).

On mainnet, above the CDP free tier, the seller pays a flat
**$0.001 per settled transaction** to the CDP facilitator, and that fee
*includes* the gas the facilitator spends submitting settlement (CDP FAQ,
§2). Hosting marginal cost on the Lambda variant is ≈ **$0.00001/call**.
Model tokens cost the seller **$0/call** unless we also host the buyer's
chat LLM (§4).

| Route (per settled call) | Revenue | Seller cost, Lambda hosting* | Gross margin | Margin % |
| --- | --- | --- | --- | --- |
| Aggregator coupons | $0.010 | $0.00101 | **$0.00899** | 90% |
| Per-store coupons | $0.030 | $0.00101 | **$0.02899** | 97% |
| Delivery quote | $0.020 | $0.00101 | **$0.01899** | 95% |
| **One order journey (all three)** | **$0.060** | **$0.00303** | **$0.05697** | **95%** |

\* Post-free-tier CDP fee $0.001 + ≈$0.00001 Lambda/API-GW/DynamoDB/logs
marginal (§4). Inside the first 1,000 settled tx/month the CDP fee is $0
and margins are ≈100%. If we host the buyer's chat, subtract the model
line from §4 (≈$0.021/journey MID) — journey margin falls to ≈60%.

### Bottom line per month

| Scale (order journeys/mo) | Revenue | Profit, Lambda + hosted chat model | Profit, Lambda, buyer brings own agent | Profit, Fargate baseline + hosted model |
| --- | --- | --- | --- | --- |
| Demo today (testnet, real $) | $0 | **−$2.20** (fixed footprint, §5) | −$2.20 | −$2.20 (Fargate not deployed) |
| 100 | $6 | +$1.67 | +$3.80 | −$51.13 |
| 1,000 | $60 | +$34.47 | +$55.77 | −$18.33 |
| 10,000 | $600 | +$355.50 | +$568.50 | +$302.70 |
| 100,000 | $6,000 | +$3,565.80 | +$5,695.80 | +$3,513.00 |
| 1,000,000 | $60,000 | +$35,668.80 | +$56,968.80 | +$35,616.00 |

Assumptions under this table: one journey = 1 call per route; model =
Plan 51 MID ($0.0071/invocation) × 3 turns/journey; Lambda fixed $2.20/mo,
Fargate fixed $55/mo MID (§4–§5); variable hosting ≈$0.00003/journey.
Speaker notes and sensitivities follow in §4 and §6.

### Is the model profitable at current prices? Where do margins flip?

**Yes — structurally profitable on mainnet at current prices, on either
hosting variant, once volume covers fixed hosting.** The binding
constraints, in order:

1. **Fixed hosting, not per-call cost, decides profitability at low
   volume.** Lambda variant fixed ≈$2.20/mo breaks even at
   **245 aggregator-only calls/mo, 76 store-only, 116 delivery-only, or
   39 journeys/mo**. The Fargate+ALB baseline fixed ≈$55/mo needs
   **6,111 / 1,897 / 2,895 calls/mo (965 journeys/mo)**. At demo scale
   (<1k journeys/mo) Fargate loses money; Lambda does not.
2. **Free tiers end in steps, not cliffs.** CDP facilitator: first
   1,000 settled tx/mo free, then flat $0.001/tx — contribution per
   aggregator call steps $0.010 → $0.009 at tx #1,001 and never flips
   sign. AWS free tiers (Lambda 1M requests, API GW 1M calls ×12 mo for
   new accounts, DynamoDB 25 GB, Cognito 10k MAU — §5) similarly absorb
   demo-scale usage; the permanent fixed floor is KMS $1 + secrets
   $0.80 ≈ **$1.80/mo** regardless.
3. **Gas spikes flip the cheapest route first — but only if gas is
   passed through.** At the 2026-12-13 snapshot (Base 0.005 Gwei,
   ETH $1,468) one settlement's gas is $0.00063. Self-facilitated, the
   aggregator route goes underwater at ≈0.072 Gwei (14× snapshot),
   delivery at 0.151 Gwei, store at 0.230 Gwei (§2). Under CDP's flat
   fee the *facilitator* absorbs gas; CDP's own breakeven is ≈0.008 Gwei,
   so sustained higher gas shows up as a CDP price rise, not our gas
   bill — the risk to manage is repricing (§6), magnitude bounded by the
   same thresholds.
4. **Hosted chat model cost is the largest variable line** (≈$0.021 of a
   $0.060 journey, MID) and the only line that can make a *single*
   aggregator call unprofitable (browse-and-abandon journeys: model −
   $0.0098 HIGH vs revenue $0.01 − $0.001 fee). Completed journeys stay
   profitable at every Plan 51 bound (§4).

**Caching verdict (detail §3):** our stable prompt prefix (894–1,161
tokens) is below Haiku 4.5's verified 4,096-token Bedrock cache minimum,
so it cannot be cached today, padding included it would save only
≈$0.01 per benchmark suite — **do not engineer padding for the
benchmark**; prompt caching only pays at sustained production chat
volume (≥8 invocations per 5-minute window) or by caching
conversation-history prefixes that are already above the minimum.

**CDP/gas one-liner for the audience:** the buyer never pays gas — they
sign USDC only; the CDP facilitator submits settlement on-chain paying
Base gas in ETH from its own wallet and recovers it (plus margin) inside
its flat $0.001/tx fee, free for the first 1,000 tx/month and $0 on
testnet.

*Speaker notes (§1):* Lead with "the per-call business is 90–97% gross
margin; the only real question is fixed hosting." The Fargate column is
the cautionary tale — same code, $55/mo fixed, loses money below ~1k
journeys/mo. Everything in this plan is mainnet-hypothetical except the
first row: today the demo costs about $2.20/month of real AWS and $0 of
chain spend.

---

## 2. Terminology fix: facilitator fee vs gas — who pays what

"CDP transaction cost" conflates two different payments. They must be
presented separately:

| Payer | Pays | To whom / for what | When |
| --- | --- | --- | --- |
| **Buyer** | USDC amount (0.01 / 0.03 / 0.02) | To seller's `payTo` address, via signed EIP-3009 `transferWithAuthorization` | Every paid call. Buyer pays **no gas, ever** — no ETH needed (Plan 42 §1.2) |
| **Facilitator (CDP)** | ETH network gas for the settlement tx (≈85,700 gas, §2.1) | To Base network, from the facilitator's own wallet, when it submits `transferWithAuthorization` on-chain | Every settlement |
| **Seller (us)** | Facilitator service fee: **$0.001/onchain tx**, first **1,000 tx/month free**; **$0 on testnet deployments** | To CDP. Per CDP's FAQ this flat fee *covers the gas the facilitator pays*: "The facilitator submits settlement transaction and pays gas, which is what per-transaction price covers." | Above free tier, mainnet only |

So "the CDP cost" = **(a)** the $0.001/tx service fee beyond the free
tier (there is no percentage-of-amount fee in the published terms — it
is flat per onchain transaction, so it is 10% of an aggregator call but
only 3.3% of a store call), and **(b)** gas, which today is *inside*
(a): the seller never sees a separate gas line. Gas still matters
economically for two reasons: it is CDP's cost risk (hence repricing
risk, §6), and it is our cost if we ever self-facilitate or switch
facilitator. Both views are priced below; §4 never double-counts them.

### 2.1 Gas per settlement, priced

Measured anchor: **≈85,700 gas per settle** (Blockscout evidence cited
in the tasking; consistent with Plan 42's observed Sepolia settle fee
`0x7653934d1b` wei ≈ 5.1×10¹¹ wei ÷ 85,700 ≈ 0.006 Gwei implied gas
price — same order as mainnet snapshot below).

Snapshot accessed 2026-12-13 02:42 UTC (Basescan Base gas tracker):
Base standard gas **0.005 Gwei**, ETH **$1,468.45** (Coinbase ETH page
read $1,457.56 the same day; cross-check agrees within 1%).

Cost per settle = 85,700 gas × gas price × ETH price:

| UTC scenario (Base gas price, ETH $1,468) | Gas per settle | vs snapshot |
| --- | --- | --- |
| Snapshot standard, 0.005 Gwei | **$0.00063** | 1× |
| 2× gas, 0.01 Gwei | $0.00126 | 2× |
| 10× spike, 0.05 Gwei | $0.00629 | 10× |
| 20× spike, 0.10 Gwei | $0.01259 | 20× |
| 100× spike, 0.50 Gwei | $0.06292 | 100× |
| 1 Gwei | $0.12585 | 200× |

ETH-price sensitivity is linear: at 0.005 Gwei, ETH $3,000 → $0.00129,
ETH $5,000 → $0.00214 per settle. LOW/MID/HIGH for planning: use
**$0.0006 / $0.0013 / $0.0063** (snapshot / 2× gas / 10× gas). Note
CDP's $0.001 fee covers gas only up to ≈0.008 Gwei at snapshot ETH —
already at 0.01 Gwei a self-facilitator loses money per settlement at
the published CDP price, which is exactly why the fee cannot stay flat
through a sustained gas spike (§6).

**Testnet:** Base Sepolia ETH has $0 real value and CDP does not charge
the facilitator fee on testnet deployments — facilitator + gas cost on
the demo is **$0.00 at any volume**, not merely within the free tier.

*Speaker notes (§2):* The one slide sentence: "Buyers sign USDC and pay
no gas; CDP pays the gas and charges us a flat tenth of a cent per
settlement, free for the first thousand a month." If asked "what is the
gas cost then?" — answer with the snapshot line: about six-hundredths
of a cent per settlement at today's Base fees, inside CDP's fee, not on
top of it.

---

## 3. Prompt caching: what "prefix below the cacheable minimum" means

### 3.1 The rule, verified

On Amazon Bedrock a prompt prefix is cacheable only if it meets a
per-model **minimum token count** (AWS prompt-caching documentation,
"Model cache requirements" table, accessed 2026-12-13). **Claude Haiku
4.5's minimum is 4,096 tokens** — Plan 51 §4 used 4,096; that figure is
**confirmed correct**, not corrected. Below the minimum no cache is
created; the request still succeeds and is billed at the normal input
price — the `cachePoint` marker is simply ineffective, with no error.

How caching works (same AWS page): the caller wraps blocks in
`type: "cachePoint"` (Bedrock Converse) or `cache_control` (InvokeModel);
Bedrock keys the cache by the exact prefix bytes + model + region.
Reads must match a previously written prefix exactly, match only by
exact token / cache-hit-rate / price identity, and each hit refreshes
the TTL — **5 minutes or 1 hour** (`cacheTTL`). Prices for Haiku 4.5
(Anthropic list, accessed 2026-12-13): fresh input **$1.00/MTok**, cache
write **$1.25/MTok** (5-min) or **$2.00/MTok** (1-hour), cache read
**$0.10/MTok**, output $5.00/MTok. Minimum cacheable increment is one
token in the docs' phrasing, but the 4,096 floor governs Haiku 4.5.

### 3.2 Why our prefix is ineligible today

Plan 51 §4.3 measured the stable prefix resent on every invocation —
tool-use preamble (≈568 tok) + system prompt (≈326–426 tok) + tool
schemas (≈100–167 tok) = **894–1,161 tokens** (MID ≈1,028). That is
**3.5–4.6× below** the 4,096 minimum. Every benchmark/chat invocation
today therefore pays the full $1.00/MTok for the prefix; there is no
cache discount being missed through misconfiguration — the prefix is
simply too short to cache on this model. (For contrast, newer Haiku 5.5
carries a 512-token minimum on the same AWS table; switching models is
a revalidation decision, out of scope here — Plan 51 freezes Haiku 4.5.)

### 3.3 Break-even if we padded the prefix to 4,096 tokens

Padding = inserting ≈3,000 tokens of byte-stable filler (e.g. a catalog
snapshot) so the marked prefix reaches 4,096. Padding tokens are not
free: they are written once per TTL window and *read* (paid) on every
hit. Incremental model only — Plan 51's token model is unchanged
elsewhere. MID prefix 1,028 tok, P = 4,096 padded:

| Quantity (per invocation unless stated) | Tokens × rate | $ |
| --- | --- | --- |
| Today: fresh prefix, unpadded | 1,028 × $1.00/M | $0.001028 |
| Padded, fresh (no cache hit) | 4,096 × $1.00/M | $0.004096 |
| Padded, cache write (5-min TTL), once/window | 4,096 × $1.25/M | $0.005120 |
| Padded, cache write (1-hour TTL), once/window | 4,096 × $2.00/M | $0.008192 |
| Padded, cache read (hit) | 4,096 × $0.10/M | $0.000410 |

A padded read ($0.00041) is still cheaper than today's unpadded fresh
prefix ($0.00103) — the 90% read discount outweighs 4× padding — but
each TTL window must first repay its write premium. Break-even hits per
window vs today: **5-min TTL ≈ 8 invocations**, **1-hour TTL ≈ 13
invocations** ((write − read) ÷ (today − read)). Below that, padding
*loses* money; above it, each extra invocation saves $0.00062. TTL
refreshes on every hit, so a sequential run whose invocations land
seconds apart stays in one window; a run spaced wider than the TTL
rewrites every window.

Applied to the benchmark suite (~24 invocations):

| Case | Prefix-line cost | vs today |
| --- | --- | --- |
| Today, one suite (24 × fresh 1,028) | $0.0247 | — |
| Padded + cached, one suite in one 5-min window | $0.00512 + 23 × $0.00041 = $0.0146 | **saves $0.0101/suite** |
| Hypothetical 10× suite (90 cases, ~240 invocations; prefix does not grow with case count, only repetitions count) | $0.00512 + 239 × $0.00041 = $0.1030 vs $0.2467 today | **saves $0.1437/run** |

**Verdicts.**

- **(a) Current suite, repeated N times: padding does not pay.** Saving
  ≈$0.01/suite (≈$10 per 1,000 repetitions, 0.3% of Plan 51's $3.10 MID
  suite) cannot repay any engineering time for padding design,
  byte-stability tests, and cache-usage assertions. Repeating the suite
  back-to-back does not change this — the saving is per-suite, forever
  small, because the suite's cost sits in conversation-history re-reads,
  not in the stable prefix.
- **(b) Hypothetical 10× suite: padding still does not pay as a
  benchmark measure** ($0.14/run; at one run/day ≈$52/year). A bigger
  case set does not grow the prefix — only repetitions do — and even
  240 invocations in one window save less than half a percent of the
  run.
- **Where caching *does* pay:** (i) conversation-history prefixes that
  are *already* above 4,096 tokens by turns 3–4 — no padding cost, and
  up to ≈$2.54/suite of Plan 51's MID model (the A3+A4 history-read
  lines, $2.82 at $1.00/MTok) is addressable at the $0.10 read price,
  before write/TTL-miss costs; claiming any of it requires instrumented
  `cacheReadInputTokens` counters, not this estimate. (ii) Production
  chat at volume: padding saves $0.00062/turn once ≥8 turns land per
  5-minute window sustained (≈69k turns/mo continuous; 1-hour TTL:
  ≥13/hour) — below that cadence padding loses $0.004/turn. At
  1M turns/mo the saving is ≈$618/mo against a $1,028/mo prefix line.

*Speaker notes (§3):* Plain-language answer to "what do you mean below
the minimum": Bedrock refuses to cache prefixes under 4,096 tokens on
this model; ours is about a thousand, so every call re-reads it at full
price. Padding to the threshold is arithmetically sound but saves one
cent per benchmark run — the honest recommendation is no padding work;
cache the long conversation histories instead, once instrumented.

---

## 4. Full cost stack per paid buyer call (mainnet hypothetical)

Two hosting variants are priced. **Baseline (codified, Plan 45):** two
ECS/Fargate services (0.25 vCPU / 0.5 GB tasks, `infra/src/stacks/
fargate-api.ts`) behind two ALBs (`seller-api.ts`, `buyer-api.ts`).
**Lambda variant (in flight, `slice/lambda-hosting`):** Lambda +
API Gateway HTTP API replacing tasks/ALBs; not present in this
worktree, priced here from list rates per the tasking.

### 4.1 Seller-side stack per settled call (model tokens excluded — §4.3)

A settled call traverses the gateway twice (402 challenge, then paid
retry), so Lambda-variant marginals count 2 requests/invocations.

| Cost line | Lambda variant | Fargate baseline |
| --- | --- | --- |
| CDP facilitator fee (as billed, gas included; $0 in first 1,000 tx/mo) | $0.001000 | $0.001000 |
| Shadow gas if self-facilitated @ snapshot (not additive to row above) | $0.00063 | $0.00063 |
| API Gateway HTTP API: 2 × $1.00/M requests | $0.000002 | — (ALB, below) |
| Lambda: 2 × $0.20/M requests + 2 × 0.1 GB-s × $1.667e-5 (0.5 GB, 200 ms) | $0.000004 | — |
| DynamoDB on-demand: ~1 catalog read (eventual) + writes, $0.125–$1.25/M units | < $0.000001 | < $0.000001 |
| CloudWatch Logs ingestion: ~4 KB/invocation × $0.50/GB | ≈ $0.000004 | ≈ $0.000004 |
| **Marginal total (as-billed)** | **≈ $0.00001** | **≈ $0.000005 + fixed amortisation** |
| Fixed hosting /mo | **$2.20** (KMS $1.00 + 2 secrets $0.80 + logs/storage ≈$0.40) | **≈$55** (2 tasks $18.02 + 2 ALBs $32.85 hourly + ≈$4 LCU/logs; LOW $51 / HIGH $75) |

Fargate task math (AWS ECS pricing, accessed 2026-12-13): Linux/x86
$0.04048/vCPU-hr + $0.004445/GB-hr → 0.25 vCPU/0.5 GB task =
$0.01234/hr ≈ **$9.01/mo**; ALB $0.0225/hr = **$16.43/mo** before LCU
charges ($0.008/LCU-hr). Per-call Fargate fixed cost: $0.0055/call at
10k calls/mo, $0.00055 at 100k, $0.000055 at 1M — the fixed line is the
whole story below ~1M calls/mo.

### 4.2 Margin per route and break-even volumes

Seller-only (no hosted model), Lambda variant, post-free-tier:

| Route | Revenue | Contribution/call | Covers $2.20 fixed at | Covers $55 fixed (Fargate) at |
| --- | --- | --- | --- | --- |
| Aggregator $0.01 | $0.010 | $0.00899 | 245 calls/mo | 6,111 calls/mo |
| Store $0.03 | $0.030 | $0.02899 | 76 calls/mo | 1,897 calls/mo |
| Delivery $0.02 | $0.020 | $0.01899 | 116 calls/mo | 2,895 calls/mo |
| Journey (all three) | $0.060 | $0.05697 | 39 journeys/mo | 965 journeys/mo |

Worst-case gas pass-through (self-facilitated instead of CDP fee):
contribution at snapshot gas $0.00063 ≈ as-billed; at 10× gas ($0.0063)
aggregator contribution falls to $0.0037 (37%), delivery $0.0137, store
$0.0237; at 20× gas ($0.0126) aggregator is **−$0.0026 (loss)** while
delivery/store stay positive. Flip thresholds: aggregator 0.072 Gwei,
delivery 0.151 Gwei, store 0.230 Gwei (ETH $1,468).

### 4.3 Model tokens: only where the buyer's LLM runs

Plan 51 §5 per-invocation steady-state cost (Haiku 4.5, cache off):
**LOW $0.0059 / MID $0.0071 / HIGH $0.0098**. Three regimes, kept
separate:

- **Benchmark-only:** $0 per paid call in the demo (Sepolia settles;
  the measured benchmark path swaps in a $0 local model endpoint, Plan
  51 §5.4.2). A mainnet mirror would charge the *test harness wallet*,
  not users.
- **Hosted chat (our buyer-api runs the LLM):** ≈1 invocation per turn;
  a completed order journey ≈3 turns ≈ **$0.0177 LOW / $0.0213 MID /
  $0.0294 HIGH** against $0.060 journey revenue. Journey margin stays
  positive at all bounds (MID ≈$0.036 after CDP fees, 60%), but a
  single aggregator-only browse (1 turn, HIGH) loses ≈$0.0008 — the
  aggregator route is a loss-leader under hosted chat unless the
  journey completes or the buyer pays for turns.
- **Buyer brings own agent:** model cost is externalised to the buyer;
  seller margins are the §4.2 figures (≈95% per journey).

*Speaker notes (§4):* "The facilitator takes a tenth of a cent; Lambda
hosting takes a hundred-thousandth of a dollar; the only line that
matters after that is the LLM — and only if we host the buyer's chat."
The Fargate column exists to justify the Lambda slice: identical code,
$53/month of fixed-cost difference at demo scale.

---

## 5. Current deployed footprint: actual run-rate and avoided scenarios

Stacks verified in `infra/src/main.ts` and `infra/src/stacks/`:
`Challenge2Stack` (4 DynamoDB `PAY_PER_REQUEST` tables: task-ledger,
user-settings, product-catalog, coupons), `KmsStack` (1 asymmetric
SIGN_VERIFY key), `SecretsManagerStack` (2 secrets), `CognitoStack`
(user pool + Cognito-standard domain), `WebStack` (S3 + CloudFront),
plus codified-but-separately-gated `SellerApiStack`/`BuyerApiStack`.
Plan 45 records bootstrap/foundations deployed and API tasks at
desired count 0 / not deployed during the demo phase; this section
prices what is deployed plus the codified baseline as a scenario.

| Resource | Monthly run-rate now | Basis (accessed 2026-12-13) |
| --- | --- | --- |
| KMS key (SIGN_VERIFY) | **$1.00** | $1/key-month; asymmetric Sign $0.15/10k requests *outside* the 20k free tier — demo signing volume is ≪20k/mo, effectively $0 usage |
| Secrets Manager ×2 | **$0.80** + pennies | $0.40/secret-month + $0.05/10k API calls |
| DynamoDB tables idle (on-demand) | **$0.00** | PAY_PER_REQUEST bills only requests; storage <25 GB covered by the permanent DynamoDB free tier (25 GB, 25 WCU/RCU); demo tables are MBs |
| Cognito user pool | **$0.00** | $0.0055/MAU only above 10,000 MAU free tier; operator users are a handful (SAML path: $0.015/MAU above 50 — not our path) |
| S3 website + CloudFront | **pennies (<$0.10)** | S3 Standard storage/requests on a few MB; CloudFront usage at demo traffic is below either Pay-As-You-Go per-unit rates or the $0 Free flat-rate plan (CloudFront pricing page, accessed 2026-12-13) |
| ECR images / bootstrap bucket | **$0–$0.40** | $0.10/GB-month beyond the 500 MB/mo first-year free storage; CDK bootstrap assets are pennies |
| **Total deployed run-rate** | **≈$2.20/mo** (LOW $1.80 fixed-only / HIGH ≈$3.50 with log & image growth) | Matches Plan 45's fixed ≈$2.20/mo planning figure |

**Avoided failed-stack scenarios (priced so the audience sees the
saving):** two ALBs ≈ **$32.85/mo** hourly base alone ($0.0225/hr × 730
× 2, before LCU charges) — the failed Plan 31 attempt; one NAT gateway
**$32.85/mo** ($0.045/hr) + $0.045/GB processing — avoided by
`natGateways: 0` in both VPCs (`fargate-api.ts`), tasks in public
subnets. Had Fargate APIs been left deployed, add ≈$51–55/mo (§4.1);
Plan 45's desired-count-0 / manual-deploy posture is precisely what
keeps the demo at ≈$2.20/mo. New-account free tiers still applicable in
2026 (verified, not assumed): Lambda 1M requests + 400k GB-s/mo
(permanent-style tier on the Lambda pricing page), API Gateway HTTP API
1M calls/mo for 12 months (new customers), DynamoDB 25 GB/25 WCU/25 RCU,
Cognito 10k MAU, CloudWatch Logs 5 GB ingestion, ECR 500 MB first year —
plus the post-2025-07-15 new-account credit programme (up to $200,
free-plan accounts 6 months). None of these is load-bearing for the
$2.20 figure: KMS + secrets are billed from month one.

*Speaker notes (§5):* "The deployed demo costs two dollars twenty a
month, of which a dollar eighty is a KMS key and two secrets that bill
from day one." The avoided-cost lines are the story: the two mistakes
this project already made on paper — dual ALBs and NAT gateways —
would each have cost fifteen times the entire current footprint.

---

## 6. Risks and sensitivities

| # | Risk | Trigger / evidence | Economic effect | Mitigation posture |
| --- | --- | --- | --- | --- |
| R1 | Base gas spike (10–100×) | Snapshot 0.005 Gwei is calm; Base fees are volatile | Self-facilitated: aggregator flips at 0.072 Gwei. Via CDP: CDP absorbs to ≈0.008 Gwei, then must reprice | Keep CDP as facilitator; price floor review if Base sustained >0.05 Gwei |
| R2 | ETH price rise | Linear in gas $ | ETH $5,000 ≈ 3.4× snapshot gas $ (still $0.0021/settle @ 0.005 Gwei) | Monitor with gas; no action below 10× combined |
| R3 | CDP pricing change beyond free tier | Current published: $0.001/tx, 1,000/mo free (accessed 2026-12-13); CDP may revise | Every +$0.001/tx = −10 pts aggregator margin, −3.3 pts store | Re-verify pricing page before any mainnet launch; routes tolerate up to +$0.009/tx before aggregator flips |
| R4 | Haiku price / regional premium | Plan 51 §3.2: `us-east-1` headline assumed; regional (non-us-east-1) Bedrock endpoints can carry a premium vs the Anthropic list used here | Model line ×1.1–? if premium applies; hosted-chat journey margin MID $0.036 → ≈$0.034 at +10% | Reconcile the first real Bedrock invoice against Plan 51 §5 before quoting chat prices |
| R5 | x402.org keyless facilitator unavailable | Already burned us once: Plan 42 §1.4 — hot wallet drained, live settlements impossible on that path | Fallback path is broken-by-default; CDP path is the only live facilitator | Never present x402.org as a free-tier substitute; keep CDP credentials provisioned |
| R6 | Benchmark cost discipline | Plan 51 G1–G7: $0 model default, smoke-first, SuiteCostUSD ⚠ brakes | An undisciplined paid-model rerun costs $2.30–$3.70/suite (Plan 51) — small $, but the control exists to stop silent loops | Keep gates; treat any full-suite spend as deliberate |
| R7 | USDC peg / route prices frozen | Prices are micro-USDC constants in code (10000/30000/20000) | Peg slip ±0.1% immaterial; a price *change* is a code + buyer-cap change, not a config flip | Note in §4 assumptions; no peg hedging at this scale |

*Speaker notes (§6):* Two risks deserve airtime. Gas: at today's fees a
settlement costs six-hundredths of a cent, but a 20× spike makes the
one-cent aggregator route loss-making if gas is ever passed through —
CDP's flat fee converts that into their problem, priced at a tenth of
a cent. And the free facilitator we originally assumed (keyless
x402.org) is gone — its wallet was drained — so "free at any volume"
is no longer an available strategy; the first thousand a month free,
then $0.001, is the real curve.

---

## 7. Assumptions register (LOW / MID / HIGH)

| # | Assumption | LOW | MID | HIGH | § |
| --- | --- | --- | --- | --- | --- |
| A1 | Base gas price | 0.005 Gwei | 0.01 Gwei | 0.05 Gwei | 2 |
| A2 | ETH price | $1,457 | $1,468 | $3,000 (stress $5,000) | 2 |
| A3 | Gas per settle | 85,700 (measured anchor, all cases) | — | — | 2 |
| A4 | CDP fee beyond free tier | $0.001/tx flat, first 1,000/mo free, $0 testnet | — | repricing risk R3 | 2, 6 |
| A5 | Route prices (USDC≈USD) | 0.01 / 0.03 / 0.02 fixed in code | — | — | 1, 4 |
| A6 | Lambda duration/call (2 invocations, 0.5 GB) | 200 ms | 500 ms | 1 s | 4 |
| A7 | Fargate fixed/mo | $51 | $55 | $75 | 4, 5 |
| A8 | Current footprint/mo | $1.80 | $2.20 | $3.50 | 5 |
| A9 | Model $/invocation (Plan 51) | $0.0059 | $0.0071 | $0.0098 | 4 |
| A10 | Turns per journey (hosted chat) | 3 | 3 | 3 (abandoned journeys worse) | 4 |
| A11 | Stable prefix tokens | 894 | 1,028 | 1,161 | 3 |
| A12 | Cache minimum Haiku 4.5 | 4,096 verified (not a range) | — | — | 3 |

## 8. Sources (all accessed 2026-12-13)

External pricing pages:

1. CDP facilitator pricing & tiers — https://docs.cdp.coinbase.com/x402/seller/facilitator ($0.001/onchain tx; 1,000 free/mo; testnet not charged)
2. CDP x402 FAQ — https://docs.cdp.coinbase.com/x402/support/faq (facilitator submits settlement and pays gas; per-tx price covers it; buyer needs no ETH)
3. Basescan Base gas tracker — https://basescan.org/gastracker (0.005 Gwei standard; ETH $1,468.45; 2026-12-13 02:42 UTC)
4. Coinbase ETH price — https://www.coinbase.com/en-br/price/ethereum ($1,457.56 cross-check)
5. AWS Bedrock prompt-caching docs — https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html (Haiku 4.5 minimum 4,096 tokens; cachePoint; 5-min/1-hour TTL; write $1.25/$2.00, read $0.10 per MTok table)
6. Anthropic pricing — https://www.anthropic.com/pricing (Haiku 4.5: input $1, read $0.10, write $1.25, output $5 per MTok)
7. AWS Lambda pricing — https://aws.amazon.com/lambda/pricing/ ($0.20/M requests; $0.0000166667/GB-s x86; free tier)
8. AWS API Gateway pricing — https://aws.amazon.com/api-gateway/pricing/ (HTTP API $1.00/M requests tier-1; 1M/mo free ×12 mo new customers)
9. AWS DynamoDB pricing — https://aws.amazon.com/dynamodb/pricing/ (on-demand write/read unit rates; $0.25/GB-mo storage; 25 GB + 25 WCU/RCU free tier)
10. AWS CloudWatch pricing — https://aws.amazon.com/cloudwatch/pricing/ (Logs ingestion $0.50/GB first tier; 5 GB free)
11. AWS KMS pricing — https://aws.amazon.com/kms/pricing/ ($1/key-mo; asymmetric Sign $0.15/10k requests outside free tier)
12. AWS Secrets Manager pricing — https://aws.amazon.com/secrets-manager/pricing/ ($0.40/secret-mo; $0.05/10k API calls)
13. AWS ELB pricing — https://aws.amazon.com/elasticloadbalancing/pricing/ (ALB $0.0225/hr + $0.008/LCU-hr)
14. AWS ECS pricing — https://aws.amazon.com/ecs/pricing/ (Fargate Linux x86 $0.04048/vCPU-hr, $0.004445/GB-hr per-second examples)
15. AWS VPC pricing — https://aws.amazon.com/vpc/pricing/ (NAT gateway $0.045/hr + $0.045/GB processing)
16. AWS Cognito pricing — https://aws.amazon.com/cognito/pricing/ ($0.0055/MAU above 10,000 free; SAML $0.015 above 50)
17. AWS S3 pricing — https://aws.amazon.com/s3/pricing/ (Standard storage/requests; GET $0.0004/1k)
18. AWS ECR pricing — https://aws.amazon.com/ecr/pricing/ ($0.10/GB-mo storage; 500 MB/mo free first year)
19. AWS CloudFront pricing — https://aws.amazon.com/cloudfront/pricing/ (Pay-As-You-Go; flat-rate plans incl. $0 Free)
20. AWS Free Tier programme — https://aws.amazon.com/free/ (up to $200 new-account credits since 2025-07-15; per-service tiers as cited above)

Internal sources: Plan 51 (`docs/plans/51-benchmark-cost-estimate.md` —
token model §4, per-invocation costs §5, gates G1–G7); Plan 42
(`docs/plans/42-cdp-facilitator.md` — CDP cutover, x402.org drain §1.4,
settle fee observation); Plan 40 (`docs/plans/40-facilitator-wiring.md`);
Plan 45 (`docs/plans/45-runtime-packaging.md` — deployed posture);
code: `apps/seller-api/src/seller_api/main.py` (route prices),
`apps/buyer-api/src/buyer_api/hooks.py` (`TOOL_PRICES_USDC`),
`infra/src/main.ts` + `infra/src/stacks/*.ts` (tables, KMS, secrets,
tasks 0.25 vCPU/0.5 GB, `natGateways: 0`).

*Research-only attestation:* no commands were run against AWS, Bedrock,
or any chain for this plan; no model was called; the only network use
was reading the public pricing pages above.
