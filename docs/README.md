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
| `42-cdp-facilitator.md` | CDP facilitator switch: env-selected CDP config in the seller adapter (working spec) | Landed via PR #34 (2026-12-12) |
| `43-dotenvx-research.md` | dotenvx adoption research: would switching be painless (defer-until-trigger verdict) | Research record via PR #32 (2026-12-12) — no implementation |
| `44-secret-scan-hook.md` | Secret-scan pre-push hook (gitleaks) extending `.githooks/pre-push`; SS-001…011 acceptance | Landed via PR #33 (2026-12-12) |
| `45-runtime-packaging.md` | Production container images/entrypoints, web upload wiring, pinned CDK CLI (Plan 31 deferrals closed) | Landed via PR #39 (2026-12-12) — working spec approved at human gate |
| `46-lint-complexity-burndown-2.md` | Lint/complexity burndown II: benchmarks slice (behavior-preserving) | Landed via PR #36 (2026-12-12) |
| `47-seller-gate-logging.md` | Seller gate logging: facilitator discard reasons to structured logs | Landed via PR #37 (2026-12-12) |
| `48-desafio1-stack-research.md` | Desafio-1 stack inventory mapped onto the desafio-2 deploy (read-only) | Research complete (2026-12-12) |
| `50-agent-toolkit-aws-research.md` | AWS Agent Toolkit for AWS evaluation for desafio-2 (read-only) | Research complete (2026-12-13) |
| `51-benchmark-cost-estimate.md` | Benchmark cost estimate: Claude Haiku 4.5 on Bedrock token costs (read-only) | Research complete (2026-12-13) |
| `52-lambda-hosting-variant.md` | Lambda + HTTP API hosting variant for seller/buyer under the fellowship SCP (ELB/CloudFront denied) | Landed via PR #44 (2026-12-13) — live shape in this account |
| `53-unit-economics.md` | Unit economics/cost report: facilitator+gas economics, hosting variants, break-even volumes | Research record (2026-12-13) |
| `54-frontend-reevaluation.md` | Frontend re-evaluation of the deployed buyer chat; verdict keep-and-harden | Research record (2026-12-13) |
| `55-cognito-login-invites.md` | Cognito login + email invites + root-admin bootstrap spec (slices A/B) | Landed via PRs #47/#51/#54 (2026-12-13) — spec approved at human gate |
| `56-model-profile-fix.md` | Model profile fix: live 500 on authenticated `/chat` (Bedrock model ID/ARN grants) | Landed (2026-12-13) — post-QA outcomes in file (PRs #57/#58 evidence) |
| `57-browser-e2e-report.md` | Browser E2E verification report on the deployed S3 bubble UI (functional GO; favicon defect) | Report (2026-12-13) — no code changed |
| `58-frontend-redesign.md` | Frontend redesign spec: branding tokens, collapsible panels, spend-cap copy, favicon | Landed via PR #65 (2026-12-13) |
| `59-trace-panel-backend.md` | Trace panel backend spec: `GET /admin/traces` + new-user default cap 0.05 USDC | Landed via PR #68 (2026-12-13) |
| `60-per-store-pricing.md` | Per-store product pricing + best-offer presentation working spec (S1–S4, ACC-079…090) | Landed via PRs #69/#76/#80/#92 (2026-12-13/14) |
| `61-haiku-toolcall-leak.md` | Haiku 4.5 `<function_calls>` leak root-cause research (issue #70) | Research complete (2026-12-13) |
| `62-config-load-investigation.md` | Config-load investigation: settings never load after login (issues #73/#74 filed) | Investigation complete (2026-12-13) — research-only |
| `63-async-chat-turns.md` | Async chat turns spec: option A 202 + SQS-FIFO worker + owner-only poll (S0–S5) | Landed in slices via PRs #104/#107/#113/#115 (2026-12-14); S4 outcome §21 |
| `64-trace-panel-ui.md` | Trace panel UI: admin frontend consumption of `GET /admin/traces` | Landed via PR #84 (2026-12-14) |
| `65-overnight-wrapup-2026-12-14.md` | Overnight wrap-up 2026-12-14 at `main` `cee0944` (successor to Plan 41): merged + deployed state, numbered human queue, caveats register, resume instructions | Wrap-up record (2026-12-14) |
| `66-cloudfront-gaps-no-cloudfront.md` | CloudFront gaps: running the frontend without CloudFront (manual S3 REST; CORS/CSP gaps) | Landed via PR #86 (2026-12-14); manual post-merge deploy noted in file |
| `66-frontend-skills-gauntlet.md` | Frontend skills × gauntlet compatibility study (research-only) | Research record (2026-12-13/14) |
| `67-ws-streaming-research.md` | WebSocket streaming research-only evaluation: progress-push option A2 over Plan 63 backbone | Research record via PR #87 (2026-12-14); human gate answered in §12 |
| `68-s0-durable-stores.md` | S0 durable stores spec: `DynamoSessionStore` + task-record claim layer | Landed via PRs #93/#97 (2026-12-14) |
| `69-session-persistence.md` | Session persistence spec: own-scope session list/detail restore + own traces | Landed via PR #100 (2026-12-14) |
| `70-visual-identity-brief.md` | Visual identity brief: root design tokens decision record (16 paths frozen, human mark) | Landed via PR #103 (2026-12-14) — tokens landed (§6 outcome) |
| `71-frontend-widget-layout.md` | Frontend widget/layout spec-lite: user widget + collapsible side panel, chat readability | Landed via PR #96 (2026-12-14) |
| `72-shadcn-chat-research.md` | shadcn chat options ranked study (Plan 66 Q4 reopened) + P0+P1 outcome | Research via PR #99 (2026-12-14); P0+P1 landed via PR #108 |
| `73-pause-state-2026-12-14.md` | Coordinator pause state 2026-12-14: main-session merge authority, deployed-stack inventory, in-flight session map, resume checklist | Pause record (2026-12-14) — landed by the Plan 76 sweep |
| `74-mutation-metrics.md` | Mutation-testing metrics record: slice-by-slice found/killed counts, worked signer example (§3.2), sourcing rule (recorded gate/PR figures only) | Research record (2026-12-14) |
| `75-mutation-presentation-notes.md` | Distilled mutation-testing slide notes (bullets + speaker text + evidence pointers), companion to Plan 74 | Presentation notes (2026-12-14) |
| `76-doc-sweep.md` | Scheduled doc sweep: broken refs, stale content, language rule, presentation coupling; §Outcome appended at sweep time | Executed 2026-12-14 — see §Outcome in the plan file |
| `77-chat-sequences.md` | On-demand live-chat peace-of-mind checks (`benchmarks/chat_sequences.py`): 10 pt-BR sequences, NOT frozen acceptance; §8 first live run (H1 confirmed), §10 catalog-tool fix record | Landed via PR #123 (2026-12-14) — catalog tool exposed to the model; §§14–17 landed via PRs #140/#141/#143/#144 (2026-12-15) |
| `78-shadcn-p2-chat-spec.md` | shadcn Plan 72 P2 chat spec: MessageScroller, variant-owned bubbles, InputGroup composer, Sheet + state lifting (ACC-108…116 frozen by human) | Frozen spec (2026-12-14); P2-1/P2-2 landed via PRs #124/#125; P2-3 Sheet/menu superseded by Plan 80 FE-1 widget-as-header direct-open (ACC-115 amended, PR #138, 2026-12-15) |
| `79-green-blue-flow.md` | Green/blue per-turn flow diagram: free GREEN product resolve → fork A/B paid comparison → converge → D success (widget/feed cycle) / C failure (pre-blue retry), with state+budget tables, node→implementation mapping, assumptions, pt-BR slide lines | Docs-only spec (2026-12-15) — diagram of the human model; gaps marked honestly in §5 |
| `80-traces-split-widget-spec.md` | Traces split-view + user-widget restructure spec: per-turn tool-trajectory enrichment (free/paid, done/blocked) into TRACE records, green/yellow/red tool chips with per-turn spend only, expandable messages by `task_id`, auto-refresh on chat terminal + circular refresh, widget direct-opens the Sheet as its topmost header (reverses Plan 78 F2/ACC-115 menu) | Frozen 2026-12-15 (PR #137); BE-1 landed PR #139, FE-1 PR #138, FE-2 PR #142, traces polish PR #145 |

## 3. References (`docs/references/`)

- `test-oracles.md` — bibliographic basis of the test oracle concept (Turing, Howden, Weyuker) and AI-agent evaluation guides.
- `pico-kpi-reference-definitions.md` — `z_reference_total` vs Z-oracle (`commits.z.total`) vs `oracle_best_total`: definitions, pico-m means, and the Z-oracle-filled KPI formulas (2026-12-16).
- `kilo-subagent-permissions.md` — live probe findings (2026-12-10) on Kilo subagent tool exposure: reload-time registration snapshot, deny catch-all suppresses tools, per-path pattern denies unenforced on subagent writes; probe matrix + reuse checklist.
- `uncle-bob-ai-agent-directives.md` — what Robert C. Martin ("Uncle Bob") says about code/architecture directives for AI agents: short constitution + deterministic gates, values-not-disciplines, author/reviewer separation; evidence table with primary sources from 2026.
- `uncle-bob-adopted-directives.md` (in `docs/`) — readable version of the exact points adopted from him, with links; it is the document cited/linked in the main `README.md`.

## Suggested convention

- New plans go into `docs/plans/` with a numeric prefix (`05-...`) to maintain the reading order.
- Decisions made based on these plans may be recorded as short ADRs in `docs/adr/` (create when there is the first formal decision).
- Do not edit `DONT-MODIFY-desafio-agentic-payments-x402.md`.
