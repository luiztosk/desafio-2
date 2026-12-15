# 69 — Session persistence + own-scope reads: session list/detail restore and own traces (spec-only)

> **Status: SPEC-ONLY. No code in this document. Human requirements
> 2026-12-14 (coordinator-relayed, §0) are encoded as normative
> decisions D-A…D-K below. Proposed Gherkin ids (§9) are PROPOSED
> only and require human freeze before any coder writes
> `features/**` (ADR 0005 item 3).**
> **Recommendation (one line): expose what S0a already durably
> stores — additive `list_by_owner` read on the session store,
> `GET /sessions` + `GET /sessions/{id}` own-scope endpoints,
> history enrichment at `/chat` finalize (`task_id`/`commits`/
> `blocked` on the assistant entry), `GET /traces` own-scope
> endpoint mirroring the admin shape, and frontend restore +
> auto-scoped trace panel — with per-tool-call capture and infra
> routes recorded as explicit follow-ups, not silent scope.**
> Authority: `AGENTS.md`, ADR 0005, `docs/plans/68-s0-durable-stores.md`
> (§3 S0a merged, §12 outcome), `docs/plans/59-trace-panel-backend.md`
> (§D-B trace record, §D-C admin endpoint), `docs/plans/15-role-protocol.md`.
> Evidence re-checked 2026-12-14 in this worktree; anchors inline.
> Branch: `docs/session-persistence-design` (spec slice only).

## 0. Human requirements (2026-12-14, via coordinator)

1. **Log EVERY session with full context + tool calls etc.** (the
   Desafio-1 posture) so history / previous chats reload in the
   frontend — no ephemeral history. §1 states honestly what exists
   today and what this slice does and does not capture (§D-C).
2. **Traces panel:** `user_id` = the CURRENT user (from token
   claims, no manual input), **no limit input** — show traces for
   the current user/session, server-bounded default page. The admin
   endpoint stays unchanged for admins querying others.

Coordinator addendum (fork overlap — normative constraints): S0b
(fork-owned, in flight) touches `infra/runtime/buyer-api/app.py` +
buyer `main.py` store resolution additively. (1) Read endpoints
MUST consume existing store read APIs — **no store-internal
restructuring**; escalate-first if internals are needed. (2)
Composition edits additive-only, minimal seam. (3) **Merge order:
S0b first, then this slice (rebase expected)** — §8. Claim-layer
files (`tasks.py` / claim logic) are fork-owned: do NOT touch.

## 1. Verified current state (anchors re-checked 2026-12-14)

| Piece | State today | Anchor |
|---|---|---|
| Session store (S0a merged) | `SessionRecord{owner_sub, session_id, agent_state trio, history, lock, version, created_at, updated_at}`; snapshot semantics (`create`/`get` detached copies, CAS `save`); `DynamoSessionStore` over `task-ledger` (`pk=SESSION#…`, `sk=SESSION`, `schema_version=1`), structural seam `get_item/put_item/update_item` only — **no `scan`, no list API**. 350,000-char size guard both impls' Dynamo path. | `stores.py:152-187,210-391`, Plan 68 §12 |
| `history` today | User `{role, content}` appended pre-runner; assistant `{role, content, status, clarification}` at finalize. **Never exposed over HTTP.** No `task_id`/`commits`/`blocked` on entries. | `main.py:545-546,588-594` |
| Session resolution | `_resolve_session`: absent → create; unknown → generic 404 `"Session not found"`; foreign → generic 403 `"Session not accessible"` (ACC-066). Unsupported `schema_version` → `ValueError` → generic 500 `"Session unavailable"` (`_session_unavailable`). | `main.py:181-200,440-445,529-532` |
| Turn outcome vs history | `TurnOutcome{status, text, clarification, commits, blocked, unsettled}`; TRACE records `commits`/`blocked` verbatim per `task_id` at finalize but **has no `session_id`** — so today the outcome payload cannot be joined back to a session transcript. `main` drops `commits`/`blocked` from history. | `turn_runner.py:55-64`, `main.py:572-585,588-593` |
| Tool-call records | **None retained.** `StrandsTurnRunner.run` builds a fresh `Agent` per turn (`state=request.agent_state`), keeps only `str(result)` text, derives `commits` from the agent-state trio read-back (`_commits_from_agent_state`), and returns `blocked=[]` by default (never populated in production). Agent/tool messages are discarded. `commit_order` writes only the trio. The Strands hook seam (`BeforeToolCallEvent`/`AfterToolCallEvent`) exists in `hooks.py` but records nothing for history. | `turn_runner.py:103-120,166-191`, `agent.py:106-120`, `tools.py:55-73`, `hooks.py:135-164` |
| Trace store | `TraceStore.list_traces(*, user_id, limit)` newest-first; `DynamoTraceStore` bounded scan (`MAX_SCAN_ITEMS = 10_000`, stop-and-return-collected); `log_trace_access` fingerprint-only audit. | `traces.py:24,38-68,185-207` |
| Admin traces endpoint | `GET /admin/traces?user_id&limit` (default 20, 1–100): 401 → sub 401 → admin 403 (store not read) → blank `user_id` 422 → 200 `{traces, count, limit, user_id}`; fault → generic 500 `"Trace service unavailable"`. | `main.py:646-681` |
| Composition | `create_app` resolves ledger/settings/sessions/traces; routes are closures over the resolved stores (`infra/runtime/buyer-api/app.py:167-171` calls `create_app` with no store args; backend switch resolves). New routes inside `create_app` need **no runtime change**. | `main.py:486-522`, `app.py:167-171` |
| Frontend conversations | Memory-only: `conversations` starts as one `createConversation()`; `sessionId` comes only from the `POST /chat` response; reload loses everything. `truncateLabel` = trim + 40 chars + `…`. ChatPanel note: *"As conversas ficam apenas nesta página e somem ao recarregar."* | `App.tsx:98-101,111-122,282`, `ChatPanel.tsx:24-47,289-291` |
| Frontend trace panel | Admin-only render (`isAdmin` gate), title `"Traces (admin)"`; manual `user_id` + `limit` inputs with validation states; loads only on explicit **Buscar** submit; rows render `created_at/status/cap/spend/task_id/commits/blocked` (no per-row `user_id`). `CollapsiblePanel` keeps children mounted while collapsed (hidden div). | `App.tsx:447-455`, `TracePanel.tsx:1-220`, `CollapsiblePanel.tsx:40-42` |
| Frontend API client | `loadAdminTraces(token, {user_id, limit})` exists (retained by this spec); no session-list/detail or own-traces loaders. Typed `ApiError` taxonomy 401/403/404/422/500/0. | `apiClient.ts:162-175`, `types.ts:80-104` |
| Infra today (buyer stacks) | **5 routes** per buyer stack (`POST /chat`, `PUT /settings`, `GET /settings`, `POST /admin/invites`, `GET /admin/traces`); CORS already allows `GET` on both; both stacks already `grantReadWriteData` on `task-ledger` (includes `Scan`). | `buyer-api.ts:108-113,145-190`, `buyer-lambda.ts:52-58,114-119,146-191` |
| Gates today | `./scripts/gates/check.sh` test gate is **pytest-only** (`scripts/gates/test.sh`); web vitest (`apps/web` `npm test`) is **not** in `check.sh` and must be run/attached separately. | `scripts/gates/check.sh:9`, `apps/web/package.json:9` |

