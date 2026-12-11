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
| `12-directives-remodeling.md` | Repository remodeling under ADR 0005: gated phases (pinned gates → frozen acceptance → roles → remodeling per deployable → local A/B) | Active — phases 1–3 landed (phase 3: 2026-12-10; live §7 confirmation at sign-off) |
| `13-gauntlet-kilo-agents.md` | Gauntlet (SwarmForge six-pack) implemented in Kilo Code: `.kilo/agent/*` cast + permissions, `.kilo/command/*`, `kilo.json`, gate scripts; sequenced against plan 12 phases 1–5 | Planning (2026-12-10) |
| `14-frozen-acceptance.md` | Plan 12 Phase 2 (frozen 2026-12-10): 66 Gherkin scenarios in `features/` (ACC-001…066, task = one `/chat` turn), feature→test map to Phase 4 homes, freeze decisions D2/F1–F8 | Frozen (2026-12-10) |
| `15-role-protocol.md` | Plan 12 Phase 3 procedure: gauntlet sequence, exclusive checks per role, permission mechanics (first-match), budgets/escalation (2 loops → human), handoff template, done-vs-pending exit evidence | Landed (2026-12-10) — live §7.1–7.3 pending sign-off |
| `16-phase4-1-pilot-slice.md` | Phase 4.1 pilot slice (shared-python oracle + OrderCommit): scope, literal-copy rules, exit criteria | Landed (2026-12-11) |
| `17-phase4-2-sim-data-catalog.md` | Phase 4.2 sim-data catalog expansion (32 products, `prod_` ids, store arrays, coupons) + 4.2b oracle sync exit records | Landed (2026-12-11) |
| `18-phase4-3-seller-api.md` | Phase 4.3 seller-api spec (x402 quickstarts/PoC, D1–D8) + 4.3a/4.3b exit records | Landed (2026-12-11) |
| `19-agent-manager-worktrees.md` | Parallel-principal operating rules: when to spawn Agent Manager worktree sessions, task-selection criteria, spawn/track/integrate procedure, live parallel map | Active guidance (2026-12-11) |
| `20-ledger-hardening.md` | Ledger mutation hardening: 75 tests + behavior-identical refactor of redundant defaults (human decision (a) after QA bounce on 5 equivalent mutants); mutation gate 0/0 | Landed via PR #1 (2026-12-11) |
| `24-phase4-4c-chat.md` | Phase 4.4c buyer chat front door (`POST /chat`, settings/session stores, `StrandsTurnRunner`): Phase 0 equivalent-mutant retirement + 4.4c-a/4.4c-b specs and exit records | Landed via PR #15 (2026-12-11) |
| `26-benchmarks-wiring.md` | Phase 4.7 benchmarks wiring: `PROFILES` name strings (ACC-051) + ledger-derived spend in `run_case` (ACC-052), §10 exit record | Landed via PR #13 (2026-12-11) |
| `27-dynamo-ledger.md` | `DynamoLedger`: DynamoDB-backed `Ledger` observably identical to `InMemoryLedger` (offline fake seam; Dynamo leg of ACC-015…019) | Landed via PR #14 (2026-12-11) |
| `28-buyer-profile-resolution.md` | Buyer profile resolution: `build_agent` resolves `PROFILES` name strings to bound paid callables; §8 exit record | Landed via PR #16 (2026-12-11) |

## 3. References (`docs/references/`)

- `test-oracles.md` — bibliographic basis of the test oracle concept (Turing, Howden, Weyuker) and AI-agent evaluation guides.
- `kilo-subagent-permissions.md` — live probe findings (2026-12-10) on Kilo subagent tool exposure: reload-time registration snapshot, deny catch-all suppresses tools, per-path pattern denies unenforced on subagent writes; probe matrix + reuse checklist.
- `uncle-bob-ai-agent-directives.md` — what Robert C. Martin ("Uncle Bob") says about code/architecture directives for AI agents: short constitution + deterministic gates, values-not-disciplines, author/reviewer separation; evidence table with primary sources from 2026.
- `uncle-bob-adopted-directives.md` (in `docs/`) — readable version of the exact points adopted from him, with links; it is the document cited/linked in the main `README.md`.

## Suggested convention

- New plans go into `docs/plans/` with a numeric prefix (`05-...`) to maintain the reading order.
- Decisions made based on these plans may be recorded as short ADRs in `docs/adr/` (create when there is the first formal decision).
- Do not edit `DONT-MODIFY-desafio-agentic-payments-x402.md`.
