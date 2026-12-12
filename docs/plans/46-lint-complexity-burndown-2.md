# 46 — Lint/complexity burndown II: benchmarks slice (behavior-preserving)

> **Status:** draft spec for human freeze review. Human authorization
> 2026-12-12 via coordinator brief (Plan 41 §3.5 item 5) IS the gate
> approval for the scope listed here; no further human question is
> requested. Recorded baseline is the principal's 2026-12-12 run,
> independently re-verified read-only by the specifier (scoped ruff,
> `radon cc --json benchmarks`, existing gate artifacts).

## 1. Goal, binary exit, guards

### Goal

Bring the remaining lint and complexity gates to PASS with
**behavior-preserving changes only** (`benchmarks/**`): safe lint
fixes plus extraction of existing logic into smaller functions.
No new behavior, no changed outputs, no changed assertions.

### Binary exit criteria (all must hold)

- `./scripts/gates/check.sh` summary shows **lint PASS** and
  **complexity PASS**, and test/deps/duplication/mutation remain
  **PASS** (repository-wide exit 0; mutation full run is long —
  default `MUTATION_TIMEOUT_SECONDS=900` in `mutation.sh`).
- Scoped lint first: `uv run ruff check benchmarks apps/buyer-api`
  → `All checks passed!`
- Complexity: `scripts/gates/artifacts/crap.json` contains no row
  with CRAP ≥ 10 (ceiling is strict `< 10`, ADR 0005 item 2).

### Baseline (principal 2026-12-12, verbatim)

- lint FAIL 7 errors: `benchmarks/evaluator.py` I001, F401
  `statistics.mean` unused, F401 `typing.Any` unused;
  `benchmarks/run.py` RUF100 unused `noqa` ×3 (lines ~46, 51, 136),
  ASYNC230 blocking `open()` in async context line ~250.
- complexity FAIL 3 rows: `benchmarks/run.py:224 main` CRAP 17.18
  cc4 cov 6.2%; `benchmarks/run.py:187 aggregate` CRAP 13.05 cc13
  cov 93.3%; `benchmarks/evaluator.py:37 FinalPriceEvaluator`
  CRAP 10.0 cc10 cov 100%.
- test PASS (1675), deps PASS, duplication PASS thin (10 clones),
  mutation PASS on main per Plan 41 (timed out locally at 120s in
  the principal run; full run later).

### Guards

- Touch **only** `apps/buyer-api/**` and `benchmarks/**`, plus this
  plan doc. Buyer scope is currently lint-clean (verified: scoped
  ruff over `benchmarks/run.py benchmarks/evaluator.py apps/buyer-api`
  reports findings only in `benchmarks/`), so **zero buyer edits are
  expected**; any buyer hunk must be justified in the cleaner handoff.
- Do **not** touch: `apps/seller-api/**`, `infra/**`, `apps/web/**`,
  `packages/**`, `features/**`, root `pyproject.toml`/`uv.lock`,
  `tests/test_seller_hardening.py`, `scripts/gates/**`, `.kilo/**`,
  `DONT-MODIFY-desafio-agentic-payments-x402.md`.
- **No threshold relaxation** (CRAP ceiling stays <10; lint rule
  selection unchanged) and **no `noqa` suppressions to hide
  complexity** (adding `noqa: C901`, `noqa: ASYNC230`, etc. is
  forbidden). Removing the 3 unused `noqa: E402` directives is a
  safe lint fix, not a suppression. Existing `# type: ignore` and
  `# pragma: no cover` comments stay untouched.
- Allowed change shapes only: extract functions/methods/classes,
  rename, simplify, safe lint fixes, and behavior-pinning tests
  under `benchmarks/tests/` added **before** the refactor (§5).

### Behavior-preserving proof obligations (Plan 33 pattern)

Every hunk must carry a local semantic-identity proof the reviewer
can check from gate output + diff alone: same file content bytes,
same printed lines and ordering, same exceptions at the same
points, same evaluation laziness/order (§3.2). The test gate is
the arbiter; a model summary never replaces gate output (ADR 0005).

