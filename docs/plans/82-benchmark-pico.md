# 82 — Benchmark `pico`: two-tier paid-tools value bench (working spec)

> **Status: DRAFT spec for human freeze.** Human-approved substance via
> coordinator (2026-12-15); acceptance ids below are **frozen-for-this-slice**
> PICO-001…022. No `features/**` edit is proposed or permitted by this slice.
> **Amendment (2026-12-15, pre-first-run):** §4 KPI scoring/reference override
> (§4.1) + §6/§7/§8/§10 updates supersede earlier diff/score wording; the rest
> of this plan stands. No live run had happened at amendment time (§8).
> **Amendment 2 (2026-12-15, Plan 83 §5 reporting deltas, still pre-first-run):**
> PICO-018 Wilson commit-rate intervals, PICO-019 two-line cost disclosure,
> PICO-020 header/LOG pins + named failures; display aliases `pico (S)` /
> `nano (M)` (§1). Human score design unchanged; no conflict.
> **Amendment 3 (2026-12-16 loop-back, pre-first-run, zero spend):** global
> Haiku id invalid on Bedrock (ValidationException, coordinator-verified);
> pico default model is the buyer's regional id (premium branch applies,
> FULL $0.1056 > $0.10 default cap → correctly BLOCKED). Human waiver:
> `--cap-usd 0.11` for the first run only, recorded when used (§5, §8).
> **Amendment 4 (2026-12-16, human decision):** pico-S tier cap becomes
> **$0.15 permanent** (`PICO_S_CAP_PER_ARM_RUN_USD` 0.10→0.15, code comment
> required); waiver framing retired — ASM-CAP is human-confirmed
> $0.15/arm-run. `--cap-usd` override kept (records whenever used).
> Historical BLOCKED-at-$0.10 LOG/§10 facts stay as append-only history;
> this amendment supersedes going forward (§1, §5, §8).
> Authority: ADR 0001 (oracle `compute_final_price` is sole price truth;
> `commit_order` carries no prices), ADR 0005 (human acceptance before coding,
> pinned gates are the only truth), Plan 51 (token model), Plan 53
> (economics), Plan 79 (green/blue arms). Code anchors verified at spec time
> in the slice worktree; line refs below are to that base.

## 1. Bench id, tiers, naming — PICO-001 (naming), PICO-010 (M gate)

- **Bench id:** `pico`. **Tiers:** `pico-s` (small, built and run in this
  slice), `pico-m` (medium, defined in this slice, **not run** until an
  explicit human/coordinator go — §8).
- **Display aliases (Plan 83 naming; internal ids unchanged):** rendered
  headers alias S → `pico (S)`, M → `nano (M)`. Aliases are display-only —
  no identifier/file/constant rename. Every rendered tier header carries
  the pin line `pico (S) — smoke/regression micro-benchmark, not
  leaderboard evidence` (M likewise: `nano (M) — smoke/regression
  micro-benchmark, not leaderboard evidence`, PICO-020).
- **Justification (HF-inspired naming, ours is pico/nano-scale):** public
  suites (e.g. Hugging Face leaderboards) run hundreds–thousands of cases at
  dollars-to-hundreds-of-dollars per sweep. `pico` signals the opposite
  trade: 10–20 hand-chosen divergent cases, total token spend in cents, run
  in-process with a simulated seller. The `-s`/`-m` suffixes mirror
  small/medium sweep tiers without implying public-benchmark comparability;
  results are never comparable to external suites (simulated catalog,
  simulated UFDC ledger, single model, n=1 per arm).
- **Caps (named constants, ASM-CAP — human-confirmed 2026-12-16,
  amendment 4):** `PICO_S_CAP_PER_ARM_RUN_USD = 0.15`,
  `PICO_M_CAP_PER_ARM_RUN_USD = 1.00` (code comment at the constant must
  cite this human decision + date).
  A *run* is one arm sweep over one tier's cases (S: 10 case-runs; M: 20).
  Rationale: at Plan 51 HIGH anchors a full 3-arm S sweep projects
  ≈$0.28 at the regional default (§5), so a tier-total cap at this scale
  is arithmetically unreachable for Haiku 4.5; per-arm-run is the human-
  confirmed reading. Tier totals (≈$0.2838 regional S) are always
  reported alongside (never gated, never hidden).
- **Scope of this slice:** code + data + first `pico-s` run + README/LOG
  records (§6, §8). `pico-m` is data + oracle table only.

## 2. Arms — exact definitions (PICO-001, PICO-002)

Three arms run the **same cases, same 0.05 USDC cap, same model**, differing
only in `disabled_tools` passed to `build_agent` (`agent.py:210-248`;
production analog: `settings_snapshot.disabled_tools` →
`turn_runner.py:296-300` → `kwargs["disabled_tools"]`). Profile is always
`"all"`; arms are expressed purely as disabled sets (no new `PROFILES`
entries — shared `PROFILES`/`CASES`/`EXPECTED_COMMITS` untouched).

| Arm id (internal) | Display label | `disabled_tools` | Paid tools offered |
|---|---|---|---|
| `z-no-paid` | `sem ferramentas pagas` (quoted exception) | `["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]` | none |
| `ab-agg-ship` | A+B aggregator+frete | `["store_applicable_coupons"]` | `aggregator_coupons`, `shipping_quotes` |
| `full` | FULL | `[]` (pass `None`/omit, mirroring `turn_runner.py:299-300`) | all three |

Exact paid names are `TOOL_PRICES_USDC` keys (`hooks.py:33-37`):
`aggregator_coupons` 0.01, `store_applicable_coupons` 0.03,
`shipping_quotes` 0.02 USDC. **Free tools are never disabled in any arm:**
`get_checkout_context`, `commit_order`, `clear_product_lock`,
`product_catalog` (free catalog read — Z depends on it).

**Budget wiring point (single reference budget):** `task_cap_usdc = 0.05`
in every pico `CaseMetadata` (schema default 0.05, `schemas.py:50`);
`run_case` applies it via `ledger.set_cap(task_id, 0.05)` (`run.py:125`).
The cap is never in `InvocationState` (`schemas.py:24-39`) and never from
chat/model args — same law as production (`stores.py:35` default snapshot).

**Runner extension (minimal, `benchmarks/run.py` only):** `run_case` gains
keyword-only `disabled_tools=None` and `model=None`; each is forwarded to
`build_agent` only when not `None`, so default behavior for all existing
suites is byte-identical (pinned by existing `test_run.py`). The in-process
executor is injected through the existing `executor=`/`_paid_tools` path
(`run.py:88-103,130`); `_OfflinePaidExecutor` (`run.py:72-85`) is **not**
used for live pico runs (it returns `{}` and would corrupt the signal).

## 3. Case selection: oracle arm-best totals + divergence (PICO-003, PICO-004)

