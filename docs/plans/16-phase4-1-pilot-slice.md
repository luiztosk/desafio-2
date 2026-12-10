# 16 — Phase 4.1 pilot slice: shared-python schemas + oracle (working spec)

> **Status: APPROVED at human gate 2026-12-10.** Decisions recorded:
> (a) Mara below-150 paid amount **frozen at 20.00 BRL now** (not interim 0.00;
> Plan 14 F3 amended; ACC-062 oracle leg enters this slice, its BDD binding
> stays pending the 4.2 fixture product); (b) new `ValueError` behavior for
> non-pickup unknown postal/store approved (§3.5–3.6); (c) slice approved,
> coder starts.
> Provenance: decisions settled by `gauntlet_specifier` (2026-12-10); persisted
> by `gauntlet_main` because the specifier subagent invocation had no write tool
> bound. Authority: ADR 0005, Plan 12 Phase 4, Plan 14 (feature→test map, F1–F8),
> Plan 15 (role protocol), Plan 13 §2/§5.
>
> Precondition (one line): pilot relies on coder-deny permissions; if live
> Phase 3 §7.1–§7.3 denials do not fire, loop back and stop.

## 1. Scope

- **Goal:** first gauntlet pilot slice, Plan 12 Phase 4.1, `packages/shared-python` only.
- **Acceptance (frozen, unchanged):** ACC-035, ACC-036, ACC-037, ACC-038,
  ACC-039, ACC-040, ACC-041, ACC-042, ACC-062 (oracle legs; ACC-062 amount
  frozen at 20.00 by the human gate — unit-tested via a test-local catalog
  fixture product, BDD binding pending the 4.2 sim-data fixture), ACC-044,
  ACC-045, ACC-047.
- **Explicitly excluded (later slices):** ACC-043 (`@pending-fixture`, 4.2
  fixture), ACC-046, ACC-048…ACC-052, ledger ACC-015…ACC-019.
- **Coder edits:** `oracle.py`, `schemas.py` (`OrderCommit` only), new
  `packages/shared-python/tests/test_oracle.py` + `test_schemas.py`.
  No `sim-data`, caller, or `.feature` edits in this slice.

Current divergences verified 2026-12-10: flat `SHIPPING_TABLE` (ACC-041),
`coupon_applies` ignores `min_total` (ACC-039 currently yields 127.50),
`OrderCommit` without `extra="forbid"` (ACC-045).

## 2. Table ownership — decision

The oracle owns **literal copies** in `shared_python` of the shipping values
(base / per-km / distance / threshold), sourced by value at authoring time from
`packages/sim-data/src/sim_data/postal_code_distance.py`:

| Store | Base | Per km |
|---|---:|---:|
| china_store | 5.00 | 0.03 |
| libre_store | 8.00 | 0.05 |
| mara_stores | 0.00 | 0.00 |

Distances: `01310-000` = 5.0 km, `01001-000` = 1.0 km, `20000-000` = 430.0 km.
Mara free-shipping threshold: 150.00.

Rationale: runtime import `shared_python → sim_data` is forbidden by the
import-linter contracts (root `pyproject.toml`); the reverse import is equally
forbidden; a third package is out of slice; parameter injection would break
the frozen `compute_final_price(commit, inv)` signature used by evaluator,
runner, and buyer. Plan 05 §C.5 "derived from" is satisfied by value-derivation
at authoring time, not runtime import.

**Duplication risk (accepted, recorded):** two copies can drift. Mitigation:
frozen ACC-041/042 expected prices pin the oracle copy via unit tests in 4.1;
4.2's `test_shipping.py` must pin the same numbers from the sim-data side.
No cross-package equality check in 4.1. The cleaner must not "deduplicate"
this copy into an import.

**Future direction (human gate 2026-12-10 — documentation only, NOT this
slice):** synthetic data (store profiles, catalog products, coupons,
postal-code distances, shipping bases/per-km) should eventually live as
JSON files in a dedicated data folder — the single source both packages'
tables derive from — instead of parallel Python literals that can drift.
Adopting it needs its own slice/ADR amendment (loader placement must respect
the ADR 0004 contracts: `shared_python` still must not import `sim_data`);
4.2's sim-data-side pin (§2 above) is the interim guard.

## 3. Pricing pins (observable behavior)

Formula (frozen F2): `shipping = base + per_km × distance(postal_code)`,
method-independent (express = standard), weight-independent, pickup free.
Rounding `round(..., 2)` kept.

1. **Coupon minimum:** `coupon_applies` checks pre-discount subtotal
   ≥ `min_total`, boundary inclusive (ACC-039 → 150.00; ACC-040 → 170.00).
2. **Mara threshold:** free standard/express evaluated on the **catalog
   subtotal (pre-coupon product price)**, ≥ 150.00 inclusive — mirrors the
   coupon `min_total` basis. Unobservable with current fixtures (the only
   Mara coupon keeps 200.00 → 170.00 ≥ 150 under either basis); pinned now
   for determinism/mutation.
