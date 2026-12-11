# Plan 20 — Ledger Mutation Hardening (Tests + Behavior-Identical Refactor)

**Worktree/branch:** `slice/ledger-hardening` @ `fca4d9e` · **Target:** `packages/shared-python/src/shared_python/in_memory_ledger.py`
**Goal:** Kill surviving/unchecked mutants in `InMemoryLedger` via new tests only; no behavior change.
**Baseline (verbatim):** `mutation gate: survived=0 unchecked=110`, FAIL — all 110 in `set_cap`/`reserve`/`settle`/`remaining`/`__init__`.
**Status:** Trivial specifier pass — no new behavior, no Gherkin delta.

## 1. No human freeze gate (rationale)

- Tests-only hardening: zero production, behavior, or specification change; production code untouched.
- Frozen acceptance ACC-001…066 (`features/*.feature`, Plan 14) is unaffected; no Gherkin delta proposed.
- ADR 0005 item 3 (frozen human acceptance before coding) gates behavior changes, not test-only mutant killing.

## 2. Scope guards

- Allowed: new `tests/test_ledger_hardening.py` + this plan doc (`docs/plans/20-ledger-hardening.md`). §7 later authorized a behavior-identical refactor of `in_memory_ledger.py` only (human decision (a)).
- Forbidden edits: `apps/**`, `packages/**/src/**`, `features/**`, root `pyproject.toml`/`uv.lock`, `scripts/gates/**`.
- Exercise only the public API; do not reach into private state to force a pass.

## 3. Public-API surface to exercise

Methods: `set_cap`, `reserve`, `settle`, `remaining`.

- Cap boundary: reserve exactly at cap, just over cap, and after cap is exhausted.
- Reserve-over-cap: rejected (`False`, remaining unchanged); partial reserves accumulate correctly.
- Settle-after-reserve: success charges spent and releases reservation; failure releases without charging.
- Double-settle: second settle of same `tool_use_id` is a no-op (no double charge/release).
- Idempotent reserve: re-reserving same `tool_use_id` returns success without double-counting.
- Unknown task: pin current observable behavior for `remaining`/`settle`/`reserve`; do not fix here (see §5).
- Arithmetic/invariants: `remaining = cap - spent - reserved` after every operation; exact `Decimal` amounts.
- `Decimal(str(x))` semantics: amounts/caps via `str(float)` (e.g. `0.1` arithmetic without binary-float drift).

## 4. Exit criteria (all required)

- Mutation gate: `survived=0 unchecked=0` / PASS (from baseline above).
- Test gate: PASS.
- Touched-scope CRAP < 10 (production untouched; test scope only).
- QA: PASS on diff + gate output (clean-context reviewer, not the author).
- Then human-authorized commit + push of `slice/ledger-hardening` + PR — never main, never merge.

## 5. Sequence and loop rule

1. Coder adds `tests/test_ledger_hardening.py` against §3 only.
2. Run mutation + test gates; capture verbatim output for QA.
3. QA reviews diff + gates in clean context; failures loop back to coder.

- Max 2 loop-backs per cause, then escalate to `gauntlet_main`/human with gate output.
- STOP rule: a survivor revealing a real production bug = stop, escalate with evidence; no production fix in this slice.
- No scope expansion without returning to planning (§2).

## 6. Execution record (2026-12-11, gauntlet_main)

Sequence executed: specifier (this note) → coder → cleaner → architect →
hardender → qa, clean context per role; downstream reviewers got diff +
raw gates only.

**Diff:** 2 new untracked files, zero production edits (`git diff HEAD` empty):
`tests/test_ledger_hardening.py` (811 lines, 75 tests) + this plan doc.

**Gates (verbatim, principal-run on final tree):**

- Baseline (before): `mutation gate: survived=0 unchecked=110` / `FAIL`
- After: `mutation gate: survived=5 unchecked=0` / `mutation gate: FAIL`;
  `test gate: PASS` (497 passed, 50 skipped; `in_memory_ledger.py` 100% coverage);
  `deps gate: PASS` (3 contracts kept); touched-scope CRAP max 3.0 < 10.

