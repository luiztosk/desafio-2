# 15 — Gauntlet role protocol (Plan 12 Phase 3)

> The 1-page operating procedure for the Kilo cast defined in
> `docs/plans/13-gauntlet-kilo-agents.md` §1–§5 and landed in `.kilo/agent/*`,
> `.kilo/command/*`, and root `kilo.json` (Plan 12 Phase 3, 2026-12-10).
> Authority: ADR 0005 (locked directives) over SwarmForge defaults wherever
> they conflict. Role prompts were adapted from the verbatim SwarmForge
> six-pack sources (`github.com/unclebob/swarm-forge`, six-pack branch +
> `main` engineering constitution), fetched to scratch for comparison and
> **not vendored** into this repo.

## Sequence

```
human ──approve──► specifier ──freeze──► coder ──► cleaner ──► architect ──► hardender ──► qa ──► human sign-off
                      ▲                      │           │            │             │           │
                      └────── loop-back (max 2 per cause → human) ───┴─────────────┴───────────┘
```

The `gauntlet_main` principal (default agent, `kilo.json`) owns sequencing, loop
counting, handoffs, and escalation. Workers are task subagents in one
checkout in a clean context per invocation (decision D1: subagents v1;
Agent Manager worktrees per role remain a deferred experiment). Author ≠
reviewer holds even when one model fills every role: the session differs,
and downstream reviewers receive diff + raw `/gates` output + frozen
acceptance ids only — never a coder summary (`/review-clean`).

## Roles and exclusive checks

| Role | Mode / steps | Owns exclusively | Edits |
|---|---|---|---|
| `gauntlet_main` | primary / 120 | sequencing, loops, handoffs, `/gates` evidence | `docs/plans/**` (handoff notes) |
| `gauntlet_specifier` | all / 15 | working specs; proposed Gherkin deltas for human freeze | `docs/plans/**`; `features/**` = ask (human gate) |
| `gauntlet_coder` | subagent / 25 | implementation + focused unit tests (TDD) | `apps/**`, `packages/**`, `benchmarks/**`, `tests/**` |
| `gauntlet_cleaner` | subagent / 15 | duplication, dead code, CRAP/size cleanup (behavior-preserving) | coder tree |
| `gauntlet_architect` | subagent / 10 | dependency direction (ADR 0004), forbidden imports, cycles | none — report only |
| `gauntlet_hardender` | subagent / 60 | mutation hardening: kill survivors via tests | `tests/**`, `features/**/*.py` bindings |
| `gauntlet_qa` | subagent / 15 | independent frozen-acceptance verdict (ACC-001…066) | none — read-only |

Deviation from plan 13 §2's may-edit column, recorded: the coder table omits
`tests/**`, but the cast allows it because plan 13 assigns the coder focused
unit tests; frozen `features/**` stay denied to every worker regardless.
Agent ids carry the `gauntlet_` prefix (files `.kilo/agent/gauntlet_*.md`)
for picker visibility; the sequence diagram above uses bare role names.

The coder-cannot-self-certify rule was originally stated as mechanized;
live probes falsified that for subagents (2026-12-10, probes 1–8 +
post-reload verification — `docs/references/kilo-subagent-permissions.md`,
Plan 16 §9 resolution): the permission catch-all controls tool exposure
(`"*": deny` removes write/edit/bash from subagent sessions entirely;
`allow`/`ask` exposes them), and per-path denies were **not enforced** on
subagent writes in any tested shape. Worker tables therefore end in
`"*": allow`, and role separation rests on clean-context author≠reviewer
invocations, exclusive downstream gate ownership (cleaner: CRAP/duplication;
architect: dependencies; hardender: mutation; qa: frozen acceptance), and
reviewers receiving diff + raw gate output + frozen ids only — permission
tables are prompt-level scoping for subagents, guardrails for interactive
sessions. The specifier's only `ask` is the human freeze gate on
`features/**`. Only the interactive principal keeps an `ask` fallback
(edit and bash), narrowed by explicit denies ahead of it: the challenge
file, `kilo.json`, `.kilo/**`, `AGENTS.md`, judging binaries, per-gate
scripts, and shell chaining (`;`, `&&`, `|`) so the aggregate gate cannot
smuggle a second command. Global defaults in `kilo.json`:
`default_agent: gauntlet_main`, `share: manual`, `bash: ask`, `edit "*": ask`,
`external_directory: deny`.

