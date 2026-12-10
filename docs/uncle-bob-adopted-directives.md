# Adopted directives — what we took from Uncle Bob and why

> Readable version (for evaluators and future colleagues) of this repo's working
> rules with AI agents. The formal decision is in
> [`docs/adr/0005-locked-agent-directives.md`](adr/0005-locked-agent-directives.md);
> the full evidence, with citations and dates, in
> [`docs/references/uncle-bob-ai-agent-directives.md`](references/uncle-bob-ai-agent-directives.md);
> the per-model analysis in [`docs/plans/11-directives-by-model.md`](plans/11-directives-by-model.md).

## In one sentence

> We work with agents under a **short constitution** (this `AGENTS.md`) **plus
> automatic gates the agent cannot get around**: tests that must prove they
> catch defects (*mutation testing*), human-approved acceptance criteria
> **before** coding, and review by someone who did **not** write the code,
> looking at gate output — not at the coder's summary.

## Where it came from

Robert C. Martin, "Uncle Bob" (author of *Clean Code*), rebuilt his own
workflow around coding agents over the course of 2026 and published the
method in posts, in the [`ub-mode`](https://github.com/unclebob/ub-mode)
repository, in [`swarm-forge`](https://github.com/unclebob/swarm-forge), and in interviews
(e.g. [Aviator, Sep 2026](https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code)).
Instead of copying the entire method, we read the primary sources, checked what
holds for the models we actually use here (Nemotron, local Qwen, Ember,
cheap paid tier) and locked only the points that hold up on them. The evidence
table, with links and dates, is in the reference above.

## Exact points we adopted

### 1. Short constitution, tool enforcement — not a long prompt

**What he says:** long rule files become "guidelines" that the model
follows when convenient; he trimmed the prompt to the minimum and moved
enforcement to deterministic tools running in a loop (CRAP, duplication, mutation) until the
code passes — his `ub-mode` is exactly that.

**How we apply it here:** our `AGENTS.md` is short on purpose (invariants at the
start and repeated at the end). Every rule that can be automated becomes a
pinned gate (plan 12, phase 1). If a rule exists only in prose, it does not count.

### 2. Values transfer, disciplines do not

**What he says:** imposing the human ritual on an agent (e.g. TDD's
minute-by-minute cycle) is a mistake; imposing the *values* behind it is not. The thresholds
need to be recalibrated for the worker (his example: more tolerant CRAP
for agents, who have larger short-term memory than we do).

**How we apply it here:** we locked the *outcomes* (tests that kill mutants,
no duplication, dependencies in the right direction) and dispensed with ceremony in
prose. Numeric threshold per model follows the plan 11 matrix — and only changes with
an A/B test in this repo itself + a new ADR, never by analogy with another model.

### 3. Tests must prove they work (mutation testing)

**What he says:** test coverage only tells you what was *executed*, not what
was *tested*. Mutation testing deliberately modifies the code and requires the
tests to break; a surviving mutant = a weak test.

**How we apply it here:** a test written by an agent is a supplement, not acceptance.
It only counts if it kills mutants. "It passed the tests" without mutation is weak evidence
and closes no phase (plan 12).

### 4. Human acceptance before code (the human reviews intent, not every line)

**What he says:** he does not read agents' code — that would be the bottleneck that nullifies
the gain — but personally reviews the acceptance criteria (Gherkin) and
QA scripts, with rigor proportional to criticality, plus periodic manual
testing. The human lever moved up one level: from the line of code to the
meaning of "correct".

**How we apply it here:** before implementing, a human approves/freezes the
Gherkin/QA criteria (plan 12, phase 2). It is that layer we review line by
line; the code is covered by gates + review (§6 below).

### 5. Clean Architecture continues — and module design is human

**What he says:** *Clean Code/Clean Architecture* principles did not change
with agents (dependencies pointing inward, I/O at the edges, one
responsibility per module). What he still does by hand is split the system into
modules; agents fill in the pieces inside boundaries already decided.

**How we apply it here:** we respect the ADR 0004 contracts
(`shared-python` as the foundation; `seller` and `buyer` depending on it, never the
reverse) with automatic import/dependency checks. No letting the
agent invent the architecture mid-task.

### 6. Whoever writes does not certify (author ≠ reviewer, clean context)

**What he says:** in `swarm-forge`, each stage (coding, cleaning, architecting,
hardening with mutation, final QA) is a separate agent, with its own prompt and
scope — the coder is even forbidden from running the checks that judge it.

**How we apply it here:** author and reviewer are distinct invocations/contexts; the
reviewer receives **gate output and the diff**, never the coder's summary
(an author's summary masks exactly the blind spots to be detected). The final sign-off
is always human: an agent is not responsible for what it delivers.

### 7. Clean code is agent speed, not aesthetics

**What he says:** he saw agents get lost in their own messy code —
changing one thing, breaking another, without resolving — until he had to untangle it
by hand. That is why he limits size/complexity/coverage *beforehand*.

**How we apply it here:** complexity ceilings (CRAP < 10), no duplication,
dead code out. It is not style rigor: it is what keeps the agent productive
in subsequent rounds.

### 8. Context is a scarce resource; working spec is disposable, acceptance is not

**What he says:** rules buried in the middle of a long context window
lose force ("lost in the middle"); narrow tasks, small contexts, and
disposable agents work better. And giant plans written up front
repeat the waterfall mistake: he keeps ephemeral working specs.

**How we apply it here:** sliced tasks, handoff with an explicit summary between
sessions, and hard loop/time/step budgets. A working spec can be
rewritten; an acceptance criterion (§4) cannot — it is the frozen contract.

## What we deliberately did NOT adopt (yet) — and why

In Sep 2026, with frontier models, Uncle Bob relaxed: CRAP up to 12,
larger functions, "don't read the code", and retired the multi-agent harness for
dialogue with a single agent. **We do not transfer those relaxations** because
they were calibrated on models above our tier (full matrix in
plan 11): no model in use here — neither free Ember, nor MiniMax's
cheap paid tier — has reached the reasoning level of his reference
models, and they exhibit exactly the hallucination and format drift that gates §1/§3
exist to catch. Relaxing any of these items requires a green A/B in this
repo itself + a new ADR (plan 12, phase 5). It is not a disagreement in principle:
it is per-model calibration, following his own point 2.

## Current routing (who does what)

- **While the free window lasts: Muse Ember 1.1 is principal and workers on
  everything** — decision recorded (ADR 0005, item 7): the *free* offer delivers higher
  TPS than Nemotron (our premise, to be revalidated against real usage limits).
  That changes speed/cost, not the rules: author≠reviewer still holds
  (distinct clean invocations) and gates/human acceptance/sign-off do not relax.
- **When the window runs out:** principal becomes the **Nemotron 3.5 Super VL** again;
  **Qwen3.6-35B-A3B** stays as local backup (its dense 27B sibling does not fit in
  our VRAM) for delimited, sliced tasks; the paid tier follows the order
  in plan 11 §10.4 (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 high →
  MiniMax M3.1 Flash), always under gates + human acceptance.

## For reference

- Locked decision: [`docs/adr/0005-locked-agent-directives.md`](adr/0005-locked-agent-directives.md) · short constitution: [`AGENTS.md`](../AGENTS.md)
- Primary evidence (quotes, dates, what is verbatim vs. secondary): [`docs/references/uncle-bob-ai-agent-directives.md`](references/uncle-bob-ai-agent-directives.md)
- Per-model matrix and paid tier: [`docs/plans/11-directives-by-model.md`](plans/11-directives-by-model.md)
- How this becomes execution, phase by phase: [`docs/plans/12-directives-remodeling.md`](plans/12-directives-remodeling.md)
- His sources: [`ub-mode`](https://github.com/unclebob/ub-mode) · [`swarm-forge`](https://github.com/unclebob/swarm-forge) · [Aviator, Sep 2026](https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code) · [Clean Coders — Agentic Discipline](https://cleancoders.com/episode/agentic-discipline-1)