**Survivors (all in `in_memory_ledger.py`, all other 105 ledger mutants killed):**

```
set_cap__mutmut_16   reserve__mutmut_6   reserve__mutmut_8
reserve__mutmut_35   reserve__mutmut_37
```

**Adjudication (3 independent roles — coder, hardender, qa — all concur):**
all 5 are true equivalent mutants: redundant `.get`/`setdefault` defaults
(lines 27/34/45) that are unreachable/unobservable through the public API
(`set_cap` inserts into `_caps/_spent/_reserved/_reservations` atomically
under one lock; `reserve` raises `KeyError` on unknown tasks before `cap`
is used; `settle`/`reserve` read reservations via `.get(task_id, {})` /
`setdefault(task_id, {})`, making an empty entry indistinguishable from a
missing one). Hardender ran differential transcripts (byte-identical) and
300-trial concurrency; the only distinguishing trick found (per-call
varying `__hash__` key) violates the dict-key contract and was rejected.

**QA verdict: BOUNCE** — cause: mutation gate red. Loops: 1/2 for cause
"mutation-gate-red"; a loop-back to coder for more tests is proven futile
within scope guards, so work stops and escalates (protocol §Budgets).

**Pending human decision (pick one):** (a) authorize a production-refactor
slice removing the redundant defaults (behavior-identical, kills mutants
structurally); (b) successor-ADR/waiver amending the exit criterion for
documented equivalent mutants; (c) explicitly authorize white-box/
stateful-hash tests accepting brittleness. **Not committed, no PR** —
delivery requires QA PASS, which requires one of the above.

## 7. Refactor closure (human decision (a), 2026-12-11)

Human chose (a): same-branch behavior-identical refactor of
`in_memory_ledger.py` only, superseding the tests-only guard for that file.
Loop 1 (escalation) closed by this decision; refactor + re-QA is its fix.

**Rationale:** the §6 equivalence proofs rest on one invariant — `set_cap`
inserts `_caps`/`_spent`/`_reserved`/`_reservations[task_id]` atomically
under one lock and task keys are never deleted. The refactor makes that
invariant structural instead of defensive:

- `reserve`: `_caps[task_id]` direct (unknown task still raises
  `KeyError(task_id)`, now from `_caps` — same type/args); reservations
  read/written via `self._reservations[task_id]` direct.
- `settle`: explicit `task_id in self._reservations` membership branch
  (unknown task → empty mapping → `amt == 0` guard → silent no-op, exact
  prior semantics; an early-return form created a new equivalent mutant
  `settle__mutmut_11` and was rejected by the coder).
- `remaining`: explicit `task_id not in self._caps` branch returning
  exactly `0.0`, then direct-index arithmetic (negative remaining kept).
- `set_cap`: unchanged (`setdefault` preserves spent/reserved/reservations
  on re-`set_cap`); with direct-index readers, the former key→`None`
  mutant `set_cap__mutmut_16` is now killable (and died).
- No API/signature change; zero test edits (all 75 pre-existing tests green
  unweakened, 100% ledger branch coverage incl. new branches).

**Gates after refactor (verbatim, principal-run, clean `mutants/` cache —
mutmut 3.10 reuses stale per-mutant status when a file hash is unchanged,
so evidence runs delete the cache):**

```
test gate: PASS
mutation gate: survived=0 unchecked=0 (detail: scripts/gates/artifacts/mutation.txt)
mutation gate: PASS
```

Repo-wide 764/764 mutants killed; `in_memory_ledger` scope survived=0
unchecked=0. Downstream sequence: cleaner → architect → hardender
(clean-cache re-run) → QA clean re-review → commit/push/PR on QA PASS.
Pre-existing complexity-gate FAIL in untouched buyer-api/benchmarks code
(14 functions ≥ CRAP 10) is outside this slice; ledger max CRAP 3.0.
