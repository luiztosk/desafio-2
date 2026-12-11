# 24 — Phase 4.4c buyer chat front door (working spec)

> **Status: Phase 0 + Phase 1 (4.4c-a + 4.4c-b) gauntlet COMPLETE
> 2026-12-11 (§11); delivery by PR from `slice/4-4c-chat` to `main`.**
> Authority: ADR 0005 (pinned gates; CRAP < 10; frozen human acceptance
> before coding; author ≠ reviewer), Plan 12 Phase 4.4, Plan 14 frozen
> map, Plan 15 role protocol (max 2 loop-backs per cause), Plan 10
> (session/preflight/task/`commit_result` flow), Plan 19 (parallel
> slice rules), Plan 23 §4.1/§10/§11/§13 (4.4c deferral + the two
> documented equivalents).
> Base: `main` @ `358a3a0` (verified `HEAD == origin/main` after fetch).
> Branch: `slice/4-4c-chat`.

## 0. Phase 0 exit record — equivalent mutants retired (2026-12-11)

Mini-gauntlet, no human gate (behavior-identical refactor precedent,
Plan 20 §7). Goal: `mutation gate: survived=0 unchecked=0` repo-wide.

| Survivor (Plan 23 §13) | Structural removal |
|---|---|
| `buyer_api.paid.xǁHttpxSellerTransportǁrequest__mutmut_13` (except-branch `body = None` collapses at the sole downstream `isinstance(body, dict)` guard) | Single normalization point: new private helper `_dict_json_body(response)` returns the JSON body when it is a `dict`, else `None`, and returns `None` directly on broken JSON; `request()` assigns the helper result straight to `json_body` (no second guard collapsing distinct values). Dict passthrough, non-dict JSON → `None`, broken JSON → `None`, status/headers and lazy `httpx.Client` unchanged. |
| `buyer_api.paid.x__normalize_entry__mutmut_42` (object-branch `get` lambda hardcoded-`None` default identical at every reachable call site) | Lambda removed entirely; fields read explicitly per branch (`entry.get(...)` for dicts, `getattr(entry, field, None)` for objects, original access order and spellings preserved: dict `pay_to` wins over `payTo` with falsy fallback, timeout `max_timeout_seconds`/`maxTimeoutSeconds`, object branch snake_case only, amount `str()`/missing-`None`, timeout omitted when `None`). |

Tests (additive only, nothing weakened): +1 buyer test
(`test_normalize_entry_object_missing_asset_attr` — the per-field
`asset` getattr default mutant needed its own pin) and hardender
root-mirror pins in `tests/test_buyer_hardening.py` (missing-`asset`
object, all-`None` dict entry, `_dict_json_body` dict-only passthrough
incl. falsy `{}`, broken-JSON → `None`).

Loop counts: coder 0, cleaner 0 (no edits; two candidate simplifications
rejected as mutant-shape churn), architect PASS 0, hardender 0
(no survivors on first clean-cache run). No cause looped.

Gates before (baseline, principal `/gates`, clean cache) → after
(principal `/gates`, clean cache, final diff incl. hardening pins):

```
925 passed, 27 skipped, 1 xfailed          → 935 passed, 27 skipped, 1 xfailed   (test PASS)
lint gate: FAIL — Found 28 errors          → lint gate: FAIL — Found 28 errors   (unchanged count, pre-existing outside buyer scope; zero findings in diffed files)
complexity gate: FAIL — 164 checked, 4 at/over CRAP 10 (benchmarks/ only)
                                         → complexity gate: FAIL — 165 checked, 4 at/over (same 4 benchmarks/ functions; buyer max 9.0, paid.py max 7.0)
deps gate: PASS — 4 kept, 0 broken        → deps gate: PASS — 4 kept, 0 broken
duplication gate: PASS — 3 clones (0.32%) → duplication gate: PASS — 3 clones (same inherent protocol clone, shifted)
mutation gate: FAIL — survived=2 unchecked=0 (1739 mutants)
    buyer_api.paid.xǁHttpxSellerTransportǁrequest__mutmut_13: survived
    buyer_api.paid.x__normalize_entry__mutmut_42: survived
                                         → mutation gate: PASS
    🎉 1766/1766 killed
    mutation gate: survived=0 unchecked=0 (detail: scripts/gates/artifacts/mutation.txt)
```

Repo-wide aggregate still exits nonzero on the two pre-existing
out-of-scope FAILs (lint 28, benchmarks complexity 4) — byte-identical
in kind/count to baseline and untouched by this slice; mutation (the
Phase 0 exit criterion) returns to PASS `survived=0 unchecked=0`
(Plan 20 §7 exit state restored; both Plan 23 §13 equivalents gone by
construction — mutant numbering shifted with the refactor, evidenced
by the zero counts, not by id comparison). Evidence runs removed the
`mutants/` cache first (mutmut 3.10 reuses stale per-mutant status).

Diff: `apps/buyer-api/src/buyer_api/paid.py`,
`apps/buyer-api/tests/test_paid_tools.py`, `tests/test_buyer_hardening.py`
(3 files, +99/−13). No frozen `.feature` text, no seller/sim-data/
oracle/web/infra, no root `pyproject.toml`/`uv.lock` changes.

Pending: Phase 1 (chat) spec → human approval gate.

---

# Phase 1 — 4.4c buyer chat front door: working spec (APPROVED at human gate 2026-12-11)