Anchor correction vs the coordinator brief: infra route counts are
**5 today → 8 after the follow-up** (§D-H), not 4→7 — `GET /settings`
(Plan 62) landed after Plan 59's count of 4. Everything else in the
brief verified as stated.

## 2. Decisions (summary; normative detail in §D-A…§D-K)

| # | Decision | Rationale in one line |
|---|---|---|
| D-A | Additive `GET /sessions` (own summaries, newest first) + `GET /sessions/{session_id}` (own detail), server-fixed bounds, no client user/limit params | Restore needs exactly list-then-read; own-scope from `sub` mirrors the settings precedent |
| D-B | One additive store method `list_by_owner` (bounded scan / in-memory filter); `create`/`get`/`save` byte-unchanged | Addendum-compliant: read endpoints consume existing store APIs, no restructuring under the fork freeze |
| D-C | Assistant history entry gains `task_id`/`commits`/`blocked` verbatim at finalize | History is the only session join point (TRACE has no `session_id`); per-invocation capture is a recorded follow-up |
| D-D | `GET /traces` own-scope from token `sub`, fixed limit 20, admin shape; `/admin/traces` unchanged | Human requirement 2 verbatim; rejected auto-scoping against the admin route (403 for non-admins) |
| D-E | Frontend restore on authenticated entry: reset, list-hydrate stubs, lazy detail projection on first open | Gabriel list/read separation; reset-on-entry kills cross-account bleed structurally |
| D-F | TracePanel reworked to own-traces for every authenticated user; inputs deleted; admin lookup stays API-only | The manual `user_id` the human asked to remove must not survive behind an admin-mode toggle |
| D-G | Own-only server-side from `sub`; summaries-only list; fingerprint-only logs | Same privacy posture as settings/traces; no new raw-`sub` surface |
| D-H | Infra routes (5 → 8 per buyer stack) are a required follow-up, out of this slice | Fork/coordinator touch list; this slice is TestClient/vitest-verified only |
| D-I | Backend pytest + root mirrors + frontend vitest pins; `check.sh` **and** web `npm test` | Web tests are outside `check.sh` today (§1) — naming both gates prevents a pytest-only "green" |
| D-J | Gherkin ACC-103…107 PROPOSED only; zero-delta ACC-001…090 | Frozen max verified ACC-090; 091–102 reserved by Plans 63/62/68 |
| D-K | Single implementation slice; S0b merges first, this slice rebases; composition additive-only | Backend contract + restore UI are one behavior; shared `main.py` seam stays sequential per Plan 19 |

## D-A. Own-session read endpoints (`main.py`, inside `create_app`)

**Normative: two additive GET routes, closures over the already
resolved session store, same `CognitoAuthorizer` dep as every other
route. No new `create_app` parameters, no resolver changes.**

| Aspect | `GET /sessions` | `GET /sessions/{session_id}` |
|---|---|---|
| Auth | dep 401 → `_require_sub` 401 (before any store read) | same |
| Params | **None declared** — no `user_id`, no `limit`; undeclared client params are ignored by the framework and have no effect (pinned §D-I) | path `session_id` only |
| Ownership | `owner_sub` = token `sub` only | existing `_resolve_session` semantics **without the create branch**: unknown → generic 404 `"Session not found"`; foreign → generic 403 `"Session not accessible"` (ACC-066 posture, literals verbatim) |
| Response 200 | `{"sessions": [{session_id, title, created_at, updated_at}…], "count": <len>, "limit": 100}` — summaries only, **no `history`, no `agent_state`** | `{"session_id", "title", "created_at", "updated_at", "agent_state", "history"}` — `history` verbatim (incl. §D-C enriched fields when present); no `owner_sub`, no `version` |
| Order | `updated_at` desc, `session_id` desc tiebreak (§D-B) | n/a |
| Faults | unsupported-schema `ValueError` or any store fault → generic 500 `"Session unavailable"` (existing `_session_unavailable`), no exception text | same |

- **Title derivation (read-side, normative):** first `history`
  entry with `role == "user"` and string `content`; flatten
  whitespace via `" ".join(content.split())`; empty/missing →
  fallback `"Nova conversa"` (pt-BR UI label, matching the existing
  `createConversation` label convention); longer than 80 chars →
  `flattened[:79].rstrip() + "…"` (80 max, Gabriel precedent §prior-art).
  The frontend additionally applies its existing 40-char
  `truncateLabel` for sidebar display (§D-E) — server title is the
  canonical stored-form title, client truncation is display-only.
- Title is **derived, never stored**: no write-path change, no
  migration; derivation cost rides the §D-B bounded scan.

## D-B. Store read-side addition ONLY (addendum-compliant)

**Normative: one additive protocol method. `create`/`get`/`save`
behavior byte-unchanged in both implementations.**