## 2. Lint inventory (7) — safe fix + semantic-identity proof

Scope of the lint gate (`scripts/gates/lint.sh`):
`uv run ruff check apps packages benchmarks`. All 7 findings are
in `benchmarks/`; the other scopes are already clean.

### 2.1 `benchmarks/evaluator.py` — I001 + F401 ×2 (lines 13–19)

- **I001 (import sort):** `shared_python.oracle` sorts before
  `shared_python.schemas`. Pure reordering of top-level imports;
  nothing executes between them; both modules are leaf imports
  already loaded by consumers. Identical objects bound.
- **F401 `statistics.mean` (line 15):** remove the import. Proof:
  `mean` has zero call sites in `evaluator.py` (the module never
  aggregates; `run.py` has its own `mean` import, untouched).
- **F401 `typing.Any` (line 16):** remove the import. Proof: `Any`
  has zero occurrences in `evaluator.py` outside the import line
  (annotations use the strands-eval stub types only).
- `from __future__ import annotations` stays first. After removal
  the import block is: future → oracle → schemas. Ruff
  `--fix`-equivalent, applied by hand.

### 2.2 `benchmarks/run.py` — RUF100 ×3 (lines 46, 51, 136)

Each is `unused noqa directive (non-enabled: E402)`: E402 is not
in the enabled rule set, so the directives suppress nothing.

- Line 46: `from strands_evals import Case, Experiment  # noqa: E402`
- Line 51: `from evaluator import FinalPriceEvaluator  # noqa: E402`
- Line 136: `from strands_evals.extractors import tools_use_extractor  # noqa: E402`

Fix: delete the three trailing comments only. Proof: removing a
comment cannot change execution; ruff itself certifies the
directives are inert (non-enabled rule). The late imports
themselves stay exactly where they are (after the `sys.path`
bootstrap at lines 22–25) — **do not move imports**, that would
be a behavior change risk for no lint gain.

### 2.3 `benchmarks/run.py:250` — ASYNC230 (blocking `open()` in async `main`)

Current code (lines 249–252):

```python
os.makedirs("benchmarks", exist_ok=True)
with open("benchmarks/results.json", "w") as f:
    json.dump(rows, f, indent=2)
print("\nWrote benchmarks/results.json")
```

**Preferred fix (also the `main` CRAP extraction, §3.3):** extract
a sync helper and await it off-thread:

```python
def _write_results(rows, path="benchmarks/results.json") -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)  # see note
    with open(path, "w") as f:
        json.dump(rows, f, indent=2)
```

called from `main` as `await asyncio.to_thread(_write_results, rows)`,
followed by the unchanged `print("\nWrote benchmarks/results.json")`.

Semantic-identity obligations:

- Same default path `"benchmarks/results.json"` (relative to cwd —
  preserve the cwd-relative semantics exactly; do **not** "fix" it
  to REPO_ROOT-relative, that is a behavior change).
- Same `makedirs(..., exist_ok=True)` before the write; same
  `json.dump(rows, f, indent=2)` → byte-identical file content for
  the same `rows` list object in the same order.
- Ordering preserved: table prints (§3.3 `_print_summary`) happen
  before the write; the final `Wrote ...` print happens **after**
  the awaited write completes — identical observable sequence.
- Exceptions: an `OSError` from makedirs/open still propagates at
  the same observable point (after table prints, before the final
  print); `asyncio.to_thread` re-raises in the awaiting coroutine.
- The `path` parameter exists only so the pin test (§5) can write
  to `tmp_path` without touching the repo file; the default keeps
  CLI behavior identical. If `os.path.dirname(path)` handling is
  added, it must be a no-op for the default path
  (`os.makedirs("benchmarks", exist_ok=True)` semantics) — or
  simpler: keep the literal `os.makedirs("benchmarks", exist_ok=True)`
  inside the helper when using the default and let tests chdir
  (§5). Cleaner picks one, states it in the handoff.