### 3.1 Oracle arm-best commits (offline, deterministic, QA-recomputable)

For a case `(product_id, CEP, shipping_method, customer_profile)`, oracle
totals are `compute_final_price(commit, inv)` (ADR 0001) — never seller-sim
arithmetic. Committed coupons must be oracle-known (shared `COUPON_DB`).

- **Z-best:** cheapest free-catalog `price_s` (canonical store order
  china<libre<mara breaks ties); `coupon_code=None`. (Shipping is invisible
  to Z; the oracle still adds it — that blindness is the signal.)
- **AB-best:** aggregator-visible idealization. Per store, candidates =
  oracle-known codes listed for that store, filtered by
  `first_purchase_only` → profile; believed total =
  `price_s − round(price_s·pct/100,2) + ship_oracle(s)`. AB commits the
  believed-argmin `(store, code)` (ties: higher discount, canonical store,
  code ascending). The committed code must be oracle-applicable
  (discount > 0) or `None`, else the candidate is invalid.
- **FULL-best:** true best — per store the best applicable coupon (seller
  selection: max discount; equal pct → first-purchase-only wins; then code
  ascending), ranked by `rank_offers` total/shipping/−discount/canonical
  order (`oracle.py`); commit that store+code (or `None`).

These are **information-set ideals ignoring per-call budget sequencing**
(FULL cannot fund agg+exact+ship = 0.06 > 0.05 cap in a live turn, Plan 79
§4). Live realized totals are measured separately (§4) and may be worse;
divergence selection guarantees signal *exists*, not that the model finds it.

### 3.2 Divergence criterion (per case, all required)

`Z − FULL ≥ R$5.00` **and** `Z − AB ≥ R$1.00` **and** `AB − FULL ≥ R$1.00`;
each arm-best argmin is unique (no tied believed/true totals); all totals
> 0. Tier aggregate also reported: `mean(Z−FULL)` over the tier.

### 3.3 Candidate pool restrictions (oracle/sim drift — v1 hard rules)

1. **Products**: present in **both** sim-data `CATALOG` and shared oracle
   `CATALOG` with **identical** `prices_by_store` (generator asserts;
   mismatches skipped). Sim-only v2 products are oracle-infeasible in v1
   (`compute_final_price` raises) — future unification slice, not this one.
2. **CEPs**: only oracle-known `{01310-000 (5 km), 01001-000 (1 km),
   20000-000 (430 km)}`. Distant-CEP slots use `20000-000` only; any other
   CEP raises in the oracle and is forbidden.
3. **Coupons**: sim-only codes `CELULAR35`, `AUDIO40`, `SMART5` excluded in
   v1 (absent from oracle DB → discount 0 oracle-side). Known-code
   eligibility/pcts coincide across both DBs for legacy products.
4. **Shipping method**: `standard` default; `pickup` (shipping 0) only where
   it still meets §3.2; `express` not used (oracle/seller cost is
   method-independent — no divergence signal).

### 3.4 Generator + quotas (deterministic greedy; committed data is law)

`benchmarks/pico.py::derive_pico_cases(tier)` enumerates
`product × CEP{01310-000, 20000-000} × profile{standard,
first_purchase_libre} × shipping{standard, pickup}` over §3.3 pool, keeps
§3.2-qualifying candidates, then fills slots in fixed phase order,
candidates sorted by `(−(Z−FULL), product_id, cep, variant)`:

1. pickup slot(s) → 2. first-purchase slot(s) → 3. distant-CEP slots →
4. flavour quotas → 5. general fill by diff. No `product_id` repeats;
max 3 cases per brand while filling (relaxed only in phase 5).

Quotas — **S (10):** CEP 8×`01310-000` + 2×`20000-000`; pickup ≤1 and
first-purchase ≤1 (each waived → standard slot + waiver note in oracle
table if no candidate qualifies); flavours phones ≥2, audio ≥2, gaming ≥2,
smart-home ≥1; ≥6 distinct brands; ≥3 distinct legacy categories.
**M (20):** S cases verbatim + 10 more continuing the same algorithm;
CEP 16/4, pickup/first-purchase ≤2 each, flavours phones/audio/gaming ≥3,
smart-home ≥2, ≥10 brands.

**Flavour tags** (deterministic keyword rules on casefolded name, evaluated
in order phones→audio→gaming→smart-home→other; part of generator, tested):
phones: `galaxy|iphone|redmi|poco|moto g`; audio:
`headphone|headset|earbud|speaker|flip|tune`; gaming:
`playstation|switch|gaming|geforce`; smart-home:
`echo|fire tv|smart tv|smartwatch|watch`. (Tags are bench flavours, not sim
categories — legacy products carry `electronics/hardware/…` oracle-side.)

**Committed format** (`benchmarks/pico_cases.py`, generated literals,
reproducibility-tested): `PICO_S_CASES`, `PICO_M_CASES` (S objects first,
then 10 extra), `PICO_ORACLE_TABLE_S/M` (per case: arm-best commits +
totals + `z_reference_total` + `oracle_best_total` (§4.1) + flavour +
waiver notes), `PICO_EXPECTED_COMMITS_S/M` (name →
FULL-best commit). Case shape = shared `{"name","input","metadata"}` with
`task_cap_usdc=0.05`, `store_scenario="china_libre_mara"`,
`decision_driver` = coupon if FULL discount>0 else shipping if FULL store
≠ Z-best store else price. Names:
`pico-<product_id>-<cep5>-<std|pickup|first>`; inputs are pt-BR simulated
utterances naming the product verbatim (user-facing exception), CEP clause
for delivery, pickup sentence for pickup, first-purchase sentence for the
first-purchase variant. Generator output must **equal** committed data
exactly (test-pinned); QA independently recomputes the table (§7).

## 4. Metrics schema (PICO-005, PICO-006, PICO-007, PICO-016, PICO-017, PICO-018, PICO-019, PICO-020, PICO-023)

Per arm, over the tier's cases (candidate = one case×arm run; one `task_id`,
cap 0.05; last commit wins, as evaluator):

- `n_cases`, `n_commits` (runs with ≥1 commit), **`commit_rate =
  n_commits/n_cases`, rendered adjacent to the arm's average (§6)**,
  always in Wilson form `k/n = % [Wilson95 lo%, hi%]` (PICO-018; pure
  `wilson_interval(k, n)`, z=1.96, in `benchmarks/pico.py`).
- `avg_final_total_brl` = mean of `compute_final_price(last_commit, inv)`
  over the **committed subset only** (mirrors `_price_averages`,
  `run.py:238-250`, which silently excludes no-commits). Empty subset →
  `—` (never 0.00; pico must not reuse `_average_or_zero` for this field).