```python
def list_by_owner(self, owner_sub: str, *, limit: int) -> list[SessionRecord]:
    """Detached copies owned by owner_sub, (updated_at, session_id) desc,
    at most limit records. limit <= 0 -> []. Server-internal bound only."""
```

- `SessionStore` protocol gains this method; `SESSION_LIST_LIMIT = 100`
  pinned as a module constant in `stores.py` beside the size guard
  (Gabriel `LIST_LIMIT` precedent, §prior-art). The `GET /sessions`
  handler passes exactly this constant and echoes it as `limit`.
- `InMemorySessionStore.list_by_owner`: under the store lock, filter
  `_by_id.values()` by `owner_sub`, `_session_copy` each (same lock
  sharing as `get`), sort `(updated_at, session_id)` descending,
  truncate.
- `DynamoSessionStore.list_by_owner`: bounded sequential `scan`
  (new seam use of the same injected Table object — `scan` is
  already exercised on this table by `DynamoTraceStore`), paged via
  `ExclusiveStartKey`/`LastEvaluatedKey` exactly as
  `DynamoTraceStore.list_traces` does. Every
  scanned item counts toward `SESSION_LIST_MAX_SCAN_ITEMS = 10_000`
  (new `stores.py` constant mirroring the traces budget value);
  keep only `sk == "SESSION"` **and** raw `owner_sub == owner_sub`
  (filter before conversion, in-process, traces precedent — no
  reliance on a server-side filter expression the fake dialect
  would have to guess); convert survivors via the existing
  `_session_from_item`; sort `(updated_at, session_id)` desc
  in-process (ISO strings sort chronologically) and truncate to
  `limit`. On budget exhaustion stop and return what was collected
  — **never unbounded, never 500-for-volume**. An own item with
  unsupported `schema_version` raises `ValueError` out of the
  method (handler maps to generic 500, §D-A) — silently dropping
  it was rejected because a poisoned own-list must be visible, not
  quietly shorter. Items belonging to other owners are filtered on
  the raw attribute before conversion, so a future-schema item of
  another user cannot poison this caller's list.
- Detached-copy guarantee is load-bearing: callers (handlers) must
  never be able to mutate stored state through a listed record —
  both impls return `_session_copy` detached records exactly as
  `get` does (InMemory keeps the stored lock object, Dynamo a fresh
  placeholder, mirroring §D-B `get` semantics per impl).
- Escalate-first: if implementation proves the scan seam or the
  additive method insufficient, stop and escalate to the
  coordinator — do not restructure `create`/`get`/`save`, item
  schemas, or CAS logic under this slice (fork freeze).

## D-C. History enrichment at `/chat` finalize (`main.py` only)

**Normative: the assistant history entry gains three additive
fields; the user entry is unchanged.**

```python
assistant_entry = {
    "role": "assistant", "content": outcome.text,
    "status": outcome.status, "clarification": outcome.clarification,
    "task_id": task_id,
    "commits": [_commit_payload(c) for c in outcome.commits],
    "blocked": list(outcome.blocked),
}
```

- Built at the existing finalize point; values must equal the
  TRACE record's for the same turn — compute the two lists once and
  reuse for both (single source; no divergence path). The
  reload-retry path in `_persist_session` deep-copies entries
  verbatim, so enrichment flows through unchanged.
- Rationale: restore renders the tool-call **outcome** entries (the
  `commit_order` effect + blocked paid tools) joined per turn.
  TRACE already records the same payload per `task_id` but has no
  `session_id`, so history is the only join point that keeps the
  transcript self-contained. Commits carry no prices (ADR 0001).
- Readers tolerate old entries without the fields (§D-E defaults).
  Enriched fields count toward the existing 350,000-char guard;
  the existing `SessionItemTooLarge` → generic-500 path handles it.
- **Honest scope of "tool calls etc." in this slice:** restored
  turns show per-turn `commits` + `blocked` + `task_id` — the
  outcome-level tool effects. **Per-invocation capture (tool name/
  args/result/duration per call) is NOT in this slice.** Production
  evidence (§1): `StrandsTurnRunner` today returns `blocked=[]`
  always and derives `commits` from the trio read-back; enrichment
  records whatever the outcome carries verbatim and invents no new
  capture. The follow-up needs a Strands recording hook
  (`AfterToolCallEvent` collection beside `BudgetGuard` in
  `hooks.py`/`agent.py`), `TurnRequest`/`TurnOutcome` plumbing, and
  composition-root wiring — fork-coordinated work. Gabriel's
  starter makes the same split deliberately (transcript stores text
  only; tool traffic is telemetry — §prior-art).

## D-D. Own-traces endpoint (`main.py`)

**Normative: `GET /traces`, any authenticated user (NOT admin-only).**

- Handler declares **only** the auth dep — no `user_id`, no `limit`
  params (client-supplied values are undeclared → ignored; pinned
  §D-I: `?user_id=<other>&limit=1` still returns the caller's own
  page with `limit` echoed 20).
- `user_id` derived **only** from the validated token `sub`;
  calls the existing `TraceStore.list_traces(user_id=sub, limit=20)`
  (fixed server limit 20, mirroring the admin default).
- Response mirrors the admin shape exactly:
  `{"traces": [...], "count": <len>, "limit": 20, "user_id": <sub>}`.
- Audit via existing `log_trace_access(sub, sub, outcome, count)`
  (filter fingerprint == actor fingerprint); store fault → generic
  500 `"Trace service unavailable"` + audit `failed`, no exception
  text. No 403 path exists on this route.
- `GET /admin/traces` **byte-unchanged** (Plan 59 §D-C contract and
  its pins stay green). Rejected alternative: frontend auto-scoping
  against `/admin/traces` — non-admins get 403 there by design.

## D-E. Frontend restore (`apps/web`)

