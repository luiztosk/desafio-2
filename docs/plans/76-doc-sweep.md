# 76 — Scheduled doc sweep: README + linked docs (broken refs, stale content)

> Scheduled 2026-12-14 by human directive. **Trigger (both required):**
> (1) dev queue drained — P1.5 React 19, shadcn P2, S5b emitter merged
> (S5c frontend only if it lands before delivery), and (2) before the
> presentation delivery freeze (`presentation/`). Owner: coordinator
> spawns a docs slice at trigger time; this file is the frozen brief.
> Status: SCHEDULED — do not run early.

## Scope

- `README.md` (repo root) — every link/reference it carries.
- Every doc linked from there: `docs/README.md` map and all targets
  (plans, ADRs, references), plus `AGENTS.md` cross-refs and
  `presentation/README.md` links (presentation is in the delivery
  path, so its refs are in scope here).
- Out of scope: `DONT-MODIFY-desafio-agentic-payments-x402.md`
  (verbatim, never edited — link *to* it may be checked, content not).

## Checks (acceptance)

1. **Broken refs:** scripted extraction of every relative link/path
   mention in scope; each target must exist on disk at the cited
   path (file renames must have updated every reference — AGENTS.md
   language rule). Anchors checked where the link carries one.
2. **Stale content:** every factual claim re-verified against the
   tree at sweep time — counts (ACC ids, test definitions, BDD-bound
   per `presentation/gauntlet.md` recount methods), endpoints/URLs,
   stack shapes (Lambda variant live; SellerApiStack/CloudFront
   SCP-blocked), workflow existence (`.github/workflows/ci.yml`
   Lint/Test/Build since PR #66), PR-number references, status
   columns in `docs/README.md` (register 73/74/75/76 rows if still
   missing). Numbers are recounted, never copied forward.
3. **Language rule:** internal docs English (AGENTS.md); exceptions
   (user-facing pt-BR strings, mandated x402 paths, proper nouns)
   left verbatim.
4. **Presentation coupling:** if the sweep changes any path cited by
   `presentation/slides/index.html`, `script.md`, or `gauntlet.md`,
   re-screenshot the affected slides per `presentation/AGENT.md`
   before the delivery freeze.

## Method / delivery

- Docs-only slice; scripted link check output kept verbatim in the
  PR body (gate-shaped evidence, not a summary).
- Independent QA (fresh context): re-run the link script + spot
  recounts; author ≠ reviewer.
- `./scripts/gates/check.sh` exit 0 (docs-only diff; hygiene first).
- Commit/push/PR on the slice branch; coordinator merges (tag
  before merge per standing rule). No deploy (docs only), except
  presentation screenshots if check 4 fires.
- Sweep report appended as §Outcome in this file: broken refs found
  (file:line → fix), stale claims corrected (old → new + evidence),
  recount table.

## Explicit non-goals

- No rewriting history in old plans (append corrections, don't
  silently edit landed outcome records).
- No scope creep into code, features, or `presentation/` content
  beyond ref fixes + required re-screenshots.

## §Outcome (executed 2026-12-14, branch `docs/doc-sweep`, base `9cb501c`)

Human override: the scheduled trigger above was waived for this run
("RUN NOW"); the dangling Plan 73 pause note and this plan were landed
in the same PR (Plan 73 verbatim, this file with this §Outcome).
Scope executed exactly as briefed: README.md, docs/README.md,
presentation/README.md (refs only), this file, Plan 73 verbatim.
No code, features, or presentation slide/script content changed.

### Check 1 — broken refs

Throwaway Python link checker (scratch, not committed) extracted
relative markdown links `[]()` and backticked repo-path mentions from
README.md, docs/README.md, AGENTS.md, presentation/README.md, resolved
each against the worktree, and slug-checked `#anchors` against target
headings. The first naive run reported 53 hits; all but one were false
positives of the heuristic (bare filenames in the docs/README tables
resolve under their implied `docs/plans/` / `docs/references/` dirs;
`.md`/`.feature` extension-only tokens; the `slice/<topic>`
placeholder; gitignored build/runtime paths `apps/web/dist` and
`.kilo/agent-manager.json`; the dotted identifier `agent.state`).
After those documented classifications, exactly one genuine broken
ref remained:

| file:line (pre-fix) | Ref | Fix |
|---|---|---|
| `README.md:299` | `docs/plans/06-economic-viability.md` (file never created) | Pointed to the landed cost report `docs/plans/53-unit-economics.md`; noted Plan 06 was never created. Evidence: `ls docs/plans/06-economic-viability.md` → No such file; Plan 53 carries monthly-volume cost/break-even tables. |

The docs/README Plan 06 row stays as an intentional register entry
(Status: Missing) — it is a status record, not a link. All markdown
links and anchors in scope resolved (0 misses). Final checker output
(verbatim, post-fix):

```text
CHECKED 128 refs in README.md, docs/README.md, AGENTS.md, presentation/README.md (root <worktree>)
SKIP-EXTONLY README.md:25 `.feature`
SKIP-IGNORED README.md:63 `apps/web/dist` (gitignored build/runtime path)
SKIP-EXTONLY README.md:85 `.env`
INTENTIONAL-MISSING docs/README.md:18 `06-economic-viability.md` (Status: Missing register row)
SKIP-EXTONLY AGENTS.md:7 `.md`
SKIP-EXTONLY AGENTS.md:71 `.md`
SKIP-PLACEHOLDER AGENTS.md:83 `slice/<topic>`
SKIP-IGNORED AGENTS.md:94 `.kilo/agent-manager.json` (gitignored build/runtime path)
HITS 0
```

### Check 2 — stale content

Recounts (methods per `presentation/gauntlet.md` §Recounts), all
matching the gauntlet record — no change needed there:

| Recount | Method | Result |
|---|---|---|
| Distinct ACC ids | `grep -rhoE "ACC-[0-9]{3}" features/*.feature \| sort -u \| wc -l` | **85** (ACC-001…066 + ACC-072…090) |
| Scenario lines | `grep -c Scenario features/*.feature` (7,4,7,10,13,19,6,7,8,4) | **85** |
| BDD-bound | AST count of `BOUND_ACC_TAGS` in `features/conftest.py` | **65** bound; 20 unbound (ACC-015, 017, 018, 025, 028, 046, 048–052, 063, 064, 072…078) |
| `def test_` definitions | `grep -rn "def test_" --include="*.py" apps packages tests benchmarks features \| wc -l` | **1831** (apps 628, packages 180, tests 958, benchmarks 65, features 0) |

`presentation/gauntlet.md` facts re-verified unchanged: 7
`.kilo/agent/gauntlet_*.md` files; `kilo.json` default agent
`gauntlet_main`; gates aggregate `test lint complexity deps
duplication mutation`; `.github/workflows/ci.yml` exists with Lint /
Test / Build web jobs (mutation local-only by design header).

Stale claims corrected (old → new + evidence):

| Location | Old | New | Evidence |
|---|---|---|---|
| README web row | "`apps/web/dist` on S3 + CloudFront" | S3 REST live; CloudFront `WebStack` SCP-blocked here | Plans 52/66; `infra/src/stacks/web.ts` (CloudFront) vs live S3 REST URL `curl -I` → 200 text/html |
| README buyer smoke comment | "production ALB health-check probe" | "method not allowed (POST /chat only)" | Deployed buyer is Lambda + HTTP API (`infra/src/stacks/buyer-lambda.ts`), no ALB |
| README web build comment | "(deployed via WebStack)" | "(live publish: manual S3 bucket, Plan 66)" | Plan 66 §1 (manual public S3 bucket over REST endpoint) |
| README deploy intro | "GitHub Actions may run lint/test/build/cdk synth"; "an actual deploy was not executed" | CI = Lint/Test/Build web only (no cdk synth/deploy; mutation local-only); live shape = Lambda+HTTP API + S3, Fargate/ALB + CloudFront stacks in repo for unrestricted accounts, SCP-blocked here | `.github/workflows/ci.yml` (3 jobs, header excludes mutation/complexity/duplication); Plans 52/65/66/73 deployed inventory |
| README economic viability | pending Plan 06 file | Plan 53 cost report (see Check 1) | Plan 06 absent; Plan 53 landed |
| docs/README rows 12–14 | Plan 12 "phases 1–3 landed" only; Plan 13 "Planning"; Plan 14 "66 scenarios" only | Appended: phase-4 slices via plans 16–41; Plan 13 Implemented (7 gauntlet files); Plan 14 later extended to 85 tagged / 85 scenarios | Table rows below; `.kilo/agent/` listing; recount above |
| docs/README table | rows for 73/74/75/76 missing | Rows registered | Plan files on disk |
| presentation/README honesty | "Login/Cognito UI in progress, not shipped (Plan 55)" | Implemented in tree + published on S3 web (Plan 73); deck Q&A framing still lags — flagged, deck content out of sweep scope | `apps/web/src/components/AuthScreen.tsx` + `lib/auth.ts`; Plan 73 web line |

Endpoint URLs cited in scope: external docs (uv, poc-x402, x402
quickstarts) all `curl -I` → 200; live S3 web URL → 200. No
amazonaws/API endpoint is cited in the in-scope files; no
credentialed calls were made.

Residual — resolved by coordinator loop-back (1 cause, same branch,
second commit): the 30 missing register rows for plans 42–72
(except 65, already present; two distinct Plan 66 files each rowed)
were added to `docs/README.md` §2 in numeric order, Content derived
from each plan file and Status from landed reality (merged PRs /
research-complete records in the files themselves). Link checker
re-run after the addition: `CHECKED 158 refs … HITS 0` (128 → 158 =
+30 rows). Final completeness statement: all 75 files in
`docs/plans/` have a §2 register row (plus the intentional Plan 06
`Missing` row, whose file does not exist), in non-decreasing numeric
order. Landed plan bodies were not rewritten (append-only rule kept).

### Check 3 — language

Spot-check: no Portuguese internal prose in README.md,
docs/README.md, AGENTS.md. pt-BR in `presentation/` slides/script and
mandated strings (x402 routes, catalog/coupon display data) left
verbatim per AGENTS.md exceptions.

### Check 4 — presentation coupling

Did not fire. No path cited by `presentation/slides/index.html`,
`script.md`, or `gauntlet.md` changed (grep evidence: no slide/script
reference to the Plan 06 path, `apps/web/dist`, or `WebStack`; the
single Python excerpt header is unchanged). No re-screenshots taken
or needed; deck framing lag on login is recorded above for the
coordinator.

### Files touched

README.md, docs/README.md, presentation/README.md,
docs/plans/76-doc-sweep.md (this §Outcome),
docs/plans/73-pause-state-2026-12-14.md (verbatim landing).
