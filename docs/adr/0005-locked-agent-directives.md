# ADR 0005 — Locked agent directives (short constitution + deterministic gates)

**Status:** Accepted (2026-12-10)
**Context:** The survey in `docs/references/uncle-bob-ai-agent-directives.md`
(long tokens/prose lose force; only values transfer, disciplines do not) and the
per-model matrix in `docs/plans/11-directives-by-model.md` show that **none** of the models
in use — Nemotron 3.5 Super VL (principal outside the free window), Qwen3.6-35B-A3B
(local backup; the dense 27B does not fit in VRAM), Muse Ember 1.1 (free window:
principal+workers during the window — see item 7), nor MiniMax's paid tier
at full-Opus level) sustains Uncle Bob's frontier relaxations of Sep/2026
(CRAP 12, large functions, "do not read the code", single-agent harness). The repo
(ADR 0004: `apps/seller-api`, `apps/buyer-api`, `apps/web`, `infra/`,
`packages/shared-python`, `packages/sim-data` monorepo) needs remodeling without loosening values.
**Decision:**
1. **Short, enforced constitution, never long prose.** `AGENTS.md` is the constitution:
   invariants at the beginning and repeated at the end; detail lives in tools/gates.
2. **Pinned deterministic gates are the only truth:** behavior tests
   + mutation testing + coverage + CRAP < 10 (ceiling, **not** 12) + dependency-direction/import
   checks. Harness/tool versions pinned; a failing gate
   loops back to the coder — a model summary never replaces gate output.
3. **Frozen human acceptance before coding:** Gherkin/QA criteria approved by a
   human before implementation; tests written by the model are a supplement
   (obliged to kill mutants), never the sole acceptance.
4. **Separate roles with clean context:** author ≠ reviewer (distinct prompt/worktree/context);
   the reviewer receives **gate output**, not the author's summary; the coder does not
   self-certify. During the free window Ember 1.1 may plan and
   execute (principal+workers, item 7), but never accumulates author+reviewer in the same
   invocation/context: review requires a distinct clean invocation fed by
   gate output — routing does not relax items 2–3.
5. **Values-not-disciplines per model:** only process ceremony in
   prose is relaxed; outcome thresholds follow the per-model matrix in plan 11 §6.
   Any threshold relaxation requires a green local A/B (plan 11 §8) + a new ADR.
6. **Explicit context and budgets:** sliced tasks (local Qwen: ~32–64K effective
   in Q4/24GB; Nemotron: adherence treated as ≤256K effective), explicit summary between
   sessions, hard loop/time/step caps with escalation to a human.
7. **Models and routing (revised 2026-12-10):** during the free window,
   **Muse Ember 1.1 = principal and workers in everything** (user's rationale: the
   *free* offer delivers higher TPS than Nemotron — registered premise, to be
   revalidated against real rate limits); once the window is exhausted, principal =
   Nemotron 3.5 Super VL, local backup = Qwen3.6-35B-A3B, and paid tier in the order
   of plan 11 §10.4 (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 at
   high effort → MiniMax M3.1 Flash only under gates+frozen human acceptance).
   Effective cost is governed by *cache-hit*, not only list price (plan 11 §10.3).
**Consequences:**
- Remodeling follows the gated phases of plan 12
  (`docs/plans/12-directives-remodeling.md`); no phase advances with a failing gate.
- Responsibility/sign-off remains human in all phases; no model in this
  repo gains unsupervised trust ("sample-based review" + gates).
- Relaxing any of items 1–7 requires A/B evidence in this repo itself and a successor ADR —
  isolated public benchmarks do not authorize relaxation.
