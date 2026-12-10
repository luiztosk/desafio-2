# Kilo subagent permission behavior — live probe findings (2026-12-10)

Reusable findings from probing why `gauntlet_coder` subagent sessions had no
`write`/`edit`/`bash` tools despite permission frontmatter allowing restricted
trees. This resolves the cause recorded as blocked/escalated in
`docs/plans/16-phase4-1-pilot-slice.md` §9. Method: throwaway probe agents in
`.kilo/agent/probe_*.md` plus the `waffles_write_wizard` reference (scalar
`allow`, committed `f1ec348`). Each spawn was instructed to write one absolute
path; every result was verified on disk (subagent claim + file read/glob), and
probe `.txt` artifacts were removed after each round.

## Confirmed findings

1. **Registration snapshot at config reload.** Agent types and their permission
   config are captured when the Kilo config is (re)loaded.
   - A new agent file created mid-session is invisible to the task tool:
     `Unknown agent type: probe_map_ask is not a valid agent type`.
   - Edits to an already-registered agent are ignored by later spawns in the
     same session. Discriminator: `probe_map_allow.md` rewritten on disk to
     scalar `write: deny`, yet a fresh spawn still wrote successfully
     (`tests/probe_r.txt`). One earlier "variant D" test was void for this
     reason — it ran the previous snapshot, not the edited file.
   - Operating rule: **announce every `.kilo/agent/` edit before making it,
     the human reloads the config manually, then probe.** Never edit agent
     files and probe in the same breath.

2. **The catch-all action controls tool exposure.** Which tool *definitions* a
   subagent session receives is decided by the permission entry's catch-all,
   before any per-path rule can apply:
   - Scalar `write: allow` (waffles) → write tool present and working.
   - Pattern map with `"*": allow` or `"*": ask` catch-all (probes A, B, E, F)
     → write tool present and working.
   - Pattern map with `"*": deny` catch-all — the current
     `gauntlet_coder`/`gauntlet_cleaner`/`gauntlet_hardender` shape → `write`,
     `edit`, and `bash` were **absent entirely** from the coder session (only
     `read`/`glob`/`grep`/`webfetch` + orchestration tools enumerated), across
     Plan 16 probes 1–3 and this session. Path-specific allows in the same map
     were irrelevant: there was no tool to call.

3. **Per-path pattern denies are NOT enforced on subagent `write` calls.**
   Every tested shape wrote into `features/**` despite an explicit deny:
   relative-pattern deny-first (B), relative deny + `ask` catch-all (A),
   `"**/features/**": deny` last (E), `"**/features/**": deny` first (F).
   Rule order (first- vs last-match) and relative vs `**` pattern form made no
   difference. This falsifies the first-match assumption for subagent writes
   recorded in `docs/plans/15-role-protocol.md`.
   Caveats: the `write` tool only; probe prompts used absolute paths; `edit`
   tool behavior and relative-path invocations were not tested.

4. **`ask` catch-all inside a task subagent did not block.** Probe A writes
   (allowed and denied paths) succeeded with no observed approval prompt —
   `ask` appears auto-resolved in the subagent context. Single-context
   observation; treat cautiously.

5. **`external_directory: deny` in `kilo.json` blocks out-of-workspace writes**
   for subagents (waffles probe to `/tmp/kilo/…` failed with that rule);
   workspace-local writes are unaffected.

## Probe matrix

| Agent (shape) | `tests/**` write | `features/**` write |
|---|---|---|
| `waffles_write_wizard` — scalar `allow` | OK (root/workspace paths) | not tested (no scoping entries) |
| A `probe_map_ask` — relative deny, `ask` catch-all | OK | **OK (deny unenforced)** |
| B `probe_map_allow` — relative deny-first, `allow` catch-all | OK | **OK (deny unenforced)** |
| E `probe_e_lastdeny` — allow first, `**/features/**` deny last | OK | **OK (deny unenforced)** |
| F `probe_f_firstdeny` — `**/features/**` deny first, allow last | OK | **OK (deny unenforced)** |
| `gauntlet_coder` — map ending `"*": deny` | no write tool in session | no write tool in session |

## Implications for the gauntlet cast

- `gauntlet_coder`, `gauntlet_cleaner`, and `gauntlet_hardender` share the
  deny-catch-all map shape → expect the same missing-tool failure in all three.
- Changing the catch-all to `allow` would expose the tools (probes B/E/F), but
  the `features/**`, `docs/**`, `infra/**` denies would remain unenforced on
  subagent writes. Mechanical path scoping via permission maps is therefore
  **unavailable for subagents** in every shape tested here.
- Options are a human decision, not yet implemented or endorsed:
  (a) allow catch-all + prompt-level scoping only (loses the mechanical
  enforcement ADR 0005 wants);
  (b) run the coder as a distinct interactive `mode: all` session
  (Plan 16 alternative; primary-session permission semantics untested);
  (c) harness fix upstream.
- `docs/plans/13-gauntlet-kilo-agents.md` and `docs/plans/15-role-protocol.md`
  permission assumptions need revisiting against findings 2–3.

## Reuse checklist for future permission probes

1. Announce every `.kilo/agent/` edit first; human reloads config manually;
   only then spawn probes.
2. Change one variable at a time (catch-all action, pattern form, rule order).
3. Verify artifacts on disk — a subagent's self-report is not evidence.
4. Remove probe `.txt` files from `features/` immediately (frozen dir).
5. Retire probe agents once findings are adopted (deletion is also an agent
   edit: announce + reload).

## Update 2026-12-10 — fix applied and verified post-reload

Human chose option (a): allow catch-all. Every `"*": deny` catch-all in the
gauntlet cast was changed to `"*": allow` — `gauntlet_coder`,
`gauntlet_cleaner`, `gauntlet_hardender` (write/edit/bash, 3 each),
`gauntlet_qa` and `gauntlet_architect` (bash only; scalar `edit: deny`
untouched), `gauntlet_specifier` (edit/bash). Probe agents were deleted in
the same pass. Post-reload verification (all six spawned as subagents):

- coder/cleaner/hardender/specifier: write, edit, bash all present; bash
  executes (`git status` output returned). Coder additionally wrote
  `tests/**` successfully (verified on disk, then removed). Its
  `pytest --version` returned `pytest: command not found` — the bash tool
  works; the pytest binary is not on PATH in this environment (gates invoke
  tools via the pinned `scripts/gates/*` / uv path per Plan 12).
- qa/architect: write/edit absent by design (scalar `edit: deny`), bash
  present and working — read-only posture preserved.

Accepted residual risk: per-path denies (`features/**` etc.) remain
unenforced on subagent writes (finding 3), and judging-command bash denies
(e.g. coder `*mutmut*`) are likewise unverified for subagent bash. Role
separation is therefore prompt-level plus downstream gate ownership, not
mechanical. The `mode: all` alternative (option b) remains untested.
