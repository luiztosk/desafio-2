# 12 — Remodeling the repo under the locked directives (ADR 0005)

> Executes `docs/adr/0005-locked-agent-directives.md` over the ADR 0004 monorepo
> (`apps/seller-api`, `apps/buyer-api`, `apps/web`, `infra/`, `packages/shared-python`,
> `packages/sim-data`, `benchmarks/`, `tests/`). Foundations:
> `docs/references/uncle-bob-ai-agent-directives.md`; per-model matrix:
> `docs/plans/11-directives-by-model.md` (§6 matrix, §8 A/B protocol, §10 paid tier).
>
> **Advancement rule:** a phase only closes with green gates (behavior + mutation +
> coverage + CRAP < 10 + dependencies, pinned versions). A failing gate = loop back
> in the same phase. No commit without an explicit request.

## Phase 0 — Governance (✅ done 2026-12-10)

- [x] Uncle Bob findings documented: `docs/references/uncle-bob-ai-agent-directives.md`
- [x] Per-model matrix + paid tier: `docs/plans/11-directives-by-model.md`
- [x] Locked directives: `docs/adr/0005-locked-agent-directives.md` + constitution in `AGENTS.md`
- [x] This remodeling plan created; `docs/README.md` updated

**Phase 0 gates:** absence of any non-`.md` change (except this governance);
`DONT-MODIFY-desafio-agentic-payments-x402.md` intact. Check with `git status --porcelain`.

## Phase 1 — Pinned gates (tooling, before touching logic)

Objective: no remodeled code without a demonstrable deterministic safety net.

- [x] Inventory of the current state per package (language, existing test/build/lint entrypoints in plans 05/08/09)
- [x] Choose/pin tools (decision recorded in the PR/short ADR if divergent):
  complexity/CRAP (e.g.: radon/xenon or pinned equivalent), coverage (e.g.: coverage.py),
  mutation (e.g.: mutmut or equivalent), duplication (e.g.: jscpd/pylint-duplicate-code),
  dependencies (e.g.: import-linter with the ADR 0004 seller/buyer/shared contracts)
- [x] A single command per gate + one aggregate command (exit ≠ 0 if any gate fails);
  pinned versions in `pyproject.toml`/lockfiles (without touching business logic in this phase)
- [x] Recorded baseline: gate results on the *current* code, with no silent fixes

**Exit criteria:** commands run from scratch; baseline attached to the plan; CRAP<10/mutation/coverage
reported per function/module (known gaps listed, not hidden).
**Models:** Ember free = principal+workers during the free window (ADR 0005 item 7); Nemotron 3.5 Super VL as post-window contrast/baseline.

### Phase 1 baseline (2026-12-10, on top of `061af55`)

Tooling landed (no business-logic changes): root `pyproject.toml` is now a
uv workspace root (`package = false`; the old empty hatchling `packages = []`
broke `uv run` at the root), dev tools pinned in `[dependency-groups].dev` +
`uv.lock`; aggregate entry point `scripts/gates/check.sh` with per-gate
scripts (`test`, `lint`, `complexity`, `deps`, `duplication`, `mutation`)
and `scripts/gates/crap.py` (standard CRAP = cc²·(1−cov)³+cc from radon +
coverage.py JSON). Resolved versions: pytest 8.4.2, ruff 0.17.6,
coverage 7.18.0, mutmut 3.10.0, radon 6.0.1, import-linter 2.17;
jscpd 4.0.5 pinned in `duplication.sh` (npx). Import-linter contracts
(ADR 0004, root-env scope): `shared_python` must not import `sim_data`;
`sim_data` must not import `shared_python`.

Baseline results — expected red, recorded not fixed (Phase 4 slices finer,
gates never loosen):

| Gate | Result | Detail |
|---|---|---|
| test | FAIL (exit 5) | Zero test files repo-wide (`tests/` empty); coverage 0% |
| lint | FAIL (49 findings) | ruff: I001×10, RUF100×8, FURB157×7, UP006×6, F401×6, rest ≤3 each; 41 autofixable |
| complexity | FAIL | 67 functions checked, 23 at/over CRAP 10 at 0% coverage; worst `benchmarks/run.py:144 aggregate` CRAP 182 (cc 13), `benchmarks/evaluator.py:37` 110 (cc 10) |
| deps | PASS | 2 contracts kept (13 files, 15 dependencies analyzed) |
| duplication | PASS | jscpd 0 clones over 27 files (python/tsx/json/markup) |
| mutation | FAIL | 203 mutants unchecked — runner cannot collect stats with no tests; scope = foundation packages only |