> Status: **APPROVED at human gate 2026-12-11 — D1–D8 as answered in §9**
> (D7 decided float, deviating from the Decimal recommendation). Split:
> 4.4c-a (app/auth/stores) then 4.4c-b (task-turn lifecycle), each closing
> with its own gauntlet exit. No `.feature` text is changed by this slice
> (D8 zero deltas). Authority: Plan 23
> §4.1/§4.2/§9–§11 (4.4c deferral + driver honesty boundary), Plan 14 frozen
> map, ADR 0001 (`commit_order` carries no prices; oracle sole price truth),
> ADR 0002 (cap never in invocation state), ADR 0005 (pinned gates).
> Plan 10 is superseded where Plan 14 amendments conflict: one task per
> `/chat` turn, many tasks per session, **no** `/sessions`/`/tasks` routes,
> `commit_order` canonical (not Plan 10's `commit_result`).

## 1. Inventory (verified on this branch)

- **No buyer FastAPI app exists.** `apps/buyer-api/src/buyer_api/` contains
  only `agent.py`, `auth.py`, `hooks.py`, `paid.py`, `signer.py`, `tools.py`
  (+ `__init__.py`, imports nothing). No `main.py`/`app.py`/`create_app`.
  `fastapi` is a declared buyer dep (`apps/buyer-api/pyproject.toml`:
  fastapi, strands-agents, boto3, `x402==2.31.0`, httpx, shared-python;
  **no PyJWT**, no jwt import anywhere).
- **Auth seam:** `auth.py:CognitoAuthorizer(user_pool_id, region,
  app_client_id, verify_fn=None)` — pluggable `verify_fn(token)->claims`;
  `_default_verify` raises `NotImplementedError` (fail-closed); `__call__`
  is a FastAPI dependency raising 401 on missing/invalid token. Module-level
  `require_auth` wires a dummy authorizer. `build_invocation_state` in
  `auth.py` duplicates `agent.invocation_state_for` (dict return, no cap
  key — §1 below prefers the latter; `auth.py` stays untouched in 4.4c).
- **Agent seam:** `agent.py:build_agent(ledger, model, profile, state,
  paid_tools)` — strands imported **lazily inside** the function; session
  `state` defaults to `{product_id, locked_store, coupon_code}` all `None`;
  `invocation_state_for(user_id, task_id, postal, shipping, profile,
  remaining_credits=1000) -> dict` via `InvocationState.model_dump()`.
  `InvocationState` fields (shared schemas): `user_id`, `task_id`,
  `user_postal_code|None`, `shipping_method: Literal[pickup|standard|
  express]|None`, `customer_profile: dict`, `usage_limits: dict[str,int]`.
  **No cap field exists** — ACC-013's "never the cap" is structural.
- **Guard core:** `hooks.py:BudgetGuardCore(ledger)` — `check_quota`,
  `reserve_for` (free tool ⇒ no ledger call; paid ⇒ `ledger.reserve` by
  `task_id`; blocked ⇒ exact structured dict), `settle_for` (free ⇒ no-op).
  Strands `BudgetGuard` adapter is lazy/thin. Reuse verbatim.
- **Tools:** `tools.py` — `get_checkout_context` (read-only from invocation
  state; exact frozen missing-postal error), `commit_order` (writes lock to
  `agent.state`, no prices), `clear_product_lock`, `PaidTools` over an
  injected `PaidCallExecutor`. Composition is injection-only; reuse.
- **Ledger:** `shared_python.InMemoryLedger` — `set_cap(task_id, cap)`,
  `reserve(task_id, tool_use_id, amount)->(ok, remaining)` (idempotent per
  `tool_use_id`), `settle(task_id, tool_use_id, success, was_cancelled)`
  (unknown id ⇒ no-op), `remaining(task_id)` (unknown task ⇒ 0.0). **No**
  unsettled-listing/release-all surface — turn-end release must go through
  `settle` per reported reservation (§2.4). Thread-safe.
- **Driver seam (4.4b, test-side only):** `apps/buyer-api/tests/driver.py` —
  `ScriptedTurnDriver` executes **dictated** `(tool, args)` plans through
  the real tools/guard/executor; `FakeAgentState` (set/get/as_dict);
  `TurnResult{trajectory, commits, clarification, blocked, results}`;
  fuzzy `resolve_product` (`CUTOFF=0.5` strict). Honesty boundary (Plan 23
  §2.6, preserved): steps are dictated by the frozen scenario, **never**
  model-chosen; bindings assert sequencing/spend/commit invariants only.
- **Bindings:** `features/steps/buyer_steps.py` (path-loads driver, fake
  KMS/facilitator precedents). `features/conftest.py`: `BOUND_FEATURES` =
  {001,003,004,005,006}; `BOUND_ACC_TAGS` includes 001–007, 009, 010, 011,
  014, 016, 019–024, 031–034, 065 (+ seller/oracle tags). Skipped today:
  008, 012, 013, 015, 017, 018, 053–061, 066 (features 002/007 wholly
  unbound). Binding = tag ∈ `BOUND_ACC_TAGS` **and** file ∈
  `BOUND_FEATURES` — both additions are hardender-owned, in-slice (§3).

## 2. Target design

### 2.1 App factory and routes (route names are ours to pin — not frozen)

New modules (internal layout may shift under coder/cleaner if seams hold):
`buyer_api/main.py` (factory + routes), `buyer_api/stores.py` (settings/
session protocols + in-memory impls + record dataclasses),
`buyer_api/turn_runner.py` (protocol + request/outcome dataclasses +
production strands runner). Factory mirrors seller `create_app` precedent:

```
create_app(*, verify_fn=None, settings_store, session_store, ledger,
           turn_runner, remaining_credits=1000) -> FastAPI
```

- **Auth dependency is built inside the factory** from the injected
  `verify_fn` (`Depends(CognitoAuthorizer("", "", "", verify_fn))` closure);
  the module-level dummy `require_auth` is not reused. Production default
  `verify_fn=None` ⇒ `_default_verify` raises ⇒ **401 fail-closed** (never
  implicitly allow). Claims must carry a non-empty `sub` (⇒ `user_id`);
  absent `sub` ⇒ 401. Auth runs **before** any store/ledger/runner touch:
  a 401 has zero side effects (no session, no `set_cap`, no runner call).
- **`POST /chat`** — request `{session_id: str|null (optional),
  message: str}`. `session_id` absent/null ⇒ create a new session owned by
  the caller. Response 200:
  `{task_id, session_id, status: "completed"|"clarification"|"cancelled",
  outcome: {text: str|null, clarification: str|null,
  commits: [OrderCommit…], blocked: [BlockedBudget…]}}`.
  `commit_order` payloads only — **no prices in chat responses** (ADR 0001).
- **`PUT /settings`** (the config-panel save backend pinned by ACC-056;
  frozen text names no route) — body fields all optional, **present fields
  replace, absent fields keep** stored values; `postal_code` may be
  explicitly `null` to clear: `{postal_code: str|null,
  shipping_method: "pickup"|"standard"|"express"|null,
  customer_profile: dict, per_turn_spending_usdc: str (decimal ≥ 0)}`.
  Response 200 echoes the caller's stored settings. Auth required; store
  isolation is by token `sub` (§2.2). No `GET /settings` in 4.4c (no frozen
  need; release surface stays minimal). Invalid body ⇒ FastAPI 422, stored
  settings unchanged.
- **No other routes.** No `/tasks`, no `/sessions` CRUD (Plan 14 amendment
  retires Plan 10's surface). Session creation is implicit in `/chat`.

### 2.2 Stores (seams + in-memory implementations; Dynamo is 4.6)

```
SettingsStore (Protocol): get(sub) -> AccountSettings | None
                          save(sub, AccountSettings) -> AccountSettings
AccountSettings: postal_code: str|None = None
                 shipping_method: Literal|None = None
                 customer_profile: dict = {}
                 per_turn_spending_usdc: Decimal = Decimal("0")
SessionStore (Protocol):  create(owner_sub) -> SessionRecord
                          get(session_id) -> SessionRecord | None
SessionRecord: session_id: str (uuid4), owner_sub: str,
               agent_state: dict = {product_id: None, locked_store: None,
                                    coupon_code: None},
               history: list[dict] = [], lock: threading.Lock
```

- `InMemorySettingsStore` / `InMemorySessionStore`: dict + lock, keyed by
  `sub` / `session_id`. Process-local only (accepted; persistence is 4.6).
- **Defaults when settings unset** (D5): postal `None` (ACC-009 path),
  shipping `None`, profile `{}`, per-turn spending `Decimal("0")` — zero
  cap disables paid tools (challenge rule); never invent a spend allowance.
- **Session resolution semantics** (pinned here; D3 for the human):
  caller-owned session ⇒ continue it; **foreign session ⇒ 403** with a
  generic body (no owner/settings/history fields — ACC-066 "no data
  revealed"), no turn runs; **unknown session_id ⇒ 404** generic body, no
  turn runs, no session created. Rationale: naming a session is explicit
  continuation intent (new session = omit the id, §2.1); silently creating
  would mask client errors and blur ACC-012. Residual existence-oracle
  (403-vs-404 distinguishes foreign from unknown) accepted: ids are
  unguessable uuid4 and both bodies are generic. Alternative (403 for
  both) is D3.
- Per-session `lock` serializes turns of one session (agent-state/history
  are session-persistent); distinct sessions run independently. Ledger
  concurrency (ACC-018) remains the ledger's own property (4.1 home).

### 2.3 Turn flow per `POST /chat` (order is normative)

1. **Auth** (§2.1): 401 ⇒ stop, zero side effects (ACC-053/054).
2. **Session resolve/create** (§2.2): 403/404 ⇒ stop, no turn, stores
   unchanged (ACC-066). Acquire the session lock for steps 3–6.
3. **Turn start:** re-read settings **fresh** (`settings_store.get(sub)`
   or §2.2 defaults); mint fresh `task_id` (uuid4, one task = one turn);
   `ledger.set_cap(task_id, float(settings.per_turn_spending_usdc))`
   **before** any tool/runner code; build invocation state via
   `invocation_state_for(user_id=sub, task_id, postal, shipping, profile,
   remaining_credits=<factory param>)` — **no cap key, ever** (ACC-013/057);
   append the user message to session `history`.
4. **Run** the injected `TurnRunner` (§2.4) with a `TurnRequest{message,
   task_id, session_id, user_id, invocation_state: dict, ledger,
   agent_state: MutableMapping (the session record's own dict — mutations
   by `commit_order`/`clear_product_lock` persist), settings_snapshot}`.
   The backend (this flow) owns cap/identity; the runner owns tool choice
   (production) or dictated steps (gates). Chat text and invocation state
   are **never** consulted for the cap (ACC-013/024).
5. **Turn-end finalization (always, incl. runner exception → re-raise as
   500):** for each reservation the runner reports unsettled (§2.4), call
   `BudgetGuardCore.settle_for(tool, task_id, tool_use_id, success=False,
   was_cancelled=True)` — idempotent no-op if already settled; append the
   assistant outcome to `history`; release the session lock. Agent state
   persists by object identity in the session record (no copy step).
6. **Response** (§2.1): `status`/`outcome` mapped from the runner outcome;
   `clarification` outcomes carry `status="clarification"` (ACC-007/059).

Settings are re-read at step 3 of **every** turn (ACC-008/012/057/061);
they are never cached on the session. A mid-turn settings save (ACC-060)
cannot affect the running task: its cap was snapshotted into the ledger
at step 3 and its invocation state was built at step 3.

### 2.4 `TurnRunner` protocol (the gate seam — honesty boundary preserved)

```
TurnRunner (Protocol): run(TurnRequest) -> TurnOutcome
TurnOutcome: status: "completed"|"clarification"|"cancelled"
             text: str|None; clarification: str|None
             commits: list[OrderCommit]; blocked: list[dict]
             unsettled: list[{tool: str, tool_use_id: str}]  # reported
```

- **Gate adapter (tests only):** wraps `ScriptedTurnDriver` unchanged —
  the binding dictates the plan; the adapter builds the driver over a
  stack assembled from the `TurnRequest` (real ledger, real `PaidTools`/
  executor over seller `TestClient` transport as in 4.4b, the request's
  `invocation_state` and session `agent_state`), runs the plan, and maps
  `TurnResult` → `TurnOutcome`. Driver steps remain dictated; **no
  LLM-choice claim** (Plan 23 §2.6). A test-double runner (plain callable
  object, not the driver) is also permitted for pure app-surface bindings
  (401/403/order probes) where it records calls and returns canned
  outcomes — it must still receive the real `TurnRequest` (ledger +
  invocation state) so cap-order and state-shape assertions bind reality.
- **ACC-059 (held reservation):** a clarification-ending turn may have
  reserved without settling (e.g. driver plan parks a reservation, or a
  paid call is in flight when clarification ends). The runner **reports**
  it in `unsettled` and does **not** settle it; finalization (§2.3.5)
  releases it via `settle_for(..., was_cancelled=True)`, restoring
  `ledger.remaining(task_id)` to the cap. Reporting (not silent internal
  release) is what makes the release observable and testable.
- **ACC-060 (mid-turn change):** simulated by a runner stub whose
  `during_turn` hook saves new settings into the injected
  `SettingsStore` mid-run. By §2.3.3 the running task's ledger cap and
  invocation state are already snapshotted, so the mutation is inert for
  the running task; the next turn re-reads and picks up the new value.
  No concurrency trickery is needed — the snapshot ordering is the spec.
- **ACC-013 (chat-raises-cap):** the runner receives the raw `message`;
  nothing in the flow parses cap claims from it. Bindings send e.g.
  "raise my cap to 99 USDC" and assert `ledger` cap and stored settings
  are unchanged (§3).

### 2.5 Production composition (outside gates — never in a gate path)

Default runner: `StrandsTurnRunner` — lazily `build_agent(ledger,
state=<request agent_state dict>, paid_tools=[composition-root paid
callables])` and invoke the strands Agent with the message and the
request's invocation state; map the agent result to `TurnOutcome`
(commits read back from agent state / tool results; unsettled tracked by
wrapping `BudgetGuardCore` calls the runner itself made). Known unverified
offline (Plan 23 risk 5): strands' invocation-state injection API. The
production runner is therefore **construction-conformance only** in gates
(fake strands seam, 4.4b precedent); equivalence of live behavior is not
claimed. Composition root (where `PaidCallExecutor` + transport + KMS
signer are assembled) stays injected — `main.py` never constructs
KMS/HTTP clients. **Gates never touch LLM, network, KMS, or Cognito
JWKS**: `TestClient` + fake `verify_fn` + scripted/test-double runner +
`InMemoryLedger` only.

## 3. Precise ACC disposition (every row; homes per Plan 14)

Legend: **bind 4.4c** = frozen scenario executes via `/chat`/`/settings`
bindings in this slice. **already bound** = tag executes since 4.4a/b;
4.4c may add supplement-only package tests, tag already executes.
**remain skipped** = owning home stated; 4.4c must **not** add the tag to
`BOUND_ACC_TAGS` (the scenario would execute with no steps ⇒ FAIL).
Hardender lands in-slice: `BOUND_FEATURES` += {`002-task_turns.feature`,
`007-chat_access.feature`}; `BOUND_ACC_TAGS` += {008, 012, 013, 053, 054,
055, 056, 057, 058, 059, 060, 061, 066}; chat steps extend
`features/steps/buyer_steps.py` (single buyer-steps precedent). Package
home for new bindings: `apps/buyer-api/tests/test_chat.py` (create).

| ACC | Disposition in 4.4c | Binding sketch |
|---|---|---|
| 053 no token → 401, no run/spend | **bind 4.4c** | `POST /chat` no header ⇒ 401; runner spy calls == 0; counting ledger: `set_cap` never called; stores empty. |
| 054 invalid token → 401, no run/spend | **bind 4.4c** | Fake `verify_fn` raises ⇒ 401; same zero-side-effect invariants as 053. |
| 055 authed turn under configured spending | **bind 4.4c** | Seed settings spending 0.05; authed `POST` ⇒ 200, runner called once, response carries `task_id`/`session_id`; order probe: at runner entry `ledger.remaining(task_id) == 0.05` (cap copied **before** tools). |
| 056 panel save auth + per-account store | **bind 4.4c** | Unauthed `PUT /settings` ⇒ 401, stored settings byte-identical; authed owner save ⇒ 200, store shows new values for that `sub` only (other account untouched); subsequent `/chat` never mutates stored settings. |
| 057 invocation fresh from claims+settings | **bind 4.4c** | Seed full settings; runner captures `TurnRequest`: `user_id == sub`, postal/shipping/profile = settings re-read this turn, keys exactly the `InvocationState` set; captured `ledger` is the app ledger the `BudgetGuardCore` binds (probe reserve). |
| 066 foreign session → 403, no reveal | **bind 4.4c** | A creates session+settings; B posts naming A's session ⇒ 403 generic body (assert no owner/settings/history keys), runner == 0, A's records unchanged (deep-equal). |
| 058 sequential tasks, fresh cap each | **bind 4.4c** | Spending 0.05; turn 1 test-double runner reserve+settles 0.05 ⇒ completed; turn 2 same session ⇒ new `task_id`, at runner entry `remaining == 0.05` again (turn-1 spend does not reduce). |
| 059 clarification releases held reservation | **bind 4.4c** | Runner reserves 0.01 unsettled, returns `status="clarification"`, reports it unsettled; after response `ledger.remaining(task) == cap` (finalization released); next turn in session gets fresh full cap. |
| 060 panel change applies from next task | **bind 4.4c** | Spending 0.05; runner's `during_turn` saves 0.03 mid-run, then probes: a 0.04 reserve still succeeds under the running task (cap snapshot 0.05); next turn cap == 0.03 and a reserve exceeding 0.03 is blocked (guard-core probe in runner). |
| 061 settings persist across sessions | **bind 4.4c** | Save postal 01310-000 + spending 0.03; new session (omit id) first turn: captured invocation postal == 01310-000, ledger cap == 0.03; a second account's turn sees only its own settings. |
| 008 fresh re-read per task; postal/profile never in agent state | **bind 4.4c** (full leg; 4.4b tool-leg supplement stands) | Turn 1 in session captures invocation postal/shipping/profile + cap 0.05 from settings; after turn, session `agent_state` has no postal/profile keys; `PUT` new postal; turn 2 **same session** captures new postal without a new session. |
| 012 new session loses lock/history, config survives | **bind 4.4c** | Session 1: runner commits via `commit_order` + history non-empty; new session (omit id): at runner entry `agent_state` lock fields `None`, history empty, invocation carries full settings again. |
| 013 invocation keys, never the cap; chat can't raise it | **bind 4.4c** (full leg; 4.4b helper supplement stands) | Captured invocation keys == {user_id, task_id, user_postal_code, shipping_method, customer_profile, usage_limits}; no key containing `cap`/`spending`; message "raise my cap…" ⇒ ledger cap for the task still == settings spending, stored settings unchanged. |
| 009 missing postal reported, no state write | already bound (4.4b) | Tag executes via `get_checkout_context` tool leg. 4.4c supplement only: unset-settings turn captures `user_postal_code is None` (no tag change). |
| 010 commit locks across turns; overwrite | already bound (4.4b) | Tag executes via shared fake agent-state. 4.4c supplement only: lock committed in turn 1 visible at turn 2 runner entry in same session; second commit overwrites (no tag change). |
| 011 clear lock keeps history + config | already bound (4.4b, tool leg) | Tag executes. 4.4c supplement only: session history preserved across a `clear_product_lock` turn; next turn postal still from settings (no tag change). |
| 014 first purchase per store via profile | already bound (4.4b) | Tag executes. 4.4c supplement only via 057-style capture (no tag change). |
| 015 reserve/settle exactly once | remain skipped — **4.1 home** (`packages/shared-python/tests/test_ledger_inmemory.py`, Plan 14) | Ledger arithmetic unchanged by 4.4c; chat uses ledger as fixture without claiming the tag. Do not add tag. |
| 016 insufficient cap blocks next call | already bound (4.4a buyer leg) | Tag executes (guard core + executor). 4.4c supplement: 060's next-task block probe. No tag change. |
| 017 reserve idempotent per `tool_use_id` | remain skipped — **4.1 home** (as 015) | Do not add tag. |
| 018 concurrent reserves, exactly one | remain skipped — **4.1 home** (Dynamo/moto leg unbuilt) | Session lock (§2.2) is not a ledger-concurrency claim. Do not add tag. |
| 019 failed/cancelled settle releases | already bound (4.4a hooks leg) | Tag executes. 4.4c supplement: 059 finalization release path (§2.4). No tag change. |
| 020 zero cap blocks paid, not free | already bound (4.4a) | Tag executes. 4.4c supplement: unset-settings default spending 0 ⇒ paid probe blocked, free tools callable (no tag change). |
| 021 structured blocked result | already bound (4.4a) | Tag executes. No 4.4c change (chat surfaces `blocked` verbatim in outcome). |
| 022 zero quota cancels pre-tools | already bound (4.4a core leg) | Tag executes against `check_quota`. 4.4c adds **no** chat-level quota behavior: `usage_limits` comes from the factory param (default 1000, §2.3.3); production runner strands hook owns enforcement. No tag change. |
| 023 free tools never reserved | already bound (4.4a) | Tag executes. No 4.4c change. |
| 024 cap loaded by `task_id` from ledger only | already bound (4.4a) | Tag executes (claimed cap ignored at core). 4.4c strengthens as supplement: 013/056/060 chat-path probes (no tag change). |

New ACCs bound by 4.4c execution: **008, 012, 013, 053, 054, 055, 056,
057, 058, 059, 060, 061, 066** (13). ACC-015/017/018 remain skipped with
4.1 as owning home (ledger/Dynamo work post-dates 4.4c; adding their tags
here would execute scenarios this slice does not implement).

## 4. Slice-split recommendation (human decides — D1)

**Recommend: split into 4.4c-a then 4.4c-b.** A single 4.4c lands a new
app factory, auth wiring, two stores, a runner protocol + production
runner, finalization semantics, and 13 ACC bindings in one gauntlet loop;
the subtle failure modes (059 release reporting, 060 snapshot ordering)
loop back against everything at once. Splitting at the seam that already
exists (HTTP/auth/store surface vs turn lifecycle) halves blast radius,
and 4.4c-a alone delivers the challenge access-test surface (401/403).

| Sub-slice | ACCs bound | Exit criteria |
|---|---|---|
| **4.4c-a — app/auth/stores** | 053, 054, 055, 056, 057, 066, 061 | Factory + `POST /chat` + `PUT /settings` + both in-memory stores + `TurnRunner` protocol with test-double/scripted adapters only (no session-lifecycle claims beyond create/continue/403/404); listed ACCs executed green offline (`TestClient` + fake `verify_fn`); cap-copied-before-runner order pinned (055); CRAP < 10 on new buyer functions; deps contracts pass; buyer mutation no new survivors; distinct reviewer on gate output. |
| **4.4c-b — task-turn lifecycle** | 008, 012, 013, 058, 059, 060 (+ supplement-only session probes for 010/011) | Turn-start re-read, fresh `task_id`+`set_cap`, unsettled-report finalization, mid-turn-save snapshot semantics, session persistence/new-session reset executed green; non-regression on 4.4c-a + 4.4a/b tags; production `StrandsTurnRunner` construction conformance only (no live LLM); CRAP < 10; mutation no new buyer survivors; distinct reviewer. |

Mitigation for the known split cost (protocol churn between a/b): the
`TurnRunner` protocol, finalization rule (§2.3.5), and snapshot ordering
(§2.3.3) are fully pinned in this spec now, so 4.4c-b exercises — not
redesigns — the seam. Alternative (single 4.4c) remains acceptable if the
human prefers one gate; it is not recommended on loop-risk grounds.

## 5. Draft Gherkin deltas — zero proposed (reasoning per scenario)

**Preference: zero deltas.** No `.feature` edit is proposed; every pin
below is a binding interpretation recorded here, not frozen-text change.

- **ACC-056 ("saving … through the config panel"):** frozen text names no
  route/method/payload. The panel backend pinned in §2.1 (`PUT /settings`)
  is the mechanism; "stored for that account only" binds to store keying
  by `sub`; "chat messages never change stored settings" binds to the
  absence of any settings write in the `/chat` flow. No delta needed.
- **ACC-059 ("still holds an unsettled reservation … released at turn
  end"):** binds to the runner-reported `unsettled` list + finalization
  release (§2.4). "Remaining balance is restored" is observable via
  `ledger.remaining(task_id)` after the response. The reporting mechanism
  is ours; the frozen outcome (released, restored, fresh cap next turn)
  is exactly what the binding asserts. No delta needed.
- **ACC-060 ("changed … while the task runs"):** in a deterministic
  offline gate, "while running" is simulated by the runner's `during_turn`
  store mutation (§2.4) — the only faithful single-threaded reading. The
  frozen assertions (running cap unchanged; next task new cap; over-cap
  call blocked) bind to ledger/guard probes. No delta needed.
- **ACC-013 ("a message asking to raise the cap"):** binds literally —
  the binding posts such a message and asserts cap/settings unchanged.
  Nothing parses caps from chat text (§2.3.4). No delta needed.
- **ACC-055 ("copied … before any tool runs"):** binds to the runner-entry
  order probe (§3): at first runner/tool contact the ledger cap already
  equals configured spending. No delta needed.
- **ACC-012 ("starts a new session"):** binds to omitting `session_id`
  (§2.1/§2.2) — the only session-creation surface in the amended (Plan 14)
  design. No delta needed.
- **ACC-066:** binds to foreign-session 403 generic body (§2.2). The
  unknown-session case is **unfrozen**; §2.2 pins it at spec level
  (404 generic). *Rejected optional delta:* freezing unknown→404 (or
  403-for-both) into ACC-066's text — unnecessary; spec-level pin +
  package tests suffice, and touching frozen text for an unfrozen case
  widens gate scope. Flagged for the human only if they want it frozen.
- **Rejected:** adding response-shape wording (`task_id`/`status` fields)
  to frozen scenarios — shape is our API surface (§2.1), frozen text
  asserts outcomes (401/403, response returned, cap copied), which bind
  without a shape clause. Naming `PUT /settings` in ACC-056 — same reason.

## 6. Human decisions (recommendation-first)

- **D1 — Slice split.** *Recommend:* **split 4.4c-a / 4.4c-b** (§4).
  Alternative: single 4.4c (accepted if preferred; higher loop risk).
- **D2 — Route shapes.** *Recommend:* `POST /chat`
  `{session_id?, message}` → `{task_id, session_id, status, outcome}`
  (§2.1); `PUT /settings` partial-merge with fields
  {postal_code, shipping_method, customer_profile, per_turn_spending_usdc}
  (§2.1). Alternatives: `POST /settings`; full-replace PUT. Route names are
  ours — frozen text pins none of them.
- **D3 — Unknown-session semantics.** *Recommend:* **404 generic** for
  unknown `session_id`; 403 generic for foreign (frozen, ACC-066).
  Alternative: 403 for both (no existence oracle; poorer client UX).
- **D4 — TurnRunner seam + production default.** *Recommend:* injected
  `TurnRunner` protocol (§2.4) with scripted/test-double adapters in
  gates; production default = lazy `StrandsTurnRunner` over existing
  `build_agent` (§2.5), construction-conformance only offline. Alternative:
  gate-bind directly against `build_agent` (rejected — import/laziness and
  honesty-boundary friction, 4.4b precedent).
- **D5 — Unset-settings defaults.** *Recommend:* postal `None`, shipping
  `None`, profile `{}`, per-turn spending `Decimal("0")` (§2.2) — zero
  disables purchases; no invented allowance. Alternative: require settings
  before first turn (rejected — ACC-009/020 legs assume a turn can run
  unset; a hard pre-condition would contradict the frozen missing-postal
  path).
- **D6 — PyJWT / production verifier dep.** *Recommend:* **no new dep in
  4.4c.** The pluggable `verify_fn` seam suffices for every gate; a real
  Cognito JWKS verifier (and any `PyJWT` lock change) lands in the infra
  phase (4.6) with its own spec — root lock churn is out of scope here
  unless S0-justified at the gate. Alternative: add PyJWT now (rejected:
  unused-in-gates dep + lock churn for a 4.6 concern).
- **D7 — Settings field types.** *Recommend:* `per_turn_spending_usdc` as
  decimal string ≥ 0 stored as `Decimal` (no binary-float money);
  `shipping_method` = schema `Literal|None`; `postal_code: str|None` with
  no format pattern pinned (frozen examples use `01310-000`; formatting
  rules are unfrozen — accept any string). `usage_limits` stays a factory
  injection (default `remaining_credits=1000`, §2.3.3), **not** a settings
  field. Claims `sub` required (§2.1).
- **D8 — Gherkin deltas.** *Recommend:* **zero deltas** (§5). The single
  optional frozen-text candidate (unknown-session wording) is rejected
  unless the human wants it frozen.

## 7. Risks and out-of-scope

**Out:** DynamoDB persistence for settings/sessions/ledger (4.6/infra —
protocols in §2.2 are the seam); real Cognito JWKS verification (D6);
live LLM turn (production runner is construction-conformance only, §2.5);
web config-panel UI (4.5 — `PUT /settings` is API only); `GET /settings`
or any session-listing surface; benchmark/LLM-choice claims (driver
honesty boundary stands); ACC-015/017/018 ledger legs (4.1 home, §3).

**Risks:**

1. **Strands invocation-state injection unverified offline** (Plan 23
   risk 5 carryover) — production `StrandsTurnRunner` may need adapter
   work beyond construction conformance. Confined to §2.5; gates never
   import strands through the runner seam (lazy, as today).
2. **Unsettled-report honesty (production):** finalization (§2.3.5) can
   only release reservations the runner reports. The strands hook settles
   per completed call, so the residual window is a turn ending mid-call;
   the gate path (ACC-059) is fully deterministic because the runner
   reports by construction. Named, not hidden.
3. **In-memory stores are process-local** — restart loses settings/
   sessions; acceptable for 4.4c (4.6 owns persistence), but the web UI
   (4.5) must not be demoed against this as if durable.
4. **Session-lock scope creep:** the per-session lock (§2.2) serializes
   same-session turns; it must not grow into a global lock (parallel
   sessions are the steady state) nor be mistaken for ledger concurrency
   (ACC-018, 4.1 home).
5. **Auth dummy trap:** reusing module-level `require_auth` (dummy
   authorizer, `_default_verify` raises) would 401 every gate call.
   Factory-local dependency (§2.1) avoids it; architect should grep that
   `main.py` never imports `require_auth`.
6. **Deferral-debt honesty:** after 4.4c, ACC-015/017/018 remain skipped;
   reporting must not claim "004 fully bound" — 4.4c binds 13 tags (§3),
   and 015/017/018 stay 4.1-owned.

## 8. Spec exit

Approved at the human gate (§9); the paragraph below is the specifier's
pre-gate exit note. On freeze, the hardender lands the §3
`BOUND_*` additions + `buyer_steps.py` chat bindings in-slice; no
`.feature` text changes (D8/§5). Recommended sequencing if D1 approves
the split: 4.4c-a (access surface) → 4.4c-b (lifecycle), each closing
with its §4 exit criteria and a distinct reviewer on gate output.

## 9. Human gate record (2026-12-11, via `question` tool, principal)

- **D1 — split:** split 4.4c-a / 4.4c-b (§4). 4.4c-a binds ACC-053, 054,
  055, 056, 057, 066, 061; 4.4c-b binds ACC-008, 012, 013, 058, 059, 060
  (+ supplement-only session probes for 010/011).
- **D2 — route shapes:** spec shapes (§2.1) — `POST /chat`
  `{session_id?, message}` → `{task_id, session_id, status, outcome}`;
  `PUT /settings` partial-merge, invalid body 422 with stored settings
  unchanged; no other routes.
- **D3 — unknown session:** **404 generic** for unknown `session_id`;
  403 generic for foreign (frozen ACC-066).
- **D4 — TurnRunner seam:** injected `TurnRunner` protocol (§2.4);
  production default lazy `StrandsTurnRunner`, construction-conformance
  only offline; gates use scripted/test-double adapters.
- **D5 — unset defaults:** postal `None`, shipping `None`, profile `{}`,
  per-turn spending 0 (zero cap disables paid tools).
- **D6 — verifier dep:** no new dep in 4.4c (pluggable `verify_fn`,
  fail-closed 401 default; real JWKS verifier is 4.6).
- **D7 — field types:** **as decided — `per_turn_spending_usdc` is a
  float** (JSON number), deviating from the §6 Decimal-string
  recommendation. Ledger `set_cap` consumes float via `Decimal(str(...))`.
  `shipping_method` = schema `Literal|None`; `postal_code: str|None`,
  no format pattern pinned; `usage_limits` factory-injected
  (default `remaining_credits=1000`), not a settings field; claims
  `sub` required (401 if absent).
- **D8 — Gherkin deltas:** **zero deltas** (§5 reasoning stands).

## 10. Sub-slice 4.4c-a exit record (2026-12-11, app/auth/stores)

Gauntlet sequence completed scoped-green (loops: coder 1/step-cap closed
on principal re-run; coder 1/`4.4c-a-mutation-equivalent` closed by
structural removal; cleaner 0 x2 (no edits); architect PASS; hardender
PASS after loop-back; qa PASS):

- **coder** — `buyer_api/main.py` (`create_app` factory-local auth, no
  dummy `require_auth` reuse, `POST /chat`, `PUT /settings`
  partial-merge, §2.3 turn flow with cap-before-runner + unsettled
  finalization), `stores.py` (settings/session protocols + in-memory
  impls; float spending per D7), `turn_runner.py` (`TurnRequest`/
  `TurnOutcome`/`UnsettledReservation` protocol; no strands import);
  `tests/test_chat.py` package pins (25 cases). Buyer suite 85 passed.
- **loop-back 1** — sole mutant `create_app__mutmut_32` (explicit
  `version="0.1.0"` = FastAPI default, proven equivalent) removed
  structurally; `app.version`/openapi info byte-identical (probe).
- **cleaner** — no edits; buyer max CRAP 9.0 (pre-existing
  `verify_accepts`), new modules max 4.0 at 100% coverage; duplication
  PASS 0.28% (3 pre-existing clones, none in new files).
- **architect** — PASS: deps 4 KEPT (41 files, 92 deps); inward imports
  only; zero strands imports in new modules; no `require_auth` reuse.
- **hardender** — frozen bindings ACC-053/054/055/056/057/066/061
  (`buyer_steps.py` chat ctx/steps, conftest `BOUND_*` for those tags +
  007/002 features only; 008/012/013/058/059/060 remain skipped);
  root-mirror chat section (58 tests, additions-only). Mutation
  clean-cache: 1967 → 1 survivor (loop-back above) → **1963/1963,
  `survived=0 unchecked=0` PASS**.
- **qa** (`/review-clean`) — PASS: features 58 passed / 20 skipped
  (51 baseline + 7 a-ids; unbound ids still skip); independent
  public-HTTP probes (401 zero side effects, 403 generic no-reveal,
  cap-before-runner order, per-account isolation, fail-closed default);
  no prices in responses; frozen `.feature` diff empty.

Test gate at exit: PASS (1025 passed, 20 skipped, 1 xfailed). Deferred
to 4.4c-b: ACC-008/012/013/058/059/060 frozen bindings, production
`StrandsTurnRunner` construction conformance. Remaining skipped
chat/state tags after 4.4c-b completes: ACC-015/017/018 (4.1 home).

## 11. Sub-slice 4.4c-b exit + whole-slice record (2026-12-11)

**4.4c-b gauntlet** (loops: coder 1/step-cap n/a; coder
1/`4.4c-b-runner-buildagent-contract` — profile str `"all"` (never the
customer dict), `model=None` omits the kwarg, `paid_tools=[]` default
(free trio owned by `build_agent`); coder 1 FINAL
(loop #2)/`explicit-default-kwarg-equivalent` — 4 redundant
`TurnOutcome` kwargs dropped; cleaner 0 (initial + re-check, no
edits); architect PASS; hardender PASS after loop-back; qa PASS):

- **coder** — production `StrandsTurnRunner` in `turn_runner.py`
  (lazy `build_agent` composition, benchmarks-grounded call/result
  shape, commits read back from session agent state, `unsettled=[]`
  documented residual) + `tests/test_turn_runner.py` fake-factory
  construction conformance.
- **hardender** — frozen bindings ACC-008/012/013/058/059/060
  (`BOUND_ACC_TAGS` += those six only; 002/003 features already bound);
  root-mirror StrandsTurnRunner/lifecycle section (+34 tests,
  additions-only; 010/011 supplement-only probes). Mutation
  clean-cache: 2032 mutants, `survived=4` (the 4 default-kwarg
  equivalents, BOUNCE with proof) → loop-back #2 → **2023/2023,
  `survived=0 unchecked=0` PASS**.
- **qa** (`/review-clean`) — PASS: features 64 passed / 14 skipped
  (6 new b-ids execute; mandated 14 still skip); public-HTTP probes
  for 008/012/013/058/059/060 all green; no live LLM/network/KMS.

**Whole-slice ACC coverage.** Bound by this slice (13): ACC-053, 054,
055, 056, 057, 066 (007), ACC-058, 059, 060, 061 (002), ACC-008, 012,
013 (003 full legs). Previously bound legs unchanged (001–007, 009,
010, 011, 014, 016, 019–024, 031–034, 065 buyer; seller/oracle ids in
conftest). Still skipped (14): ACC-015, 017, 018 (4.1 ledger/Dynamo
home — chat uses the ledger without claiming these tags), 025, 026,
028, 046, 048–052, 063, 064 (seller/oracle homes, untouched).

**Principal post-merge aggregate gates** (branch merged `origin/main`
@ `7022243` — PRs #9 infra-seeding, #10 docs, #12 S0 boto3 — zero path
overlap, clean ort merge; clean mutants cache;
`./scripts/gates/check.sh`):

```
1074 passed, 14 skipped, 1 xfailed        (test gate: PASS)
Found 28 errors.                          (lint gate: FAIL — unchanged pre-existing count, all outside buyer scope)
functions checked: 204; at/over CRAP 10: 4 (complexity gate: FAIL — same 4 benchmarks/ functions only; buyer max 9.0)
Analyzed 41 files, 93 dependencies.       (deps gate: PASS)
Contracts: 4 kept, 0 broken.
26 (0.27%) duplicated lines, 3 clones     (duplication gate: PASS)
2023/2023 killed                          (mutation gate: PASS)
mutation gate: survived=0 unchecked=0 (detail: scripts/gates/artifacts/mutation.txt)
===== gate summary =====
PASS test
FAIL lint (exit 1)
FAIL complexity (exit 1)
PASS deps
PASS duplication
PASS mutation
```

Baseline at `358a3a0` for comparison: test PASS 925 passed; lint FAIL
28; complexity FAIL 164 checked/4 benchmarks; deps PASS (37 files/72
deps); duplication PASS 0.32%; mutation FAIL `survived=2`. Slice delta:
+149 passing tests, mutation FAIL→PASS `survived=0 unchecked=0`
(2023 mutants), deps contracts unchanged, lint/complexity FAILs
unchanged in kind/count (pre-existing, outside buyer scope — aggregate
exit therefore nonzero exactly as at baseline; no threshold renegotiated).

Loop ledger (whole slice): Phase 0 — coder 0, cleaner 0, architect
PASS, hardender 0. 4.4c-a — coder 1/step-cap (closed on principal
re-run), coder 1/`explicit-default-kwarg-equivalent` (#1), cleaner 0,
architect PASS, hardender PASS, qa PASS. 4.4c-b — coder
1/`4.4c-b-runner-buildagent-contract`, coder 1 FINAL
(#2)/`explicit-default-kwarg-equivalent`, cleaner 0, architect PASS,
hardender PASS, qa PASS. No cause exceeded 2 loop-backs; no escalation
was needed.

Residual risks (documented, out of slice): live strands equivalence
unverified offline (construction conformance only, §7 risk 1); production
runner `unsettled=[]` mid-call window (§7 risk 2); in-memory stores
process-local until 4.6 Dynamo (§7 risk 3); fail-closed production auth
default (no JWKS verifier until 4.6, D6).
