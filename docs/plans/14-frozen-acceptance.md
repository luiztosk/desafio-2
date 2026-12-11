# 14 — Frozen acceptance set: feature map and freeze checklist (Plan 12 Phase 2)

> Prepared 2026-12-10 under Plan 12 Phase 2 (`docs/plans/12-directives-remodeling.md`)
> and ADR 0005. **Status: FROZEN 2026-12-10 by human decision** (task-turn
> amendment plus D2/F1–F8 answers recorded below). Later changes require
> explicit review. This document is the feature → test map and the freeze
> decision record. No production logic was changed to prepare it.

**Frozen-spec files (66 scenarios, one stable tag each):**

| File | Scenarios |
|---|---|
| `features/001-checkout_flow.feature` | ACC-001…ACC-007 |
| `features/003-state_and_context.feature` | ACC-008…ACC-014 |
| `features/004-spend_cap.feature` | ACC-015…ACC-024 |
| `features/005-x402_seller_and_signer.feature` | ACC-025…ACC-034, ACC-063…ACC-065 |
| `features/006-oracle_commit_and_evaluation.feature` | ACC-035…ACC-052, ACC-062 |
| `features/007-chat_access.feature` | ACC-053…ACC-057, ACC-066 |
| `features/002-task_turns.feature` | ACC-058…ACC-061 |

Sources extracted: plans 01 (flow, fork, coupon markers), 02 (state layers),
03 (hooks/ledger), 04 (commit/evaluator), 05 canonical C.1–C.13, 09 (per-module
tests), ADRs 0001–0003, and the challenge scenarios (useful purchase,
insufficient cap at 0.05/0.03, sufficient free data, access test).
Route paths `/agregador/cupons`, `/loja/cupons/aplicaveis`, `/entregas/cotacoes`
and store/coupon display names are verbatim challenge contracts (exceptions to
the English-internal rule); everything else in the features is English.

**Amendment (user, 2026-12-10, given at the freeze prompt):** a *task* is one
chat turn — shopper request → agent thinks/calls tools → one response → task
ends. A session holds many tasks in sequence; there are no multi-turn tasks,
so a clarification response ends the task and the shopper's reply starts a new
one. The interface config panel persists per profile/account: postal code and
per-turn agent spending (plus shipping method and customer profile); the
backend re-reads them for every task and copies the per-turn spending into
that task's ledger record (the cap still never enters `invocation_state` or
chat). This amended ACC-007/008/011/012/013/055/056/057, the `spend_cap`
header, and added ACC-058…061 in `features/002-task_turns.feature`. Freeze
decisions answered the same day: D2 `pytest-bdd`; F1 `eip155:84532`; F2
distance-formula shipping (ACC-041/042/050 renumbered); F3 paid below 150
(ACC-062 added, amount pending at the 4.1/4.2 boundary); F4 category fixture
in 4.2; F7 coverage/refresh mandatory; F5/F8 frozen as drafted.

**Post-review amendment (explicit review, 2026-12-10):** the `/tasks` endpoints
are retired. The buyer exposes only the regular `POST /chat` endpoint; each
message is one turn under the account's per-turn spending limit, and the agent
plans tool use inside it (ACC-053…057 rewritten, test home renamed
`test_chat.py`). Review findings also added ACC-063 (invalid/forged payment
proofs rejected), ACC-064 (replay rejection), ACC-065 (signer reserved-amount
divergence), and ACC-066 (cross-account session/settings isolation), and
de-duplicated ACC-013/050/056/059. An optional admin/demo panel is **later and
not frozen**: if adopted, it would display server-emitted per-turn data (tools
used, amount spent, request/response) and needs its own explicit-review
amendment with new scenarios.

**Executable-home rule:** no product test exists in the repo today (Phase 1
baseline: zero test files), so every scenario maps to a test **to be created in
Phase 4** at the plan-09 path shown, in the Plan 12 Phase 4 subphase shown.
The `.feature` files are the frozen skeleton with named pending items (Plan 12
Phase 2 exit criteria, second alternative). Step bindings are written in
Phase 4 and reviewed by a role distinct from the Phase 4 implementer
(Plan 13 gauntlet: hardender/QA own the judging checks; the coder who remodels
a module does not author its acceptance assertions in the same session).