**apiClient/types.** Add `loadSessions(token)`, `loadSession(token,
sessionId)` (path segment `encodeURIComponent`-escaped),
`loadOwnTraces(token)` → `GET /traces` (returns the existing
`AdminTracesResponse` shape; no new traces type). New types:
`SessionSummaryView {session_id, title, created_at, updated_at}`,
`SessionsResponse {sessions, count, limit}`, `SessionDetailView
{session_id, title, created_at, updated_at, agent_state: Record<
string, unknown>, history: HistoryEntryView[]}`, `HistoryEntryView
{role, content?, status?, clarification?, task_id?, commits?,
blocked?}` (all optional beyond `role` — pre-enrichment tolerance).
`loadAdminTraces` **retained unchanged** (§D-F).

**Hydration (lazy-on-open — decided).** On every authenticated entry
(sign-in / dev-token, i.e. inside `applySignedInToken` where
`tokenEpoch` bumps): synchronously reset conversations to one fresh
`createConversation()`, then `loadSessions` via `resolveToken()`.
Restored stubs become `LocalConversation` with `id = session_id`
(deterministic local key; dedupe on merge), `label =
truncateLabel(summary.title)`, `sessionId` set, `turns = []`, plus
a new additive optional field `hydrated?: boolean` (`false` on
stubs; absent = hydrated for locally created conversations).
Merge rule: if the fresh placeholder is untouched (0 turns, no
`sessionId`) it is dropped and the newest restored stub becomes
active; otherwise stubs append after it. Detail loads **lazily on
first select** of an unhydrated conversation (Gabriel list-vs-read
separation: sidebar render must not fetch transcripts), guarded
against duplicate in-flight fetches; a stale fetch resolving after
an account switch is discarded (epoch snapshot check — no
cross-account bleed). Same-account token refresh does not bump
`tokenEpoch`, so no refetch loop.

**Projection.** History → `LocalTurn[]`: walk entries keeping the
latest unpaired user entry as pending (consecutive users collapse —
the runner-exception history `[user, user, assistant]` case); an
assistant entry closes the pending turn; a trailing unpaired user
becomes a turn with `response: null, failed: false` (user bubble
only, honest crash restore). Synthesised response:
`{task_id: entry.task_id ?? "", session_id, status: entry.status
∈ TurnStatus else "completed", outcome: {text: entry.content ??
null, clarification: entry.clarification ?? null, commits:
entry.commits ?? [], blocked: entry.blocked ?? []}}` so restored
commits/blocked render through the existing `TurnOutcomeView`.
`createdAt` omitted (history carries no timestamps).

**Errors.** 401 on list/detail → existing session-expired flow.
Detail 403/404 → `toUiError` banner + conversation marked `closed`
and `hydrated: true` (no refetch loop), turns stay empty. Other
detail errors → banner, stays unhydrated (reselect retries). List
non-401 failure → banner, fresh conversation remains usable.
Selecting an already-active unhydrated stub re-triggers the load
attempt (the ChatPanel select callback fires on click regardless
of activity), which is the documented retry path — no separate
retry button is added in this slice.

**Send interplay (unchanged paths, pinned).** `performTurn` is not
modified: a restored conversation already has `sessionId` set, so
the next send posts `{message, session_id}` as today; its label is
not recomputed (`turns.length > 0` after hydration, so the existing
first-turn label branch does not fire). A locally created
conversation keeps today's client-side label (40-char truncation of
the first sent message); after a reload its label becomes
`truncateLabel(serverTitle)` — for a 41–80-char first message the
restored label can therefore differ from the pre-reload one. This
is accepted display drift, recorded here so no test pins
byte-identical labels across reload; the truth after reload is the
server-derived title (§D-A).

**ChatPanel copy.** The ephemeral note MUST be replaced (sessions
now persist). Replacement (pinned for tests): *"Suas conversas são
salvas na sua conta e voltam quando você entrar novamente."*
New-conversation flow unchanged (`sessionId` null until first turn).

## D-F. Traces panel rework (`apps/web`)

- `TracePanel` becomes **own-traces for ALL authenticated users**:
  `App` renders it unconditionally (remove the `isAdmin` gate),
  title `"Traces"` (drop `"(admin)"`). Invites panel stays
  admin-only.
- Drop the `user_id` + `limit` inputs and their validation states/
  copy — no such elements in the DOM (pinned §D-I). Auto-load on
  mount (children stay mounted while collapsed per
  `CollapsiblePanel`, so the load fires once per authenticated
  mount — one idempotent own-scoped GET) + explicit refresh button
  labeled **"Atualizar"** (decided: the manual-query verb "Buscar"
  no longer fits a parameterless reload; pt-BR copy style kept).
- Rows unchanged (`TraceRow`: no per-row `user_id` rendered).
  Refresh behavior: the previous rows stay visible while a reload
  is in flight (button disabled, in-flight guard ref as today);
  on failure the stale rows remain and the error copy shows — a
  refresh never blanks already-loaded evidence.
- Error taxonomy under the new endpoint: 401 → `onError` (App
  session-expired flow); 403 → existing local copy retained
  defensively (unreachable by contract; covers a gateway misroute);
  422/500/network → generic copy (no field errors can occur — no
  params exist).
- **Admin per-user lookup remains API-only** via unchanged
  `GET /admin/traces`; `loadAdminTraces` client retained + tested.
  UI admin mode **rejected**: it reintroduces the manual `user_id`
  input the human explicitly asked to remove.
- Tests: `TracePanel.test.tsx` rewritten wholesale; `App.test.tsx`
  visibility expectations flipped (non-admin sees "Traces").

## D-G. Privacy

Own-only enforced server-side from token `sub` on every new
endpoint; never a client-supplied user id for own scope. List
returns summaries only (no history/`agent_state`); detail is
owner-only. Logs remain fingerprint-only via existing helpers
(`log_trace_access`, `_log_session_unavailable`) — no new raw-`sub`
logging, no history/content in any log line.

## D-H. Infra — OUT of this slice (required follow-up, blocks deploy)