## Locked overrides of SwarmForge defaults

| SwarmForge default | Here (ADR 0005 / Plan 12) |
|---|---|
| CRAP ≤ 10, single-dispatch exception | CRAP **< 10**, strict; escalate, never weaken |
| Install latest tools at startup | Pinned Phase 1 toolset only (`scripts/gates/*`); no proxies, no upgrades without a new pin |
| APS `gherkin-parser` pipeline, `gherkin-mutator` | Frozen suite via `pytest-bdd` bindings (Phase 4.1); no Gherkin mutation in v1 |
| `ready_for_next.sh` / `swarm_handoff.sh` / agent commits | Kilo task subagents; handoff = template text; **no commits without explicit human request** |
| QA fixes bugs; architect reorganizes code | QA and architect are report-only; fixes loop back to the coder |

## Budgets, loops, escalation

- Step caps: cast table above (`steps` frontmatter). Slices are sized to the
  model's effective context (plan 11 / ADR 0005 item 6).
- Loop-back: a failing gate or QA bounce returns to the owning role. The
  principal counts loops **per cause**; at 2 for the same cause, work stops,
  the handoff (below) is written, and the cause escalates to the human.
  Thresholds are never renegotiated inside a loop.
- Model routing stays unpinned (D5: inherit session model) until the Phase 5
  local A/B; expiry of the Ember free window must not break the cast.
  Post-window tiers per ADR 0005 item 7: Nemotron 3.5 Super VL principal,
  Qwen3.6-35B-A3B local backup, plan 11 §10.4 paid tier (DeepSeek V4.1
  Flash-1017 → GLM-5.3-Flash → Haiku 5.5 high → MiniMax M3.1 Flash) only
  under gates + frozen acceptance.

## Handoff template (every role boundary; collected by the principal)

```
goal: <sliced task id>        acceptance: <frozen feature ids>
diff: <stat + paths>          gates: <raw /gates output or artifact path>
loops: <n>/<cause>            pending: <text>
risks: <text>
```

`/handoff` emits this template; `/gates` runs the pinned aggregate and
returns verbatim output (exit ≠ 0 = loop back); `/review-clean` (`gauntlet_qa`,
subtask) renders the PASS/BOUNCE verdict from diff + gate output + frozen
ids only. There is deliberately no `/commit` or `/deploy` command.

## Phase 3 exit evidence — done vs pending human confirmation

Done (2026-12-10): loader validation on write; `scripts/smoke-cast.py`
passes (re-run green after the option-(a) reconciliation below) — config
shape vs plan 13 §2/§4, permission simulation against the on-disk tables,
clean-review structure, and no source drift at Phase 3 close. A clean-context
review of the Phase 3 diff returned PASS with loop-1 fixes applied.

Live §7.1–§7.3 semantics were executed as probes 1–8 plus post-reload
verification (Plan 16 §9; `docs/references/kilo-subagent-permissions.md`),
superseding the earlier pending items: §7.1 spawnability verified (all six
worker roles spawned post-reload; qa/architect read-only posture intact);
§7.2 resolved for exposure (allow catch-all) but **not** for mechanical
path/command denial — accepted residual risk, human decision option (a);
§7.3's planted-bad-diff bounce is exercised by the Plan 16 pilot QA step.
Loader validation proves parse, not denial; the smoke script simulates
assumed glob semantics and records the tables' shape for subagents
(prompt-level scoping). Phase 3 artifacts are complete; the phase exit is
recorded at human sign-off of the pilot.
