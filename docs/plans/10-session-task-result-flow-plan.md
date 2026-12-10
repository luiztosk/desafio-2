# PLAN.md — Session / Preflight / Task / `commit_result()`

Drop this into the repo root (or `docs/PLAN.md`) and reference it from the README. I've marked `[DECIDED]` / `[OPEN]` so it reads as a living design doc, not a spec.

---

# Design: Session → Preflight → Task → commit_result()

## 0. Purpose
Lock the flow: one task per session, model-driven preflight with `input_required`,
an atomic task with a frozen ceiling, and `commit_result()` as the only way to end
a session. The chat is preserved on commit; the input box is greyed; the result
widget is read-only.

## 1. Entities

| Entity | Scope | Owns | Mutable after creation? |
|---|---|---|---|
| **Session** | One user consultation | Chat transcript, ceiling draft, the single task | Until `commit_result()` |
| **Task** | One atomic consultation | Frozen ceiling, ledger, trace | No |
| **Ledger** | Per task | `confirmed_spend`, `pending_reservations` (test USDC) | Only via purchase events |
| **Trace** | Per task | Ordered events: tool calls, pre-signature checks, purchases, commit | Append-only during task; frozen on commit |
| **Offer catalog** | Global, public | Price / coverage / update cadence of the 3 seller routes | N/A (public read) |

The task is the unit of accounting. Ceiling, ledger, and trace are all
*per-task*, not per-user and not global. That's what makes tasks comparable
and benchable.

## 2. Session state machine

```
CREATED_PREFLIGHT ──(model: begin_task)──> TASK_RUNNING ──(model: commit_result)──> COMMITTED
       │                                          │
       └──(user abandons / timeout)──> ABANDONED  └──(terminal failure)──> FAILED
```

- **CREATED_PREFLIGHT** — chat open, ceiling configured, no task yet.
  `input_required` allowed. No purchases.
- **TASK_RUNNING** — task created (ceiling snapshotted, ledger zeroed),
  buyer tools live. `input_required` disallowed by default (see §8).
- **COMMITTED** — `commit_result()` called. Result widget shown.
  Chat preserved, input greyed, widget read-only.
- **ABANDONED** — no task ever created; nothing charged.
- **FAILED** — task created but could not commit; widget shows the failure
  and the actual spend.

**One task per session `[DECIDED]`.** "Nova consulta" ("New consultation") opens a new session;
it never reuses an existing session's task. This keeps ceiling and ledger
scoping clean and makes two tasks directly comparable side-by-side in the
side menu.

## 3. Phases

### 3.1 Session creation
`POST /sessions` — **Cognito required.**

Request:
```json
{ "options": { "ceiling": "0.05" }, "initialMessage": "…" }
```

Response: `{ sessionId, state: "CREATED_PREFLIGHT", ceiling }`

Rules:
- **Ceiling is validated server-side** and stored on the session. It is
  never read from chat text or model args.
- **No buyer call, no task, no ledger.** The buyer is not touched until
  `begin_task`.
- **401 if no token.** No session created. No task. No purchase. This is
  the "Teste de acesso" ("access test") surface.

### 3.2 Preflight — `input_required`
The user and the model go back and forth via
`POST /sessions/:id/messages`. The model may emit:

```json
{
  "type": "input_required",
  "questions": [
    { "id": "brand", "prompt": "What brand/model do you have in mind?",
      "options": ["Brand A · Model 1", "Brand B · Model 2", "other"] }
  ],
  "rationale": "ambiguous request — brand/model undefined"
}
```

Rules:
- **Only in CREATED_PREFLIGHT.**
- **Free** — no x402 purchase, no ledger touch, no buyer call.
- **Only for entity disambiguation** the model can resolve from parametric
  knowledge + user answers: brand, model, store name, product SKU, pickup
  vs. delivery, etc.
- **If disambiguation requires paid data** ("which stores sell X?"),
  that is the consultation — the model calls `begin_task` and buys inside
  the task. Preflight stays free.
