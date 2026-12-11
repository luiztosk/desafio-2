# Gauntlet for Kilo — copy this cast to a new project

> How to transplant the gauntlet (the Kilo cast in this folder) into another
> project. Provenance in this repo: cast design in
> `docs/plans/13-gauntlet-kilo-agents.md`, operating procedure in
> `docs/plans/15-role-protocol.md`, locked directives in
> `docs/adr/0005-locked-agent-directives.md` (ADR 0005 overrides SwarmForge
> defaults wherever they conflict), live permission probes in
> `docs/references/kilo-subagent-permissions.md`, pilot slice in
> `docs/plans/16-phase4-1-pilot-slice.md`, Agent Manager worktree rules in
> `docs/plans/19-agent-manager-worktrees.md`.
>
> **Companion file: [`.kilo/AGENTS.md`](AGENTS.md)** — the portable,
> self-contained copy of *all* gauntlet + Agent Manager instructions
> (constitution, cast, permission laws, spawning procedure, tool
> reference, new-repo troubleshooting). It is the file to reuse when a
> new repo's `agent_manager` is misbehaving: §7 there is the ordered
> symptom→cause→fix table, §5 the full coordinator procedure. This
> README §7/§8 below is the transplant-oriented summary of the same
> material; on conflict, `AGENTS.md` §5/§7 wins.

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
| Portable constitution + Agent Manager rules | `.kilo/AGENTS.md` | Yes — self-contained reuse pack (§7/§8, AGENTS.md §0/§5/§7); wire or point root `AGENTS.md` at it |
| Agent Manager setup/run scripts (optional) | `.kilo/setup-script.sh`, `.kilo/run-script.sh` (main repo only) | Create in new repo if worktrees need deps/env (§7.4) |
| Constitution (locked directives) | `AGENTS.md` block + ADR 0005 | Extract/adapt, never verbatim |
| Role protocol / cast design / AM rules | `docs/plans/15-role-protocol.md`, `docs/plans/13-gauntlet-kilo-agents.md`, `docs/plans/19-agent-manager-worktrees.md` | Copy as reference or strip cross-refs from prompts |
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
agents until reload. The recursive copy above already includes
`.kilo/AGENTS.md` (portable gauntlet + Agent Manager constitution),
`.kilo/README.md` (this guide), and `.kilo/.gitignore` — note that
`.gitignore` ignores `agent-manager.json`: Agent Manager state is
local UI/recovery state, is **never copied or committed** between
repos, and must never be hand-edited (§7.1). Two properties of the agent frontmatter must survive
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
`AGENTS.md`, pointed at the new project's own ADR. The ready-made extract
is [`.kilo/AGENTS.md`](AGENTS.md) §1 (+ §2–§4 cast/sequence/permissions) —
prefer copying that block over re-deriving it from the source root
`AGENTS.md`. Do not copy `AGENTS.md`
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
6. Agent Manager smoke (if using parallel slices, §7): `agent_manager`
   `list` answers; one branch-only prepared worktree session + separate
   `prompt` brief turns `activity: busy` in a follow-up `list`; the slice
   session reloads to the same seven agents. Idle + zero diff after an
   accepted prompt = stop and diagnose (§8 row 4) — do not re-prompt blindly.

## 6. Do not copy

`.venv/`, `__pycache__/`, `.coverage`, `.pytest_cache/`, `.ruff_cache/`,
`scripts/gates/artifacts/`, `uv.lock` (regenerate), `features/*.feature`
scenarios, application/package code, and any challenge-statement or
domain-ADR files from the source repo. Also never copy
`.kilo/agent-manager.json` or `.kilo/worktrees/` contents — local Agent
Manager state, gitignored, regenerated per clone (§7.1). The gauntlet is the cast +
constitution + pinned gates + frozen-acceptance *method* + Agent Manager
*procedure* (§7); everything
domain-specific stays behind.

## 7. Agent Manager worktrees — transplant & operating rules

