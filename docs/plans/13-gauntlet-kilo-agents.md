# 13 — Gauntlet in Kilo Code: agents, commands, and gates

> Executes the Uncle Bob gauntlet (Jul 2026) / SwarmForge six-pack
> (`docs/references/uncle-bob-ai-agent-directives.md` §2, §4.5) inside Kilo
> Code, under the locked directives of `docs/adr/0005-locked-agent-directives.md`
> and the gated phases of `docs/plans/12-directives-remodeling.md`.
> Companion per-model calibration: `docs/plans/11-directives-by-model.md` §6-§8.
> Current state (2026-12-10): Plan 12 Phases 0–2 done; Phase 3 cast landed
> (`.kilo/agent/gauntlet_*.md` — ids prefixed `gauntlet_` for picker
> visibility, 2026-12-10 — `.kilo/command/*`, root `kilo.json`,
> `docs/plans/15-role-protocol.md`, `scripts/smoke-cast.py` — 82 checks
> ALL PASS, clean-context review PASS). Live §7.1–§7.3 probes
> (Plan 16 §9) resolved tool exposure via the allow catch-all (human
> option (a), `d3c44de`); mechanical per-path denial for subagents was
> falsified by probe — see §3 correction and D4. `AGENTS.md` remains the
> loaded constitution alongside the cast.
>
> **Scope of this document:** planning only (`.md`). Creating `.kilo/*`,
> `kilo.json`, `scripts/gates/*`, or any logic is implementation and follows
> Plan 12 order: pinned gates (Phase 1) → frozen acceptance (Phase 2) →
> Kilo cast (Phase 3) → pilot slice (Phase 4) → local A/B (Phase 5).
> A phase never advances with a failing gate; no commit without explicit request.

## 1. Target topology (SwarmForge six-pack, Kilo-native)

Six roles, exclusive artifacts/checks/handoffs, principal orchestrates.
Topology in Kilo v1 = **task subagents in one checkout, sequenced by the
principal** (clean context = fresh subagent session; handoff = files).
Agent Manager worktrees per role are a deferred experiment (§6, D1).

```
human ──approve──► specifier ──freeze──► coder ──► cleaner ──► architect ──► hardender ──► QA ──► human sign-off
                     ▲                      │           │            │             │           │
                     └────── loop-back (max 2 per cause → human) ───┴─────────────┴───────────┘
```

Rules inherited from the gauntlet, unchanged:

- Operator approval gate after specifier; frozen acceptance is not disposable,
  working specs are.
- **Coder owns none of the judging checks:** cleaner owns duplication/dead
  code, architect owns dependency direction, hardender owns mutation,
  QA owns acceptance. Enforced by Kilo permissions (§3), not prose.
- Reviewers receive **diff + raw gate output + frozen acceptance only** —
  never the coder's summary (ADR 0005 item 4).
- Human draws/owns module boundaries (ADR 0004); agents fill inside them.

## 2. The cast — `.kilo/agent/*.md`

One file per role. Frontmatter fields used: `description`, `mode`
(`primary`|`subagent`|`all`), `steps` (budget, ADR 0005 item 6), `permission`.
`model` left unset in v1 (inherit session model; routing per ADR 0005 item 7
and plan 11 §10.4 — see decision D5). Prompts are short: role scope, exclusive
inputs/outputs, forbidden actions, handoff format. Detail lives in gates.

