# 33 — Lint burndown: shared/seller-tests slice (behavior-preserving)

## Goal and scope

Remove the 17 pre-existing Ruff findings under
`packages/shared-python/**` and `apps/seller-api/tests/**` on branch
`slice/lint-shared-burndown` (base `main` @ `802049f`), with
provably behavior-identical fixes only. No logic changes, no test
assertion changes.

Scope guards respected: edits confined to `packages/shared-python/**`,
`apps/seller-api/tests/**`, and this note. Untouched:
`apps/buyer-api/**`, `benchmarks/**`, `features/**`, root configs
(`pyproject.toml`, `uv.lock`, `kilo.json`), `scripts/gates/**`,
`.kilo/**`, `AGENTS.md`, `DONT-MODIFY-*`.

## Why no human gate is needed (mechanical slice rationale)

Every fix is a Ruff safe (`[*]`) rewrite in a category listed below,
each with a local semantic proof (grep / runtime check) recorded here.
No behavior, API, or assertion surface changes, so there is no frozen
acceptance id to consult and no design decision to approve: the
expected outcome is fully determined by "same behavior, fewer lint
findings". The test gate is the arbiter and must stay green.

## Counts (re-verified by the coder before editing)

- Scoped before: `uv run ruff check packages/shared-python apps/seller-api/tests`
  = **17 errors** (15 fixable with `--fix`; the 2 `UP035` resolve once
  `UP006` rewrites the annotations and the `typing` import is dropped).
- Repo-wide before: `uv run ruff check .` = **51 errors**.
- Scoped after: **All checks passed!** (exit 0).
- Repo-wide after: **34 errors** — exactly 51 − 17.

## Fixes applied, per file, with behavior-identical proof

### `apps/seller-api/tests/conftest.py` — I001 (import sort)

`x402` (third-party) now precedes `seller_api.main` (first-party).
Import order within a test module does not affect the imported
objects; nothing executes between the imports.

### `apps/seller-api/tests/test_facilitator_adapter.py` — I001 (import sort)

`seller_api.main` imports moved after the `x402` block. Same proof as
above: pure reordering of top-level imports, no code between them.

### `packages/shared-python/src/shared_python/__init__.py` — I001 + RUF022

- I001: relative imports sorted (`.cases`, `.in_memory_ledger`,
  `.ledger`, `.oracle`, `.profiles`, `.prompts`, `.schemas`). No
  circular risk: leaf modules import submodules directly
  (`cases`/`oracle`/`profiles` use relative submodule imports;
  `in_memory_ledger`/`dynamo_ledger` import
  `shared_python.ledger`), and none reads `shared_python/__init__.`
  attributes at load time. Submodule loading during package init is
  order-independent for these direct submodule imports.
- RUF022: `__all__` sorted; same set of 12 names, order only.
  `from shared_python import *` consumers see the identical name set.

### `packages/shared-python/src/shared_python/cases.py` — F401

Removed unused `.schemas.CaseMetadata` from the import. Proof:
grep finds no `from shared_python.cases import ... CaseMetadata` and
no `shared_python.cases.CaseMetadata` anywhere; the only other
mention in `cases.py` is docstring prose. `cases.__all__` is
`["CASES", "EXPECTED_COMMITS"]` and never included it. The canonical
export is unchanged: `shared_python/__init__.py` still imports
`CaseMetadata` from `.schemas`, and its definition stays in
`schemas.py`. Consumers (`benchmarks/run.py` imports it from
`shared_python.schemas`; `benchmarks/tests/test_evaluator.py` from
`shared_python`) are unaffected.

### `packages/shared-python/src/shared_python/in_memory_ledger.py` — UP035 (×2), UP006 (×6), FURB157 (×3)

- UP006: `Dict`→`dict`, `Tuple`→`tuple` in annotations only
  (5× `Dict`, 1× `Tuple`, both `Dict[str, Dict[...]]` occurrences).
  Builtin generics are valid at runtime on the project's
  `requires-python = ">=3.13"`; annotations are never evaluated as
  values in this module.
- UP035: the now-unused `from typing import Dict, Tuple` line was
  removed. Grep after the fix confirms zero remaining `Dict`/`Tuple`
  tokens in the file, so nothing references the removed names.
- FURB157: `Decimal("0")` → `Decimal(0)` (3 sites). Runtime proof:
  `Decimal("0").as_tuple() == Decimal(0).as_tuple()` ==
  `DecimalTuple(sign=0, digits=(0,), exponent=0)`, and
  `repr` of both is `Decimal('0')`. Identical value, sign, digits,
  and exponent.

### `packages/shared-python/tests/test_schemas.py` — I001 (import sort)

Blank line separating third-party (`pydantic`) from first-party
(`shared_python`) imports. Formatting only.

## Excluded findings

None. All 17 scoped findings were fixed; no finding required a
semantic judgment, so nothing was excluded or deferred.

## New `noqa` justifications

None. No `noqa` comments were added.

## Verification (coder-run, scoped rules only)

- `uv run ruff check packages/shared-python apps/seller-api/tests`
  → `All checks passed!`
- `uv run ruff check . --statistics` → 34 errors (51 − 17).
- `./scripts/gates/test.sh` → `test gate: PASS` (coverage TOTAL 98%).
- `git diff` inspected hunk by hunk: only the categories above; no
  logic or assertion changes. Mutation/complexity/dependency/
  duplication gates intentionally not run (downstream roles own them).