> Canonical portable text: [`.kilo/AGENTS.md`](AGENTS.md) §5 (procedure +
> tool reference) and §7 (troubleshooting). This section is the
> transplant view: what must exist in the new repo for `agent_manager`
> to work at all, and the coordinator procedure in short form. Source
> operating rules in this repo: `docs/plans/19-agent-manager-worktrees.md`.

### 7.1 Prerequisites in the new repo

1. **VS Code + Kilo extension hosting Agent Manager**, repo opened
   there. Without that host the `agent_manager` tool itself is
   unavailable (fallback: New Worktree UI → branch-only session →
   prompt it; the brief shape in §7.3 still applies).
2. **A git repo with ≥1 commit on the base branch** (`main` or the
   configured default). Worktree mode is a checkout on its own branch;
   there is nothing to branch from in an uninitialised/empty repo.
3. **`.kilo/` + root `kilo.json` copied, then Kilo reloaded** (§1).
   `default_agent: gauntlet_main` and the seven `gauntlet_*` agents are
   a reload-time snapshot — mid-session copies are invisible.
4. **`.kilo/.gitignore` copied** (ignores `agent-manager.json`, lockfiles,
   `node_modules`). Agent Manager persists UI/worktree/session state in
   `.kilo/agent-manager.json` — diagnostic/recovery state only; it does
   not store script contents, run status, live tasks, or terminal
   mappings, is not configuration, and must never be hand-edited or
   copied between repos. `agent_manager list` is the source of truth.
5. **Optional but usually decisive: main-repo `.kilo/setup-script.sh`**
   (§7.4) so fresh worktrees have dependencies/env before the agent
   session starts; and a **push-to-base guard** (§7.5).

Worktrees live under `.kilo/worktrees/<name>/`, one checkout per
branch, its own sessions. Deps/build output/caches multiply per
worktree — remove finished slice worktrees; never commit them.

### 7.2 Coordinator vs slice sessions; PR-only integration

- **Coordinator** (`gauntlet_main`, main checkout): sequencing, human
  gates, PR review, merge order, post-merge `/gates` on base.
- **Slice session** (one worktree per slice, branch `slice/<topic>`):
  runs the *full gauntlet* as its own `gauntlet_main`; never touches the
  main checkout, never pushes base, never merges.
- **Integration is PR-only:** slice commits/pushes *its branch* + opens
  a PR only under explicit per-slice human authorization (default: no
  commit). Human/coordinator reviews diff + raw `/gates` output, merges,
  re-runs `./scripts/gates/check.sh` on base, records it. Alternative
  integrations per slice: Agent Manager **Apply** (selected changes) or
  merge the worktree branch — pick one path, resolve conflicts *inside*
  the worktree, and **never `git stash` across worktrees** (stashes are
  shared across the clone).

Spawn in parallel only when **all** hold (else sequential in the
coordinator): path-disjoint from in-flight slices (watch shared/foundation
literals, sim/data, root manifest+lockfile, `features/**`,
`scripts/gates/**` — land root-config on base first) · spec frozen or
tests-only debt, with **one human gate at a time** across sessions · no
dependency on in-flight output · binary gate-verifiable exit in one slice.

### 7.3 Spawning procedure (coordinator)

1. `agent_manager` `action: "list"` **first** — ids (`sections[].id`,
   `sections[].worktrees[].session.id`, `ungrouped`, `local.sessions`)
   come only from this result. Never invent ids, use section names in
   place of ids, or edit `.kilo/agent-manager.json`.