3. **Mara express:** method-independence is absolute, so Mara express at
   ≥ 150.00 is also 0.00, and below 150.00 also pays the frozen 20.00
   (§3.4). No Mara-express row exists in ACC-041; approved at the gate.
4. **Mara below threshold:** shipping = **20.00 BRL flat** for both methods
   (human-frozen 2026-12-10; Plan 14 F3 amended). ACC-062 oracle leg:
   a below-150.00 catalog product from `mara_stores`, standard (or express),
   postal `01310-000` → final price = product price + 20.00. The BDD binding
   still waits for the 4.2 sim-data fixture product; the coder's unit test
   uses a test-local catalog entry (temp `CATALOG` injection) — no production
   fixture product is added in this slice.
5. **Missing/unknown postal code, non-pickup:** `ValueError`, uniformly for
   all stores (including Mara ≥150 and `shipping_method=None`, treated as
   standard — current behavior kept). Pickup ignores postal entirely.
   Justification: oracle-as-truth — silently pricing 0 shipping invents a
   price. Blast radius: `benchmarks/run.py`, `benchmarks/evaluator.py`, and
   buyer tools (4.4) call the oracle unguarded; all 7 benchmark cases today
   use `01310-000`, so they are safe, but any standard/express caller without
   a known postal code now raises instead of pricing. No caller changes in
   this slice.
6. **Unknowns:** unknown product → `ValueError` (keep); unknown coupon code →
   silently ignored, no discount (keep, consistent with ACC-037/038/039);
   unknown store + non-pickup → `ValueError` (**change** from silent 0.00);
   unknown store + pickup → catalog price, shipping 0 (keep; asymmetry
   intentional, flagged).

ACC-041 expected prices verified arithmetically against the formula:
205.15 / 208.25 / 205.03 / 208.05 / 200.00.

## 4. Schema scope

- `extra="forbid"` on **`OrderCommit` only** — rejects any extra key,
  covering ACC-045's four named fields generically.
- `RunResult` stays (ACC-047 already satisfied by required fields; no frozen
  scenario demands forbid; `benchmarks/run.py`'s duplicate `RunResult` is a
  4.7 tidy-up). `InvocationState` stays (ACC-013 belongs to 4.4).
  `CaseMetadata` stays (existing validator already rejects unknown keys;
  ACC-046 is a later slice). `CartItem` untouched.

## 5. Test homes and roles

- **Coder** writes package unit tests
  (`packages/shared-python/tests/test_oracle.py`, `test_schemas.py`) and runs
  scoped pytest/ruff. Its permissions deny `*pytest*features*`, so it cannot
  run BDD bindings.
- **BDD bindings are follow-up sub-slice 4.1b, owned by `gauntlet_hardender`**
  (sole role allowed `tests/**` + `features/**/*.py`), after cleaner/architect,
  before QA: step definitions under `tests/steps/` per Plan 14 F6. Collection
  observable: exactly ACC-035…042, ACC-044, ACC-045, ACC-047 execute and pass
  (ACC-062 binding excluded until the 4.2 fixture product exists — oracle leg
  covered by coder unit test in 4.1); ACC-043/046/048…052 in the same
  `.feature` file must not collect as failures in 4.1.
- **Recorded tension:** QA's bash allows only `*pytest*features*` and denies
  `*pytest*tests*`, so the loader layout must let QA's permitted command
  actually execute the bindings. If that layout proves impossible, hardender
  loops back via the principal rather than moving steps into coder scope.

## 6. pytest-bdd pin — principal step S0

Coder/cleaner cannot edit root `pyproject.toml` (allowlist: `apps/**`,
`packages/**`, `benchmarks/**`, `tests/**`); hardender/architect/QA/specifier
are denied root edits. Only `gauntlet_main` can land it, via its `"*": ask`
fallback edit permission:

1. Add `"pytest-bdd>=8,<9"` to root `[dependency-groups].dev` (house style,
   matching `pytest>=8.3,<9`).
2. Run `uv lock` to regenerate `uv.lock`; record the resolved version.

The pin gates only hardender's 4.1b bindings (coder unit tests do not need
pytest-bdd), so S0 may land after the coder slice. If the ask is refused, the
human lands the pin manually and the principal records it.

## 7. Exit criteria (scoped-gate interpretation)

| Role | Criterion |
|---|---|
| coder | scoped pytest + ruff on touched files green |
| cleaner | CRAP < 10 on touched functions; scoped duplication PASS (literal table copy is intentional — §2) |
| architect | `scripts/gates/deps.sh` PASS, both contracts intact |
| hardender | mutation zero survivors **and** zero unchecked on touched scope (`oracle.py`, `OrderCommit`); 4.1b bindings pass |
| qa | clean-context `/review-clean` PASS citing only slice ACC ids |

