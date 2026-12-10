# Uncle Bob (Robert C. Martin) — code and architecture directives for AI agents

> Survey documented on 2026-12-10. Primary sources verified directly
> (`ub-mode/SKILL.md`, Aviator podcast) + independent review by an agent with clean
> context (no prior conversation) + secondary reports flagged as such.
> Applicability to the models used in this project (Nemotron, local Qwen, Muse Ember,
> MiniMax): see `docs/plans/11-directives-by-model.md`.

---

## 1. Verdict

**Yes to explicit directives; no to long rule files in prose as an enforcement mechanism.**

Martin endorses giving directives to agents, but the primary mechanism is **not** a
long `AGENTS.md`. It is a short constitution/skill paired with **deterministic tools**
(tests, CRAP, duplication, mutation testing, architecture checks) that the agent
cannot argue its way around. He treats agents differently from humans in the
*process* (no micro-loop of human TDD, larger functions tolerable), but identically in
the *outcomes* (Clean Code / Clean Architecture still apply, tests need to actually
test, boundaries need to hold).

The position is **time-sensitive**: between Jul 2026 (5-agent gauntlet) and Sep 2026
(constraints "outgrown", thresholds relaxed, harness abandoned), Martin himself
relaxed the constraints as models improved. Cite dates, not timeless doctrine.

> ⚠️ No long essay was found in `blog.cleancoder.com` dedicated to directives for
> agents. The primary evidence concentrates in posts on X, in the
> `ub-mode`/`swarm-forge` repos, and in 2026 podcasts/videos.

## 2. Evidence table