| File | Mode | Steps | Owns (exclusive) | May edit | May run (bash) | Must not |
|---|---|---|---|---|---|---|
| `.kilo/agent/gauntlet_main.md` (principal) | `primary` | 120 | sequencing, loop counting, handoffs, escalation | `docs/plans/**` (handoff notes only) | `git status/diff/log`, invoke `/gates` evidence | write feature code; review own diff; skip gates |
| `.kilo/agent/gauntlet_specifier.md` | `all` | 15 | working spec from a human goal; proposes Gherkin deltas | `docs/plans/**`, proposed `features/**` marked draft | read-only (`git status/diff`) | code; edit frozen acceptance without human freeze (§4) |
| `.kilo/agent/gauntlet_coder.md` | `subagent` | 25 | implementation + focused unit tests (test behavior) | `apps/**`, `packages/**`, `benchmarks/**` | package tests/lint for touched scope only | **mutation, CRAP, duplication, dependency checks** (denied) |
| `.kilo/agent/gauntlet_cleaner.md` | `subagent` | 15 | duplication < threshold, dead code, size/complexity cleanup | same tree as coder, behavior-preserving only | duplication + lint tools | change behavior; touch tests' assertions; run mutation |
| `.kilo/agent/gauntlet_architect.md` | `subagent` | 10 | dependency direction (ADR 0004), forbidden imports, cycles | none (report only; fixes loop back to coder) | import/dependency checker | feature code; approve its own report |
| `.kilo/agent/gauntlet_hardender.md` | `subagent` | 60 | mutation hardening: kill survivors by fixing tests | `tests/**`, `features/**` test bindings only | mutation tool, coverage | weaken/delete tests to pass; edit production code |
| `.kilo/agent/gauntlet_qa.md` | `subagent` | 15 | independent acceptance via public interfaces/UI | none (read-only) | frozen acceptance suite only | implementation; trust coder summary |

Notes:

- Name `gauntlet_hardender` keeps the SwarmForge spelling `hardender` verbatim.
- `gauntlet_main` steps raised 40 -> 120 by human decision 2026-12-11 after repeated cap hits.

### 2.1 Source prompts to pull first (Phase 3 prerequisite)

Before writing any `.kilo/agent/*.md`, pull Uncle Bob's SwarmForge prompts
verbatim from `github.com/unclebob/swarm-forge` (six-pack branch) and use
them as the starting drafts for the Kilo role prompts — adapt, do not copy
blindly (calibration per plan 11 §6; Kilo permissions per §3):

| SwarmForge source (verbatim) | Feeds Kilo agent |
|---|---|
| `swarmforge/roles/coder.prompt` (six-pack) | `gauntlet_coder` — incl. "does not own mutation/CRAP/DRY checks" |
| `swarmforge/roles/architect.prompt` (six-pack) | `gauntlet_architect` — dependency rule, architecture checks |
| `swarmforge/roles/QA.prompt` (six-pack) | `gauntlet_qa` — final independent verification via UI only |
| cleaner / hardender / specifier role prompts (six-pack `roles/`) | `gauntlet_cleaner`, `gauntlet_hardender`, `gauntlet_specifier` |
| `swarmforge/constitution/articles/engineering.prompt` (main) | `gauntlet_main` principal + all roles (anti-proxy-metrics guards) |
| six-pack `README.md` (topology/constitution note) | §1 topology + handoff ownership |

Raw URLs are recorded in
`docs/references/uncle-bob-ai-agent-directives.md` §2 (evidence table,
lines for SwarmForge rows). Fetch into a scratch/compare step during
Phase 3 (diff against the Kilo adaptation in the phase report); do not
vendor the prompts into this repo unless a later ADR says so.
- `gauntlet_specifier` is `mode: all` so the human can dialogue with it directly
  (approval gate); the other workers are `subagent` (principal delegates via
  the task tool, clean context per invocation). Author ≠ reviewer holds even
  when one model fills every role: the session/context differs and QA never
  sees the coder's summary.
- `steps` caps are first budget; time/token caps and the 2-loop escalation
  rule live in the principal prompt + handoff template (§5).

## 3. Permissions — the coder-cannot-self-certify rule, mechanized

Project `kilo.json` (repo root, `$schema: https://app.kilo.ai/config.json`)
sets safe global defaults; per-agent frontmatter `permission:` tightens.
Kilo permission actions are `allow|ask|deny`, pattern-matched; **verify
first-match vs last-match semantics in the installed Kilo version with the
§7 smoke tests before trusting them** (decision D4).

> **Empirical correction (2026-12-10, probes 1–8):** the catch-all action
> controls tool exposure (`"*": deny` removes write/edit/bash from subagent
> sessions); per-path denies are not enforced on subagent writes in any
> tested shape. Worker tables therefore use `"*": allow` catch-alls;
> mechanical path scoping is unavailable for subagents and role separation
> rests on clean invocations + exclusive downstream gate ownership +
> diff/gates-only review inputs. Evidence:
> `docs/references/kilo-subagent-permissions.md`; decision D4 below.

