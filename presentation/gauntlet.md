# The gauntlet — how agent-written code was trusted here

> Companion to `presentation/script.md` (pt-BR audience script). This document
> is in English (repo language rule). Spoken lines in §3 quote pt-BR
> audience-facing text with an English gloss. Every path and command cited
> below was verified to exist in this worktree on 2026-12-13; recounts
refreshed 2026-12-15 on base `70d3c12` (see §Recounts).

## Recounts (run by the author; methods and actual results)

| Recount | Method | Actual result |
|---|---|---|
| Distinct ACC ids | `grep -rhoE "ACC-[0-9]{3}" features/*.feature \| sort -u \| wc -l` | **100** = ACC-001…066 + ACC-072…091 + ACC-108…121; ACC-067…071 and ACC-092…107 absent. ACC-115 amended; ACC-117…121 frozen (PR #137). |
| Scenario lines | `grep -c Scenario features/*.feature` (001:7, 002:4, 003:7, 004:10, 005:13, 006:19, 007:6, 008:7, 009:8, 010:4, 011:14) | **99** |
| BDD-bound ACC tags | Count of `BOUND_ACC_TAGS` entries in `features/conftest.py` (set literal, lines 47–113; AST-parsed for this refresh). Unbound = distinct − bound | **65** bound — say "100 tagged, 65 BDD-bound", never "all bound". Unbound (35): ACC-015, ACC-017, ACC-018, ACC-025, ACC-028, ACC-046, ACC-048, ACC-049, ACC-050, ACC-051, ACC-052, ACC-063, ACC-064, ACC-072…078, ACC-091, ACC-108…121. Unbound scenarios are collected as explicit skips with a reason, not deleted (see `features/conftest.py` `SKIP_REASON`). |
| Test function definitions | `grep -rn "def test_" --include="*.py" apps packages tests benchmarks features \| wc -l` | **2645** definitions (apps 937, packages 184, tests 1335, benchmarks 189, features 0). These are *definitions in the scoped directories*, not collected items; parametrization expands some definitions into many collected cases, so the collected-item count differs. |

Other verified repository facts: `.kilo/agent/` holds 7 `gauntlet_*.md`
files; `.kilo/command/` holds `gates.md`, `review-clean.md`, `handoff.md`;
`kilo.json` sets `"default_agent": "gauntlet_main"`;
`scripts/gates/check.sh` aggregates, in this order, `test lint complexity
deps duplication mutation`; **`.github/workflows/ci.yml` exists** —
jobs Lint (`scripts/gates/lint.sh`), Test (`scripts/gates/test.sh` under
coverage), Build web (`npm` in `apps/web`); triggers on `pull_request`
and on `push` to `main`; its header states mutation/complexity/
duplication are deliberately excluded (slow; the local aggregate
remains the truth); no credentials, no deploy step;
`presentation/assets/` holds `README.md`, the pajama still +
`uncle-bob-pajamas-source.md`, the solution-flow diagram assets
(`solution-flow.mmd`/`.png`: green free `product_catalog`, amber paid
store/aggregator coupons + shipping, violet decider + present box),
`running-the-gauntlet.jpeg` (B&W engraving portrait on the Como station), and
`checks-2026-12-14/` + `checks-2026-12-15/` (slide-check screenshots).
Catalog v2 seeded (`sim_data`: 264 products / 13 coupons; oracle pricing
snapshot: 104 products / 10 coupons, fone-xyz);
traces split view + widget-as-header are now live (Plan 80, PRs #138/#139/#142),
so the deck no longer presents them as design-stage.

## §1 Challenge-test mapping (R1–R5)

One row per challenge delivery requirement (`DONT-MODIFY-desafio-agentic-payments-x402.md`)
→ our proof → exact command / evidence path.

| Req | Challenge requirement (line) | Our proof | Exact command / evidence |
|---|---|---|---|
| R1 | Workflows for lint, tests and build (L49 "Use os workflows para lint, testes e build"; L43 GitHub workflows) | **Satisfied by `.github/workflows/ci.yml`** for lint/test/build: Lint job runs `scripts/gates/lint.sh`; Test job runs `scripts/gates/test.sh` under coverage; "Build web" job runs `npm ci` + `npm run build` in `apps/web`. Header caveat (by design): mutation/complexity/duplication are deliberately excluded from CI (slow); the local aggregate `scripts/gates/check.sh` remains the slice truth | `.github/workflows/ci.yml`; `./scripts/gates/check.sh`; `scripts/gates/lint.sh`, `scripts/gates/test.sh` |
| R2 | README with PR-with-workflow + clean-clone test instructions (L69) | Clean-clone instructions exist in `README.md` ("Clone and sync": `git clone`, `uv sync`, `cp .env.example .env`; "Tests": `uv run pytest apps/seller-api/tests/test_402_response.py -q`). `.github/workflows/ci.yml` triggers on `pull_request` and on `push` to `main`, so PRs run the lint/test/build jobs; no further claim is made about PR-body contents | `README.md` §Clone and sync / §Tests; `.github/workflows/ci.yml` (`on:` triggers); `uv sync`; `uv run pytest apps/seller-api/tests/test_402_response.py -q` |
| R3 | Live access test: buyer API 401 without token vs with token (L71) | Without token: `401 {"detail":"Missing bearer token"}` (exact wording, `README.md` buyer production-composition smoke). Tests: `apps/buyer-api/tests/test_chat.py`, `tests/test_buyer_hardening.py`. **Boundary:** the with-token happy path needs a real Cognito pool (JWKS verification) — dummy pool envs suffice only for the unauthenticated smoke, and the authenticated turn is deliberately not claimed by the host smoke (`README.md` §2) | `curl -si -X POST http://localhost:8000/chat …` → `401 {"detail":"Missing bearer token"}`; `apps/buyer-api/tests/test_chat.py`; `tests/test_buyer_hardening.py` |
| R4 | Test HTTP 402, then complete a purchase (L57, L70) | 402 behaviour: `apps/seller-api/tests/test_402_response.py`; `README.md` seller smoke expects HTTP 402 + `PAYMENT-REQUIRED` header. Real settle: tx `0xe6ff196c79e34aa3bdbc3488c3d8d902af936f130193fbcb2f01880ec89ca88e` (0.01 USDC, Base Sepolia) recorded in `presentation/data.md`. `tests/test_smoke_live_x402.py` is an **offline-predicate** suite only (refusals/dry-run/signing guards) — it is not live-settle evidence | `curl -si "http://localhost:4021/agregador/cupons?limit=20"` → 402; `apps/seller-api/tests/test_402_response.py`; `presentation/data.md` §On-chain proof; `tests/test_smoke_live_x402.py` |
| R5 | Scenario evidence table (L77–81) | See rows (a)–(c) below | See below |

R5 detail:

- **(a) Useful purchase — paid data changed the answer:** `presentation/data.md` KPI table: case `libre-first-purchase-coupon` 190.26 → 172.06 (**−R$18.20, PRIMEIRA30**). Frozen Gherkin: `features/006-oracle_commit_and_evaluation.feature` ACC-036 ("A first-purchase coupon that applies reduces the oracle subtotal", PRIMEIRA30 at libre_store).
- **(b) Insufficient cap — 0.05 → 0.03 block:** `features/004-spend_cap.feature` ACC-015…ACC-024 (verified contiguous range, 10 scenarios). The exact challenge scenario is **ACC-016**: cap 0.03 with 0.03 already spent, a further 0.02 paid call is blocked before execution **even if the chat authorizes it**, no signature produced. ACC-024 adds that the ledger cap, never chat/invocation state, is authoritative.
- **(c) Free data sufficient — zero spend:** **Correction to the specifier handoff:** the proof is **ACC-005 in `features/001-checkout_flow.feature`** ("Sufficient free data produces a correct commit with zero spend… zero paid calls and spends 0.00 USDC", `public_only` profile) — *not* ACC-048…052 in 006, which verified as evaluator/form scenarios (evaluator pass/fail rules, benchmark-case well-formedness incl. the `public_only` profile at ACC-051, ledger-derived spend reporting at ACC-052). Cite ACC-005 as the zero-spend proof; ACC-051/052 are supporting evaluator evidence only.

**Which layer is the challenge test layer?** The pytest behaviour tests —
including the frozen Gherkin ACC bindings in `features/*.feature` executed
via pytest-bdd (`features/conftest.py`, `features/steps/`) — **are** the
challenge test layer: 100 tagged ACC ids, **65 BDD-bound** (the other 35 are
collected as explicit reasoned skips in this slice), 99 Scenario lines, and
2645 `def test_` definitions across `apps packages tests benchmarks
features`. Hosted CI (`.github/workflows/ci.yml`) runs the lint, test
and web-build jobs on PRs and pushes to `main`; the mutation
meta-gate stays local by design (see R1). Mutation, coverage, CRAP < 10,
duplication and dependency checks
are **meta-gates**: they prove the tests actually test and the code stays
clean enough for agents to work in, but they are **not substitutes**
for live evidence (401 smoke, 402-then-settle
tx). Uncle Bob's framing, as recorded in
`docs/references/uncle-bob-ai-agent-directives.md`: deterministic tools force
what prose only requests — "tests not reviews".

## §2 Diagram — the gauntlet, and its Kilo mapping

Uncle Bob's gauntlet (Plan 13 §1 / Plan 15, six-pack topology): a human
approves the spec, frozen acceptance gates every later role, each judging
check has exactly one owner who is not the author, loop-backs are capped at
2 per cause before escalation to the human, the human owns module
boundaries, and trust comes from tests/gates — not from reading code
("tests not reviews"; human responsibility is non-delegable, human sign-off
closes the loop).

```mermaid
flowchart LR
    H1[Human approve] --> S[Specifier<br/>freeze acceptance]
    S --> C[Coder<br/>implement + unit tests]
    C --> CL[Cleaner<br/>duplication / CRAP]
    CL --> A[Architect<br/>dependencies]
    A --> HD[Hardender<br/>mutation]
    HD --> QA[QA<br/>frozen acceptance]
    QA --> H2[Human sign-off]
    C -. loop-back max 2 per cause .-> H1
    CL -. loop-back max 2 per cause .-> H1
    A -. loop-back max 2 per cause .-> H1
    HD -. loop-back max 2 per cause .-> H1
    QA -. loop-back max 2 per cause .-> H1
```

ASCII fallback (Plan 13 §1 block style):

```text
human ──approve──► specifier ──freeze──► coder ──► cleaner ──► architect ──► hardender ──► QA ──► human sign-off
                      ▲                      │           │            │             │           │
                      └────── loop-back (max 2 per cause → human) ───┴─────────────┴───────────┘
```

Kilo mapping (all verified in this worktree):

| Gauntlet element | Kilo / repo mapping | Evidence |
|---|---|---|
| Principal / sequencing, loop counting (max 2/cause → human) | `gauntlet_main` (primary, steps 120); `kilo.json` `"default_agent": "gauntlet_main"` | `.kilo/agent/gauntlet_main.md`, `kilo.json` |
| Specifier (human-approved freeze) | `.kilo/agent/gauntlet_specifier.md` (mode `all` — the human can dialogue with it at the approval gate; `features/**` edit is `ask` = human freeze gate) | `.kilo/agent/gauntlet_specifier.md`, `docs/plans/15-role-protocol.md` |
| Coder owns **none** of the judging checks | `.kilo/agent/gauntlet_coder.md` — implementation + focused unit tests only; mutation/CRAP/duplication/deps commands pattern-denied in its prompt table (see D4 caveat: prompt-level for subagents) | `.kilo/agent/gauntlet_coder.md` |
| Cleaner owns duplication + CRAP < 10 | `.kilo/agent/gauntlet_cleaner.md` → `scripts/gates/duplication.sh`, `scripts/gates/complexity.sh` | `.kilo/agent/gauntlet_cleaner.md` |
| Architect owns dependency direction (ADR 0004) | `.kilo/agent/gauntlet_architect.md` (report-only) → `scripts/gates/deps.sh` (`lint-imports`) | `.kilo/agent/gauntlet_architect.md`, `docs/adr/0004-monorepo-single-repo.md` |
| Hardender owns mutation | `.kilo/agent/gauntlet_hardender.md` → `scripts/gates/mutation.sh` (kills survivors via tests only) | `.kilo/agent/gauntlet_hardender.md` |
| QA owns frozen acceptance | `.kilo/agent/gauntlet_qa.md` (read-only; runs `pytest` over `features/`) | `.kilo/agent/gauntlet_qa.md`, `features/*.feature`, `features/conftest.py` |
| Commands | `/gates` (principal, aggregate `check.sh`, verbatim output, exit≠0 = loop back); `/review-clean` (`gauntlet_qa`, diff + raw gate output + frozen ids only); `/handoff` (fixed template) | `.kilo/command/gates.md`, `.kilo/command/review-clean.md`, `.kilo/command/handoff.md` |
| Pinned gates (6, aggregate order) | `scripts/gates/check.sh` runs `test lint complexity deps duplication mutation` — order matters: the test gate emits `coverage.json` consumed by the complexity/CRAP gate | `scripts/gates/check.sh` |
| Frozen acceptance via pytest-bdd | `features/*.feature` (100 tagged ACC ids, 65 BDD-bound) collected by `features/conftest.py` through pytest-bdd scenario machinery; unbound scenarios skip with explicit reason | `features/conftest.py`, `features/steps/` |
| Parallel slices, PR-only integration | Agent Manager worktree-per-slice (`slice/<topic>` branches), PR-only merge to `main`, plus the local pre-push main guard in `.githooks/pre-push` | `docs/plans/19-agent-manager-worktrees.md`, `.githooks/pre-push` |

**Honest D4 caveat (mandatory).** Role separation in Kilo subagents is
**not** mechanical per-path/per-command denial. Live probes (Plan 13 §3
empirical correction, decision D4; Plan 15 "Roles and exclusive checks")
falsified per-path denies for subagent writes in every tested shape: the
permission catch-all (`"*": deny`/`allow`) controls tool *exposure*, while
per-path and per-command denies are **prompt-level scoping only** for
subagents (guardrails in interactive sessions). Accepted residual risk
(human decision, option (a)): separation rests on (1) clean-context
author ≠ reviewer invocations, (2) exclusive downstream gate ownership
(cleaner: CRAP/duplication; architect: dependencies; hardender: mutation;
QA: frozen acceptance), and (3) reviewers receiving **diff + raw gate
output + frozen acceptance ids only** — never the coder's summary
(`/review-clean`). Do not claim mechanical enforcement the probes disproved.
Sources: `docs/plans/13-gauntlet-kilo-agents.md` §3/D4,
`docs/plans/15-role-protocol.md`, `docs/references/kilo-subagent-permissions.md`.

## §3 Speaker beats (fit the 6:00 script; mutation reserve lines added to `script.md` 2026-12-14)

Timing frame from `presentation/script.md`: **6:00 presentation + 1:00
questions**; Solution station **1:20–3:20 (2 min)**; Resultado
**3:20–6:20 (3 min) = 90s live demo + 90s KPI numbers — these must not be
displaced**. Funding rule: the Solution gauntlet beat (~40s) is paid for by
tightening the generic Solution expansion (compress the solution-flow
walkthrough (free product_catalog → violet decider → amber paid paths),
drop one price-list repetition), so the section still ends at 3:20 and the
total stays 6:00. The Q&A beat lives in the questions minute / appendix and
costs the main clock nothing.

### Beat A — Solution section, ~40s (insert at ~2:40, inside Solution 1:20–3:20, right after the solution-flow diagram walkthrough and before the PRIMEIRA30 concrete example; tighten the preceding generic expansion to fund it)

- [~10s] Display the gauntlet diagram (§2 ASCII/mermaid) or the pajama still (§4) as the visual.
- Spoken (pt-BR): "E quem garante que o código escrito por agentes presta? Não sou eu lendo linha a linha."
  *(Gloss: "And who guarantees agent-written code is any good? Not me reading it line by line.")*
- Spoken (pt-BR): "Antes de codar, um humano congela os critérios de aceitação; depois, cada juiz é outro agente: duplicação e CRAP, dependências, mutação — e o QA final só vê diff, saída crua dos gates e os critérios congelados. No máximo duas voltas pelo mesmo motivo; depois, escala pro humano."
  *(Gloss: "Before coding, a human freezes the acceptance criteria; afterwards each judge is a different agent: duplication and CRAP, dependencies, mutation — and final QA only sees the diff, raw gate output and the frozen criteria. At most two loop-backs per cause; then it escalates to the human.")*
- Spoken (pt-BR): "O coder não roda os próprios juízes — testes, não reviews. E quem assina no fim sou eu."
  *(Gloss: "The coder doesn't run its own judges — tests, not reviews. And who signs at the end is me.")*
- [Cue] Cut the generic price-list repetition in the paid-compare step (~10s) and one transition phrase (~30s total saved elsewhere in Solution) so Solution still closes at 3:20; anchor phrase "fail-closed" and the PRIMEIRA30 example stay untouched.

### Beat B — Q&A appendix, ~30–40s (insert in the 1:00 questions minute, triggered by "how do you trust agent-written code?"; does not displace demo/KPI)

- Spoken (pt-BR): "Confiança aqui não é fé no modelo: é aceite congelado por humano antes do código, mais gates determinísticos que o agente não consegue argumentar — cobertura, CRAP menor que 10, duplicação, dependências e mutação."
  *(Gloss: "Trust here isn't faith in the model: it's human-frozen acceptance before the code, plus deterministic gates the agent can't argue with — coverage, CRAP below 10, duplication, dependencies and mutation.")*
- Spoken (pt-BR): "Quem revisa nunca viu o resumo de quem codou: revisa diff e saída crua. E a palavra final — e a responsabilidade — continua humana."
  *(Gloss: "Whoever reviews never saw the coder's summary: they review the diff and raw output. And the final word — and the responsibility — stays human.")*
- [Cue] If asked about enforcement strength, add one honest sentence: "A separação por permissão em subagentes é por prompt, não mecânica — por isso o desenho apoia-se em contexto limpo e gates exclusivos a jusante." *(Gloss: "Permission separation for subagents is prompt-level, not mechanical — that's why the design rests on clean context and exclusive downstream gates.")* (D4 caveat, §2.)

## §4 Pajama asset

- **Shipped:** `presentation/assets/uncle-bob-pajamas.jpg` — a real still frame (01:00) from "LIVE: Uncle Bob on Software Fundamentals in the Age of AI" (Matt Pocock with Robert C. Martin, Aug 2026, https://www.youtube.com/watch?v=zcLPGC-tvgk): Uncle Bob at right in a grey fleece robe/pajama top, Matt Pocock at left. The shipped file was read back and visually verified (robe visible) before shipping; nothing was fabricated or AI-generated.
- **Source record:** `presentation/assets/uncle-bob-pajamas-source.md` (title/publisher, canonical URL, Aug 2026 date, 01:00 timestamp, visible-content description, attributed ≤25-word quote, classroom credit line, capture method `yt-dlp`/`ffmpeg` + date 2026-12-13, and the other candidates checked — Aviator `5kCISBJwoZo` showed a Hawaiian shirt, Clean Coders page exposed no canonical video URL).
- **On-slide use:** show beside the §2 diagram in Beat A as the human levity beat ("the man in pajamas who stopped reading code — tests, not reviews"), with the credit line from the source file in the slide footer/notes.