Alternatives weighed and rejected:

| Alternative | Verdict |
|---|---|
| `await asyncio.to_thread(_write_results, rows)` | **Chosen.** Truly non-blocking (lint intent honored), matches the existing `asyncio.to_thread(run_case, ...)` pattern in the same function, ordering/exceptions preserved (above). |
| Sync `_write_results(rows)` called directly from async `main` | Acceptable fallback only: removes the lexical ASYNC230 finding but still blocks the event loop; acceptable here because `main` is a CLI entry near exit with no concurrent tasks after collection — but weaker than `to_thread`, use only if `to_thread` complicates the pin test. |
| `aiofiles` | Rejected: new dependency; root `pyproject.toml`/`uv.lock` are out of scope. |
| `pathlib.Path.write_text(...)` | Rejected: still blocking I/O; merely evades the rule's pattern — concealment, not a fix. |
| `# noqa: ASYNC230` | Forbidden by the brief (§1 guards). |

Duplication/mutation implications: one helper, no copied code;
`benchmarks` is outside mutmut scope (§4), so no mutant surface.

## 3. Complexity inventory (3 rows) — root cause + extraction plan

Gate mechanics (`scripts/gates/complexity.sh` → `crap.py`): radon
cc per function/block over `SOURCE_DIRS` (includes `benchmarks`);
per-row coverage from `coverage.json` lines inside the block's
line range; `CRAP = cc²·(1−cov)³ + cc`; FAIL if any row ≥ 10.
Requires the test gate to have produced `coverage.json` first.
Radon counts +1 per branch: `for`, `if`, comprehension, genexp,
conditional expression, boolean operator.

CRAP arithmetic used below (solved from the formula):

- cc1: CRAP ≤ 2 even at 0% coverage → always PASS.
- cc4: PASS iff cov > 27.9% (`16(1−cov)³ < 6`).
- cc10/cc13: FAIL even at 100% coverage (CRAP = cc) → cc must drop.

### 3.1 `benchmarks/run.py:187 aggregate` — cc13, cov 93.3%, CRAP 13.05

Exact cc accounting (verified by radon probe; sums to 13):

| Source | + |
|---|---|
| base | 1 |
| `for case, result in zip(...)` | 1 |
| `if not result.commits: continue` | 1 |
| `if expected is not None` | 1 |
| pass-results listcomp `[evaluate_result(c, r) for ...]` | 1 |
| inner listcomp `[1.0 if p["test_pass"] else 0.0 for p in ...]` | 1 |
| conditional expr `1.0 if ... else 0.0` | 1 |
| `mean(...) if pass_results else 0.0` | 1 |
| `mean(actual_prices) if actual_prices else 0.0` | 1 |
| `mean(expected_prices) if expected_prices else 0.0` | 1 |
| genexp `sum(r.spend_usdc for r in results)` | 1 |
| genexp `sum(len(r.blocked_calls) for r in results)` | 1 |
| case-results listcomp | 1 |

Coverage note: 93.3% already — the missing line is 192 (the
no-commits `continue`), i.e. the empty-commits branch is untested.
Coverage cannot save cc13; extraction must cut cc.

**Extraction plan (concrete names):**

1. `_average_or_zero(values) -> float` — `mean(values) if values else 0.0`
   (cc2). Shared by all three mean sites; preserves the exact
   `0.0` fallback and `mean` call (no `statistics` behavior change).
2. `_price_averages(cases, results) -> tuple[float, float]` —
   contains the price loop verbatim (for + no-commits + expected
   check), returning `(_average_or_zero(actual_prices),
   _average_or_zero(expected_prices))` (cc ≈ 6 incl. the two
   `_average_or_zero` calls at 0 extra branches; loop branches 3).
3. `_pass_rate(pass_results) -> float` —
   `_average_or_zero([1.0 if p["test_pass"] else 0.0 for p in pass_results])`
   (cc3: base + listcomp + conditional expr).
