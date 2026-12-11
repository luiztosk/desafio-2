# 29 — Benchmarks live injection (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D8 as recommended**
> (D2 offline-fake executor default + injectable executor; D4
> `benchmarks/tests/` homes for `test_profiles.py`/`test_cases.py`,
> Plan 14 shared home stays coordinator residual; D5 ACC-005 missing
> real-composition leg only; bundle D1 `_paid_tools` importing
> `PaidTools` + D3 keyword-only `paid_tools`/`executor` + D6
> test+deps PASS exit + D7 zero Gherkin delta + D8 probe-gated
> real-strands leg — see §8 gate record). Coding authorized to start
> now in this worktree. Branch `slice/benchmarks-live-injection`, base
> `main` @ `802049f` (`HEAD == origin/main` verified by the principal;
> worktree clean at spec start). Author: `gauntlet_specifier` (Plan 15
> protocol).
> Authority: ADR 0005 (frozen human acceptance before coding; pinned
> gates; CRAP < 10; author ≠ reviewer), ADR 0004 (dependency direction),
> Plan 28 §5/§8 (Plan 28 D3 fail-fast; `benchmarks/run.py:89` leftover
> named there), Plan 26 §9/§10 (benchmarks wiring; residuals), Plan 14
> (ACC-005 row + test-home map), Plan 19 §2 (parallel-slice
> eligibility). This spec changes no frozen `.feature` text (D7).

**Goal:** the live-path shape — real `buyer_api.build_agent` reached
through `benchmarks/run.py` composition — constructs and runs offline
green for every profile including `all`, by wiring an executor-backed
`PaidTools` inventory into the `run_case` call site, mirroring the
production `tools_factory` contract. Existing monkeypatched legs stay
green; the only newly bound execution is the real-composition leg
Plan 26 §4 left unbound.

## 1. Verified baseline (probe-verified, this worktree, 2026-12-11)

