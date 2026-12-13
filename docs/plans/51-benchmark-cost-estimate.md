# 51 — Benchmark cost estimate: Claude Haiku 4.5 on Bedrock (research-only)

> **Status: RESEARCH COMPLETE 2026-12-13 — read-only cost estimate. No
> benchmark runs, no model calls, no AWS spend.** This document is the
> deliverable; it authorizes nothing by itself. Running the benchmark
> suite live remains a human decision (§6), and the human directive is
> explicit: **deploy first, run benchmarks extensively only when the
> deployment is proven** — this estimate exists so that directive can be
> executed with numbers instead of guesses.
> Authority: ADR 0005 (pinned gates are the only truth; a model summary
> never replaces gate output — this doc claims no gate), Plan 05 §C.7–C.11
> (benchmark runner), Plan 04 §4 (tool profiles), Plan 23 §2 (paid-call
> orchestration), Plans 43/48 (research house style).
> Provenance: `gauntlet_main`, research-only slice 2026-12-13;
> code anchors verified in this worktree (branch
> `docs/benchmark-cost-research`); pricing fetched from official pages
> on 2026-12-13 (§2, §8).

**Headline numbers.** One full live run of the current suite (7 cases ×
5 tool profiles = 35 case-runs) on Bedrock Claude Haiku 4.5 costs
**≈ US$0.23 on-demand (LOW–HIGH band US$0.23–0.28)**, **≈ US$0.11–0.14**
via Bedrock batch inference (−50%), and **≈ US$0.11–0.15** with 5-minute
prompt caching enabled on the stable system+tools prefix. A
cheapest-meaningful smoke subset (2 cases × 1 profile = 2 case-runs)
costs **≈ US$0.01**. The evaluator adds **zero** model cost (deterministic
oracle, §3.5). The only other money in a live run is x402 USDC spend
through the paid tools (≈ US$0.26 per full suite at ideal behavior,
§5.2) — which is real payment flow, not AWS billing, and is drawn from
the test wallet, not the AWS account.

The surprise in this estimate is that token cost is *not* the binding
constraint on extensive runs — latency and operator attention are. At
≈US$0.23 per full suite, even 100 full reruns cost ≈US$23. The human
directive to be "mindful of extensive benchmark runs" is honored here
by scope discipline (§6), not by cost panic: the guardrails in §6 are
about *not burning the deployment evening on reruns*, and about not
mistaking a US$0.23 suite for a reason to skip the deploy.

## 1. What a benchmark run actually is (code path, verified)

### 1.1 Runner orchestration — `benchmarks/run.py`

- **Suite shape:** `PROFILES × CASES`, iterated in `_collect_rows`
  (`benchmarks/run.py:240-256`): for each of the 5 profiles, for each of
  the 7 cases, one `run_case` call. Total **35 case-runs** per full
  suite. No parallelism across cases (sequential `await
  asyncio.to_thread` per case); wall-clock ≈ sum of per-case latencies.
- **Per case-run:** fresh `InMemoryLedger`, cap set from case metadata
  (`ledger.set_cap(inv.task_id, meta.task_cap_usdc)`,
  `run.py:125`), one `build_agent(...)` (`run.py:131`), then **one**
  `agent(case_input, invocation_state=...)` call (`run.py:132`). That
  single call is the whole multi-turn tool loop: Strands internally
  loops *model → tool_use → tool execution → tool_result → model …*
  until the model stops calling tools. There is no outer retry wrapper
  in `run.py` (no retry loop, no `max_retries` config — grep-verified:
  zero `retry` hits in `benchmarks/`).
- **Trajectory extraction is offline string work:**
  `tools_use_extractor.extract_agent_tools_used_from_messages(agent.messages)`
  (`run.py:138`) reads the in-memory message list. No model call.
- **Paid tools in the default path are offline stubs:**
  `_OfflinePaidExecutor.execute` returns `{}` and records no spend
  (`run.py:84-85`, Plan 29 D2). A live run must inject a real
  `PaidCallExecutor` (Plan 23 §2.3) built over the caller's
  transport/signer/guard-core — otherwise x402 spend accounting is
  silently wrong (the docstring says exactly this). **Token cost is
  unaffected either way** (the model calls the same tools; only the
  tool *bodies* differ), but `spend_usdc` in the results is only real
  with a live executor (§5.2).

### 1.2 Cases and profiles