4. `_case_result_rows(cases, pass_results) -> list[dict]` — the
   case-results listcomp verbatim (cc2).

Resulting `aggregate`: base 1 + pass-results listcomp 1 + spend
genexp 1 + blocked genexp 1 = **cc4** → PASS at any cov > 27.9%
(current aggregate cov 93.3% carries over; the new helpers are
covered by the same call path plus the §5 gap tests → expected
CRAP ≈ 4.0–4.1 each). Helpers at cc2–3/CC6 need cov > 51.9% (cc6)
to > 20% (cc2); §5 tests cover every helper branch including the
currently-uncovered no-commits path.

Semantics to preserve exactly:

- **Zip order/truncation:** three separate `zip(cases, results)`
  passes in the same order; `case_results` zips `cases` with
  `pass_results` (whose length is already the truncated length).
  Helpers must not materialize or pre-zip differently.
- **Laziness:** `InvocationState(**result.invocation_state)`,
  `EXPECTED_COMMITS.get(_case_name(case))`, and
  `compute_final_price(...)` are evaluated **only** for results
  with commits, in loop order (a skipped result whose
  `invocation_state` is malformed must still not raise). Keep
  `_case_name(case)` inside the loop after the commits check;
  do not precompute names for all cases.
- `evaluate_result` calls happen in the same order with the same
  arguments; return-dict keys and types unchanged (`0.0` float
  fallbacks included).

Risks: duplication — helpers are shared, no copy-paste; mutation —
benchmarks not mutated (§4); the only real risk is reordering
side effects, mitigated by the §5 pin tests written **before**
the extraction.

### 3.2 `benchmarks/evaluator.py:37 FinalPriceEvaluator` — class cc10, cov 100%, CRAP 10.0

Root cause: radon emits a **class** block whose complexity for
this single-method class is method+1 (empirically verified:
`evaluate` cc9 → class cc10; fallback `EvaluationOutput` cc1 →
class cc2). `crap.py` scores the class row separately, so the
class fails at exactly 10.0 even though the `evaluate` method row
itself passes (cc9, cov 100%, CRAP 9.0). No coverage improvement
is possible — `evaluate` cc must drop by ≥1; target ≥3 for margin.

`evaluate` cc9 accounting (verified): base 1 + `or []` 1 +
commits listcomp 1 + comp-filter `if` 1 + `if not commits` 1 +
`or {}` 1 + `if abs(...) > TOLERANCE` 1 + score ternary 1 +
reason ternary 1.

**Extraction plan (concrete name):** module-level helper (not a
method — a method would feed back into the class block):

```python
def _select_last_commit(trajectory) -> dict | None:
    commits = [s for s in (trajectory or []) if s.get("name") == "commit_order"]
    return commits[-1] if commits else None   # cc4: base+or+comp+comp-if... see note
```

i.e. the `or []`, the filtered listcomp, and the empty check move
into `_select_last_commit` (expected cc4: base + `or` + listcomp +
comp-`if`; the cleaner confirms with radon and adjusts — the
contract is the *return contract*, not the exact internal shape).
`evaluate` becomes: `step = _select_last_commit(case.actual_trajectory)`;
`if step is None: return [fail output]` (replaces `if not commits`,
same branch count); everything else unchanged. Net `evaluate`:
9 − (`or` + listcomp + comp-`if`) = **cc6** → class cc7 → CRAP 7.0
at 100% cov (PASS needs cov > 60.5% at cc7; existing ACC-048/049
tests give ~100% — missing line is only the fallback-import line
23, outside the class range 37–87…90).

Preserved semantics: `None` trajectory and empty/non-commit
trajectories all funnel to the same
`EvaluationOutput(0.0, False, "Agent never called commit_order.")`;
last-commit-wins (`commits[-1]`) unchanged; `OrderCommit(**step["input"])`
still built in `evaluate` from the returned step. The fallback
stub classes (lines 21–34, `# pragma: no cover`) are **not**
touched.

