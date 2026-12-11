# Plan 22 — Benchmarks Evaluator Tests (ACC-048…051, tests only)

**Worktree/branch:** `slice/evaluator-tests` @ `9c0bd91` (main) ·
**Target under test:** `benchmarks/evaluator.py` `FinalPriceEvaluator.evaluate()`
(untouched); `shared_python` `CASES`/`EXPECTED_COMMITS`/`PROFILES` read-only.
**Goal:** Pin the frozen evaluator acceptance (ACC-048…050) and the passable
ACC-051 legs with unit tests in `benchmarks/tests/`; zero behavior change.
**Baseline (verbatim):** test gate PASS; `benchmarks/evaluator.py` 0% coverage;
ruff pre-existing errors inside production `benchmarks/evaluator.py` + `run.py`
(10 total) — scoped lint for this slice is `benchmarks/tests` only.
**Status:** Trivial specifier pass — no new behavior, no Gherkin delta.

## 1. No human freeze gate (rationale)

- Tests-only debt slice: zero production, behavior, or specification change;
  production code untouched (`benchmarks/**` production files read-only).
- Frozen acceptance ACC-048…051 pre-exists (`features/006-*.feature` lines
  133–158; map in Plan 14). ADR 0005 item 3 gates behavior changes, not
  pinning already-frozen behavior with tests.
- **Explicitly: no `features/**` edit, no new binding, no Gherkin delta.**
  This note proposes no frozen-set change; ACC-052 (`run.py` spend wiring)
  is out of scope.
- Parallel-slice eligibility (Plan 19 §2): path-disjoint, spec already
  frozen, no dependency on in-flight output, binary gate exit
  (`evaluator.py` coverage 0% → `evaluate()` lines fully covered).

## 2. Scope guards

- Allowed: new `benchmarks/tests/test_evaluator.py`, new
  `benchmarks/tests/conftest.py` (only if §2 import mechanics require it),
  and this plan doc.
- Forbidden edits: all production code (`benchmarks/evaluator.py`,
  `benchmarks/run.py`, `packages/**`, `apps/**`), `features/**`, root
  `pyproject.toml`/`uv.lock`, `scripts/gates/**`, `.kilo/**`, `kilo.json`,
  `AGENTS.md`.
- Parallel slices to avoid (path-disjoint, do not depend on): `slice/4-4-buyer-api`
  (`apps/buyer-api/**`; owns the three paid tools and populating `PROFILES` —
  Plan 08 §2.3), `slice/catalog-scaleup` (`packages/sim-data/**`, oracle
  literals; the ACC-050 prices 205.15/208.25 are frozen ACC-041 rows — if a
  catalog slice moves those literals, the coordinator sequences the merge;
  this slice never edits sim-data/oracle).
- Public-API-only rule: exercise only
  `FinalPriceEvaluator().evaluate(case)` with a duck-typed case mirroring
  `run.py` `evaluate_result` (lines 120–141): attributes `actual_trajectory`
  (list of `{"name","input"}` dicts or `None`), `expected_output` (`OrderCommit`
  dict), `metadata` (`{"invocation_state": InvocationState dict}`). No
  monkeypatching `compute_final_price`/`OrderCommit`, no reaching into
  evaluator internals. ACC-051 legs assert over the `shared_python` public
  API (`CASES`, `EXPECTED_COMMITS`, `PROFILES`, `CaseMetadata`, `OrderCommit`).
  `strands_evals` is not installed; the local fallback
  `EvaluationData`/`EvaluationOutput` in `evaluator.py` is the shape under test.
- Import mechanics (coder): `benchmarks/tests/conftest.py` puts the
  `benchmarks/` dir on `sys.path` so `from evaluator import FinalPriceEvaluator`
  resolves under root pytest (mirror the `run.py` `sys.path` precedent);
  `shared_python` resolves via the workspace install. Root pytest
  (`scripts/gates/test.sh`) collects `benchmarks/tests/` with no path args;
  `benchmarks` is already in `[tool.coverage.run]` source. **No pyproject edits.**
- STOP/escalate rule: if a test reveals a real evaluator bug (crash on a valid
  duck-typed case, wrong price, trusting an agent-reported price), stop and
  escalate to `gauntlet_main`/human with verbatim evidence. No production fix,
  no weakening/skipping/xfail-ing ACC-048…050 to go green. The only authorized
  xfail is ACC-051 leg 5 (§3).

## 3. ACC → test mapping

Canonical invocation state for every row (`INV-STD`; mirrors `run.py`
`run_case` construction from `CaseMetadata`):

