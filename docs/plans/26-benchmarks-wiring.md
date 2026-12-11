# 26 — Phase 4.7 benchmarks wiring (working spec, human gate)

> **Status: APPROVED at human gate 2026-12-11 — D1(a) names + authorized
> mirror fix, D2/D5 fake-agent binding, D3 adapter+dedup, D4/D6 leg-5
> strengthening + zero delta (see §9 gate record).**
> Slice branch `slice/4-7-benchmarks-wiring` @ `12d7036` (= `origin/main`,
> verified 2026-12-11). Author: `gauntlet_specifier` (Plan 12 Phase 4 item 7;
> Plan 15 protocol). This file is the only deliverable of the specifier pass:
> no code, no `features/**` edit. Coder starts only after the human answers
> D1–D6 and the principal records the gate.
> Authority: ADR 0005 (frozen human acceptance before coding; pinned gates are
> the only truth; author ≠ reviewer), ADR 0001 (`compute_final_price` sole
> price truth; `commit_order` carries no prices), ADR 0004 (dependency
> direction), frozen ACC-048…052 (`features/006`, lines 133–165; Plan 14 map),
> Plan 04 §§3–5, Plan 08 §2.3, Plan 12 Phase 4 item 7 + exit criteria
> (acceptance green, CRAP <10 on touched lines, mutation no new survivors in
> scope, contracts respected, distinct reviewer), Plan 19 §2 (parallel-slice
> eligibility), Plan 22 (evaluator tests, leg-5 strict-xfail, §6 record),
> Plan 23 §§2.6/3, §10–13 (buyer composition; shared profiles stay empty by
> design there — D1 below is the decision to revisit that for 4.7).

**Human goal:** close the benchmarks wiring offline — `PROFILES` data truth
(ACC-051) and ledger-derived spend/blocked accounting in `run_case`
(ACC-052) — with deterministic tests only (fake agent, stubbed trajectory
extractor; no AWS, no live LLM, no seller), leaving the parallel 4.4c chat
session's `apps/buyer-api/**` untouched (read-only here).

## 1. Verified baseline (re-checked 2026-12-11 in this worktree)

