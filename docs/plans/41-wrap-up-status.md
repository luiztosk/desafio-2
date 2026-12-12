# 41 — Wrap-up status (2026-12-12): what is merged, what remains, caveats

> **Status: coordinator wrap-up record, 2026-12-12.** Point-in-time state
> after merge of PR #30 (`28d4c54`). Authority: ADR 0005, Plan 12, Plan 19.
> This doc registers next steps and caveats so the project can resume
> cold. `agent_manager list` remains the live source for session state;
> `./scripts/gates/check.sh` on `main` is the gate truth.

## 1. Merged state of `main` (verified 2026-12-12, clean `mutants/` cache)

```
PASS test          1622 passed, 13 skipped, 0 xfailed
PASS deps          4 contracts kept (shared/sim-data/seller/buyer)
PASS duplication   PASS (10 clones, thin margin — see §4)
PASS mutation      survived=0 unchecked=0
FAIL lint          7 errors (pre-existing, buyer/benchmarks scopes)
FAIL complexity    3 rows (pre-existing benchmarks/run.py + evaluator)
```

Aggregate exit 1 is solely those two pre-existing FAILs; every slice
above closed scoped-green with its own exit record (Plans 16–40 + PRs
#1–#30, all merged 2026-12-11/12).

## 2. Functional state by area

- **Shared foundation:** oracle (104 products/10 coupons, category-aware
  coupons, ACC-035…047/062 bound), `InMemoryLedger` mutation-hardened
  (Plan 20), `DynamoLedger` on the faithful Table dialect + G6 reserve
  guard (Plans 27/32/37), buyer env-selected consumption (Plan 32).
- **Seller (x402 2.31.0 pinned):** hybrid facilitator gate (verify →
  handler → settle, replay store), contract asset
  `0x036CbD53842c5426634e7929541eC2318f3dCF7e` + `extra{name,version}`
  emission (Plan 40 freeze delta ACC-026/032 applied), DynamoDB
  catalog/coupon reads behind `SELLER_CATALOG_BACKEND` defaulting to
  byte-identical sim-data (Plan 34).
- **Buyer:** KMS-seam signer with three-way amount refusal (ACC-065),
  profile-name → bound-callable resolution (Plan 28), chat front door
  `POST /chat` + settings/session stores (Plan 24), refusal of accepts
  with wrong asset/missing domain before signing (Plan 40).
- **Web:** chat UI wired to landed buyer API (Plan 30, PR #19).
- **Benchmarks:** evaluator ACC-048…051 green, ACC-052 spend-from-ledger
  bound, live-path PaidTools injection (Plans 26/29); profiles populated.
- **Infra:** CDK seeding (4 tables, checked-in snapshot 104/10) + app
  stacks synth-only (Plans 25/31); local Docker stack end-to-end green
  on production composition with the shim removed (Plans 36/39).
- **Live facilitator:** x402.org probed keyless/`exact`/`eip155:84532`
  (Plan 38); seller defaults to it; smoke script dry-run-safe with
  script-local EIP-712 signer path (Plans 35/40). **No live settle has
  been executed yet** — first proof is the human runbook (Plan 40 §7,
  cheapest route `aggregator_coupons` 0.01).

## 3. Next steps (in order, with owners/blockers)

1. **Human-run live settle proof** (owner: human; blocker: funded
   Base Sepolia buyer wallet). Run Plan 40 §7 runbook on the human
   machine with local `.env` (`BUYER_PRIVATE_KEY` read only at runtime
   by the smoke script's `--live` path; never paste/commit it).
   Expected: facilitator `/settle` tx hash for 0.01. Until this runs,
   settle is *inferred*, not proven.
2. **Runtime packaging deferrals** (Plan 31 §5: final images, web
   upload wiring, CDK CLI pin + `cdk.json`) — spawnable infra slice;
   entrypoints and local Dockerfiles already exist.
3. **Real seeding/deploy** — blocked on AWS account/credentials
   (human-supplied). Local stack is the rehearsal path.
4. **Production KMS EIP-712 signer** (replaces script-local env-key
   signer; ADR 0003 production path) — later slice, needs AWS KMS key
   decision.
5. **Lint/complexity burndown II** — remaining 7 lint (buyer/benchmarks
   scopes) + 3 benchmarks CRAP rows (`run.py` main 17.18, aggregate
   13.05, evaluator class 10.0). Behavior-preserving; sequence freely.
6. **Public-repo ruleset enforcement** — when the repo goes public
   (human timing, expected week of 2026-12-15): coordinator applies the
   recorded `protect-main` ruleset via `gh api` (Plan 19 §1 payload)
   and verifies a direct push fails server-side. Until then the
   `.githooks/pre-push` guard (PR #2) is the local enforcement layer.
7. **Phase 5 local A/B** (Plan 12) — after Phase 4 exit definition is
   called (items 2–3 scope) and local model hosts are available.

## 4. Caveats register (do not rediscover these)

- **Settle unproven:** facilitator `/settle` + facilitator-paid gas are
  documented/inferred, not executed (Plan 38 evidence classes). A
  failed first settle will quote `invalidReason` — check that before
  touching code.
- **Secret hygiene:** the human's wallet `.env` (workspace root) is
  gitignored (`.gitignore:4`) and trimmed to x402-relevant names.
  Private-key *values* must never enter chat, docs, PRs, logs, or
  commits; agents reference `BUYER_PRIVATE_KEY` by name only. Public
  addresses are safe to record: buyer `0x5D2f…86b24`, seller
  `0x965c…5e43` (full values in the human `.env` + Plan 38 §5.3).
- **Duplication margin thin:** 10 clones vs 0.8% threshold — new
  verbatim-copy test fakes can tip the gate; prefer shared fakes.
- **Mutation scope blind spot:** mutmut collects only root `tests/`;
  app-tree tests cannot kill mutants. Root mirrors
  (`test_*_hardening.py`) are mandatory for seller/buyer/shared changes.
- **Test-basename collisions:** duplicate basenames across package/root
  tests break prepend-mode collection; root mirrors use `*_hardening`.
  Global `--import-mode=importlib` was verified breaking (10 collection
  errors) — do not retry as a fix.
- **Agent Manager quirks:** use the proven path in `.kilo/AGENTS.md`
  §5.4.1/§5.4.2 (branch-only start + prompt + verify busy; multi-field
  task corruption; `replyTo` rejection fallback; one human gate at a
  time via the coordinator).
- **Push protection is local only** until the repo is public (above):
  `.githooks/pre-push` blocks `main` pushes from this clone/worktrees
  but is bypassable (`--no-verify`) and per-clone.
- **Facilitator trust/availability:** x402.org is a testnet dependency;
  a dry signer float looks like a code bug — runbook quotes
  `invalidReason` first (Plan 38 §8).

## 5. Session state at wrap-up

All slice sessions idle/merged through PR #30; no session running at
wrap-up time. Resume by spawning per Plan 19 §3 from this doc + Plan 40
§7 (live proof) or §3 above (packaging).