| Fact | Evidence |
|---|---|
| Live caller omits `paid_tools`: `build_agent(ledger=ledger, profile=profile)` → Plan 28 D2/D3 `ValueError` before construction for any non-empty profile | `benchmarks/run.py:88`; resolver `apps/buyer-api/src/buyer_api/agent.py:23–53,73` |
| `run.py` has **no** seller transport, **no** executor seam, **no** seller/KMS env config today: `sys.path` inserts only (`:22–25`), `os` used for paths/`results.json` only, `main()` (`:181–189`) loops `PROFILES × CASES` with a fresh `InMemoryLedger` per case and threads nothing. The two existing seams are `build_agent` import (`:39–42`, try/except → `None`) and the `run.build_agent` monkeypatch point the tests use | `benchmarks/run.py` whole file |
| Production contract to mirror: `StrandsTurnRunner.tools_factory(Callable[[TurnRequest], list])` supplies **paid tools only**; no factory ⇒ `paid_tools=[]`; `build_agent` owns the free trio and the profile selects from the inventory (Plan 28 D1) | `turn_runner.py:116–124,132,143–152` |
| `PaidTools(executor)` needs any object with `execute(tool_name, task_id, tool_use_id, request)`; its three bound methods carry the profile names as `__name__`. A real `PaidCallExecutor` additionally needs `BudgetGuardCore(ledger)`, `Signer` (KMS port + env-read seller address), a `SellerTransport`, and a recorder — all per-ledger composition | `tools.py:86–111`; `paid.py:281–299`; `hooks.py:38–39`; `signer.py:46–47,151–170` |
| `PaidTools` is eagerly exported from `buyer_api` (strands/boto-free import); `build_agent` is lazy via module `__getattr__`. `run.py` already imports `buyer_api` and inserts `apps/buyer-api/src` on `sys.path`; `benchmarks/tests/test_evaluator.py:191` already imports `buyer_api.hooks` | `buyer_api/__init__.py:12–13,27–39`; `run.py:25,40`; `test_evaluator.py:191` |
| Shared data is final: five name-string profiles, `public_only == []`, `all` == the three names in Plan 04 §4 order | `packages/shared-python/src/shared_python/profiles.py:11–17` (read-only here) |
| `CASES` dict shape consumed by `_case_fields`: keys exactly `name`/`input`/`metadata`; metadata keys exactly the seven `CaseMetadata` fields (closed — unknown keys rejected) | `run.py:53–63,74`; `cases.py:34–126`; `schemas.py:42–62` |
| ACC-005 (Plan 14 row, sub 4.7/4.4): benchmark home `benchmarks/tests/test_run.py`, buyer home `apps/buyer-api/tests/test_agent.py`. Buyer leg bound (Plan 28 construction/resolution legs incl. `public_only` trio-only). Benchmark leg today = Plan 26 D5 smoke: real `CASES × PROFILES` through `run_case` with `build_agent` **monkeypatched away** (`_fake_factory(ledger, profile)`, `test_run.py:67–71`) — orchestration pinned, real composition bypassed. Plan 26 §4 records ACC-005 benchmark leg as supplement-only, not bound by execution | Plan 14 map (ACC-005 row); `benchmarks/tests/test_run.py:218–235`; Plan 26 §4 |
| Plan 14 homes for ACC-051 legs: bare `test_cases.py` / `test_profiles.py` in the shared-tests context (`packages/shared-python/tests/`, beside `test_schemas.py`/`test_oracle.py`). Neither file exists there today (`ls`: `test_dynamo_ledger.py`, `test_oracle.py`, `test_schemas.py` only). Plan 26 §8/§10 already pinned ACC-051 in `benchmarks/tests/test_evaluator.py` and recorded Plan 14-home creation as a coordinator residual | Plan 14 map (ACC-051 row); Plan 26 §1, §4, §8, §10 |
| Real-strands **construction** precedent exists: `_FakeModel(Model)` + bound `PaidTools` methods construct a real `strands.Agent` offline, no invocation (`test_agent.py:550–627`); fake-`strands.Agent` capture precedent at `test_agent.py:296–308`. No precedent exists for real-`Agent` **invocation** through `run_case` | `apps/buyer-api/tests/test_agent.py` (read-only here) |
| Deps gate: import-linter `root_packages = [shared_python, sim_data, seller_api, buyer_api]` with 4 forbidden contracts among those four only. `benchmarks` is not a root package and no contract names it as a source — the existing `benchmarks → buyer_api` edge is outside contract scope (Plan 26 §5.3 precedent, architect-confirmed) | `pyproject.toml:85–111`; `scripts/gates/deps.sh` |
| Mutation gate excludes `benchmarks/`: `[tool.mutmut] source_paths` = the four `src/` packages only (coverage source *does* include `benchmarks`, `pyproject.toml:49`) | `pyproject.toml:42–51,73–80` |
| CRAP gate includes `benchmarks` (`scripts/gates/crap.py:20–26`, ceiling < 10). Baseline findings in `run.py` are pre-existing (`aggregate`, `run_case`, `main` — Plan 26 §5, Plan 28 §8 exit record: same 4 benchmarks functions) | `scripts/gates/crap.py`; Plan 26 §10; Plan 28 §8 |

All READ FIRST documents named in the brief are present on this base;
nothing is missing and nothing below is invented.

## 2. Decisions D1–D8 (recommendation-first)

### D1 — Construction site: benchmarks-owned `_paid_tools` importing `PaidTools` — RECOMMEND-AND-RECORD

**Recommend:** `benchmarks/run.py` gains a tiny private factory,
`_paid_tools(ledger, executor=None) -> list`, returning the three bound
methods of one `PaidTools` instance in Plan 04 §4 order
(`[tools.aggregator_coupons, tools.store_applicable_coupons,
tools.shipping_quotes]`). `PaidTools` joins the existing import:
`from buyer_api import PaidTools, build_agent` (same try/except →
`None` fallback; `run_case` already raises `RuntimeError` when
`build_agent is None`, checked before inventory construction).

**Deps verdict (precise):** contracts **KEPT, 0 broken** — expected
impact is *none*. `benchmarks` is not in import-linter `root_packages`
(`pyproject.toml:86`), so no contract governs a `benchmarks → buyer_api`
edge; the 4 contracts constrain only `shared_python`/`sim_data`/
`seller_api`/`buyer_api` inter se, and this slice adds no edge among
them. The direction is already established (`run.py:25,40`;
`test_evaluator.py:191`) and ADR 0004 expressly contemplates sharing
between buyer and benchmarks. No `pyproject.toml` edit.