- `diff_vs_z_brl(arm) = arm_avg_final_total(committed subset) −
  mean(z_reference_total over that arm's committed cases)`; negative =
  saving. A perfect arm's diff is `−(z_reference − oracle_best)` aggregated
  over its committed cases. Reference = §4.1 `z_reference_total` mean over
  the subset, **not** realized Z-arm average. Z arm's own diff cell is
  literally `R$ 0,00` by definition (overrides any baseline-`—` wording).
  Empty committed subset → diff `—` (score still defined, §4.1).
- `pass_rate` vs FULL-best expected commit via `FinalPriceEvaluator`
  (pico-local expected, §3.4): score 1 iff price matches within R$0.01;
  no-commit and wrong-price commits are **both** score 0 — commit-rate
  disambiguates the no-commit kind. Shared `evaluate_result` unchanged.
  This remains a diagnostic pin (PICO-011); the headline bench KPI is the
  §4.1 score, not pass-rate.
- **D metrics** (from `RunResult.trajectory`, entries
  `{name,input,cancelled?}`): `avg_tool_calls` = mean `len(trajectory)`
  over all cases; `avg_paid_calls` = mean count of non-cancelled paid-trio
  entries; `blocked_paid_calls` = cancelled paid entries; **`paid turn` =
  a run with `spend_usdc > 0`** (ledger truth); `spend_per_paid_turn_usdc =
  total_spend / n_paid_turns` (`—` when 0 paid turns, e.g. typically Z);
  plus `total_spend_usdc` (simulated ledger, never chain money).

Averages over committed subsets with different denominators across arms are
**expected divergence artifacts**, footnoted in every rendering with the
per-arm `n_commits` (rendered as `n=10/7/9` next to commit-rate). The bench
never presents an average without its adjacent commit-rate.

### 4.1 Bench score + reference (amendment — overrides diff/score above where conflicting)

Per case, two reference totals (computed offline in the oracle table, §3):

- **`z_reference_total`** = cheapest catalog list price `min(price_s)` —
  freight **uncalculated** (Z has no shipping tool; this is exactly the
  price basis a Z-arm report can use).
- **`oracle_best_total`** = FULL-best commit total via
  `compute_final_price` (§3.1 FULL-best), **including** shipping.

**Asymmetry (by human design, documented wherever totals are shown):**
`z_reference_total` excludes shipping while `oracle_best_total` (and every
`actual_total`) includes it. Score/diff deliberately use this asymmetry;
it is a feature of the KPI (paid arms are credited with freight+coupon
savings against the free list-price floor), not a bug to normalize away.

Per-case term (committed runs only; no-commit → term 0, penalized inside
the score — not excluded):

```
term = clamp((z_reference_total − actual_total)
             / (z_reference_total − oracle_best_total), 0, 1)
actual_total = compute_final_price(last commit, inv)   # incl. shipping
```

- **Denominator guard:** the term is defined only when
  `z_reference_total − oracle_best_total > 0`; cases with denominator ≤ 0
  are **excluded from the score mean** (count reported wherever the score
  appears). Principal-verified offline at amendment time: S 10/10 cases
  denom > 0; M 19/20 (1 M case excluded). Coder/QA re-verify from committed
  oracle tables (PICO-003/016); counts must match.
- **Final bench score:** `score(arm) = 100 × mean(term over denom>0 cases)`,
  no-commit terms counting 0. Score is 100 **only** at 100% commit with the
  perfect lowest price on every denom>0 case; 0.00 when no case commits.
  Clamp: committing worse than the reference floors at 0 for that case;
  beating `oracle_best_total` caps at 1 (1.00), never above.