Risks: if radon class aggregation for a multi-method class does
not drop as expected, the cleaner must not add helper *methods* —
keep helpers module-level and re-run `radon cc --json benchmarks`
to prove class cc7 before proceeding (§6 fallback).

### 3.3 `benchmarks/run.py:224 main` — cc4, cov 6.2%, CRAP 17.18

Root cause: pure coverage failure. cc4 = base + 2 fors +
1 for (print loop). `16·(1−0.062)³ + 4 ≈ 17.18`. PASS at cc4
needs cov > 27.9% — but `main` is deliberately untested (no test
calls it; `test_run.py` docstring excludes `main()`/`results.json`),
and testing `main` alone is brittle (live-agent pipeline). The
robust fix is extraction that both cuts cc and moves statements
into directly testable helpers:

**Extraction plan (concrete names):**

1. `async def _collect_rows(*, paid_tools=None, executor=None) -> list[dict]`
   — the double loop verbatim: per profile, per case, fresh
   `InMemoryLedger()`, `await asyncio.to_thread(run_case, ...,
   paid_tools=paid_tools, executor=executor)`, then
   `rows.append(aggregate(profile, per_profile, CASES))`. **cc3**
   (base + 2 fors). Must reference module globals `PROFILES` /
   `CASES` at call time exactly as today (so tests can monkeypatch
   them) and pass `paid_tools`/`executor` through unchanged.
2. `def _print_summary(rows) -> None` — header print + per-row
   f-string loop verbatim. **cc2** (base + for).
3. `def _write_results(rows, path="benchmarks/results.json")` —
   §2.3. **cc1**.

Resulting `main`:

```python
async def main(*, paid_tools=None, executor=None) -> None:
    rows = await _collect_rows(paid_tools=paid_tools, executor=executor)
    _print_summary(rows)
    await asyncio.to_thread(_write_results, rows)
    print("\nWrote benchmarks/results.json")
```

**cc1 → CRAP ≤ 2 even at 0% coverage.** Helpers: `_collect_rows`
cc3 tested directly (§5) → CRAP 3 at full cov; `_print_summary`
cc2, `_write_results` cc1 — all PASS with wide margin even if a
helper branch is missed. `if __name__ == "__main__": asyncio.run(main())`
(line 255–256) unchanged.

Preserved semantics: profile/case iteration order, fresh ledger
per case, `to_thread(run_case)` per case, aggregate call per
profile after its cases, print formats byte-identical, write
after prints, final print last (§2.3).

## 4. Mutation scope evidence

Root `pyproject.toml [tool.mutmut]`:

```toml
source_paths = ["src/shared_python", "src/sim_data", "src/seller_api", "src/buyer_api"]
runner = "python -m pytest -q"
```

`benchmarks/` is **not** in `source_paths` → mutmut generates no
`benchmarks` mutants; benchmarks changes cannot create survivors
or unchecked mutants, and added benchmarks tests can only add
kills for the mutated packages (runner runs the whole suite).
Consequences: **no root `*_hardening` mirrors are needed** for
this slice (Plan 41 §4 mirror rule applies to seller/buyer/shared
changes); pin tests live only under `benchmarks/tests/`, reusing
the existing basename `test_run.py` append-style (no new basename,
no collision risk). The mutation gate must still end PASS in the
final full run; a FAIL there is by definition caused by something
other than benchmarks mutants — escalate, do not relax (§6).

## 5. Behavior pinning — existing pins and gaps (tests BEFORE refactor)

Existing pins (cite in handoff; must stay green unmodified in
assertion terms):

- `test_evaluator.py`: ACC-048 ×4 (match, last-wins ×2 directions,
  agent-price ignored), ACC-049 ×3 (empty, non-commit-only, `None`
  trajectory), ACC-050 (mismatch reason exact string
  `"final_price: expected 205.15, got 208.25"`), ACC-051 legs.
  → fully pins `_select_last_commit`'s contract incl. `None` input.