| Fact | Evidence |
|---|---|
| Evaluator suite: 12 passed, 1 strict-xfailed (ACC-051 leg 5) | `uv run pytest benchmarks/tests/test_evaluator.py -q` → `12 passed, 1 xfailed`; mark at `test_evaluator.py:176–178` |
| `ruff benchmarks/` = 10 pre-existing errors (production `run.py`/`evaluator.py`); `run.py`+`profiles.py` subset = 8 | `uv run ruff check …` (baselines, not this slice's to fix beyond touched lines) |
| `profiles.py` ruff = 1 pre-existing RUF100 (unused `noqa` on the `SYSTEM_PROMPT` re-export import) | `profiles.py:6`; file is touched by D1, so the coder removes the unused `noqa` (`__all__` re-export keeps the import used) and verifies exit 0 |
| `PROFILES`: all five keys → `[]`, typed `dict[str, list]`, docstring "list of tool callables" | `profiles.py:1–14` |
| `shared_python` forbids `sim_data`/`seller_api`/`buyer_api` | `pyproject.toml:89–93` → shared profiles **cannot** hold buyer callables (dependency-direction proof for D1) |
| Buyer paid tools are `PaidTools` **methods** needing an injected `PaidCallExecutor`; no module-level bare callables exist | `tools.py:76–111` |
| `TOOL_PRICES_USDC` keys = `aggregator_coupons` 0.01, `store_applicable_coupons` 0.03, `shipping_quotes` 0.02 | `hooks.py:26–30`; verbatim per Plan 08 §2.3; order matches Plan 04 §4 |
| Buyer composition unpacks shared profiles + explicit `paid_tools` param | `agent.py:28,32–33,43–44`; Plan 23 §2.6 keeps shared lists empty and passes buyer lists explicitly |
| Buyer fake-Agent construction test survives name strings (membership asserts, copies guard) | `test_agent.py:277–306` (`list(v)` snapshot, `in` checks) |
| Root hardening mirror asserts the **exact** 3-free-tool list under default profile `all` → breaks under D1(a) | `tests/test_buyer_hardening.py:1513–1527` (assert at :1524) — out of this slice's allowed scope; escalation trigger (§3 D1) |
| `run_case` already wires cap−remaining spend + cancelled-entry blocked count | `run.py:105` (`blocked`), `:107` (`spend_usdc = meta.task_cap_usdc - ledger.remaining(...)`) |
| `strands_evals` not installed → trajectory extraction `ImportError` → `trajectory=[]` offline | `run.py:93–100`; verified `ModuleNotFoundError` |
| `CASES` are dicts; `run_case` reads `case.metadata/.name/.input` attributes; `main()` passes dicts directly → live loop would `AttributeError` | `cases.py:34–126`; `run.py:75,77–78,90,185–189` |
| Float: `0.06 - 0.02 == 0.04` is **False** (`0.039999999999999994`) | verified; ledger is `Decimal`-internal (`in_memory_ledger.py:24,80–82`) but the subtraction at `run.py:107` is float → approx assert (D2) |
| Frozen ACC-051 text (lines 152–158): profiles are the five names; "`public_only` has no paid tools while `all` contains exactly the three paid tools". ACC-052 (160–165): settled 0.04 of 0.06 cap → `spend_usdc` 0.04 from cap−remaining; blocked counted from cancelled trajectory entries | `features/006-oracle_commit_and_evaluation.feature` |
| Plan 14 ACC-051 home (`test_cases.py`/`test_profiles.py`, shared tests) does not exist; only `test_oracle.py`/`test_schemas.py` are there | `ls packages/shared-python/tests/` — home drift dispositioned in D4 |
| No `benchmarks/tests/test_run.py` today (ACC-052's Plan 14 home, "create") | `ls benchmarks/tests/` = `conftest.py`, `test_evaluator.py` |
| `benchmarks` is in coverage source but **not** in mutmut `source_paths` | `pyproject.toml:49` vs `:73–80` (mutation note §5) |

## 2. Scope guards (exact)

- **Allowed:** `benchmarks/**` (`run.py` adapter/dedup edits per D3;
  new `benchmarks/tests/test_run.py`; leg-5 edit in
  `benchmarks/tests/test_evaluator.py`; `benchmarks/tests/conftest.py` only
  if D2 import mechanics require it); **contents only** of
  `packages/shared-python/src/shared_python/profiles.py` (docstring, type,
  values — no other shared file); `docs/plans/26*` (this spec; principal
  appends the exit record per Plan 22 §6 / Plan 23 §10 precedent).
- **Forbidden:** `apps/buyer-api/**` (read-only here — owned by the parallel
  4.4c session; never edit buyer code from this slice), all other package
  `src` (`cases.py`, `schemas.py`, `in_memory_ledger.py`, oracle, sim-data),
  `features/**` (frozen text and steps), root `pyproject.toml`/`uv.lock`,
  `scripts/gates/**`, root `tests/**` mirrors (hardender/coordinator-owned;
  D1 escalation), `.kilo/**`, `kilo.json`, `AGENTS.md`.
- **Parallel-slice note (Plan 19 §2):** this slice is path-disjoint from
  4.4c except for the *data* coupling in D1 (shared `PROFILES` values are
  consumed by `agent.py:43`). That coupling is exactly why D1 carries an
  integration gate rather than a unilateral merge.

## 3. Decisions (recommendation-first; human answers D1–D6)

### D1 — `PROFILES` representation: RECOMMEND (a) name strings, sequenced

**Recommend (a):** shared `PROFILES` holds **paid-tool name strings,
verbatim** (`aggregator_coupons`, `store_applicable_coupons`,
`shipping_quotes` — Plan 08 §2.3 names = `TOOL_PRICES_USDC` keys =
Plan 04 §4 order). Type becomes `dict[str, list[str]]`; docstring is
rewritten to "list of paid-tool names; resolution to callables is the
composition root's job (buyer composition / benchmarks), never a
`shared_python` import of `buyer_api`". Exact contents:

| Profile | Contents |
|---|---|
| `public_only` | `[]` |
| `plus_aggregator` | `["aggregator_coupons"]` |
| `plus_applicable` | `["store_applicable_coupons"]` |
| `plus_shipping` | `["shipping_quotes"]` |
| `all` | `["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]` |

**Dependency-direction proof:** `pyproject.toml:89–93` forbids
`shared_python` → `buyer_api`, and buyer paid tools are executor-bound
methods (`tools.py:76–111`) with no bare callables to import even if the
contract allowed it. Names are the only representation shared code can
carry; every consumer resolves names in its own layer. In-slice consumers:
`run.py` iterates keys only (`:183`) — unaffected; `run_case` passes the
profile *name* to `build_agent` (`:89`) — unaffected offline (fake agent).

**Buyer effects (verified, stated honestly):**

1. `test_agent.py:277–306` construction test still passes under (a):
   it snapshots `{k: list(v)}`, asserts membership, and asserts composition
   does not mutate `PROFILES` — all hold for name strings.
2. `tests/test_buyer_hardening.py:1524` **fails** under (a): default
   profile is `all`, so the captured tools list gains the three name
   strings and the exact-equality assert breaks. That file is outside
   allowed scope → **escalate with this evidence; never edit it (or buyer
   code) from this slice.** The mirror update (expected list = 3 free +
   3 names during the interim, then bound-method names after 4.4c) is a
   coordinator/hardender integration action.
3. Real-strands friction: `build_agent` unpacks `*PROFILES[profile]`
   into `Agent(tools=[...])` (`agent.py:43`). Strings are not valid
   stranded tool specs; a *real* `Agent` construction with a non-empty
   profile will likely reject them — invisible to fake-Agent tests.
   Resolution (name → bound `PaidTools` method per profile, dropping or
   guarding the raw unpack) belongs to 4.4c composition. If the human
   wants certainty before merge, the coder runs a construction-only probe
   (real `strands.Agent`, profile `all`, no invocation/network) in scratch
   and records the outcome; a raise is escalation evidence, not a license
   to edit `agent.py`.

**Integration sequencing (part of the decision):** recommend merging this
slice **only after, or atomically with,** 4.4c's name resolution in buyer
composition (and the authorized mirror update). Merging earlier leaves a
known window: fake-Agent buyer tests green except the named mirror assert,
real-Agent construction with paid profiles broken. The slice branch itself
can be fully green on benchmarks scope before that merge gate.

**Alternative (b) — shared stays empty; benchmarks-local resolved
profiles.** Zero buyer risk; root test gate stays green; ACC-052 still
bound. Cost: ACC-051's frozen subject is the shared profile factor
(Plan 04 §4, Plan 14 home `test_profiles.py`), so leg 5 would either stay
strict-xfailed indefinitely (ACC-051 never closed — contradicts Plan 22 §3's
"on XPASS remove mark and strengthen" disposition) or be re-pointed at
benchmarks-local data, which the frozen text does not say. If the human
chooses (b) for immediate root-gate green, D6's conditional delta becomes
mandatory. **(c)** considered: shared names *plus* a benchmarks-local
callable alias — rejected as dual-source drift (two places can disagree;
the deps gate cannot see it).

### D2 — ACC-052 binding in `benchmarks/tests/test_run.py`: RECOMMEND fake-agent path, no refactor

**Recommend:** zero production refactor for ACC-052. Tests drive the real
`run_case` with two seams, both test-side:

1. **Fake agent** via `monkeypatch.setattr("run.build_agent", fake_factory)`.
   The fake is callable as `agent(prompt, invocation_state=...)`
   (`run.py:90`), exposes `.messages` and `.state` (dict-like, `:113`),
   and inside `__call__` seeds the passed ledger: `reserve`+`settle`
   0.01 (`aggregator_coupons`) + 0.03 (`store_applicable_coupons`) =
   **0.04 settled** under the case's 0.06 cap, keyed by
   `invocation_state["task_id"]` (the `bench-<case>-<profile>` id from
   `run.py:78`; cap already set at `:84` before the call).
2. **Stubbed extractor** via `sys.modules`: inject fake
   `strands_evals` / `strands_evals.extractors` modules whose
   `tools_use_extractor.extract_agent_tools_used_from_messages(messages)`
   returns a canned trajectory (the shape documented at `run.py:92`:
   `{"name","input","cancelled"?}`). This exercises the real blocked-count
   (`:105`) and commit-parse (`:102–104`) code with no
   `strands_evals` install and no production change.

**Legs:** (A) spend: settled 0.04 / cap 0.06 →
`result.spend_usdc == pytest.approx(0.04)` — approx is mandatory, float
subtraction at `:107` gives `0.039999999999999994` (verified §1);
(B) zero-spend: fake settles nothing → `spend_usdc == 0.0` exactly and
ledger `remaining` unchanged; (C) blocked: canned trajectory with two
`cancelled` entries + one `commit_order` → `len(result.blocked_calls) == 2`,
`len(result.commits) == 1`, and (independent of ledger) spend still
ledger-derived; (D) optional aggregate leg: `aggregate(...)`
`total_spend_usdc` equals the sum of `run_case` spends (`run.py:167`),
driven with real case names (see D3 — `EXPECTED_COMMITS.get(case.name)`
at `:132/:153` requires real names). No AWS/live LLM/seller anywhere.

**Rejected alternative:** extracting `_trajectory()`/`_spend()` helpers from
`run.py` purely for testability. Allowed only if the coder demonstrates the
`sys.modules` stub cannot work (loop rule §6 governs); any extraction is
then minimal (move-only, ≤ ~15 lines) — explicitly **not** a CRAP refactor
of `aggregate` (182) or `run_case` (56), which stay baseline-owned (§5).

### D3 — `CASES` dict-vs-object adaptation: RECOMMEND minimal `run.py` adapter + shared `RunResult` dedup

**Recommend (i):** a single normalize helper in `run.py` (e.g.
`_case_fields(case) -> (name, input, metadata)`) accepting either a dict
(`case["name"]` etc., the `CASES` shape in `cases.py:34–126`) or an object
with attributes (the `strands_evals.Case` shape when installed). Apply it
at every attribute-access site: `run_case` (`:75,77–78,90`),
`evaluate_result` (`:132`), `aggregate` (`:153,171`). `main()` keeps
passing dicts (`:185–189`) and now works shape-wise; live execution still
needs a model/`strands_evals` and stays out of gates (D5). Object cases
behave identically (same field reads) — no behavior change for the
installed-library path.

**Severable dedup (Plan 14 F8 tidy-up for 4.7):** replace the local
`RunResult` class (`run.py:53–70`) with the shared schema
(`schemas.py:70–77`, identical fields; ACC-047 home) imported from
`shared_python`. `run_case` already supplies every field, so pydantic
validation runs on construction — pinned by the D5 smoke. If the coder hits
real friction, defer the dedup alone (keep the local class) and record it;
the adapter is not blocked by it. Dropping the unused
`invocation_state_for` import (`run.py:39`) in the same touched lines is a
permitted micro-tidy, not required.

**Rejected alternative (ii):** duck-typed test cases only, leaving
`main()` broken-live. The adapter is ~10 lines at already-touched sites and
the smoke (D5) pins the real `CASES` dicts; (ii) would leave a known
`AttributeError` path as the slice's legacy.

### D4 — Leg-5 strengthening: RECOMMEND remove strict-xfail, pin exact identity

In `benchmarks/tests/test_evaluator.py`: delete the
`@pytest.mark.xfail(strict=True, …)` mark (`:176`) and replace the
`len == 3` assert with **exact ordered identity for all five profiles**
(the D1 table, Plan 04 §4 order): `public_only == []`,
`plus_aggregator == ["aggregator_coupons"]`,
`plus_applicable == ["store_applicable_coupons"]`,
`plus_shipping == ["shipping_quotes"]`,
`all == ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]`.
Legs 1–4 (cases valid, expected commits, five names, `public_only` empty)
are unchanged and stay green under D1(a). **Recommended second leg:**
cross-check `set(PROFILES["all"]) == set(TOOL_PRICES_USDC)` importing
`buyer_api.hooks` in the test (benchmarks already imports `buyer_api` —
`run.py:38–42` precedent; `hooks.py` is strands-lazy, offline-safe). This
guards future rename drift between the two literals; if the coder finds
import friction, the literal identity asserts already pin the names and
the cross-check is dropped with a note.

**Sequence note (XPASS semantics):** populate `profiles.py` and remove the
mark in the same coder pass, before any gate run — landing profiles first
makes strict-xfail XPASS-fail loudly (Plan 22 §3/§6 design). That loud
failure is the intended signal, not a blocker.

**Home drift disposition (residual, coordinator-owned):** Plan 14 maps
ACC-051 to shared `test_cases.py`/`test_profiles.py` (sub 4.1), which do
not exist (§1). Creating them is outside this slice's allowed scope
(only `profiles.py` contents in shared). This slice pins ACC-051 in
`benchmarks/tests/test_evaluator.py` (Plan 22 supplement home); the
Plan 14-home creation is recorded as a residual/coordinator item, not
silently claimed done.

### D5 — Runner smoke scope: RECOMMEND offline-deterministic only

In scope (all in `benchmarks/tests/test_run.py`, fake agent + stubbed
extractor): drive `run_case` over the **real `CASES` dicts × the five
profile keys** (5×7 shape, default fake settles nothing → `spend_usdc`
0.0, canned commit parsed) to pin the D3 adapter and cap plumbing from
`CaseMetadata` (`run.py:75–84`); assert each result is a complete
`RunResult` (all fields present — ACC-047 shape via construction).
**Out of gates:** `main()`, `benchmarks/results.json` (`run.py:199–202`),
real `strands.Agent` construction/invocation, any live model, AWS, or
seller call. No test invokes `main` or writes `results.json`.

### D6 — Gherkin delta: RECOMMEND zero

**Recommend zero delta.** Under D1(a), frozen ACC-051 text
("`public_only` has no paid tools while `all` contains exactly the three
paid tools") binds literally: the three verbatim paid-tool *names* are
what `all` contains, resolution to callables being a composition concern
the frozen text never mentions. ACC-052's two clauses bind directly to
D2 legs A/C. No reading requires new frozen text.

**Conditional (only if the human picks D1(b)):** a draft delta would be
required to scope ACC-051 to benchmarks-resolved profiles, e.g. replacing
"`all` contains exactly the three paid tools" with "`all` resolves to
exactly the three paid tools in the benchmark runner". Draft only — shown
here for the human's freeze decision, **not applied**; editing
`features/**` requires the recorded human freeze (specifier rule).

## 4. ACC → test mapping (ACC-048…052 legs)

| ACC | Leg | Home | Disposition in this slice |
|---|---|---|---|
| 048 | oracle match ≤0.01 passes; last-commit-wins both ways; agent price ignored | `test_evaluator.py` (4 tests, Plan 22) | unchanged, non-regression |
| 049 | no commit (empty / non-commit / `None` trajectory) fails explicitly | `test_evaluator.py` (3 tests) | unchanged, non-regression |
| 050 | mismatch >0.01 reports oracle 205.15 vs 208.25 | `test_evaluator.py` (1 test) | unchanged; literals `205.15/208.25` are frozen ACC-041 rows — catalog moves break loudly (risk §7) |
| 051 legs 1–3 | 7 cases valid metadata; expected commit each; five profile names | `test_evaluator.py` (3 tests) | unchanged, pass today and after |
| 051 leg 4 | `public_only` no paid tools | `test_evaluator.py` | unchanged (`[]` under D1(a)) |
| 051 leg 5 | `all` = exactly the three paid tools | `test_evaluator.py` | **strengthened (D4):** strict-xfail removed; exact ordered identity ×5 profiles (+ optional `TOOL_PRICES_USDC` cross-check) |
| 052 leg A | settled 0.04 of 0.06 cap → `spend_usdc` 0.04 (cap−remaining) | `test_run.py` (new) | fake-agent seed; `pytest.approx(0.04)` |
| 052 leg B | zero settle → spend 0.0 | `test_run.py` | fake-agent no-seed |
| 052 leg C | blocked counted from cancelled trajectory entries | `test_run.py`, stubbed extractor | canned trajectory, 2 cancelled + 1 commit |
| 052 leg D (optional) | `aggregate` `total_spend_usdc` = Σ spends | `test_run.py` | real case names; non-binding supplement |
| — (adapter smoke) | real `CASES` dicts × 5 profiles drive `run_case` | `test_run.py` | D5 shape pin (not a new ACC) |

ACC-005's benchmark-run leg (Plan 14: `test_run.py` home) is **not** bound
by execution here: its buyer leg is already bound in 4.4b, and the
pytest-bdd binding for the benchmark leg remains a later
hardender/coordinator item (`features/**` forbidden in this slice). The
D5 smoke's zero-spend `public_only` shape is a supplement only.

## 5. Exit criteria + baseline honesty (test gate is the exit; no aggregate-green claim)

Required, all evidenced by verbatim gate output (ADR 0005):

1. `uv run pytest benchmarks/tests -q` PASS, **0 xfailed** in benchmarks
   scope (12+4 evaluator tests post-strengthening, plus new `test_run.py`
   legs), exit 0. **Slice exit = this scoped test gate PASS** (Plan 22
   precedent: scoped pytest + scoped ruff).
2. Scoped ruff clean: `benchmarks/tests`, touched `run.py` lines, and
   `profiles.py` (RUF100 fixed in the touched file). Pre-existing
   production ruff count in `benchmarks/` does not increase (baseline 10).
3. Deps gate PASS (`scripts/gates/deps.sh` / `lint-imports`): shared still
   forbids `buyer_api`; names-only `profiles.py` adds no imports. Architect
   confirms direction (benchmarks → `buyer_api` import is the existing
   `run.py:38` precedent, outside import-linter `root_packages`).
4. Buyer non-regression evidence: `test_agent.py` construction test green
   under D1(a) (§3). Root aggregate test gate: green under D1(b); under
   D1(a) it is **expected red at exactly
   `tests/test_buyer_hardening.py:1524`** until the coordinator-authorized
   mirror update / 4.4c resolution — recorded as the named integration
   blocker with evidence, never hidden, never fixed by editing buyer or
   mirror files in this slice. Aggregate lint/complexity remain FAIL on
   pre-existing rows (incl. `run.py aggregate` CRAP 182, `run_case` 56,
   `main` 20 — Plan 23 §11): **touched-lines only; do not claim aggregate
   green, do not refactor for CRAP beyond D2/D3's test-required minimum.**
5. QA PASS in clean context (diff + raw gates + frozen ids only).
   No `features/**`, `pyproject.toml`/`uv.lock`, or `scripts/gates/**` diff.

**Mutation note:** `benchmarks` is absent from `[tool.mutmut]`
`source_paths` (`pyproject.toml:73–80`) — no mutant-kill claims for
`run.py` or the new tests, and no `pyproject` edit to add them.
`profiles.py` data literals sit inside `src/shared_python` (mutation
scope in principle); they are pinned exactly by D4's identity tests and
this slice makes **no mutant claim** for them — any profiles-literal
survivors surfacing in the shared mutation run are a
hardender/coordinator disposition item (data-pinning precedent, Plan 20
§7 / Plan 23 §13), not a reason to edit `pyproject`.

## 6. Sequence and loops

1. human gate (D1–D6, this doc) → coder → cleaner → architect →
   hardender → qa, clean context per role; downstream reviewers receive
   diff + verbatim gate output + frozen ids only (Plan 15).
2. Coder pass order: `profiles.py` + leg-5 strengthening **together**
   (D4 XPASS note), then `run.py` adapter/dedup (D3), then `test_run.py`
   (D2/D5). Cleaner: format/lint on touched lines only. Architect: deps
   direction + D1 friction evidence. Hardender: no mutation scope in
   benchmarks (verify + record); profiles-literal disposition note only.
   QA: `/review-clean` verdict against §4/§5.
3. Failing gate/QA bounce loops to the owning role, **max 2 per cause**,
   then escalate to `gauntlet_main`/human with verbatim output (Plan 15).
   Thresholds never renegotiated inside a loop. Scope expansion returns to
   planning (§2 guards stand).

## 7. Risks

1. **4.4c friction (main risk):** D1(a) makes shared data truthful but
   leaves `agent.py:43` unpacking name strings into a real `Agent` until
   4.4c resolves names → bound `PaidTools` methods; the hardening mirror
   assert (`:1524`) reddens meanwhile. Mitigated by the §3 sequencing gate
   and escalation-with-evidence; never by editing buyer code here.
2. **Float equality:** `0.06 - 0.02 ≠ 0.04` exactly (verified). Mitigated
   by `pytest.approx` on leg A; exact `==` anywhere on derived spend would
   flake by construction.
3. **`strands_evals` absence:** offline trajectory is always `[]` unless
   stubbed (`run.py:93–100`). The stub assumes the extractor shape from
   `run.py:92` + evaluator trajectory shape (`evaluator.py:47–63`); if the
   real shape differs when the library is installed, live runs — not these
   gates — will surface it.
4. **Catalog literal stability:** ACC-050 strings pin 205.15/208.25
   (frozen ACC-041 rows). A catalog slice moving those literals breaks
   `test_evaluator.py` loudly; coordinator sequences merges (Plan 22 §6).
   This slice adds no price literals of its own.
5. **XPASS flip:** strict-xfail leg 5 fails loudly the moment profiles are
   populated before the mark is removed — intentional (Plan 22 §6);
   coder edits both in one pass (D4).
6. **`run.py` import weight in tests:** importing `run` executes its
   `sys.path` inserts and `buyer_api` import (`run.py:22–42`). Root env
   has `buyer-api` as a workspace member (`pyproject.toml:25,40`) and
   `conftest.py` already puts `benchmarks/` on `sys.path`, so this is the
   established pattern; if import friction appears, it is a loop-cause,
   not a scope to expand into packaging files.

## 8. Handoff template (every role boundary; collected by the principal)

```
goal: slice/4-7-benchmarks-wiring (Plan 26, D1-D6 decisions)
acceptance: ACC-048, ACC-049, ACC-050 (non-regression);
  ACC-051 legs 1-5 (leg 5 strengthened per D4);
  ACC-052 legs A-C (+ optional D) in benchmarks/tests/test_run.py
diff: <stat + paths; allowed scope only per §2>
gates: <verbatim scoped pytest / ruff outputs + deps verdict;
  aggregate state stated honestly per §5, never claimed green>
loops: <n>/<cause>    pending: <text, incl. D1 integration blocker if (a)>
risks: <text>
```

**Residuals recorded for the coordinator (not this slice):** Plan 14-home
`test_profiles.py`/`test_cases.py` creation for ACC-051 (D4); 4.4c name
resolution in buyer composition gating the real-Agent path (§3); ACC-005
benchmark-leg pytest-bdd binding (§4); any profiles-literal mutation
disposition (§5).

## 9. Human gate record (2026-12-11, principal `gauntlet_main`)

Approved via the `question` tool: D1 = **(a) name strings + authorized
mirror fix** (hardender may restate the single assert at
`tests/test_buyer_hardening.py:1524` in-slice — sole widening of §2 scope;
buyer code still untouched, 4.4c owns `agent.py` name resolution);
D2/D5 = fake-agent + stubbed-extractor binding, no refactor, offline only;
D3 = dict/object adapter + severable shared-`RunResult` dedup;
D4/D6 = leg-5 strict-xfail removed with exact identity pins, zero Gherkin
delta, Plan 14-home drift as coordinator residual. Between coder and
hardender boundaries the root test gate is expected red at exactly
`test_buyer_hardening.py:1524` (named, not hidden); after the hardender
mirror restatement it must pass.

## 10. Slice exit record (2026-12-11, principal)

Gauntlet sequence completed scoped-green. Loops: specifier 1/step-cap,
coder 1/step-cap, cleaner 1/step-cap (all closed on resume, work preserved);
hardender 1 cause (`mirror-assert-1524`, reproduced red then resolved
in-pass); architect PASS clean; QA PASS first pass. No cause exceeded 2.

- **coder** — `PROFILES` name strings (exact 5-profile table, `list[str]`,
  no imports added, RUF100 in touched file fixed); leg-5 strict-xfail
  removed + exact ordered identity ×5 + `TOOL_PRICES_USDC` cross-check;
  `run.py` `_case_fields`/`_case_name` dict-or-object adapter at all sites +
  shared-`RunResult` dedup (import-only; spend formula and blocked logic
  untouched); NEW `benchmarks/tests/test_run.py` (ACC-052 legs A–D via fake
  agent seeding `InMemoryLedger` 0.04/0.06 + `sys.modules` extractor stub;
  CASES-dicts × 5 profiles smoke, no `main()`/`results.json`/live calls).
- **cleaner** — `_case_name` helper de-indexing three adapter sites (behavior
  identical); one format reflow in `test_run.py`; scoped duplication 0 clones;
  touched-function CRAP <10 (over-ceiling rows are pre-existing untouched
  `main`/`aggregate` bodies, baseline-owned).
- **architect** — PASS: deps gate 4 KEPT / 0 broken verbatim; shared still
  forbids `buyer_api` (names are data, no import edge); real-strands string
  rejection confirmed by registry source inspection (strings = module paths)
  — 4.4c-owned, merge-sequencing gate stands (below).
- **hardender** — authorized mirror restatement
  (`tests/test_buyer_hardening.py:1524`, literal name list, Plan 04 order);
  pre-edit red reproduced exactly at that assert, post-edit green; mutation:
  benchmarks absent from `[tool.mutmut] source_paths` (no mutant claims);
  `profiles.py` literals dispositioned as data-pinning note.
- **qa** (`/review-clean`, clean context) — PASS: ACC-048/049/050 executed
  green; ACC-051 exact identity by public-interface probe, no `xfail` marker
  remains; ACC-052 legs A–D green plus an independent trajectory-claims-more
  probe (settled 0.01 vs claimed 0.06 → spend follows ledger). PASS is for
  the scoped slice exit, not merge authorization (gate below).

```
goal: slice/4-7-benchmarks-wiring (Plan 26 D1-D6 as gated §9)
acceptance: ACC-048, ACC-049, ACC-050 (non-regression, executed);
  ACC-051 legs 1-5 (leg 5 xfail removed, exact identity pinned);
  ACC-052 legs A-D bound in benchmarks/tests/test_run.py
diff: benchmarks/run.py, benchmarks/tests/test_evaluator.py,
  packages/shared-python/src/shared_python/profiles.py,
  tests/test_buyer_hardening.py (single authorized assert);
  NEW benchmarks/tests/test_run.py + this plan;
  features/**, apps/buyer-api/**, pyproject.toml/uv.lock,
  scripts/gates/** diffs empty
gates: benchmarks/tests 22 passed 0 xfailed (was 12 passed, 1 xfailed);
  ./scripts/gates/test.sh -> test gate: PASS (97% total; run.py 73%,
  uncovered chiefly main() out-of-gate per D5);
  deps.sh -> 4 kept, 0 broken, PASS; combined hardening+benchmarks+
  test_agent 204 passed; ruff scoped: 4 pre-existing untouched run.py
  errors only (tests/profiles clean); jscpd 0 clones;
  mutation NOT RUN (benchmarks out of scope, no claim);
  aggregate lint/complexity still red on pre-existing baseline rows —
  not introduced, not claimed green
loops: specifier 1/step-cap, coder 1/step-cap, cleaner 1/step-cap
  (all closed on resume); hardender 1/mirror-assert (resolved in-pass);
  architect 0; qa 0 (PASS first pass)
pending: MERGE GATE — 4.4c must resolve profile name strings to bound
  PaidTools methods in buyer composition (agent.py:43) before or
  atomically with merge; real-Agent construction with paid profiles is
  expected to reject bare strings until then (fake-Agent tests green);
  coordinator residuals: Plan 14-home test_profiles.py/test_cases.py,
  ACC-005 benchmark-leg pytest-bdd binding, profiles-literal mutation
  disposition if surfaced
risks: catalog moves breaking frozen ACC-050 literals 205.15/208.25
  (loud by design); stubbed extractor assumes run.py trajectory shape
  (live-library divergence surfaces in live runs, not gates);
  float spend pinned via approx where derived
```
