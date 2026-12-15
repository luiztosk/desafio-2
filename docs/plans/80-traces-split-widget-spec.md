# 80 — Traces split view + user-widget restructure (spec-only)

> **Status: SPEC-ONLY. No code in this document. No `features/**`
> edit, no `presentation/` edit in this slice.** The ACC-115
> amendment in §B.5 and the new scenarios in §C are **PROPOSED for
> human refreeze** — the frozen file
> `features/011-shadcn-chat-surface.feature` is not edited here
> (ADR 0005 item 3). Branch `docs/traces-split-spec`, base `main`
> `7c8cfb8`. Role: `gauntlet_specifier` → human freeze gate on §D
> → coder slices (§A.5). Nothing in §A/§B is implemented until the
> §D decisions freeze.
> Authority: `AGENTS.md`; ADR 0005 (pinned deterministic gates are
> the only truth; frozen human acceptance before coding; author ≠
> reviewer); Plan 78 (P2-3 as-built §§4–5, ACC-115 frozen — §12.3
> F1/F2); Plan 79 (green/blue phase semantics, §9 ASM-6 correction);
> Plan 59 (trace backend §D-B/§D-C); Plan 64 (trace panel UI);
> Plan 68 (350,000-char session size guard §3.4); Plan 69 (own-scope
> traces §D-D, history `task_id` enrichment §D-C).
> Evidence base re-read at `7c8cfb8`:
> `apps/buyer-api/src/buyer_api/{traces,worker,progress,turn_runner,hooks,agent,main}.py`,
> `apps/web/src/{App.tsx,components/TracePanel.tsx,components/UserWidget.tsx,components/AccountSheet.tsx,types.ts}`,
> `features/011-shadcn-chat-surface.feature` (ACC-115).

## 0. Human direction (verbatim substance, 2026-12-15)

1. **TRACES:** own icon entry; opens a **split view side-by-side
   with chat** (human guess: traces ≈ 70–80% of chat width —
   resolved in §B.1, flagged as assumption D1); much more detailed:
   show **which tools were called per turn**, with **expandable
   chat messages per turn**; **no total budget — spend per turn
   only**; **color-code turn/tool types green/yellow (red reserved
   for errors) because the app accent is already blue**; panel
   **auto-updates whenever chat responds** (no manual refresh
   needed) plus a **circular refresh icon button** to force one.
2. **USER WIDGET:** should **not sit under the panel / no two-step
   menu**. Clicking the widget opens the side panel **directly**,
   panel aligned with the widget, widget becomes the panel's
   **topmost element** (looks like part of the panel). Collapsed
   state unchanged. *"The two-step that is now is awkward"* — this
   **reverses Plan 78 F2** (avatar-menu launcher, frozen ACC-115).
   Recorded as a human-directed change of mind (§B.4, §C); it is
   not a coder improvisation.
3. **ADDENDUM (2026-12-15, coordinator audit + human suggestion):**
   current TRACE schema is the 8 Plan 59 metadata fields with the
   explicit posture "never message or assistant text". The human
   proposes storing tool usage as a per-turn JSON field **with
   parameters + result**. §A.1.1 evaluates (a) bounded full
   params+result vs (b) summary-only honestly, audits today's
   tool args for secret-bearing fields, and recommends one option
   with size math and the privacy delta vs Plan 59 stated
   explicitly (own-scope since Plan 69 is part of that delta).

## 1. Verified current state (anchors re-checked at `7c8cfb8`)

| Fact | Evidence |
|---|---|
| TRACE records are metadata-only: `task_id, user_id, created_at, status, cap_usdc, spend_total_usdc, commits, blocked` — **no tool-call list stored** | `traces.py:26-35` (`_RECORD_FIELDS`); record built at `main.py:366-379` (`_finalize_turn`) |
| Dynamo TRACE items are built field-by-field from `_RECORD_FIELDS`; nested numbers already convert via recursive `_to/_from_dynamo_numbers` | `traces.py:106-127,175-183` |
| Progress hooks **do see every tool start/done/blocked** (`before_tool_call`/`after_tool_call`, cancelled → `blocked`, exception → `blocked`) but emit transient WS frames only and retain nothing | `progress.py:236-246`; frames `{type,seq,task_id,tool,phase,message,ts}` at `progress.py:254-263` |
| BudgetGuard sees tool name + `toolUseId` pre-call (reserve) and post-call (settle); published prices: aggregator `0.01`, exact `0.03`, shipping `0.02`; free tools absent → price `None` | `hooks.py:26-30,56-84,145-164` |
| `build_agent(..., progress=...)` appends the progress hook beside the budget guard when an emitter is supplied | `agent.py:164-166`; `turn_runner.py:183-186` passes `progress` through |
| `TurnOutcome` carries `status/text/clarification/commits/blocked/unsettled` only; `StrandsTurnRunner.run` builds a fresh agent per turn and returns text + trio-derived commits | `turn_runner.py:56-65,167-195` |
| Worker failed traces are written from `_record_failed_trace` with the exact Plan 59 fields; deadline/exception paths fail the task with a `blocked` entry | `worker.py:355-377,504-521` |
| Assistant session-history entries **carry `task_id`** (plus `commits`/`blocked`) in both the worker write-back and the sync finalize (Plan 69 §D-C) — the join key for expandable messages already exists | `worker.py:471-479`; Plan 69 §D-C |
| Own-traces read: `GET /traces`, token-`sub` scoped, **fixed limit 20**, admin response shape; `/admin/traces` unchanged | `main.py:1011-1032` |
| Frontend today: `TracePanel` is a `CollapsiblePanel` section **inside the Sheet** ("Traces"), auto-loads on mount via `useTracesState`, manual text button "Atualizar"; rows show `Teto:` + `Gasto:` per trace | `AccountSheet.tsx:156-158`; `TracePanel.tsx:25-61,116-145` |
| State ownership today: `useTracesState` lives in `AccountSheet` **above the Sheet** (Plan 78 §4.2 lifting), so close/reopen never refetches | `AccountSheet.tsx:62-64`; `TracePanel.tsx:8-11` |
| Widget today: `UserWidget` is the `DropdownMenuTrigger` (F2); menu items `Configurações` / `Traces` / `Convidar usuário` (admin) / sole `Sair`; menu selection opens the Sheet and focuses the section toggle | `AccountSheet.tsx:100-135`; `UserWidget.tsx:1-5` |
| ACC-115 frozen: settings draft survives Sheet close/reopen; exactly one `Sair` in the opened surface; overlay sheet (menu semantics frozen via Plan 78 §12.3) | `features/011-shadcn-chat-surface.feature:77-83` |
| Tool-name inventory for classification: paid = keys of `TOOL_PRICES_USDC`; free = `get_checkout_context`, `commit_order`, `clear_product_lock` (free trio) + `product_catalog` | `hooks.py:26-30`; `agent.py:167-173`; `tools.py:449` |
| Session size guard precedent: `SESSION_ITEM_SIZE_GUARD_CHARS = 350_000` chars, raised pre-write on the Dynamo path only | Plan 68 §3.4 |
| `lucide-react` **1.91.0 exact** is already a pinned dependency; vendored UI imports named `*Icon` exports (`XIcon`, `ArrowDownIcon`) | `apps/web/package.json:19`; `components/ui/sheet.tsx:15` |

Coordinator audit confirmed: nothing today retains *which tools
were called, in what order, free or paid, done or blocked*. That
gap is exactly what §A closes — from the hook lifecycle that
already observes every call.

## A. Backend enrichment design (minimal, metadata-only preserved)

### A.1 Capture: a per-turn trajectory collector beside the progress hook

**Normative shape (coder pins the seam names; semantics frozen):**

- New strands-free collector core mirroring `ProgressCore`
  (`progress.py:228-265`): a `ToolTrajectoryCollector` holding a
  per-turn list in memory. It receives the same two lifecycle
  signals the progress hook receives — before-call (with the
  `cancelled` flag: budget/quota cancel sets `cancel_tool` before
  the tool body runs, `hooks.py:151-153`) and after-call
  (`exception`, `duration`) — plus the `toolUseId` the
  BudgetGuard already reads (`hooks.py:149,161`). Keying by
  `toolUseId` when present, FIFO-per-tool-name otherwise, pairs
  each start with its completion; callbacks never raise (progress
  precedent, `progress.py:317-330`) and never read tool
  inputs/results.
- One entry per tool **call**, appended at before-call in call
  order (`seq` = 1-based position, the progress frame's `seq`
  discipline at `progress.py:253`):

  | Field | Value |
  |---|---|
  | `seq` | int, 1-based call order within the turn |
  | `tool` | tool name verbatim (e.g. `product_catalog`, `aggregator_coupons`, `shipping_quotes`, `commit_order`) |
  | `kind` | `"paid"` iff `tool ∈ TOOL_PRICES_USDC`, else `"free"` — the Plan 79 GREEN(free)/BLUE(paid) split, recorded at capture time from the published-price table, never inferred client-side |
  | `outcome` | `"done"` on clean completion (`exception is None` and duration present, `progress.py:245`); `"blocked"` when cancelled pre-call or exception/None-duration post-call (budget block, quota, tool error — red in §B.3) |
  | `spend_usdc` | paid+done → the published price (`float(TOOL_PRICES_USDC[tool])`); paid+blocked → `0.0` (a blocked call settles nothing: reservation released/not taken, Plan 79 §4); free → `0.0` (GREEN is always 0) |
  | `params` | Bounded allowlisted scalar subset of the call's arguments (§A.1.1 table); `{}` when none survive the allowlist |
  | `result` | Bounded seller/tool result (§A.1.1): JSON-serialized, truncated ≤ 500 chars; `null` for `get_checkout_context` and when serialization fails |

