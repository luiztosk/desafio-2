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

## 7. Follow-up (frozen): account-scoped profile ARN replaces `:aws:` form

**Evidence / authorization.** Post-PR #58 deploy (2026-12-13): authenticated
`/chat` still `AccessDeniedException`, now on
`arn:aws:bedrock:us-east-1:826373215570:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0`
— CRIS evaluates the **account-scoped** inference-profile ARN (account =
caller account), not the `:aws:` system-profile ARN granted in PR #58.
Model ID `us.anthropic…` is correct (Validation gone; IAM is sole blocker).
Coordinator discretion under deploy authorization (Plan 56 §5 loop cause #1;
never-wildcard-in-loop satisfied by the exact ARN named in the live error).
No Gherkin delta (`features/**` frozen, untouched); acceptance = B1–B5 below
plus the coordinator's live `/chat` retest post-redeploy (human acceptance).
No deploy in this slice. This § supersedes §2 item 2 / the A2 profile
assertion only; everything else stands.

**Decision — replace, do not keep all three.** The
`bedrock:InvokeModelWithResponseStream` statement keeps that action ONLY, on
**exactly 2** resources:

1. existing foundation-model ARN (`formatArn`, resource `foundation-model`,
   `resourceName 'anthropic.claude-haiku-4-5-20251001-v1:0'`, `account ''`)
   — **retained**;
2. inference-profile ARN with `account = Stack.of(this).account`
   (`Ref AWS::AccountId` via `formatArn`; resource `inference-profile`,
   `resourceName 'us.anthropic.claude-haiku-4-5-20251001-v1:0'`) — **new,
   replacing** the `:aws:` literal-account ARN.

The `:aws:` profile ARN is **removed**. Comment above the statement rewritten
accordingly (the old "both exact ARNs granted incl. `:aws:` form" comment must
not survive describing `:aws:` as granted). One-comment justification, frozen
verbatim-in-substance: live PR #58 evidence proves CRIS evaluates the
account-scoped profile ARN for this invocation (the denial named it despite
the `:aws:` grant), so the system-form ARN is a proven-dead grant for this
path and is removed; the foundation-model ARN is retained because the PR #57
error shift proved IAM passes for that form and CRIS routing may evaluate the
underlying model — both exact ARNs only, no wildcards.

**Acceptance (binary-checkable):**

- **B1 — code (`infra/src/stacks/kms.ts`).** Exactly one bedrock statement;
  `Action` deep-equal `['bedrock:InvokeModelWithResponseStream']`;
  `Resource` length exactly 2: `[0]` foundation-model exact with empty account
  segment; `[1]` inference-profile with account-`Ref` (`Stack.of(this).account`,
  no literal account). Literal `:aws:inference-profile/` absent from `kms.ts`
  (incl. comments; `account: 'aws'` gone); no `'*'` resource in the bedrock
  statement. Grep-zero on the `:aws:` literal is required, not advised.
- **B2 — test (`infra/test/lambda-stacks.test.ts`, `node --test`, existing
  style).** Bedrock statement `Resource` length exactly 2; foundation
  assertions retained; profile assertion rewritten: profile JSON contains
  `:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0` **and**
  `AWS::AccountId` `Ref` present in the profile ARN join; asserts
  `:aws:inference-profile/` absent from the bedrock resource JSON; no-`*`
  assertion retained; whole-template absence of `bedrock:*` and
  `"bedrock:InvokeModel"` retained.
- **B3 — untouched.** `git diff --name-only` lists only
  `infra/src/stacks/kms.ts`, `infra/test/lambda-stacks.test.ts`,
  `docs/plans/56-model-profile-fix.md` (§7 + later outcome). No `features/**`;
  no model-ID/apps/tests/benchmarks changes; no region/partition literals
  added (pseudo-parameter `Ref`s only); no commit/push/deploy by coder.
- **B4 — gates (Plan 52 §3 hygiene).** `npm test --prefix infra` exit 0;
  hygiene `rm` (`infra/node_modules infra/dist infra/cdk.out
  infra/cdk.out-lambda apps/web/node_modules apps/web/dist
  infra/package-lock.json` if present); `./scripts/gates/check.sh` exit 0;
  final `git status --porcelain` lists only the 3 intended paths.