- **7 cases** (`packages/shared-python/src/shared_python/cases.py:34-126`),
  each a single Portuguese user utterance (30–64 chars) plus
  `CaseMetadata` (store scenario, postal code, shipping method,
  customer profile, `task_cap_usdc` ∈ {0.06, 0.05, 0.03}). All seven
  use the same product (`fone-xyz`, R$200, sold by all three stores —
  verified `sim-data/catalog.py`), so the aggregator payload is the
  full 10-coupon list whenever it is called (§4.2).
- **5 profiles** (`shared_python/profiles.py:11-17`): `public_only` []
  · `plus_aggregator` [aggregator] · `plus_applicable` [applicable] ·
  `plus_shipping` [shipping] · `all` [aggregator, applicable, shipping].
  Profiles only change which paid tools are *offered* to the model;
  the free trio (`get_checkout_context`, `commit_order`,
  `clear_product_lock`) is always present (`buyer_api/agent.py:79-84`).
- **Per-case ideal tool sequence** (derived from case metadata +
  system-prompt rules; used as the MID token model in §4.3):

  | Case | Ideal sequence (all-profile) | Cap |
  |---|---|---|
  | china-vs-libre-standard-01310 | ctx → aggregator → applicable → shipping → commit | 0.06 |
  | china-vs-libre-pickup-01310 | ctx → commit | 0.06 |
  | libre-first-purchase-coupon | ctx → applicable → shipping → commit | 0.06 |
  | mara-stores-free-over-150 | ctx → applicable → shipping → commit | 0.06 |
  | cap-0.05-completes | ctx → aggregator → applicable → shipping → commit | 0.05 |
  | cap-0.03-blocks-shipping | ctx → aggregator → applicable → shipping(blocked) → commit | 0.03 |
  | pickup-skips-shipping-quote | ctx → commit | 0.06 |

  Cap arithmetic note (verified against
  `in_memory_ledger.py:41` and `hooks.py:26-30` prices 0.01/0.03/0.02):
  `cap-0.05-completes` reserves aggregator (0.01) + applicable (0.03) =
  0.04, leaving 0.01 < shipping 0.02 → **shipping is blocked even in
  the "completes" case** unless the model skips the aggregator call.
  The case name says "should complete" (*commit happens*), not "all
  three calls succeed" — commit-with-what-you-have is the designed
  behavior (`prompts.py:5`). The token model treats a blocked shipping
  call as a short blocked-result token (84 chars), which is ~cheaper
  than a real shipping result (170 chars); the difference is under
  US$0.0001 per case-run and does not move any headline number.

### 1.3 Agent construction and model wiring — `apps/buyer-api/src/buyer_api/agent.py`

- `build_agent(ledger, model="anthropic.claude-haiku-4-5", profile="all", …)`
  (`agent.py:58`) passes the model string **verbatim** to Strands
  `Agent(model=…)` (`agent.py:78`). Strands resolves a bare model-ID
  string through its Bedrock provider (`BedrockModel` under the hood;
  threads the string to `bedrock-runtime` `Converse`) — the repo never
  constructs a `BedrockModel` explicitly (grep-verified: zero
  `BedrockModel` hits in `apps/`), and `benchmarks/run.py:7` documents
  the intent: *"Requires a Strands-compatible model (e.g. Bedrock
  Haiku 4.5) and AWS credentials"*. `.env.example:23` pins the same
  value: `STRANDS_MODEL=anthropic.claude-haiku-4-5`.
- **Model ID form:** the bare `anthropic.claude-haiku-4-5` string is
  the *global cross-region inference profile* (Bedrock resolves it to
  `us.anthropic.claude-haiku-4-5-20251001-v1:0` underneath). The
  regional form `anthropic.claude-haiku-4-5-20251001-v1:0` in
  `us-east-1` costs the same headline rate (regional endpoints carry
  a +10% premium over global for Claude 4.5+ — §2.3). Either way the
  estimate's ±10% band (§4.4) absorbs the difference.
- **No temperature / max_tokens pinning anywhere** (grep-verified over
  `apps/buyer-api/src` and `benchmarks/`): Strands `Agent(...)` is
  called with only `model`, `tools`, `system_prompt`, `hooks`, `state`
  (`agent.py:77-93`). Bedrock `Converse` defaults apply (model-native
  temperature; max tokens = context headroom). Output length is
  therefore model-behavior-driven — the token model bounds it via
  observed tool-use shapes (§4.2), and the HIGH scenario adds a spare
  round-trip per case (§4.3).