- **Never recorded:** credentials, proofs, keys, signatures (none
  exist at the model-facing tool layer — §A.1.1 audit); tool
  arguments outside the allowlist (`customer_profile` dropped
  whole); message or assistant text; durations.
- **Truncation bound (D4):** at most `MAX_TOOL_CALLS = 64` entries
  retained per turn; overflow suffix entries are dropped and the
  record carries the retained prefix. Per call: `result` ≤ 500
  chars, serialized `params` ≤ 250 chars (allowlist naturals —
  a larger serialized params fragment truncates the same way). A
  char-size guard on the serialized `tool_calls` fragment (named
  constant in `traces.py`, `TRACE_TOOL_CALLS_MAX_CHARS = 60_000`
  — D4) truncates the tail the same way. Worst case arithmetic:
  64 × (500 result + 250 params + ~120 summary overhead) ≈
  55,800 chars < the 60,000 guard. Size math vs the ceilings:
  Dynamo item limit 400KB on the shared `task-ledger` table —
  TRACE base ~300B + ≤60k worst-case fragment is ~15% of the
  ceiling at the pathological bound and ~2KB typical (3–6 calls);
  the Plan 68 §3.4 session guard (350,000 chars) is the analogue
  discipline (char-count proxy, named constant, pre-write) but
  the trace guard binds tighter because the binding constraint
  is **read cost**: `GET /traces` returns 20 records — typical
  payload grows from ~4KB today to ~40KB, pathological worst
  ~1.2MB (64-call turns × 20) — acceptable for an owner-scoped
  diagnostics read, and the 64-call cap is what keeps it so.
  Truncation must **never fail the TRACE record**: enrichment
  degrades, the record writes (the `_finalize_turn` swallow
  posture at `main.py:381-382` stays the last resort, not the
  normal path). Serialization failure of params/result degrades
  that field to `{}`/`null`; the summary fields always record.
- The collector is **purely additive observation**: it does not
  cancel, reserve, settle, or alter any tool result. Wire
  behavior of chat is unchanged (§A.4).

### A.1.1 Addendum evaluation: bounded params+result (a) vs summary-only (b)

**Tool-argument audit (today, `tools.py:357-461` wrappers):**
model-facing args are business scalars only — `product_catalog`
(`product_id`/`name`/`brand`/`store`), `aggregator_coupons`
(`product_id`, `limit`), `store_applicable_coupons` (`store`,
`cart` of `{product_id, qty}` per `paid.py:180-194`,
`customer_profile` free-form dict), `shipping_quotes` (`store`,
`postal_code`, cart), `commit_order` (`commit` =
`{store, product_id, coupon_code}`), `get_checkout_context` /
`clear_product_lock` (no args). **Secret-bearing fields: none at
this layer, by construction** — `task_id`/`tool_use_id` are
sourced server-side from `tool_context`, never model args
(`tools.py:347-351`); signer keys and x402 proofs live below the
wrapper inside `PaidCallExecutor` (`paid.py`) and never pass
through tool inputs or results. Two fields are personal-data
bearing and handled by exclusion below: `customer_profile`
(free-form user dict — dropped whole, never truncated into
storage) and the `get_checkout_context` **result** (returns
`postal_code` + full `customer_profile`, `tools.py:54-58` —
result recorded as `null`).

| | (a) Bounded params+result — RECOMMENDED | (b) Summary-only (tool/kind/outcome/spend) |
|---|---|---|
| Demo/diagnostic value | Shows exactly what was asked (which product/store/CEP/cart) and what the seller answered (coupons, shipping costs) per call — the green/blue flow becomes tangible and partial rankings become debuggable from the trace alone | Chips prove *that* a tool ran, not what it returned; debugging a wrong pick still needs message context |
| Privacy delta vs Plan 59 | New data classes (§A.1.1 privacy below); mitigated by allowlist + exclusions; human confirms D8 | Smallest delta: tool names already visible in progress frames/`blocked` |
| Size | §A.1 math: ~120B/call summary vs ~870B/call bounded worst; typical record ~2KB vs ~0.8KB; read payload ~40KB typical for 20 | Negligible growth (~4KB → ~6KB per 20-record read) |
| Capture risk | Reads `input`/`result` off hook events (progress hook deliberately never reads result, `progress.py:329`) — event shape verified offline via fake-event construction-conformance tests (runner precedent, `turn_runner.py:127-128`); serialization failure degrades per-field (§A.1) | Reads only name/phase — already-proven seams |

**Recommendation: (a)**, bounded exactly as §A.1/A.1.1 pin it —
the human proposed it (§0.3), the audit shows no secret-bearing
fields exist at the capture layer to leak, and (b)'s only saving
is payload size that the §A.1 math shows is affordable. This
recommendation is implementable as **one backend slice (BE-1,
§A.5)** with no seam beyond the collector plumbing already
designed.

**Params allowlist (exact; anything else dropped by construction):**

| Tool | `params` keys kept | `result` |
|---|---|---|
| `product_catalog` | `product_id`, `name`, `brand`, `store` (scalars) | seller dict JSON ≤500 chars |
| `aggregator_coupons` | `product_id`, `limit` | seller dict / blocked dict ≤500 |
| `store_applicable_coupons` | `store`; `cart` → list of `{product_id, qty}` scalars only. **`customer_profile` dropped whole** | seller dict / blocked dict ≤500 |
| `shipping_quotes` | `store`, `postal_code`, `cart` (same reduction) | seller dict / blocked dict ≤500 |
| `commit_order` | nested `commit` → `{store, product_id, coupon_code}` | result string ≤500 (redundant with commits, harmless) |
| `get_checkout_context` | `{}` | **`null` always** (result carries profile+CEP, `tools.py:54-58`) |
| `clear_product_lock` | `{}` | result string ≤500 |

Allowlist extraction is **top-level keys plus the two named
nestings** (`commit`, `cart[]` item keys) — no recursive
free-form copying, so a future arg cannot leak by default.
Values kept only when scalar (`str`/`int`/`float`/`bool`/`None`);
non-scalar allowlisted values degrade to omission.

**Capture seam (exact):** the strands hook adapter registered
in `build_agent` (`agent.py:164-166`) beside budget guard and
progress hook — `BeforeToolCallEvent.tool_use` (name +
`toolUseId` + input dict) for `params`, `AfterToolCallEvent`
(exception/duration/result) for `outcome` + `result`. This is
the S5b progress-hook lifecycle (`progress.py:300-330`) viewed
from a second consumer; the progress hook itself is untouched.
Fallback if offline fake-event tests prove `event.result`
unshapeable: capture at the four `PaidTools.model_tools()`
wrappers + free-trio wrappers (`tools.py:357-461`) instead —
recorded as a coder-verified branch, not a second design.

**Privacy posture delta (explicit, vs Plan 59):** Plan 59's
metadata-only record was written for an **admin-only** read.
Since Plan 69 the primary read is **own-scope** (`GET /traces`
from token `sub`): under (a) the owner reads their own tool
params/results — data classes they already see (their messages,
settings/CEP in `GET /settings`, TASK `invocation_state` which
already persists `user_postal_code` owner-side). The genuine
delta: `GET /admin/traces` inherits `tool_calls`, so admins now
see a queried user's `postal_code`, search `name`/`brand`
(user-utterance fragments), and cart contents for that user's
turns. Mitigations frozen above: no profile dict, no
`get_checkout_context` result, no credentials/proofs (none
exist at this layer), ≤500-char results, allowlist-by-
construction. The residual admin exposure (`postal_code` +
search terms) is **D8 for explicit human confirmation** — if
declined, drop `postal_code`/`name`/`brand` from the allowlist
and (a) still works. Logs never carry params/results (existing
fingerprint-only audit, `traces.py:55-73`).

**Desafio-1 precedent:** checked by the coordinator — TS
per-request agent, **no persisted tool-call history found**
(state in-memory per request). There is no precedent to copy;
this design is original to this repo, which is why the bounds
are pinned rather than inherited.

### A.2 Plumbing (sync and async paths converge on the runner)