| Claim | Source | Date | Type |
|---|---|---|---|
| `ub-mode` SKILL.md: "Every time you are asked to make a change follow: First Make it Work / Then Make it Right / Follow Practice"; TDD "Write the failing test before you change the code"; Crapper `CRAP < 10`, Dryer duplication `< 0.8`, Mutator "kill the survivors, delete dead code"; architecture: boundary/type discipline, idempotency, "Guard the Context Window" | https://github.com/unclebob/ub-mode (`SKILL.md`) | initial commit 2026-10-25 | **Verbatim (his directive file)** |
| SwarmForge six-pack: `specifier → coder → cleaner → architect → hardender → QA`, separate agents/worktrees; "Configuration establishes topology... the constitution governs the entire project; role prompts assign exclusive artifacts, checks, and handoffs" | https://github.com/unclebob/swarm-forge/blob/six-pack/README.md | 2026 (active Aug–Sep 2026) | **Verbatim (repo docs)** |
| Architect role: Dependency Rule — high-level modules (far from I/O) do not depend on low-level modules (close to I/O); "Add lightweight automated architecture checks... dependency-direction, forbidden-import, import-cycle" | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/architect.prompt | 2026 | **Verbatim** |
| QA role: "Own final independent verification after the hardender's mutation hardening"; verify "through the user interface only" | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/QA.prompt | 2026 | **Verbatim** |
| Coder role: "Does Not Own: Do not run language mutation, CRAP, or DRY checks; the cleaner, architect, and hardender own those checks" — but also "use TDD... First write focused unit tests..." | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/coder.prompt | 2026 | **Verbatim** (tension with Jul 30 post — see §6) |
| Engineering constitution: "Do not invent project-local CRAP, DRY, mutation, or coverage proxies"; "Do not split a one-job module to chase a mutation-site count" | https://raw.githubusercontent.com/unclebob/swarm-forge/main/swarmforge/constitution/articles/engineering.prompt | commits 2026-09-02 | **Verbatim** |
| "My current strategy is to not read any of the code written by my agents... What I do instead is to surround the agents with extreme constraints. Unit tests, gherkin tests, QA procedures, quality metrics, mutation testing, test coverage..." | https://x.com/unclebobmartin/status/2080257779395154409 | 2026-07-23 | **Verbatim (X)** |
| "Messy code slows my agents down. I've seen them wrangle with their own messes without resolution... I constrain the hell out of function sizes, cyclomatic complexity, and test coverage." | https://x.com/unclebobmartin/status/2080279364592119978 | 2026-07-23 | **Verbatim** |
| "I've been pushing very hard on overloading with tests... But just because we can do them doesn't mean we actually should. Lots of times I just use unit tests and crap evaluation." | https://x.com/unclebobmartin/status/2072736888478175413 | 2026-07-02 | **Verbatim** |
| "TDD is a human discipline. I don't expect agents to follow it. I DO expect agents to write unit tests as carefully and comprehensively as a human would, and I ensure that by running coverage, crap, and mutation tests." | https://x.com/unclebobmartin/status/2082850576832905657 | 2026-07-30 | **Verbatim** |
| "Agents read all kinds of left over rule files... If you are not aware of this, it can lead to strange contradictions and confusions." | https://x.com/unclebobmartin/status/2091883431529447444 | 2026-08-24 | **Verbatim** |
| Models "completely outgrown" the constraints; CRAP relaxed 4 → 6 → 12; small functions relaxed (agents have no human short-term memory limit); "Reviewing the code isn't very useful anymore"; "only humans can be responsible"; "I'm not going to change anything in any of the fundamental principles in Clean Code... all the rules are still there"; Gherkin as a second test layer reviewed by humans; human as final arbiter running/playing with the system | https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code | 2026-09-24 | **Verbatim via transcript** (edited podcast; original audio linked there) |
| Values vs. disciplines: *"it's probably a mistake to impose a human discipline on an agent. It is not a mistake to impose human values on the agent, but there may be thresholds that we need to change"*; long prompts treated as "Pirates of the Caribbean"/"lost in the middle" → trim prompt + deterministic tools afterwards; human CRAP < 4 vs. agent = 6 (model's larger short-term memory) | Interview with Matt Pocock, Aug 2026, summarized at https://victorinollc.com/thinking/impose-values-not-disciplines-on-agents | 2026-09-11 | Secondary (attributed direct quote; audio not transcribed here) |
| 5-agent gauntlet ~1h vs. ~5 min without discipline vs. ~half a day for a human; disposable specs (no file in the repo); "Module boundaries still need you" (boundaries drawn by the human + dependency checker) | https://blog.alexrusin.com/uncle-bob-ai-coding-agents/ | 2026-08-20 | **Secondary** (paraphrase; consistent with primary posts, verbatim source not located) |
| "I don't review the code for the same reason that I don't review the binary generated by the compiler..." | https://noqta.tn/en/blog/disciplined-agentic-engineering-uncle-bob-tdd-ai-2026 | 2026-07-24 | **Secondary** (original post on X not located) |
| Human reviews Gherkin/QA ("sometimes thorough, sometimes spot check"); nobody reviews unit tests/implementation; periodic manual testing | https://www.explainx.ai/blog/uncle-bob-ai-coding-gauntlet-tests-not-reviews-july-2026 (Jul 2026 thread) | 2026-07-23 | **Secondary** (X quotes; coherent with SwarmForge approval gate) |
| "The greatest danger of using AI agents is to use an undisciplined approach" (Clean AI: Agentic Discipline, with Justin Martin) | https://cleancoders.com/episode/agentic-discipline-1 | 2026-02-24 | Paraphrase of the page description |

## 3. Key ideas

1. **Humans are too slow at the code level; supervise above it.**
   Review effort moves from implementation lines to architecture,
   dependency structure, and acceptance behavior.
2. **Encode discipline as a constitution + role prompts, enforced by tools.**
   Prose tells the agent; CRAP/mutation/coverage/architecture checks *force*.
   His repos materialize this literally (`ub-mode`, `swarm-forge`).
3. **Messy code is a throughput problem for agents, not aesthetics.**
   Agents get tangled in their own messes and fail to resolve them; preventing
   tangles (size/complexity/coverage limits) keeps the agent moving.
4. **Tests are double gates:** unit tests written by the agent (checked by
   coverage/CRAP/mutation, not by reading) + Gherkin acceptance criteria and
   QA procedures that encode intent and are reviewed by a human.
5. **Clean Architecture unchanged in principle:** dependency rule inward,
   boundaries, testable high-level modules, I/O pushed to adapters,
   split modules that mix jobs ("Split a module with more than one job").
   SRP appears in this form; **no** evidence was found that he centers OCP
   specifically for agents.
6. **Process ≠ human process.** Agents do not need to run the micro-loop of
   TDD (larger short-term memory); outcomes and thresholds remain defined by humans.
   Functions may be larger than the human optimum.
7. **Human responsibility is non-delegable.** Agents are "entirely irresponsible";
   the human signs at the system level.
8. **Calibrate austerity by model capability and criticality.**
   Relax constraints as models improve and scale by risk — overloading
   every task with every type of test is explicitly questioned by him.

## 4. Answers to the core questions

### 4.1 Does he endorse directives for agents?
**Yes, but structured and enforced, not walls of prose.** `ub-mode` and the
SwarmForge constitutions are exactly `AGENTS.md`-style directive systems —
short, layered (constitution > role prompt), paired with deterministic gates.
He warns that residual/contradictory rule files actively confuse agents.
Agents are treated differently in *workflow*, identically in *quality
principles*.

### 4.2 Which constraints does he emphasize?
Function size/complexity/coverage; CRAP < 10 (with a sensible exception: a single
`cond`/`case` answering one question may exceed it); duplication < 0.8; mutation
testing (kill survivors, differential runs, never edit manifests by hand); Gherkin
acceptance + end-to-end QA via the UI; dependency-direction / architecture-fitness
checks; boundary discipline ("check data where it enters, inside trust it,
pure business logic"); type discipline ("make illegal states impossible, parse
once"); test behavior, not implementation; delete dead code; clear names.
The operational core of "do not trust generated code without tests" exists — but
trust comes from gates, not from reading.

### 4.3 Can directives be harmful?
Yes, documented: test overload ("just because we can... doesn't mean we
should"); stale/contradictory rule files; overly austere thresholds
(CRAP 4 abandoned); anti-cargo-cult guards in his constitution (do not invent
metric proxies, do not split modules to chase mutant counts). The
"lost in the middle / Pirate's Code" version is secondary. **No** verbatim
discussion of "hallucinated compliance" as a failure mode named by him was found.

### 4.4 Separate reviewer with clean context?
**Structurally yes; conceptually different from "fresh eyes".** SwarmForge
separates the author from *all* checkers by agent, prompt, worktree, and context:
the coder cannot run CRAP/DRY/mutation; cleaner, architect, hardender, and an
independent QA role own each gate. But he never frames this (in the sources found)
as "authorship context is biased/blind to its own violations" — that justification
is inference. In his personal workflow there is **no reviewer agent**:
deterministic tools + human review of Gherkin/QA + periodic manual testing,
with implementation/unit tests reviewed by nobody by design. By Sep 2026 he had
largely abandoned the multi-agent harness for single-agent dialogue.

> Practical reading: separation of *roles and gates* — yes. A separate LLM reviewer
> with clean context as a principle ("fresh eyes") — **not evidenced** as his
> argument, although compatible with SwarmForge's structure.

### 4.5 Concrete recommended workflow
- **`ub-mode`:** *First Make It Work* (laziness protocol, think through given
  fundamentals first, test-first TDD) → *Then Make It Right* (root cause,
  verifiable units, test behavior, Crapper/Dryer/Mutator, refactor) →
  *Practice* (log, guard the context window, small ordered commits).
- **SwarmForge six-pack:** specifier → coder → cleaner → architect → hardender → QA,
  with the operator's approval gate after the specifier.
- **Personal loop (Sep 2026):** specify what/tools/constraints/thresholds,
  observe the architecture (UML viewer), run and play with the system, iterate.

## 5. Practical implications — agent coding

**Do:**
- Write a short constitution (architecture boundaries, forbidden patterns,
  thresholds) + ownership by role; guard the context window
- Enforce every enforceable rule with a tool/CI gate; run in a loop until it passes
- Require mutation-tested unit tests and human-approved acceptance criteria
- Design module boundaries yourself; keep contexts small and tasks
  verifiable in small units; scale gate depth by criticality

**Do not:**
- Deliver a 5–10 page prose rule manual and hope
- Stack every type of test onto every task; impose human micro-TDD ceremony or
  tiny-function limits as dogma on agents
- Let the coder agent self-certify on the metrics it itself owns
- Invent home-made proxy metrics; treat passing generated tests as proof
  without mutation/coverage evidence

## 6. Practical implications — review

- Separate **what** is checked from **who** wrote it: independent roles for
  QA/architecture/mutation (different agent + worktree + prompt) beat self-review
  in the same context — his swarm materializes this.
- Review the **specification layer** (Gherkin, QA procedures, dependency
  graph), not lines; spot-check rigor scales with criticality.
- Gates before eyes: CRAP/DRY/mutation/architecture failures bounce back
  automatically; human reading is the exception (uncertain diagnosis, security-critical,
  trust bootstrapping).
- Keep responsible human sign-off above the code; never delegate responsibility
  to the agent.

## 7. Caveats / temporal sensitivity

- **Rapid change in 2026:** Jan — models improving every month; Apr–Jul — gauntlet/
  swarm; Jul 2 — test overload questioned; Sep — constraints "outgrown",
  harness abandoned; Oct 25 — `ub-mode` recodifies discipline (incl. test-first
  wording in tension with the Jul 30 post "I don't expect agents to follow TDD").
  The inconsistency between the prompts (`ub-mode`/coder test-first) and the post on X
  (no micro-TDD loop expected) is not explicitly reconciled in the sources —
  likely reading: "test-first order, not human micro ceremony".
-   Several canonical quotes survive only via secondary blogs (compiler analogy,
  lost-in-the-middle, Gherkin review table); treat
  verbatim status with caution.
- Contested: Grady Booch publicly pushes back that metrics miss vulnerabilities
  that pattern recognition catches (secondary, 2026-07-25) — his approach
  presupposes gates strong enough to carry the weight, calibrated by seniority.
- Weak points of the evidence: no long primary essay found; SRP/OCP/names
  are inherited from Clean Code/Architecture and encoded in prompts, not argued
  for AI specifically.

## 8. Applicability to this project's models

The calibration above was done on frontier models (Grok/Claude/Codex-class cited
by him). **Do not** transfer the Sep 2026 relaxations (CRAP 12, larger functions,
"don't read the code", single-agent harness) automatically to smaller models.
See the per-model matrix, naming traps, and falsification protocol in
`docs/plans/11-directives-by-model.md`.