- If the original message is already complete (e.g. "4 people, we leave
  the museum at 2pm, boat today"), the model skips `input_required` and
  calls `begin_task` directly.

### 3.3 `begin_task` — model-initiated, once per session
Called inside the message handler. Surfaces in the chat as a system event:
> *"Starting paid consultation (ceiling: 0.05 USDC)."* 

Effects:
- Create the task with `ceiling = session.ceiling` (snapshot — frozen).
- Open ledger: `confirmed = 0`, `pending = 0`.
- Transition session → `TASK_RUNNING`.
- The buyer tools become live.

Because `begin_task` fires inside `POST /sessions/:id/messages`, **that route
is the "route that initiates a task"** per the spec, and it is Cognito-gated.

### 3.4 Execution — buyer tools live
- The model compares offers via its own catalog (`get_offers` — free).
- The model may call `buy_offer(offerId)`:
  - **Pre-signature checks** (all must pass):
    - `network == base-sepolia`
    - `asset == USDC`
    - `recipient == seller address`
    - `amount <= ceiling − confirmed − pending`
  - **Pass** → KMS `Sign` (restricted to the payment role) → x402
    handshake → resource returned.
  - **Fail** → refuse **before signing**. Append `purchase_blocked_before_signature`
    to the trace with reason. Render the refusal **inline in the chat** as a
    system event. Do not silently swallow it — this is evidence.
- Every purchase attempt emits an event into the session stream:
  `comparing`, `purchase_attempted`, `purchase_authorized`,
  `purchase_blocked_before_signature`, `resource_delivered`.
  These are what the user sees live and what the trace records.

### 3.5 `commit_result()` — model-initiated, once per task
The model's only way to end a task successfully. Called exactly once.

Payload frozen into the task:
```json
{
  "recommendation": { "…": "…" },
  "spendTotal": "0.03",
  "paidDataUsed": [
    { "offer": "ticket_office/quotes",
      "value": "4 seats @ 14:30" }
  ],
  "purchases": [
    { "offer": "schedule/quotes", "amount": "0.01",
      "status": "authorized", "signer": "kms:…" },
    { "offer": "mobility/travel_time", "amount": "0.02",
      "status": "blocked_before_signature",
      "reason": "budget_exhausted" }
  ]
}
```

Effects `[DECIDED]`:
- Session → `COMMITTED`.
- **Chat is preserved.** Input box greyed and disabled. A small banner:
  *"Consultation completed — open a new consultation to start over."*
- **Result widget rendered read-only** (see §5.3).
- Ceiling, ledger, and trace are all frozen.

`commit_result` is a *recommendation commit*, not a merchant order. The name
avoids the `commit_order` ambiguity: the buyer never places the user's
purchase — it buys information and recommends.

## 4. API surface

| Route | Auth | Purpose |
|---|---|---|
| `POST /sessions` | **Cognito** | Create session (preflight), configure ceiling |
| `POST /sessions/:id/messages` | **Cognito** | Drive preflight, trigger `begin_task`, drive buyer |
| `GET /sessions` | **Cognito** | Side-menu list |
| `GET /sessions/:id` | **Cognito** | Read session + committed result |
| `GET /sessions/:id/trace` | **Cognito** | Read frozen trace (read-only; never buys) |
| `GET /offers` | **None** | Public offer catalog: price / coverage / update cadence |
| seller x402 routes | **x402** | Public, no Cognito — machine-payable |

**401 rule.** Every Cognito route, without a token, returns **401 and has
no side effect**. In particular, `POST /sessions` and
`POST /sessions/:id/messages` must not create a session, must not create a
task, and must not call the buyer without a valid token.

**Public surface.** `GET /offers` and the seller x402 routes are reachable
without Cognito. That's what lets external x402 clients price and pay for
the seller routes.

## 5. UI

### 5.1 Side menu
Lists **sessions**, newest first:

```
[ + Nova consulta ]

▸ Headphone with delivery — first purchase at B
  committed · 0.03 USDC · 2 min ago
▸ Deliver by Friday 12pm
  running   · 0.01 USDC · now
▸ Boat itinerary, 4 people
  committed · 0.05 USDC · 18 min ago
▸ …
```

Each entry shows: truncated first message, state badge
(`running` / `committed` / `abandoned` / `failed`), spend badge.

- Click → opens the session.
  - `COMMITTED` → read-only chat + widget.
  - `TASK_RUNNING` → live chat.
  - `ABANDONED` / `FAILED` → transcript + state banner, no widget.
- **"+ Nova consulta" ("+ New consultation")** → opens the options form (ceiling, prefill from
  previous if desired) → `POST /sessions`.

### 5.2 Chat panel
- **CREATED_PREFLIGHT** — normal chat. `input_required` rendered as
  inline widgets (dropdowns / chips).
- **TASK_RUNNING** — normal chat **plus inline event stream**:
  *"Comparing ticket office and schedule…"* → *"Purchasing ticket office (0.03 USDC)…"*
  → *"Payment blocked before signing: ceiling exhausted."* → *"Route quote
  purchased (0.02 USDC)."* → *"Recommendation ready."*
  **Budget refusals are first-class inline events** — that's the
  "insufficient ceiling" evidence.
- **COMMITTED** — transcript preserved, input greyed / disabled,
  banner, widget appended below.
- **ABANDONED / FAILED** — banner; no widget.

### 5.3 Result widget (read-only)
Renders from the frozen task:

- **Recommendation** (headline).
- **`spendTotal`** in test USDC.
- **`paidDataUsed`** — which paid datum changed the answer.
- **"Ver detalhes" ("See details")** → expandable purchases list with
  `authorized` / `blocked_before_signature` and reasons.
- **"Ver trace completo" ("See full trace")** → `GET /sessions/:id/trace`.
- **Footer button: "Nova consulta"** → opens a new session.

The widget never issues a request that spends. `GET /sessions/:id/trace`
is read-only.

## 6. Budget semantics (recap)

- Ceiling is set at **session creation** (UI `Opções avançadas` ("Advanced options") or CLI).
  Never from chat text or model arguments.
- Ceiling is **snapshotted into the task at `begin_task`** and frozen.
- **`available = ceiling − confirmed_spend − pending_reservations`.**
- A purchase is refused **before signing** if `amount > available` or if
  network / asset / recipient mismatches.
- **Ceiling = 0 disables purchases**: every `buy_offer` is refused
  pre-signature; the task still runs on free data.
- Chat messages and tool arguments cannot raise the ceiling. A user (or
  the model) asking to spend more produces a **recorded refusal**, not a
  mutation.

## 7. Evidence mapping

| Deliverable | Where to find it |
|---|---|
| 401, no task, no purchase | `POST /sessions` or `/sessions/:id/messages` without token → 401; DB shows no session/task; logs show no buyer call |
| Task running | Session in `TASK_RUNNING`, live inline event stream |
| Authorized purchase | Trace `purchase_authorized`; widget `paidDataUsed` |
| Blocked purchase | Trace `purchase_blocked_before_signature` + inline chat event |
| Insufficient ceiling | Same request, ceiling 0.05 then 0.03 → second task blocks the 0.02 pre-signature even when the chat says "spend more" |
| Sufficient free data | `commit_result` with `spendTotal: "0"`, `purchases: []` |
| Useful purchase | Widget `paidDataUsed`; flip one condition and re-run to show the competitor winning |

## 8. Decisions log

- `[DECIDED]` **One task per session.** "Nova consulta" = new session.
- `[DECIDED]` **`commit_result()` is the only successful terminal event.**
  No other route or tool ends a task.
- `[DECIDED]` **Chat preserved on commit; input greyed; widget read-only.**
  Not deleted.
- `[DECIDED]` **`input_required` only in `CREATED_PREFLIGHT`.** Keeps the
  task atomic and the ledger scoped. If the model needs paid data to
  disambiguate, that's the task itself — `begin_task` and buy.
- `[DECIDED]` **`begin_task` is model-driven inside the message handler.**
  The message route is therefore the auth-gated "route that initiates
  a task" and "routes that trigger the buyer".
- `[DECIDED]` **Ceiling snapshotted at `begin_task`, not at session creation.**
  Session holds the draft; the task holds the frozen value.
- `[OPEN]` **Mid-task `input_required`.** Default: forbidden (see §8).
  Alternative: allow with rule "no purchases during the pause; existing
  purchases stay in the ledger". Pick one and note it in the README.
- `[OPEN]` **Streaming transport.** SSE from
  `POST /sessions/:id/messages` (one long-lived response) vs. polling
  `GET /sessions/:id` (short request per message + poll for events).
  Either is compliant; choose by infra (API Gateway vs. Lambda response
  streaming vs. Fargate).
- `[OPEN]` **Preflight turn cap / timeout.** e.g. max 3 `input_required`
  rounds, then either commit-to-task with stated assumptions or abandon.
- `[OPEN]` **Trace route shape.** Ship `GET /sessions/:id/trace` as one
  flat ordered list, or split into `events` + `purchases`? Flat is simpler
  for evidence screenshots.
- `[OPEN]` **Terminal commit name.** This plan proposes `commit_result()`;
  the repo canon is `commit_order()` (ADR 0001, `docs/plans/04-benchmark-evaluation.md` §C.2,
  `packages/shared-python/src/shared_python/schemas.py` `OrderCommit` — agent decisions
  only, no prices/shipping). Reconcile the name before implementing; the
  semantics are identical: a recommendation commit, not a merchant purchase.
- `[OPEN]` **Buyer-api route surface.** This plan exposes sessions
  (`POST /sessions`, `POST /sessions/:id/messages`, `GET /sessions/:id/trace`);
  `docs/plans/08-remaining-implementation.md` §2.2 exposes tasks
  (`POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`). Same intentional
  contract (route that initiates the task, Cognito-gated, 401 without token, purchase
  trace), different resource names. Choose a single contract before
  writing `apps/buyer-api/main.py`.

## 9. Non-goals (explicit)

- Multi-task sessions.
- Agent-to-agent (A2A) between buyer and seller. The seller is an x402
  resource server, not an agent.
- Chat- or model-mutated ceilings.
- Post-commit mutations of ceiling, ledger, trace, or recommendation.
- Deploying via CI/CD. Deploy is manual (CDK/Terraform/console/CLI).
  CI does lint + tests + build only.
- Logging or exposing the buyer's private key (env-plaintext, files,
  Git, prompts, logs). Key lives in KMS `ECC_SECG_P256K1` /
  `SIGN_VERIFY`, `kms:Sign` restricted to the payment role.
```

---

## What changed vs. your previous sketch

- **`commit_result()`** replaces `commit_order()`. Its payload is
  unambiguously a *recommendation*, not a merchant order — no grader
  confusion about who places the user's purchase.
- **Chat is preserved, not deleted** — your clarification is now a
  `[DECIDED]` with an explicit banner and greyed input.
- **`input_required` is scoped to preflight** and explicitly allowed to be
  free. The one boundary I'd call out to yourself: if the model would need
  to *buy* to disambiguate, that's already the task — `begin_task` and
  buy inside it. Preflight must stay free so the ceiling/ledger only ever
  move inside `TASK_RUNNING`.
- **`begin_task` is model-driven**, not user-clicked. That keeps the UX as
  you wanted (no awkward "confirm and start" button) while still giving
  the auth surface a single route (`POST /sessions/:id/messages`) that the
  401 test can hit cleanly.
- **The side menu is the evidence browser** — sessions with state and
  spend badges, click-through to a frozen read-only widget, trace behind
  "Ver detalhes" ("See details").

The `[OPEN]` items are the ones to settle before you ship (mid-task
`input_required`, SSE vs. polling, preflight cap, trace shape). Everything
else in the doc is a decision you can defend.