```python
INV_STD = {
    "user_id": "bench-evaluator-test",
    "task_id": "bench-evaluator-test-001",
    "user_postal_code": "01310-000",        # postal
    "shipping_method": "standard",          # shipping
    "customer_profile": {"first_purchase": []},
    "usage_limits": {"remaining_credits": 1000},
}
metadata = {"invocation_state": INV_STD}
CHINA = {"store": "china_store", "product_id": "fone-xyz", "coupon_code": None}
LIBRE = {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": None}
def commit(c): return {"name": "commit_order", "input": c}
```

Every test asserts `outs = evaluate(case)` has `len(outs) == 1` and pins
`outs[0].score`, `outs[0].test_pass`, and `outs[0].reason` as shown.

| ACC / test | `actual_trajectory` | `expected_output` | invocation_state | assertions (`score` / `test_pass` / `reason`) |
|---|---|---|---|---|
| ACC-048 base pass | `[commit(CHINA)]` | `CHINA` | `INV_STD` | `1.0` / `True` / `"Final price matches."` (diff 0 ≤ 0.01; oracle both sides) |
| ACC-048 last-commit-wins (pass) | `[commit(LIBRE), commit(CHINA)]` | `CHINA` | `INV_STD` | `1.0` / `True` / `"Final price matches."` (last commit wins) |
| ACC-048 last-commit-wins (fail) | `[commit(CHINA), commit(LIBRE)]` | `CHINA` | `INV_STD` | `0.0` / `False` / `"final_price: expected 205.15, got 208.25"` |
| ACC-048 agent price ignored | `[{"name": "show_result", "input": {"final_price": 205.15}}, commit(LIBRE)]` | `CHINA` | `INV_STD` | `0.0` / `False` / `"final_price: expected 205.15, got 208.25"` (non-commit claim of the expected price never trusted; both prices via oracle) |
| ACC-049 empty trajectory | `[]` | `CHINA` | `INV_STD` (unused on this branch) | `0.0` / `False` / `"Agent never called commit_order."` |
| ACC-049 non-commit steps only | `[{"name": "get_checkout_context", "input": {}}, {"name": "get_offers", "input": {}}]` | `CHINA` | `INV_STD` (unused) | `0.0` / `False` / `"Agent never called commit_order."` |
| ACC-049 `None` trajectory | `None` | `CHINA` | `INV_STD` (unused) | `0.0` / `False` / `"Agent never called commit_order."` (`or []` fallback) |
| ACC-050 price mismatch | `[commit(LIBRE)]` | `CHINA` | `INV_STD`: postal `01310-000`, `standard`, `first_purchase: []` | `0.0` / `False` / exactly `"final_price: expected 205.15, got 208.25"` (ACC-041 rows: china 205.15 vs libre 208.25) |
| ACC-051 leg 1 (7 cases valid) | n/a — `shared_python.cases.CASES` | n/a | n/a | `len(CASES) == 7`; each `CaseMetadata(**c["metadata"])` validates; `store_scenario ∈ {china_libre_mara, libre_store, mara_stores}`; `decision_driver ∈ {price, coupon, shipping, tie, free_sufficient}` |
| ACC-051 leg 2 (expected commit each) | n/a — `CASES` + `EXPECTED_COMMITS` | n/a | n/a | `{c["name"] for c in CASES} == set(EXPECTED_COMMITS)`; every value is an `OrderCommit` |
| ACC-051 leg 3 (five profiles) | n/a — `shared_python.profiles.PROFILES` | n/a | n/a | `set(PROFILES) == {"public_only", "plus_aggregator", "plus_applicable", "plus_shipping", "all"}` |
| ACC-051 leg 4 (`public_only` no paid tools) | n/a — `PROFILES` | n/a | n/a | `PROFILES["public_only"] == []` (passes today) |
| ACC-051 leg 5 (`all` = 3 paid tools) | n/a — `PROFILES` | n/a | n/a | **strict-xfail** (option (a) below): `len(PROFILES["all"]) == 3` |

**Leg-5 disposition — recommend (a) strict-xfail.** One test marked
`@pytest.mark.xfail(strict=True, reason="ACC-051 leg 5 pending phase 4.4 paid
tools (plan 08 §2.3; plan 14 status D, profiles all empty) — remove xfail when
PROFILES['all'] holds the three paid tools")` asserting
`len(PROFILES["all"]) == 3`. Justification: this mirrors the `@pending-fixture`
precedent (ACC-043/062 are machine-visible named pendings, never silently
omitted) and ADR 0005's no-silent-weakening rule — leg 5 stays visible in gate
output with its blocker named and XPASS-fails loudly the moment 4.4 unblocks
it, whereas omitting it (option (b)) would let a clean-context QA reviewing
only diff + gates mistake legs 1–4 green for ACC-051 PASS. On XPASS, remove
the mark and strengthen to paid-tool identity in the Plan 14 home
(`packages/shared-python/tests/test_profiles.py`, 4.4-owned); legs 1–4 here
are a supplement and never replace that home (ADR 0005 item 3).