| Seam | Change |
|---|---|
| `TurnRequest` (`turn_runner.py:36-53`) | Optional `tool_trajectory` collector field, default `None` — exactly the `progress_emitter` precedent (`turn_runner.py:53`) |
| `build_agent` (`agent.py:131-166`) | Optional collector kwarg; when supplied, its strands adapter joins `hooks` beside budget guard + progress hook and reads `tool_use` input / after-call result per §A.1.1 (lazy strands import discipline unchanged — core stays strands-free, adapter built inside the lazy factory, `progress.py:286-346` precedent) |
| `StrandsTurnRunner.run` | Passes the collector through (like `progress` at `turn_runner.py:183-185`); copies the retained entry list into the new `TurnOutcome.tool_calls` field (default `[]`) |
| `TurnOutcome` (`turn_runner.py:56-65`) | New field `tool_calls: list[dict] = field(default_factory=list)` with the §A.1 shape; dataclass defaults keep every existing constructor/fake working |
| `_finalize_turn` (`main.py:338-383`) | Optional `tool_calls_payload` kwarg mirroring `commits_payload`/`blocked_payload` (`main.py:346-347,373-378`): when given, verbatim into the trace; when `None`, computed from `outcome.tool_calls` |
| Worker `_complete_claimed` (`worker.py:390-453`) | Passes `outcome.tool_calls` into the shared finalize, exactly as it already passes commits/blocked payloads |
| Worker failure paths (`worker.py:356-377,504-521`) | `_record_failed_trace` gains the collector's retained-prefix list when the `TurnRequest` collector exists (the worker constructed the request, so the list survives a runner exception); reap paths with no runner (stale/missing session) record `[]` — honest absence, never invented calls |
| Sync `/chat` finalize | Same `_finalize_turn` path; the sync caller passes its request collector the same way |

### A.3 TRACE record + read shape

- `"tool_calls"` joins `_RECORD_FIELDS` (`traces.py:26-35`) as an
  additive field. Both stores inherit it: in-memory deep-copies
  verbatim; Dynamo converts numbers recursively (already the
  mechanism, `traces.py:106-127`) — **no infra change** (same
  table, same grants, no new route; TRACE `put_item`/`Scan`
  already granted on both buyer stacks, Plan 59 §D-D).
- Pre-enrichment records have no `tool_calls` key: readers
  default `[]` (Plan 69 pre-enrichment tolerance precedent).
  `GET /traces` and `GET /admin/traces` responses gain the field
  per record with **no other shape change** — own-scope fixed
  limit **20 stays** (Plan 69 §D-D; D4 notes the alternative).
  Trace detail for expandable messages needs **no new endpoint**:
  the frontend joins by `task_id` (§B.3).
- Audit/logging unchanged: fingerprint-only (`traces.py:55-73`);
  tool names never enter log lines.

### A.4 Wire invariants (hard constraints)

1. `POST /chat` and poll response bodies are **byte-unchanged**:
   `tool_calls` rides `TurnOutcome` internally and into TRACE
   only — never into `_chat_response`/`_poll_outcome`
   (four-key poll outcome pinned, `main.py:386-394`).
2. Cap/spend semantics unchanged: `spend_total_usdc` remains
   `cap − remaining` after release (settled spend). Per-tool
   `spend_usdc` is the published price of done paid calls;
   the sum of done paid entries equals settled spend modulo
   reservations released at finalize — the TRACE total stays
   the ledger truth, per-tool values are attribution, never a
   second accounting source (ADR 0001 posture).
3. Capture failure can never break a turn or a trace write
   (callbacks swallow, `progress.py:317-330` precedent;
   truncation degrades, §A.1).
4. Import discipline unchanged: importing `traces`/collector
   core constructs nothing and imports no strands/boto3
   (`traces.py:7-9`, `progress.py:1-15` precedents).

### A.5 Slices and sequencing vs in-flight work

| Slice | Contents | Files (expected touch) |
|---|---|---|
| **BE-1 backend enrichment** | Collector core + strands adapter (params allowlist + bounded result per §A.1.1), `TurnRequest`/`TurnOutcome` plumbing, `_finalize_turn` payload, worker pass-through + failed-trace list, `_RECORD_FIELDS += tool_calls`, bounds constants, backend tests + root mirrors | `traces.py`, new collector module, `agent.py`, `turn_runner.py`, `main.py`, `worker.py`, tests |
| **FE-1 widget restructure** (§B.4) | Direct-open Sheet, widget-as-header, `Sair` relocation; **no dependency on BE-1** | `apps/web/**` (`AccountSheet.tsx`, `UserWidget.tsx`, `App.tsx` wiring, styles, tests) |
| **FE-2 split view** (§B.1–B.3) | Traces icon entry, split layout, colored chips, expandable turns, auto-refresh trigger; consumes `tool_calls` additively (absent ⇒ no chips, rows still render) | `apps/web/**` (`App.tsx`, `TracePanel.tsx` → split pane, `types.ts`, styles, tests) |

**Sequencing / disjointness (Plan 19):** the state-syncback
backend slice reported in flight touches `turn_runner.py` /
`worker.py` / `progress.py` — the **same seams BE-1 must plumb**
(`TurnRequest` construction in `worker.py:344-354`, runner
pass-through, hook registration). BE-1 is therefore **sequenced
after state-syncback merges** (or explicitly rebased onto it by
the coordinator); it is not parallel-safe against it. FE-1 is
file-disjoint from both (`apps/web/**` only) and may run in
parallel with BE-1 once §D freezes. FE-2 depends on the BE-1
*shape* only — its tolerant read (`tool_calls?`) lets it land
before or after BE-1, but acceptance screenshots (§C) need BE-1
live data. Recommended order: **freeze §D → BE-1 (+ FE-1 in
parallel) → FE-2**. One human freeze gate at a time across
sessions (coordinator marshals, Plan 19).

New-module recommendation: put the collector core in the new
module `apps/buyer-api/src/buyer_api/tool_trajectory.py`
(strands-free core + lazy adapter, mirroring `progress.py`
structure) rather than inside `progress.py` — keeps BE-1's
diff out of the file state-syncback is most likely editing,
and the two hooks stay independently testable.

### A.6 BE-1 outcome (delivered on `slice/traces-be-enrichment`)