Global defaults (deny-by-default posture):

```jsonc
{
  "$schema": "https://app.kilo.ai/config.json",
  "default_agent": "gauntlet_main",
  "share": "manual",
  "permission": {
    "bash": "ask",
    "edit": { "*": "ask" },
    "external_directory": "deny"
  }
}
```

Per-role examples (full tables written in Phase 3; patterns tuned there):

```yaml
# .kilo/agent/gauntlet_coder.md
permission:
  edit:
    "apps/**": allow
    "packages/**": allow
    "benchmarks/**": allow
    "*": deny
  bash:
    "*mutmut*": deny        # mutation belongs to hardender
    "*xenon*": deny         # CRAP belongs to cleaner
    "*jscpd*": deny         # duplication belongs to cleaner
    "*lint-imports*": deny  # dependencies belong to architect
    "*": ask
```

```yaml
# .kilo/agent/gauntlet_qa.md
permission:
  edit: deny
  bash:
    "*pytest*features*": allow
    "*": deny
```

Open details for Phase 3 (record in that phase, do not guess now): exact
tool binary names after Phase 1 pinning; whether `ask` prompts are acceptable
in unattended subagent runs or must become narrow `allow` lists; MCP none.

## 4. Commands — `.kilo/command/*.md`

Minimal surface; each command is a thin template over the Phase 1 gate
entry point. `$ARGUMENTS` carries scope (package/path).

| Command | Agent route | Template essence |
|---|---|---|
| `/gates $ARGUMENTS` | principal (subtask) | `` !`./scripts/gates/check.sh $ARGUMENTS` `` — verbatim gate output into context; exit ≠ 0 = loop back |
| `/review-clean` | `gauntlet_qa` (subtask: true) | diff + `/gates` output + frozen acceptance ids; verdict = pass/bounce with failing ids only |
| `/handoff` | principal | fixed template: sliced goal, diff stat, gate results (raw), loop count, pending items, risks (§5) |

Deliberately no `/commit`, `/deploy`: commits need explicit human request
(repo rule), deploys stay manual (ADR 0004).

## 5. Handoff and budgets (Plan 12 Phase 3 deliverable)

Every role boundary writes a handoff (principal collects; coder summary
never crosses to reviewers):

```
goal: <sliced task id>        acceptance: <frozen feature ids>
diff: <stat + paths>          gates: <raw /gates output or artifact path>
loops: <n>/<cause>            pending: <text>
risks: <text>
```

Budgets: per-agent `steps` (§2); max 2 gate loop-backs per cause, then
escalate to human; sliced tasks sized to effective context (Qwen local
~32–64K, Nemotron adherence ≤256K — ADR 0005 item 6). Role protocol text
(1 page) is §1-§5 of this plan plus the handoff template; Phase 3 closes
when the cast exists and smoke tests pass (§7), not on prose alone.

## 6. Sequencing against Plan 12

| Plan 12 phase | This plan delivers | Exit evidence |
|---|---|---|
| 1 — Pinned gates | Tool choices + pins in root `pyproject.toml` `[dependency-groups].dev` / lockfiles; `scripts/gates/check.sh` (aggregate, exit ≠ 0) + per-gate scripts; fix root hatchling packaging (baseline `uv run` at repo root fails: empty `packages = []` wheel discovery — found 2026-12-10); recorded baseline per function/module | Commands run from scratch; baseline attached; CRAP < 10 / mutation / coverage reported, gaps listed |
| 2 — Frozen acceptance | `features/*.feature` from plans 01–05/09 (form→CEP→offer→store fork; ceiling; `commit_order` without prices ADR 0001; oracle sole price truth); human freeze checklist; feature→test map | Executable suite (or named skeleton); no feature's test authored same-session as its implementation |
| 3 — Kilo cast | §2-§5 files created (starting from the §2.1 SwarmForge prompts pulled verbatim); §7 smoke tests; `kilo.json` | `/agents` lists cast; permission denials fire; clean-review bounce works |
| 4 — Pilot slice | Full gauntlet on `packages/shared-python` first (Plan 12 order), one small slice, human approval after specifier | Slice green gates, reviewed by QA role ≠ coder, loop count recorded |
| 5 — Local A/B | Same harness across routings (Ember-free baseline vs post-window candidates, plan 11 §8) | A/B report; successor ADR before any threshold change |

