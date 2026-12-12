# 44 — Secret-scan pre-push hook (gitleaks)

> **Status: FROZEN 2026-12-12 — SS-001…011 frozen by gauntlet_main under the human's 2026-12-12
> "go ahead" authorization for this slice (coordinator brief; delivery is PR-only, human merges).**
> Slice `slice/secret-scan-hook`, human-authorized 2026-12-12 (Plan 43 cheap package). Authority: ADR 0005 (pinned gates, frozen acceptance, author ≠ reviewer),
> Plan 15 (handoff), Plan 19 §1 (local hook until the repo goes public, expected week of 2026-12-15), Plan 41 §1
> (gate baseline). No `features/**` delta: ACC-001…066 untouched; SS ids are this slice's acceptance, frozen
> when the human approves this plan.

## 1. Goal and non-goals

**Goal:** extend `.githooks/pre-push` with a [gitleaks](https://github.com/gitleaks/gitleaks) scan of the pushed
range, so a secret-shaped string cannot be pushed from a correctly installed clone. The direct-push-to-`main`
guard keeps byte-identical behavior; a missing binary blocks the push (fail-closed, §3.2). **Non-goals:**
server-side GitHub push protection/rulesets (public flip, Plan 19 §1); CI scanning; history rewrite (none
needed, §2); vendoring the binary; a pre-commit hook; `.gitignore` changes; gitleaks upgrades; any Python change.

## 2. Pinned tool and full-history adjudication (principal, 2026-12-12)

Tool: gitleaks **8.30.1**, release tarball (linux x64), sha256
`551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` (principal-verified). The binary sits in
untracked `scratch-tools/` staging and is **never vendored/committed**; install puts it on `PATH` (§3.3).
Audit already run: `gitleaks git --log-opts="--all" --redact=100` → exit 1, **3 findings, all adjudicated false
positives** — rule `curl-auth-header`, `docs/plans/36-local-stack.md:361,369,374`, the documented dummy
`Authorization: Bearer local-token` (Plan 36 D8 steps 6–7; same dummy in the README local-stack section).
Redacted metadata only is recorded here; no secret value exists. No real secret in history — corroborating
Plan 43's path-level finding that `.env` was never committed. Hence the hook scans **pushed ranges only** (§5);
full-history rescans would merely re-report these three.

## 3. Decisions

### 3.1 Suppression: `.gitleaks.toml` additive allowlist, anchored-literal scoped (amended — loop 1)

**Amendment 2026-12-12 (principal adjudication, loop 1 — specifier §3.1 conjunction falsified by coder's
empirical matrix):** in gitleaks 8.30.1, conditions within one `[[allowlists]]` entry are **OR-ed**, not
AND-ed (regex-match/path-nomatch and regex-nomatch/path-match both suppress). A strict path-and-regex
conjunction is therefore inexpressible in one additive entry; two entries only union further. The entry is
narrowed to the axis that matters: `regexes` = anchored `^local-token$` (the `curl-auth-header` rule
captures the bare token as its Secret — coder-verified; a longer token containing it does not match),
**no `paths` field**. Effect: the exact public dummy is suppressed anywhere (harmless — the string is a
documented non-secret; no real token equals it), while any real secret in `docs/plans/36-local-stack.md`
or elsewhere still flags. One committed `.gitleaks.toml` (repo root) with a **single additive allowlist
entry**; config extends/retains the default rule set (`[extend] useDefault = true`; coder-confirmed keys
against 8.30.1 — §6's sentinel probe is the binding proof defaults survive). Rejected: **`.gitleaksignore`
fingerprints** — narrowest per finding but bound to commit SHA + line; a benign Plan 36 edit or history
rewrite silently invalidates them and blocks unrelated pushes, pressuring `--no-verify`. Rejected:
**rule-scoped allowlist** — it means redefining the `curl-auth-header` rule in a custom config, risking a
narrowed rule regex (weakened detection); the additive allowlist leaves every default rule untouched at
equal practical narrowness. Nothing is lost: `local-token` is a public documented dummy, and SS-003/SS-006
prove a different-literal token still blocks. If 8.30.1 cannot express extend-defaults + this allowlist,
the coder **stops and loops back** — never a broader regex or a disabled rule.

### 3.2 Missing binary: fail-closed (adopted; principal recommendation accepted)

If `gitleaks` is absent from `PATH` and ≥1 ref needs scanning, block (exit 1) printing `gitleaks not found`,
the pinned `8.30.1`, and the `.githooks/README.md` install pointer. Rationale: until the public flip this hook
is the only enforcement layer and the window is days; fail-open makes an uninstalled clone silently
unprotected, indistinguishable from a clean scan. Install is a one-liner (§3.3); `--no-verify` remains the one
visible deliberate escape (accepted residual, Plan 19 §1); ADR 0005 gates fail closed. Rejected warn-and-allow
(silent gap) and env-opt-in (per-machine fragmentation, invisible bypass beside `--no-verify`). **No env
override in the hook.** The pin binds install/evidence; the hook does not parse versions — upgrades are a
separate slice re-running §6. Hard invariant either way: with the binary present, any non-zero gitleaks exit
**must** block; output is always `--redact=100`; the hook uses no network.

### 3.3 Config loading and install

The hook reads the committed config **explicitly**: `-c "$(git rev-parse --show-toplevel)/.gitleaks.toml"`
(absolute toplevel path; flag order per 8.30.1 `--help`). Explicit beats default lookup: hook cwd/discovery is
no contract across worktrees or subdir invocations, and a stray local config must never replace committed
policy. Missing/unreadable config blocks (pre-check, then gitleaks non-zero) — never default-config fallback.
Install (in `.githooks/README.md`, pointed to by §3.2's message): fetch the pinned tarball, verify the §2
sha256, install onto `PATH` (e.g. `~/.local/bin`), set `git config core.hooksPath .githooks`. The hook itself
never downloads or checks for updates.

## 4. Scope allowlist (exact — anything else bounces)

`.githooks/pre-push` (modified) · `.gitleaks.toml` (new, §3.1) · `.githooks/README.md` (new: both guards,
§3.3 install, §3.2 behavior, `--no-verify` residual; root `README.md` deliberately untouched — grader-facing,
tooling docs live with the hook) · this plan (coder does not edit). Default **no `scripts/` helper**: §6 probes
are manual evidence, not committed code. Forbidden: `features/**`, `apps/**`, `packages/**`, `tests/**`,
`.gitignore`, Plan 36's dummy lines (allowlist handles them), any binary/tarball.

## 5. Hook behavior spec

**Capture-once:** pre-push stdin (`local_ref local_sha remote_ref remote_sha` per ref) is consumed once, so the
hook captures all lines first, then serves both guards from the capture. Empty stdin → exit 0 (as today).
**Main guard first, byte-stable:** any `remote_ref` = `refs/heads/main` → print exactly today's two stderr lines
(`pre-push: direct push to main is blocked (PR-only workflow, Plan 19).` / `pre-push: push your branch and open
a PR against main instead.`) and exit 1 — before any binary check or scan; text, stream, exit unchanged.

**Scan ranges** (per captured ref, stdin order; first failure blocks; all-zero SHA = all-`0` string):

| Case | Condition | Action |
|---|---|---|
| Deletion | `local_sha` all-zero | Skip — nothing added |
| Up-to-date | `local_sha` = `remote_sha` | Skip |
| Update | `remote_sha` non-zero | Scan `remote_sha..local_sha` |
| New branch/tag | `remote_sha` all-zero | Scan full ancestry of `local_sha` (`--log-opts="<local_sha>"`) |

New-branch full ancestry is deliberate: no remote base exists to diff, it is remote-independent (scratch
remotes have no `main` ref), and at ~60 commits the cost is trivial — §6.1 doubles as the §3.1 proof. Tags
follow the same rows; duplicate scans across refs are harmless. **Invariants:** `gitleaks git` against the
toplevel with `-c` (§3.3), `--redact=100` on **every** invocation, `--log-opts` = exactly the table's range.
Any non-zero exit (findings *or* tool/config error) blocks with exit 1 after printing `pre-push: gitleaks found
a secret or failed to scan — push blocked (Plan 44).` plus gitleaks' redacted output. All clean → exit 0.
§3.2 applies only when ≥1 ref needs scanning (deletion-only/up-to-date pushes pass without the binary).

## 6. Verification protocol (scratch remote only, never origin)

Prereqs recorded: `gitleaks version` = 8.30.1, `core.hooksPath` = `.githooks`, `bash -n .githooks/pre-push`
exit 0. Bare repo as remote `scratch-probe` — in this environment `/tmp` is denied to agent shells, so the
bare repo lives in an untracked in-worktree dir (`scratch-probe.git/`) and is deleted in §6.6.
Branch `probe/secret-scan` from the slice tip — running in this linked worktree itself proves toplevel
resolution (SS-008). Evidence = transcript (exits + redacted metadata) in PR/handoff; no evidence files
committed. No real secret material anywhere.

1. **New branch clean:** one clean commit → scratch push exit 0 (full ancestry incl. the 3 dummies ⇒ §3.1 proof).
2. **Update clean:** second clean commit → exit 0. **Up-to-date:** repeat push → exit 0.
3. **Sentinel blocked:** commit `probe-sentinel.txt` (commented "obviously-fake sentinels, never real
   credentials") with a same-rule different literal (`-H 'Authorization: Bearer
   sentinel-fake-token-hook-test-0000'`), a longer-token line (`Bearer local-token2`, proves the anchored
   regex), and a different-rule fake GitHub-PAT-shaped literal (`ghp_` + 36 fake chars; coder verifies it
   flags under default config). *(Amended 2026-12-12 loop 1: `AKIAIOSFODNN7EXAMPLE` is allowlisted by
   upstream defaults — coder-verified identical with/without `-c` — so it cannot serve as the
   different-rule proof.)* Push → exit 1, scratch sha unchanged, recorded output contains no sentinel
   literal (`--redact=100`).
4. **Main-guard regression:** refspec `HEAD:refs/heads/main` to scratch → exit 1, exact §5 stderr lines.
5. **Missing binary:** clean commit with `PATH` lacking gitleaks → exit 1 (§3.2 message); restore `PATH` → same
   push exit 0. Deletion-only push without the binary → exit 0.
6. **Cleanup:** delete probe branch (local + scratch), remove `scratch-probe` remote and the in-worktree bare verify
   `git status --porcelain` = §4 paths only, sentinel commit reachable from no branch, never pushed to origin.

## 7. Gate disposition

Hook/config/docs sit outside every `./scripts/gates/check.sh` scope (repo-wide Python scopes), so this slice
cannot move a Python gate and must not touch Python. Still run full gates at exit, raw output recorded.
**Exit criterion: summary unchanged vs `main` baseline** (Plan 41 §1): PASS test (1622 passed, 13 skipped),
PASS deps, PASS duplication, PASS mutation (survived=0 unchecked=0), FAIL lint 7 errors, FAIL complexity
3 rows, aggregate exit 1 (both FAILs pre-existing, out of scope). Any delta loops back; if `main` advanced,
coordinator re-baselines (Plan 19 §4).

## 8. Acceptance criteria (QA verdicts from diff + gates + evidence only)

- **SS-001** Main guard byte-stable: §6.4 exits 1, stderr exactly §5's two lines, nothing blocks before it.
- **SS-002** Capture-once: SS-001 + SS-003 (§6.3) both fire; diff shows one capture feeding both guards.
- **SS-003** Findings block: §6.3 exits 1, scratch sha unchanged, redacted rule/file metadata present
  (two rules: same-rule literals + different-rule fake), no sentinel literal in output.
- **SS-004** Missing binary fail-closed: §6.5 exits 1; stderr contains `gitleaks not found`, `8.30.1`,
  `.githooks/README.md`; diff has no env override.
- **SS-005** Clean paths pass: §6.1, §6.2, up-to-date and deletion pushes exit 0.
- **SS-006** Suppression narrow: `.gitleaks.toml` = one allowlist entry, anchored `^local-token$` only,
  no paths/other entries/globs (amended §3.1); defaults retained (SS-003).
- **SS-007** Redaction/no-network: `--redact=100` on every invocation; no download/update/network command.
- **SS-008** Explicit config: `-c` absolute toplevel `.gitleaks.toml` in diff; worktree probes pass.
- **SS-009** Scope: paths ⊆ §4; no binary/tarball tracked; `scratch-tools/` untracked; §6.6 cleanup evidenced.
- **SS-010** Install docs: `.githooks/README.md` has §2 sha256, 8.30.1-to-`PATH` steps, hooksPath wiring,
  §3.2 behavior, `--no-verify` residual.
- **SS-011** Gates unchanged: raw `check.sh` summary equals §7 baseline.

## 9. Risks

Allowlist too broad or config silently dropping defaults would neuter the scan — §3.1 stop condition + SS-003's
two-rule sentinel are the net. Full-ancestry new-branch scans grow with history (~60 commits: trivial now);
shallow clones may error→block (fail-closed; `--no-verify` escape) — revisit at larger scale. Clones without
`core.hooksPath` run no hook at all; with it but no binary, pushes block until install — server-side push
protection after the public flip (Plan 19 §1) remains the durable layer, out of scope here. `--no-verify`
residual: local hooks stop accidents/agent error, not intent (same as the main guard). `scratch-tools/` is
not gitignored and `.gitignore` is out of scope — SS-009's diff check guards accidental binary commits.
Stdin capture quoting bugs can mangle ref lines — SS-001/002/005 probes are the net; keep control flow
explicit (no blind `set -e` swallowing gitleaks output). Duplicate multi-ref/tag scans cost time, not safety.

## Handoff (specifier → gauntlet_main)

```
goal: slice/secret-scan-hook — gitleaks 8.30.1 pre-push scan (Plan 44)
acceptance: SS-001…011 (draft, pending human freeze); ACC-001…066 untouched
diff: docs/plans/44-secret-scan-hook.md only (this plan)
gates: not run by specifier — coder/QA steps (§7 baseline vs Plan 41 §1)
loops: 0/specifier
pending: human freezes §8; then coder implements §4 scope, runs §6 probes + full gates
risks: §9 (config semantics, ancestry cost, --no-verify residual, scratch-tools untracked)
```

## 10. Follow-up amendment 2026-12-12 — sentinel allowlist (SA-001…006)

> **Status: FROZEN 2026-12-12 by gauntlet_main (specifier-lite inline, per coordinator brief
> proportionality) under the human's 2026-12-12 authorization (coordinator brief: commit + push +
> PR authorized for this slice; never `main`, never merge). Author ≠ reviewer is preserved by the
> clean-context QA verdict on diff + raw evidence (SA-006 protocol below). This is a Plan 44
> follow-up amendment — no new plan number, no renumbering. ACC-001…066 and SS-001…011 untouched.**

**Root cause.** §5 scans a new branch's full ancestry. After PR #34 merged commit `2975040`
(Plan 42 CDP facilitator), history contains two documented never-real-key test sentinels that the
`generic-api-key` rule flags: `apps/seller-api/tests/test_facilitator_adapter.py:240` and
`tests/test_seller_hardening.py:1821` (principal-verified 2026-12-12: full-history scan exit 1,
exactly 2 `generic-api-key` findings at those lines; captured Secrets are the full quoted values,
e.g. the `sentinel-…-secret-…` shape — fake fixtures, comments in both files say so explicitly).
Every new-branch push therefore blocks, and sibling slices already needed disclosed `--no-verify`
pushes. The fixtures are correct tests; the allowlist must learn their exact shape (§3.1's dummy
handling was written before Plan 42 existed).

**Decision.** Add **one** `[[allowlists]]` entry to `.gitleaks.toml` with **one** regex and **no
`paths` field** (§3.1: conditions are OR-ed in 8.30.1, so a path+regex conjunction is
inexpressible; a paths field would only widen suppression):

```toml
[[allowlists]]
description = "Documented never-real-key test sentinel secrets (Plan 42 seller fixtures)"
regexes = ['''^sentinel-(cdp|hardening)-secret-[0-9a-f]+$''']
```

Anchored both ends: leading/trailing extra characters, a different context word
(`sentinel-other-secret-…`), an uppercase or non-hex suffix, and any non-`sentinel-` literal all
still flag. The context alternation `(cdp|hardening)` enumerates only the two merged fixture
contexts; the `[0-9a-f]+` suffix admits same-shape fixture variants in those contexts without
admitting a real credential format (no real CDP secret has this English `sentinel-…-secret-…`
shape). Rejected: exact-two-literals (brittle — the next same-shape fixture would re-block every
push and recreate this root cause); broad `^sentinel-.*$` (would suppress the
`sentinel-value-never-printed-…` class and any future `sentinel-` literal, wider than the two
flagged shapes); `paths` entries (OR-ed, widening only); editing the fixtures (out of scope —
another slice owns seller tests, and weakening test sentinels to dodge the scanner inverts §3's
evidence order); `.gitleaksignore` fingerprints (rejected in §3.1 for the same SHA/line
brittleness). `[extend] useDefault = true` and the `^local-token$` entry stay byte-unchanged; no
rule is redefined or disabled.

**Acceptance (QA verdicts from diff + raw evidence only).**

- **SA-001** Full-history clean: `gitleaks git -c .gitleaks.toml --redact=100 --log-opts="--all" .`
  exits 0 with no leaks found (baseline at freeze: exit 1, 2 findings, §10 root cause).
- **SA-002** Narrow suppression: diff adds exactly the §10 entry above — one entry, one regex,
  no `paths`/`commits`/`tags`/stop-words, defaults retained; nothing else in `.gitleaks.toml`
  changes.
- **SA-003** Different literals still flag under the committed config (direct scan, each variant
  verified to flag at baseline): `sentinel-other-secret-9f27d1 assigned to a secret-named var`,
  `sentinel-cdp-secret-9f27d1x` (trailing non-hex), `xsentinel-cdp-secret-9f27d1` (leading char),
  and a non-sentinel generic-api-key literal (proves defaults survived).
- **SA-004** Hook blocks synthetic: Plan 44 §6-pattern probe — scratch bare remote in an untracked
  in-worktree dir, probe branch from the slice tip, commit with a different-literal
  secret-shaped string → push exits 1 with the Plan 44 block message, scratch ref unchanged,
  output redacted (no literal in transcript); probe branch/remote deleted after, probe commit
  reachable from no branch, never pushed to origin.
- **SA-005** Own push unaided: the delivery push of this slice's branch to origin succeeds
  **without** `--no-verify` (exit 0) — the full-ancestry new-branch scan passes the hook itself.
  Verified by the principal at delivery and reported in the PR; a block loops back (max 2).
- **SA-006** Scope + QA independence: diff ⊆ {`.gitleaks.toml`, this plan}; fixtures,
  `apps/**`, `benchmarks/**`, `infra/**`, `features/**`, `pyproject.toml`/`uv.lock` untouched;
  full `./scripts/gates/check.sh` raw output recorded in the handoff/PR (config/docs sit outside
  every Python gate scope per §7, so the summary must not move vs the §7 baseline posture); QA
  renders PASS/BOUNCE from diff + SA-001…004 evidence + gates output only, never a coder summary.

**Outcome (principal-verified 2026-12-12, pre-commit probes).** Binary `/usr/bin/gitleaks`, rpm
`gitleaks-8.30.1-1.5.x86_64` (`gitleaks version` prints a packaging placeholder; the package
identity is the pin evidence and the behavior proofs below are binding). **SA-001:** full-history
scan exit 0 — `65 commits scanned … no leaks found` (baseline at freeze: exit 1, 2 findings).
**SA-003:** both exact fixtures exit 0; the four different-literal variants (other-context,
trailing-nonhex, leading-char, non-sentinel generic-api-key) each exit 1, with the literal absent
from `--redact=100` output — the hardender-equivalent discriminators for this config-only slice
(each variant verified flagging at baseline; cleaner pass was comment-only, architect surface is
empty: no import/dependency file touched, diff = `.gitleaks.toml` + this plan). **SA-004:**
scratch-remote push of the synthetic different-literal commit exits 1 (`leaks found: 1` + Plan 44
block message), `git ls-remote scratch-probe` empty; probe branch, remote, and bare dir deleted
afterwards, probe commit reachable from no branch, `git status --porcelain` = §10 scope only.
**SA-005:** delivery push evidence in the PR (see handoff). **SA-006:** QA verdict + raw
`check.sh` summary recorded in the PR/handoff.
