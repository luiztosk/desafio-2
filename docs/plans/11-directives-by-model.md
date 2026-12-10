# 11 — Uncle Bob directives by model: what to keep / tighten / relax

> Companion to `docs/references/uncle-bob-ai-agent-directives.md` (findings on
> Robert C. Martin). Survey on 2026-12-10: NVIDIA/Qwen/
> MiniMax/Meta model pages, Artificial Analysis (AA), OpenRouter and local model catalog
> (`agent_manager_models`, consulted 2026-12-10). Benchmark numbers vary by
> harness/version — never compare rows from different tables without the scaffold.
>
> **Question:** do Uncle Bob's frontier relaxations (Sep 2026: CRAP 4→6→12,
> relaxed small functions, "do not read the code", abandoning the multi-agent harness)
> apply to Nemotron 3.5 Super (principal), Qwen 3.6 35B (local backup) and,
> optionally, Muse Ember 1.1 / MiniMax M3.1 Flash (supposedly "≥ Opus 4.8")?

## 0. Short answer

**No — for none of the four.** All are at least one tier below the frontier models
on which the relaxations were calibrated, and exhibit precisely the failure
modes the gates exist to catch (hallucinated compliance, format/harness
drift, multi-step loops, hallucination). For these models:

- **Always keep:** deterministic gates (mutation testing in particular),
  human-reviewed specs/acceptance, author/reviewer separation with clean context,
  human responsibility for sign-off.
- **Tighten** (vs. the frontier regime): constitution placement, freezing of
  acceptance criteria, task scope, loop/time budgets, pinning of
  harness/tool versions.
- **Relax only:** prose process ceremony (narrated human disciplines),
  absolute thresholds where the frontier never passes on the smaller model (use
  "no regression on the touched diff" instead of an unreachable threshold) — never the
  outcomes (values).

The claims "at least Opus 4.8" for Muse Ember 1.1 and MiniMax M3.1 Flash
**do not hold up** in the public data (§4, §5). Ember is Meta's efficiency/
subagent tier (~70× cheaper than Opus 4.8, which it itself compares with Haiku);
M3.1 Flash has narrow parity on bounded agentic benchmarks vs. Opus 5 in a
vendor table, with clear gaps on repo-scale/spec-driven work.

---

## 1. ⚠️ Naming pitfalls — confirm the exact artifact before calibrating

### 1.1 "Nemotron 3.5 Super" is not (only) a text model — ✅ CONFIRMED 2026-12-10: **3.5 Super VL**

> **Resolution (user, 2026-12-10): the artifact in use is candidate A**
> (`NVIDIA-Nemotron-3.5-Super-VL-120B-A12B`). The analysis in §2 applies directly.
> Candidates B/C/D below remain as a disambiguation record.

There is no officially **text-only** model called "Nemotron 3.5 Super" in the NVIDIA
organization on Hugging Face as of 2026-12-10. Plausible candidates:

| # | Candidate | Identity | Why it confuses |
|---|---|---|---|
| A ⭐ | **NVIDIA-Nemotron-3.5-Super-VL-120B-A12B** | 120B total / 12B active, hybrid Mamba-2/MoE/Attention + vision (C-RADIO), context up to 1M, OpenMDW-1.1, 2026-10-15 | It is the official "3.5 Super"; blogs/listings omit the "VL" (multimodal) |
| B | **NVIDIA-Nemotron-3-Super-120B-A12B** (text) | 120B/12B LatentMoE+MTP, up to 1M, Nemotron Open ML, 2026-03-11 | 3 vs. 3.5 confusion; OpenRouter `nvidia/nemotron-3-super-120b-a12b` |
| C | **NVIDIA-Nemotron-3.5-Bolt-74B-A9B-24GB** | 74B/9B compressed from A, IQ2 QAT 24GB, up to 256K, 2026-10-15 | Local-24GB derivative of A; local runtimes may truncate the name |
| D 🚩 | **Llama-3.3-Nemotron-Super-49B-v1/v1.5** | 49B **dense** Llama-3.3, 128K, dual NVIDIA+Llama license, 2025 | GGUFs on LM Studio/Ollama — **not** in the Nemotron-3 family; if this is it, none of A/B/C applies |

This analysis (§2) holds for **A, with B/C as contrast**. If the local artifact is D
or a community quant without vendor data, treat it as a distinct model and remeasure.

> **Action:** record the full artifact name (HF card / Ollama tag / OpenRouter
> ID) somewhere in the repo before fixing thresholds.

### 1.2 "Qwen 3.6 35B" exists — ✅ CONFIRMED 2026-12-10: **35B-A3B** (dense 27B does not fit in VRAM)

> **Resolution (user, 2026-12-10): the local backup is `Qwen3.6-35B-A3B`** —
> the dense 27B sibling, despite being better in the vendor table, **does not fit in the
> available VRAM**. The analysis in §3 (MoE 35B/3B, quantized) is the one that applies.

`Qwen3.6-35B-A3B` is official (Alibaba/Qwen, Apr 15–16, 2026, Apache-2.0): hybrid MoE
35B/3B active, 262K native (~1.01M YaRN), multimodal, thinking default with no
soft-switch `/think` (new `preserve_thinking`). However the vendor table for the
**dense Qwen3.6-27B** (sibling, Apr 21, 2026) shows SWE-bench Verified **77.2** and
Terminal-Bench 2.0 **59.3** — above the 35B-A3B (73.4 / 51.5) and tied with Opus 4.5
on Terminal-Bench. Ollama exposes `qwen3.6:35b` = 35B-A3B (23GB). Confirming whether the
backup is 35B-A3B or dense 27B changes calibration (§3 assumes 35B-A3B).