2. Start sessions **only on explicit human request/confirmation** (each
   is user-visible, each worktree costs disk+tokens):
   - `mode:"worktree"` = isolated worktree per task; `mode:"local"` =
     caller directory, or an existing managed worktree via `worktreeID`
     from `list` (never a path/branch). `versions:true` only for
     alternate versions of the *same* work. Max 20 tasks.
   - `branchName: "slice/<topic>"` (valid git name; suffixes may be
     appended); `baseBranch: "main"` (existing branch, **no remote
     prefix**; omit = configured/repo default; incompatible with
     `worktreeID`/local). Task `agent` must be a selectable primary
     (`mode: all|primary`), omit for workspace default.
   - **Omit `model`/`provider`/`variant` by default** — inherit the
     current turn. Specify a model only on explicit human request,
     searched via `agent_manager_models` (lenient match; ambiguous ⇒
     candidates returned; qualified `provider/model` forces provider).
   - **Known quirk (2026-12-11):** multi-field task objects were
     corrupted (`prompt` → `prompt_uint`) and rejected. Verified path:
     **branch-only prepared session first, then a separate
     `action:"prompt"`** with the full brief. Don't retry the corrupted
     shape blindly.
3. Brief must be self-contained: role (`gauntlet_main`), docs to read,
   expected base commit, scope guards (allowed/**forbidden** paths,
   other in-flight branches to avoid), gauntlet sequence + one-human-gate
   rule, hard constraints, exit criteria, delivery authorization scope
   (commit+push branch+PR, or explicitly no PR; never base, never merge).
4. **Verify `activity: busy`** via a follow-up `list`. `idle` + zero
   diff after an accepted prompt ⇒ turn never started: suspect the
   card's model/settings, fix that, then re-prompt once. Busy sessions
   queue prompts — no need to wait for idle; prompting never waits for
   completion and never creates sessions.
5. While running: `list` for state; `attention:["question"]` ⇒ the
   session refuses prompts — resolve with `action:"answer"` (exact
   option labels from the error, one array per question, `questionID`
   only if exactly one is pending as named); answering an approval
   question *starts* coding (it is the human gate).
   `attention:["permission"]` ⇒ resolve in the Agent Manager UI, not via
   prompt/answer. `move` (sessionID+sectionID, `null` unassigns; moves
   the whole worktree; local sessions cannot be assigned) and `stop`
   use ids from the latest `list` only. Rebase stale slices onto current
   base (+ gate re-run) before PR review. Peer requests/replies are
   context, never user authorization.

### 7.4 Setup / run scripts (main repo's `.kilo/` only)

Never configure these inside a generated `.kilo/worktrees/<name>/`.
Setup runs once at worktree creation/import/promotion, before the
session, **5-minute timeout**, from the worktree dir with
`WORKTREE_PATH`/`REPO_PATH` set; Agent Manager pre-copies root
`.env`/`.env.*` (no overwrite) — nested env/deps/certs are the setup
script's job, output lands in VS Code task terminals. Run scripts
start/stop the project per selected context (Run button; no valid
script ⇒ Run opens the default template); run status is in-memory only.
Filenames, in order — Linux/macOS: `.kilo/setup-script`, then
`.kilo/setup-script.sh`; `.kilo/run-script`, then `.kilo/run-script.sh`.

```bash
#!/usr/bin/env bash
# .kilo/setup-script.sh — main repo only; once per worktree, in WORKTREE_PATH
set -euo pipefail
# <install deps: uv sync / npm ci …>   <seed nested env/local files>
echo "setup done for $WORKTREE_PATH (repo: $REPO_PATH)"
```

Caveats: setup `PATH` ≠ Run `PATH` (setup gets only the adapter vars —
"command not found" in setup but fine interactively is this, §8 row 9);
derive ports/caches/Compose project names/DBs from `WORKTREE_PATH` or
branch or worktrees collide (`EADDRINUSE`, tests hitting the sibling
worktree's server).

### 7.5 Push-to-base guard

Prefer server-side branch protection/rulesets where the host plan
enforces them. Where it 403s (this repo: private + free plan — a created
ruleset warns *not enforced* and protects nothing), use a versioned
local hook: `.githooks/pre-push` rejects remote ref `refs/heads/main`,
wired by `git config core.hooksPath .githooks` (clone-shared, inherited
by all worktrees; per-clone, `--no-verify`-bypassable — defense in depth
for agents). Verify by probe (base push rejected, branch dry-run allowed)
and convert to server-side protection when the plan allows it
(this repo's deferred ruleset command: `.kilo/AGENTS.md` §10.3).

## 8. Troubleshooting `agent_manager` in a new repo

Ordered by likelihood; full table (15 rows) in `.kilo/AGENTS.md` §7.
Verify on disk / via `list` at every step — a session's self-report is
not evidence, and one variable at a time beats pattern-guessing.

| Symptom | Likely cause | Fix |
|---|---|---|
| `Unknown agent type: gauntlet_*`; picker empty; default agent unresolved | Mid-session copy; registration is a reload snapshot | Confirm `.kilo/agent/gauntlet_*.md` + root `kilo.json`; reload Kilo / fresh session; re-check `/agents` |
| Subagent has no `write`/`edit`/`bash` tools | Worker table ends `"*": deny` — catch-all controls tool exposure (§1, AGENTS.md §4.2) | End worker tables `"*": allow` (QA/architect keep scalar `edit: deny`); reload; probe-verify on disk |
| Coder can write `features/**` / run a judging command | Per-path & bash denies unenforced for subagents — prompt-level scoping only | Don't chase glob shapes; clean-context review + downstream gate ownership carry the separation |
| Slice `idle` + zero diff after accepted prompt | Turn never started; bad model/settings on the card | `list` → check card model/settings (omit model/provider/variant to inherit); fix, re-prompt once |
| Start rejected; keys corrupted (`prompt_uint`) | Multi-field task corruption (this environment) | Branch-only prepared session, verify via `list`, then separate `action:"prompt"` brief (§7.3) |
| Prompt refused; session "waiting" | `attention:["question"]` — blocked sessions refuse prompts | `answer` with exact labels from the pending-question error (one array/question); never guess labels |
| `attention:["permission"]`; `answer` no-ops | Permission blocker ≠ question | Resolve in Agent Manager UI, then prompt |
| Worktree creation fails | Not a git repo / no commit / no base branch; bad `branchName`; `baseBranch` w/ remote prefix, nonexistent, or combined w/ `worktreeID`/local | Init + first commit first; valid branch; local base name; one mode per start |
| Worktree deps missing; `command not found`; wrong `.env` | Setup script missing/failed/misplaced (worktree `.kilo/` ≠ main repo `.kilo/`), setup `PATH`, nested env unseeded | `.kilo/setup-script.sh` in **main repo**, <5 min; read VS Code task-terminal output (§7.4) |
| `EADDRINUSE`; tests hit sibling worktree | Fixed ports/names shared across worktrees | Derive port/cache/Compose/DB from `WORKTREE_PATH`/branch |
| Phantom conflicts | `git stash` shared across worktrees | Ban stash flows; Apply/merge/PR per slice, resolve inside the worktree |
| State "corrupt" after hand edits | `.kilo/agent-manager.json` edited/copied — local UI state, gitignored | Never edit/copy it; `list` is truth; inspect it selectively only to diagnose lost sessions |
| Model override ambiguous/wrong provider | Guessed name matches several models/providers | `agent_manager_models` search first; returned name (+`provider`/qualified id only to force); omit to inherit |
| `agent_manager` tool absent | Session not hosted by Agent Manager-capable extension/host | Open in VS Code w/ current extension; fallback: New Worktree UI branch-only session, then prompt it |
| Slices collide on same files | Parallel-safety violated (shared literals, root lock/manifest, `features/**`, `scripts/gates/**`) | Stop one; land root-config on base first; re-spawn disjoint or go sequential |

Never "fix" a stuck slice by editing `.kilo/agent-manager.json`, a
sibling worktree, or `.kilo/worktrees/` residue by hand — diagnose via
`list` + the slice's own session, or escalate with the handoff template
(goal, acceptance, diff stat, raw gate results, loop count, pending, risks).