Gate tooling candidates (Phase 1 decides and pins; standard tools only —
no invented proxies, per SwarmForge constitution): `pytest`, `coverage.py`,
`mutmut` (mutation), `radon`+`xenon` or pinned equivalent (complexity/CRAP),
`jscpd` or `pylint --disable=all --enable=duplicate-code` (duplication),
`import-linter` (ADR 0004 contracts), `ruff` (already present). TS side
(`apps/web`, `infra`): existing `tsc`/`eslint` entry points inventoried in
Phase 1; parity decision D3.

## 7. Verification of the cast itself (Phase 3 exit tests)

1. Fresh Kilo session in repo: `gauntlet_main` is default agent; `/agents` lists
   all seven roles; tools/commands `/gates`, `/review-clean`, `/handoff`
   resolve to `.kilo/command/*`.
2. Permission smoke: as `gauntlet_coder`, attempt mutation command → denied/asked,
   never silently run; as `gauntlet_qa`, attempt an edit → denied; as `gauntlet_specifier`,
   attempt a code edit → denied.
3. Clean-context smoke: plant a known-bad diff (failing frozen feature);
   `/review-clean` fed only diff + gate output must bounce it citing the
   feature id, without seeing any coder summary.
4. No-role drift: `git status` after a specifier+QA-only dry run shows no
   source changes.

## 8. Open decisions (human, before/at the owning phase)

- **D1 Topology:** task subagents in one checkout (v1, recommended) vs
  Agent Manager worktrees per role (true isolation; needs
  `.kilo/setup-script.sh`, derived ports/caches, merge/apply integration,
  no `git stash` across worktrees). Worktree mode may still be used to run
  *parallel slices*, not parallel roles on one slice.
- **D2 Gherkin runner:** `pytest-bdd` vs `behave` (Phase 2).
- **D3 TS gate parity:** which of CRAP/mutation/coverage apply to
  `apps/web`/`infra`, or Python-only with `tsc`+`eslint` as their gates.
- **D4 Permission semantics. DECIDED empirically 2026-12-10 (§7.2 probes):**
  catch-all controls subagent tool exposure; per-path denies unenforced on
  subagent writes; `ask` auto-resolved in subagent context. Adopted: allow
  catch-all + prompt-level scoping (option (a)); revisit only on harness
  change. See `docs/references/kilo-subagent-permissions.md`.
- **D5 Model pinning:** per-agent `model:` frontmatter vs inherit-session
  (v1 = inherit; pin only after Phase 5 A/B evidence). Ember free window
  expiry (~2026-12-15) must not break the cast — another reason not to pin.

## 9. Non-goals

- No relaxation of CRAP < 10, mutation, frozen acceptance, or author ≠
  reviewer without Phase 5 green A/B + successor ADR (ADR 0005).
- No CI-with-deploy, no monorepo migration (ADR 0004), no editing
  `DONT-MODIFY-desafio-agentic-payments-x402.md`.
- No new roles beyond the six-pack + principal in v1; the cast is amended
  only by ADR, not by adding a prompt file ad hoc.

## References

- ADR 0005 (locked directives), Plan 11 §6 matrix / §8 A/B / §10.4 routing,
  Plan 12 phases 1–5, `docs/references/uncle-bob-ai-agent-directives.md`,
  `docs/uncle-bob-adopted-directives.md`, ADR 0004 (monorepo contracts),
  Kilo docs: custom agents/subagents, commands, permissions, Agent Manager.
- SwarmForge verbatim prompts to pull (§2.1): `github.com/unclebob/swarm-forge`
  six-pack branch (`swarmforge/roles/*.prompt`, six-pack `README.md`) and
  main-branch `swarmforge/constitution/articles/engineering.prompt`.