`GET /sessions`, `GET /sessions/{session_id}`, `GET /traces` routes
on **both** buyer stacks under the existing `HttpJwtAuthorizer`
(route counts **5 → 8**; exact route-list pins in
`infra/test/{app-stacks,lambda-stacks}.test.ts` update there). CORS
`GET` already allowed on both stacks — no CORS change. IAM:
`grantReadWriteData` on `task-ledger` already present on both
stacks (covers `Scan`) — no IAM change expected; verify at
implementation and flag any gap. Until that follow-up lands, this
slice is verified by TestClient/vitest only and must not be
described as deployed.

**Touch list (only):** `apps/buyer-api/**` (`main.py` endpoints +
finalize enrichment, `stores.py` `list_by_owner` read-side only,
tests), `apps/web/**`, `tests/test_buyer_hardening.py` mirrors,
`docs/plans/69-session-persistence.md` (this doc).
**Explicitly NOT:** store `create`/`get`/`save` internals beyond
additive `list_by_owner`; `tasks`/claim layer (fork-owned);
`infra/**`; `packages/**`; `features/**` (§9 proposals only);
seller; benchmarks; `DONT-MODIFY-…`.

## D-I. Tests (no live AWS; fakes/TestClient/vitest only)

Gates: `./scripts/gates/check.sh` exit 0 **and** `apps/web`
`npm test` green (web tests are not in `check.sh`, §1 — attach both
outputs; a pytest-only green is not sufficient).

Backend pytest (`apps/buyer-api/tests/**` + root mirrors):