Known gaps carried forward (not hidden): TS gates are not in the aggregate
yet (`apps/web` has no tsconfig/eslint config; `infra` has tsconfig only;
no `node_modules` installed — plan 13 decision D3); `buyer-api`/`seller-api`
are not uv workspace members, so deps contracts and mutation cover
`shared-python`/`sim-data` only until Phase 4; subpackage hatchling wheel
paths look wrong (`seller-api: packages = ["src"]`, `buyer-api:
packages = ["buyer_api"]` vs `src/` layout) — packaging fixes land with
each package's Phase 4 subphase; seller `main.py` does not yet import
`shared_python` (ADR 0004 direction to close in Phase 4).

## Phase 2 — Frozen acceptance (Gherkin/QA before remodeling)

- [x] Extract acceptance criteria from plans 01–05/09 into versioned Gherkin features
  (flows: form→postal code (CEP) consultation→offer→per-store fork; ceiling per invocation/task;
  `commit_order` without prices — ADR 0001; oracle as the sole source of truth for price)
- [x] Human approves/freezes the acceptance set; later changes only via explicit review
- [x] Map each feature → existing executable test(s) or "to be created in phase 4"
      (without writing test and implementation in the same pass without the phase 1 gate green)

**Exit criteria:** executable acceptance suite (or skeleton with named pending items);
no feature depends on a test written by the same model in the same session that implements it.

**Frozen (2026-12-10):** 66 scenarios in `features/*.feature` (ACC-001…ACC-066)
with the feature→test map and freeze decisions D2/F1–F8 in
`docs/plans/14-frozen-acceptance.md` (task = one chat turn via the regular
`/chat` endpoint — no task-management endpoints — many tasks per session,
config-panel account settings; distance-formula shipping;
`eip155:84532`; runner `pytest-bdd`). The suite becomes executable when
Phase 4 creates the mapped bindings; pending items: ACC-043/ACC-062 fixtures,
missing-module legs, and the `pytest-bdd` pin in Phase 4.1. An optional
admin/demo panel over server-emitted trace data is a later, unfrozen amendment
candidate (plan 14).

## Phase 3 — Role protocol (clean author/reviewer)

> Kilo-native cast design (agents, permissions, commands, handoffs):
> `docs/plans/13-gauntlet-kilo-agents.md` §1-§5, §7. Phase 3 closes only
> when that cast exists in `.kilo/` and passes its smoke tests.

- [x] Written procedure (1 page, in `docs/plans/` or as an appendix to this one): who plans,
  who codes, who reviews (clean context, gate output + diff only), who signs off;
  how Ember (principal+workers) fits into the free window and what changes post-window (plan 11 §10.4 tier),
  maintaining author≠reviewer (distinct clean invocations) even with the same model in both roles
- [x] Default per-task budgets (steps/time/tokens) + escalation rule to a human
      when exceeded or when 2 gate loops fail for the same cause
- [x] Session handoff template (explicit summary: diff, gates, pending items, risks)

**Exit criteria:** procedure approved; reusable in phases 4–5 without renegotiation.

**Landed (2026-12-10):** `.kilo/agent/*` (7 roles), `.kilo/command/*`
(`gates`, `review-clean`, `handoff`), root `kilo.json`, procedure in
`docs/plans/15-role-protocol.md`, persisted smoke `scripts/smoke-cast.py`
(82 checks, ALL PASS; clean-context review PASS with loop-1 fixes applied).
Live probes (Plan 16 §9) resolved tool exposure via the allow catch-all
(human option (a), `d3c44de`); per-path/command denies are prompt-level for
subagents — accepted residual risk recorded in Plan 15. The planted-bad-diff
bounce is exercised by the pilot QA step.

## Phase 4 — Remodeling per deliverable (foundation order)

Order follows dependency (ADR 0004), one subphase at a time, phase 1 gates green at the end of each:

1. **`packages/shared-python`** — schemas (`OrderCommit` ADR 0001), `invocation_state`,
   oracle `compute_final_price`, profiles. Foundation of everything; mutation testing mandatory here.
2. **`packages/sim-data`** — determinism of the simulated data (no introduced flakiness).
3. **`apps/seller-api`** (paid x402 routes from plans 01/03/08) — seller↔shared dependency contracts.
4. **`apps/buyer-api`** (session/preflight/task/commit from plan 10; spend hooks from plan 03) —
   frozen ceiling per invocation/task as a tested invariant.
5. **`apps/web`** (plan 07) — consumes contracts; no pricing logic in the client (the oracle decides).
6. **`infra/`** (CDK, plan 05 §D) — `cdk synth` as a gate; deployment remains manual (ADR 0004).
7. **`benchmarks/` + `tests/`** (plans 04/09) — `FinalPriceEvaluator`, cases, experiments;
   once green, the phase 5 A/B harness lives here (or in `scripts/`).

