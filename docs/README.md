# Documentation — desafio-2

Map of the documents collected in this phase. Content unchanged, only reorganized.

## 1. Challenge specification (do not modify)

- `DONT-MODIFY-desafio-agentic-payments-x402.md` — original statement, tracks and paid endpoints (x402). Kept outside this folder because it cannot be reorganized.

## 2. Implementation plans (`docs/plans/`)

| File | Content | Status |
|---|---|---|
| `01-flow-and-assumptions.md` | Stores, coupon/shipping/postal code (CEP) assumptions and agent flow (form → query → offer → specific-store fork) | Draft |
| `02-postal-code-state-and-agent.md` | Layer separation: postal code (CEP) via DynamoDB → `invocation_state`; `product_id` lock via `agent.state`; new session vs. `clear_product_lock` | Draft |
| `03-hooks-spend-limit.md` | `BudgetGuard` HookProvider: per-invocation quota, per-task spend cap via DynamoDB ledger, `BeforeToolCallEvent`/`AfterToolCallEvent`, x402 signer as cryptographic gate | Draft |
| `04-benchmark-evaluation.md` | `show_result` tool, deterministic `FinalPriceEvaluator`, `Case` cases, `Experiment` per tool profiles, benchmark runner | Draft |
| `05-repo-improvement-plan.md` | Consolidated resolution of conflicts and gaps; canonical specifications (C.1–C.13), AWS implementation, implementation order, ADRs | Canonical |
| `06-economic-viability.md` | Cost/revenue simulation on Base Mainnet (two monthly volumes, break-even) | Missing — to be created |
| `07-web-ui-customer-profile.md` | Web UI: chat, Cognito login, Advanced options, side menu with `first_purchase` checkboxes per store recorded in DynamoDB and injected into `invocation_state` | Draft |
| `08-remaining-implementation.md` | Missing modules to match the specs: DynamoLedger, buyer FastAPI app, paid x402 tools, real web UI, CDK infra, scripts, lock files | Implementation plan |
| `09-test-plan.md` | Isolated tests per module (unit + contract), mocks for AWS/seller/KMS/Cognito, pass criteria | Test plan |
| `10-session-task-result-flow-plan.md` | Session → Preflight → Task → `commit_result()` flow; side menu, chat panel, result widget, trace | Draft |
| `11-directives-by-model.md` | Uncle Bob directives per model (Nemotron 3.5 Super, Qwen 3.6 35B local, Muse Ember 1.1, MiniMax M3.1 Flash): keep/tighten/relax matrix, naming traps, local A/B protocol | Survey (2026-12-10) |
| `12-directives-remodeling.md` | Repository remodeling under ADR 0005: gated phases (pinned gates → frozen acceptance → roles → remodeling per deployable → local A/B) | Active — phases 1–3 landed (phase 3: 2026-12-10; live §7 confirmation at sign-off); phase-4 slices landed via plans 16–41 (rows below) |
| `13-gauntlet-kilo-agents.md` | Gauntlet (SwarmForge six-pack) implemented in Kilo Code: `.kilo/agent/*` cast + permissions, `.kilo/command/*`, `kilo.json`, gate scripts; sequenced against plan 12 phases 1–5 | Implemented (2026-12-10) — `.kilo/agent/gauntlet_*.md` cast (7 files) + `kilo.json` default agent |
| `14-frozen-acceptance.md` | Plan 12 Phase 2 (frozen 2026-12-10): 66 Gherkin scenarios in `features/` (ACC-001…066, task = one `/chat` turn), feature→test map to Phase 4 homes, freeze decisions D2/F1–F8 — later slices extended tagging to 85 distinct ACC ids / 85 Scenario lines (recounted 2026-12-14, Plan 76 §Outcome); freeze record unchanged | Frozen (2026-12-10) |
| `15-role-protocol.md` | Plan 12 Phase 3 procedure: gauntlet sequence, exclusive checks per role, permission mechanics (first-match), budgets/escalation (2 loops → human), handoff template, done-vs-pending exit evidence | Landed (2026-12-10) — live §7.1–7.3 pending sign-off |
| `16-phase4-1-pilot-slice.md` | Phase 4.1 pilot slice (shared-python oracle + OrderCommit): scope, literal-copy rules, exit criteria | Landed (2026-12-11) |
| `17-phase4-2-sim-data-catalog.md` | Phase 4.2 sim-data catalog expansion (32 products, `prod_` ids, store arrays, coupons) + 4.2b oracle sync exit records | Landed (2026-12-11) |
| `18-phase4-3-seller-api.md` | Phase 4.3 seller-api spec (x402 quickstarts/PoC, D1–D8) + 4.3a/4.3b exit records | Landed (2026-12-11) |
| `19-agent-manager-worktrees.md` | Parallel-principal operating rules: when to spawn Agent Manager worktree sessions, task-selection criteria, spawn/track/integrate procedure, live parallel map | Active guidance (2026-12-11) |
| `20-ledger-hardening.md` | Ledger mutation hardening: 75 tests + behavior-identical refactor of redundant defaults (human decision (a) after QA bounce on 5 equivalent mutants); mutation gate 0/0 | Landed via PR #1 (2026-12-11) |
| `21-catalog-scaleup.md` | Catalog scale-up append-only 32→104 products / 4→10 coupons + oracle sync (Plans 4.2 pattern repeated) | Landed via PR #4 (2026-12-11) |
| `22-evaluator-tests.md` | Benchmarks evaluator tests ACC-048…051 legs 1–4 (leg 5 xfail pending profiles) | Landed via PR #3 (2026-12-11) |
| `23-phase4-4-buyer-api.md` | Phase 4.4 buyer-api (split 4.4a signer/payment, 4.4b checkout invariants; §13 equivalent-mutant acceptance) | Landed via PR #6 (2026-12-11) |
| `24-phase4-4c-chat.md` | Phase 4.4c buyer chat front door (`POST /chat`, settings/session stores, `StrandsTurnRunner`): Phase 0 equivalent-mutant retirement + 4.4c-a/4.4c-b specs and exit records | Landed via PR #15 (2026-12-11) |
| `25-infra-seeding.md` | Phase 4.6 scoped infra seeding: 4 DynamoDB tables, generated snapshot 104/10, offline synth gate (seed pins) | Landed via PR #9 (2026-12-11) |
| `26-benchmarks-wiring.md` | Phase 4.7 benchmarks wiring: `PROFILES` name strings (ACC-051) + ledger-derived spend in `run_case` (ACC-052), §10 exit record | Landed via PR #13 (2026-12-11) |
| `27-dynamo-ledger.md` | `DynamoLedger`: DynamoDB-backed `Ledger` observably identical to `InMemoryLedger` (offline fake seam; Dynamo leg of ACC-015…019) | Landed via PR #14 (2026-12-11) |
| `28-buyer-profile-resolution.md` | Buyer profile resolution: `build_agent` resolves `PROFILES` name strings to bound paid callables; §8 exit record | Landed via PR #16 (2026-12-11) |
| `29-benchmarks-live-injection.md` | Benchmarks live-path PaidTools injection + Plan 14 residual homes (`test_profiles`/`test_cases`) | Landed via PR #21 (2026-12-11) |
| `30-web-ui.md` | Phase 4.5 web UI wired to landed buyer chat API (ACC-067…071 frozen) | Landed via PR #19 (2026-12-11) |
| `31-infra-app-stacks.md` | Phase 4.6 CDK app stacks (seller/buyer/web, synth-only; §5 deferrals) | Landed via PR #23 (2026-12-11) |
| `32-dynamo-consumption.md` | Buyer env-selected DynamoLedger composition (`LEDGER_BACKEND`, default memory) | Landed via PR #22 (2026-12-11) |
| `33-lint-burndown.md` | Shared/seller-test lint burndown (17 findings, behavior-preserving) | Landed via PR #18 (2026-12-11) |
| `34-seller-dynamo.md` | Seller DynamoDB catalog/coupon reads behind `SELLER_CATALOG_BACKEND` (default sim-data) | Landed via PR #26 (2026-12-11) |
| `35-live-smoke.md` | Live x402 smoke script, dry-run default + refusal matrix (settle inferred, not claimed) | Landed via PR #24 (2026-12-11) |
| `36-local-stack.md` | Local-first Docker Compose stack (DynamoDB-local + seller/buyer/web, seeded, D8 smoke) | Landed via PR #25 (2026-12-11) |
| `37-dynamo-dialect-fix.md` | DynamoDB dialect fix: faithful Table API + G6 reserve guard (both buyer/seller paths, Local-proven) | Landed via PR #27 (2026-12-11) |
| `38-x402-org-facilitator.md` | x402.org facilitator investigation (GO-WITH-WIRING; B1–B3 probed blockers; D1–D5 recorded) | Landed via PR #28 (2026-12-12) |
| `39-local-shim-removal.md` | LocalDynamoClientAdapter shim removal; stack re-verified on production composition | Landed via PR #29 (2026-12-12) |
| `40-facilitator-wiring.md` | Facilitator wiring: contract asset + domain extra, buyer refusals, script-local EIP-712 signer, ACC-026/032 freeze delta | Landed via PR #30 (2026-12-12) |
| `41-wrap-up-status.md` | Wrap-up record 2026-12-12: merged state, gates, next steps 1–7, caveats register, resume instructions | Landed via PR #31 (2026-12-12) |
| `65-overnight-wrapup-2026-12-14.md` | Overnight wrap-up 2026-12-14 at `main` `cee0944` (successor to Plan 41): merged + deployed state, numbered human queue, caveats register, resume instructions | Wrap-up record (2026-12-14) |
| `73-pause-state-2026-12-14.md` | Coordinator pause state 2026-12-14: main-session merge authority, deployed-stack inventory, in-flight session map, resume checklist | Pause record (2026-12-14) — landed by the Plan 76 sweep |
| `74-mutation-metrics.md` | Mutation-testing metrics record: slice-by-slice found/killed counts, worked signer example (§3.2), sourcing rule (recorded gate/PR figures only) | Research record (2026-12-14) |
| `75-mutation-presentation-notes.md` | Distilled mutation-testing slide notes (bullets + speaker text + evidence pointers), companion to Plan 74 | Presentation notes (2026-12-14) |
| `76-doc-sweep.md` | Scheduled doc sweep: broken refs, stale content, language rule, presentation coupling; §Outcome appended at sweep time | Executed 2026-12-14 — see §Outcome in the plan file |

## 3. References (`docs/references/`)

- `test-oracles.md` — bibliographic basis of the test oracle concept (Turing, Howden, Weyuker) and AI-agent evaluation guides.
- `kilo-subagent-permissions.md` — live probe findings (2026-12-10) on Kilo subagent tool exposure: reload-time registration snapshot, deny catch-all suppresses tools, per-path pattern denies unenforced on subagent writes; probe matrix + reuse checklist.
- `uncle-bob-ai-agent-directives.md` — what Robert C. Martin ("Uncle Bob") says about code/architecture directives for AI agents: short constitution + deterministic gates, values-not-disciplines, author/reviewer separation; evidence table with primary sources from 2026.
- `uncle-bob-adopted-directives.md` (in `docs/`) — readable version of the exact points adopted from him, with links; it is the document cited/linked in the main `README.md`.

## Suggested convention

- New plans go into `docs/plans/` with a numeric prefix (`05-...`) to maintain the reading order.
- Decisions made based on these plans may be recorded as short ADRs in `docs/adr/` (create when there is the first formal decision).
- Do not edit `DONT-MODIFY-desafio-agentic-payments-x402.md`.