- **No prompt caching is configured.** Zero `cache_control` / cache
  config hits in `apps/buyer-api/src` or `benchmarks/` (grep-verified).
  Prompt caching is *available* on Bedrock for this model at
  well-understood prices (§2.2) but enabling it is a code change, not
  a flag flip in current code. §4.4 prices it as a sensitivity, not as
  the base case.
- **No retries at any layer:** (a) no benchmark-level retry
  (`run.py` has none); (b) no agent-level retry config in
  `build_agent`; (c) the one retry inside `PaidCallExecutor` is the
  x402 sign-and-retry HTTP flow against the *seller* (`paid.py:371`),
  never a model retry — it costs zero tokens. `boto3` under Strands
  has SDK-level retries for throttling/transient errors; those are
  AWS-side and unbounded in principle, but a throttled-and-retried
  `Converse` call either succeeds once (billed once) or fails
  (billed zero) — retries do not multiply token billing. The
  ×2/×3 rerun sensitivity in §4.4 covers operator-driven reruns.

### 1.4 The production turn runner — same shape, not in the benchmark path

`apps/buyer-api/src/buyer_api/turn_runner.py` (`StrandsTurnRunner.run`,
line 142) is the production `/chat` path and mirrors the benchmark
call shape exactly (`agent(message, invocation_state=…)`, line 154) —
it exists so gates can exercise construction conformance with fakes.
**Benchmarks do not use it** (`run.py` calls `build_agent` directly);
the mirror matters for this estimate only in one way: token behavior
measured against the benchmark path transfers 1:1 to production turns,
since both are one Strands invocation with the same tools, same system
prompt, same model default. Per-turn production cost is therefore the
per-case-run cost in §4.3 (≈US$0.006–0.010 per shopping turn,
all-profile MID).

### 1.5 Evaluator — zero model cost (explicit)

`FinalPriceEvaluator.evaluate` (`benchmarks/evaluator.py:49-88`) is
pure deterministic Python: select last `commit_order` from the
trajectory, recompute final price via the shared oracle
(`compute_final_price`), compare within US$0.01 tolerance. **No second
model, no LLM judge, no embeddings.** The `strands_evals` `Evaluator`
base class is a typing shell here; the `Experiment`/`Case` imports in
`run.py:46-49` are unused for scoring (only the extractor is used,
offline). Evaluator cost per suite: **US$0.00**, and its runtime is
milliseconds. Human budget (ADR 0005 item 3) applies to *acceptance*
(the frozen `EXPECTED_COMMITS` oracle), not to per-run spend.

## 2. Official pricing — Claude Haiku 4.5 (fetched 2026-12-13)

### 2.1 On-demand (Standard tier), us-east-1

| Item | Price |
|---|---|
| Input tokens | **US$1.00 / 1M tokens** |
| Output tokens | **US$5.00 / 1M tokens** |

