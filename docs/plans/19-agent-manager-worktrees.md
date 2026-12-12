# 19 — Agent Manager worktrees: parallel-principal operating rules

> **Status: active guidance (2026-12-11).** How the coordinator session
> spawns per-slice principal sessions in isolated worktrees, which tasks
> are appropriate to parallelize, and how results integrate. Authority:
> ADR 0005 (author ≠ reviewer, pinned gates, no commit/merge without
> explicit human request), Plan 12 (foundation order), Plan 15 (gauntlet
> protocol, 2-loop escalation). Session/branch ids below are a snapshot;
>   `agent_manager list` is always the source of truth.

## 1. Model

- **Coordinator session** — the long-lived `gauntlet_main` in the main
  checkout. Owns sequencing across slices, the human gates, PR review,
  merge order, and post-merge gate runs on `main`.
- **Slice sessions** — one Agent Manager worktree session per slice, each
  running the full gauntlet (specifier → human gate → coder → cleaner →
  architect → hardender → QA) as its own `gauntlet_main` on its own
  branch (`slice/<topic>`). A slice session never touches the main
  checkout and never pushes `main`.
- **Integration is PR-only.** A slice session may commit/push its branch
  and open a PR **only when the human explicitly authorizes that slice's
  delivery** (ADR 0005 default: no commit). It never merges. The human
  or coordinator reviews diff + raw `/gates` output (author ≠ reviewer,
  clean context) and merges; the coordinator then re-runs
  `./scripts/gates/check.sh` on `main` and records the result.
- **Push-to-main guard (2026-12-11):** GitHub branch
  protection/rulesets return 403 on this private repo (free plan —
  "Upgrade to GitHub Pro or make this repository public"), so
  enforcement is a versioned local hook instead:
  `.githooks/pre-push` rejects any push whose remote ref is
  `refs/heads/main`, wired by `git config core.hooksPath .githooks`
  (repo-shared config, so all worktrees of this clone inherit it).
  Verified by probe: empty commit push to `main` rejected, branch
  dry-run push allowed. Limits: per-clone and bypassable via
  `--no-verify` — defense in depth for agents, not a server guarantee.
  **Deferred (human decision 2026-12-11):** the repo goes public the week
  of 2026-12-15, when rulesets become free and enforced. At that point
  the coordinator must apply server-side protection and re-verify a
  direct push fails server-side (the hook then becomes redundant
  defense-in-depth): `gh api -X POST repos/luiztosk/desafio-2/rulesets`
  with `{"name":"protect-main","target":"branch","enforcement":"active","conditions":{"ref_name":{"include":["refs/heads/main"],"exclude":[]}},"rules":[{"type":"pull_request","parameters":{"required_approving_review_count":0}},{"type":"non_fast_forward"}]}`
  (0 approvals keeps solo/agent-authored PRs mergeable by the human;
  change only by explicit human decision). Until the repo is public,
  the GitHub UI may allow creating rulesets here but warns they are
  **not enforced** — a created ruleset on this private repo protects
  nothing (both ruleset endpoints and classic branch protection 403,
  verified 2026-12-11).

## 2. Which tasks are appropriate to spawn in parallel

All of these must hold; if any fails, run the slice sequentially in the
coordinator session instead:

1. **Path-disjoint** from every in-flight slice: zero overlapping files.
   The usual collision points are `packages/shared-python/**` literal
   copies, `packages/sim-data/**`, root `pyproject.toml`/`uv.lock`,
   `features/**`, and `scripts/gates/**`. Root-config (S0) changes are
   landed by the coordinator on `main` first; branches start after.
2. **Spec settled**: acceptance already frozen/human-approved, or a
   tests-only debt slice with no behavior or spec decision. A slice
   session that needs a human approval gate is fine — but the
   coordinator marshals **one human gate at a time** across sessions
   (the human answers gates in the session that asks).
3. **No dependency on in-flight output**: no API shape, data value, or
   file produced by another running slice is consumed.
4. **Binary, gate-verifiable exit** sized to one gauntlet slice (a gate
   number moves, an ACC set goes green — not "make progress on X").

Recorded candidate queue (2026-12-11):