- `test_run.py`: ACC-052 legs A–D (`test_acc052_spend_is_cap_minus_remaining_after_settling`,
  `test_acc052_zero_spend_when_nothing_settled`,
  `test_acc052_blocked_calls_counted_from_cancelled_trajectory`,
  `test_acc052_aggregate_total_spend_is_sum_of_run_spends`),
  object-case adapter tests, D5 35-combo smoke, Plan 29 injection
  legs. → pins `run_case`/`evaluate_result`/`aggregate` happy path.

Gaps the coder closes **before** refactoring (append to
`benchmarks/tests/test_run.py`; reuse `_case_by_name`,
`_commit_entry`, `_fake_factory`, `stub_trajectory` helpers — no
new verbatim fakes, duplication gate is thin at 10 clones):

1. **Aggregate edge branches:** (a) a result with `commits=[]`
   between committed results → skipped for prices, still counted
   in `pass_rate`/`case_results` via `evaluate_result` (covers
   line 192); (b) a committed result whose case name is absent
   from `EXPECTED_COMMITS` (synthetic case name) → expected price
   excluded, `avg_expected_price` over the rest (covers
   `expected is None`); (c) empty `results`/`cases` → `pass_rate`
   0.0, averages 0.0, totals 0 (covers all `_average_or_zero`
   fallbacks). Construct `RunResult`s via the existing fake-agent
   `run_case` path or direct `RunResult(...)` with a valid
   `invocation_state` dict — whichever the existing helpers make
   shorter; assert exact dict values, not just totals.
2. **`main()` end-to-end pin (pre-refactor behavior):**
   `monkeypatch.chdir(tmp_path)`; monkeypatch `bench_run.PROFILES`
   → `["all"]` and `bench_run.CASES` → one real case dict;
   monkeypatch `bench_run.run_case` with a fake returning a canned
   `RunResult` (commits = expected commit, `spend_usdc` known,
   `blocked_calls` known); `asyncio.run(bench_run.main())`;
   assert via `capsys` the exact header/row/`Wrote` lines and
   that `tmp_path/benchmarks/results.json` parses to the expected
   rows JSON. This pins print formats, ordering, cwd-relative
   path, and JSON shape **before** extraction; after extraction
   the same test must pass unchanged (it also covers the new
   helpers through `main`). Update the `test_run.py` module
   docstring sentence "no `main()` and no `results.json` write
   anywhere in this file" — it becomes false; replace with the
   tmp_path isolation statement.
3. **Helper-level pins land with the refactor** (allowed after,
   because they pin *new* surfaces, not pre-existing behavior):
   `_write_results(rows, path=str(tmp_path/"r.json"))` byte-exact
   content vs `json.dumps(rows, indent=2)`; `_print_summary`
   exact stdout for a two-row fixture; `_collect_rows` with the
   monkeypatched tiny PROFILES/CASES + fake `run_case` asserting
   fresh-ledger-per-case (distinct task ids per profile) and
   kwargs passthrough. If pin 2 proves impossible without live
   deps, escalate per §6 — do not silently drop it; pins 1+3 plus
   `main` cc1 (cov-immune) are the minimum acceptable substitute
   and must be recorded as a deviation.

No changes to existing test assertions; edits to existing tests
limited to the docstring correction in pin 2.

## 6. Verification sequence and escalation

Cleaner runs, in order (stop and loop back on any failure):

1. `uv run ruff check benchmarks apps/buyer-api` → all passed.
   (Optional `--fix` for the 6 `[*]` findings is permitted only
   after eyeballing the diff against §2; ASYNC230 is manual.)
2. `uv run radon cc --json benchmarks` → confirm `aggregate` cc4,
   `evaluate` cc6 / class cc7, `main` cc1, new helpers cc≤6.
3. `./scripts/gates/test.sh` → PASS; produces fresh
   `coverage.json` (complexity depends on it).
4. `./scripts/gates/complexity.sh` → PASS, 0 rows ≥10.
5. `./scripts/gates/duplication.sh` → PASS (watch: 10 clones vs
   0.8% threshold is thin — new tests must reuse helpers, §5).