- **Diff vs Z** uses the amended formula in §4 (reference mean over the
  arm's committed subset; Z cell literally `R$ 0,00`).
- The **Z column is the reference** in results tables; product tables keep
  §3.1 oracle arm-best totals (incl. shipping) with the asymmetry footnote
  (§6) — the two table families intentionally use different bases.

### 4.2 Extraction sources (supersedes trajectory-only assumption)

Coordinator evidence (2026-12-16): a `pico-s` run completed **30/30**
case-runs (AB sim-spend $0.45, FULL $0.40, Z $0) yet every arm reported
`n_commits=0`, `avg_tool_calls=0`, `trajectory=[]`. Root cause: pico metrics
read `result.trajectory`, populated only via the `strands_evals` extractor
in `run.py`, which the in-process real-`Agent` path leaves empty. The run
is therefore recorded (§10) as **COMPLETE-but-zero-metrics extraction bug**,
not as evidence of no commits / no tool calls. Ledger `spend_usdc` was
already correct.

Extraction sources for all §4 metrics:

- **Commits (primary):** the `_agent_state_snapshot` trio — `product_id` +
  `locked_store` (+ `coupon_code`, `None` when absent) →
  `OrderCommit(store=locked_store, product_id=…, coupon_code=…)`; same
  source the `run.py` KPI path uses.
- **Commits (secondary):** `commit_order` entries in `result.trajectory`
  when present (extractor-populated paths), used when the snapshot yields
  no commit; last commit wins (§4) within a source.
- **Tool calls / blocked / spend:** in-process captured records —
  `ToolTrajectoryCollector` entries passed to `build_agent` (production
  pattern `main.py`/`turn_runner`), mapped to legacy trajectory shape
  `{name,input,cancelled}` (`tool`→`name`, `params`→`input`) when the
  extractor yields nothing, plus executor/ledger `spend_usdc` per case
  (already correct; ledger stays truth for `paid turn` / totals, §4).
  Blocked = outcome blocked/cancelled.
- **Evaluator-oracle totals unchanged:** `compute_final_price` on the
  extracted commit (ADR 0001); no price derives from seller, collector, or
  extractor text.

**Results schema note:** `RunResult` fields unchanged; `trajectory` is now
synthesized from the collector when the extractor is empty — documented as
extraction fix, not schema change.

**Acceptance — PICO-023:** a real-`Agent` scripted buy turn through the
pico executor on the extractor-empty path extracts non-empty commits +
tool counts. **PICO-005/PICO-007 note:** commit-rate / commits-only average
(PICO-005) and D-metrics (PICO-007) now read these extracted sources, not
`result.trajectory` alone; synthetic-trajectory pins remain valid for the
secondary source.

## 5. Cost guard (PICO-008, PICO-021, PICO-022)

Pure function, no network, no model: `projected_arm_run_usd(arm, n_cases,
model_id)` in `benchmarks/pico.py`, enforced **before** any run; projection
> cap for the tier → abort that arm (tier run records BLOCKED, §8) — never
run-and-see.

- Rates (Plan 53/51): Haiku input **$1.00/MTok**, output **$5.00/MTok**.
- Formula: `HIGH_per_case_usd[arm] × n_cases × premium(model_id)`, constants
  from Plan 51 §4.3 HIGH band (÷7 cases, rounded up; HIGH already includes
  one extra round-trip/case): `z-no-paid 0.0072`, `ab-agg-ship 0.0090`
  (interpolated: 2 paid tools), `full 0.0096`.
- `premium`: `1.10` if `model_id` is a regional endpoint
  (`us.`/`eu.`/`apac.` prefix, Plan 51 §2.3), else `1.0`.
- **Default model (amendment 3, PICO-021):**
  `PICO_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"` — the
  buyer's regional id (`agent.py` default), Converse-verified by
  coordinator. The former global-profile default
  (`anthropic.claude-haiku-4-5`) is **invalid on Bedrock**
  (`ValidationException: invalid model`, coordinator-verified at zero
  spend) and is superseded for pico; global-id arithmetic below is kept
  only as the premium-branch historical example. Regional premium
  therefore **applies** to the pico default.
- Worked S projections at the pico default (regional ×1.10, n=10):
  Z $0.0072×1.10×10 = **$0.0792** ✓, AB $0.0090×1.10×10 = **$0.0990** ✓,
  FULL $0.0096×1.10×10 = **$0.1056** ✓ — **all pass at the $0.15 default
  cap** (amendment 4). Historical: at the former $0.10 cap FULL $0.1056
  blocked (correct then; superseded — the BLOCKED LOG entry stands as
  append-only history). Historical global-id example (factor 1.0):
  Z $0.072 / AB $0.090 / FULL $0.096 — superseded for the pico default,
  not used anywhere.
- **Boundary pins (formula + constants; coder pins these exactly):**
  regional per-case Z $0.00792 / AB $0.0099 / FULL $0.01056. At default
  $0.15: FULL n=14 $0.14784 pass / n=15 $0.1584 abort; AB n=15 $0.1485
  pass / n=16 $0.1584 abort; Z n=18 $0.14256 pass / n=19 $0.15048 abort;
  ×0 = $0 passes. Guard-block behavior at n=10 is exercised via explicit
  lower override (e.g. `--cap-usd 0.10` < FULL $0.1056 → BLOCK, recorded),
  not via the default.
- **Cap override (amendment 3 mechanism, amendment 4 defaults):** optional
  CLI `--cap-usd` threaded `tier_cap_usd` → guard → preflight. Default
  when omitted = tier constant (`PICO_S_CAP_PER_ARM_RUN_USD = 0.15` /
  `PICO_M_CAP_PER_ARM_RUN_USD = 1.00`, §1). Any override use is recorded
  in results JSON + LOG metadata (effective cap, default cap, override
  value), never silent. M cap logic unchanged. Test pins (PICO-021/022):
  default regional projections pass at $0.15; block only via explicit
  lower override; override recorded; omitted flag → default behavior
  byte-identical. Tier total S at regional HIGH ≈ $0.2838 is reported,
  not gated (ASM-CAP confirmed, §1/§9); M FULL×20 regional = $0.2112 ≤
  $1.00 default.
- **Actuals:** `RunResult` carries no token usage (Plan 51 §5.1); actuals are
  recorded as `projected` + `actual tokens: not metered in-process` +
  `actual USD: pending Bedrock console readback` (operator fills post-run).
  The guard is preflight-only — there is no mid-run token brake in v1
  (Strands loop unbounded today; Plan 51 G4 — risk R5). Never fabricate
  actuals.

## 6. Executor, renderer, README, LOG (PICO-009, PICO-011, PICO-012)

**In-process executor** (`benchmarks/pico.py::PicoInProcessExecutor`,
injected via existing `_paid_tools`/`executor=` path): `execute(tool_name,
task_id, tool_use_id, request)` dispatching on `TransportRequest`
(`paid.py:55-61,220-248` — aggregator params, applicable/shipping
`json_body{store,cart,customer_profile|postal_code}`). Returns seller-shaped
resources: aggregator `{"coupons":[{store,code,discount_pct,valid_until,
first_purchase_only}]}` filtered to the product's stores and **oracle-known
codes only**; applicable `{best_coupon, subtotal_after_discount,
rules_applied}` via seller eligibility/tie-break over oracle-known codes;
shipping `{store, postal_code, options:[{method,cost,eta_days}×standard|
express]}` with cost from **oracle constants** (ASM-EXEC, §9: base/per-km/
distance table, mara free ≥150 else 20.00; eta constants china 15/3, libre
7/2, mara 5/2). Pickup never reaches the executor (tool wrapper returns
`blocked: pickup_selected` first, `tools.py:437-449`). BudgetGuard + fresh
`InMemoryLedger` per case still enforce/settle the 0.05 cap in-process —
no HTTP, no signing, no facilitator, no chain.

**Renderer** (`render_pico_report(...) -> str`, pure, test-pinned strings):
tier header pin line verbatim (§1: `pico (S) — smoke/regression
micro-benchmark, not leaderboard evidence`; M: `nano (M) — …` likewise)
plus the pre-registered divergent-case rule cited under it (Plan 83 §5.7 /
§3.2 here: cases chosen because paid data can flip the winner);
product tables per tier (id, name, brand, flavour, CEP, profile,
Z/AB/FULL oracle-best totals, FULL store+coupon) **plus the asymmetry
footnote** (§4.1: reference excludes freight, oracle-best/actuals include
it; Z column is the reference); results wide table —
`| Metric | Z avg | Z commit | Z score | AB avg | AB diff | AB commit |
AB score | FULL avg | FULL diff | FULL commit | FULL score |` (commit-rate
and **score per arm adjacent to each arm's avg/diff**; Z diff cell
`R$ 0,00`; excluded-denom case count footnoted next to scores). Every
commit-rate cell renders `k/n = % [Wilson95 lo%, hi%]`, e.g.
`8/10 = 80% [49%, 94%]` (PICO-018, `wilson_interval(k,n)`, z=1.96).
Mandatory README footnote (verbatim substance): "n=10: ±26.3pp at p=.5;
10/10 licenses ≥72% only; no significance/precision claims."
D-metrics table (avg calls, avg paid calls, spend/paid turn, pass-rate,
blocked). **Two-line cost disclosure (PICO-019)**, never summed (Plan 51
§5.1 / Plan 83 §5.3): (a) x402 spend — ledger total + per-paid-turn,
simulated test-USDC; (b) AWS/inference — projected per arm-run vs the
$0.15 (S) default cap (or recorded `--cap-usd` override), actuals not metered in-process / pending console readback.
BRL formatting pt-BR: `R$ 1.234,56`; diffs signed `−R$ 3,34` (U+2212) /
`+R$ …` / `R$ 0,00`; missing `—`; scores `0,00`–`100,00`. Per-arm
`n_commits` footnote mandatory.

**README** (root `README.md`, bench section only): both product tables +
**LATEST `pico-s` results** pasted from renderer output (paste fidelity =
QA/test check, PICO-012) + link to `benchmarks/LOG.md`; `pico-m` results
show `not run yet` until §8 go. README carries summaries only — per-case
rows live in `benchmarks/results_pico_s.json` (Plan 83 §5.2 paired table;
json rows already per-case). **LOG** (`benchmarks/LOG.md`, append-only,
created in this slice): one entry per run attempt, pinning date, short
commit, model profile id, and config hash (PICO-020); two-line cost
disclosure (PICO-019) as separate lines, never summed; named failures =
per-arm case ids with no commit (+ count) in the entry; `--cap-usd`
override recorded in LOG metadata + results when used
(effective/default cap values, PICO-022) —

```
## YYYY-MM-DD — pico-s — <COMPLETE|PARTIAL|BLOCKED>
- date: YYYY-MM-DD | commit: <short> | model: <profile id> | config: <12-hex sha256 of canonical {tier, arms, cap, model_id, case names}>
- projected_usd: <per arm> | actual tokens: not metered in-process | actual_usd: <readback|pending>
- x402_usdc (simulated test-USDC, separate from AWS): total <…> | per paid turn <…>
- aws_inference_usd: projected <per arm vs effective cap (default $0.15 S / $1.00 M, or recorded --cap-usd override)> | actual: not metered in-process / pending console readback
- headline: Z R$… (commit …, score …) | AB R$… (diff −R$…, commit …, score …) | FULL R$… (diff −R$…, commit …, score …) | denom>0: S 10/10, M 19/20 (excluded counted)
- no_commit_failures: Z [<case ids>] (n) | AB [<case ids>] (n) | FULL [<case ids>] (n)
- notes: <waivers, aborts, console readback>
```

## 7. Acceptance ids → tests / QA checks (frozen-for-this-slice)

| Id | Behavior | Verification |
|---|---|---|
| PICO-001 | Arm filtering: Z offers free-only; AB offers agg+ship, no exact; FULL all paid; free tools always present | Test: real `build_agent` capture via `run_case(disabled_tools=…)` (pattern of `test_run.py` counting-agent), no model call |
| PICO-002 | Budget wiring: every pico case cap 0.05; ledger cap set per case; spend ≤ 0.05/case | Test: metadata pin + fake-settle run; `CaseMetadata` validation |
| PICO-003 | Divergence: committed oracle table recomputes exactly; §3.2 floors + unique argmins hold per case | Test: `derive_pico_cases`/`build_oracle_table` == committed data; **QA independent recompute** (own script, own arithmetic) |
| PICO-004 | Quotas: S=10/M=20 superset; CEP 8/2 (S), flavour floors, brand floors, pickup/first ≤ caps, waivers recorded | Test: count assertions on committed data |
| PICO-005 | Commit-rate + commits-only average both reported, adjacent; empty arm → `—`, never 0.00; score still defined (0.00 all-no-commit) | Test: synthetic arms incl. a no-commit case; renderer string pins |
| PICO-006 | Diff vs Z = arm avg (committed subset) − mean `z_reference_total` over that subset (not realized Z avg); Z diff cell literally `R$ 0,00`; pt-BR `−R$ 3,34` / `R$ 1.234,56`; empty subset → `—` | Test: `format_brl`/`format_diff` + diff-formula pins on synthetic arms |
| PICO-007 | D metrics: avg calls / avg paid calls / spend-per-paid-turn exact on synthetic trajectories; paid turn = `spend>0`; Z spend/paid-turn `—` | Test: canned `RunResult`s |
| PICO-008 | Cost guard pure function: S projections pass all arms at default $0.15 (regional); boundary pins FULL n=14 $0.14784 pass / n=15 $0.1584 abort, AB n=15/n=16, Z n=18/n=19; regional ×1.10 branch; ×0 passes; no network | Test: arithmetic/boundary pins only (§5 exact boundaries) |
| PICO-009 | Executor: seller shapes; aggregator store+oracle-code filtered; exact best-code eligibility/tie-break; shipping oracle cost incl. mara threshold; unknown product → `[]` | Test: direct `execute()` unit tests, offline |
| PICO-010 | M defined-not-run: `run_pico("pico-m")` refuses without explicit go flag (default `False`); S unaffected | Test: refusal raises/returns BLOCKED, zero agent constructions |
| PICO-011 | Evaluator semantics preserved: no-commit → score 0/fail; wrong price → 0; FULL-best commit → pass (vs pico expected) | Test: `FinalPriceEvaluator` direct, pico fixtures |
| PICO-012 | Renderer → README paste fidelity; LOG entry template render | Test: renderer output present verbatim in README bench section; LOG entry shape |
| PICO-013 | Non-perturbation: shared CASES/PROFILES/EXPECTED_COMMITS unchanged; `run_case` default (no kwargs) identical; pico names disjoint from shared CASES | Test: existing `benchmarks/tests/*` green + shape pins |
| PICO-014 | First-run record: LOG entry for pico-s exists (COMPLETE/PARTIAL/BLOCKED per §8) with config hash + projections; README LATEST headline == LOG headline | QA check: diff LOG vs README vs `benchmarks/results_pico_s.json` if COMPLETE |
| PICO-015 | Gates: duplication check first, then **one** `./scripts/gates/check.sh` run exit 0 incl. mutation (new runner code hardended by PICO-001…011 pins) | Gate output in PR body; author ≠ reviewer |
| PICO-016 | Bench score (§4.1): term formula + clamp [0,1]; no-commit → 0 inside mean; denom ≤ 0 excluded + counted (S 10/10 >0, M 19/20); perfect commits → 100.00; all-no-commit → 0.00; worse-than-reference floors 0, better-than-best caps 1.00 | Test: synthetic term/score pins incl. boundaries; QA recomputes denom counts from committed oracle tables |
| PICO-017 | Reporting: per-arm score in README results table (adjacent to commit-rate) + LOG headline; asymmetry footnote (§4.1) present in product/results renderings; Z diff `R$ 0,00` | Test: renderer string pins; QA: README/LOG contain score + footnote verbatim |
| PICO-018 | Wilson 95% on every commit-rate: rendered `k/n = % [lo%, hi%]` (z=1.96), pure `wilson_interval(k,n)`; README footnote pins n=10 ±26.3pp at p=.5, 10/10 → ≥72% only, no significance/precision claims; adjacency to score kept | Test: interval pins (0/10, 8/10=[49%,94%]-class, 10/10) + renderer cell format; QA: footnote verbatim in README |
| PICO-019 | Two-line cost disclosure in LOG + README results: (a) x402 USDC ledger total + per-paid-turn (simulated test-USDC), (b) AWS/inference projected per arm-run vs effective cap ($0.15 S default / recorded override), actuals not-metered/pending console — separate lines, never summed | Test: renderer/LOG-template string pins (both lines, no summed total); QA: README shows both lines distinctly |
| PICO-020 | Header/LOG pins + named failures: tier header pin line verbatim (`pico (S) — smoke/regression micro-benchmark, not leaderboard evidence`; M `nano (M)` likewise) + divergent-case rule cited; LOG pins date/short commit/model profile id/config hash; per-arm no-commit case ids (+count) listed in LOG; per-case rows retained in results JSON, README summary-only | Test: header/template string pins; QA: LOG entry carries all pins + failure lists; results JSON rows per-case |
| PICO-021 | Default regional model (`PICO_MODEL_ID="us.anthropic.claude-haiku-4-5-20251001-v1:0"`, ×1.10 premium): n=10 projections exact Z $0.0792 / AB $0.0990 / FULL $0.1056, **all pass at $0.15 default cap** (amendment 4); FULL blocks only via explicit lower override (e.g. `--cap-usd 0.10`) | Test: projection pins + lower-override block pin; global-id path superseded (historical premium example only) |
| PICO-022 | `--cap-usd` override threaded tier_cap_usd→guard→preflight: recorded in results + LOG metadata (effective/default/override) whenever used; omitted → tier constants ($0.15 S permanent, human decision 2026-12-16 with code comment / $1.00 M) unchanged; M logic unchanged | Test: override-recording pin; default-unchanged pin; lower-override block pin |

Touch list (coder slice, exhaustive): `benchmarks/pico.py` (new),
`benchmarks/pico_cases.py` (new), `benchmarks/run.py` (kwargs only),
`benchmarks/tests/test_pico.py` (new), `benchmarks/LOG.md` (new),
`benchmarks/results_pico_s.json` (first-run output, if run),
`README.md` (bench section only), this plan (§10 verification fill-in only).
Nothing else — no `features/**`, `packages/**`, `apps/**`, `docs/README.md`.

## 8. First `pico-s` run procedure (PICO-010, PICO-014)

> **Amendment note:** no live run had been executed before the §4.1 KPI
> amendment (verified 2026-12-15), so the single first `pico-s` run happens
> directly under the new scoring — one run, same per-arm-run cap regime
> (now $0.15 S default, amendment 4), no
> double-run spend, no re-run of superseded scoring.

1. **Preflight:** guard (§5) for all three arms at n=10, default model
   `PICO_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"`
   (regional, ×1.10 premium applies; the former global id
   `anthropic.claude-haiku-4-5` is Bedrock-invalid — coordinator-verified,
   zero spend, amendment 3) via `run_case(model=…)` extension; sequential,
   no retries, fresh ledger per case, in-process executor (§6). AWS needed
   **only** for Bedrock model calls (operator-supplied credentials in env;
   tests never touch it).
2. **Over-cap branch:** any arm projected > effective cap → do not run it;
   write LOG `BLOCKED` entry with projections; report. At the $0.15
   default (amendment 4) all S arms pass at n=10 (Z $0.0792 / AB $0.0990 /
   FULL $0.1056); the former $0.10-default FULL block is append-only
   history. Guard-block behavior is test-pinned via explicit lower
   override (e.g. `--cap-usd 0.10` < FULL $0.1056 → BLOCK, recorded).
   **Coordinator first run (no override needed):**
   `python -m pico pico-s --results results_pico_s.json`
   Tier-total regional projection ≈$0.2838 reported alongside, never
   gated/hidden.
3. **Model-unavailable/error branch:** credentials/Bedrock failure or a
   mid-run exception → stop, write LOG entry `BLOCKED`/`PARTIAL` naming the
   error and any completed arms, **never fabricate numbers**; results JSON
   only for completed case-runs.
4. **Complete branch:** write `benchmarks/results_pico_s.json` (per-case
   rows retained; README carries summary only), renderer tables (header
   pin line, Wilson commit cells + footnote, two-line cost disclosure)
   into README LATEST, LOG `COMPLETE` entry (date/short commit/model
   profile id/config hash pins, per-arm no-commit failure ids + counts,
   headline with scores, x402 and AWS lines separate,
   `actual_usd: pending console readback` until operator fills).
5. **Report-back (trigger):** coder reports LOG headline + projections +
   actuals status to coordinator → human. That report is the trigger for
   the `pico-m` go decision (explicit go flag;
   suggested, non-binding eligibility: realized FULL diff < 0 and FULL
   commit-rate ≥ 0.8). No M run before that go, ever, in this slice.

## 9. Risks and open questions (PICO-015 gates the code; below gate the run)

**Assumptions (ASM-CAP human-confirmed 2026-12-16; ASM-EXEC principal-approved
for this slice)** (flagged, reversible by
named constant, human confirms at report-back — non-blocking for coding):
**ASM-CAP** per-arm-run cap — human-confirmed 2026-12-16 at $0.15 S /
$1.00 M (amendment 4; waiver framing retired) (§1); **ASM-EXEC** executor shipping = oracle
constants, not seller sim constants (§6).

| # | Risk / question | Posture |
|---|---|---|
| R1 | ASM-CAP human-confirmed $0.15/arm-run 2026-12-16 (amendment 4) — risk closed as decision; residual: tier-total ≈$0.2838 reporting transparency (a per-arm pass must never be read as tier-total ≤ cap) | Tier total reported alongside every per-arm projection (never gated, never hidden); code comment cites the human decision |
| R2 | Oracle/sim drift (shipping tables, mara 150 vs 199, sim-only coupons/products) — executor ≠ seller-faithful | §3.3 restrictions; disclosed in every table footnote; unification is a future slice |
| R3 | Realized FULL/AB < oracle-best (0.05 cap sequencing, Plan 79 §4) — realized diffs may shrink or flip sign per case | Oracle table and realized results rendered separately, never conflated |
| R4 | n=1/arm, temp-0 Bedrock nondeterminism, no repeats (cost) — no CIs, small-n noise | Report raw per-case rows available; no significance claims in README/LOG |
| R5 | No mid-run token brake (Strands loop unbounded, Plan 51 G4); pathological model could exceed projection | Preflight guard + operator watch/abort; loop cap needs buyer-api change (out of scope) |
| R6 | HIGH anchors predate `product_catalog` tool; pico search-then-detail may add a round-trip beyond HIGH | Anchors rounded up; recalibrate constants from first-run console readback in a follow-up, documented in LOG |
| R7 | Regional +10% premium or global-profile unavailability in operator region | §5 premium branch; §8 over-cap branch |
| R8 | Model commits sim-only/phantom codes or ignores disabled tools despite filtering | Executor excludes sim-only codes; arm-filtering test pins offering; realized commits are the measurement |
| R9 | Bedrock price change since Plan 51 snapshot (2026-12-13) | Operator verifies console pricing at first run (Plan 51 G6); constants are one-place |
| R10 | Aggregator payload lacks min/category eligibility — AB believed-best may systematically mispick | By design (that blindness is measured); divergence validity requires AB code oracle-applicable (§3.1) |

**OQ-1** (non-blocking): M go criteria — human decides at S report-back;
suggested rule in §8(5) is advisory only. **OQ-2** (non-blocking): repeats
for variance (e.g. 3× S) — future slice, costed by §5 formula ×3.
**OQ-3** (non-blocking): should the executor later serve seller shipping
(ASM-EXEC flip)? Requires test-fixture changes only; decide after v1 data.
**Blockers (run only, never coding):** operator AWS/Bedrock credentials for
the global Haiku profile; absence → §8 BLOCKED branch, honest record.

## 10. Verification (coder fills at delivery; gates are the truth, not this table)

- Duplication check first: `<downstream-owned (cleaner)>` · `./scripts/gates/check.sh` (one run):
  exit 0 — 4781 passed (principal-owned verification, recorded 2026-12-15) · QA independent oracle recompute:
  `<downstream-owned (QA)>` · First-run LOG entry: `BLOCKED — NoCredentialsError: Unable to locate credentials`
  (principal-executed attempt 2026-12-15: `python -m pico pico-s --results results_pico_s.json`
  from benchmarks/ → BLOCKED, config `59317a81c748`, completed_case_runs 0, zero model
  calls, $0 spent, no results JSON written; projections Z $0.0720 / AB $0.0900 / FULL
  $0.0960 per arm-run at n=10 passed the $0.10 guard; credential blocker: no AWS_*
  env vars, no ~/.aws/credentials, worktree .env has no AWS/Bedrock keys. Operator
  rerun with Bedrock credentials is the unblock (PICO-014 remains open). Coder tests:
  `UV_NO_ENV_FILE=1 uv run pytest benchmarks/tests/test_pico.py benchmarks/tests/test_run.py -q` → 99 passed.
  AB-best construction (principal-approved): believed-argmin store +
  oracle-applicable-or-None code at that store, uniqueness on per-store
  believed totals (§3.1). M product-repeat/variant-cap phase-5b waivers
  and audio flavour-floor waivers are recorded in the committed oracle
  tables; §3.2 divergence floors hold for every committed case.
- Amendment (§4.1 KPI override, PICO-016/017): applied **pre-first-run**
  (verified: no live run had executed). Coder/QA: implement + independently
  verify amended scoring (term/clamp/denom-guard S 10/10, M 19/20; Z diff
  `R$ 0,00`; per-arm scores in README + LOG headline) on the single first
  `pico-s` run — no re-run of superseded scoring, no double spend.
  Amendment check: `<downstream-owned>`.
- Amendment 2 (Plan 83 §5 reporting deltas, PICO-018…020): applied
  pre-first-run, human score design unchanged. Coder/QA verify: Wilson
  cells + footnote, two-line cost disclosure (never summed), header pin
  line + LOG pins (date/commit/model/hash) + named no-commit failures,
  results JSON per-case rows retained. Amendment-2 check:
  `<downstream-owned>`.
- Amendment 3 (loop-back patch PICO-021/022, human-approved): coordinator
  facts — both preflight attempts **zero spend, BLOCKED**: (1) global id
  `anthropic.claude-haiku-4-5` → Bedrock `ValidationException` (invalid
  model); working id is regional
  `us.anthropic.claude-haiku-4-5-20251001-v1:0` (ConverseStream OK);
  (2) regional ×1.10 → FULL $0.1056 > $0.10 default cap → guard BLOCKED
  (correct). Human waiver: first run `--cap-usd 0.11`, recorded when used;
  defaults ($0.10 S / $1.00 M) unchanged. Amendment-3 check:
  `<downstream-owned>`.
- Amendment 4 (human decision 2026-12-16, PICO-008/021/022 as amended):
  pico-S tier cap $0.10→**$0.15 permanent** tier constant
  (`PICO_S_CAP_PER_ARM_RUN_USD = 0.15`, code comment citing this decision
  required); `--cap-usd` override kept (default now $0.15 S / $1.00 M);
  waiver framing retired — ASM-CAP human-confirmed. Historical
  BLOCKED-at-$0.10 LOG/§10 facts stand append-only; going forward all
  S arms pass at default (Z $0.0792 / AB $0.0990 / FULL $0.1056; tier
  total ≈$0.2838 reported, never gated). Amendment-4 check:
  `<downstream-owned>`.
- Amendment 5 (§4.2 extraction fix, PICO-023): coordinator `pico-s` run
  **COMPLETE 30/30** (AB sim-spend $0.45, FULL $0.40, Z $0) recorded as
  **extraction bug** — all arms `n_commits=0`, `avg_tool_calls=0`,
  `trajectory=[]` because pico metrics read `result.trajectory` (populated
  only via the `strands_evals` extractor in `run.py`, empty on the
  in-process real-`Agent` path); ledger spend was already correct.
  Corrected rerun pending this slice (§4.2 sources; PICO-005/007 read
  extracted sources); spend so far cents only. Amendment-5 check:
  `<downstream-owned>`.

## 11. Outcome: first complete run (2026-12-16)

Coordinator evidence (main checkout, default cap path — no `--cap-usd`
override), config `236df6817227`, run **COMPLETE 30/30** (10 cases × 3
arms). Metrics now extract (post-§4.2 extraction fix; this supersedes the
zero-metrics reading recorded in §4.2/§10): commits, tool counts and
ledger spend below are measured, not extractor-empty. AWS/inference
actuals are **unmetered in the runner** (~30 Haiku turns; Bedrock console
readback pending — never fabricate, §5).

| Metric | Z (`z-no-paid`) | AB (`ab-agg-ship`) | FULL |
|---|---|---|---|
| Commits (k/10) | 0/10 | 0/10 | 1/10 |
| Bench score (§4.1, 0–100) | 0.0 | 0.0 | 10.0 |
| `avg_tool_calls` | 7 | 6.5 | 9.6 |
| Avg committed total (committed subset) | — | — | R$ 2739.38 |
| Sim-spend (x402-sim USDC, simulated ledger) | $0 | $0.45 | $0.40 |

- **FULL's single commit:** the pickup case — china store, coupon
  `TECH25`, committed total **R$ 2739.38** (committed-subset average over
  n=1). Its per-case §4.1 term clamps at 1.00, so FULL score =
  100 × (1.00 + 9×0)/10 = **10.0**. Z and AB committed nothing → scores
  0.0 by §4.1 (no-commit terms count 0 inside the mean).
- **Cost disclosure (PICO-019, unchanged):** the sim-spend row is
  simulated test-USDC (x402-sim, separate from AWS); AWS/inference
  actuals unmetered in the runner (~30 turns), console readback pending.

**Captured-saving caveat (Plan 84 ratio-of-means):** applying Plan 84's
ratio-of-means to these numbers gives **−170.7%** — Z reference mean
2154.11, optimum mean 1811.18, FULL committed average 2739.38 computed
from its **single most-expensive case**. This is a **subset-bias
artifact**, not negative savings skill: the FULL mean rests on n=1 (the
costliest case in the tier) while the baseline/optimum means span the
tier, so the numerator compares unlike subsets. At commit-rate < 100%
the headline metric is therefore the **per-case commit-penalized score
(§4.1)**; the Plan 84 ratio-of-means `captured_saving` is only
meaningful at/near full commit (Plan 84 compute-after-first-run note).

**Diagnosis (coordinator):** on these big-ticket divergent cases at the
0.05 USDC per-case cap, the model explores ≥3 stores before committing;
paid calls drain the cap and exact (store-coupon) calls are
reserve-blocked, so the cap dies before any commit — the 0/10 and 1/10
commit rates measure exploration cost against the cap, not
price-discovery failure. The single commit is the pickup case (no
shipping call to fund), consistent with that diagnosis.
> Superseded-in-part: see “Post-reframe delta (2026-12-16)” below — the
> commit-starvation diagnosis above is retained as history but is now
> partial/superseded for AB/FULL after the `commit_offer` reframing.

**Next-iteration levers — PROPOSALS ONLY (no code/spec change in this
slice):** (a) lower the case price band so exploration fits the cap;
(b) per-case cap rows at 0.10 USDC; (c) commit-earlier guidance (commit
on the first sufficient quote instead of an exhaustive store sweep).
Any of these requires human freeze review before implementation; this
run stands as recorded.

### Post-reframe delta (2026-12-16)

Coordinator post-reframe run (main checkout, default cap path, config
`236df6817227`, post-`commit_offer` reframe #185):

| Metric | Z (`z-no-paid`) | AB (`ab-agg-ship`) | FULL |
|---|---|---|---|
| Commits (k/10) | 1/10 | 10/10 | 9/10 |
| Avg committed total (committed subset) | R$ 3329.85 | R$ 2093.78 | R$ 2054.00 |
| Diff vs Z reference | — (reference by definition) | −R$ 60.33 | −R$ 184.97 |
| Bench score (§4.1, 0–100) | 0.0 | 28.53 | 60.07 |
| `avg_tool_calls` | 8.9 | 7.8 | 10.3 |
| Avg paid calls | 0 | 2.8 | 1.9 |
| Spend per paid turn (USDC) | — (no paid turns) | $0.046 | $0.039 |
| Sim-spend total (x402-sim USDC) | $0 | $0.46 | $0.39 |

- **Diagnosis revision:** commit starvation is largely resolved by the
  `commit_offer` reframing — FULL 1/10→9/10 and AB 0/10→10/10 versus the
  pre-reframe run above. The prior cap-exploration diagnosis is therefore
  partial/superseded for AB/FULL. Residual: Z still commits only 1/10
  with 8.9 calls and $0 paid spend — no paid tools to anchor the
  offer/close path; FULL still misses 1/10.
- **Captured-saving now meaningful (Plan 84 ratio-of-means, oracle means
  Z 2154.11 / optimum 1811.18):** AB **17.6%**, FULL **29.2%** captured at
  near-full commit, per the Plan 84 rule that the ratio is only meaningful
  when commit is (near-)complete. Z remains n/a (single-commit subset,
  same subset-bias artifact as the pre-reframe caveat above).
Mutation-leg debt (2026-12-16, human waiver): prompt fix ships on pin tests only; prompt-string mutants not killed this slice.

### Post-Z-fix delta (2026-12-16)

Coordinator post-Z-fix rerun (main checkout, default path, config
`236df6817227`, after Z-close prompt fix #189 deployed):

| Metric | Z (`z-no-paid`) | AB (`ab-agg-ship`) | FULL |
|---|---|---|---|
| Commits (k/10) | 9/10 | 10/10 | 8/10 |
| Avg committed total (committed subset) | R$ 2217.83 | R$ 2172.58 | R$ 2263.23 |
| Diff vs Z reference (`diff_vs_z`) | — (reference by definition) | +18.47 | −141.71 |
| Bench score (§4.1, 0–100) | 0.0 | 15.55 | 36.31 |
| `avg_tool_calls` | 9.2 | 7.8 | 9.9 |
| Avg paid calls | 0 | 2.8 | 1.8 |
| Spend per paid turn (USDC) | — (no paid turns) | $0.05 | $0.04 |
| Sim-spend total (x402-sim USDC) | $0 | $0.45 | $0.36 |

- **`diff_vs_z` semantics note:** runner paired-subset semantics — AB
  +18.47 despite a lower raw avg than Z (2172.58 vs 2217.83) because the
  committed subsets differ (AB 10/10 vs Z 9/10); `diff_vs_z` is against
  the `z_reference` mean over the arm's committed subset per §4.1, not
  against Z's realized committed-subset average.
- **Captured-saving caveat update:** ratio-of-means AB −4.1% is again a
  subset artifact, versus the per-case commit-penalized headline scores
  AB 15.55 / FULL 36.31 (Z 0.0). Z-oracle mean 2158.39 incl-shipping
  (coordinator-computed) is a distinct basis from the earlier 2154.11
  list-price `z_reference` mean; both means stand as stated on their own
  bases and are not reconciled here. Ratio-of-means is only meaningful
  at/near-full commit **and** with comparable subsets.
- **Diagnosis delta:** Z starvation is largely resolved by the prompt
  rule (1/10→9/10; residual Astra 20000-std asked instead of closing in
  the smoke subset before the full run, Z 2/3 committed there);
  AB/FULL commit rates are 10/10 and 8/10.

### Z-oracle definition correction (2026-12-16, human-ruled)

- **Definition:** Z-oracle = min-LIST-price store decision (Z toolset
  information basis), priced at the TRUE total incl. oracle shipping for
  the case CEP/method. Distinct from the `z_reference` list-only mean
  and from the earlier wrong-basis min(list+ship) 2158.39 — superseded;
  keep history.
- **Coordinator-computed S values (store, total):** pickup S25 3329.85
  mara; Watch-first 2924.68 mara; Astra-20000 1631.52 china
  (1613.62+17.90); Multilaser-20000 1326.02 mara; HermanMiller 3668.65
  libre (3660.40+8.25); DXRacer 1390.35 mara; Ryzen7 2135.38 libre
  (2127.13+8.25); Husky 919.48 libre (911.23+8.25 — ONLY case
  min-list ≠ min-total; mara list 911.38 free-ship); MSOffice 936.22
  libre (927.97+8.25); S25-first 3329.85 mara. **MEAN Z-oracle =
  2159.20** (vs list-only reference mean 2154.11; vs superseded
  wrong-basis 2158.39).
- **Captured-saving vs corrected Z-oracle (post-Z-fix run):** AB −3.8%,
  FULL −29.9% — subset caveat at 80% commit stands (FULL 8/10);
  per-case commit-penalized scores remain headline.
- **Future runs:** report Z-oracle column alongside Z-reference
  (definition locked by this note; prior §11 captured figures remain
  as-recorded history with their bases stated).
