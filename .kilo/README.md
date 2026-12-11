# Gauntlet for Kilo — copy this cast to a new project

> How to transplant the gauntlet (the Kilo cast in this folder) into another
> project. Provenance in this repo: cast design in
> `docs/plans/13-gauntlet-kilo-agents.md`, operating procedure in
> `docs/plans/15-role-protocol.md`, locked directives in
> `docs/adr/0005-locked-agent-directives.md` (ADR 0005 overrides SwarmForge
> defaults wherever they conflict), live permission probes in
> `docs/references/kilo-subagent-permissions.md`, pilot slice in
> `docs/plans/16-phase4-1-pilot-slice.md`.

## Short answer

Copy **`.kilo/`** plus root **`kilo.json`** (no leading dot — there is no
`.kilo.json`) and the cast is registered. That is the minimum transplant.
A faithful gauntlet also carries two adapted companions: the constitution
block (invariants in the new project's `AGENTS.md`) and the pinned gate
scripts (`scripts/gates/*` with project-specific tool config). The frozen
acceptance *method* transfers; the acceptance *scenarios* never do — the
new project freezes its own with a human before coding.

| Piece | Path here | Copy? |
|---|---|---|
| Agent prompts (7 roles) | `.kilo/agent/gauntlet_*.md` | Yes — then adapt project bindings (§3) |
| Commands (`/gates`, `/handoff`, `/review-clean`) | `.kilo/command/*.md` | Yes |
| Global defaults (`default_agent`, permissions) | `kilo.json` (repo root) | Yes |
| This guide | `.kilo/README.md` | Yes |
| Constitution (locked directives) | `AGENTS.md` block + ADR 0005 | Extract/adapt, never verbatim |
| Role protocol / cast design | `docs/plans/15-role-protocol.md`, `docs/plans/13-gauntlet-kilo-agents.md` | Copy as reference or strip cross-refs from prompts |
| Pinned gates | `scripts/gates/*`, `scripts/smoke-cast.py` | Python projects: copy + repoint (§4.2). Other stacks: rewrite |
| Tool config + pinned versions | root `pyproject.toml` (`[dependency-groups].dev`, `[tool.coverage]`, `[tool.mutmut]`, `[tool.importlinter]`), `uv.lock` | Adapt sections; regenerate lockfile, never copy it |
| Frozen acceptance | `features/*.feature`, `features/steps/*.py` | Create fresh for the new domain (§4.3) |

## 1. Minimum transplant

```bash
cp -r /path/to/desafio-2/.kilo /path/to/new-project/
cp /path/to/desafio-2/kilo.json /path/to/new-project/kilo.json
```

Root `kilo.json` (verbatim):

```json
{
  "$schema": "https://app.kilo.ai/config.json",
  "default_agent": "gauntlet_main",
  "share": "manual",
  "permission": {
    "bash": "ask",
    "edit": {
      "*": "ask"
    },
    "external_directory": "deny"
  }
}
```

Then **reload Kilo / start a fresh session**: agent registration is a
reload-time snapshot, so an already-open session does not see the new
agents until reload. Two properties of the agent frontmatter must survive
the copy untouched:

- Worker agents (coder, cleaner, hardender, specifier) end their
  permission tables in a `"*": allow` catch-all. That catch-all is what
  exposes write/edit/bash tools to subagents at all; tightening it to
  `"*": deny` silently removes the tools (live probe findings). Per-path
  denies (`features/**: deny`, judging-command denies) are prompt-level
  scoping for subagents, not mechanical enforcement — accepted residual
  risk; author ≠ reviewer rests on clean invocations, exclusive downstream
  gate ownership, and reviewers receiving diff + raw gate output only.
- `gauntlet_qa` and `gauntlet_architect` keep scalar `edit: deny`
  (read-only), and `gauntlet_main` keeps its `"*": ask` fallback with
  explicit denies ahead of it (untouchable files, `kilo.json`, `.kilo/**`,
  `AGENTS.md`, per-gate scripts, shell chaining) so the aggregate gate
  cannot smuggle a second command.

Excerpt — `gauntlet_coder` frontmatter shape (abbreviated):

```yaml
---
description: Coder — implements one approved behavior slice with TDD …
mode: subagent
steps: 25
permission:
  write:
    "apps/**": allow
    "packages/**": allow
    "tests/**": allow
    "features/**": deny
    "*": allow        # <- required: exposes the tool to the subagent
  bash:
    "*mutmut*": deny
    "*scripts/gates/check.sh*": deny
    "*pytest*": allow
    "*": allow        # <- required, same reason
---
```

## 2. Roles at a glance

| Agent | Mode / steps | Owns exclusively | Edits |
|---|---|---|---|
| `gauntlet_main` | primary / 120 | sequencing, loop counting, handoffs, `/gates` evidence | `docs/plans/**` |
| `gauntlet_specifier` | all / 15 | working specs, proposed Gherkin deltas for human freeze | `docs/plans/**`; `features/**` = ask (human gate) |
| `gauntlet_coder` | subagent / 25 | implementation + focused unit tests (TDD) | code trees + `tests/**` |
| `gauntlet_cleaner` | subagent / 15 | duplication, dead code, CRAP/size (behavior-preserving) | coder tree |
| `gauntlet_architect` | subagent / 10 | dependency direction, forbidden imports, cycles | none — report only |
| `gauntlet_hardender` | subagent / 60 | mutation hardening: kill survivors via tests | `tests/**`, `features/**/*.py` bindings |
| `gauntlet_qa` | subagent / 15 | independent frozen-acceptance verdict | none — read-only |

Sequence: human approves → specifier → human freeze → coder → cleaner →
architect → hardender → qa → human sign-off. A failing gate or QA bounce
loops back to the owning role; at 2 loops for the same cause work stops,
the handoff is written, and the cause escalates to the human. Thresholds
are never renegotiated inside a loop. There is deliberately no `/commit`
or `/deploy` command; commits need an explicit human request.

## 3. Adapt the project bindings

The prompts hardcode this repo. Search-and-adapt every hit before the
first slice:

```bash
grep -rnE 'ACC-0|ADR 000|DONT-MODIFY|shared_python|sim_data|/chat|x402' new-project/.kilo
grep -rnE 'apps/\*\*|packages/\*\*|benchmarks/\*\*|features/|docs/plans/1[456]' new-project/.kilo
```

Concretely: path scopes (`apps/**`, `packages/**`, `benchmarks/**`,
`tests/**`, `features/**`, `docs/plans/**`), frozen-set references
(`ACC-001…066`, `docs/plans/14-frozen-acceptance.md`), ADR examples in the
architect prompt (`OrderCommit`, the pricing oracle), QA's public-interface
list (`/chat`, seller x402 routes), the specifier's `ask` freeze gate on
`features/**`, and `gauntlet_main`'s deny on `DONT-MODIFY*` (rename to the
new project's untouchable file, if any). Keep step caps and role boundaries
as-is initially.

## 4. Full-fidelity transplant

### 4.1 Constitution

Extract the locked-directives block of `AGENTS.md` (pinned gates are the
only truth; frozen human acceptance before coding; author ≠ reviewer with
clean context; explicit budgets and the 2-loop escalation rule; no
commit/push/deploy without explicit human request) into the new project's
`AGENTS.md`, pointed at the new project's own ADR. Do not copy `AGENTS.md`
wholesale — its language rule, monorepo layout, and challenge references
are specific to this repo. Either copy `docs/plans/15-role-protocol.md`
(and plan 13's cast design) as reference, or strip the prompts'
cross-references to plans 12–16 so no role chases dangling files.

### 4.2 Pinned gates

One aggregate command, per-gate scripts owned by exactly one role each.
`/gates` (`.kilo/command/gates.md`) is the only sanctioned entry point; it
runs the aggregate as a `gauntlet_main` subtask and must present output
verbatim — a model summary never replaces gate output, and a nonzero exit
loops back instead of advancing.

```bash
# scripts/gates/check.sh — aggregate entry point (excerpt; summary tail elided)
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2

declare -a NAMES=(test lint complexity deps duplication mutation)
declare -a STATUSES=()
for name in "${NAMES[@]}"; do
  echo "===== gate: $name ====="
  "scripts/gates/$name.sh"
  STATUSES+=("$?")
done
echo "===== gate summary ====="
# … prints PASS/FAIL per gate; exit 1 if any gate fails …
```

Per-gate scripts in this repo (repoint the bracketed parts):

| Script | Owner role | Runs | Adapt |
|---|---|---|---|
| `test.sh` | coder (scoped) / main (aggregate) | `uv run coverage run -m pytest -q`, emits coverage JSON for CRAP | test runner + coverage sources |
| `lint.sh` | coder (scoped) | `uv run ruff check apps packages benchmarks` | linted trees |
| `complexity.sh` + `crap.py` | cleaner | radon complexity × coverage → CRAP < 10 (strict ceiling) | complexity tool |
| `deps.sh` | architect | `uv run lint-imports` (import-linter contracts) | `root_packages` + contracts |
| `duplication.sh` | cleaner | `npx jscpd@4.0.5 apps packages benchmarks --threshold 0.8` | duplicated trees |
| `mutation.sh` | hardender | `uv run mutmut run`; PASS = zero survivors **and** zero unchecked | mutation tool + scope |

Mutation gate excerpt — PASS criteria are zero survivors and zero
unchecked (`: no tests` in mutmut 3.10 output):

```bash
run_output=$(timeout "${MUTATION_TIMEOUT_SECONDS:-900}" uv run mutmut run 2>&1)
uv run mutmut results > scripts/gates/artifacts/mutation.txt 2>&1 || true
survivors=$(grep -c ": survived" scripts/gates/artifacts/mutation.txt || true)
unchecked=$(grep -c ": no tests" scripts/gates/artifacts/mutation.txt || true)
# … FAIL unless both counts are 0 …
```

Matching `pyproject.toml` sections (excerpt; rename packages/trees):

```toml
[dependency-groups]
dev = [
    "pytest>=8.3,<9",
    "pytest-bdd>=8,<9",
    "ruff>=0.9,<1",
    "coverage>=7.6,<8",
    "mutmut>=3,<4",
    "radon>=6,<7",
    "import-linter>=2,<3",
]

[tool.coverage.run]
branch = true
source = ["packages/shared-python/src", "packages/sim-data/src", "apps/buyer-api/src", "apps/seller-api/src", "benchmarks"]

[tool.mutmut]
source_paths = ["src/shared_python", "src/sim_data"]  # scope = foundation packages first
runner = "python -m pytest -q"

[tool.importlinter]
root_packages = ["shared_python", "sim_data"]

[[tool.importlinter.contracts]]
name = "shared-python is the foundation"
type = "forbidden"
source_modules = ["shared_python"]
forbidden_modules = ["sim_data"]
```

For a non-Python stack, rewrite the gate scripts and each agent's bash
allows to that stack's equivalents (test runner, linter, complexity,
mutation — e.g. Stryker for JS/TS); the cast logic is stack-agnostic, the
gate wiring is not. Record the baseline (gates on current code, expected
red, gaps listed not hidden) before touching logic — the Phase 1 pattern
in `docs/plans/12-directives-remodeling.md`.

### 4.3 Frozen acceptance (`.feature` + bindings)

Create the new project's own set: human-approved Gherkin scenarios with
stable IDs, a feature→test map doc, and `pytest-bdd` bindings owned by the
hardender. Excerpt from `features/006-oracle_commit_and_evaluation.feature`
(this repo's domain — the *shape* is what transfers):

```gherkin
Feature: Commit without prices, oracle pricing and deterministic evaluation

  @ACC-035
  Scenario: Pickup with no coupon prices at the catalog price
    Given a commit of fone-xyz from libre_store with no coupon
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 200.00 BRL

  @ACC-041
  Scenario Outline: Distance-based shipping is added by the oracle
    Given a commit of fone-xyz from <store> with no coupon
    And shipping method <method> and postal code <postal_code> in the invocation state
    When the oracle computes the final price
    Then the final price is <expected> BRL

    Examples:
      | store        | method   | postal_code | expected |
      | china_store  | standard | 01310-000   | 205.15   |
      | libre_store  | standard | 01310-000   | 208.25   |
      # … remaining rows in the frozen file …
```

Rules that make it "frozen": `.feature` files are never edited by workers
(specifier proposes deltas behind the `ask` human gate; everyone else is
denied); bindings live in `features/steps/*.py` / `tests/**` and are owned
by `gauntlet_hardender`; QA runs only the bindings through public
interfaces (`pytest` over `features/`) and never trusts a coder summary.
Binding excerpt (`features/steps/oracle_steps.py`) — parameterized steps
need `parsers.parse(...)` under pytest-bdd's exact-string parser:

```python
from pytest_bdd import given
from pytest_bdd.parsers import parse

@given(
    parse("the catalog prices are fone-xyz {price_xyz} BRL and fone-abc {price_abc} BRL"),
    converters={"price_xyz": float, "price_abc": float},
)
def catalog_prices(oracle_ctx, price_xyz, price_abc):
    assert oracle.CATALOG["fone-xyz"]["price"] == price_xyz
    assert oracle.CATALOG["fone-abc"]["price"] == price_abc
```

### 4.4 Smoke test

`scripts/smoke-cast.py` validates this cast's shape (config, modes/step
caps, command→agent wiring, a permission simulation against the on-disk
tables). It is hardcoded to this repo's paths and expectations — copy it
only if you adapt the expectations, otherwise run §5 manually.

## 5. Verification checklist

1. Reload Kilo; picker shows all seven `gauntlet_*` agents and
   `gauntlet_main` is the default agent.
2. Adapted `scripts/smoke-cast.py` passes (or manual equivalent: modes,
   step caps, command wiring, permission simulation).
3. Probe-spawn each subagent once: coder/cleaner/hardender/specifier have
   write/edit/bash tools; QA/architect are read-only (`edit: deny`). Tool
   exposure is permission-shape driven (see §1) — verify, don't assume.
4. Run `/gates` from scratch on the unmodified new code and record the
   baseline. Red is expected; a gate that cannot run at all means §4.2 is
   incomplete. Baseline gaps are listed, not hidden, and no slice advances
   on a failing scoped gate.
5. Dry-run one tiny slice end-to-end (specifier → human freeze → coder →
   cleaner → architect → hardender → QA, clean-context verdict from diff +
   raw gate output + frozen IDs only) before trusting the cast on real work.

## 6. Do not copy

`.venv/`, `__pycache__/`, `.coverage`, `.pytest_cache/`, `.ruff_cache/`,
`scripts/gates/artifacts/`, `uv.lock` (regenerate), `features/*.feature`
scenarios, application/package code, and any challenge-statement or
domain-ADR files from the source repo. The gauntlet is the cast +
constitution + pinned gates + frozen-acceptance *method*; everything
domain-specific stays behind.