*Rejected alternatives:* (a) importing a factory from
`buyer_api.turn_runner` — the `tools_factory` contract is chat-shaped
(`TurnRequest` carries session/settings fields meaningless here) and no
benchmarks factory exists in `buyer_api`; reusing it means editing
`apps/buyer-api/**`, forbidden in this slice (any such need is an
escalation, not an assumption). Mirror the *contract* (composition
supplies the paid inventory; the profile selects), not the chat type.
(b) benchmarks-local stub functions with correct `__name__`s and no
`PaidTools` import — rejected: not executor-backed, duplicates the
inventory source name lists can drift from, and would not prove the
real `PaidTools` binding shape resolves (the point of the slice).

### D2 — Executor seam: offline-fake default, injectable executor — MUST ASK

**Recommend:** no seam exists today (§1), so `run.py` owns the minimal
one, consistent with offline determinism (Plan 26 D5: no network, live
LLM, AWS, or seller call in gates):

- `_OfflinePaidExecutor` (private, benchmarks-owned): `execute(...)`
  returns `{}` (empty resource dict), stateless, constructs nothing,
  touches no transport/signer/KMS/env. It exists so the *default*
  composition is constructible and deterministic offline.
- `executor` is an injectable duck-typed parameter: any object with
  `execute(tool_name, task_id, tool_use_id, request)`. A live caller
  supplies a real `PaidCallExecutor` (built by that caller over its
  own transport/signer/guard-core-for-the-same-ledger); `run.py`
  imports none of `paid.py`/`signer.py`/`hooks.py` for its default
  path, keeping import weight and env reads out of benchmarks.
- The helper's docstring marks the default **offline-only**: a live
  run that invokes paid tools through the fake executor records no
  spend — live callers must inject a real executor (recorded risk §7).

*MUST ASK because it sets the live-vs-offline boundary of the benchmark
runner.* *Rejected alternative:* default to a real `PaidCallExecutor`
over `HttpxSellerTransport` + production `Signer` — rejected:
construction reads env (`SELLER_ADDRESS`, `X402_KMS_KEY_ID`,
`signer.py:46–47`), any invocation hits network/KMS, and the executor's
`BudgetGuardCore` must wrap the *same* per-case ledger `run_case`
passes to `build_agent` (`main()` mints a fresh ledger per case) — a
single default executor built in `main()` would reserve/settle against
the wrong ledger. Per-ledger binding is the live caller's contract
under the injectable seam; the fake default is ledger-independent by
construction. *Also rejected:* test-only fake injected by monkeypatch —
leaves `main()`/live shape broken by default, which is the defect
being fixed.

### D3 — Call-site evolution: keyword-only params, `None` sentinel, D3 preserved — RECOMMEND-AND-RECORD

**Recommend:**

```python
def run_case(case, profile, ledger, *, paid_tools=None, executor=None) -> RunResult:
    ...
    inventory = paid_tools if paid_tools is not None else _paid_tools(ledger, executor)
    agent = build_agent(ledger=ledger, profile=profile, paid_tools=inventory)
```

- Existing call shapes preserved: positional `(case, profile, ledger)`
  (all current tests, `asyncio.to_thread` in `main()`) unchanged;
  new params are keyword-only with defaults.
- `paid_tools=None` means "build the default inventory" (benchmarks
  composition deliberately differs from `StrandsTurnRunner`'s
  no-factory ⇒ `[]` default — that default is the bug here). An
  **explicitly supplied** inventory (including `[]`) is honored
  verbatim — `paid_tools` takes precedence, `executor` is then unused
  (documented; no extra branch). This preserves Plan 28 D3 fail-fast
  exactly where it belongs: `run_case(case, "all", ledger,
  paid_tools=[])` still raises the D2 `ValueError` before construction
  (negative control, §4), while `public_only` with `[]`/`None` stays
  trio-only as today.