Delivered against frozen ACC-117/ACC-121 (`features/011`, PR #137)
on base `45fcf88`. Collector core:
`apps/buyer-api/src/buyer_api/tool_trajectory.py`
(`ToolTrajectoryCollector`, strands-free; adapter
`ToolTrajectoryHook` hoisted to module level in
`tool_trajectory_hook.py`, lazily imported by the factory so
importing the collector module pulls no strands/boto3 — the hoist
was required so mutmut's trampoline executes adapter mutants).
Plumbing: `TurnRequest.tool_trajectory` →
`build_agent(tool_trajectory=...)` hook after budget+progress →
`TurnOutcome.tool_calls` → `_finalize_turn(tool_calls_payload=...)`
in both the sync `/chat` caller and worker `_complete_claimed`;
worker exception/deadline failed traces carry the collector's
retained entries. `traces.py`: `_RECORD_FIELDS` gains `tool_calls`,
`TRACE_TOOL_CALLS_MAX_CHARS=60000` tail-drop guard applied at both
stores' `record()`; read path tolerates absent field (legacy
records list without the key). Synthetic entry example:
`{"seq":2,"tool":"shipping_quotes","kind":"paid","outcome":"done","spend_usdc":0.02,"params":{"store":"LojaX","postal_code":"01310","cart":[{"product_id":"P1","qty":1}]},"result":"{\"seller\":\"LojaX\"}"}`.
Bounds enforced: 64 retained prefix, result ≤500 chars, params
≤250 serialized chars (sequential admission, compact dumps),
fragment ≤60000; `customer_profile` dropped whole,
`get_checkout_context` result always `null`. Chat/poll wire and
stored poll outcome byte-unchanged (zero diff).

Gates (aggregate `./scripts/gates/check.sh`, freeze run):
`PASS test / PASS lint / PASS complexity / PASS deps /
PASS duplication (0.76%) / PASS mutation (survived=0
unchecked=0)`; CRAP 0 functions at/over 10. Failure-driven loop-backs
during the slice: coder-capacity 1, cleaner-capacity 1,
finalize-kwargs mirror 1, mutation-survivors 2 (hardender root
tests — mutmut runs only root `tests/**` — then coder hoist +
equivalent refactors), mutation-unchecked 1 (direct-import root
adapter tests repaired mutmut mapping), qa-capacity 1. Independent
QA verdict: PASS on every ACC-117 clause and the ACC-121 backend
leg through public interfaces. Recorded risk: the 60000 guard is
measured on the pre-write compact serialization; Dynamo read-back
converts ints to floats (`seq` 1 → 1.0), which can inflate a
collector-bypassing staged fragment past 60000 — every record the
turn path can produce (≤64 entries) measures ≤54,840 on read-back.
`features/` step bindings for ACC-117/121 remain a later slice
(scenarios collect as skips meanwhile); no live run in this slice
(coordinator deploys and verifies).

## B. Frontend design

### B.1 Split layout and the ratio decision

- Toggle state `tracesOpen` lives in `App` (authenticated shell).
  Closed: chat takes the full main width exactly as today
  (zero layout delta — ACC-108…114 geometry untouched).
- Open (desktop ≥ 768px): the main pane becomes a two-column
  grid, **chat first, traces second**, each pane independently
  scrollable; the chat scroller keeps its full height contract
  (MessageScroller owns its viewport, Plan 78 §2 — the split
  narrows the column, never re-parents the scroller).
- **Ratio (D1, recommendation):** interpret the human guess
  literally — traces width ≈ 0.75 × chat width — as
  `grid-template-columns: 4fr 3fr` (chat 57% / traces 43% of the
  main pane; 3/4 = 0.75 exactly). Rationale: at 1280px the chat
  column keeps ~730px (composer + bubbles readable, ACC-113
  anchoring unaffected — it is height-driven); traces get ~550px
  for dense rows (task id mono + chips + spend line). At 1024px:
  ~585px / ~440px — still comfortable. The alternative reading
  (traces = 70–80% of *total* width) would squeeze chat to
  256–385px and break the composer; rejected unless D1 rules
  otherwise. **Flagged assumption:** the human's "70–80% of chat
  width" is read as a ratio to chat, not a share of total.
- Min-width guard: below `768px` viewport the grid collapses
  (§B.2); no horizontal scroll at any width; panes use
  `min-width: 0` so long mono task ids truncate inside their row,
  never widen the grid.
- A visible divider (existing hairline token) separates panes;
  no drag-resize in this slice (fixed ratio; a resizer is a
  recorded follow-up, not scope).

### B.2 Responsive collapse at 390px

At `≤767px` the open split becomes a **stacked column** inside
the same main pane: chat pane first at `45dvh`, traces pane
below flexing to fill the rest, each scrolling internally. Both
remain visible/interactive (no modal, no overlay, no lost chat
state); the traces toggle closes back to full-width chat. The
stacked order keeps the just-sent turn visible above its trace
row. (Overlay alternative recorded in D6.)

### B.3 Traces pane: entry, rows, colors, expansion, refresh

**Entry.** Own icon toggle in the app header, immediately left
of `UserWidget`: lucide `Activity` icon (named-export precedent:
`import { ActivityIcon } from "lucide-react"`, `sheet.tsx:15`
pattern; `lucide-react` 1.91.0 already pinned — no new dep).
`aria-pressed={tracesOpen}`, `aria-label` pt-BR `"Traces"`,
visible on-canvas tooltip via `title` ("Traces"). Pressed state
uses the brand-blue token surface (accent reserved for chrome,
never for data chips — §B.3 colors).

**State ownership.** `useTracesState` lifts out of
`AccountSheet` into an owner mounted **only in the authenticated
branch** of `App` (same mount lifecycle the hook has today via
`AccountSheet`, `AccountSheet.tsx:62-64` — no fetch with an
empty token, no leak across accounts; `tokenEpoch` reset
semantics unchanged). The split pane and the auto-refresh
trigger (§B.3) both consume this one owner. Sheet close/reopen
still never refetches (Plan 78 §7.1 law, traces leg).

**Auto-refresh.** `App.performTurn` terminal poll results
(`completed`/`failed`/`not-found`/`other-error`/`capped` —
every `pollChatTask` terminal kind) invoke the traces reload
after the turn state settles, **iff the split is open**; when
closed, no fetch fires and the next open loads fresh (open
always calls `loadTraces`). Reload preserves visible rows
while in flight (Plan 69 §D-F refresh posture: stale rows stay,
button disabled, in-flight guard ref). **WS seam (later, S5c):**
the terminal progress frame (Plan 67 Q12 pointer+poll, Plan 78
§3.5 slot) will call the same reload callback — one seam,
two triggers; this slice implements the poll-terminal trigger
only and does not touch the WS wiring.

**Manual refresh.** Circular icon button in the pane header:
lucide `RefreshCwIcon`, `aria-label` pt-BR `"Atualizar traces"`,
disabled while `submitting` (existing guard). The current text
button "Atualizar" (`TracePanel.tsx:137-144`) is replaced by
this icon button + sr-only text (accessible name stays
pt-BR).

**Rows.** Newest-first (server order, unchanged). Per turn:

- Head line: `created_at` verbatim (mono), `status` badge
  (existing `.status-badge`), and **spend per turn only**:
  `Gasto do turno: <spend_total_usdc> USDC` via `String(value)`
  — no rounding, no client arithmetic (Plan 64 §D4 convention;
  format decision D3). **`Teto:` cap line is deleted** and no
  cross-turn total is ever summed or displayed (human law:
  NO total budget). `task_id` mono line retained.
- **Tool chips** (from `tool_calls`, §A.1), in `seq` order:
  chip text = tool name; paid chips append the published price
  (`0.03 USDC`), free chips show no amount. Color classes map
  to **existing semantic tokens only** (zero-raw-values law,
  Plan 78 §7.4 — bridge aliases resolved at coder time against
  `design/identity/tokens.css`; if a semantic green/yellow
  token does not exist, the coder stops and escalates rather
  than inventing hex):

  | Chip state | Color | Semantics (Plan 79) |
  |---|---|---|
  | `kind=free`, `outcome=done` | **green** | GREEN phase: free catalog/context/commit tools, zero spend |
  | `kind=paid`, `outcome=done` | **yellow** | BLUE phase spend — yellow, **not blue**: brand blue is the app accent and must not be spent on data (human ruling §0) |
  | `outcome=blocked` (any kind) | **red** | Budget block / error — red is reserved for errors (§0) |

  Text is never color-only: the chip also carries a kind/outcome
  suffix for screen readers (`aria-label` "…grátis"/"…pago"/
  "…bloqueado", pt-BR) so color is reinforcement, not the signal.
- Commits/blocked lists render as today (`.commit-chip`/
  `.blocked-row` verbatim shapes, Plan 64 §D4) — now inside the
  expanded region (below) rather than always-visible. Inside the
  expansion, each tool chip may additionally show its bounded
  `params` scalars and `result` snippet (verbatim, mono,
  truncated display with no client-side re-truncation logic —
  the backend bound is the contract); absent fields render
  nothing.
- Empty state copy unchanged: `Nenhum trace encontrado`
  (`TracePanel.tsx:151`). Error taxonomy unchanged (401 →
  `onError` session-expired; 403 → `Apenas administradores`
  local; 422 fields; generic copy otherwise — `TracePanel.tsx:96-109`).

**Expandable messages per turn.** Each row head is a disclosure
button (`aria-expanded`, vendored `ui/collapsible` already in
tree from P1) revealing, for the turn with matching `task_id`:

- the **user message** as plain text (markdown law: user text
  never parsed, Plan 78 §7.5) with the authored label `Você`;
- the **assistant reply** rendered through the existing
  `TurnOutcomeView`/`AgentMarkdown` path (bare markdown, no new
  renderer) using the joined turn's response;
- commits + blocked (above) inside the expansion.

Join source: the **active conversation's loaded turns**
(`LocalTurn.taskId`, set from poll completion at
`App.tsx:463` and from history projection) matched against
`trace.task_id`. Assistant history entries already carry
`task_id` server-side (Plan 69 §D-C, `worker.py:476`), so
restored conversations join identically. When the trace's turn
is not in the loaded conversation (e.g. an older session),
the expansion shows the chips/commits/blocked plus fixed copy
`Mensagem não carregada nesta conversa.` (pt-BR, D7) — never a
cross-session fetch invented in this slice. Expansion state is
local React state per row; collapsing never refetches.

**Pane header.** Title `Traces` (existing word) + the circular
refresh button; no totals, no caps, no filters (Plan 69 removed
user/limit inputs — they stay removed).

### B.4 User-widget restructure (direct-open, widget-as-header)

This **reverses Plan 78 F2** (avatar-menu). Human ruling §0.2 is
recorded here as the superseding decision; §C carries the
ACC-115 amendment.

- **Trigger:** `UserWidget` in the app header becomes the Sheet
  trigger directly (`SheetTrigger asChild`, controlled
  `sheetOpen` — the Plan 78 §5.3 fallback tree, now promoted to
  the primary path). One click opens the panel; no menu
  intermediate. The `DropdownMenu` component leaves
  `AccountSheet` entirely (vendored `ui/dropdown-menu` stays in
  tree unused by this surface — dead-code disposition rides the
  cleaner gate; no vendored file is edited).
- **Widget-as-header:** inside `SheetContent`, the **first
  element is the widget identity row** — same markup/classes as
  the collapsed widget (avatar initial, email/`Sessão ativa`,
  `Administrador` badge, `UserWidget.tsx:42-51`) rendered as a
  static (non-button) row aligned to the sheet's top edge, so
  the open panel reads as *the widget, expanded* rather than a
  titled drawer. Concretely: `UserWidget` gains a presentational
  variant (same component, `interactive={false}` renders the
  identity row as a `div` with the `.user-widget` classes minus
  button semantics; chevron dropped in the static variant — it
  signals "opens a menu" today and would lie in the header).
  The sheet's `SheetTitle` "Painel" (`AccountSheet.tsx:140`) is
  **removed** — the widget row is the header; Radix a11y keeps a
  visually-hidden `SheetTitle`/`SheetDescription` pair for the
  dialog name (sr-only "Painel do usuário", existing copy at
  `AccountSheet.tsx:144-146`).
- **Alignment:** the Sheet is the vendored right drawer; on
  desktop it opens flush to the right edge where the header
  widget sits, so the static widget row lands directly below/
  continuous with the trigger's position — "panel aligned with
  widget" (§0) with zero custom positioning. No transform hacks
  against Radix behavior (adapt principle, Plan 78 §12).
- **Sections remain** (order/copy unchanged): `Configurações`
  (`SettingsPanel`), `Convidar usuário` (admin only,
  `AdminInvitePanel`). **`Traces` section leaves the Sheet**
  (D2 to confirm): the `panel-traces` `CollapsiblePanel` and its
  menu item are deleted; traces live only in the split view
  (§B.3). Section-toggle focus machinery (`openSection`,
  pending-focus ref, `AccountSheet.tsx:68-98`) is deleted with
  the menu — Radix default focus (close button) on open.
- **Sole `Sair`:** singularity preserved, location amended
  menu → **bottom of the Sheet** below the sections (single
  `Sair` button wired to App-owned `handleSignOut`,
  `App.tsx:302-307`). Exactly one in the opened surface, zero
  in DOM while closed (Sheet content unmounts — Plan 78 §4.2).
  Placement inside the sheet vs. elsewhere is D5.
- **Collapsed state unchanged:** header widget render copy,
  avatar/badge, and placement are byte-identical when closed
  (human law §0). `aria-haspopup="dialog"` + Radix
  expanded/controls-while-open replace the retired menu pins
  (Plan 78 §5.2 table, retired column — now the active column).
- **State persistence law unchanged:** settings/invite hooks
  stay lifted above the Sheet (`AccountSheet.tsx:58-64`); traces
  ownership moves per §B.3. Dirty drafts survive close/reopen
  exactly as ACC-115 requires today.

### B.5 ACC-115 amendment proposal (PROPOSED — frozen file untouched)

The frozen ACC-115 (`features/011-shadcn-chat-surface.feature:77-83`) pins the F2 menu
path (via Plan 78 §12.3). Human direction §0.2 supersedes F2.
**Proposed amended text for human refreeze** (coordinator writes
`features/011-shadcn-chat-surface.feature` as its own gated act after freeze — pattern of
Plan 78 §8; this specifier does not edit the frozen file):

```gherkin
  @ACC-115
  Scenario: Panel state survives direct Sheet open, widget-headed
    Given a signed-in user with the widget in the app header
    When the user activates the widget
    Then the side panel opens directly as an overlay sheet
    And the widget identity row is the topmost element of the panel
    And no menu appears between the widget and the panel
    Given the user typed an unsaved settings value
    When the panel is closed and reopened via the widget
    Then the unsaved value is still present
    And exactly one "Sair" control exists in the opened panel
    And no "Traces" section exists inside the panel
```

The dirty-draft sentence and sole-`Sair` sentence of the frozen
scenario carry over verbatim in substance; the menu-binding
sentences are replaced by direct-open/widget-header sentences.
Until refreeze, ACC-115 as frozen remains the binding acceptance
and **no FE-1 coder slice starts** (ADR 0005 item 3).

### B.6 Session-filtered traces outcome (slice/traces-session-filter)

Delivered on `slice/traces-session-filter`: TRACE records gain an
additive `session_id` (present only when known) threaded through the
sync `_finalize_turn` caller, worker success (`_complete_claimed`), and
every worker failure path (`_record_failed_trace`/`_fail_task`,
including session-unavailable, execution-failed, deadline, and stale
reap). `GET /traces` filters by owner AND exact `session_id` match:
unknown or other-owner sessions return 200 `[]` (no existence leak),
blank `session_id` returns 422 `Invalid session_id`, and the envelope
stays `{traces,count,limit:20,user_id:sub}` with no session echo.
Legacy records without `session_id` are excluded when filtered and
included unfiltered; `GET /admin/traces` is unchanged (rows additive
only). Frontend: the split fetches the active conversation's session,
a null/blank session short-circuits to the empty state
(`Nenhum trace nesta conversa ainda`) with no fetch, switching
conversations while open refetches via a conversation-id-keyed effect,
and stale in-flight responses are discarded (with one retry in
`finally` when the session changed mid-flight). ACC-118..121 legs
unchanged in substance. Tests: backend store/endpoint/worker pins and
frontend apiClient/TracePanel/App pins updated for the explicit
session argument, empty copy, and seeded-session setups.

### B.7 Per-tool enable/disable toggles (slice/tool-toggles)

Working spec for `slice/tool-toggles` (branch
`slice/tool-toggles` @ `af932c4`). Human approval gate **PASSED**
(relayed live human request: per-tool enable/disable toggles in
the config panel, Free/Paid sections, paid shows price).
`features/**` is **immutable** in this slice: **no ACC covers
toggles and no Gherkin delta is proposed**; acceptance is this
section plus the supplement tests in B.7.6, with frozen
ACC-001…066 required to stay green via the pinned gates.

#### B.7.1 Tool catalog (backend, single source)

One backend-only catalog, in this exact order (7 tools):

| # | id | kind | `price_usdc` |
|---|---|---|---|
| 1 | `get_checkout_context` | `free` | `null` |
| 2 | `commit_order` | `free` | `null` |
| 3 | `clear_product_lock` | `free` | `null` |
| 4 | `product_catalog` | `free` | `null` |
| 5 | `aggregator_coupons` | `paid` | `0.01` |
| 6 | `store_applicable_coupons` | `paid` | `0.03` |
| 7 | `shipping_quotes` | `paid` | `0.02` |

- Free ids are exactly `[get_checkout_context, commit_order,
  clear_product_lock, product_catalog]`, in that order.
- Paid ids are the keys of `TOOL_PRICES_USDC` (`hooks.py`) in
  dict order: `aggregator_coupons 0.01`,
  `store_applicable_coupons 0.03`, `shipping_quotes 0.02`.
- Prices come **only** from `TOOL_PRICES_USDC`, converted with
  `float(Decimal)`; free tools carry `price_usdc: null`. No
  other price literal is introduced anywhere.

#### B.7.2 Settings storage (`stores.py`)

- `AccountSettings` gains `disabled_tools: list[str]`, default
  `[]` (all enabled).
- A stored Dynamo item **absent** the field reads as `[]`
  (backward-compatible; no migration).
- `DynamoSettingsStore.save` persists `"disabled_tools"` in the
  same user-settings item, as a **copy** of the list (later
  mutation of the in-memory list never aliases the stored one).
  `InMemorySettingsStore` semantics are unchanged besides
  carrying the field verbatim.

#### B.7.3 Normalization and validation (write path)

Supplied `disabled_tools` (PUT `/settings`) are normalized
before storing:

- **Deduped and ordered by catalog order** (B.7.1), regardless
  of supplied order or repetition.
- **Unknown id → 422.** The `detail` names every unknown id;
  stored settings are **unchanged** (no partial write of any
  field in that request). A non-string entry is unknown and is
  named via `str(entry)` in the detail.
- Explicit `[]` = all enabled (stored as `[]`).
- PUT `/settings` is partial-merge: an **absent** key keeps the
  stored value; a **present** key (including `[]`) replaces it.
  This applies to `disabled_tools` exactly as to every other
  field. Reads (GET `/tools`, GET `/settings`) never 422:
  stored ids outside the catalog (e.g. a retired tool in a
  legacy item) are ignored on read.

#### B.7.4 Endpoints

- `GET /settings` and the PUT `/settings` echo gain
  `disabled_tools`: the normalized list, as a copy.
- New `GET /tools`:

  - Auth: same JWT dependency + own-`sub` scoping as
    `/settings`. Unauthenticated → **401 before any store
    read**.
  - Response: a **bare JSON array** (no envelope), in catalog
    order, of objects
    `{id, kind: "free"|"paid", price_usdc: number|null, enabled: bool}`.
  - `enabled` = the id is **not** in the caller's normalized
    `disabled_tools` (B.7.3 read rule).

#### B.7.5 Enforcement per turn

- `build_agent` gains a `disabled_tools` parameter, default
  empty; empty (the default) yields a tool list **identical
  to today** (byte-identical offering).
- Filtering applies to the free trio, `product_catalog`, and
  the paid transformed tools alike — **`commit_order` is
  toggleable** like every other tool. A disabled tool is
  simply not offered to the model.
- **Order:** the disabled filter runs **after profile
  resolution**, and a disabled id never triggers an
  unresolved-profile error (resolution failures may only
  surface for enabled tools). Disabling a paid profile tool
  is therefore a valid, silent state.
- Plumbing: `TurnRunner` passes
  `settings_snapshot.disabled_tools`; `main._settings_snapshot`
  copies the list; the worker's `_settings_from_record`
  rebuilds it from the stored TASK `settings_snapshot`
  (absent or non-list → `[]`).
- `prompts.py` and traces are **untouched**: disabled tools
  are not offered, so they cannot be called or traced.

#### B.7.6 Acceptance supplements (exact-value tests, not ACC)

Model-written supplement tests must pin, with exact values:

1. **Schema:** absent field → `[]`; empty roundtrip; Dynamo
   save/load roundtrip preserves `disabled_tools` as a copy;
   unknown id → 422 naming the id with stored settings
   unchanged; supplied duplicates + shuffled order store the
   deduped, catalog-ordered list; explicit `[]` clears.
2. **`/tools`:** exact 7-entry catalog vs `TOOL_PRICES_USDC`
   (ids, order, kinds, `float(Decimal)` prices, free `null`);
   `enabled` flags track the caller's `disabled_tools`;
   unauthenticated → 401 with no store read.
3. **Agent filter:** a disabled tool is absent from the
   offered tools for each of free, catalog, paid, and
   `commit_order`; default (empty) offering is identical to
   today; disabling a paid profile tool does not raise.
4. **Regression:** frozen ACC-001…066 stay green via the
   pinned gates (behavior + mutation + coverage + CRAP < 10 +
   dependencies); no `features/**` file changes.

#### B.7.7 Frontend (`apps/web` only)

- **Types/client:** `SettingsPayload.disabled_tools: string[]`;
  `SettingsPatch.disabled_tools?: string[]`; new
  `ToolInfo {id, kind, price_usdc, enabled}`; `loadTools(token)`
  in `apiClient` performs `GET /tools`.
- **Loading:** `useSettingsState` loads settings **and** tools
  together on mount and on `resetEpoch`, using the same token
  resolution as the existing settings load.
- **Rendering:** a `"Ferramentas"` group inside the settings
  panel with subsections `"Gratuitas"` then `"Pagas"` (grouped
  by `kind` only). Paid row text includes
  `US$ X,XX por uso`, formatted from `price_usdc` (2dp, comma
  decimal separator); free rows show no price. Row label =
  the tool `id` **verbatim**. One switch per tool:
  `role="switch"`, `aria-label` containing the id.
- **Toggle semantics:**

  1. Optimistic flip of that row's switch.
  2. Immediate `saveSettings({disabled_tools: <new list>})`
     with **only** that key — other dirty fields are untouched
     and the echo must not adopt over them. The new list is
     in catalog order (the last `/tools` order).
  3. Success: adopt `echo.disabled_tools` (present echo wins;
     absent echo keeps the optimistic catalog-ordered list),
     clear tool-dirty.
  4. Error: rollback to the previous disabled list and route
     through the existing `onError` path (401 → sign-in path);
     never claim saved.
  5. All settings controls stay disabled while
     `loadState !== "loaded"` (existing rule) **and** while a
     toggle save is in flight (toggles are sequential: a
     second flip waits for the first to settle).
  6. The existing `Salvar` flow for all other fields is
     unchanged.
- **No frontend-hardcoded prices or tool ids** beyond
  rendering what `/tools` returns (grouping by `kind` is the
  only client-side catalog knowledge).

**Ambiguities resolved here (specifier, simpler
behavior-preserving option):** (i) §B.7 is inserted after §B.6
and before §C (the doc's structural append point), not at EOF
after the Handoff block; (ii) disabled ids never raise
unresolved-profile errors (B.7.5) — the only reading under
which "filter after resolution" cannot fail a turn; (iii)
unknown stored ids are ignored on read, rejected only on
write (B.7.3); (iv) an echo absent `disabled_tools` keeps the
optimistic list instead of rolling back a successful save
(B.7.7). The coder decides only seam names and local state
mechanics inside these semantics.

#### B.7.8 Session star/favorite (slice/session-star)

Working spec for `slice/session-star` (branch
`slice/session-star` @ `e2a396a`, after tool-toggles #170).
Human request (approved via coordinator): favorite/pin a
session with a small 5-point star — grey outline when off,
yellow fill when on — bookmarking chats to surface easily,
starred-first ordering. `features/**` is **immutable** here,
exactly as in B.7: **no ACC covers starring and no Gherkin
delta is proposed**; acceptance is this section plus the
supplement tests in the last bullet group below, with frozen
ACC-001…121 required to stay green via the pinned gates
(behavior + mutation + coverage + CRAP < 10 + dependencies;
ADR 0005). No renumbering anywhere.

**Backend store (`stores.py`):**

- `SessionRecord` gains a last field `starred: bool = False`
  (after `title`). `_session_copy` carries it verbatim.
- `_session_from_item` reads stored `starred`: stored `True`
  ⇒ `True`; absent or anything else ⇒ `False`. Schema-v1
  compatible, verified against the code: the gate
  (`int(schema_version) > 1` ⇒ `ValueError`, `stores.py:344-346`)
  tolerates an absent `starred` because the field is simply
  never read today; absent ⇒ `False` mirrors the task-ledger
  analogue `_schema_version_from` (absent = 1, `tasks.py:69-74`).
  No migration, no schema bump.
- `DynamoSessionStore.create` item includes `"starred": False`
  (native bool). `DynamoSessionStore.save` SET list gains
  `starred = :starred` (native bool value) so a later turn
  write-back can never drop a toggle. Values are stored as
  native Dynamo BOOL, never as numbers/strings.
- Sort: `_sort_sessions_desc` becomes **starred-first, then
  `updated_at` desc, then `session_id` desc** tiebreak —
  key `(starred, updated_at, session_id)`, `reverse=True`.
  Tie behavior, explicitly: two starred sessions order by
  `updated_at` desc (newest first); equal `updated_at`
  (within either group) orders by `session_id` desc —
  deterministic, no insertion-order dependence.
  `SessionStore.list_by_owner` docstring and the
  `_sort_sessions_desc` docstring are updated to state this.

**Backend endpoint (`main.py` only):**

- **Choice: `PATCH /sessions/{session_id}`** with JSON body
  `{"starred": bool}` — required field, pydantic model in
  `main.py` beside `SettingsRequest`, with
  `ConfigDict(strict=True)` so `starred` must be a JSON bool
  (strictness is load-bearing: without it `"true"`/`1` would
  coerce). Missing or non-bool `starred` ⇒ framework **422**.
  Not `POST .../star`: PATCH-with-body is the state-set
  verb and keeps the resource URL canonical.
- Handler is appended immediately after `GET
  /sessions/{session_id}` (after `main.py:1110`, before
  `GET /traces`). `GET /tools` (`main.py:987`) is untouched.
- Own-scope, existence-oracle-free: auth dependency +
  `_require_sub` first (401 before any store read), then
  store `get`. **Nonexistent AND other-owner both ⇒ 404
  `{"detail": "Session not found"}` with identical bodies.**
  This is a deliberate deviation from `GET /sessions/{id}`,
  whose foreign case is 403 via `_resolve_session`
  (`main.py:204-207`): the star endpoint must not leak
  existence, so it does not reuse `_resolve_session`.
- Store faults (including the unsupported-schema `ValueError`
  from `_session_from_item`) ⇒ generic 500 via the existing
  `_session_unavailable()` / `_log_session_unavailable()`;
  seam text never leaks into the response or the log line.
- Persist: `record.starred = <body value>`, then
  `session_store.save(record)` (CAS). Bounded retry on
  `SessionVersionConflict`: re-`get`, re-check own-scope
  (a record that became foreign/vanished mid-retry ⇒ the
  same 404), re-set, save — **max 3 attempts**, then generic
  500. Documented side effect: `save` bumps `version` and
  `updated_at`, so a newly starred session sorts newest
  within the starred group on the next list.
- Response **200**: `_session_summary(saved)`. `_session_summary`
  gains `"starred": record.starred` (bool), so `GET /sessions`
  exposes `starred` and inherits the new starred-first order
  via `list_by_owner`. `GET /sessions/{session_id}` detail is
  **unchanged** (no `starred` key in the detail body).

**Frontend (`apps/web` only):**

- `types.ts`: `SessionSummaryView` gains `starred?: boolean`
  (absent ⇒ `False` tolerance, the B.7.7(iv) toggle-echo
  precedent). `apiClient.ts` gains
  `setSessionStarred(token, sessionId, starred)` ⇒
  `PATCH /sessions/{encodeURIComponent(sessionId)}`, JSON
  body `{"starred": starred}`, bearer via the existing
  `requestJson(path, init, token)` seam (`apiClient.ts:90-94`),
  returning the summary payload type.
- `AuthoredIcons.tsx`: new `StarIcon` following the
  `ActivityIcon`/`CopyIcon` precedent (authored shell, path
  data only). The lucide `"star"` path data must be
  verified by the coder against the installed
  `lucide-react@1.91.0` `star.mjs` at implementation time
  (package confinement to `ui/**` unchanged; this worktree
  has no `node_modules`, so the check belongs to the coder's
  post-install pass — no path literal is frozen here).
  Fill seam (specifier picks the simpler option):
  `AuthoredIconShell` gains an optional `fill` prop,
  default `"none"` (existing icons byte-unchanged);
  `StarIcon` takes a filled flag and passes
  `fill="currentColor"` when on, `"none"` when off.
- `ChatPanel.tsx`: `LocalConversation` gains
  `starred?: boolean`. Each session-list row renders a star
  `<button>` as a **sibling** of the `conversation-item`
  button inside the same `<li>` (never nested — invalid
  interactive-in-interactive), in a flex row. The star is
  **always rendered** in every row; `disabled` iff
  `sessionId === null` (a placeholder was never persisted
  server-side and cannot be starred). `aria-pressed={starred}`,
  `aria-label` pt-BR exactly `"Favoritar conversa"` (off) /
  `"Desfavoritar conversa"` (on); `title` carries the same
  string. Click ⇒ `props.onToggleStar?.(conversation.id)`;
  `ChatPanelProps.onToggleStar` is optional, so existing
  renders/tests without the handler are unaffected. Clicking
  the star must **not** select the conversation.
- `App.tsx`: hydrate stubs set `starred` from
  `summary.starred ?? false` (`hydrateSessions` stub map).
  `onToggleStar`: optimistic flip of that conversation's
  `starred` plus a **stable starred-first partition** of the
  conversations array (starred group first, relative order
  preserved within each group — an in-place move, because
  the hydrate merge only appends fresh stubs and never
  reorders or updates existing ones, verified at
  `App.tsx:240-276`). The next backend hydrate is
  authoritative; its within-group `updated_at` order may
  differ from the optimistic partition — accepted, documented.
  On success, trust the server echo `starred` when present
  (absent echo keeps the optimistic value, B.7.7(iv)). On
  error, roll back by restoring the pre-toggle snapshot
  array wholesale (order + flags). On `ApiError` **401**,
  route through the existing session-expired funnel
  (`handleSessionExpired` → `clearSession()`, sign-in view —
  the same leg `hydrateSessions` uses via `backgroundError`)
  instead of rolling back. Epoch guard mirroring
  `hydrateSessions`: snapshot `tokenEpochRef` at toggle
  start; a settle arriving after an account switch is
  ignored entirely (no echo adoption, no rollback, no
  funnel). No error banner/toast for toggle failure.
  A placeholder (`sessionId === null`) never calls the API.
- `styles.css`: `.conversation-star` button chrome mirroring
  `.conversation-session-copy` (transparent, borderless,
  inline-flex). Colors are **bridge tokens only, zero raw
  values**: off ⇒ `color: var(--text-muted)` (grey outline,
  fill none); on (`[aria-pressed="true"]`) ⇒
  `color: var(--proof)` (gold `#e8b64c` semantic,
  `design/identity/tokens.css:47`) with the svg filled via
  `fill: currentColor` when filled ⇒ yellow/gold fill.
  Grey-off is `--text-muted` (`tokens.css:42`). svg sized
  like the copy-icon precedent (16px).

**Acceptance supplements (exact-value tests, coder-written
TDD-first; not ACC):**

- *Backend:* record default absent⇒`False`; Dynamo item
  without `starred` via `_session_from_item`/fake table ⇒
  `False`; toggle roundtrip in `InMemorySessionStore` **and**
  Dynamo-fake store (including a subsequent turn-style save
  preserving `starred`); `PATCH` own ⇒ 200 summary with
  `starred` true, then false; `PATCH` foreign ⇒ 404 body
  identical to nonexistent ⇒ 404; `PATCH` unauthenticated ⇒
  401 (store not read); `PATCH` missing/non-bool `starred` ⇒
  422; `GET /sessions` exposes `starred` and orders
  starred-first / `updated_at` desc / `session_id` desc —
  including an explicit equal-`updated_at` tie pin; update
  the existing exact-shape pin in `test_session_reads.py`
  (`set(summary) == {…}`) to include `"starred"`.
- *Frontend:* `ChatPanel` renders off (`aria-pressed`
  false, `Favoritar conversa`), on (`true`,
  `Desfavoritar conversa`), and placeholder disabled;
  star click calls `onToggleStar` with the conversation id
  and does not select; `App` hydrate stub with
  `starred: true` renders pressed; optimistic order move on
  toggle with no reload; rollback to snapshot order+state on
  API reject; success calls
  `setSessionStarred(token, sessionId, next)`; `apiClient`
  `PATCH` url escaped + method + JSON body + bearer.
- *Regression:* frozen ACC-001…121 stay green via the pinned
  gates; no `features/**` file changes. Gates are the
  principal's one later run — the specifier runs none.

**Touch scope (hard guard for the coder):** only
`apps/buyer-api` (`stores.py`, `main.py`), `apps/web`
(`types.ts`, `apiClient.ts`, `AuthoredIcons.tsx`,
`ChatPanel.tsx`, `App.tsx`, `styles.css`, plus their tests),
`tests/**` including `apps/buyer-api/tests`, and this
§B.7.8 note. Forbidden: `features/**`, `infra/**`,
`design/**`, `scripts/gates/**`, root manifests/lockfiles,
seller/shared packages, and the `GET /tools` handler.

**Ambiguities resolved here (specifier, simpler
behavior-preserving option):** (i) §B.7.8 is inserted
after §B.7.7 and before §C (the doc's structural append
point), not at EOF after the Handoff block; (ii) foreign ⇒
404 on the star endpoint, deviating from `GET`-detail's
foreign-403, because a single-purpose existence-oracle-free
verb must not confirm ownership probing; (iii) optimistic
ordering is a stable partition, not a refetch, because the
hydrate merge never reorders existing stubs — the next
hydrate remains authoritative; (iv) 401 on toggle follows
the existing session-expired funnel rather than rollback,
because a dead token invalidates the whole local slate, not
just the flip; (v) the shell `fill` prop defaulting to
`"none"` is the chosen seam over a parallel star-only shell,
because every existing icon stays byte-identical. The coder
decides only seam names and local state mechanics inside
these semantics.

## C. Laws audit + acceptance deltas + screenshots

### C.1 Which frozen ACCs/laws each change touches

| Change | Touches | Verdict |
|---|---|---|
| BE-1 `tool_calls` on TRACE | Plan 59 metadata-only record (fields additive); ACC-079…082 (Plan 59 **PROPOSED**, unfrozen) unaffected in substance; frozen ACC-001…090 buyer legs: chat wire byte-unchanged (§A.4) | Additive; zero-delta on frozen ACCs required; new proposal ACC-117 (below) |
| FE-2 split view + chips + expansion | ACC-108…114, ACC-116 (chat surface): closed state layout byte-identical; open state narrows chat column — scroller/bubble law (ACC-113/114) is height/role-driven, unaffected; new proposals ACC-118/119 | Zero-delta required on 108…114/116; verified by existing suites + QA probe |
| FE-1 widget direct-open | **ACC-115 amended** (§B.5): menu pins (`aria-haspopup=menu`, menu items, sole-`Sair`-in-menu location, `panel-traces-toggle` focus path) retired; dirty-draft + sole-`Sair` singularity + overlay-sheet sentences preserved | **1 amendment proposed**; human refreeze gate before FE-1 |
| FE-1/FE-2 state lifting | Plan 78 §7.1 state-persistence law: owners stay above Sheet; traces owner moves to authenticated-shell mount (§B.3) | Law preserved, mechanism relocated for traces only |
| Auth choke-points | `apiClient.ts`, `lib/auth*`, `lib/id-token.ts`, `app-config.ts`, `AuthScreen.tsx` **byte-frozen** (Plan 78 §7.3 sha list): BE-1/FE slices change none of them; FE-2 touches `types.ts` only (additive optional `tool_calls` on `TraceRecordView`, `types.ts:129-138`); `loadOwnTraces` signature unchanged | Untouched — pinned by existing suites |
| Markdown law | Expansion renders assistant via existing `AgentMarkdown` only; user text plain | Preserved (Plan 78 §7.5) |
| Token bridge zero-raw | Chip colors consume semantic tokens only (§B.3 stop-and-escalate); spend text via `String(value)`, no client arithmetic | Preserved (Plan 78 §7.4) |
| Own-scope privacy | Split shows **own** traces (`GET /traces`, sub-scoped); tool names never logged (Plan 59 audit posture); admin endpoint unchanged | Preserved (Plan 69 §D-G) |
| Poll contract | Auto-refresh triggers *after* existing terminal handling; `ChatPanel` still never sees `task_status` (Plan 78 §7.6); S5c WS seam noted, not wired | Preserved |

### C.2 Proposed Gherkin deltas (PROPOSED — human freeze gate)

Numbering: frozen max is ACC-116 (`features/011-shadcn-chat-surface.feature`); ACC-091…107
remain PROPOSED under Plans 63/62/68/69. This spec proposes the
next block **ACC-117…121** plus the **ACC-115 amendment** (§B.5)
— **6 deltas total (1 amendment + 5 new)**. Coordinator confirms
numbering at freeze.

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-115 (AMENDED) | Widget click opens Sheet directly, widget identity row topmost, no menu; draft survives close/reopen; exactly one `Sair`; no Traces section in panel | §B.4/§B.5; reverses Plan 78 F2 |
| ACC-117 | A turn calling free+paid+blocked tools records per-call `tool_calls` (seq, tool, kind, outcome, spend, allowlisted params, ≤500-char result) on its TRACE; `customer_profile`/`get_checkout_context` result/credentials never recorded; chat response unchanged | §A.1–A.4, §A.1.1 |
| ACC-118 | Traces split shows per-turn spend only (`Gasto do turno`), never a cap line or cross-turn total; paid chips carry the published price | §B.3; §0 law |
| ACC-119 | Traces icon toggles the split view; a turn row expands to its user/assistant messages joined by `task_id`; tool chips colored green=free / yellow=paid / red=blocked with text equivalents | §B.1–B.3 |
| ACC-120 | Chat terminal response auto-refreshes an open traces split with no manual action; the circular refresh button forces a reload | §B.3 |
| ACC-121 | Pre-enrichment traces (no `tool_calls`) render rows without chips and without error | §A.3 tolerance |

Zero-delta requirement: ACC-001…114 + ACC-116 unchanged by
BE-1/FE-1/FE-2 (ACC-115 via the §B.5 amendment only). If gate
evidence proves otherwise, stop and flag for freeze review —
coders never edit `features/**`.

### C.3 Screenshot plan (non-gating evidence, Plan 66 §5 shape)

Viewports `1280×800` + `390×844`, headless Chrome; DEV-token shim
+ local buyer-api with BE-1 data (or written QA waiver per Plan 72
precedent if live data unavailable — stated, not faked).

| # | State | Viewport |
|---|---|---|
| S1 | Chat full-width, traces closed (baseline parity) | 1280 + 390 |
| S2 | Split open: chat + traces panes, tool chips green/yellow/red visible, per-turn spend lines, **no totals** | 1280 |
| S3 | One turn expanded: user plain text + assistant markdown + commits/blocked inside | 1280 |
| S4 | Widget-as-header: Sheet open with widget row topmost (aligned right edge), sections below, sole `Sair` at sheet bottom | 1280 + 390 |
| S5 | Split open stacked (§B.2): chat 45dvh over traces pane | 390 |
| S6 | Refresh button state (in-flight disabled) mid-reload after a chat response | 1280 |

Judgment: ratio reads traces-dense/chat-readable; chip colors
match §B.3 table with proof-gold/blue confined to existing
chrome uses; no menu appears in any widget-open shot; focus
order into Sheet is Radix-native.

## D. Open human decisions (freeze gate — one at a time, coordinator marshals)

- **D1 — Split ratio.** *Recommend:* `4fr 3fr` (chat 57% /
  traces 43%; traces = 0.75 × chat width) per §B.1. Alternative
  reading: traces = 70–80% of total width (chat squeezed —
  rejected in §B.1). **Assumption flagged:** "70–80% of chat
  width" read as ratio-to-chat.
- **D2 — Traces leaves the Sheet sections.** *Recommend: yes*
  (human §0.1 gives traces its own entry/split view; keeping a
  second traces home in the Sheet would duplicate the surface
  and the auto-refresh owner). Confirm the `panel-traces`
  section + menu item are deleted, not kept as a mirror.
- **D3 — Spend-per-turn display format.** *Recommend:*
  `Gasto do turno: <String(spend_total_usdc)> USDC` per row head
  (no rounding, Plan 64 convention); paid tool chips append
  `0.03 USDC`-style published prices; free chips show no amount
  (their greenness carries it); **no `Teto:` line, no totals**
  (§0). Field name `spend_total_usdc` stays on the wire (it is
  per-turn by construction) — display copy only.
- **D4 — Enrichment bounds.** *Recommend:* `MAX_TOOL_CALLS = 64`,
  per-call result ≤ 500 chars + params ≤ 250 chars,
  `TRACE_TOOL_CALLS_MAX_CHARS = 60_000` tail-truncation
  (§A.1 math); own-traces limit stays **20** (Plan 69 §D-D — the
  split pane pages nothing; raising it is a separate decision).
  Confirm all constants or name alternates at freeze.
- **D8 — Params+result privacy scope (addendum §A.1.1).**
  *Recommend:* adopt bounded (a) with the §A.1.1 allowlist
  (`customer_profile` dropped whole, `get_checkout_context`
  result `null`) **including** `postal_code` + search
  `name`/`brand` in params — accepting that `GET /admin/traces`
  then exposes those scalars to admins for queried users.
  Alternative if declined: drop `postal_code`/`name`/`brand`
  from the allowlist (summary+seller-result still recorded),
  or fall back to summary-only (b).
- **D5 — Sole-`Sair` placement.** *Recommend:* bottom of the
  Sheet below sections (§B.4) — the only surface that exists
  when the menu is gone; singularity + App-owned handler
  unchanged.
- **D6 — Mobile split form.** *Recommend:* stacked column
  (§B.2, both panes visible, chat 45dvh) over a full-screen
  traces overlay (would hide chat + its just-sent turn).
- **D7 — Expansion when the turn is not loaded.** *Recommend:*
  fixed `Mensagem não carregada nesta conversa.` line (§B.3) —
  no cross-session history fetch in this slice. Alternative:
  lazy `GET /sessions/{id}` fetch per expansion (needs a
  trace→session mapping the TRACE record does not carry —
  `session_id` absent, Plan 69 §1 — so this would also be a
  BE-1 field decision).

### Freeze record — 2026-12-15 (human, via coordinator gate)

Frozen 2026-12-15. The §B.5 ACC-115 amendment and the §C.2
ACC-117…121 proposals are frozen as amended below: ACC-115 is
rewritten in `features/011-shadcn-chat-surface.feature` to
direct-open/widget-as-header semantics, and ACC-117…121 are
appended there in the same freeze act. Verbatim frozen labels:

- **D1 — 57/43.** Split ratio `4fr 3fr`: chat 57% / traces 43%
  of the main pane (traces = 0.75 × chat width).
- **D2 — traces-leaves-sheet.** The `Traces` section leaves the
  Sheet; traces live only in the split view (no mirror section).
- **D3 — AMENDED.** Grouped per-turn chip green/yellow by type
  showing per-tool spend AND turn total = sum of the done paid
  per-tool spends; turn-head label `Gasto do turno: X USDC`
  (no rounding; no `Teto:` line, no cross-turn total). This
  amendment supersedes the §B.3 per-chip-only display.
- **D4 — bounds.** `MAX_TOOL_CALLS = 64` entries per turn,
  per-call `result` ≤ 500 chars, serialized `params` ≤ 250
  chars, `TRACE_TOOL_CALLS_MAX_CHARS = 60_000` tail truncation;
  own-traces limit stays **20**.
- **D5 — AMENDED.** Sole `Sair` HIGH under widget header, NOT
  sheet bottom — user must not miss it: exactly one `Sair`
  control, directly under the widget identity header at the
  top of the panel. This amendment supersedes the §B.4 /
  §C.3 sheet-bottom placement.
- **D6 — stacked mobile.** At ≤767px the open split stacks
  vertically (chat pane first at 45dvh above the traces pane,
  both visible and independently scrollable).
- **D7 — unloaded copy.** `Mensagem não carregada nesta
  conversa.` when the trace turn is not in the loaded
  conversation; no cross-session fetch in this slice.
- **D8 — admin inherits tool_calls.** Bounded params+result
  (§A.1.1 allowlist, `customer_profile` dropped whole,
  `get_checkout_context` result `null`) including
  `postal_code` + search `name`/`brand`; `GET /admin/traces`
  carries the same per-record `tool_calls` as the own-scope
  read.

Effect: the human freeze gate for BE-1/FE-1/FE-2 (§A.5) is
satisfied, subject to the §A.5 sequencing (BE-1 after the
state-syncback slice merges its shared `turn_runner`/`worker`/
`progress` seams). ACC-001…114 + ACC-116 remain zero-delta
(§C.1).

## E. Slide-ready lines (pt-BR — presentation exception, do not translate)

Slide caption (deck use in a later presentation slice;
`presentation/` untouched here):

```text
Traces ao lado do chat: cada turno mostra suas ferramentas, verde grátis, amarelo pago, vermelho quando bloqueia.
O gasto aparece só no turno, sem teto somado — e a lista se atualiza sozinha quando o agente responde.
```

Speaker line (~25s spoken):

> Clicando no ícone, o chat se divide e os traces aparecem ao lado: cada turno expande para a conversa exata, com as ferramentas coloridas — verde para o que é grátis, amarelo para o que cobra, vermelho para o erro. O valor aparece só naquele turno, sem orçamento total, e a lista se atualiza sozinha a cada resposta. E o widget do usuário abre o painel direto, com a identidade no topo, sem menu no meio do caminho.

## F. Verification (filled at delivery)

- **Link check:** DONE — throwaway script over this file +
  `docs/README.md` new row (Plan 76 approach): exact results in
  the PR body (`HITS 0` expected; the pre-existing intentional
  `06-economic-viability.md` Missing register row is a known SKIP,
  Plan 76 classification, untouched).
- **Gates:** `./scripts/gates/check.sh` exit 0 expected
  (docs-only diff; honest partial if the environment prevents a
  run — stated in PR body, never faked). Verbatim lines in the
  PR body; this document does not self-certify.
- **QA completeness review:** pending (clean-context reviewer
  receives this file + diff + raw gate output only).

## Handoff

```
goal: Plan 80 spec — traces split view (own icon, side-by-side, per-turn tool chips green/yellow/red, expandable messages by task_id, per-turn spend only, auto-refresh on terminal + circular RefreshCw) + user-widget direct-open Sheet with widget-as-header (reverses Plan 78 F2); backend tool-trajectory enrichment design from existing progress-hook lifecycle
acceptance: this file; ACC-115 amendment + ACC-117…121 PROPOSED (§B.5/§C.2 — 1 amendment + 5 new), human refreeze gate before any coder slice; frozen ACC-001…114/116 zero-delta required; presentation/ untouched
diff: docs/plans/80-traces-split-widget-spec.md (new), docs/README.md (§2 row 80) — docs-only, branch docs/traces-split-spec off main 7c8cfb8
gates: link-check HITS 0 expected; ./scripts/gates/check.sh exit 0 expected (docs-only; honest partial stated if not runnable); QA completeness review pending
loops: 0 at spec time
pending: human freeze on D1…D8 (§D) + ACC-115 amendment/ACC-117…121 → BE-1 backend enrichment AFTER state-syncback merges (shared turn_runner/worker/progress seams, §A.5) ∥ FE-1 widget restructure (disjoint apps/web) → FE-2 split view; coordinator merges this spec PR, never self-merge
risks: ratio misread (D1) · Traces-leaves-Sheet needs explicit confirm (D2) · semantic green/yellow tokens may not exist in bridge (stop-and-escalate, §B.3) · BE-1 seam collision with in-flight state-syncback (§A.5)
headline: traces stop being a collapsed Sheet section and become a live side-by-side per-turn instrument panel; the widget stops being a menu and becomes the panel's own header — both changes are human-directed reversals recorded for refreeze, not coder discretion
```
