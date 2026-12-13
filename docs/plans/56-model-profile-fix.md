# 56 — Model profile fix (slice/model-profile-fix)

> **Status: DRAFT working spec** (specifier-owned; coder implements, never
> edits this file). Coordinator-approved under deploy authorization;
> scope-locked. This fixes the live 500 in §1 — no deploy from this
> session. **No Gherkin delta:** `features/**` (frozen ACC-001…066) are
> untouched; the acceptance here is the coordinator's live authenticated
> `/chat` retest post-redeploy, with unit/jest/gates below as supplements
> (ADR 0005 item 3 — model-written tests are never the sole acceptance).
> Renumbered 53 → 56 by the principal (`53-unit-economics.md` already
> exists; the specifier's brief mandated 53 — corrected here).

## 1. Goal / live failure

Authenticated `POST /chat` on the deployed buyer Lambda returns 500:
Bedrock `ConverseStream` `ValidationException` — *"Invocation of model ID
`anthropic.claude-haiku-4-5-20251001-v1:0` with on-demand throughput
isn't supported. Retry your request with the ID or ARN of an inference
profile that contains this model."* In `us-east-1` this model must be
invoked via the cross-region inference profile
`us.anthropic.claude-haiku-4-5-20251001-v1:0`. IAM passed after PR #57
(the error changed `AccessDenied` → `Validation`), proving the
foundation-model grant works for that resource form. Same model,
profile-prefixed ID only.

## 2. Decision — IAM resources: KEEP BOTH (exact)

The `bedrock:InvokeModelWithResponseStream` statement on the
buyer-payment role (`infra/src/stacks/kms.ts`) carries **exactly two**
resources:

1. the existing foundation-model ARN
   `arn:<partition>:bedrock:<region>::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
   (`formatArn` resource `foundation-model`, empty account segment) —
   **retained**;
2. the new inference-profile ARN
   `arn:<partition>:bedrock:<region>:aws:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0`
   (`formatArn` resource `inference-profile`, account literally `aws`).

**One-line justification:** CRIS invocation may also evaluate the
underlying foundation-model ARN (and the live error shift proves IAM
already passes for that form), so keeping both exact ARNs avoids a
second live `AccessDenied` loop for no measurable least-privilege gain.
No wildcards either way. Profile-only was rejected on that evidence.

## 3. Acceptance (binary-checkable)

Old ID := `anthropic.claude-haiku-4-5-20251001-v1:0`
New ID := `us.anthropic.claude-haiku-4-5-20251001-v1:0`

**A1 — model ID, every code/config occurrence (exactly these files):**

- `apps/buyer-api/src/buyer_api/agent.py`: `model: str = "<New ID>"`
  present exactly once; `"<Old ID>"` as the default gone.
- `.env.example`: line `STRANDS_MODEL=<New ID>` present exactly once;
  zero hits for `^STRANDS_MODEL=anthropic\.` (config hygiene — no code
  reads `STRANDS_MODEL` today, grep-verified over `apps/`; runtime truth
  is the `build_agent` default).
- `tests/test_buyer_hardening.py` (`test_build_agent_wiring_via_fake_agent`):
  assertion reads `== "<New ID>"` exactly once; zero `== "anthropic\.`.
- `benchmarks/run.py`: **untouched** (`git diff` empty for the file);
  verified it calls `build_agent(ledger=…, profile=…, paid_tools=…)`
  with no `model=` argument (`run.py:131`), so it inherits the new
  default — no edit needed or allowed.
- Bare-old-ID sweep, zero hits outside `docs/plans/` **except** the one
  retained foundation-model `resourceName` in `kms.ts` required by §2
  (principal amendment, 2026-12-13: the quoted literal
  `'anthropic.claude-haiku-4-5-20251001-v1:0'` necessarily matches the
  bare pattern; that single line is the §2 keep-both decision, not a
  leftover default/config/test occurrence):

  ```bash
  grep -rnE '(^|[^A-Za-z0-9_./-])anthropic\.claude-haiku-4-5-20251001-v1:0' \
    apps benchmarks tests infra/src infra/test .env.example
  # must print nothing (the class excludes "us." prefixes and
  # "foundation-model/" fragments, by construction)
  ```

- Positive sweep: `grep -rnF '<New ID>' apps benchmarks tests infra/src
  infra/test .env.example` hits only the A1 files above plus the
  `kms.ts` inference-profile `resourceName` and its jest pin.

**A2 — IAM (`infra/src/stacks/kms.ts` + `infra/test/lambda-stacks.test.ts`):**

- Exactly one bedrock-carrying statement; `Action` deep-equal
  `['bedrock:InvokeModelWithResponseStream']` (alone).
- `Resource` array length **exactly 2**, containing respectively the
  substrings `::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
  (empty account segment retained) and
  `:aws:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0`
  (literal `aws` account segment, partition/region pseudo-parameter refs
  via `formatArn` — no region/partition literals).
- The `kms.ts` comment claiming "foundation-model ARN suffices — no
  inference-profile ARN needed" is rewritten in the same change;
  `grep -n 'no inference-profile' infra/src/stacks/kms.ts` returns zero.
- Still forbidden (jest assertions retained/extended): no `*` in the
  bedrock resource JSON; whole-template absence of `bedrock:*` and of
  `"bedrock:InvokeModel"` (closing quote — the non-streaming action).
  The test is `node --test` (package.json `test`: `tsc && node --test`),
  not jest — assertions style unchanged.
- Coverage unchanged: grant stays on `buyerPaymentRole` in `KmsStack`,
  so both Fargate task role and Lambda execution role (same role object)
  are covered. No second statement, no stack move.

**A3 — gates (sequence matters, Plan 52 §3):**

```bash
npm test --prefix infra            # exit 0; fail 0 (pass == tests)
python -m pytest tests/test_buyer_hardening.py::test_build_agent_wiring_via_fake_agent -q   # exit 0
rm -rf infra/node_modules infra/dist infra/cdk.out infra/cdk.out-lambda \
       apps/web/node_modules apps/web/dist infra/package-lock.json
./scripts/gates/check.sh           # exit 0, after the rm above
```

Generated-tree hygiene (Plan 52 §3): any `apps/web/dist` placeholder the
infra synth needed is gone before the gates; final
`git status --porcelain` lists **only** the six intended paths
(`docs/plans/56-model-profile-fix.md` + the five A1/A2 files) — zero
`cdk.out*`/`dist`/`node_modules` entries, physical or tracked.

**A4 — PR body note (principal owns the PR; line pinned verbatim):**

> Plan 51 caveat: whether the regional premium (+10%, Plan 51 §2.3)
> applies to CRIS (`us.`) profile pricing is unverified — estimate
> unchanged, reconcile against the first invoice.

One line, no re-derivation in this slice.

**A5 — untouched invariants:** `git diff --name-only` has no
`features/**`, no `docs/plans/**` other than this new file (historical
old-ID mentions in Plans 51/52 stay verbatim), no `benchmarks/**`, no
secrets, no region literal (`us-east-1` appears nowhere new). No AWS
calls, no deploy, no commit/push/merge from coder or specifier.

## 4. Out of scope

Frozen `features/**` and any new ACC id; historical `docs/plans`
mentions; model/version change beyond the `us.` profile prefix;
explicit `BedrockModel` construction, temperature/cache/retry changes;
`bedrock:InvokeModel` (non-streaming) or any wildcard grant; cost
re-derivation (Plan 51 line in A4 only); renumbering the `53-` collision;
deploy/redeploy (coordinator-owned post-merge, `KmsStack` on top, no
destroy).

## 5. Residual risks

- **CRIS destination-region evaluation:** if live retest still returns
  `AccessDenied` (e.g. on a foundation-model ARN in a destination
  region), that is loop-back cause #1 with live evidence — escalate;
  do not broaden to wildcards in-loop.
- **Strands string resolution:** `Agent(model="<New ID>")` passing the
  profile ID verbatim is assumed from Plan 51 §1.3; only the
  coordinator's live retest proves it end-to-end (gates here are offline).
- **`STRANDS_MODEL` dead config:** no runtime reader exists; if a future
  wiring reads it, A1's `.env.example` pin already carries the new ID.

## 6. Handoff

```
goal: slice/model-profile-fix — live /chat 500 ValidationException → us. CRIS profile ID + IAM profile ARN
acceptance: A1–A5 above (no frozen-feature delta; live /chat retest is the human acceptance)
diff: <stat + paths; expected 6 files per A3>
gates: <verbatim npm test / pytest -k / check.sh output, exit codes>
loops: 0/specifier
pending: coder implements A1–A3; principal cuts PR with A4 line; coordinator merges + redeploys KmsStack, then live /chat retest
risks: §5 (destination-region IAM evidence; Strands verbatim resolution unproven until live)
```