| Task | Why it qualifies | Notes |
|---|---|---|
| `in_memory_ledger` mutation hardening | Tests-only; the 110 unchecked mutants are the mutation gate's only blocker | Running as `slice/ledger-hardening`; merge first (touches only `tests/`) |
| Catalog scale-up (10s coupons, 100s products) | Data-only growth on an approved pattern (Plans 17/4.2b) | Touches oracle literal copies — spawn only when no buyer/oracle slice is in flight, or merge it before dependent slices |
| Infra seeding slice (scoped) | `infra/**` disjoint; consumes landed sim-data | Scope to DynamoDB seeding + `cdk synth` gate; deployment wiring still waits for 4.4/4.5 shapes |
| Benchmarks evaluator tests (ACC-048…051) | `benchmarks/**` unit tests, no runner changes | Runner/end-to-end legs wait for the buyer loop (4.7) |

Not appropriate to parallelize: the next sequential foundation slice
when it shares files with an in-flight one (e.g. oracle edits while a
data slice runs); `apps/web` before the buyer API shape is frozen by
4.4; anything needing concurrent root `pyproject.toml`/`uv.lock` edits;
open-ended investigations longer than one slice.

## 3. Spawning procedure (coordinator)

> **Proven path (empirical, 2026-12-11 — recorded in `.kilo/AGENTS.md`
> §5.4.2, incl. failure-mode table F1–F6 and the spawn evidence
> snapshot).** After ~10 coordinator spawns the sequence that worked
> 8/8 was: `list` → start with a **single-field branch-only task**
> `[{"branchName": "slice/<topic>"}]` (all other top-level fields
> `null`) → `list` again for the new session id → `action: "prompt"`
> with the full self-contained brief → `list` again and confirm
> `activity: "busy"` before reporting success. Steps 1–5 below remain
> the binding rules; this note aligns their mechanics with what
> actually survived this environment.

1. `agent_manager` with `action: "list"` first — read section/worktree/
   session ids from the result; never invent ids, never edit
   `.kilo/agent-manager.json` by hand.
