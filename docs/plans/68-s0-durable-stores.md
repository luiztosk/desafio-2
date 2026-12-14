# 68 — S0 durable stores: precise implementation spec (session store + async task-record claim layer)

> **Status: SPEC-ONLY. No code in this document. This is the S0
> prerequisite slice under Plan 63 option A (as amended by Plan 67
> §12): durable stores only — no queue, no worker, no poll
> endpoints yet (those are Plan 63 S1/S2/S3). Proposed Gherkin ids
> (§9) are PROPOSED only and require human freeze before any coder
> writes `features/**` (ADR 0005 item 3).**
> **Recommendation (one line): two sequential slices — S0a
> `DynamoSessionStore` over the existing `task-ledger` table
> (snapshot/CAS protocol evolution, sync `/chat` externally
> unchanged) then S0b a store-layer `TaskStore` (`sk=TASK` record +
> claim-once conditional transitions, unused by any route until
> S1) — zero new tables, zero new IAM grants, zero new env vars,
> settings store already durable since PR #83 and explicitly out
> of re-implementation scope.**
> Authority: `AGENTS.md`, ADR 0005, `docs/plans/63-async-chat-turns.md`
> (§6.1 task record, §6.3 claim-once, §6.4 S0 prerequisite, §7 S0
> test row, §11 ACC proposals, §12 slice split),
> `docs/plans/67-ws-streaming-research.md` §12 (human gate record,
> PR #89 merged), `docs/plans/52-lambda-hosting-variant.md` §13.7 /
> R3 (env-split hazard), `docs/plans/62-config-load-investigation.md`
> §6 (settings Dynamo precedent, PR #83). Evidence re-checked
> 2026-12-14 in this worktree; anchors inline.

## 0. Human gate record (confirmed — this spec freezes under it)

Plan 67 §12 (human answers 2026-12-14, PR #89 merged; coordinator
confirmed): **Q1 yes** — Plan 63 option A backbone (202 +
SQS-FIFO worker + poll, claim-once) approved, SQS/WS SCP check
discharged, option C named fallback only on contradictory
deploy-time evidence. **Q2 = A2 adopted now** (WS push joins the
program in-program) **with Plan 63 additive phase-1 retained**
(additive `/chat/tasks` + poll, sync `POST /chat` untouched in
phase 1, WS frame schema pinned in its slice spec). **Q3–Q8 yes**
per Plan 63 §10 recommendations: S0 durable sessions+settings
before async execution; claim-once (crashed task = `failed` with
partial spend surfaced, never auto-retried); FIFO; worker pins
600s/660s + 240s in-worker deadline as starting values; failed
TRACE records written; reload-abandons-pending v1 posture.
**Q9** (Plan 67 §7) = A2 now. **Q10** worker-owned pt-BR progress
copy yes; **Q11** connections storage decided in S5a (dedicated
table lean); **Q12** terminal pointer + poll fetch yes.

Consequence for S0 (unchanged scope, stated so no slice drifts):
durable session/task stores are the prerequisite under A2 exactly
as under A — the worker (however progress is pushed) still cannot
share memory with the API (Plan 63 §2 consequence 2). Q10–Q12
exact literals (copy strings, frame schema, connections-table
choice) freeze in their own S5a/S5b/S5c specs, **not here**; this
spec freezes only store schemas/protocols S1/S3/S5 build on.

## 1. Verified current state (anchors re-checked 2026-12-14)

| Piece | State today | Anchor |
|---|---|---|
| Settings store — **already durable, not S0 work** | `DynamoSettingsStore` over RETAIN `user-settings` (pk `user_id`=`sub`), consistent read, full-replace put, `Decimal(str(float))` cap, `_to/_from_dynamo_numbers` profile conversion. Resolution rides the shared `LEDGER_BACKEND` switch (5-branch precedence). Shipped PR #83 (Plan 62 §6). Plan 63 §6.4's "include `DynamoSettingsStore` in S0" recommendation is **discharged history**, not remaining work. | `stores.py:34-125`, `main.py:384-404`, PR #83 |
| Session store — **the remaining in-memory store** | `InMemorySessionStore` only (dict+lock). Protocol = `create(owner_sub)`, `get(session_id)` returning the **live** `SessionRecord` object. No Dynamo implementation, no `save`, no version. | `stores.py:128-174` |
| `SessionRecord` | `{owner_sub, session_id=uuid4, agent_state={product_id, locked_store, coupon_code}=all None, history=[], lock=threading.Lock}`. `agent_state` persistence today relies purely on object identity/stable dict (docstring says so). | `stores.py:128-148` |
| `agent_state` writers/readers | Written **only** by `commit_order`/`clear_product_lock` tools via `tool_context.agent.state.set(...)` — all three trio keys, values `str\|None`. Read back by `_commits_from_agent_state` in the same turn. Nothing else in `apps/**` writes agent_state keys (grep-verified). It is **not** Strands message history, not tool-call state, not invocation state: a fresh `Agent` is built per turn (`state=request.agent_state`), called once with the single user message. | `tools.py:55-82`, `turn_runner.py:103-120,166-191`, `agent.py:114-120` |
| `history` | `list[dict]`; appended `{role:user, content}` **before** the runner and `{role, content, status, clarification}` after successful finalize. Never read by the runner, never exposed over HTTP. On runner exception the user append (and any pre-crash `agent_state` mutations) **persist today** via object identity — pinned by `test_chat_runner_exception_500_and_lock_released` (history `[user, user, assistant]`). | `main.py:463,494-501`, `test_chat.py:630-653` |
| Session resolution | `_resolve_session`: absent id → `create`; unknown → generic 404; foreign owner → generic 403 (ACC-066). Caller then holds `record.lock` for the whole turn. | `main.py:175-194,450-451` |
| Settings snapshot + `invocation_state` | Per turn: fresh settings copy (`_settings_snapshot`, profile shallow-copied) → `ledger.set_cap` → `invocation_state_for(...)` = `{user_id, task_id, user_postal_code, shipping_method, customer_profile, usage_limits:{remaining_credits}}` — **never the cap**. Stored nowhere today. | `main.py:197-211,452-462`, `agent.py:123-138` |
| Ledger / TRACE items (precedent table) | `task-ledger` (pk `TASK#<id>`, sk `LEDGER`/`TRACE`): conditional single-item `UpdateItem`s, `ConditionalCheckFailedException` detection via `botocore.exceptions.ClientError` code check, 3-attempt CAS loops, `ConsistentRead=True` decision reads. TRACE stays metadata-only; no message text. | `dynamo_ledger.py:44-175`, `traces.py:169-207`, Plan 59 |
| Infra today | `task-ledger`: pk/sk STRING, PAY_PER_REQUEST, RETAIN, AWS-managed encryption, **no TTL, no GSIs** (`main.ts:25-32`). `user-settings`: pk `user_id` (`main.ts:33-39`). Both buyer stacks already `grantReadWriteData` on **both** tables + pin `LEDGER_BACKEND=dynamo` + both table-name envs. Local Dynamo init creates both. | `buyer-lambda.ts:52-58,91-93`, `buyer-api.ts:55-57,77-83`, `infra/local/init.cjs:30-41` |
| Composition resolvers | `_ledger_backend` (unset/empty→`memory`, else pinned `ValueError`), `_resolve_ledger_and_table` (shared Table object reused by traces), `_resolve_settings_store` (injected store → injected settings_table → injected ledger ⇒ memory → backend switch). Sessions resolve to `InMemorySessionStore()` unconditionally. | `main.py:305-438` |
| Test identity assumptions | Unit tests assert live-object identity: `request.agent_state is record.agent_state` (`test_chat.py:575,593`; root mirror `tests/test_buyer_hardening.py:2976,3152,3169`) and read `record.history` off a previously fetched record (`test_chat.py:596-602`). No `features/steps/**` code touches `.history`/`agent_state` (grep-verified) — frozen acceptance is HTTP-level and unaffected by store-internal snapshot semantics. | cited lines |

## 2. Decisions (summary; normative detail in §3–§6)

| # | Decision | Rationale in one line |
|---|---|---|
| D1 | Session + task items live on **`task-ledger`** (`pk=SESSION#…/TASK#…`), **no new table** | Point get/put/update only; table already RW-granted on both stacks; established multi-`sk`-kind pattern (LEDGER/TRACE). A new table buys nothing at fellow scale and costs CDK+grants+local-init delta. |
| D2 | Settings store is **not** re-implemented; S0 only pins snapshot carriage (§5) | `DynamoSettingsStore` shipped PR #83; Plan 63 Q3's settings half is discharged. |
| D3 | Session protocol evolves to **snapshot semantics + CAS `save`** in **both** implementations (no live-object returns) | A Dynamo store cannot return a live-persisted object; asymmetric test semantics would hide exactly the conflicts S0 exists to prove. Identity-assertion unit tests are adapted (§7), frozen features untouched. |
| D4 | One `SESSION` item per session, `history` embedded, with a **350,000-char serialized size guard** (§3.4); per-turn `HIST#` items deferred | Matches Plan 63 §6.4 sketch + R5 (MVP far below 400KB); guard converts a silent Dynamo `ValidationException` cliff into a typed, tested failure with a named follow-up trigger. |
| D5 | `schema_version: 1` (Number) on SESSION and TASK items | Cheap forward-compat pin now; readers tolerate absent (=1), reject >1 generically (§3.5/§4.3). |
| D6 | TASK `status` enum = `queued\|running\|completed\|failed` — **`blocked` is an outcome field, not a task status** | Plan 63 §6.1 normative sketch has no blocked task state and no transition producer exists (deadline/tool blocks surface inside the outcome's `blocked` list, Plan 63 §6.3/Q6). Inventing an unowned state was rejected; flagged as freeze question G1 (§10) since the S0 brief listed it. |
| D7 | Claim token = the `started_at` value written by the winning claim | Makes complete/fail-from-running conditional on still being *the* claimant (Plan 63 §6.3 step 5 discard path) with zero extra fields. |
| D8 | **No new env var**: sessions/tasks ride the existing `LEDGER_BACKEND` switch + shared resolved Table | One switch keeps ledger/settings/sessions/traces coherent (Plan 62 §6.3 precedent); a split switch recreates the Plan 52 R3 env-split hazard it fixes. |
| D9 | **No backfill, no dual-read** | Today's prod sessions are per-env memory anyway (Lambda) / per-task memory (Fargate); there is no durable corpus to migrate. Cutover loses pre-deploy sessions exactly as an env recycle does today (§6). |
| D10 | Sync conflict outcome: **reload-retry once, then generic 500**; runner-exception path saves best-effort once (§3.6) | Detection without silent loss (Plan 63 §6.4), while preserving today's exception-path history semantics (`test_chat.py:648-653`). |
| D11 | TASK record carries **both** `invocation_state` and `settings_snapshot` verbatim (duplication intentional) | Each S3 consumer reads its own field; no reconstruction logic to mutate or drift. Fields are small plain dicts. |

## 3. S0a — Durable session store

### 3.1 Item schema (`task-ledger`, `pk=SESSION#<session_id>`, `sk=SESSION`)

| Field | Type | Notes |
|---|---|---|
| `pk`, `sk` | String (keys) | `SESSION#<uuid>`, literal `SESSION`. |
| `schema_version` | Number | `1` at create (D5). |
| `session_id` | String | Redundant with `pk` by design (TRACE precedent stores `task_id`). |
| `owner_sub` | String | Token `sub`; ownership check stays in `_resolve_session` (403/404 semantics unchanged). |
| `agent_state` | Map | Exact session dict; prod shape is the trio `{product_id, locked_store, coupon_code}` each `String\|NULL`. Missing keys on read → trio defaults filled (`None`). |
| `history` | List of Maps | Entries verbatim: user `{role, content}`; assistant `{role, content, status, clarification}` (`clarification` may be NULL). Numbers inside converted via the existing `_to/_from_dynamo_numbers` helpers (`traces.py:106-127`, already imported by `stores.py`). |
| `version` | Number | CAS counter, `0` at create, `+1` per successful `save`. Read back as `int(...)` explicitly — never via `_from_dynamo_numbers` (which would yield `float`). |
| `created_at`, `updated_at` | String | ISO-8601 UTC (`datetime.now(UTC).isoformat()`, traces precedent). `updated_at` rewritten on every `save`. |

No TTL attribute in v1 (Plan 63 §6.1/R5 posture; retention is a
future decision, recorded — enabling TTL later is additive).

### 3.2 Protocol evolution (`stores.py`)

`SessionRecord` gains three defaulted fields (appended after
`lock` so existing positional/keyword constructions keep working):
`version: int = 0`, `created_at: str = ""`, `updated_at: str = ""`.

`SessionStore` protocol gains one method; `create`/`get` signatures
unchanged:

```python
def save(self, record: SessionRecord) -> SessionRecord:
    """CAS-persist record iff record.version is still current.

    Returns the stored copy with version incremented. Raises
    SessionVersionConflict on version mismatch (incl. missing item).
    Dynamo impl additionally raises SessionItemTooLarge pre-write (§3.4).
    """
```

New exceptions in `stores.py`: `SessionVersionConflict`,
`SessionItemTooLarge` (both plain `Exception` subclasses; messages
internal English, no user text).

**Snapshot semantics (both implementations, D3):** `create` and
`get` return detached copies; mutating a returned record changes
nothing until `save`. Copies are built field-by-field with
`copy.deepcopy` on `agent_state`/`history` only — never
`deepcopy(record)` (a `threading.Lock` cannot be deep-copied).
`lock` on a Dynamo-returned record is a fresh `threading.Lock`
placeholder: kept so `SessionRecord`'s type/shape is unchanged,
documented in-code as **not** a cross-env synchronization
primitive (version CAS + FIFO are; Plan 63 §6.4). The in-memory
store's per-session `with record.lock` in `main` becomes
necessarily advisory under Dynamo — correctness rests on CAS.

### 3.3 `DynamoSessionStore` (in `stores.py`, structural Table seam)

Module-level `botocore.exceptions.ClientError` import following the
`dynamo_ledger.py:20` precedent (load-bearing: conditional-write
detection needs the typed exception; importing it constructs no
resource/client — `test_main_and_turn_runner_import_without_strands`
style import test extended to assert no boto3 resource construction
on import of `buyer_api.stores`).

- `create(owner_sub)`: build record (trio defaults, `version=0`,
  timestamps now), `put_item` with
  `ConditionExpression="attribute_not_exists(pk)"`. On conditional
  failure regenerate the uuid and retry, max 3 attempts (ledger
  3-attempt precedent), then `RuntimeError("session create contention")`.
- `get(session_id)`: `get_item(Key={pk, sk}, ConsistentRead=True)`;
  missing → `None`; partial item → defaults per §3.1 (settings
  `_settings_from_item` precedent, `stores.py:75-87`).
- `save(record)`: size guard (§3.4) → `update_item`:
  `UpdateExpression="SET agent_state = :as, history = :hist, version = :newv, updated_at = :ts"`,
  `ConditionExpression="version = :oldv"`,
  values `:newv=Decimal(record.version + 1)`, `:oldv=Decimal(record.version)`,
  `:as/:hist` via `_to_dynamo_numbers(copy.deepcopy(...))`.
  `ConditionalCheckFailedException` → `SessionVersionConflict`;
  any other `ClientError` propagates (callers map generically).
  Returns a fresh detached copy at the new version.
- `InMemorySessionStore.save`: under the store lock, compare
  `record.version` to the stored copy's version; mismatch →
  `SessionVersionConflict`; store a detached copy with
  `version + 1` and fresh `updated_at`; return a detached copy.

### 3.4 Size guard (D4)

Before any Dynamo `save` (create never triggers — empty history),
serialize the candidate item fragment with `json.dumps(...,
default=str)`; if length > `SESSION_ITEM_SIZE_GUARD_CHARS =
350_000` raise `SessionItemTooLarge` **before** any write. The
constant is a named module-level pin in `stores.py` (rationale:
Dynamo 400KB item ceiling minus encoding overhead; char count is a
conservative proxy, deliberately under the ceiling). In-memory
store applies no guard (no physical ceiling — documented parity
exemption; the guard case is tested against the Dynamo impl only).
Trigger recorded: first production guard hit ⇒ follow-up slice
moving history to per-turn `HIST#<seq>` items (sketch in §10/G2);
until then sync turns fail generically (§3.6) rather than corrupt.

### 3.5 `schema_version` reading

Absent → treated as `1` (only same-deploy writers exist).
`> 1` is unsupported: `get` raises `ValueError("unsupported
session schema_version")` (internal-only message; callers map to
generic 500 — sync route pinned in §7, trace-read precedent
`main.py:571-578`).

### 3.6 Composition + sync save-points (`main.py`)

`_resolve_session_store(session_store, *, ledger, table, environ)`
mirroring `_resolve_trace_store`/`_resolve_settings_store`
precedence exactly:

1. injected `session_store` wins;
2. injected `ledger` (test precedent) → `InMemorySessionStore`;
3. backend `memory` → `InMemorySessionStore`;
4. backend `dynamo` → `DynamoSessionStore(table)` reusing the
   **already-resolved** shared `task-ledger` Table object — no
   second `resource.Table(...)` call (pinned by test: factory
   Table lookups stay `["task-ledger", ...]` with no duplicate
   `task-ledger` entry beyond today's settings/ledger behavior).

No new `create_app` parameter (the injected `dynamo_client` +
resolved-table path already covers tests; settings needed
`settings_table` only because its table differs).

Save-points in `POST /chat` (externally identical request/response;
only persistence mechanics change):

1. User history append happens on the snapshot copy as today.
2. **Runner exception:** best-effort single `save(record)` before
   re-raising (preserves today's persisted user-append +
   pre-crash `agent_state` mutations, `test_chat.py:648-653`);
   `SessionVersionConflict`/any store fault on this path is
   swallowed with one generic log line (no ids/subs), original
   exception propagates as today's 500. Lock release via `with`
   unchanged.
3. **Success finalize:** after today's trace attempt (order:
   release unsettled → TRACE swallow → assistant append), call
   `save(record)`.
   - `SessionVersionConflict` → reload fresh record; build retry
     copy = fresh with `agent_state` replaced wholesale by this
     turn's trio dict and `history = fresh.history + [this turn's
     user entry, this turn's assistant entry]` (append-after by
     save time; deterministic under the pathological race, pinned
     semantics); `save` once more.
   - Second conflict, `SessionItemTooLarge`, or unsupported-schema
     `ValueError` → generic 500 (`HTTPException` detail
     `"Session unavailable"`), generic log. The turn's paid
     settles are already in the ledger — this failure mode is
     surfaced honestly in §10 risks, not hidden behind a 200.
   - On success the response is today's `_chat_response` verbatim.

`_resolve_session` 403/404/owner semantics byte-unchanged
(ACC-066 legs stay green untouched).

## 4. S0b — Async task record + claim layer (store only, no routes)

New module `apps/buyer_api/tasks.py` mirroring `traces.py` structure
(protocol + in-memory + Dynamo over a structural Table seam; lazy/no
resource construction at import). **No endpoint, no queue, no worker
handler, no TRACE writes in S0b** — S1 wires routes, S3 wires the
worker. `_resolve_task_store` in `main.py` mirroring
`_resolve_trace_store` (injected store → injected ledger ⇒ memory →
backend; dynamo reuses the shared resolved Table) lands in S0b for
S1 to consume; `create_app` resolves but does not yet expose it.

### 4.1 Item schema (`task-ledger`, `pk=TASK#<task_id>`, `sk=TASK`)

Same partition as LEDGER/TRACE items for the task (Plan 63 §6.1);
point access only — no query/scan/GSI anywhere in S0/S1 (a future
"my recent tasks" list, Plan 67 Q8 follow-up, would add its own
access design then).

| Field | Type | Present when |
|---|---|---|
| `pk`, `sk` | String keys | always |
| `schema_version` | Number `1` | always (D5) |
| `task_id`, `user_id` (token `sub`), `session_id` | String | always |
| `status` | String ∈ `queued\|running\|completed\|failed` (D6) | always |
| `created_at`, `updated_at` | String ISO-8601 UTC | always; `updated_at` rewritten per transition |
| `started_at` | String ISO | from claim onward; doubles as claim token (D7) |
| `finished_at` | String ISO | terminal only |
| `cap_usdc` | Number `Decimal(str(float))` | always (ledger boundary precedent) |
| `message` | String | always — user text, owner-readable via S1 poll **only**; never copied to TRACE (Plan 59 metadata-only posture unchanged) |
| `invocation_state` | Map | always; exact `invocation_state_for(...)` output (§5) |
| `settings_snapshot` | Map `{postal_code, shipping_method, customer_profile, per_turn_spending_usdc(Number)}` | always (§5, D11) |
| `agent_state` | Map (trio) | always; snapshot at enqueue |
| `session_version` | Number | always; session record `version` read at enqueue — the CAS anchor for S3 write-back (§5) |
| `agent_state_final` | Map (trio) | `completed` only (worker-written; absent on failed — a crashed attempt's partial trio is not trusted as final) |
| `outcome` | Map | terminal only; completed = `{text, clarification, commits:[OrderCommit maps], blocked:[…]}` (today's `_chat_response` outcome dict, Plan 63 §6.2); failed = `{text:NULL, clarification:NULL, commits:[], blocked:[<caller-supplied entry>]}` (§4.2 `fail`) |
| `spend_total_usdc` | Number | terminal only (`cap − ledger.remaining` after release, computed by caller; Plan 63 §6.1 honest partial spend) |

Item-size note: `message` + profile + outcome text are the only
unbounded fields; a pathological multi-MB message could approach
400KB — S1's request validation is the place that bound belongs
(S1 spec), recorded here so S0b does not silently inherit it.

### 4.2 Protocol (`TaskStore`)

```python
def create(self, record: dict) -> dict: ...
    # Conditional put (attribute_not_exists(pk) AND attribute_not_exists(sk));
    # duplicate -> TaskAlreadyExists (new exception, tasks.py).
    # Returns detached plain-dict copy (numbers converted, §4.3).

def get(self, task_id: str) -> dict | None: ...
    # Consistent read; missing -> None. Plain dict copy.

def claim(self, task_id: str, *, now_iso: str, stale_before_iso: str) -> str: ...
    # Returns exactly one of: "claimed" | "already_running" |
    # "stale_running" | "terminal" | "missing"   (§4.4)

def complete(self, task_id: str, *, expected_started_at: str,
             outcome: dict, agent_state_final: dict,
             spend_total_usdc: float, finished_at: str) -> bool: ...
    # Conditional running+token -> completed. False = condition
    # failed (caller re-reads to classify; never raises conflict).

def fail(self, task_id: str, *, blocked_entry: dict,
         spend_total_usdc: float, finished_at: str,
         expected_started_at: str | None = None) -> bool: ...
    # expected None -> conditional from queued (S1 enqueue-failure);
    # provided -> conditional from running with token (S3 reap).
    # Writes the failed outcome shape (§4.1). False = condition failed.
```

`InMemoryTaskStore`: dict + lock; every method lock-guarded;
`claim` classify logic identical (single lock makes the race
structural in tests, fake-Dynamo tests prove the conditional
dialect). `DynamoTaskStore`: structural seam
`get_item/put_item/update_item`; typed `ClientError` conditional
detection per `dynamo_ledger.py:59-60` precedent.

### 4.3 Number/schema handling on read

Plain-dict copies convert: `cap_usdc`/`spend_total_usdc`/
`per_turn_spending_usdc`/`customer_profile` numbers via
`_from_dynamo_numbers` → `float`; `schema_version`/
`session_version` via explicit `int(...)`. `schema_version`
absent → `1`; `> 1` → `get`/`claim` raise `ValueError` internal
(S1 maps poll to generic 500; S3 maps claim fault to task-failed
path — their specs pin the mapping, S0b pins the raise).

### 4.4 Conditional expressions (exact dialect — fakes implement these)

| Op | UpdateExpression | ConditionExpression |
|---|---|---|
| claim | `SET status = :running, started_at = :now, updated_at = :now` | `status = :queued` |
| complete | `SET status = :completed, outcome = :outcome, agent_state_final = :asf, spend_total_usdc = :spend, finished_at = :fin, updated_at = :fin` | `status = :running AND started_at = :exp` |
| fail (queued) | `SET status = :failed, outcome = :outcome, spend_total_usdc = :spend, finished_at = :fin, updated_at = :fin` | `status = :queued` |
| fail (running/reap) | same SET as fail(queued) | `status = :running AND started_at = :exp` |

`claim` classification on conditional failure: consistent re-read →
missing ⇒ `"missing"`; `running` with `started_at <=
stale_before_iso` (ISO lexicographic = chronological; boundary
inclusive, pinned) ⇒ `"stale_running"`; `running` fresher ⇒
`"already_running"`; `completed|failed` ⇒ `"terminal"`. No path in
this layer re-queues or re-runs anything — transitions only move
forward (Plan 63 §6.3). Stale-threshold computation
(`visibility 660s + grace`, Plan 67 §12/Q6 pins) is the **caller's**
(S3 worker spec), passed in as `stale_before_iso`; S0b owns only
the comparison.

## 5. Snapshot carriage contract (enqueue → worker; frozen here, consumed by S1/S3)

At async enqueue (S1, per Plan 63 §6.2) the TASK record is created
from values assembled **before** any queue send, and the worker
(S3) reads the turn exclusively from the record — never re-reading
settings or session stores for snapshot fields:

- `settings_snapshot` = the per-turn copy (`_settings_snapshot`
  output fields; `per_turn_spending_usdc` as float→Decimal at the
  Dynamo boundary). A later `PUT /settings` cannot alter a queued
  task (snapshot-by-value; ACC-101 proposal §9).
- `invocation_state` = exact `invocation_state_for(...)` dict built
  from that snapshot (includes `remaining_credits` usage limit;
  **never** contains the cap).
- `cap_usdc` = snapshot cap; `ledger.set_cap` at enqueue (S1, Plan 63
  §6.2) — the worker never re-sets cap (would race its own
  reservations).
- `agent_state` = deep copy of the session trio at enqueue;
  `session_version` = that record's `version`.
- S3 write-back (contract pinned here, executed there): load
  session, apply `agent_state_final` wholesale, `save` CAS — the
  record's `session_version` is the expected-version anchor if the
  worker loads-by-task rather than by-fresh-get; a conflict there
  discards the write-back and logs generically (task outcome in
  the TASK record is already truth; FIFO makes this pathological).

Settings *store* durability itself needs nothing from S0 (D2): the
env-split hazard Plan 52 R3 described for settings was closed by
PR #83; S0 closes the identical hazard for sessions, which is the
last in-memory store reachable from `/chat`.

## 6. Migration / compatibility

- **Sync `/chat` externally untouched**: request/response bytes,
  403/404/500 semantics, finalize order (release → trace → history)
  preserved; only session persistence mechanics change (§3.6).
  Frozen ACC-001…086 legs run unmodified (§9 zero-delta).
- **Env switch (D8)**: `LEDGER_BACKEND=memory` (local/tests default
  when unset) ⇒ all four stores in-memory with the new snapshot
  semantics; `=dynamo` (both prod stacks, already pinned) ⇒
  ledger + settings + sessions + tasks(§4) durable. Unknown value
  keeps today's pinned `ValueError` message (existing tests).
- **Backfill: none (D9).** Pre-deploy sessions exist only in
  per-env/per-task memory today; after cutover an old
  `session_id` resolves 404 (unknown) exactly as after any env
  recycle today, and the client creates a new session — no
  dual-read, no shadow period, no data-migration script. State
  this plainly at deploy: conversation continuity across the S0a
  deploy boundary is **not** preserved (acceptable: memory-only
  frontend loses the transcript on reload anyway, Plan 63 §2).
- **Rollback**: flip `LEDGER_BACKEND=memory` (all stores together);
  durable SESSION/TASK items simply stop being read. No schema
  rollback needed (new `sk` kinds are inert to older code — older
  ledger/trace code keys strictly by its own `sk`).
- **Benchmarks**: `benchmarks/run.py` builds agents in-process and
  never calls `create_app` (Plan 63 §2) — unaffected.
- **Local dev**: `infra/local/init.cjs` already creates
  `task-ledger`; no local-infra change in either slice.

## 7. Test plan (fake seams only; no live AWS/LLM — ADR 0005)

Gates per slice: `./scripts/gates/check.sh` exit 0 (behavior +
lint + complexity + deps + duplication + mutation) with raw output
attached to the handoff; suites below are the coder's TDD spec.

**S0a (session store):**

| Test | Pins |
|---|---|
| Parity parametrized over `[InMemorySessionStore, DynamoSessionStore(fake Table)]`: create→get (owner, trio defaults, `version==0`), unknown→`None`, partial-item defaults (Dynamo only), save increments + persists trio/history/`updated_at`, overwrite save | §3.1–3.3 both impls by value |
| Snapshot isolation: mutate a `get` copy without `save` → fresh `get` unchanged; mutate after `save` → unchanged until next save | D3 (both impls) |
| CAS conflict: two copies at v0; first `save` ok (v1); second `save` → `SessionVersionConflict`, stored value is first's | §3.3 condition (`version = :oldv`) |
| Env-split repro (Plan 63 §7 S0 row): two app instances / two store instances over **one** fake Table — create via A, continue via B (200), foreign via B (403 generic), unknown (404 generic) | Plan 52 R3 closed, offline |
| Serialization round-trip: trio `None`/strings, history incl. `clarification: None` and pt-BR unicode message text (user-facing string verbatim, AGENTS.md exception 2), `version` reads back `int` not `float` | §3.1 conversions |
| Size guard: Dynamo `save` with history serialized >350,000 chars → `SessionItemTooLarge`, fake Table receives **zero** writes for that save | §3.4 |
| HTTP sync pins: existing chat suite green with only the §7 adaptation list below; conflict-retry scenario (first save conflicts → reload-retry succeeds → 200 + trio persisted); double-conflict → generic 500 no exception text; unsupported `schema_version` item → generic 500 (§3.5); runner-exception history `[user, user, assistant]` preserved | §3.5/3.6 |
| Composition: `_resolve_session_store` 4 branches; dynamo branch reuses shared Table (no duplicate `task-ledger` factory lookup) | §3.6 |

Adaptation list (unit tests only — mechanical, value-not-identity):
`test_chat.py:500-501,575,593,596-602` and root-mirror equivalents
`tests/test_buyer_hardening.py:2976,3141-3170` re-`get` from the
store after each turn and compare by value. Any *additional*
identity assumption discovered by the coder is reported in the
handoff, not silently rewritten (freeze question G4, §10).

**S0b (task store):** fake Table implementing exactly the §4.4
conditional dialect (precedent: `test_dynamo_ledger.py` fake +
`test_settings_load.py` `FakeTable`):

| Test | Pins |
|---|---|
| create→get round-trip all §4.1 fields; numbers: `cap_usdc`/`spend_total_usdc` Decimal→float, versions `int`; duplicate create → `TaskAlreadyExists`, original unchanged | §4.1/4.3 |
| claim race: two claimants (interleaved conditional updates on fake) → exactly one `"claimed"`, other `"already_running"`; fresh-running never classified stale | §4.4 claim-once primitive |
| claim on `completed`/`failed` → `"terminal"`; missing → `"missing"`; `started_at == stale_before_iso` boundary → `"stale_running"`, one second fresher → `"already_running"` | classification + inclusive boundary |
| complete with correct token sets `outcome` verbatim + `agent_state_final` + spend + `finished_at`; wrong token → `False`, record byte-unchanged; complete on queued → `False` | D7 token |
| fail from queued (no token) and reap from running (token) both write failed-outcome shape + spend; fail with wrong token → `False` unchanged | §4.2 |
| No-TRACE proof: after create/claim/complete/fail, fake Table holds no `sk=TRACE` item for the task (counting fake) | metadata-only posture preserved |
| Parity: same scenario list over `InMemoryTaskStore` | §4.2 both impls |

Mutation pins (ADR 0005): claim condition literals (`:queued`
value), stale `<=` boundary, complete/fail token equality,
`version = :oldv` condition, `+1` version increment, owner-check
remains untouched in `_resolve_session` (existing ACC-066 legs).

## 8. Slice split, infra deltas, effort

| Slice | Scope | Touches | Infra delta |
|---|---|---|---|
| **S0a** session store | `SessionRecord` fields, `save` CAS both impls, `DynamoSessionStore`, size guard, `_resolve_session_store`, sync save-points (+retry/except paths), tests + root mirror | `apps/buyer-api/src/buyer_api/{stores,main}.py`, `apps/buyer-api/tests/**`, `tests/test_buyer_hardening.py` mirror | **None** — table, grants, env already in both stacks (§1 anchors); no CDK/local change |
| **S0b** task claim layer | `tasks.py` (protocol + both impls + exceptions), `_resolve_task_store` (resolved, unused by routes), §4.4 fake-dialect tests | `apps/buyer-api/src/buyer_api/{tasks,main}.py`, tests | **None** (same) |

Sequential (S0a → S0b): both touch `stores.py`/`main.py` composition
— shared-file slices stay sequential per Plan 19; S0b reuses S0a's
fake-Table harness patterns. Single-slice alternative rejected:
two independent failure modes (sync-path persistence change vs new
unused store) bundled with no shared acceptance would widen the
blast radius for zero schedule gain at fellow scale.
Effort: each slice ≈ one medium gauntlet slice (protocol + 2 impls
+ composition + parity/race tests); neither needs AWS probes,
SCP checks, or deploy-time verification beyond the standard
human-authorized post-deploy smoke (one sync turn + session
continuation across a second env, coordinator-run).

Explicitly **not** in S0 (later slices, Plan 63 §12): queue/worker/
ESM infra (S2), worker handler + reap execution (S3), poll/create
endpoints (S1), frontend polling (S4), WS push (S5a–c, Plan 67).

## 9. Gherkin delta proposal — PROPOSED ONLY (requires human freeze)

**No `.feature` file is written or edited by this spec or by the
S0a/S0b slices.** Numbering map (coordinator confirms at freeze):
frozen ACC-001…086 (`features/009`); ACC-087…090 reserved by
Plan 60 §5 for its S4 freeze; ACC-091…096 proposed by Plan 63 §11
(async endpoints/worker/frontend — S1/S3/S4 territory, distinct
from S0 store-layer proofs); ACC-097 is the pending renumber
target for Plan 62 §6.6 config-load proposals (coordinator brief;
block size to confirm — if the human freezes Plan 62 as a block
longer than one id, this S0 block renumbers wholesale at freeze,
ids are placeholders until then, freeze question G5).

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-098 | Session created in one runtime env continues in another (same owner): owned→200, foreign→403 generic, unknown→404 generic — env-split coherence | §3; Plan 52 R3; Plan 63 §7 S0 row |
| ACC-099 | `agent_state` trio committed in turn 1 is visible verbatim in turn 2 across envs (commit read-back crosses the store, not process memory) | §3.1 trio; `tools.py:55-82` |
| ACC-100 | Stale-version session save never overwrites newer state: the second writer is detected (retry-once in sync, then generic 500) — no silent lost update | §3.3/3.6 CAS |
| ACC-101 | Queued task's settings snapshot is frozen at enqueue: a later settings change does not alter the stored snapshot fields on the task record | §5 carriage; D11 |
| ACC-102 | Claim race at the store layer: exactly one claimant wins; terminal tasks are never re-claimable; stale-running is reapable, fresh-running is not | §4.4 (store-level precursor to Plan 63 ACC-094's end-to-end paid-once proof in S3) |

**Zero-delta requirement:** ACC-001…086 unchanged by S0a/S0b
(sync path §6 externally identical); ACC-087…090 untouched
(Plan 60 reservation); ACC-091…096 remain Plan 63 proposals owned
by S1/S3/S4; ACC-097 pending Plan 62 renumber. Human freeze
renumbers as needed — coders never assign frozen ids.

## 10. Risks and remaining freeze questions

Risks carried (no threshold renegotiation in-loop, ADR 0005):

- **R-S0a — Sync 500-after-settle on double conflict / size guard.**
  Paid settles precede the session save; a pathological race or
  oversized history surfaces generic 500 with spend already made
  (same honesty posture as today's runner-exception 500; partial
  spend is visible via ledger/traces). Probability at fellow scale
  ≈0 (frontend single-flight; FIFO serializes async) — detected,
  never silent.
- **R-S0b — 400KB single-item ceiling (session history).** Guard
  (§3.4) makes the failure typed and early; the follow-up trigger
  (first guard hit) is recorded rather than pre-building per-turn
  items speculatively.
- **R-S0c — TASK `message` in `task-ledger` widens stored user text**
  (traces remain text-free; TASK is owner-readable only via S1's
  owner-only poll). No TTL v1 (Plan 63 R5) — retention decision is
  future human work, flagged here so it is chosen, not inherited
  by accident.

Freeze questions for the human gate (recommendation first; one at a
time per Plan 19 — these freeze S0a/S0b, nothing downstream):

- **G1 — Confirm TASK status enum excludes `blocked`** (outcome
  field only, D6). *Recommend: yes* per Plan 63 §6.1; a blocked
  task state would need a named producer/transition consumer that
  no approved design has.
- **G2 — Confirm single-item history + 350,000-char guard** (§3.4)
  over per-turn `HIST#` items now. *Recommend: yes* (Plan 63 §6.4
  sketch; guard-hit trigger recorded).
- **G3 — Confirm sync conflict outcome** reload-retry-once →
  generic 500 (§3.6). *Recommend: yes* (Plan 63 §6.4 requires the
  slice spec to pin it; silent last-write-wins rejected).
- **G4 — Authorize snapshot-semantics adaptation** of the named
  identity-assertion unit tests (§7 list) in S0a. *Recommend:
  yes* — implementation-detail tests, frozen features untouched
  (grep-verified §1); any *further* identity assumption the coder
  hits stops and reports instead of expanding the adaptation.
- **G5 — Confirm ACC numbering**: S0 block ACC-098…102 assumes
  ACC-097 is Plan 62's sole renumber reservation. *Recommend:
  coordinator confirms the 097 block size at the freeze gate and
  renumbers wholesale if needed* (ids PROPOSED only until then).

## 11. Handoff

```
goal: spec-only S0 durable stores (Plan 63 prerequisite under A/A2) — docs/plans/68-s0-durable-stores.md
acceptance: none bound (ADR 0005 item 3 — QA verdict is human review of this doc; ACC-098…102 PROPOSED only §9, requires human freeze with G1-G5; frozen ACC-001…086 zero-delta)
diff: docs/plans/68-s0-durable-stores.md only (spec-only; no code, no features/**, no infra, no DONT-MODIFY)
gates: N/A (spec slice; verification = anchors §1 re-checkable in worktree, 2026-12-14)
loops: 0
pending: human freeze G1-G5 (§10) → S0a (DynamoSessionStore) → S0b (TaskStore claim layer) → S1 per Plan 63 §12; Q10-Q12 literals freeze in S5a/S5b specs (Plan 67 §12)
risks: R-S0a sync 500-after-settle on double-conflict/size (detected, never silent) · R-S0b 400KB history ceiling (guard + recorded trigger) · headline: settings already durable (PR #83) — S0 closes the last in-memory store (sessions) and proves claim-once at the store layer before any queue exists
verdict: reuse task-ledger for SESSION+TASK items (zero infra delta); snapshot+CAS session protocol in both impls preserving sync semantics incl. exception-path history; claim token = started_at; no blocked task status (G1)
```

## 12. S0a outcome (DynamoSessionStore, gauntlet complete)

> Executed 2026-12-14 on branch `slice/s0a-session-store` under the
> coordinator relay (async program fork-owned; merge routes to the MAIN
> coordinator only — this slice never self-merges, never deploys).
> Sequence: coder (TDD, loop-back 2 for step-cap) → cleaner → architect →
> hardender → coder (mutation loop 1) → QA. Downstream roles received
> diff + raw gate output only. Human freeze questions G1–G5 (§10) remain
> PENDING; implemented per spec recommendations and flagged as assumptions
> in the PR body for the main-coordinator merge gate.

**Delivered (§3):** `DynamoSessionStore` over `task-ledger`
(`pk=SESSION#…`, `sk=SESSION`, `schema_version=1`, trio `agent_state`,
embedded `history`, CAS `version` counter); snapshot+CAS `save()` in BOTH
impls (`SessionVersionConflict`; Dynamo-only `SessionItemTooLarge`
pre-write guard, 350,000 chars, list-form serialization); production
composition injects the Dynamo impl when `LEDGER_BACKEND=dynamo` reusing
the already-resolved shared Table — NO new env var, NO infra delta
(both stacks already grant RW on `task-ledger` + pin the backend;
`infra/runtime/buyer-api/app.py` untouched); sync `/chat` externally
unchanged (exception path best-effort save preserving
`[user, user, assistant]`; success path reload-retry-once then generic
500 `"Session unavailable"` per D10). No TASK records, routes, queue,
worker, or TRACE changes (S0b+).

**Adaptations (all test-side, reported):** identity pins → value pins
(re-get after each turn) in `test_chat.py` + root mirrors; composition
fakes extended/injected per Plan 62 precedent; `botocore`-absence import
pins relaxed to boto3/strands/dynamo_ledger absence (module-level
`botocore.exceptions.ClientError` import per §3.3 constructs no resource);
ACC-012 binding (`features/steps/buyer_steps.py` ONLY — zero `.feature`
edits): entry history pinned as stored pre-append `[]` + post-turn first
entry, since snapshot stores cannot expose the unsaved mid-turn append
the old live-object capture observed. QA judged intent preserved.

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test (1 ACC-012 failure pre-hardender → fixed) / PASS lint / PASS
complexity (0 at/over CRAP 10) / PASS deps (4/4) / PASS duplication
(0.71% < 0.8) / PASS mutation (survived=0 unchecked=0)`. Frozen suite:
76 passed, 20 skipped (baseline). Mutation path: 51 survived/256
unchecked → root-mirror pins (PR #83 precedent) → 6 equivalent →
coder micro-simplifications retired by construction. Architect PASS
(2 non-blocking debt notes: botocore-at-import, traces private-helper
import). QA verdict: **PASS**, 0 bounce to coder.

**Loops:** coder-cap 2 (exploration, mechanical completion); mutation 1
(hardender internal 2 + coder equivalent-retirement). No cause hit the
2-loop escalation cap at principal level except coder-cap closure
(work completed within loop 2).

```
goal: Plan 68 S0a — DynamoSessionStore snapshot+CAS over task-ledger, sync /chat unchanged, zero infra delta
acceptance: Plan 68 §7 S0a rows verified; frozen ACC-001…086 zero-delta (.feature untouched; ACC-012 binding capture adapted, QA-approved); proposed ACC-098…102 NOT written (G5 pending)
diff: apps/buyer-api (stores/main + test_session_store + test_chat/test_ledger_composition adaptations), tests/test_buyer_hardening.py mirrors+pins, features/steps/buyer_steps.py ACC-012 capture, this plan outcome — PR on slice/s0a-session-store, no merge, no deploy
gates: check.sh PASS test/lint/complexity/deps/duplication/mutation (survived=0 unchecked=0); features 76 passed/20 skipped
loops: coder-cap 2, mutation 1 (hardender 2 internal); QA bounce 0
pending: human freeze G1–G5 (assumptions flagged in PR body) → main-coordinator merge gate → S0b TaskStore claim layer; coordinator deploy + post-deploy smoke (one sync turn + cross-env session continuation)
risks: R-S0a sync generic-500 after paid settles on double-conflict/size-guard (detected, never silent); Dynamo parity proven vs fake table, not live AWS; duplication margin 0.71% vs 0.8 ceiling — watch next slices
```

## 13. S0b outcome (TaskStore claim layer, gauntlet complete)

> Executed 2026-12-14 on branch `slice/s0b-task-claim` under the
> coordinator relay (async ownership forked; merges route to the MAIN
> coordinator only — this slice never self-merges, never deploys).
> Sequence: coder (TDD) → coder loop 1 (schema-gate parity) → cleaner →
> architect → hardender → coder (mutation loop 1, equivalents) →
> hardender re-run → QA. Downstream roles received diff + raw gate
> output only. Human freeze questions G1–G5 (§10) remain PENDING;
> implemented per spec recommendations and flagged as assumptions in
> the PR body for the main-coordinator merge gate. Coordinator fence
> honored: composition edits additive-only (+32/−0 in `main.py`; no
> existing resolver, route, or chat-path line restructured).

**Delivered (§4):** new `apps/buyer-api/src/buyer_api/tasks.py` —
`TaskStore` protocol + `InMemoryTaskStore` + `DynamoTaskStore` over
`task-ledger` (`pk=TASK#…`, `sk=TASK`, `schema_version=1`); status
enum `queued|running|completed|failed` (D6/G1: `blocked` is an
outcome field, never a status); claim token = `started_at` (D7);
exact §4.4 conditional dialect for claim/complete/fail-from-queued/
fail-reap on a structural Table seam (`botocore.exceptions` only, no
resource construction at import); §5 snapshot carriage verbatim
(`settings_snapshot` + `invocation_state` + trio `agent_state` +
`session_version` int CAS anchor; pt-BR `message` round-trip pinned;
session write-back CAS itself remains S3); failed outcome built by
the store (`{text:null, clarification:null, commits:[], blocked:[entry]}`);
schema gate `>1` raises on `get` and on `claim` (pre-read before the
update loop, so a queued future-schema item can never be claimed —
loop-1 parity fix); bounded 3-attempt claim retry on the unreachable
queued-reread → `RuntimeError("task claim contention")`. Production
composition: `_resolve_task_store` mirroring traces/sessions
(injected store → injected ledger ⇒ memory → backend; dynamo reuses
the shared resolved Table, no second factory lookup) +
`create_app(task_store=…)` resolved-but-unused held as
`app.state.task_store` — NO routes, NO queue, NO worker, NO TRACE
writes (store layer only, chat path untouched). Infra verified, no
delta: both buyer stacks already `grantReadWriteData(task-ledger)`
(`buyer-lambda.ts:52-53`, `buyer-api.ts:77-78`) and pin
`LEDGER_BACKEND=dynamo`; stacks/runtime untouched.

**Claim-race evidence (§7):** fake-Dynamo conditional tests pin
exactly-one winner (sequential + interleaved two-claimant claims:
first `"claimed"`, second `"already_running"`, `started_at` stays
the winner's); terminal claims → `"terminal"`; missing →
`"missing"`; stale boundary inclusive (`started_at ==
stale_before_iso` → `"stale_running"`, +1s → `"already_running"`);
wrong-token complete/fail → `False` byte-unchanged; parity over both
impls; no-`sk=TRACE` proof on the fake. Root mirror
`tests/test_task_store_hardening.py` carries the killing predicates
over the same public seams (mutmut-collected, PR #83/S0a precedent).

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test / PASS lint / PASS complexity (0 at/over CRAP 10; worst
touched claim 8.0) / PASS deps (4/4) / PASS duplication (0.74% < 0.8,
no clone in new files) / PASS mutation (survived=0 unchecked=0)`.
Frozen suite (QA, public interfaces): 80 passed, 20 skipped,
0 failed — `features/**` zero-delta confirmed (`git status` clean).
Mutation path: 93 touched-scope survivors → root-mirror pins → 2
equivalent redundant-`deepcopy` mutants → coder retired by
construction → hardender re-run PASS (2 pre-existing timeouts in
untouched `traces.py`/`signer.py` recur in the artifact, outside the
gate's survived/unchecked counts). Architect PASS (3 non-blocking
notes: traces private-helper reuse mirrors S0a precedent;
`app.state` as second DI pattern for S1 to settle; resolver fallback
unreachable via `create_app`, mirroring sessions/traces). QA verdict:
**PASS**, 0 bounce to coder.

**Loops:** schema-gate parity 1 (coder); cleaner-cap 1 (cleanup
landed, post-cleanup verification completed by principal gate runs);
mutation 1 (hardender hardening + coder equivalent-retirement +
hardender re-run). No cause hit the 2-loop escalation cap.

```
goal: Plan 68 S0b — TaskStore claim layer (TASK items, claim-once §4.4 dialect, snapshot carriage) over task-ledger, resolved-but-unused, zero infra delta
acceptance: Plan 68 §7 S0b rows verified (create/get+duplicate, claim race exactly-one, stale inclusive boundary, terminal/missing, complete/fail token shapes, no-TRACE, parity, composition branches); frozen ACC-001…086 zero-delta (features untouched); proposed ACC-098…102 NOT written (G5 pending)
diff: apps/buyer-api (new tasks.py, main.py +32 additive-only, test_task_store), tests/test_task_store_hardening.py mirror, this plan outcome — PR on slice/s0b-task-claim, no merge, no deploy
gates: check.sh PASS test/lint/complexity/deps/duplication/mutation (survived=0 unchecked=0); features 80 passed/20 skipped/0 failed
loops: schema-parity 1, cleaner-cap 1 (principal-verified), mutation 1; QA bounce 0
pending: human freeze G1–G5 (assumptions flagged in PR body) → main-coordinator merge gate → S1 (routes consume _resolve_task_store/app.state.task_store); coordinator deploy decision (main deploys; slice never deploys)
risks: R-S0c TASK message retention/no-TTL (traces stay text-free); Dynamo parity proven vs pinned fake dialect, not live AWS; duplication margin 0.74% vs 0.8 ceiling — watch next slices; claim pre-read adds one consistent read per claim (spec-mandated gate, dialect unchanged)
```