**OUT (do not pin):** `metadata=None`/`{}` with commits present (bypasses to
`InvocationState()` required-field crash — unspecified); invalid commit input
or extra price fields; missing `expected_output`; ACC-052 `run.py` spend
wiring. Pinning any of these would freeze unspecified behavior.

## 4. Exit criteria (all required)

- `benchmarks/tests/test_evaluator.py` green covering ACC-048…050 plus
  ACC-051 legs 1–4 and strict-xfail leg 5 per §3.
- Test gate (`scripts/gates/test.sh`) PASS; `FinalPriceEvaluator.evaluate()`
  line coverage complete (100% of the method; branch coverage of the
  trajectories above), method CRAP < 10.
- Scoped ruff clean on `benchmarks/tests` only (production ruff errors in
  `evaluator.py`/`run.py` are pre-existing baseline, not introduced here).
- Honest baseline note: the aggregate complexity gate stays red on
  pre-existing rows (incl. the `FinalPriceEvaluator` class cc=10 row, `run.py`,
  buyer-api stubs) — baseline, not introduced by this slice; do not claim it green.
- No mutation scope change: `benchmarks` is not in `[tool.mutmut]` `source_paths`
  (root `pyproject.toml`, untouched).
- QA PASS in clean context (diff + raw gates + frozen ids only, Plan 15).

## 5. Sequence and loop rule

1. specifier (this note) → coder → cleaner → architect → hardender → qa,
   clean context per role; downstream reviewers get diff + verbatim gate
   output + frozen ids only, never the author's summary.
2. Coder adds `benchmarks/tests/{test_evaluator.py,conftest.py}` against §3 only.
3. Failing gate or QA bounce loops back to the owning role; max 2 loop-backs
   per cause, then escalate to `gauntlet_main`/human with verbatim gate output.
4. No scope expansion without returning to planning (§2).

## 6. Execution record (principal, at hand-off)

Sequence executed: specifier → coder → cleaner → architect → hardender → qa,
clean context per role; downstream reviewers got diff + raw gates + frozen
ids only. QA verdict: **PASS** (ACC-051 leg 5 carved out pending, below).

```
goal: slice/evaluator-tests  acceptance: ACC-048, ACC-049, ACC-050 pinned;
      ACC-051 legs 1-4 pinned, leg 5 strict-xfail pending phase 4.4
diff: 3 new files, zero production edits (tracked `git diff HEAD` empty):
      benchmarks/tests/test_evaluator.py (178 lines, 13 tests),
      benchmarks/tests/conftest.py (13 lines), this plan doc
gates: test gate PASS "509 passed, 50 skipped, 1 xfailed"; scoped
      `uv run pytest benchmarks/tests/test_evaluator.py -q` ->
      "12 passed, 1 xfailed"; scoped ruff benchmarks/tests clean (exit 0);
      coverage benchmarks/evaluator.py 97% (only line 23, strands_evals
      try-branch import; evaluate() BrPart=0, method CRAP 9.0 < 10);
      deps gate PASS (3 kept, 0 broken); duplication gate PASS (0 clones);
      aggregate lint FAIL 41 errors and aggregate complexity FAIL 13 rows
      are pre-existing baseline in untouched production files (benchmarks
      lint subset unchanged at baseline 10; FinalPriceEvaluator class row
      CRAP 10.0 at cc10 is structural) — not introduced or claimed green;
      mutation NOT RUN (benchmarks absent from [tool.mutmut] source_paths,
      pyproject/uv.lock diff empty; no mutant-kill claim for evaluator.py)
loops: 0 consumed (cleaner clean-as-is, architect PASS, hardender PASS
      no-edit, QA PASS first pass — no cause looped)
pending: ACC-051 leg 5 strict-xfail removal + identity strengthening at
      phase 4.4 in its plan-14 home (test_profiles.py); cause label
      point:leg5, owner 4.4. Aggregate complexity/lint reds remain
      baseline-owned (production refactor / 4.7), evaluator class-row
      CRAP 10.0 included. Tolerance boundary unpinned beyond diff-0 vs
      diff-3.10 (no nonzero <=0.01 oracle pair constructible — QA residual)
risks: catalog-scaleup slice moving frozen literals 205.15/208.25 breaks
      ACC-050 assertion strings — coordinator sequences merges; leg-5
      XPASS flip at 4.4 is intentional and loud by design
```