2. Start one worktree session per slice: mode `worktree`,
   `versions: false`, `branchName` = `slice/<topic>` (or
   `docs/<topic>` for docs-only slices), `baseBranch` = `main` (or the
   explicit base). **Required intent: `agent: gauntlet_main` set
   explicitly in the task** — never rely on the workspace default
   happening to be the principal (human instruction 2026-12-11;
   `.kilo/AGENTS.md` §5.3/§5.4.1 has the exact `agent_manager{}` shapes,
   §5.4.2 the empirical record). **Known quirk (2026-12-11):**
   multi-field task objects had their nested keys corrupted
   (`prompt` → `prompt_uint`, and `name`/`branchName` likewise;
   `{prompt, name, branchName, baseBranch}`, `{prompt, name}`, and
   `{agent, branchName}` were all rejected with "Each task must include
   prompt, name, or branchName"). Do not retry multi-field blindly:
   the proven workaround is the single-field branch-only prepared
   session above, followed immediately by a `prompt` action with the
   full brief. **Caveat, stated honestly:** with a branch-only start
   the session inherits the workspace `default_agent` (`gauntlet_main`
   in this repo's `kilo.json`) rather than an explicit `agent` field —
   try carrying `agent` with `branchName` first, and verify the card /
   early behavior shows `gauntlet_main` before trusting the session;
   a wrong-agent session is stopped and re-spawned, never briefed.
3. The prompt must be self-contained: role (`gauntlet_main`), docs to
   read, expected base commit, scope guards (forbidden paths, the other
   in-flight branches to avoid), gauntlet sequence and human-gate rule,
   hard constraints, exit criteria, and the delivery authorization
   scope for that slice (commit branch + push branch + open PR; never
   `main`; never merge — or explicitly no PR if not authorized).
4. Verify with `list` that `activity` turns `busy` before reporting
   success. `idle` with zero additions shortly after an accepted prompt
   means the turn never started — suspect model/default settings on
   that session (check the card); fix the settings and recreate the
   session rather than re-prompting (observed on the first 4.4
   session; §5.4.2 F2).
5. Model selection: omit `model`/`provider`/`variant` so the session
   inherits the current turn's configuration (every successful
   2026-12-11 spawn did this). Specify a model only on explicit human
   request, chosen via `agent_manager_models` search — never guessed,
   never changed just because work is fanned out; note a picked
   model/variant needs an initial prompt in the start call to persist,
   which the branch-only start does not carry (§5.4.2).

## 4. While sessions run (coordinator)

- Track state via `list` (idle/busy/waiting); prompts to busy sessions
  queue behind active work — no need to wait for idle.
- A session blocked on a question reports `attention: ["question"]` and
  refuses prompts; answer it with the exact option labels from the
  pending-question error (`action: "answer"`, one label array per
  question). Answering an approval question starts that slice's coding —
  treat it as the human gate, not a formality. Permission blockers
  (`attention: ["permission"]`) are resolved in the Agent Manager UI,
  not via prompt/answer.
- `move`/`stop` use ids from the latest `list` only; moving a session
  moves its whole worktree. Local (non-worktree) sessions cannot be
  assigned to sections.
- Long-running sessions can go stale against `main`: the coordinator
  prompts a rebase onto current `main` (+ gate re-run) before PR review
  when `main` advanced during the slice.

## 5. Current parallel map (snapshot 2026-12-11, coordinator maintains)

> **Superseded 2026-12-12:** all slices through PR #30 merged, no session
> running at wrap-up. Current state, next steps and caveats live in
> `docs/plans/41-wrap-up-status.md`; the table below is historical.

Refreshed 2026-12-11 against `main` @ `802049f` (PRs #1–#16 all merged
2026-12-11, verified via `git log` merge commits and `gh pr list --state
all`) and an `agent_manager list` observation at refresh time. Live state
changes continuously — `agent_manager list` remains the source of truth
(see the disclaimer below the table).

### Merged (PRs #1–#16, all 2026-12-11)

| PR | Branch | Slice |
|---|---|---|
| #1 | `slice/ledger-hardening` | `in_memory_ledger` mutation hardening (Plan 20); mutation gate PASS 0/0 on main |
| #2 | `docs/prepush-main-guard` | Pre-push main guard hook (`.githooks/pre-push`) |
| #3 | `slice/evaluator-tests` | Evaluator acceptance tests ACC-048…051 legs (Plan 22) |
| #4 | `slice/catalog-scaleup` | Catalog scale-up 32→104 products, 4→10 coupons (Plan 21) |
| #5 | `docs/gauntlet-main-steps-120` | `gauntlet_main` step cap 40→120 |
| #6 | `slice/4-4-buyer-api` | Phase 4.4 buyer-api 4.4a+4.4b (Plan 23) |
| #7 | `copy-gauntlet-agent-manager-docs` | Portable gauntlet + Agent Manager docs in `.kilo/` |
| #8 | `docs/agent-manager-call-format` | `agent_manager{}` call format + pitfalls (§5.4.1) |
| #9 | `slice/infra-seeding` | Phase 4.6-seeding-scoped: DynamoDB tables + sim-data seeding (Plan 25) |
| #10 | `docs/agent-manager-gauntlet-main-agent` | Require `agent: gauntlet_main` explicitly on spawn (§5.3/§5.4.1) |
| #11 | `docs/agent-manager-proven-path` | Empirical proven spawning path (§5.4.2) |
| #12 | `s0/dynamo-ledger-boto3` | S0: `boto3` declaration for shared-python (Plan 27 gate Q2) |
| #13 | `slice/4-7-benchmarks-wiring` | Phase 4.7 benchmarks wiring: `PROFILES` names + ledger spend (Plan 26) |
| #14 | `slice/dynamo-ledger` | `DynamoLedger` adapter with offline tests (Plan 27) |
| #15 | `slice/4-4c-chat` | Phase 4.4c buyer chat front door (Plan 24) |
| #16 | `slice/buyer-profile-resolution` | `build_agent` profile-name resolution (Plan 28) |

### Running at refresh time (observed via `agent_manager list`, 2026-12-11)

| Session | Branch | Task | State |
|---|---|---|---|
| Coordinator (main checkout) | `main` | Sequencing, gates, PR review/merge | — |
| `ses_d98dd94afffel4qQuTIhqJIcX3` | `slice/4-5-web` | Phase 4.5 `apps/web` | busy |
| `ses_d98dd8af5ffeS7PokUL1vFIy8Q` | `slice/infra-app-stacks` | Phase 4.6 app stacks | busy |
| `ses_d98d8e173ffefqyvy1k7mpMmIv` | `slice/benchmarks-live-injection` | Benchmarks live injection | busy |
| `ses_d98d8d864ffeRoB81QkgkesX14` | `slice/dynamo-consumption` | DynamoDB consumption wiring | busy (no `attention` flag in the refresh snapshot) |
| `ses_d98d4343effeClA7c9gLagsUb2` | `slice/lint-shared-burndown` | Shared-package lint burndown | busy |
| `ses_d98d428d0ffeTigVjd83IqlzIH` | `docs/refresh-2026-12-11` | This docs-refresh slice | busy |

**Held:** none at refresh time.

Update this table when a slice merges or a new one spawns; prefer
`agent_manager list` over this snapshot for live state — session ids,
`activity`, and `attention` flags above are a 2026-12-11 observation,
not a live query.