| Leg | Pins |
|---|---|
| Session list | own-only isolation (other owner's sessions never returned); `updated_at` desc order + `session_id` tiebreak; bound (`limit` echoed 100, truncated at 100); summaries carry no `history`/`agent_state`; client `user_id`/`limit` params have no effect; title derivation (flatten, 80-char, fallback) |
| Session detail | own 200 incl. verbatim `agent_state`; foreign → 403 generic, unknown → 404 generic (ACC-066 literals); store fault / unsupported schema → generic 500 `"Session unavailable"`, no exception text |
| Enrichment | assistant entry carries `task_id`/`commits`/`blocked` verbatim and equal to the TRACE payload for the turn; pre-enrichment entries (fixtures without fields) restore with defaults; user entry unchanged |
| Own traces | isolation: another user's traces never returned even with `?user_id=<other>&limit=1` (limit echoed 20); response shape mirrors admin; store fault → generic 500 `"Trace service unavailable"`; non-admin 200 (no admin gate); audit fingerprint-only |
| Store units | parity over `[InMemorySessionStore, DynamoSessionStore(fake)]`: `list_by_owner` filter/order/detached copies/limit; Dynamo fake `scan` pagination + `sk`/owner filtering + budget stop (returns collected-so-far, no raise); `create`/`get`/`save` pins unchanged |
| Admin unchanged | all Plan 59 `GET /admin/traces` pins stay green byte-identical |

Frontend vitest (`apps/web/**`):

| Leg | Pins |
|---|---|
| Restore | list hydrates stubs (labels client-truncated, `id == session_id`, newest first/active); lazy detail on first select only (no detail fetch at list time); projection incl. commits/blocked rendering, unpaired-user and pre-enrichment defaults; untouched placeholder dropped, used placeholder kept |
| Account switch | fresh sign-in resets prior transcript; stale list/detail fetch after switch discarded; same-account refresh does not refetch |
| Errors | 401 → session-expired routing (list + detail); detail 403/404 → closed posture + banner, no refetch loop |
| Traces panel | no `user_id`/`limit` inputs in DOM; mount auto-loads own traces; refresh button reloads; 401 → `onError`; generic error copy; "Traces" visible for non-admins (`App.test.tsx` flipped) |
| apiClient | `loadSessions`/`loadSession`/`loadOwnTraces` paths+methods (session id escaped); `loadAdminTraces` pins retained |

Mutation pins (ADR 0005): list sort key/direction and the
`owner_sub` filter predicate in both store impls; foreign/unknown
status literals on detail; the fixed constants (100 / 20) echoed
in responses; enrichment field presence (`task_id`/`commits`/
`blocked` keys exist on new assistant entries — a mutant dropping
one must fail a test); scan budget stop condition. Frontend
mutants are covered by the vitest legs above (no-inputs DOM pin,
lazy-fetch call-count pin, epoch-discard pin).

## 9. Gherkin delta proposal — PROPOSED ONLY (requires human freeze)

Frozen max today is **ACC-090** (verified in `features/*.feature`).
Reserved/proposed elsewhere: ACC-091…096 (Plan 63), ACC-097
(Plan 62), ACC-098…102 (Plan 68). **This spec proposes ACC-103…107;
zero-delta on ACC-001…090 is required.** No `.feature` file is
written or edited by this spec or the implementation slice.

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-103 | Own session list → newest-first summaries (title/timestamps), bounded, no history content | §D-A/§D-B |
| ACC-104 | Own session detail → verbatim history + agent_state; pre-enrichment entries tolerated | §D-A/§D-C |
| ACC-105 | Foreign detail → generic 403; unknown detail → generic 404; neither reveals content | §D-A; ACC-066 |
| ACC-106 | Own traces auto-scope: client `user_id`/`limit` ignored, caller's traces only, limit 20; admin endpoint unchanged | §D-D |
| ACC-107 | Assistant history entries carry `task_id`/`commits`/`blocked` verbatim (tool-outcome entries restore per turn) | §D-C |

## Prior art — Gabriel Missio starter (evidence re-checked 2026-12-14)

Search honesty: **no literal public "concert-ticket agent" repo was
found** under `gabrielmissio` (user-repo listing + GitHub search
concert+ticket+agent — unrelated hits only); `luiztosk` org does
not exist (404) and `luiztosk/scholarship-fde-agentic-payments-challenges`
holds only Desafio-1 placeholder branches. The closest
authoritative pattern is
<https://github.com/gabrielmissio/aws-agentic-app-starter>; the
files below were fetched and read directly for this spec
(frontend sidebar fetch-on-open was supplied by principal research
and is consistent with the verified API-side list/read split).

| Pattern (anchor) | Mapping here |
|---|---|
| `chatbot-bff/src/conversations.ts`: `pk=USER#<sub>`, `sk=CONV#<sessionId>`; `deriveTitle` flatten + max 80 + fallback; `toTranscript` sorts by `eventTimestamp`, USER/ASSISTANT text only | **Adopted:** title algorithm + 80 cap (§D-A; fallback localized `"Nova conversa"`); transcript-order discipline (our `history` is append-ordered by construction). **Adapted:** no `USER#` index partition — listing is a bounded scan (§D-B) because a write-path index item is store-internal restructuring under the fork freeze; the index/GSI is a recorded follow-up. |
| `conversations-handler.ts`: `GET /conversations` index-only summaries, `LIST_LIMIT = 100`, sorted `updatedAt` desc; `GET /conversations/{id}` foreign → 404 via `belongsToCaller`; `actorId` from `sub` on every read; separate Lambda holding content | **Adopted:** list/read separation, server-fixed 100 bound, sort server-side, own-scope from `sub` on every read (§D-A/§D-D). **Adapted:** foreign → **403** (not Gabriel's 404) — ACC-066 frozen posture wins; single buyer app instead of a separate content Lambda (existing `create_app` seam, addendum). |
| `agent/src/memory.ts`: `recordTurn` stores ONLY user/assistant text — "tool calls deliberately absent: replay-pair validity… what it did is traces/telemetry, what it said is this"; `telemetry.ts` separate | **Adopted as the transcript/telemetry split** (§D-C honesty): history carries text + outcome-level commits/blocked; per-invocation tool traffic belongs to a recording-hook follow-up, not this store. **Adapted:** commits/blocked ride the assistant entry because TRACE lacks `session_id` (our join constraint, absent in Gabriel's design). |
| `chatbot-bff/src/session.ts`: `sessionNamespace = sha256(sub)[:16]` prefix; `belongsToCaller` | **Rejected:** namespace-prefixed session ids — ours are bare UUIDs owned via the stored `owner_sub` check (ACC-066); changing id shape is a store-internal change. |
| AgentCore Memory store; `DELETE /conversations/{id}` route | **Rejected (out of scope):** managed memory service not adopted (S0a Dynamo store is the frozen substrate); delete route is a separate human-gated slice. |

## 8. Slice split, merge order, risks

**Split:** one implementation slice (backend contract + frontend
restore are one externally visible behavior; splitting would ship
dead endpoints or a restore UI with nothing to call). Sequencing is
the constraint: **S0b (fork-owned) merges first; this slice rebases
onto it.** Composition edits are additive only — new routes inside
the existing `create_app`, no resolver restructuring, no
`infra/runtime/buyer-api/app.py` change (stores already resolve
there). If rebasing shows S0b already changed a seam this spec
consumes, the coder stops and escalates rather than improvising.

**Risks / recorded follow-ups (no threshold renegotiation in-loop):**

- **R1 — Scan-based listing cost.** Bounded (10,000 scanned items,
  stop-and-return-collected, §D-B) but the list reads full items to
  derive titles. Recorded follow-up: a `USER#`-style index/GSI
  (Gabriel shape) when volume justifies infra + write-path change.
- **R2 — History size guard interaction.** Enriched entries count
  toward the 350,000-char guard; oversized sessions fail generic
  500 via the existing typed path (Plan 68 §3.4 trigger stands).
- **R3 — Per-tool-call capture follow-up.** Name/args/result/
  duration per invocation needs a recording hook + runner plumbing
  + composition wiring (fork-coordinated, §D-C). Until then,
  restored transcripts show outcome-level commits/blocked only —
  stated, not papered over.
- **R4 — Infra routes follow-up blocks deploy (§D-H).** Three new
  gateway routes on both buyer stacks (5 → 8) must land before this
  behavior is reachable in production.
- **R5 — InMemory/Dynamo list parity is fake-proven only** (no live
  AWS in gates, ADR 0005); first deployed list call is a smoke-step.

## 10. Handoff

```
goal: spec-only session persistence + own-scope reads (restore prior chats; own traces without manual user_id/limit) — docs/plans/69-session-persistence.md
acceptance: none bound (ADR 0005 item 3 — QA verdict is human review of this doc; ACC-103…107 PROPOSED only §9, requires human freeze; frozen ACC-001…090 zero-delta; ACC-091…102 reserved by Plans 63/62/68)
diff: docs/plans/69-session-persistence.md only (spec-only; no code, no features/**, no infra, no tasks/claim layer, no DONT-MODIFY)
gates: N/A (spec slice; verification = anchors §1 re-checkable in worktree, 2026-12-14; implementation gates pinned in §D-I: check.sh exit 0 + apps/web npm test)
loops: 0
pending: human freeze of §9 ACC block → S0b merges first (fork-owned), this slice rebases → coder implements per §D-A…§D-I touch list (§D-H); infra routes follow-up (5→8 per buyer stack) before deploy; per-tool-call capture + USER#-index follow-ups recorded (§8 R1/R3)
risks: R1 bounded-scan listing cost (index follow-up recorded) · R2 enriched history vs 350k guard (existing typed path) · R3 no per-invocation tool capture this slice (honest scope §D-C) · R4 infra follow-up blocks deploy · headline: S0a already stores everything restore needs except outcome fields on history entries — this slice exposes it additively without touching store internals
verdict: lazy-on-open restore over own-scope list/detail endpoints; own-traces from token sub with fixed limit 20 and the admin endpoint byte-unchanged; Gabriel list/read split adopted, USER# index and AgentCore Memory adapted/rejected with reasons (§prior-art)
```

## 11. Slice outcome (gauntlet complete, principal 2026-12-14)

> Sequence: specifier → coder (TDD; 3 step-cap resumes, work completed
> in-slice) → cleaner → architect → hardender → coder (mutation
> loop 1) → QA. Rebased onto origin/main after S0b merged (PR #97,
> main `4385200`); backend applied clean (additive composition seams
> honored, claim layer untouched), web conflicts vs the merged
> widget-layout PR resolved by the coder (upstream `UserWidget`/
> `<aside>` shell kept; Plan 69 hydration + unconditional "Traces"
> panel merged in). Downstream roles received diff + raw gate output
> only. ACC-103…107 remain PROPOSED only (§9, human freeze pending).

**Delivered (§D-A…§D-F):** `GET /sessions` (own summaries, newest-first,
server-fixed limit 100) + `GET /sessions/{id}` (own detail incl.
`agent_state`/`history`, `_resolve_session` 404/403 semantics) +
`GET /traces` (own-scope from token `sub`, fixed limit 20, client
`user_id`/`limit` ignored; `/admin/traces` byte-unchanged); additive
`list_by_owner` read-side only (`create`/`get`/`save` untouched;
Dynamo bounded scan 10,000 budget, other owners filtered
pre-conversion); `/chat` finalize enrichment (`task_id`/`commits`/
`blocked` on the assistant history entry, computed once shared with
the TRACE record); frontend lazy restore (list hydrate on sign-in,
detail-on-open via `projectHistory`, account-switch reset) and
input-free auto-loading own `TracePanel` for all users ("Atualizar"
refresh; admin lookup stays API-only). Per-invocation tool-call
capture and the `USER#` index remain recorded follow-ups (§D-C/R1);
infra routes (5→8 per buyer stack) are the out-of-slice deploy
blocker (§D-H).

**Adaptations (all functional consequences, reported):** exact-history
pins gained `task_id`/`commits`/`blocked` (2 root-mirror tests);
authorizer route-set pin extended (`/sessions`, `/sessions/{id}`,
`/traces`); `ChatPanel` ephemeral-copy pin flipped to the persisted
sentence; `App.test.tsx` traces-visibility flipped (all authenticated
users) and adapted to upstream widget DOM idioms at rebase;
`TracePanel.test.tsx` rewritten to the auto-load contract.

**Gates (principal run, `./scripts/gates/check.sh`, exit 0):**
`PASS test (2605 passed, 20 skipped) / PASS lint / PASS complexity
(0 at/over CRAP 10) / PASS deps (4/4) / PASS duplication (0.78% after
cleaner dedup — slim margin, watch next slices) / PASS mutation
(survived=0 unchecked=0; 2 timeouts: signer keccak + Dynamo
list_by_owner_33)`. Web: vitest 120 passed (14 files) + typecheck
clean (not in check.sh). Frozen suite: 80 passed / 20 skipped,
zero-delta (`features/**` diff empty, ACC-012 untouched). Mutation
path: 28 survivors → hardender root-mirror pins killed 24 → 4
proved-equivalent retired by coder micro-simplification
(`_session_from_item(item, "")` fallback; InMemory `max(limit, 0)`
normalization — Dynamo zero-scan guard untouched).
Architect PASS (2 non-blocking debt notes: `stores`→`traces` private
helpers + duplicated 10,000 scan-budget literal; `TracePanel` inline
rows vs `OutcomeEntries` reuse). QA: **PASS**, 0 bounce.

**Loops:** coder-cap 3 resumes (completed in-slice); lint 1 (import
sort, cleaner); duplication 1 (0.92%→0.78%, cleaner test-import dedup
+ `_scan_page_items` reuse); mutation 1 (hardender internal + coder
equivalent-retirement). No cause hit the 2-loop escalation cap.

```
goal: Plan 69 — own-session list/detail restore + own-traces (token sub, no manual inputs), additive read-side only, re-based on S0b-merged main
acceptance: Plan 69 §D-I verified; frozen ACC-001…090 zero-delta (features untouched); ACC-103…107 PROPOSED only (human freeze pending)
diff: apps/buyer-api (stores list_by_owner + main endpoints/enrichment + test_session_reads/test_session_store), apps/web (App restore/hydration, ChatPanel projectHistory+copy, TracePanel own-traces rewrite, apiClient/types + tests), tests/test_buyer_hardening.py mirrors+pins+hardeners, this outcome — PR on docs/session-persistence-design, no merge, no deploy
gates: check.sh PASS test/lint/complexity/deps/duplication(0.78%)/mutation(survived=0 unchecked=0); web vitest 120 passed + typecheck clean; features 80 passed/20 skipped
loops: coder-cap 3 (resumes), lint 1, duplication 1, mutation 1; QA bounce 0
pending: human freeze ACC-103…107 → main-coordinator merge gate → infra routes follow-up before deploy (5→8 per buyer stack); per-tool-call capture + USER# index follow-ups (§D-C/R1)
risks: bounded-scan listing cost (10k budget, index follow-up); duplication margin 0.78% vs 0.8% ceiling — watch next slices; Dynamo parity fake-proven only (no live AWS in gates)
```

## 12. §D-H infra follow-up outcome (gauntlet complete, principal 2026-12-14)

> Sequence: coder → cleaner → architect → hardender → QA (clean
> contexts; reviewers received diff + raw gate output only).
> Branch `slice/buyer-read-routes`; delivery commit + push + PR on
> QA pass per coordinator authorization; merge and deploy stay with
> the main coordinator (deploy BuyerLambdaStack on top, no destroy).

**Delivered:** `GET /sessions`, `GET /sessions/{session_id}`
(exact FastAPI param name, `main.py:774`), `GET /traces` registered
on **both** buyer stacks (`BuyerLambdaStack` + `BuyerApiStack`,
5 → 8 routes/stack on the slice base; after merging `origin/main`
@9ff2731 — which added the 2 Plan 63 S2 chat-task routes per
stack — merged pins read 7 → 10/stack, slice delta unchanged at
+3/stack via union conflict resolution), each reusing the stack's
shared integration
and `this.authorizer` JWT authorizer verbatim per sibling pattern.
No CORS change (GET already allowed both stacks), no IAM change
(`grantReadWriteData` on `task-ledger` pre-existing both stacks,
covers `Scan`). Template delta is additive-only: six new
`AWS::ApiGatewayV2::Route` resources, no new
Integration/Authorizer. Infra jest pins: exact sorted RouteKey
lists + route count (8 on slice base, 10 post-merge) on both
stacks, sole-integration count == 1
(hardender pin), every-route JWT loops cover the new routes.

**Gates (principal run):** infra jest 82/82 pass (re-run after the
hardender test-only pin; synth needs the gitignored
`apps/web/dist/index.html` placeholder in a fresh worktree);
`./scripts/gates/check.sh` exit 0 — PASS test/lint/complexity/
deps/duplication/mutation (survived=0 unchecked=0). Cleaner CLEAN
(parity mirroring is the frozen pattern; pinned duplication/
complexity gates do not scan infra TS). Architect PASS (route
keys match `main.py:754,774,796`; parity + scope containment
verified). Hardender PASS (route-drop, authorizer-drop, key-typo,
method-swap, wrong/duplicate-integration mutants all killed).
QA: **PASS**, 0 bounce. Frozen ACC-001…090 zero-delta
(`features/**` diff empty).

**Known env note:** `app-stacks.test.ts` synths WebStack and needs
`apps/web/dist` present (pre-existing; the main checkout has the
built dist) — a fresh worktree must provide it or the file crashes
at load.

```
goal: Plan 69 §D-H follow-up — register persistence read routes on both buyer stacks (deploy unblock)
acceptance: Plan 69 §D-H; frozen ACC-001…090 zero-delta; ACC-103…107 still PROPOSED only (human freeze pending, untouched here)
diff: infra/src/stacks/buyer-{lambda,api}.ts (+27 each, additive routes), infra/test/{app-stacks,lambda-stacks}.test.ts (5→8 pins + sole-integration), this §12 — PR on slice/buyer-read-routes, no merge, no deploy
gates: infra jest 82/82 pass; check.sh PASS test/lint/complexity/deps/duplication/mutation(survived=0 unchecked=0) exit 0
loops: coder RED→GREEN 1, hardender test-pin 1 (sole-integration); cleaner/architect/QA bounce 0
pending: coordinator merge → deploy BuyerLambdaStack on top (no destroy) → smoke GET /sessions with a real token; human freeze ACC-103…107
risks: fresh-worktree synth needs apps/web/dist placeholder (pre-existing); TS pins judged statically (mutmut is Python-only); deployed list parity remains fake-proven only until first live call (§8 R5)
```

## 13. Session-hydrate fix outcome (gauntlet complete, principal 2026-12-15)

> Sequence: specifier → coder → cleaner → architect → hardender →
> QA (clean contexts; reviewers received diff + raw gate output
> only). Branch `slice/session-hydrate` off main 7c8cfb8; delivery
> commit + push + PR on QA pass per coordinator-relayed human
> authorization (defect found by PR #130 QA); merge stays with the
> coordinator. Frontend-only slice.

**Defect (PR #130 QA record):** the hydrate untouched-check
required `placeholderNow.label === "Nova conversa"`, but
`createConversation()` labels the fresh placeholder
`"Sem mensagens ainda"` — the drop-and-activate branch never fired,
so a returning user landed on the empty welcome state with saved
sessions listed but inactive and no chat-id row until a click.

**Semantics vs this plan's text (specifier adjudication):** §D-E
froze auto-activation — *"if the fresh placeholder is untouched
(0 turns, no `sessionId`) it is dropped and the newest restored
stub becomes active"* — and §D-I pins *"newest first/active"*; it
froze detail timing as *"lazily on first select"* with *"no detail
fetch at list time"*. This slice completes the frozen activation
by dropping the label conjunct (untouched = id match, 0 turns, no
`sessionId`), and **narrows the lazy pin for the single
auto-activated newest stub**: its detail loads once at activation
(treated as its first open, through the shared guarded loader);
every non-active stub stays lazy-on-first-select, and a transient
auto-open failure retries on click of the already-active stub
(the §D-E retry path). No `features/**` change accompanies the
narrowing; ACC-012 frontend reset leg unchanged ("Nova conversa"
still activates a fresh conversation, lock+history cleared by the
next send creating a new session, config survives).

**Gates (principal run):** web vitest 19 files / 256 passed
(`App.test.tsx` 40 passed incl. 4 hardender hardening tests),
typecheck exit 0, build OK, bundle secret grep no matches;
`./scripts/gates/check.sh` exit 0 — PASS test/lint/complexity/
deps/duplication (0.79%, zero clones in touched files)/mutation
(survived=0 unchecked=0; web mutants trialed by hardender:
8 killed, M2 equivalent-unreachable, M7 masked by slate-reset
invariant — both documented). Cleaner CLEAN (one behavior-
preserving guard dedupe). Architect PASS (deps 4/4 kept, frozen
zero-diff verified). QA: **PASS**, 0 bounce (ACC-115 Sheet-focus
isolated-run flake in untouched rAF code dispositioned as
pre-existing timing sensitivity; green in full suite and on
isolated re-run). Screenshots before/after (login → restored
populated chat, 1280×800 + 390×844, google-chrome headless,
Fetch-intercepted sessions) committed under
`apps/web/evidence/session-hydrate/` and viewed by principal + QA.

```
goal: slice/session-hydrate — restore §D-E auto-activation broken by the label mismatch; auto-open newest stub once
acceptance: Plan 69 §D-E merge rule as narrowed above; frozen ACC zero-delta (features untouched); ACC-012 reset leg pinned
diff: apps/web/src/App.tsx (predicate + shared loader), apps/web/src/App.test.tsx (restore legs + H1-H4), evidence/session-hydrate PNGs, this §13 — PR on slice/session-hydrate, no merge, no deploy
gates: check.sh PASS test/lint/complexity/deps/duplication(0.79%)/mutation(survived=0 unchecked=0); web vitest 256 passed + typecheck clean + build OK
loops: coder RED→GREEN 1; cleaner 1 resume (step cap, dedupe+verify); hardender 1 resume (M8/M10 confirmations); QA bounce 0
pending: coordinator merge + human sign-off; AccountSheet ACC-115 rAF focus flake hardening (untouched code, follow-up)
risks: updater side-effect pattern extended (setActiveId precedent; in-flight guard dedupes double-invoke — architect non-blocking note); duplication margin 0.79% vs 0.8% ceiling is pre-existing; eigen-scope +1 own-scope GET per sign-in with existing sessions
```
