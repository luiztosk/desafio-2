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

The `gauntlet_gauntlet` principal (default agent, `kilo.json`) owns sequencing, loop
counting, handoffs, and escalation. Workers are task subagents in one
checkout in a clean context per invocation (decision D1: subagents v1;
Agent Manager worktrees per role remain a deferred experiment). Author ≠
reviewer holds even when one model fills every role: the session differs,
and downstream reviewers receive diff + raw `/gates` output + frozen
acceptance ids only — never a coder summary (`/review-clean`).

## Roles and exclusive checks

| Role | Mode / steps | Owns exclusively | Edits |
|---|---|---|---|
| `gauntlet_gauntlet` | primary / 40 | sequencing, loops, handoffs, `/gates` evidence | `docs/plans/**` (handoff notes) |
| `gauntlet_specifier` | all / 15 | working specs; proposed Gherkin deltas for human freeze | `docs/plans/**`; `features/**` = ask (human gate) |
| `gauntlet_coder` | subagent / 25 | implementation + focused unit tests (TDD) | `apps/**`, `packages/**`, `benchmarks/**`, `tests/**` |
| `gauntlet_cleaner` | subagent / 15 | duplication, dead code, CRAP/size cleanup (behavior-preserving) | coder tree |
| `gauntlet_architect` | subagent / 10 | dependency direction (ADR 0004), forbidden imports, cycles | none — report only |
| `gauntlet_hardender` | subagent / 20 | mutation hardening: kill survivors via tests | `tests/**`, `features/**/*.py` bindings |
| `gauntlet_qa` | subagent / 15 | independent frozen-acceptance verdict (ACC-001…066) | none — read-only |

Deviation from plan 13 §2's may-edit column, recorded: the coder table omits
`tests/**`, but the cast allows it because plan 13 assigns the coder focused
unit tests; frozen `features/**` stay denied to every worker regardless.
Agent ids carry the `gauntlet_` prefix (files `.kilo/agent/gauntlet_*.md`)
for picker visibility; the sequence diagram above uses bare role names.

The coder-cannot-self-certify rule is mechanized, not prose: permission
tables deny the coder mutation/CRAP/duplication/dependency commands
(including the aggregate `scripts/gates/check.sh`), deny every worker
`features/**/*.feature`, and deny `gauntlet_qa`/`gauntlet_architect` all edits. Kilo evaluates
built-in tool permissions top-to-bottom, **first match wins** — every table
therefore lists specific deny/allow patterns before the `"*"` fallback.
Subagents and the specifier fall back to `deny` (unattended runs must not
stall on `ask`; the specifier's only `ask` is the human freeze gate on
`features/**`). Only the interactive principal keeps an `ask` fallback
(edit and bash), narrowed by explicit denies ahead of it: the challenge
file, `kilo.json`, `.kilo/**`, `AGENTS.md`, judging binaries, per-gate
scripts, and shell chaining (`;`, `&&`, `|`) so the aggregate gate cannot
smuggle a second command. Global defaults in `kilo.json`:
`default_agent: gauntlet_gauntlet`, `share: manual`, `bash: ask`, `edit "*": ask`,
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

Done (2026-12-10): the live Kilo loader validated every cast/command file
and `kilo.json` on write; `scripts/smoke-cast.py` (stdlib-only, 82 checks)
passes — config shape vs plan 13 §2/§4, first-match permission simulation
(coder→judging checks denied, qa/specifier→code edit denied, aggregate
gate denied to all workers, principal allowlist narrowed as above),
clean-review structure, and no source drift. A clean-context review of
this diff (reviewer received diff + gate output only) returned PASS with
findings; loop 1 fixes are applied above.

Pending human confirmation at sign-off, **before** the Phase 4 pilot relies
on the denials (plan 13 §7.1–§7.3 live semantics, not simulable here):
fresh-session `/agents` listing with `gauntlet_gauntlet` as default, live denial
prompts firing as `gauntlet_coder`/`gauntlet_qa`/`gauntlet_specifier`, and a planted-bad-diff
`/review-clean` bounce. Loader validation proves parse, not denial; the
smoke script simulates assumed glob semantics. Phase 3 artifacts are
complete; the phase exit is recorded at human sign-off.