Repo-wide `/gates` remains red on untouched areas (Phase 1 baseline: lint
findings, `benchmarks/run.py` CRAP 182, sim-data/ledger unchecked mutants).
Slice PASS = scoped set green + no new regressions vs baseline. This does
**not** close Phase 4.1 broadly (ledger ACC-015…019, ACC-046, profiles remain
later slices).

## 8. Risks / open questions for the human approval gate

Resolved at the gate 2026-12-10: items 1–3 — below-150 frozen at 20.00,
threshold basis = catalog subtotal, Mara express follows standard.
Remaining recorded risks:

4. New `ValueError`s (unknown postal/store, non-pickup) crash unguarded
   callers instead of returning a priced mismatch; graceful handling belongs
   to 4.4.
5. Oracle/sim-data table duplication drift until 4.2 pins the sim-data side;
   JSON data folder is the documented future direction (§2 addendum).
6. pytest-bdd pin via principal ask-fallback; QA-command vs `tests/steps/`
   layout tension for 4.1b.

## 9. Probe result 2026-12-10 — BLOCKED pre-slice (loop 2/2, escalated)

Live probe of `gauntlet_coder` write permission (precondition above) failed
twice; the slice was **not** started and no code was touched:

- Probe 1: allowed write to `packages/shared-python/tests/test_probe_write.py`
  failed — no write/edit tool exposed in the coder subagent session; even
  allowed `*pytest*`/`*ruff*` bash hit the generic `"*": deny`. File absent
  (verified by glob + `git status`).
- Human chose "fix binding, re-probe". Probe 2 (loop 2): coder session tool
  enumeration still shows **no write tool, no edit tool, no regular bash
  tool** (only read/glob/grep/background_process/agent_manager/etc.).
- Loop count: 2/2 for cause `coder-write-not-bound` → stop + escalate
  (Plan 15). `gauntlet_main` cannot fix this: its permission table denies
  `.kilo/**` edits and feature code, and tool binding is harness-level.

**Fix required before re-probe (human/harness):** bind write + edit +
regular bash tools to `gauntlet_coder` (and symmetrically
cleaner/hardender) subagent sessions; the permission tables in
`.kilo/agent/gauntlet_*.md` then govern (allow `packages/**` etc., deny
`features/**`, deny judging checks). Alternatives if custom-subagent tool
binding is unavailable: run the coder as a distinct interactive session
(`mode: all` for `gauntlet_coder`, human-edited), preserving clean context.
After the fix: re-probe (allowed write + `features/**` deny + `mutmut`
deny), then coder → cleaner → architect → S0 pin → hardender 4.1b → qa.

**Update 2026-12-10 (probe 3):** human reloaded repo Kilo config and
re-probe still shows no write/edit/regular-bash tools in the
`gauntlet_coder` task-subagent session (tree unchanged by the reload).
Repo config reload does not bind tools to task subagents in this harness;
the binding is harness-level for custom subagent types.

**Update 2026-12-10 (probes 4–8, cause refined):** live probe agents isolated
the mechanism — see `docs/references/kilo-subagent-permissions.md`. Summary:
agent registration is a reload-time snapshot (announce `.kilo/agent/` edits,
human reloads, then probe); the permission catch-all controls tool exposure
(`"*": deny` suppresses write/edit/bash entirely — the coder/cleaner/hardender
current shape; `allow`/`ask` catch-all exposes the tool); and per-path pattern
denies were **not enforced** on subagent writes in any tested shape (relative
or `**`, deny-first or deny-last, all wrote `features/**`). The "harness-level
binding" conclusion above is therefore narrowed: exposure is permission-shape
driven, but mechanical path scoping for subagent writes appears unavailable;
fix options (allow catch-all + prompt-level scoping vs `mode: all` interactive
coder vs harness fix) remain a human decision. Probe agent files
(`.kilo/agent/probe_*.md`) remain on disk untracked pending that decision.

**Update 2026-12-10 (resolution — loop closed, slice released):** the human
chose option (a): allow catch-all (`d3c44de`). Post-reload verification passed
(reference doc, final update): coder/cleaner/hardender/specifier subagents
have write/edit/bash; qa/architect are bash-only with scalar `edit: deny`.
Accepted residual risk: `features/**` and judging-command denies are
prompt-level for subagents (finding 3) — author≠reviewer now rests on clean
invocations, exclusive downstream gate ownership, and diff+gates-only review
inputs, not mechanical path scoping. Smoke expectations and plans 12/13/15
reconciled in the same pass; the `waffles_write_wizard` probe agent is retired
(deletion requires a human config reload to refresh the registration
snapshot). Sequence resumes: coder → cleaner → architect → S0 pin →
hardender 4.1b → qa.