Note: AA already marks the 3.6-35B-A3B as deprecated in favor of Qwen4-35B-A3B (Dec 2026).
Changing artifact requires remeasurement, not inheritance of thresholds.

### 1.3 Muse Ember 1.1 and MiniMax M3.1 Flash — real IDs, positioning different from what is claimed

- **Muse Ember 1.1:** `meta/muse-ember-1.1:free` on OpenRouter (canonical slug
  `meta/muse-ember-1.1-20261208`, 2026-12-08); also listed via Kilo
  (`Meta: Muse Ember 1.1`, free and paid). Meta **does not** compare it with Opus: it is
  explicitly the smallest model, **subagent under a larger planner** ("Muse Wonder
  plans, Muse Ember handles the volume"), comparing itself with Claude Haiku 5.5 and
  GPT-6 Luna. Params/architecture **not disclosed**. Free until 2026-12-15, then
  US$0.07/US$0.35 per 1M. Reasoning mandatory (minimal→max, default max).
- **MiniMax M3.1 Flash:** `minimax/minimax-m3.1-flash` (OpenRouter; also via Kilo
  `MiniMax: MiniMax M3.1 Flash`, efforts low→max). ~428B/23B active (vendor; HF
  shows 220B in the safetensors — open divergence), multimodal MoE 1M, 2026-10-19.
  "Flash" = efficiency tier; the flagship is **M4** (66B active/2.74T, AA 47,
  2026-12-03). Public comparisons are vs. **Opus 5**, not 4.8.

Availability in the catalogs was confirmed via `agent_manager_models` on
2026-12-10 (Ember 1.1 free/paid; M3.1 Flash with reasoning variants). Availability
≠ tier equivalence.

---

## 2. Nemotron 3.5 Super (principal) — candidate A: 3.5 Super VL 120B-A12B

### 2.1 Evidence

| Dimension | Data | Source/type |
|---|---|---|
| Coding (vendor BF16, reproducible NeMo Gym) | SWE-bench Verified **71.10** · Multilingual 67.72 · Pro 51.78 · Terminal-Bench 2.1 **60.67** · LiveCodeBench v6 **88.22** · GPQA-Diamond 89.52. NVFP4 ≈ BF16 (Δ ≤0.93pt) | NVIDIA card 2026-10-15 (vendor) |
| Comparators in the vendor's own table | Qwen3.8-Flash-Next SWE-V 78.7/TB 85.8 · GLM-5.3-Flash 79.1/82.7 · DeepSeek-V4-Flash 75.4/76.8 → A sits **−4 to −8 SWE-V, −22 to −25 TB** | Idem (vendor) |
| Independent (AA) | Intelligence Index **14** (median of the open 40–150B class = 5) · AA-LCR 69.0% · SciCode 47.8% · FrontierCode-AA 2.0 **6.1%** · TB 4.1 **0.0%** · hallucination (Omniscience) **30.0%** · 81.4K tok/task (verbose) | AA 2026-12-10 (**independent**) |
| Harness variance (proof of non-comparability) | 3 Super text: SWE-Bench 60.47 (OpenHands) / 59.20 (OpenCode) / **53.73 (Codex)** — same weights | 3 Super card (vendor) |
| Long context | RULER@1M **91.75** (strong synthetic retrieval) vs. AA-LCR 69.0% (real long reasoning, vs. 75–80 for the new comparators). No lost-in-the-middle instruction-adherence study found | Vendor + independent AA |
| Multi-step tool-use | tau2 retail 69.24/airline 76.50/telecom 73.19 (vendor), but **tau3 banking 18.88** (collapse; comparators 90–98 on telecom). BFCL: only Nano reports 53.8 (v4, vendor) | Vendor; AA tau3-banking 10.3% (B) |
| Instruction following | IFBench **70.86** (A) · 72.56 (B) · 81.7 (Ultra); Multi-Challenge 55.23 (B) — solid mid-tier, not frontier | Vendor |
| Reasoning/sampling | `enable_thinking` on/off + medium effort; reasoning+response share `max_tokens`; vendor prescribes **temp 1.0 / top_p 0.95** for all tasks | Card (vendor) |
| Local inference | BF16: 4×H100 or 2×GB200. **NVFP4 (QAT/distillation, not post-hoc): 1×DGX Spark, RTX PRO 6000, H200, 2×H100 or GB200**, quality ≈ BF16 by the vendor's measure. Bolt (C): **24GB IQ2**, TB2.1 50.98, AA-LCR 64–70 | HF cards (vendor) |
| Frontier (AA reference Dec 2026) | AA listings: Claude Fable 5/Opus 5/Sonnet 5 Index **65/59/55** vs. 14 (A) / 12 (Ultra) | AA sidebar (independent) |

Absences searched for and not found: HumanEval/MBPP for A/B; BFCL for A/B/Ultra;
self-review studies, quality of model-written tests, behavior on messy code;
needle/lost-in-the-middle for rule-file adherence.

### 2.2 Tier

**Strong, efficient open-weight model, one tier below the proprietary frontier.** Above the
median of its open class (AA 14 vs. median 5), good at single-shot generation
(LCB 88.2) and cost/throughput (12B active, NVFP4 on DGX Spark, ~US$0.51/task AA);
weak at long agentic execution on unseen harnesses (TB, FrontierCode, tau3-banking).

### 2.3 Directives for this model

| Directive | Verdict | Basis |
|---|---|---|
| Short constitution | **Keep short, tighten placement** | RULER 95+ coexists with AA-LCR 69 and IFBench ~71: a 1M window ≠ mid-prompt adherence. Keep it brief; **frame critical invariants at start+end and repeat them in the task prompt**; detail goes to tools, not prose |
| Deterministic gates (CRAP/mutation/coverage/dep) | **Keep thresholds, tighten enforcement** | Measured hallucination ~30% + extreme harness variance (SWE 53.7–60.5; TB 60.67→0.0 across versions). Gate = pinned tool running, never model attestation. Mutation is the key gate (the only one that catches model-written tautological tests) |
| Values-not-disciplines | **Relax discipline prose, not outcomes** | RL-trained model for tool/multi-step, verbose (81K tok/task): narrated discipline costs tokens with no measured benefit. State values, let gates verify; **do not** relax outcome thresholds |
| Human-reviewed acceptance | **Tighten** | IFBench 70.86/Multi-Challenge 55.23 ⇒ spec misreading is a realistic failure mode; no evidence on test-oracle quality. **Human/authorized acceptance frozen before** implementation; model tests are a supplement, never sole acceptance |
| Role separation | **Tighten** | No self-review data; same context = same blind spots + measured hallucination/drift. Separate reviewer with clean context, fed with **gate output (not the implementer's summary)**; implementer does not approve its own acceptance |
| Lost-in-the-middle / long rule-files | **Tighten** | Loading the whole repo (256K–1M retrieval is real), but treat *instruction adherence* as an effective problem ≤256K: slice rules by task, repeat gates at the end, verify mechanically |
| Anti-thrashing scope | **Tighten** | Weakest measured area (TB/FrontierCode/tau3). Small slices, human-defined seams, deterministic reproduction script before fix, hard loop/time budgets with escalation to a human |

**Nothing relaxes in:** gate thresholds, acceptance review, role separation.
The documented failure modes are exactly what they catch.

---

## 3. Qwen 3.6 35B (local backup) — Qwen3.6-35B-A3B

### 3.1 Evidence

| Dimension | Data | Source/type |
|---|---|---|
| Identity | 35B/3B active, hybrid MoE 256 experts (8 routed+1 shared), Gated DeltaNet+sparse attention, multimodal, 262K (~1.01M YaRN), thinking default, new `preserve_thinking`, Apache-2.0, Apr 15, 2026 | HF `Qwen/Qwen3.6-35B-A3B` (org) |
| Coding (vendor BF16, internal scaffold) | SWE-Verified **73.4** · Multilingual 67.2 · Pro **49.5** · LCB v6 80.4 · TB 2.0 51.5. Dense 27B sibling: 77.2/59.3 from the same vendor | Model cards (vendor) |
| Independent coding | AA: TB-Hard 34.8 · TB 2.1 44.9 · SciCode **36.6**. Local NVFP4 (2×5060 Ti, vLLM): SWE-Verified **65.0** thinking-on (~8pts below vendor, harness confounds). Aider polyglot for 3.6: **no independent entry** (ancestor Qwen3-32B: 40.0%, edit format = historical weak point) | Independent AA; community HF Discussion #80 |
| Tool-use | Vendor: TAU3 67.2 · MCPMark 37.0 · MCP-Atlas 62.8 · Tool Decathlon 26.9. **Independent AA: τ²-Telecom 95.3% vs. τ³-Banking 9.3%** (multi-step collapse off the rails). No independent BFCL for 3.6. Field: loops with wrong args, **long paths corrupted in the tool-call even with thinking naming them right**, bad-JSON vLLM+OpenCode even at FP16 | Vendor + AA + community HF #51/#40 |
| Instruction following | IFBench: vendor (3.5) 70.2 → **independent AA (3.6) 64.4**; local NVFP4: IFBench 56.1 vs. IFEval 86.7 → follows simple format, degrades on compound conditionals (= hallucinated compliance) | AA + community |
| Long context | Vendor **does not publish** RULER/LongBench for 3.6. AA-LCR **71.7%** (Opus 4.5: 77.3). Ancestor 30B-2507 RULER: 98@4K→82.5@256K→72.8@1M (monotonic decay). Vendor warns to keep ≥128K to preserve thinking — in tension with local VRAM | Independent AA; ancestor vendor |
| Local: VRAM | Weights+runtime: 3-bit 17GB · **4-bit 23GB** · 6-bit 30GB · 8-bit 38–39GB · BF16 70GB. In 24GB usable: Q4 with effective context ~32–64K, not 262K (hybrid KV cache ~20KB/token BF16 estimated from the config) | Unsloth (quant vendor); derived estimate |
| Local: quantization | MLX 27B proxy: KLD 8-bit 0.0028 → 4-bit 0.0227 (8×) → 3-bit 0.0734 with PPL almost unmoved (**perplexity hides drift**). NVFP4 35B ≈ BF16 on knowledge (MMLU-Pro/GPQA). **Degrades first:** exact long paths/args, conditional IF, long multi-step — precisely faithful copying and state tracking | Unsloth (third party) |
| Speed | AA API ~104 tok/s + TTFT 32.2s (long thinking); local NVFP4 210 tok/s aggregated (2×5060 Ti); MTP/spec ≈1.15–1.25× | AA + community |
| Known failures | XML tool-call format drift (`qwen3_coder`), `</think>` prefill bug, repetition without `presence_penalty` (raising the penalty may leak language), greedy degrades, CUDA 13.2 gibberish. Test quality / messy-code: **no direct study**; vendor NL2Repo 29.4 (weak spec→repo vs. Opus 43.2) | HF (community) + vendor |
| Gaps vs. Opus 4.5 (vendor) | SWE-Verified −7.5 · SWE-Pro −7.6 · TB2 −7.8 · SkillsBench −16.6 (largest agentic gap) · NL2Repo −13.8. The 2026 frontier is already beyond 4.5 ⇒ real distance **larger** | Vendor (vs. competitor) |

### 3.2 Tier

**High Tier-2 open-weight — credible backup for bounded tasks with gates;
not a drop-in substitute** on long-horizon, spec→repo or stateful multi-step tasks.

### 3.3 Directives for this model

| Directive | As local coder | As local reviewer | Basis |
|---|---|---|---|
| Short constitution | **Keep + tighten layout:** short, top of the system prompt, **repeat critical gates at the end** (sandwich) | Keep, ultra-short checklist | Independent IFBench 64.4 |
| Deterministic gates | **Tighten to the maximum:** sole truth; self-report does not count | Keep: reviewer proposes, gate decides | Hallucinated compliance; τ³ 9.3 vs. vendor 67.2 |
| Values-not-disciplines recalibration | **Relax absolute thresholds, tighten trend:** a frontier threshold on a backup that never passes teaches evasion → use "no regression on the diff + mutation only on touched lines" | Relax for subjective; keep hard for deterministic | Local SWE 65 vs. vendor 73 |
| Human-reviewed acceptance | **Tighten:** spec→repo is the weak link (NL2Repo 29.4); human approves acceptance first | Keep: local reviewer does not approve acceptance alone | Reviewer weaker than a frontier author |
| Separated author/reviewer roles | **Tighten:** separate contexts, **no shared `preserve_thinking`** (anchor = self-justification) | Keep with ceiling: format/deps/style yes; subtle correctness no (SciCode 36.6) | Same-context self-review amplifies hallucinated compliance |
| Disposable specs | Keep for working specs; **do NOT relax for acceptance** (acceptance criteria are not disposable) | Keep: judge against acceptance, not against a stale spec | Avoids an old anchor without losing the contract |
| Guard context window (local) | **Tighten with local numbers:** tasks in ~32–64K effective (Q4/24GB), handoff with explicit summary, output ceiling for thinking, short relative paths + shallow schemas (quant bites long copying first) | Same | Nominal 262K collides with the vendor's ≥128K warning and with VRAM |

**Self-review:** relax the *confidence*, tighten the *protocol*. Self-review only counts as a
checklist generator; each confirmed item requires a gate-output citation, never
"I reviewed it and it is correct". As a reviewer of a stronger author, use it as a cheap second
opinion on format/consistency, with arbitration by gates+human on disputed items.

---

## 4. Muse Ember 1.1 — claim "≥ Opus 4.8" **not sustained**

### 4.1 Evidence

| Dimension | Data | Source/type |
|---|---|---|
| Positioning (vendor) | Smallest model in the line; a larger planner plans, Ember executes volume; official comparators: Haiku 5.5 and GPT-6 Luna (cheap tier). Free until 2026-12-15, then US$0.07/US$0.35·1M; 1M ctx/512K out; params not disclosed | Meta blog 2026-12-08 (vendor) |
| General intelligence | AA Intelligence Index **41** (v5.0.2, max effort) vs. Haiku 5.5 37 below; Wonder Full 50, Opus 5.5 59, Fable 5.2 65 above; ~US$0.077/task. ~70× cheaper/token than Opus 4.8 (US$5/$25) | AA + Meta (independent/vendor) |
| Mergeable coding | FrontierCode 2.0.1 **29.7 < Haiku 5.5 34.9** — on real mergeable repo-scale work, behind even Claude's cheap tier. Coding Agent Index 46 (old index version; do not compare with v2.0 Opus 5.5=61.7) | Meta/AA (vendor/independent) |
| Agentic (as designed) | TB 4.1-AA 54.0 · AutomationBench-AA 42.2 (Meta) · Agents' Last Exam 66.4 · Agent Arena 1.125 Elo (rank 27/75, independent, Dec 9) — projected strength: high-volume subagent | Vendor + independent arena |
| Hallucination | AA Omniscience: hallucination **17.4% → 24.2%** on 1.1; accuracy 25.0% (lowest in the band); non-hallucination 75.83% | AA (independent) |
| Classic reasoning suites | **No** public SWE-bench Verified/GPQA/AIME/LiveCodeBench from any source; no IFBench; no lost-in-the-middle/position-in-context 100K+ data; no honesty/self-review metric | Absence searched for 2026-12-10 |
| Verbosity/choices | 95.9K tok/task AA ("somewhat verbose"); mandatory reasoning (no off, effort floor only) | AA (independent) |
| Ref. Opus 4.8 (Anthropic vendor) | SWE-bench Verified **88.6%** · SWE-Pro 69.2% · GPQA 93.6% · TB2.1 74.6% · headline "4× less likely to let flaws in its own code pass unnoticed" | Anthropic 2026-05-28 (vendor) |

⚠️ Open inconsistency: AA FAQ lists AutomationBench-AA 71.6% for Ember 1.1 vs.
42.2% in the Meta table (AA v5.0.2 source) — version churn; treat AA
AutomationBench values as unstable. TB varies >10pts by harness on any model.

### 4.2 Judgment

Ember 1.1 is an **excellent cheap subagent** (AA 41 at US$0.07/$0.35) — a different claim
from "Opus level". Meta never claims Opus parity; its own
FrontierCode sits behind Haiku. Using it as **sole planner+executor+reviewer**
contradicts the vendor design.

## 5. MiniMax M3.1 Flash — narrow parity, not "≥ Opus 4.8"

### 5.1 Evidence

| Dimension | Data | Source/type |
|---|---|---|
| Identity | ~428B/23B active (vendor), multimodal MoE 1M, mandatory reasoning default **max**, US$0.15/$0.60·1M. The line's flagship is M4 (AA 47), not Flash | MiniMax blog 2026-10-19; OpenRouter |
| General intelligence | AA Intelligence Index **29**; 138K tok/task; 17.9 min/task; TTFT 44.8s | AA (independent) |
| vs. Opus 5 (HF vendor table) | DeepSWE 73.7 vs. 74.0 (≈) · AutomationBench 62.8 vs. 50.3 (above) · LOCA-256K 60.3 vs. 53.7 (above) — **but** TB 4.0 **38.1 vs. 51.8** · NL2Repo **61.2 vs. 75.3** · SWE-Refactor **23.0 vs. 31.0** · HLE **43.4 vs. 55.6**. BankerToolBench judged by M2.7 itself (`*` vendor-submitted) | HF MiniMaxAI (vendor) |
| Independent AA (components) | SciCode 53.4% (≈ Opus 4.8 54.4) · AA-LCR 79.7% (≈ 77.7 of 4.8) — the only same-era parities vs. 4.8. But FrontierCode-AA 2.0 **20.8%** · TB 4.1-AA 25.8% · TB-Science **3.3%** | AA 2026-12-10 (independent) |
| Hallucination/abstention | AA Omniscience **non-hallucination 6.31%** (answers instead of abstaining); Transparency 31st percentile (weak uncertainty self-signaling) | AA (independent) |
| Thrashing at max effort | Independent hands-on (1 Python task ×3 runs, 32 hidden tests): low effort = 48s/17 steps, 96/96; **default max = 9.5 min/61 steps with a no-progress loop in all 3 runs**. Tool-call error rate 3.16% in the stealth period | AtomicAgent 2026-10-20/23 (independent, N=1) |
| Classic suites | **No** public SWE-bench Verified/Pro/GPQA/AIME/LiveCodeBench/IFBench; no self-review metric; no lost-in-the-middle | Absence searched for |
| Ref. Opus 4.8 (AA components) | GPQA 92.0% · IFBench 62.2% · SciCode 54.4% · AA-LCR 77.7% · GDP.pdf 22.8% · TB2.1 84.6% (AA harness ≠ Anthropic 74.6) | AA (independent) |

Pattern: closes gaps on bounded test-passing tasks; falls behind on open
repo-scale / spec-driven / refactor work.

### 5.2 Judgment

Credible low-cost agentic worker with genuine parity on narrow benchmarks
— **not** "at least Opus 4.8" as a general claim. No same-table data
vs. 4.8; the vs. Opus 5 data already falsify repo-scale parity.

---

## 6. Consolidated matrix — Uncle Bob directives × model

Legend: **M** keep · **A** tighten vs. the frontier regime · **R** relax ·
**✕** do not transfer the frontier relaxation. Frontier column = the Sep 2026 regime
described in `docs/references/uncle-bob-ai-agent-directives.md` §3–§4.

| Directive | Frontier (Uncle Bob Sep 2026 ref.) | Nemotron 3.5 Super VL | Qwen 3.6-35B local | Muse Ember 1.1 | MiniMax M3.1 Flash |
|---|---|---|---|---|---|
| Short constitution (no long prose); critical items start+end | M (short) | M+A placement | M+A sandwich | M+A (no IF data; do not assume) | M+A (no published IFBench) |
| Deterministic gates CRAP/mutation/coverage/dep, run by pinned tool | M | **M+A enforcement** | **M+A maximum** | **M+A** | **M+A** |
| CRAP threshold (human 4 → agent 6 → frontier 12) | R up to 12 proposed | ✕ ceiling ≤6, only behind other gates | R to "no regression on the diff", ✕ 12 | ✕ ≤6 max | ✕ ≤6 max |
| Relaxed small functions (agent memory) | R | ✕ keep size discipline (cheap, model-independent) | ✕ keep | ✕ keep (FrontierCode behind Haiku) | ✕ keep (SWE-Refactor −8 vs. Opus 5) |
| Human-reviewed Gherkin/QA acceptance, frozen beforehand | M | **A** (human writes/approves; model is not sole acceptance) | **A** (weak spec→repo) | **A** (24.2% hallucination) | **A** (6.31% non-hallucination) |
| Author≠reviewer separation, clean context, reviewer sees gate output | M (swarm; personal: no reviewer) | **A** mandatory | **A** mandatory, no shared `preserve_thinking` | **A** (and Ember as worker, not planner) | **A** mandatory |
| Disposable working specs | R (ephemeral) | M/R for work; durable acceptance | M work; durable acceptance | M work; durable acceptance | M work; durable acceptance |
| "Do not read the code" (blind trust) | R proposed for frontier | ✕ sampled reading + gates | ✕ same | ✕ same | ✕ same |
| Multi-agent harness → single-agent dialogue | R proposed for frontier | ✕ keep separate harness/role | ✕ keep (bounded backup) | ✕ **invert**: planner→Ember worker harness is the vendor design | ✕/partial: single only bounded at low/medium effort; default max needs an external brake |
| Guard context window | M | A (≤256K effective adherence, not nominal 1M) | A (32–64K effective Q4/24GB) | M (real 1M; no long-adherence data) | M+A (effort caps so loops do not eat the budget) |
| Loop/time/steps budgets + thrashing detection | Implicit | **A explicit** | **A explicit** | A (verbose 96K tok/task) | **A explicit** (loops at max in all 3 runs) |
| Human responsibility/sign-off | M always | M always | M always | M always | M always |

### Reading the matrix

- **The frontier column is not transferable by marketing analogy.** Its relaxations
  were calibrated on models it observed "outgrowing" the constraints
  (Grok/Claude/Codex-class, 45-min senior-level dialogue). None of the four
  target models has that public evidence; two (Ember/MiniMax) have contrary
  evidence on direct proxies (FrontierCode, SWE-Refactor, NL2Repo, hallucination).
- **What relaxes for everyone:** prose process ceremony. State values,
  let gates verify outcomes — that is cheap and does not depend on tier.
- **What tightens for everyone:** everything that is enforcement/without-another-witness (pinned
  gates, frozen human acceptance, clean reviewer seeing raw evidence, budgets).

## 7. Recommended use by model (in this project)

- **Nemotron 3.5 Super (principal after the free window):** coder with human-frozen acceptance,
  pinned gates (CRAP/mutation/dep-check) as the only truth, separate reviewer
  with clean context fed by gate output. Pin harness+versions (SWE variance
  53.7–60.5/TB 60→0 is a real operational risk). Medium effort for routine work is a plausible
  vendor cost/latency trade-off — validate it in this repo itself (§8) before
  overriding the default temp 1.0.
- **Qwen 3.6-35B-A3B (local backup):** sliced tasks fitting the local effective
  context, short relative paths, `preserve_thinking` off between author/reviewer,
  thresholds via "no regression on the touched diff". Reviewer role: cheap second opinion
  on format/consistency, never a gate for subtle correctness. Confirm whether the
  artifact is 35B-A3B or dense 27B before reusing numbers.
- **Muse Ember 1.1 (free window — current routing): principal and workers in
  everything.** User decision (2026-12-10): the *free* offer delivers higher TPS than
  Nemotron (premise recorded, to be revalidated against real rate limits). Conscious divergence
  from the vendor design (§4): the planner is also Ember, **but** author≠reviewer
  still holds — review by a distinct clean invocation fed by gate output,
  frozen acceptance and human sign-off intact (ADR 0005 items 2–4).
  24.2% hallucination ⇒ acceptance and gates remain human/deterministic.
  Window/Kilo: available free/paid in the catalog. Post-window: §10.4 or Nemotron/Qwen.
- **MiniMax M3.1 Flash (optional):** bounded tool tasks at **low/medium effort**
  (default max = measured loops), with external caps on steps/time. Do not assign broad
  spec→repo or refactor work as a single task without intermediate human acceptance.

## 8. Protocol to falsify/validate claims in this repo itself

Public benchmarks do not certify *this* repo (variance >10pts by harness).
Before relaxing any gate for any model above:

1. **Same-harness, same-repo A/B:** same scaffold/version, same effort, real tasks
   of this project (see `docs/plans/04-benchmark-evaluation.md`,
   `09-test-plan.md`); 30–60 min of own tasks beats a leaderboard.
2. **Metrics that matter here:** mutation score of *model-generated* tests;
   false-"done" rate (declares ready with a failing test); cost per
   mergeable change (not per token); loop/tool-error rate; adherence to an invariant planted
   at the start/end of a long constitution (local lost-in-the-middle test).
3. **Relaxation criterion:** relax a threshold (e.g. CRAP) only if, in the local A/B,
   the smaller model with the relaxed threshold ties the strict regime on mergeability
   **and** with no increase in surviving mutants/escaped defects. Absence of a
   public honesty/self-review metric (Ember/MiniMax) counts as evidence
   against relaxation, not as neutral.
4. **Head-to-head that would be missing for "Opus level"** (Ember/MiniMax): SWE-bench
   Verified/Pro or DeepSWE/FrontierCode vs. Opus 4.8, same harness/effort,
   gap ≤~5pts — nonexistent today for Ember; for MiniMax it exists only vs. Opus 5 and already
   falsifies repo-scale parity (NL2Repo/SWE-Refactor/TB).

## 9. Decisions — confirmed 2026-12-10

- [x] Nemotron artifact: **3.5 Super VL** (`NVIDIA-Nemotron-3.5-Super-VL-120B-A12B`, candidate A) — §1.1, §2.
- [x] Qwen artifact: **3.6-35B-A3B** (dense 27B excluded: does not fit in VRAM) — §1.2, §3.
- [x] Muse Ember 1.1: **~1-week free window** covers this project (user statement, 2026-12-10); afterwards, paid models of the MiniMax tier (§10) or local Nemotron/Qwen. ⚠️ The public source (Meta) indicated free until **2026-12-15** — confirm the expiration date in the catalog before planning tasks dependent on it.
- [x] Paid successors in the MiniMax Flash tier: ranked in §10 (DeepSeek V4.1 Flash-1017 / GLM-5.3-Flash / Qwen3.8-Flash / Haiku 5.5 / incumbent MiniMax M3.1 Flash).
- [ ] Run the §8 protocol (local A/B) before any CRAP/small-functions/harness relaxation. — **Remains open by design**: gate prior to any threshold relaxation (review only in phase 5 of plan 12), not a reading backlog item.
- [x] Roles in the Ember window: **Ember 1.1 = principal + workers** during the free window (user decision, 2026-12-10; ADR 0005 items 4 and 7). Author≠reviewer maintained via distinct clean invocations + gates; an Ember planner does not relax human acceptance/sign-off.

## 10. Paid tier after the Ember window — candidates at the MiniMax M3.1 Flash price (and below)

> Survey 2026-12-10 (OpenRouter API + AA + vendor cards). Verified baseline:
> **MiniMax M3.1 Flash = US$0.15/$0.60 per 1M** (in/out), 1M ctx, AA Index 29,
> AA US$0.49/task, 138K output tok/task.
>
> **Operational bar for "Opus level"** (Opus 4.8 reference: SWE-V 88.6 vendor; AA GPQA
> 92.0 · AA-LCR 77.7 · SciCode 54.4 · TB2.1 84.6 · τ³-Banking 34.2):
> MEETS = ≥90% of Opus on those components + SWE-V ≥85. CLOSE =
> frontier-adjacent (GPQA ≥90, AA-LCR ≥77, SciCode ≥50, TB2.1 ≥78 harness-comparable).
>
> **Honest answer: no model in this tier MEETS the bar.** Four reach CLOSE
> (three open flash + Haiku 5.5). AA indices across versions (v4.1 → v5.0.2) **are not
> comparable** — only within-v5 comparisons count below.

### 10.1 Open-weight flash (cheaply hosted)

| Model (OpenRouter ID) | Price in/out ·1M | AA Index v5 | Coding (highlight) | Verdict |
|---|---|---|---|---|
| **DeepSeek V4.1 Flash-1017** `deepseek/deepseek-v4.1-flash-1017` | **US$0.045/$0.25** (3.3×/2.4× cheaper than MiniMax) | **32** | Vendor DeepSWE 77.0 (≥ Opus 5 in the same table) · AA SciCode 55.9 (>Opus 4.8 54.4) · AA TB4.1 32.3 | **CLOSE** — best raw value. Gap: **GPQA absent** in every source; AA non-hallucination 35.9% (weak) |
| **GLM-5.3-Flash** `z-ai/glm-5.3-flash` | US$0.105/$0.34 | 28 | SWE-V 79.1 (NVIDIA/Nemo Gym run, best in tier) · AA TB2.1 **84.3** (= Opus 4.8) · AA τ³-Banking **47.2** (> Opus 34.2) · non-hallucination **61.65%** (best in tier) | **CLOSE** — the only one with SWE-V/TB independently corroborated at Opus parity; slower (37.9 min/task AA) and low FrontierCode-AA (17.2) |
| **Qwen3.8-Flash** `qwen/qwen3.8-flash` (Flash-Next weights) | US$0.113/$0.382 | 28 | AA TB2.1 **86.1** (best in tier, >Opus) · AA GPQA 92.3 · Vendor SWE-Pro 62.5 (vendor DeepSWE "best-of-2-harnesses" — inflates comparability) | **CLOSE** — caution: **Qwen Community** license (commercial restrictions), not Apache/MIT; highest input consumption (27.2M tok/task AA) |
| DeepSeek V4.1 Flash `deepseek/deepseek-v4.1-flash` | US$0.12/$0.48 | — (superseded) | Vendor TB2.1 90.6 · AA AA-LCR 84.0 (best in tier) | CLOSE, but dominated by the 1017 above |
| **MiniMax M3.1 Flash (incumbent)** `minimax/minimax-m3.1-flash` | US$0.15/$0.60 | 29 | Vendor DeepSWE 73.7 · AutomationBench-AA 72.5 (best in tier) · **non-hallucination 6.31%** ⚠️ | **CLOSE on capability, BELOW on reliability** — hallucination is the decisive risk for an unsupervised agent |

Excluded on price/evidence: Kimi K2.x (no Flash variant ≤ tier; cheapest is
~3–4× the MiniMax price and TB4.1-AA ≈0–1%); non-Flash MiniMax M3 (AA 19, TB4.1 2%);
GLM-4.7-Flash and Qwen3-Coder-Next (previous generation, weak on AA); hosted Qwen3.6/3.7-Flash
and Qwen3-Coder-Flash (no official weights/AA — insufficient evidence).

### 10.2 Cheap proprietaries

| Model | Price in/out ·1M | AA Index | Coding (highlight) | Verdict |
|---|---|---|---|---|
| **Claude Haiku 5.5** `anthropic/claude-haiku-5.5` | **US$0.10/$0.50 up to 100K prompt tok; US$0.50/$2.50 above** ⚠️ | **37** (max) · US$0.41/task AA | SciCode 55.0 · AA-LCR 82.7 (>Opus) · TB4.1 33.3 · FrontierCode-AA 34.9; **no published SWE-V**; verbose at max (226K tok/task; at high: 88K, Index 30) | **CLOSE** — closest overall and the only one beating MiniMax on Index at a cheaper list price; price trap: a long session crosses 100K and reprices ~4× |
| GPT-5.4 nano `openai/gpt-5.4-nano` | US$0.20/$1.25 | not published | Vendor SWE-Pro 52.4 · AA IFBench 75.9 (>Opus) · TB4.1 0.5 | CLOSE/BELOW — best OpenAI value; effective cost not verifiable (AA has no $/task) |
| GPT-5.4 mini `openai/gpt-5.4-mini` | US$0.75/$4.50 (5×/7.5×) | not published | SWE-Pro 54.4 · Vendor TB2.0 60.0, AA TB4.1 2.0 | CLOSE on reasoning, BELOW on agentic; price kills the value |
| Gemini 3 Flash Preview | US$0.50/$3.00 (above tier) | not published | LCB 90.8 · GPQA 89.8 · IFBench 78.0 (AA) — strong exams | BELOW for coding agent: no agentic proof (SWE/TB4.x/FrontierCode) and above price |
| Gemini 3.5 Flash-Lite | US$0.30/$2.50 | 12 | FrontierCode 6.0 · TB4.1 1.0 · concise (30K tok/task) | BELOW — cheap tokens, weak agent |
| Grok 4.3 | US$1.25/$2.50 (8×) | not published | GPQA 90.1 · IFBench 81.3 (AA) · TB4.1 0.0 | BELOW — no "Fast/Code Fast" tier in the Dec 2026 catalog |

Edge: Mistral Small 4 (US$0.15/$0.60, open Apache-2.0 weights) — no AA page nor
SWE/TB numbers; **not rankable** on evidence. Muse Ember 1.1 post-free
(US$0.07/$0.35, AA 41) remains competitive in this tier as a worker (§4) — its
limitation is one of role (subagent), not price.

### 10.3 List price ≠ effective cost (token consumption)

- AA $/task (AA base, with cache): MiniMax M3.1F **US$0.49** < Qwen3.8F US$0.57 <
  GLM-5.3F US$0.58 < DS1017 US$0.60. **Rough pre-cache estimate** (AA input
  16–31M tok/task dominates): DS1017 ≈US$1.41/task < GLM ≈US$1.74 < Qwen ≈US$3.13 ≈
  MiniMax ≈US$3.16. With prompt caching (all advertise 80–98% off),
  **cache-hit rate — not list price — is the decisive variable**.
- Haiku 5.5: low AA cost hides (a) verbosity at max effort and (b) automatic
  repricing above 100K prompt. In long coding-agent sessions, budget at the US$0.50/$2.50 tier.
- GPT-5.4 mini/nano: AA publishes neither $/task nor tok/task — effective cost **not verifiable**; do not trust list-price math.

### 10.4 Paid-tier recommendation (post Ember window)

1. **DeepSeek V4.1 Flash-1017** — value default: cheapest on the list, AA 32,
   DeepSWE/SciCode at Opus level in its class. Requires gates (35.9% non-hallucination).
2. **GLM-5.3-Flash** — when reliability outweighs speed: best
   independent corroboration (SWE-V 79.1/TB2.1 84.3) and lowest hallucination in the tier.
3. **Haiku 5.5 (high effort)** — proprietary alternative if prompts stay ≤100K
   or if the budget absorbs the high tier; at high it keeps Index 30 with 88K tok/task.
4. **MiniMax M3.1 Flash (incumbent)** — competitive and already known, but its
   6.31% non-hallucination disqualifies it as an unsupervised agent; keep only
   under gates+human acceptance (regime already locked in ADR 0005).
5. Qwen3.8-Flash only if the Community license is acceptable for the use.

Local availability confirmed (catalog `agent_manager_models`, 2026-12-10):
DeepSeek V4.1 Flash-1017 (Kilo+OpenRouter), GLM-5.3-Flash (Kilo+OpenRouter),
Qwen3.8-Flash (Kilo+OpenRouter), Haiku 5.5 (Kilo+OpenRouter), MiniMax M3.1 Flash,
Muse Ember 1.1 (free+paid). No inclusion above implies gate relaxation:
"CLOSE" is a capability verdict, not one of unsupervised trust.

---

## Sources (selection, with type)

- NVIDIA cards: Nemotron-3.5-Super-VL-120B-A12B (BF16/NVFP4) 2026-10-15; Nemotron-3-Super-120B-A12B 2026-03-11; Nemotron-3-Ultra-550B-A55B 2026-06-04; Nemotron-3.5-Bolt-74B-A9B-24GB; Llama-3.3-Nemotron-Super-49B-v1.5 — https://huggingface.co/nvidia (vendor)
- Artificial Analysis (independent, accessed 2026-12-10): pages for Nemotron-3.5-Super-VL, 3-Super, 3-Ultra, Bolt, Qwen3.6-35B-A3B, Muse Ember 1.1, MiniMax-M3.1-Flash, Claude Opus 4.5/4.8 — indices v5.0.2, components AA-LCR/IFBench/SciCode/TB/Omniscience
- Qwen: model cards Qwen3.6-35B-A3B / Qwen3.6-27B (vendor); Unsloth quantization guides (third party); HF Discussions #40/#51/#80 (community)
- Meta: https://research.meta.ai/blog/muse-ember-1-1 (2026-12-08, vendor); https://research.meta.ai/blog/muse-ember (1.0)
- MiniMax: https://www.minimax.io/blog/minimax-m31f (2026-10-19, vendor); https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash (table vs. Opus 5, vendor); AtomicAgent hands-on 2026-10-20/23 (independent, N=1)
- Anthropic: https://www.anthropic.com/news/claude-opus-4-8 (2026-05-28, vendor, Opus 4.8 reference)
- OpenRouter API `https://openrouter.ai/api/v1/models` + catalog `agent_manager_models` (platform, 2026-12-10) — IDs, contexts, prices, efforts
- Uncle Bob: `docs/references/uncle-bob-ai-agent-directives.md` (complete evidence table)
- §10 paid tier: OpenRouter API (prices/catalog, accessed 2026-12-10); AA pages for DeepSeek-V4.1-Flash-1017, GLM-5.3-Flash, Qwen3.8-Flash-Next, Claude-Haiku-5.5, GPT-5.4-mini/nano, Gemini-3-Flash/3.5-Flash-Lite, Grok-4.3 (independent); HF vendor cards DeepSeek/GLM/Qwen/MiniMax + NVIDIA NeMo Gym table on the Nemotron-3.5-Super-VL card (competing vendor); Anthropic/OpenAI/Google newsrooms (vendor, prices/features)