Provenance: Anthropic direct pricing page lists Haiku 4.5 at
$1 / $5 per MTok (legacy-models section, fetched 2026-12-13 —
`anthropic.com/pricing`), and the Anthropic developer pricing table
confirms: `Claude Haiku 4.5 | $1 / MTok | … | $5 / MTok`
(`platform.claude.com/docs/en/about-claude/pricing`, fetched
2026-12-13). The Bedrock pricing page
(`aws.amazon.com/bedrock/pricing`, fetched 2026-12-13) renders its
Anthropic table client-side and returned empty table cells in fetched
HTML — **flagged here rather than silently trusted**: the AWS page's
own text confirms the *structure* ("Anthropic — On-Demand and Batch
pricing" heading, batch at "50% lower price compared to on-demand"),
and Anthropic's table is the cross-check. Bedrock on-demand list
prices for Anthropic models have historically matched Anthropic
direct; the estimate uses $1/$5 and carries a ±10% band (§4.4) that
covers both the regional-endpoint premium and any residual
page-vs-API-list divergence. **Re-verify against the live Bedrock
table before the first paid run** (§6 guardrail G6) — pricing pages
change without notice.

### 2.2 Prompt caching (Bedrock, Haiku 4.5)

| Item | Price (/1M tokens) | Multiplier vs input |
|---|---|---|
| Cache write (5-min TTL) | US$1.25 | 1.25× |
| Cache write (1-hour TTL) | US$2.00 | 2× |
| Cache read (hit) | US$0.10 | 0.10× |

Same dual provenance as §2.1 (Anthropic table: 5m write $1.25, 1h
write $2, hits $0.10; "All other models use the standard 0.1x
multiplier" for cache reads). Bedrock prompt caching requires
explicit `cachePoint` blocks in the `Converse` request — **not
present in current code** (§1.3), so caching is priced as a
sensitivity in §4.4 (≈−49% on the all-profile), not the base case.
Note Haiku 4.5 minimum cacheable prefix is 4,096 tokens on Bedrock —
our stable prefix is ≈1,161 tokens (§4.1), **below the minimum**:
caching as-is would not engage without restructuring (e.g. moving
tool schemas + system prompt + a fixed context preamble into one
≥4K-token cacheable block). Recorded as a finding, not a
recommendation to build (§6).

### 2.3 Batch inference and regional premium

- **Bedrock batch inference: −50%** on both input and output for
  supported Anthropic models ("select foundation models … for batch
  inference at a 50% lower price compared to on-demand" —
  `aws.amazon.com/bedrock/pricing`, fetched 2026-12-13; Anthropic
  batch table: Haiku 4.5 $0.50/$2.50 per MTok ✓). Batch requires
  async job submission (24 h SLA) — incompatible with the interactive
  Strands tool loop as written; priced as a bound, not a plan.
- **Regional endpoints (Claude 4.5+): +10%** over global endpoints
  (Anthropic pricing page note, fetched 2026-12-13: "Regional and
  multi-region endpoints include a 10 percent premium over global
  endpoints"). If the deployment pins
  `anthropic.claude-haiku-4-5-20251001-v1:0` in `us-east-1` instead of
  the global profile, multiply §4.3 by 1.10.
- **Tool-use system-prompt overhead:** Anthropic bills a fixed
  tool-use preamble — **496 input tokens** for Haiku 4.5 with
  `tool_choice=auto` (588 with `any`/`tool`) — on top of the caller's
  own system prompt and tool schemas
  (`platform.claude.com/docs/en/about-claude/pricing#tool-use-pricing`,
  fetched 2026-12-13). The token model includes this 496-token term
  explicitly; it is the single largest fixed input cost per invocation
  (§4.1) and — importantly — it is *not* cacheable away on Bedrock
  below the 4K minimum (§2.2).

### 2.4 Currency note

All figures USD. x402 spend is denominated in USDC on Base Sepolia
(testnet) and settles to the seller address — it never touches the AWS
bill (§5.2). No taxes, no FX conversion in this estimate; Bedrock
bills in USD in `us-east-1`.

## 3. Fixed overheads

- **Bedrock on-demand: none per-run.** No minimums, no hourly
  provisioned-throughput units in this path (Provisioned Throughput is
  a separate, opt-in pricing mode — not used; §2.1). Cost = tokens ×
  rate, exactly.
- **Evaluator: US$0** (§1.5). **Trajectory extraction: US$0** (§1.1).
  **Seller API calls** (in a live-executor run) cost x402 USDC to the
  seller, not AWS tokens (§5.2). **Buyer/seller compute** if deployed:
  ECS Fargate hourly ALB/task charges belong to the *deployment*
  budget (Plan 31), not the benchmark-run budget — a benchmark run
  against already-deployed services adds no marginal hosting cost;
  a benchmark run from a laptop adds none either (local process).
- **Data transfer:** negligible (35 case-runs × ~100 KB total).

## 4. Token model (from this code, measured 2026-12-13)

Method, stated explicitly per brief: **no tokenizer is installed in
this environment** (`tiktoken`/`transformers` absent — verified;
installing deps was out of scope). Char counts below are measured
directly from source strings; conversion uses the stated heuristic
**≈4 chars/token** for English/JSON text, with Portuguese user
utterances and JSON punctuation priced at the pessimistic end of the
scenario bands. Two terms are *not* heuristic: the 496-token tool-use
preamble (§2.3, Anthropic-published) and the system prompt's exact
char count (637 chars → 159 tokens at 4 chars/token). Uncertainty from
the heuristic is ±15–20% on heuristic terms; headline totals carry it
via LOW/HIGH bands.

### 4.1 Fixed prefix per model invocation

Every `Converse` call in the loop re-sends: tool-use preamble (496) +
system prompt (159) + tool schemas (free trio 239 + profile paid
tools 81–267) + user utterance (~13) + accumulated history. Fixed
part per invocation:

| Profile | Tool schemas (tok) | Fixed prefix (tok) |
|---|---|---|
| public_only | 239 | 894 |
| plus_aggregator | 320 | 975 |
| plus_applicable | 333 | 988 |
| plus_shipping | 331 | 986 |
| all | 506 | 1,161 |

Tool-schema token estimates are from the actual docstrings +
parameter shapes in `buyer_api/tools.py` / `paid.py` (e.g.
`get_checkout_context` docstring 324 chars ≈110 tok incl. JSON
wrapper; `commit_order` 278 chars ≈88 tok incl. the `OrderCommit`
schema). Strands generates schemas from type hints + docstrings, so
these are faithful to what is sent; ±20% band applies.

### 4.2 Conversation growth per round-trip

Tool results are small and bounded by the seller's resource shapes
(verified against `seller_api/main.py` resource builders and
`sim_data`):

| Artifact | Chars (measured shape) | Tokens (÷4) |
|---|---|---|
| `get_checkout_context` result | ~103 | ~26 |
| Aggregator result (10 coupons, all stores) | 1,275 | ~320 |
| Applicable result | ~100 | ~25–40 |
| Shipping result | ~170 | ~43 |
| Blocked result (`{"blocked": …}`) | ~84 | ~21 |
| `commit_order` result | ~60 | ~15 |
| Model tool_use block (per call) | ~160 | ~40 |
| Final model text + commit | ~100 | ~25 |

History therefore grows by ≤346 tokens per round-trip (aggregator
case) and typically by ~65–110 tokens. Per case-run, invocations =
tool-steps + 1 (final answer turn). Output tokens per case-run ≈
40 × (tool calls) + 25 (final). Portuguese utterances: 30–64 chars →
8–16 tokens (LOW 8 / MID 13 / HIGH 16).

### 4.3 Per-profile and per-suite estimates

Scenarios: **LOW** = ideal minimum tool sequence, no extra turns;
**MID** = ideal sequence (base case); **HIGH** = ideal sequence + one
extra model round-trip per case-run (re-checks context / retries a
call) — the plausible sloppy-model bound, not a pathological loop
(Strands' own loop has no cap in current config; a truly looping
model is a bug to fix, not a budget line — §6 G4).

| Profile | LOW (in/out tok) | LOW $ | MID $ | HIGH $ | Per-case MID $ |
|---|---|---|---|---|---|
| public_only | 34,252 / 1,150 | 0.040 | 0.040 | 0.050 | 0.0057 |
| plus_aggregator | 40,846 / 1,150 | 0.047 | 0.047 | 0.058 | 0.0067 |
| plus_applicable | 37,823 / 1,150 | 0.044 | 0.044 | 0.054 | 0.0062 |
| plus_shipping | 37,724 / 1,150 | 0.044 | 0.044 | 0.054 | 0.0062 |
| all | 47,889 / 1,150 | 0.054 | 0.054 | 0.067 | 0.0077 |
| **Full suite (35 runs)** | **198,534 / 5,750** | **0.227** | **0.228** | **0.283** | — |
| Batch (−50%, bound only) | — | 0.114 | 0.114 | 0.142 | — |
| With 5m cache (§4.4, all-profile) | — | — | 0.028 | — | — |

Input dominates (≈97% of cost): output is only ≈US$0.029 of the
US$0.228 MID suite total. Sensitivity to output-length assumptions is
therefore small; sensitivity to *invocation count* (extra round-trips)
is the real lever — each extra round-trip in the all-profile costs
≈US$0.0016, i.e. +2–3% per case-run.

### 4.4 Sensitivity

| Knob | Effect on full-suite MID (US$0.228) |
|---|---|
| Regional endpoint (+10%, §2.3) | US$0.251 |
| Prompt caching, 5m TTL (§2.2) | ≈US$0.11–0.12 suite-wide (all-profile −49%: 0.054 → 0.028) — **but** prefix 1,161 tok < Bedrock 4,096-tok minimum: requires restructuring to engage |
| Batch inference (−50%) | US$0.114 (incompatible with interactive loop today) |
| Operator reruns ×3 / ×10 / ×100 | US$0.68 / US$2.28 / US$22.80 |
| Heuristic error ±20% on heuristic terms | ±≈US$0.03 (prefix + growth terms) |
| Model behaves badly (2× round-trips) | ≈US$0.40 |

Dominant uncertainties, ranked: (1) actual tool-call sequences the
model chooses (unverifiable without a live run — by design, this
research makes no model calls); (2) Bedrock list-price match to
Anthropic direct (§2.1 render caveat); (3) chars/token heuristic on
JSON/Portuguese (±15–20%); (4) Strands' exact schema serialization
(±20% on schema terms). All four are second-order against the
headline: the suite is cents, not dollars.

## 5. Money flows — what the ledger does and does not cover

### 5.1 Model cost tracking: absent

Nothing in `benchmarks/` or `apps/buyer-api/` records token usage.
`RunResult.spend_usdc` (`run.py:157`) is
`meta.task_cap_usdc − ledger.remaining(task_id)` — **x402 tool spend
only**. There is no hook reading Bedrock `Converse` usage metadata
into the ledger, and the ledger's `reserve/settle` surface is
x402-price-keyed (`TOOL_PRICES_USDC`, `hooks.py:26-30`). Budgets and
AWS Cost Explorer are the only model-cost visibility today. This is
*correct* separation (the ledger enforces the shopper's USDC task
cap; Bedrock billing is the operator's AWS account), but it means a
live benchmark run's `spend_usdc` column must never be quoted as
"cost of the run" — the AWS token line (≈US$0.23/suite) is separate
and larger than the x402 line at current case caps only in aggregate;
per case-run they are comparable (model ≈US$0.008 vs x402 ≤US$0.06).

### 5.2 x402 USDC spend (live-executor runs only)

At ideal behavior, all-profile x402 spend per suite ≈ **US$0.26**
(0.06 + 0 + 0.05 + 0.05 + 0.04blocked-cap + 0.04 + 0; capped cases
spend less — §1.2 note). Drawn from the buyer test wallet against the
seller on Base Sepolia; facilitator verify/settle fees on testnet are
gas-only (test ETH faucet). **Not AWS spend.** In the default offline
path (`_OfflinePaidExecutor`), x402 spend is US$0.00 and
`spend_usdc` correctly reports 0 — the results table then measures
model behavior only, which is the right smoke configuration (§6).

## 6. Guardrails and the do-not-run-extensively note

**Human directive (restated as guardrail): get the project deployed
first.** Benchmark extensive runs wait until the deployment smoke is
green. This estimate changes nothing about that order; it only
removes cost as a reason to defer a *single* deliberate full run once
deployed (US$0.23 is not a budget event).

- **G1 — Smoke subset first (cheapest meaningful):** 2 cases × 1
  profile. Recommended: `cap-0.03-blocks-shipping` under `all`
  (exercises blocked-budget adaptation, the designed hard path) +
  `china-vs-libre-pickup-01310` under `all` (exercises free-only
  commit). Cost ≈ **US$0.01** tokens (2 × ≈US$0.005–0.008;
  offline executor → US$0.00 x402). Expected: 2 case-runs, ~2–4 min
  wall-clock. If either case behaves pathologically (looping,
  no-commit), stop — cost is irrelevant, the bug is the finding.
- **G2 — Full suite cap:** one deliberate full run (35 case-runs,
  ≈US$0.23, expect 15–30 min sequential wall-clock) per deployed
  milestone. Reruns during debugging: smoke subset only (G1).
- **G3 — Budget alarm before first live run:** an AWS Budget at
  US$1–2/month on the Bedrock service line (human-set, §4 of Plan 48
  pattern) makes extensive-run accidents structurally impossible at
  this price scale; the alarm threshold should never fire — its job
  is to catch a looping-agent incident (thousands of round-trips
  would still only cost dollars, but the alarm makes it visible).
- **G4 — Loop bound before extensive runs:** current `build_agent`
  sets no Strands iteration cap. Before any >1-suite run, add an
  explicit max-turns guard in the benchmark harness (a code slice,
  not this research) so a pathological model cannot spin
  indefinitely; the HIGH scenario in §4.3 assumes at most one extra
  round-trip, which is a *hope*, not a bound.
- **G5 — Cache-friendly structure: absent, and not worth building
  for cost.** System prompt + schemas are issued identically every
  invocation (good), but there are no `cachePoint` blocks and the
  1,161-token prefix is below Bedrock's 4,096-token cacheable minimum
  (§2.2). Caching would save ≈US$0.11/suite — less than the operator
  time to implement and verify it. Revisit only if case counts grow
  100×.
- **G6 — Re-verify price before first paid run:** the Bedrock
  Anthropic table rendered empty when fetched (§2.1). One human
  glance at the live console pricing (or a `get-conversation` usage
  readback after the G1 smoke) replaces this estimate's main external
  uncertainty. Compare the smoke's actual billed tokens against §4.3
  before authorizing a full run.
- **G7 — x402 wallet check (live-executor runs only):** full suite
  draws ≈US$0.26 USDC ideal-case (§5.2); a looping model with a
  generous task cap could draw more per case (cap-bounded at
  `task_cap_usdc` per case by construction — the guardrail already
  exists in the ledger). Confirm test-wallet balance before a live
  run; prefer the offline executor for all behavior-only runs.

## 7. What this research did not do (scope honesty)

- **No benchmark runs, no model calls, no AWS API calls, no AWS
  spend.** Token figures are modeled from source-string measurements
  + Anthropic-published fixed terms; actual `Converse` usage from a
  live smoke (G6) is the ground truth this estimate predicts.
- **No tokenizer run** (none installed; installing was out of scope
  per brief). Chars/token heuristic stated in §4; bands absorb it.
- **Bedrock pricing page table was client-rendered and empty in
  fetched HTML** (§2.1) — figures cross-checked against Anthropic
  direct pages fetched the same day; flagged, not hidden.
- **Strands schema serialization** (exact JSON sent to Bedrock) was
  reconstructed from docstrings/type hints, not captured on the wire;
  ±20% band applies (§4.4).
- **Model behavior** (which tools it actually calls, loop discipline)
  is assumed ideal-sequence + HIGH bound. A live model may deviate;
  G1 smoke exists precisely to measure this before any full run.
- **No code changed.** Guardrails G3/G4/G6 are recommendations for
  future slices/human actions, not implemented here.

## 8. Sources (accessed 2026-12-13)

- Anthropic pricing (Haiku 4.5 $1/$5, cache $1.25/$2/$0.10, batch
  $0.50/$2.50, regional +10% note, Haiku 5.5 contrast):
  `https://www.anthropic.com/pricing` and
  `https://platform.claude.com/docs/en/about-claude/pricing`
  (model table, prompt-caching multipliers, batch table, tool-use
  pricing: Haiku 4.5 preamble 496 tok auto / 588 tok any).
- Amazon Bedrock pricing (Anthropic section structure; batch −50%
  statement): `https://aws.amazon.com/bedrock/pricing`
  (Anthropic on-demand table client-rendered — see §2.1 caveat).
- Code anchors (this worktree, 2026-12-13): `benchmarks/run.py`,
  `benchmarks/evaluator.py`,
  `packages/shared-python/src/shared_python/{cases,profiles,prompts,schemas,in_memory_ledger}.py`,
  `apps/buyer-api/src/buyer_api/{agent,tools,paid,hooks,turn_runner}.py`,
  `apps/seller-api/src/seller_api/main.py`,
  `packages/sim-data/src/sim_data/{catalog,coupons}.py`,
  `.env.example` (names only).

## 9. Handoff

```
goal: research-only estimate of benchmark-suite cost on Bedrock Claude Haiku 4.5 (docs/plans/51-benchmark-cost-estimate.md)
acceptance: none bound (no ACC maps to cost research; ADR 0005 item 3 — QA verdict is human review of this doc)
diff: docs/plans/51-benchmark-cost-estimate.md only (research-only slice; no code, no runs, no AWS calls)
gates: N/A (research slice; no gate claimed. Verification = source anchors + fetched pricing pages dated 2026-12-13)
loops: 0
pending: human decisions — deploy first (directive), then G1 smoke (≈US$0.01) → G6 price readback → G2 full run (≈US$0.23); G3 budget alarm + G4 loop bound before any extensive reruns
risks: Bedrock table render caveat (§2.1); model-behavior sequences unverified until first live smoke (§7); uncapped Strands loop in current harness (§6 G4)
headline: full suite ≈US$0.23 (US$0.11 batch / ≈US$0.12 cached-bound), smoke ≈US$0.01; evaluator US$0; x402 USDC (≈US$0.26/suite live) is separate from AWS token billing
```