- `main()` threading is pass-through only:
  `async def main(*, paid_tools=None, executor=None)` forwarding both
  kwargs into the existing `asyncio.to_thread(run_case, ...)` call.
  No CLI/env parsing in this slice (live seller/KMS wiring is a later
  follow-up; `python benchmarks/run.py` with no args keeps its shape
  and now constructs the offline inventory — actual model invocation
  remains live-only, out of gates, unchanged).
- `run_case` gains **one expression, no new branch/loop** (CRAP guard,
  D6): the ternary above is the whole call-site delta.

*Rejected:* `try/except TypeError` fallback to the old two-arg
`build_agent` call (masks genuine errors, weakens the D3 negative
control, adds a CRAP branch); a `model` passthrough parameter
(scope creep — no offline leg needs it, §4 leg 10 passes the fake
model directly to `build_agent`).

### D4 — Test homes for `test_profiles.py` / `test_cases.py`: `benchmarks/tests/`, Plan 14 shared home stays residual — MUST ASK

**Recommend:** create both files under `benchmarks/tests/` in this
slice. Plan 14 maps ACC-051 to bare `test_cases.py`/`test_profiles.py`
in the shared-tests context (`packages/shared-python/tests/`), but:

1. this slice's scope guard forbids `packages/**` edits (§3) — the
   Plan 14 home cannot be created here without violating it;
2. Plan 26 §4/§8/§10 already pinned ACC-051 legs 1–5 in
   `benchmarks/tests/test_evaluator.py` and dispositioned Plan 14-home
   creation as a coordinator residual — this slice follows that
   recorded disposition, it does not silently claim the shared home;
3. benchmarks is the consuming composition layer (`run.py` imports
   `PROFILES`/`CASES`; the new live predicates in §4 are about
   `run.py`'s inventory/`_case_fields` contract, which shared tests
   cannot see without importing `benchmarks`).

The new files are Plan-14-home *supplements* in the benchmarks home
with distinctly-shaped asserts (single dict-equality for profiles;
field-set pins for cases — not line-copies of `test_evaluator.py`, see
§4 duplication note). Creating the files at the literal Plan 14 shared
home remains a coordinator residual for a shared-package slice.
*MUST ASK because it deviates from the frozen Plan 14 map* (Plan 26 D4
precedent: drift dispositioned at the human gate, never silently).

### D5 — ACC-005 binding: only the missing real-composition leg; existing fake factories widened — MUST ASK

**Recommend:** bind exactly the leg §1 shows missing, nothing more:

- **Already covered (stay untouched, byte-for-byte):** buyer leg in
  `apps/buyer-api/tests/test_agent.py`; all of
  `benchmarks/tests/test_evaluator.py`; `conftest.py` files everywhere.
  In `benchmarks/tests/test_run.py`, legs A–D, both object-case legs,
  and the D5 smoke keep their assertions verbatim.
- **Missing (this slice binds):** real `buyer_api.build_agent` reached
  through `run_case`'s real composition (`_paid_tools` → `paid_tools`
  kwarg), captured at the `strands.Agent` seam — `all` constructs
  green offline, `public_only` trio-only, `plus_*` singletons (§4).
- **Necessary mechanical change:** the existing `_fake_factory`
  (`test_run.py:67–71`) must accept the new `paid_tools` kwarg
  (`def factory(ledger, profile, paid_tools=None)`) or every ACC-052
  leg breaks with `TypeError`. Assertions and seeding behavior are
  unchanged; only the capture signature widens.
- Zero `.feature` text changes (D7); ACC-005's pytest-bdd binding
  remains the coordinator/hardender item Plan 26 §4 recorded — this
  slice fills its benchmark *execution* leg, it does not author steps.

*MUST ASK because it touches an existing test file beyond appending
legs* (signature-only widening, called out at the gate rather than
presented as "untouched").

### D6 — Gates and exit: test + deps PASS required; mutation untouched; zero new CRAP/lint findings — RECOMMEND-AND-RECORD

- **Test PASS required for exit:** scoped
  `uv run pytest benchmarks/tests -q` exit 0 (new legs included) and
  the root test gate (`scripts/gates/test.sh`) PASS — existing legs
  green is part of the exit, not a nicety.
- **Deps PASS required:** 4 contracts KEPT / 0 broken (D1 verdict;
  `scripts/gates/deps.sh` verbatim in evidence).