- **B5 — synth evidence (QA verdict input).** `cdk synth` of `KmsStack` (or
  the test's Template JSON) shows bedrock `Resource[1]` as `Fn::Join`
  containing `Ref AWS::AccountId` + `:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0`,
  no `'*'`.

**Delivery.** Commit+push+PR on `slice/cris-iam-resource` under slice
authorization; never `main`, never merge; **no deploy** — coordinator
redeploys `KmsStack` on top (no destroy), then live `/chat` retest is the
human acceptance. **Residual risk:** destination-region (routed)
foundation-model evaluation remains loop cause #1 with live evidence if it
occurs — do not broaden in-loop. **Outcome:** appended post-QA by the
principal.

**Outcome (2026-12-13, post-QA).** B1–B2 implemented on
`slice/cris-iam-resource`: `kms.ts` profile resource now
`account: Stack.of(this).account` (foundation-model retained, exactly 2
resources, streaming action only, comment rewritten per the frozen
justification); `lambda-stacks.test.ts` profile assertions rewritten
(account-`Ref` presence incl. hardender's `"Ref":"AWS::AccountId"` anchor
and end-anchored `v1:0"` substrings, `:aws:`-form absence, no-`*` /
`bedrock:*` / non-streaming absences retained). Diff: exactly the 3
intended paths. Gates (verbatim exits): `npm test --prefix infra` exit 0
(74/74 pass, fail 0; empty `apps/web/dist` synth placeholder removed
after); Plan 52 hygiene `rm`; `./scripts/gates/check.sh` exit 0 (PASS
test/lint/complexity/deps/duplication/mutation); post-gates porcelain =
only the 3 paths. Roles: cleaner PASS-clean (no edits), architect PASS
(4 deps contracts kept), hardender mutants M1–M7 killed (identical-
duplicate statement is a CDK-coalesced equivalent mutant), QA PASS
B1–B5, loops 0. Synth (`KmsStack`, `allowLambdaSign: true`):
`Resource[1]` is an `Fn::Join` carrying `{"Ref":"AWS::AccountId"}` +
`:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0`, no
`'*'` (full policy JSON in the PR body). Delivery: commit+push+PR on
`slice/cris-iam-resource` under slice authorization; never `main`, never
merge; **no deploy** — coordinator redeploys `KmsStack` on top (no
destroy), then live `/chat` retest is the human acceptance. Loop cause #1
(destination-region evaluation) unchanged if live evidence shows it.

## 8. Follow-up (frozen): CRIS destination-region foundation-model ARNs

**Evidence / authorization.** Post-PR59 deploy (2026-12-13): authenticated
`/chat` still `AccessDeniedException`, now on
`arn:aws:bedrock:us-east-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
— CRIS evaluates **destination-region** foundation-model ARNs. Coordinator
evidence: `bedrock get-inference-profile
us.anthropic.claude-haiku-4-5-20251001-v1:0` (ACTIVE) models are
`[us-east-1, us-east-2, us-west-2]::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`;
a single-region profile `us-east-1.anthropic…` does NOT exist
(`ResourceNotFound` probed). Coordinator discretion under deploy
authorization (loop cause #1; never-wildcard-in-loop satisfied by the exact
destination ARNs named by the live profile API + denial). No Gherkin delta
(`features/**` frozen, untouched); acceptance = C1–C5 below plus the
coordinator's live `/chat` retest post-redeploy (human acceptance). No
deploy in this slice. This § supersedes only the region-literal point of
§2/A2/B3 (see C3); everything else stands.

**Loop ledger.** Cause #1 = CRIS IAM resource evaluation form;
iteration 1 = PR59 / account-scoped profile (closed in §7);
iteration 2 = this destination-regions extension (§8).

**Decision — keep all four, no wildcards.** The
`bedrock:InvokeModelWithResponseStream` statement keeps that action ONLY,
on **exactly 4** resources:

1. existing home-region foundation-model ARN (`formatArn`, resource
   `foundation-model`, `account ''`, partition/region pseudo-parameter
   `Ref`s) — **retained**;
2. existing account-scoped inference-profile ARN (§7: `account =
   Stack.of(this).account`, resource `inference-profile`, resourceName
   `us.anthropic.claude-haiku-4-5-20251001-v1:0`) — **retained**;
3. NEW destination foundation-model ARN for `us-east-2` (`formatArn`,
   service `bedrock`, resource `foundation-model`, `account ''`, region
   literal `'us-east-2'`);
4. NEW destination foundation-model ARN for `us-west-2` (same shape, region
   literal `'us-west-2'`).

Destination regions are the concrete regions from the live profile API,
NOT wildcards. Comment above the statement rewritten with a one-line
justification, frozen verbatim-in-substance: CRIS destination-region
evaluation + the 2026-12-13 live `AccessDenied` on the `us-east-2`
foundation-model ARN prove the destination ARNs are required, so the two
§7 exact ARNs are kept and the two exact destination foundation-model ARNs
(`us-east-2`, `us-west-2`) are added — no wildcards.

**Acceptance (binary-checkable):**

- **C1 — code (`infra/src/stacks/kms.ts`).** Exactly one bedrock statement;
  `Action` deep-equal `['bedrock:InvokeModelWithResponseStream']` (alone);
  `Resource` length exactly 4: the two §7 resources retained in place
  (`[0]` home foundation-model, empty account segment; `[1]`
  account-scoped inference-profile, `Ref AWS::AccountId`), followed by
  `[2]`/`[3]` destination foundation-model ARNs via `formatArn` (service
  `bedrock`, resource `foundation-model`, `account ''`, region literal
  `'us-east-2'` / `'us-west-2'`). No `'*'` resource in the bedrock
  statement; no other literal added to the statement.
- **C2 — test (`infra/test/lambda-stacks.test.ts`, `node --test`, existing
  style).** Bedrock statement `Resource` length exactly 4; `Action`
  deep-equal `['bedrock:InvokeModelWithResponseStream']` alone; §7
  assertions retained (home foundation-model substring, account-scoped
  profile with `AWS::AccountId` `Ref`, `:aws:inference-profile/` absent);
  NEW assertions: serialized bedrock resources contain both
  `bedrock:us-east-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
  and
  `bedrock:us-west-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`;
  no-`*` assertion retained over the bedrock resources (no `*` anywhere in
  them); whole-template absence of `bedrock:*` and
  `"bedrock:InvokeModel"` retained.
- **C3 — untouched.** `git diff --name-only` lists only
  `infra/src/stacks/kms.ts`, `infra/test/lambda-stacks.test.ts`,
  `docs/plans/56-model-profile-fix.md` (§8 + later outcome). No
  `features/**`; no model-ID/apps/tests/benchmarks changes; no deploy in
  this slice. Region literals: §2/A2/B3 "no region literals" referred to
  the **home** region/partition pseudo-parameter `Ref`s — that invariant
  stands for the home entry (no `us-east-1` literal added); the literal
  destination regions `'us-east-2'`/`'us-west-2'` in C1 (and their
  substrings in C2) are the explicit, sole exception frozen here and must
  not bounce the coder under B3.
- **C4 — gates (Plan 52 §3 hygiene).** `npm test --prefix infra` exit 0;
  hygiene `rm` (`infra/node_modules infra/dist infra/cdk.out
  infra/cdk.out-lambda apps/web/node_modules apps/web/dist
  infra/package-lock.json` if present); `./scripts/gates/check.sh` exit 0;
  final `git status --porcelain` lists only the 3 intended paths.
- **C5 — synth evidence (QA verdict input).** QA required: diff + synth
  JSON of the `KmsStack` bedrock statement. `cdk synth` of `KmsStack` (or
  the test's Template JSON) shows bedrock `Action`
  `['bedrock:InvokeModelWithResponseStream']` alone and `Resource` length
  exactly 4, including `Fn::Join` entries carrying the literal
  `:bedrock:us-east-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
  and `:bedrock:us-west-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0`
  substrings, plus the retained home foundation-model and account-scoped
  profile entries; no `'*'` anywhere in the bedrock resources.

**Delivery.** Commit+push+PR on `slice/cris-destination-regions` under
slice authorization; never `main`, never merge; **no deploy** —
coordinator redeploys `KmsStack` on top (no destroy), then live `/chat`
retest is the human acceptance. **Residual risk:** if the live retest
still returns `AccessDenied`, that is loop cause #1 iteration 3 —
escalate, NEVER broaden to wildcards in-loop. **Outcome:** appended
post-QA by the principal.

**Outcome (2026-12-13, post-QA).** C1–C2 implemented on
`slice/cris-destination-regions`: the `kms.ts` bedrock statement now
carries exactly 4 resources — the §7 home foundation-model and
account-scoped inference-profile ARNs retained in place, plus the two
exact destination foundation-model ARNs via `formatArn` (service
`bedrock`, resource `foundation-model`, account `''`, region literals
`'us-east-2'` / `'us-west-2'`); the comment above the statement is
rewritten per the frozen justification; the action is unchanged
(streaming only). `lambda-stacks.test.ts` pins exactly 4 resources with
both destination substrings, all §7 pins retained (home foundation
substring, `AWS::AccountId` `Ref`, `:aws:`-form absence) and the no-`*`
/ `bedrock:*` / non-streaming whole-template absences retained. Diff:
exactly the 3 intended paths. Gates (verbatim exits): `npm test
--prefix infra` exit 0 (74/74 pass, fail 0); Plan 52 hygiene `rm`;
`./scripts/gates/check.sh` exit 0 (PASS test/lint/complexity/deps/
duplication/mutation, survived=0 unchecked=0); post-gates porcelain =
only the 3 paths. Roles: cleaner PASS-clean (no edits), architect PASS
(4 deps contracts kept, no new imports), hardender mutants M1–M7 all
killed with 0 survivors (production file byte-identical after probes;
no test strengthening needed), QA PASS C1–C5, loops 0. Synth
(`KmsStack` bedrock statement): `Action` streaming alone, `Resource`
length exactly 4 — home foundation-model `Fn::Join` (partition/region
`Ref`s, empty account), account-scoped profile `Fn::Join` (`Ref
AWS::AccountId`), and `:bedrock:us-east-2::foundation-model/…` /
`:bedrock:us-west-2::foundation-model/…` `Fn::Join` entries; no `'*'`
(full policy JSON in the PR body). Delivery: commit+push+PR on
`slice/cris-destination-regions` under slice authorization; never
`main`, never merge; **no deploy** — coordinator redeploys `KmsStack`
on top (no destroy), then live `/chat` retest is the human acceptance.
Loop cause #1 iteration 2 closed pending that live retest; a renewed
`AccessDenied` is iteration 3 — escalate, never wildcards.