**Subphase status annotation (2026-12-11, docs refresh on `main` @ `802049f`;
status only — no exit criterion above is changed by this note):**

- **4.1 `packages/shared-python` — done.** Pilot slice (Plan 16: oracle +
  `OrderCommit` schemas; ACC-035…042/044/045/047 + ACC-062 oracle leg;
  `pytest-bdd` pinned), ledger mutation hardening (Plan 20, PR #1),
  `DynamoLedger` (Plan 27, PR #14; S0 `boto3` PR #12). Residual: ACC-015/
  017/018 BDD tags are still unbound in `features/conftest.py` (Plan 24 §11).
- **4.2 `packages/sim-data` — done (4.2 + 4.2b).** Catalog expansion and
  oracle copy-sync exit records (Plan 17 §10/§11); catalog scale-up to
  104 products / 10 coupons (Plan 21, PR #4).
- **4.3 `apps/seller-api` — done (4.3a + 4.3b).** Exit records Plan 18
  §9/§10 ("Phase 4.3 complete"); ACC-025…030/063/064 bound by seller tests.
- **4.4 `apps/buyer-api` — done (4.4a + 4.4b + 4.4c).** Exit records
  Plan 23 §10/§11 (PR #6), Plan 24 §10/§11 incl. Phase 0 equivalent-mutant
  retirement (PR #15); profile-name resolution (Plan 28, PR #16).
- **4.5 `apps/web` — in flight.** `slice/4-5-web` busy at refresh
  (Plan 19 §5 snapshot, 2026-12-11).
- **4.6 `infra/` — seeding-scoped done; app-stacks/consumption in flight.**
  Scoped seeding slice merged (Plan 25 §4 binary exit; PR #9 — no in-file
  §exit record was appended to Plan 25, the §4 exit commands + PR merge are
  the evidence). `slice/infra-app-stacks` and `slice/dynamo-consumption`
  busy at refresh.
- **4.7 `benchmarks/` evaluator + wiring — done; live leg in flight.**
  Evaluator tests (Plan 22, PR #3) and wiring exit record (Plan 26 §10;
  PR #13). `slice/benchmarks-live-injection` busy at refresh.

**Exit criteria per subphase:** corresponding phase 2 acceptance green, CRAP<10, mutation
with no new survivors in the touched lines, dependency contracts respected,
diff reviewed by a role distinct from the author (phase 3). Dead code removed only with a test pinning behavior before/after.
**Models:** current routing = Ember free principal+workers during the window
(clean author≠reviewer maintained); post-window = Nemotron VL principal; Qwen3.6-35B-A3B
for bounded offline/sliced tasks; paid tier §10.4 under supervision — never
a whole subphase unaccompanied by gates+clean reviewer.

## Phase 5 — Local A/B and only then threshold review

- [ ] Run the plan 11 §8 protocol on the remodeled repo: same pinned harness,
  real tasks, metrics (mutation of the generated tests, false "done", cost/mergeable change
  with real cache-hit, loops, lost-in-the-middle adherence)
- [ ] Compare Nemotron VL × (Ember-free | DS1017 | GLM-5.3F | Haiku-5.5-high | MiniMax)
  × Qwen-local on the backup tasks (Ember-free = free-window baseline;
  the others = post-window candidates); record the observed real $/task
- [ ] **Only with a green A/B:** propose (via a successor ADR) relaxing or tightening thresholds
  (CRAP, size, budgets) per model. Without an A/B, ADR 0005 stands in full.

**Exit criteria:** A/B report attached; successor ADR accepted or thresholds kept with justification.

## Non-goals (locked)

- Do not edit `DONT-MODIFY-desafio-agentic-payments-x402.md` in any phase.
- Do not loosen CRAP<10, mutation, human acceptance, or role separation because a "new model arrived"
  without phase 5 + a successor ADR.
- Do not migrate away from the monorepo (ADR 0004) nor introduce CI with deployment (ADR 0004 §D.2).
- Do not commit without an explicit request; each phase ends in a reviewable working tree.

## Open risks

- Expiry of the Ember free window (a public source indicated 2026-12-15; confirm
  before scheduling dependent work) — mitigation: the §10.4 paid tier is already ranked.
- Unpredictable cache-hit in the paid tier → real cost/task only measured in phase 5.
- Phase 1 tooling may reveal a CRAP/mutation baseline worse than acceptable
  for remodeling in large slices → phase 4 slices more finely, does not loosen the gate.