- **Mutation:** `benchmarks/` is absent from `[tool.mutmut]
  source_paths` today (§1) — verified, **no mutant claims for
  `run.py`/new tests, no `pyproject.toml` edit**; hardender verifies
  and records the exclusion (Plan 26 §10 precedent).
- **CRAP < 10 on new/changed functions; zero new findings:** the new
  helper + executor are branch-light by design (D2/D3); `run_case`
  must not gain CRAP findings (one ternary, fully covered by §4 legs).
  Pre-existing `run.py` findings (`aggregate`/`run_case`/`main`
  baseline) are untouched and **not claimed green** — aggregate
  lint/complexity may remain red on baseline rows exactly as at
  Plan 28 §8 exit; scoped ruff on touched files adds zero errors over
  baseline; jscpd 0 clones on touched scope (cleaner owns).

### D7 — Zero Gherkin delta — RECOMMEND-AND-RECORD

**Recommend zero delta.** ACC-051's frozen subject is the shared
profile data (Plan 26 D6 gate: name strings bind literally; resolution
is composition). ACC-005's benchmark execution leg is already mapped
to `benchmarks/tests/test_run.py` by Plan 14 — filling it needs no new
frozen text (Plan 26 §4 supplement becomes execution-bound here).
D2/D3 fail-fast wording stays internal composition contract, pinned by
tests (Plan 28 D6 precedent). *Rejected:* freezing injection mechanics
into ACC text — widens the frozen suite for an unfrozen mechanism;
`features/**` edit requires a recorded human freeze (specifier rule),
none is sought here.

### D8 — Real-strands construction leg: conditional, probe-gated — RECOMMEND-AND-RECORD

**Recommend:** include one construction-only real-`strands.Agent` leg
(Plan 28 §4 pattern, `test_agent.py:550` precedent) **iff** the coder's
scratch probe (ADR 0005 probe method: ephemeral, no repo files)
confirms offline construction with the `_FakeModel` pattern and the
`_paid_tools` inventory — passed directly to `build_agent`, never
invoked, never through `run_case` (no invocation precedent exists).
If the probe fails or the copied fake-model trips the duplication
gate, the leg is **omitted with the probe/duplication evidence recorded
in the handoff** (not xfailed): the binding leg remains fake-`Agent`
capture through `run_case`'s real composition (§4), which is the point
of the slice. *Rejected:* real-`Agent` invocation through `run_case`
with the default model string (unprobed Bedrock-at-construction risk,
no precedent); adding a `model` param to `run_case` to force it (D3).

## 3. Scope guards (verbatim)

- **Allowed (implementation):** `benchmarks/**` (`run.py` injection per
  D1–D3; new `benchmarks/tests/test_profiles.py` +
  `benchmarks/tests/test_cases.py` per D4; appended live-injection
  section + `_fake_factory` signature widening in
  `benchmarks/tests/test_run.py` per D5; `conftest.py` **only** if a
  leg demonstrably needs it, recorded at the boundary),
  `docs/plans/29*` (this spec; principal appends gate/exit records).
- **Forbidden:** `apps/buyer-api/**` (read-only — any buyer-code need
  is an escalation per D1, never assumed), `packages/**` (all edits,
  including creating the literal Plan 14 shared test home — D4
  residual), `features/**` text, `infra/**`, root configs
  (`pyproject.toml`/`uv.lock`), `scripts/gates/**`, root `tests/**`.
- Offline only: no network, live LLM, AWS/KMS, or seller call in any
  test or in the default composition path.

## 4. Test plan (exit criteria)

Homes: live-injection legs append to `benchmarks/tests/test_run.py`
(ACC-005's Plan 14 benchmark home; reuses `_FakeAgent` seeding pattern
and the `stub_trajectory` fixture shape). Fake-`Agent` capture follows
the `test_agent.py:296–308` counting-agent precedent, adapted to be
callable with `.messages`/`.state` (the surface `run_case` reads).
`benchmarks/tests/conftest.py` (sys.path only today) stays untouched
unless a leg proves a fixture need.

**New `benchmarks/tests/test_profiles.py`** (ACC-051 legs 3–5 side +
live predicates; asserts shaped as single dict/set equalities, not
copies of `test_evaluator.py` blocks):