6. Full `./scripts/gates/check.sh` → all PASS (mutation is the
   long pole; allow the 900s default, do not shorten to force a
   pass). `git diff` inspected hunk by hunk: only §2/§3 shapes.

**Escalation rule:** if a row cannot reach CRAP <10
behavior-preservingly within step cap 15, the cleaner stops and
hands off with the exact post-attempt numbers (cc/cov/CRAP per
row, radon output) — never relaxes a threshold, never adds a
`noqa`. Per-row fallbacks, in order:

- `aggregate`: split `_price_averages` further into a per-case
  `_actual_and_expected_prices(case, result) -> tuple[float|None, float|None]`
  (cc3) + `_average_or_zero` over non-None values — only if cc6
  helper coverage somehow stays ≤51.9% after pin 1.
- Evaluator class: additionally extract
  `_mismatch_reason(actual_price, expected_price, tolerance) -> str | None`
  (cc2) so `evaluate` drops to cc4–5; if the class row still does
  not drop, the helper placement is wrong — helpers stay
  module-level, never methods.
- `main`/`_collect_rows`: if the `main()` pin (pin 2) is dropped
  as a recorded deviation, `_collect_rows` still needs pin 3
  coverage (cc3 needs cov >20% — the 35-combo D5 smoke does not
  call it, so pin 3 is mandatory); `main` cc1 needs no coverage.
- ASYNC230: fallback is the direct sync `_write_results` call
  (§2.3 table); `asyncio.to_thread` is preferred, not mandatory.

## 7. Out of scope

- Any threshold, rule-selection, or `crap.py`/gate-script change.
- `apps/buyer-api/**` edits (expected zero), evaluator fallback
  stubs, `run_case`/`evaluate_result` logic, `_paid_tools`,
  `_OfflinePaidExecutor`, case/profile data, oracle/schemas.
- Making `results.json` path REPO_ROOT-relative; any CLI/output
  format change; any new dependency.
- Root test mirrors, `features/**` (frozen ACC-001…066 untouched),
  mutation-scope expansion proposals (record as follow-up only).
- Reformatting unrelated lines (no formatter sweeps beyond the
  §2 import block).

## 8. Outcome (executed 2026-12-12, branch `slice/burndown-2`)

- Gauntlet: specifier → coder pins (§5.1+§5.2, pre-refactor) → cleaner
  (§2+§3+§5.3; loop 1 for test-file cc13/cc10 rows, fixed by
  assertion-preserving cc reduction) → architect PASS (deps 4 kept)
  → hardender PASS (benchmarks outside mutmut `source_paths`, §4)
  → QA PASS (frozen `features/**` untouched; signatures/prints/JSON
  unchanged; 7 new tests, +7 vs baseline).
- Full `./scripts/gates/check.sh` exit 0: test PASS (1682 passed,
  13 skipped, TOTAL 99%), lint PASS (was 7 errors), complexity PASS
  (313 checked, 0 rows ≥10; was 3 rows), deps PASS, duplication PASS
  (10 clones, unchanged), mutation PASS (2682/2682, survived=0).
- Final cc: `aggregate` 4, `main` 1, `FinalPriceEvaluator` class 7
  (`evaluate` 6); helpers ≤6. No threshold relaxed, no `noqa` added
  (3 inert `noqa: E402` removed).
- Delivery blocker (coordinator/human): push of the new branch is
  blocked by the Plan 44 pre-push gitleaks hook full-ancestry scan —
  2 pre-existing false positives (sentinel dummies) in merged main
  commit `2975040` (`generic-api-key` at
  `apps/seller-api/tests/test_facilitator_adapter.py:240` and
  `tests/test_seller_hardening.py:1821`); this slice's range
  `main..HEAD` scans clean (`no leaks found`). Unblock options:
  human/coordinator `--no-verify` push (accepted residual,
  `.githooks/README.md`) or a sentinel allowlist entry in
  `.gitleaks.toml` (outside this slice's guards).