**Status codes:** `U` implemented but untested · `D` implemented code diverges
from the frozen spec · `P` partial/stub · `M` missing module ·
`B` blocked on a fixture decision (freeze question).

**Status refresh (2026-12-11, docs-only, on `main` @ `802049f`):** only the
rows named below were updated — those whose acceptance is now bound by
execution on `main`, verified against plan exit records (`features/conftest.py`
`BOUND_ACC_TAGS` for BDD-bound rows; unit-test evidence where noted). Every
other row is unchanged, even where stale; skipped rows are listed in the
refresh PR body.

## Feature → test map

| ID | Scenario (short) | Source | Executable home (Phase 4) | Sub | Status |
|---|---|---|---|---|---|
| ACC-001 | Generic delivery sequence, one commit | 01 flow; 05 C.13 | `apps/buyer-api/tests/test_agent.py`, `test_paid_tools.py` | 4.4 | M paid tools |
| ACC-002 | Pickup skips shipping quote | 01; 05 C.13 | `apps/buyer-api/tests/test_agent.py` | 4.4 | M paid tools |
| ACC-003 | Specific-store fork, delivery, spend 0.05 | 01 fork; 05 C.13 | `apps/buyer-api/tests/test_agent.py`, `test_paid_tools.py` | 4.4 | M paid tools |
| ACC-004 | Specific-store fork, pickup, spend 0.03 | 01 fork; 05 C.13 | `apps/buyer-api/tests/test_agent.py`, `test_paid_tools.py` | 4.4 | M paid tools |
| ACC-005 | Free data sufficient, zero spend | Challenge; 04 §5 | `benchmarks/tests/test_run.py` (create), `apps/buyer-api/tests/test_agent.py` | 4.7/4.4 | P profiles stub |
| ACC-006 | Blocked paid call still commits once | 03; 05 C.10 | `apps/buyer-api/tests/test_agent.py`, `test_hooks.py` | 4.4 | P paid tools missing |
| ACC-007 | No commit before exact-model confirmation | 01 flow step 2 | `apps/buyer-api/tests/test_agent.py` | 4.4 | P |
| ACC-008 | CEP/profile/shipping re-read fresh per task; postal code + profile never in agent state | 02; 05 A.2 | `apps/buyer-api/tests/test_tools.py`, `test_agent.py` | 4.4 | Executed green — full leg bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-009 | Missing CEP error, read-only | 02 | `apps/buyer-api/tests/test_tools.py` | 4.4 | U |
| ACC-010 | Commit locks product/store/coupon across turns | 02; 05 C.2 | `apps/buyer-api/tests/test_tools.py` | 4.4 | U |
| ACC-011 | `clear_product_lock` keeps history and config | 02 | `apps/buyer-api/tests/test_tools.py` | 4.4 | U |
| ACC-012 | New session loses lock, config re-injected | 02 | `apps/buyer-api/tests/test_agent.py` | 4.4 | Executed green — full leg bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-013 | InvocationState keys, never the cap | 02; 05 B.4/C.3; ADR 0002 | `apps/buyer-api/tests/test_agent.py` | 4.4 | Executed green — full leg bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-014 | First purchase tracked per store | 01; 05 A.2 | `apps/buyer-api/tests/test_tools.py` | 4.4 | U |
| ACC-015 | Reserve/settle within cap, settle idempotent | 03; 05 C.6 | `packages/shared-python/tests/test_ledger_inmemory.py` | 4.1 | U (+Dynamo M) |
| ACC-016 | Insufficient cap blocks next call (0.03 spent, 0.02 asked) | Challenge; 03 | `test_ledger_inmemory.py`, `apps/buyer-api/tests/test_hooks.py` | 4.1/4.4 | U (+Dynamo M) |
| ACC-017 | Reserve idempotent per `tool_use_id` | 03; 05 C.6 | `packages/shared-python/tests/test_ledger_inmemory.py` | 4.1 | U (+Dynamo M) |
| ACC-018 | Concurrent reserves: exactly one passes | 03 | `test_ledger_inmemory.py`, `test_ledger_dynamo.py` (moto) | 4.1 | U/M Dynamo leg |
| ACC-019 | Failed/cancelled settle releases reservation | 03 | `test_ledger_inmemory.py`, `apps/buyer-api/tests/test_hooks.py` | 4.1/4.4 | U (+Dynamo M) |
| ACC-020 | Zero cap disables paid purchases, not free tools | Challenge | `apps/buyer-api/tests/test_hooks.py` | 4.4 | U |
| ACC-021 | Blocked call returns structured budget result | 03 | `apps/buyer-api/tests/test_hooks.py` | 4.4 | U |
| ACC-022 | Zero quota cancels invocation pre-tools | 03; 05 A.3 | `apps/buyer-api/tests/test_hooks.py` | 4.4 | U |
| ACC-023 | Free tools never reserved | 03 | `apps/buyer-api/tests/test_hooks.py` | 4.4 | U |
| ACC-024 | Hook loads cap by `task_id` from ledger only | 05 A.3; ADR 0002 | `apps/buyer-api/tests/test_hooks.py` | 4.4 | P chat path missing |
| ACC-025 | Free `/offers`: 3 routes, prices, coverage/refresh, network, seller | 05 C.12; challenge | `apps/seller-api/tests/test_offers.py` | 4.3 | D coverage/refresh absent |
| ACC-026 | Unpaid routes → 402 `accepts` matching offers (outline) | 05 A.5/C.12; ADR 0003 | `apps/seller-api/tests/test_402_response.py` | 4.3 | U |
| ACC-027 | Paid routes return resources for facilitator-verified proofs (outline) | 05 C.4/C.12 | `apps/seller-api/tests/test_402_response.py` | 4.3 | P cart-aware applicable; invalid/replay = ACC-063/064 |
| ACC-028 | Empty `X-PAYMENT` treated as unpaid | 09 §3.3 | `apps/seller-api/tests/test_payment_verify.py` | 4.3 | U |
| ACC-029 | Applicable coupons: PRIMEIRA30 → 180.00 for the cart | 05 C.4.2; 09 §3.3 | `apps/seller-api/tests/test_402_response.py` | 4.3 | P subtotal hardcoded 200 |
| ACC-030 | Applicable coupons: no match → null, subtotal unchanged | 05 C.4.2 | `apps/seller-api/tests/test_402_response.py` | 4.3 | P subtotal hardcoded 200 |
| ACC-031 | Signer signs once on matching live terms | 05 A.5; ADR 0003 | `apps/buyer-api/tests/test_signer.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 23 §10; `BOUND_ACC_TAGS`) |
| ACC-032 | Signer refuses amount/asset/network/recipient drift (outline) | 05 A.5; 09 §3.4 | `apps/buyer-api/tests/test_signer.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 23 §10; `BOUND_ACC_TAGS`) |
| ACC-033 | Signer refuses accepts with no exact scheme | 05 A.5 | `apps/buyer-api/tests/test_signer.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 23 §10; `BOUND_ACC_TAGS`) |
| ACC-034 | Mismatch: no charge, reservation released, recorded | 05 A.5 | `apps/buyer-api/tests/test_paid_tools.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 23 §10; `BOUND_ACC_TAGS`) |
| ACC-063 | Forged/mismatched payment proofs rejected 402, no resource (outline) | 05 A.5; review fix | `apps/seller-api/tests/test_402_response.py`, `test_payment_verify.py` | 4.3 | M facilitator verification |
| ACC-064 | Replayed payment proof rejected, no second resource | 05 A.5; review fix | `apps/seller-api/tests/test_402_response.py` | 4.3 | M facilitator verification |
| ACC-065 | Signer refuses reserved ≠ published (accepts = published) | 05 A.5; ADR 0003; review fix | `apps/buyer-api/tests/test_signer.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 23 §10; `BOUND_ACC_TAGS`) |
| ACC-035 | Oracle pickup, no coupon → 200.00 | 09 §3.1 | `packages/shared-python/tests/test_oracle.py` | 4.1 | U |
| ACC-036 | First-purchase coupon applies → 180.00 | 09 §3.1 | `packages/shared-python/tests/test_oracle.py` | 4.1 | U |
| ACC-037 | First-purchase coupon ignored without profile → 200.00 | 09 §3.1 | `packages/shared-python/tests/test_oracle.py` | 4.1 | U |
| ACC-038 | Coupon ignored at wrong store → 200.00 | 01 markers; 09 §3.1 | `packages/shared-python/tests/test_oracle.py` | 4.1 | U |
| ACC-039 | Coupon ignored below minimum total → 150.00 | 01; 05 C.5; 09 §3.1 | `packages/shared-python/tests/test_oracle.py` | 4.1 | D currently 127.50 |
| ACC-040 | Coupon applies at minimum boundary → 170.00 | 05 C.5 | `packages/shared-python/tests/test_oracle.py` | 4.1 | U |
| ACC-041 | Distance shipping base+perkm×distance (outline, 7 rows) | 05 C.5; F2 decision | `packages/shared-python/tests/test_oracle.py` | 4.1 | D currently flat table |
| ACC-042 | LojasMara free standard at 150.00 threshold | 05 C.5; 09 §3.1 | `test_oracle.py`, `packages/sim-data/tests/test_shipping.py` | 4.1/4.2 | U ≥150 leg (F3) |
| ACC-062 | LojasMara paid standard below 150 (`@pending-fixture`) | F3 decision 2026-12-10 | `test_oracle.py`, `packages/sim-data/tests/test_shipping.py` | 4.1/4.2 | Amount frozen 20.00 (2026-12-10 gate); BDD fixture product pending 4.2 |
| ACC-043 | Category-restricted coupon (`@pending-fixture`) | 01 markers | `test_oracle.py`, `packages/sim-data/tests/test_coupons.py` | 4.1/4.2 | B (see F4) |
| ACC-044 | `OrderCommit` valid shapes | 05 C.2; ADR 0001 | `packages/shared-python/tests/test_schemas.py` | 4.1 | U |
| ACC-045 | `OrderCommit` rejects price/shipping/postal fields | 05 C.2/F.1; 09 §3.1 | `packages/shared-python/tests/test_schemas.py` | 4.1 | D currently ignored |
| ACC-046 | `CaseMetadata` closed keys/values | 05 C.3/C.11 | `test_schemas.py`, `test_cases.py` | 4.1 | U |
| ACC-047 | `RunResult` requires all fields | 05 C.7 | `packages/shared-python/tests/test_schemas.py` | 4.1 | U |
| ACC-048 | Evaluator passes on oracle match ≤ 0.01 | 04 §2; 05 C.8 | `benchmarks/tests/test_evaluator.py` (create) | 4.7 | Unit-bound — executed green (Plans 22/26 §10); BDD tag not in `BOUND_ACC_TAGS` yet |
| ACC-049 | Evaluator fails with no commit | 04 §2 | `benchmarks/tests/test_evaluator.py` (create) | 4.7 | Unit-bound — executed green (Plans 22/26 §10); BDD tag not in `BOUND_ACC_TAGS` yet |
| ACC-050 | Evaluator fails on price mismatch > 0.01 | 04 §2 | `benchmarks/tests/test_evaluator.py` (create) | 4.7 | Unit-bound — executed green (Plans 22/26 §10); BDD tag not in `BOUND_ACC_TAGS` yet |
| ACC-051 | 7 cases valid; 5 profiles, `all` = 3 paid tools | 05 C.9/C.11 | `test_cases.py`, `test_profiles.py` | 4.1 | Unit-bound — exact 5-profile identity pinned, leg-5 xfail removed (Plan 26 §10); BDD tag not bound; Plan 14-home `test_cases.py`/`test_profiles.py` still pending |
| ACC-052 | `spend_usdc` from ledger (`cap − remaining`) | 05 C.7/C.8 | `benchmarks/tests/test_run.py` (create) | 4.7 | Unit-bound — legs A–D executed green (Plan 26 §10); BDD tag not in `BOUND_ACC_TAGS` yet |
| ACC-053 | `POST /chat` no token → 401, no run/spend | Challenge; 05 D.3 | `apps/buyer-api/tests/test_chat.py` (create) | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-054 | `POST /chat` invalid token → 401, no run/spend | Challenge; 09 §3.4 | `apps/buyer-api/tests/test_chat.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-055 | Authenticated `/chat` turn; backend copies configured per-turn spending | Challenge; 05 D.1 | `apps/buyer-api/tests/test_chat.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-056 | Panel save requires auth; settings stored per account only | Challenge; 09 §3.4 | `apps/buyer-api/tests/test_chat.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-057 | `/chat` turn builds invocation state fresh from claims + panel settings | 05 D.1; 09 §3.4 | `apps/buyer-api/tests/test_chat.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-058 | Many tasks/session, each a fresh per-turn cap | User amend. 2026-12-10 | `test_chat.py`, `test_agent.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-059 | Clarification-ending turn releases held reservations | User amend.; ACC-007 canonical | `apps/buyer-api/tests/test_agent.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-060 | Panel spending change applies from next task only (canonical) | User amend. 2026-12-10 | `test_chat.py`, `test_hooks.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §11; `BOUND_ACC_TAGS`) |
| ACC-061 | Panel postal code + spending persist per account across sessions | User amend. 2026-12-10 | `test_chat.py`, `apps/buyer-api/tests/test_tools.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |
| ACC-066 | Cross-account session/settings access denied (403, no reveal) | Challenge access; review fix | `apps/buyer-api/tests/test_chat.py` | 4.4 | Executed green — bound 2026-12-11 (Plan 24 §10; `BOUND_ACC_TAGS`) |

Missing-module legs behind the map: `DynamoLedger` (plan 08 §2.1, subphase 4.1;
ACC-015…ACC-019 get a moto-backed leg in `test_ledger_dynamo.py`), the three
paid buyer tools (plan 08 §2.3, subphase 4.4), and the buyer FastAPI app
(plan 08 §2.2, subphase 4.4). `auth.py` exists but its default Cognito verifier
raises `NotImplementedError` and no routes exist yet.

## Freeze checklist — decisions recorded at freeze (2026-12-10)

Frozen by the human on 2026-12-10: ACC-001…ACC-062 as amended below. Evidence
was verified by execution on 2026-12-10 (oracle prices incl. distance-formula
renumbering, schema extra-field behavior, ledger semantics, profiles stub).
Later changes only via explicit review.

- **F1 Network literal. DECIDED (2026-12-10): `eip155:84532`.** ACC-025/026/031/032
  updated from the former `8453` literal (the `eip155:1` row in ACC-032 stays the
  mismatch example). Seller/buyer config changes land in subphases 4.3/4.4.
- **F2 Shipping model. DECIDED (2026-12-10): distance formula** (plan 05 C.5):
  `shipping = base + per_km × distance(postal_code)`, method-independent
  (express prices the same as standard) and weight-independent (no per-kg rate
  in the frozen tables). ACC-041 renumbered by execution (01310-000 = 5 km:
  china 205.15, libre 208.25; 01001-000 = 1 km: 205.03/208.05), ACC-042
  postal-pinned, ACC-050 updated to 205.15/208.25. This supersedes plan 09
  §3.1's flat "+8.00" example; the current oracle flat table diverges
  (subphase 4.1). The sim-data base/per-km/distance tables are the source data.
- **F3 LojasMara below threshold. DECIDED (2026-12-10): paid below 150.** ACC-042
  pins ≥150 free (150.00 boundary). New ACC-062 (`@pending-fixture`): subphase 4.2
  adds a below-150 fixture product, and its mara standard shipping amount is
  frozen in this section at the 4.1/4.2 boundary **before oracle coding starts**.
  Until then ACC-062 is a named pending item, not executable.
  **Amount frozen early (explicit human review, 2026-12-10, Plan 16 gate):
  20.00 BRL flat below 150.00** (both methods; ≥150.00 remains free). The 4.2
  fixture product still gates ACC-062's BDD binding, but the oracle leg is
  executable in 4.1. Recorded future direction (same review): synthetic data
  (stores/catalog/coupons/distances) should move to JSON files in a data
  folder as the single source — see Plan 16 §2 addendum; not part of 4.1.
- **F4 Coupon category marker. DECIDED (2026-12-10): add fixture in 4.2.** ACC-043
  stays `@pending-fixture` until subphase 4.2 adds the category field plus a
  fixture coupon/product.
- **F5 `cap-0.05-completes` case note.** Its metadata note claims the 0.05 cap
  "covers all three paid tools", but 0.01+0.03+0.02 = 0.06. Frozen arithmetic
  here: 0.05 completes only via the specific-store fork (ACC-003); the generic
  all-tools path needs 0.06 (ACC-015 uses a 0.06 cap). **Frozen as drafted;**
  the case note is corrected in subphase 4.7.
- **F6 Gherkin runner (Plan 13 decision D2). DECIDED (2026-12-10): `pytest-bdd`.**
  It runs inside the already-pinned `scripts/gates/test.sh` pytest+coverage
  pipeline, so acceptance, coverage, CRAP and mutation stay one gate command.
  Phase 4.1 pins `pytest-bdd` in the root dev group + lock and puts bindings
  under `tests/steps/`. (Approved at freeze; the pin itself lands in Phase 4.1,
  no dependency was added by this draft.)
- **F7 Offers `coverage`/`refresh`. DECIDED (2026-12-10): mandatory.** ACC-025 as
  frozen; the seller returns only route+price today, so subphase 4.3 adds the
  fields (presence frozen, values are the implementer's choice).
- **F8 `OrderCommit` extra-field rejection.** ACC-045 freezes rejection of
  price/shipping/postal fields (plan 05 exit criterion, plan 09 §3.1); current
  `schemas.py` silently ignores them (verified). **Frozen as drafted;**
  subphase 4.1 adds `extra="forbid"`. Related tidy-up for 4.7:
  `benchmarks/run.py` defines its own `RunResult` class instead of importing
  the shared schema pinned by ACC-047.

Known secondary risks (not freeze-blocking, recorded for Phase 4): the seller
applicable-coupons handler hardcodes subtotal 200.00 (ACC-029/030 pass only for
the fone-xyz fixture); `Signer.verify_accepts` compares against the published
price and ignores its `reserved_amount_usdc` argument (now frozen as a refusal
case in ACC-065; current code diverges until subphase 4.4);
`benchmarks/run.py` duplicates `RunResult`. None of these change the frozen
scenarios above.

## Phase 2 exit status

- [x] Acceptance extracted into versioned Gherkin (`features/`, ACC-001…066;
      amended and **frozen 2026-12-10**: task = one chat turn / config panel,
      distance-formula shipping, `eip155:84532`; post-review amendment same
      day: `/chat` endpoint replaces `/tasks`, ACC-063…066 added)
- [x] Every feature mapped to a Phase 4 executable home (table above)
- [x] Human froze the set 2026-12-10 (amendment + D2/F1–F8 decisions above)
- [ ] Runner pinned — `pytest-bdd` approved at freeze; pin executed in Phase 4.1

Phase 2 exits as a skeleton with named pending items: the ACC-043/ACC-062
fixtures (subphase 4.2), the missing-module legs (`DynamoLedger`, paid tools,
buyer FastAPI app), and the `pytest-bdd` pin (Phase 4.1). Next sequenced work
is Plan 12 Phase 3 (role protocol / Kilo cast, plan 13). Phase 4 coding starts
only after the Phase 3 exit, using this frozen set as its acceptance input
(ADR 0005: frozen human acceptance before coding).