| Case | Setup | Expect |
|---|---|---|
| Exact profile table | read `PROFILES` | `PROFILES == {public_only: [], plus_aggregator: [aggregator_coupons], plus_applicable: [store_applicable_coupons], plus_shipping: [shipping_quotes], all: [three names, Plan 04 §4 order]}` (keys + ordered values in one equality) |
| `public_only` trio-only predicate | same | `PROFILES["public_only"] == []` — the predicate that exempts `public_only` from Plan 28 D3 under `paid_tools=None`/`[]` |
| Inventory-names predicate (live) | `run._paid_tools(InMemoryLedger())` | `{t.__name__ for t in inventory} == set(PROFILES["all"])`; every `plus_*` singleton name ∈ inventory names; all three are bound methods of one `PaidTools` instance (`t.__self__` identity) — the predicate the injection depends on |

**New `benchmarks/tests/test_cases.py`** (ACC-051 legs 1–2 shape side;
pins exactly what `_case_fields`/`run_case` consume):

| Case | Setup | Expect |
|---|---|---|
| Seven cases, exact dict shape | iterate `CASES` | `len == 7`; per case `set(case) == {"name", "input", "metadata"}`; `name`/`input` non-empty `str` |
| Exact metadata field set | per case `case["metadata"]` | keys == the seven `CaseMetadata` fields (`store_scenario`, `postal_code`, `shipping_method`, `customer_profile`, `task_cap_usdc`, `decision_driver`, `notes`) — the closed set `CaseMetadata(**metadata)` at `run.py:74` requires |
| Cap predicate | per case | `task_cap_usdc` is a positive number (the `set_cap`/spend-derivation precondition at `run.py:83,106`) |
| Name coverage | `CASES` vs `EXPECTED_COMMITS` | `{c["name"] for c in CASES} == set(EXPECTED_COMMITS)` (shape-side pin; validity legs stay in `test_evaluator.py`, untouched) |

**Live-injection legs** (appended to `test_run.py`; capturing fake
records kwargs and returns a `_FakeAgent`-shaped callable):

| Case | Setup | Expect |
|---|---|---|
| Default inventory unit | `run._paid_tools(ledger)` | `__name__`s == the three paid names in order; bound to one `PaidTools`; its executor is `_OfflinePaidExecutor` |
| Capture through `run_case`, profile `all` | capturing fake at `run.build_agent`; real `CASES` case; stub trajectory | captured `paid_tools` names == three paid names; captured `profile == "all"`; `RunResult` complete, spend `0.0` with nothing settled — `all` constructs/runs green offline |
| Real `build_agent` + fake `strands.Agent`, profile `all` | **no** `run.build_agent` monkeypatch; counting/capturing `strands.Agent` installed; `run_case(case, "all", ledger)` | constructed `tools == [free trio, bound aggregator, bound applicable, bound shipping]` (identities from the captured inventory, profile order); no `str` in tools; construction count == 1 |
| `plus_*` subsets govern | same setup ×3 (`plus_aggregator`/`plus_applicable`/`plus_shipping`) | constructed tools == trio + the one bound singleton per profile (inventory still carries all three; selection is the profile's — Plan 28 D1 through `run_case`) |
| `public_only` default (ACC-005 shape) | same setup, profile `public_only` | constructed tools == trio only; `spend_usdc == 0.0`; commit parsed from stub trajectory |
| D3 negative control | `run_case(case, "all", ledger, paid_tools=[])`, real `build_agent` + counting `strands.Agent` | `ValueError` with `unresolved profile tools` + `'all'` + all three names; construction count == 0. Second control: explicit one-tool inventory + profile `all` → message lists the other two, count == 0 |
| Injected executor threading | sentinel executor (`execute` records); `run_case(..., executor=sentinel)` with capturing fake | captured inventory bound methods' `__self__.executor is sentinel` |
| Explicit `paid_tools` precedence | three named fake functions passed as `paid_tools=`; fake `strands.Agent` capture; profile `all` | constructed tools == trio + the three fake identities in profile order |
| Real-strands construction (conditional, D8) | `_FakeModel` pattern; `_paid_tools` inventory passed directly to `build_agent(profile="all")`; no invocation | real `Agent` instance; tool registry contains the three paid names. Included only on a clean scratch probe + clean duplication gate; otherwise omitted with evidence recorded |
| Existing legs unchanged | full `benchmarks/tests` run | ACC-052 legs A–D, object-case legs, D5 smoke, and all `test_evaluator.py` legs pass with assertions verbatim (only `_fake_factory` signature widened, D5) |

Explicitly **not** tested/invoked: `main()` end-to-end,
`benchmarks/results.json`, real model/LLM, seller, KMS, network
(Plan 26 D5 guards stand; `main()` pass-through is pinned by diff
review + ruff, its default path is the `run_case` default exercised
above).

## 5. Integration note

Path-disjoint from the parallel web/app-stacks sessions: this slice
touches `benchmarks/**` + `docs/plans/29*` only — zero shared files
expected (no `packages/**` literals, no root configs, no
`features/**`). Plan 19 §2 conditions hold: disjoint paths, no
dependency on in-flight output (Plan 28 D1–D3 and PR #13 data are
already on `main` @ `802049f`), binary gate-verifiable exit (test +
deps PASS, new legs green). No merge sequencing constraint; rebase
only if `main` moves during the slice. One human gate (D1–D8) at a
time across sessions, marshaled by the coordinator (Plan 19 §2.2);
delivery PR only under explicit per-slice human authorization
(Plan 19 §1) — this spec authorizes no commit.

## 6. Risks

1. **Fake-executor live misuse:** invoking paid tools through the
   default `_OfflinePaidExecutor` returns `{}` and records no spend,
   silently corrupting a live benchmark's spend factor. Mitigated by
   docstring marking + the injectable seam; the gate question (D2)
   makes the human own this boundary explicitly.
2. **Real-model-string construction unknown:** `run_case` → default
   `build_agent` model string never constructs offline in tests by
   design (fake `Agent` capture). If a future live-shape test needs
   it, it arrives via the D8 probe record, not by assumption.
3. **Duplication gate on copied fakes:** `_FakeModel`/`_FakeAgent`
   shapes echo buyer/`test_run.py` precedents. Mitigated by keeping
   benchmark copies minimal and distinctly shaped; cleaner verifies
   jscpd on touched scope (D6/D8 disposition if flagged).
4. **CRAP creep in `run_case`:** baseline already over ceiling;
   mitigated by the one-ternary rule (D3) and full branch coverage
   from §4 legs — zero *new* findings is the exit bar, baseline rows
   are never claimed fixed.
5. **Import weight:** `PaidTools` import pulls `paid.py` → `signer.py`
   → `x402` at module level in `run.py`. Already the case transitively
   via `build_agent` (`agent.py` imports `tools` eagerly); no new
   weight class, no AWS/LLM import added offline (D1).

## 7. Handoff template (principal collects at every role boundary; coder starts only after D1–D8 freeze)

```
goal: slice/benchmarks-live-injection (Plan 29, D1-D8 as gated)
acceptance: ACC-005 benchmark execution leg (real-composition shape,
  previously supplement-only per Plan 26 §4); ACC-051 legs 1-5
  shape-side in new benchmarks/tests/test_cases.py + test_profiles.py
  (evaluator legs untouched, non-regression); zero .feature delta (D7)
diff: <stat + paths; allowed scope only per §3>
gates: <verbatim scoped pytest + test.sh + deps.sh outputs; ruff/jscpd
  scoped verdicts; CRAP touched-function rows; mutation NOT RUN —
  benchmarks out of [tool.mutmut] scope, no claim (D6)>
loops: <n>/<cause>    pending: <text, incl. D8 leg disposition and any
  escalation (buyer-code need = stop + escalate, never edit)>
risks: <text, incl. fake-executor live boundary per §6.1>
```

## 8. Human gate record (2026-12-11, via `question` tool, principal)

Approved via the `question` tool, all recommendations as written:

- **D2 — executor seam:** "Approve offline default (Recommended)" —
  benchmarks-owned `_OfflinePaidExecutor` default + injectable
  duck-typed `executor` param.
- **D4 — test homes:** "Benchmarks/tests homes (Recommended)" —
  `benchmarks/tests/test_profiles.py` + `benchmarks/tests/test_cases.py`
  in this slice; Plan 14 shared home
  (`packages/shared-python/tests/`) remains coordinator residual,
  explicitly not claimed.
- **D5 — ACC-005 scope:** "Approve missing leg only (Recommended)" —
  bind only the missing real-composition leg; `_fake_factory` widened
  for the `paid_tools` kwarg; zero `.feature` changes.
- **Bundle:** "Approve bundle, start now (Recommended)" — D1
  (`_paid_tools` importing `PaidTools`, deps KEPT) + D3 (keyword-only
  `paid_tools`/`executor`, `None` sentinel, explicit `[]` preserved)
  + D6 (test+deps PASS exit, benchmarks out of mutation scope) + D7
  (zero Gherkin delta) + D8 (real-strands construction leg only on
  clean probe) frozen; coding authorized to start now in this
  worktree (coordinator marshal satisfied by the human's explicit
  start-now choice).

Loop ledger so far: specifier 0 loops (spec delivered complete;
recorded here on resume per principal instruction). No cause looped.

## 9. Exit record (2026-12-11, gauntlet complete; delivery by PR)

Sequence: specifier → human gate (§8) → coder → cleaner → architect →
hardender → qa (clean context, diff + raw gates only) → PASS.

Loops per cause: coder 1/step-cap (closed on resume; TDD red
14 failed/28 passed → green 42 passed scoped); cleaner 1/step-cap
(closed on resume; no-change PASS, delta 0 lines); qa 1/step-cap
(verdict delivered complete before cap). Architect PASS 0 loops
(4/4, deps 4 KEPT); hardender PASS 0 loops (benchmarks verified OUT
of `[tool.mutmut] source_paths`; predicate→killing-test map complete,
zero additions). No cause exceeded 1 loop-back; no threshold
renegotiated.

Principal aggregate gates (origin/main re-fetched @ `802049f`,
unchanged — no merge needed; mutation NOT RUN per D6 — slice touches
zero mutmut source_paths files, posture identical to HEAD):

```
1334 passed, 14 skipped                (test gate: PASS)
Found 24 errors.                       (lint gate: FAIL — pre-existing repo-wide baseline, outside slice; scoped run.py findings identical 4 baseline, zero new)
functions checked: 266; at/over CRAP 10: 3 (complexity gate: FAIL — same 3 pre-existing benchmarks/ rows only; touched run_case CRAP 8.0 <10)
Contracts: 4 kept, 0 broken.           (deps gate: PASS)
Found 3 clones.                        (duplication gate: PASS — all 3 outside slice scope; scoped benchmarks 0 clones)
```

QA independent probe (offline, real `build_agent` through `run_case`):
`all` constructs (trio + 3 paid names), `public_only` trio-only,
explicit `[]`/one-tool inventory → Plan 28 D3 `ValueError` with 0
constructions, injected-executor threading bound — `PROBE_ALL_PASS`.

Diff: `benchmarks/run.py` (+60: `PaidTools` import, `_OfflinePaidExecutor`,
`_paid_tools`, keyword-only `paid_tools`/`executor` on `run_case`/`main`),
`benchmarks/tests/test_run.py` (+321: `_fake_factory` widening + 13 live
legs), NEW `benchmarks/tests/test_profiles.py` (49) +
`benchmarks/tests/test_cases.py` (44) (Plan 14 residual homes per D4;
shared home remains coordinator residual, not claimed),
`docs/plans/29*` (this spec). Zero `.feature` delta (D7).

Residual (documented, out of slice): D8 real-strands leg OMITTED
with probe evidence — bound `PaidTools` methods (and the free trio)
are unrecognized tool specs to strands (registry empty; `@tool` fakes
register), a buyer/strands-side latent behavior in read-only territory;
binding leg is fake-`Agent` capture through real composition.
Fake-executor live boundary (§6.1): default returns `{}`/no spend —
live callers must inject a per-ledger real executor. `main()`
pass-through pinned by diff review + ruff only (spec §4). Pre-existing
lint/CRAP baseline rows unchanged, never claimed green.
