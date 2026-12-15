# 63 — Async chat turns: ranked options for the >30s buyer turn (spec-only)

> **Status: SPEC-ONLY. No code in this document. Recommendation-first
> decision record for the human gate (§9); nothing here implements,
> deploys, or freezes acceptance. Proposed Gherkin ids (§10) are
> flagged requires-human-freeze — no coder writes `features/**` from
> this document alone.**
> **Recommendation (one line): adopt option A — 202 + SQS-FIFO worker
> Lambda + owner-only poll — behind additive endpoints first
> (`POST /chat/tasks`, `GET /chat/tasks/{task_id}`), gated on one
> coordinator check (SQS allowed under the fellowship SCP; §8 R1),
> with claim-once execution so a paid turn can never run twice, a
> durable-session prerequisite slice (S0), option C (InvokeAsync) as
> the named fallback if SQS is denied, option D demoted to an
> in-worker guard, and option B (streaming) rejected on evidence.**
> Evidence base (re-checked 2026-12-14): `docs/plans/52-lambda-hosting-variant.md`
> §13/§13.7 (timeout knob falsified), `docs/plans/61-haiku-toolcall-leak.md`
> §11 (budget math, `read=25s`, 24.7s cold seller invoke),
> `docs/plans/59-trace-panel-backend.md` (trace store, ledger limits),
> `apps/buyer-api/src/buyer_api/{main,turn_runner,paid,hooks,stores,traces,tools,agent}.py`,
> `packages/shared-python/src/shared_python/{ledger,dynamo_ledger,in_memory_ledger}.py`,
> `apps/seller-api/src/seller_api/main.py` (replay store),
> `apps/web/src/{App.tsx,apiClient.ts,types.ts,components/ChatPanel.tsx}`,
> `infra/src/stacks/{buyer-lambda,buyer-api}.ts`,
> `infra/runtime/{buyer-api/app.py,buyer-lambda/Dockerfile}`,
> `benchmarks/run.py`, `features/steps/buyer_steps.py`,
> `DONT-MODIFY-desafio-agentic-payments-x402.md` L48/L71 (verbatim, read-only).
> Authority: ADR 0005 (pinned gates are the only truth; frozen human
> acceptance before coding; author ≠ reviewer), Plan 52 §4.4/§13.7(c)
> option 1 ("new spec slice for buyer turn-shape … own spec"), Plan 52
> R2 (recorded, not solved), Plan 61 §11 risks.
> Provenance: `gauntlet_specifier`, 2026-12-14, branch
> `docs/async-turn-shape`.

**Goal of the decision.** A buyer turn that makes several paid seller
calls cannot complete inside the synchronous gateway window (§1).
The human picks the turn shape (options A–D, §4–§5) and the migration
shape (§6), after which implementation slices (§7) each freeze their
own acceptance before coding. This document decides nothing by
itself.

## 1. Problem and live evidence (2026-12-13/14)

| Fact | Evidence |
|---|---|
| HTTP API integration timeout hard-caps at 30s service-side; CDK caps at 29s. `TimeoutInMillis=120000` is undeployable by any mechanism (L2 prop, `CfnIntegration`, escape hatch); a forced synth would be false-green. | Plan 52 §13.7(a): verbatim CDK construct throw (`integration.d.ts:192-198`), AWS CLI 2.39.5 HTTP-API range 50–30,000ms, botocore `apigatewayv2` model max 30000. Re-probed this session (botocore 1.44.23: `IntegerWithLengthBetween50And30000`, documentation "[50-30000]"). |
| Buyer Lambda timeout is 29s (`buyer-lambda.ts:82`); one shared `HttpLambdaIntegration` with no timeout prop serves all routes. | Read this session; Plan 52 §13.0. |
| Live failure: authenticated multi-tool chat (aggregator + 4× `shipping_quotes`, each a paid seller Lambda invoke with CDP settle) exceeded 29s/30s → gateway 503 to the caller while server work completed invisibly. Single-tool turns complete fine post timeout-fix (Plan 61 §11: `read=25s` + pre-warm). | Coordinator live evidence 2026-12-13 (Plan 52 §13 preamble; brief for this spec). |
| Seller cold invoke measured 24.7s (secrets fetch + imports + CDP verify/settle); warm settles take seconds. Buyer httpx `read=25s` is sized to the cold invoke; one paid call = 2 seller invokes (unsigned 402 + signed retry). | Plan 61 §11; `paid.py:90-101` budget comment. |
| The knobs are exhausted: max honest knob-only gain ≈1s (Lambda 29→30s under the 30s integration default). | Plan 52 §13.7(a) conclusion. |
| Fargate parity: no explicit ALB `idleTimeout` anywhere (CDK/AWS default ≈60s), **and** the buyer Fargate `HttpApi`+VPC-link integration presumably also carries the 30s integration default — still unverified. So the synchronous shape is probably ~30s-capped on both variants, not just Lambda. | Plan 52 §13.2/§13.7(c), re-verified in §2 (`buyer-api.ts` read this session: HttpApi + VPC link, no timeout props). |

**Budget arithmetic (why D cannot be the whole answer — see §5.4).**
One paid call costs up to `2 × read=25s` of seller-wait in the worst
case. The observed failing turn has 5 paid calls (1 aggregator + 4
shipping), i.e. a worst-case seller-wait bound of `5 × 2 × 25s =
250s`, plus one Bedrock Converse call per tool round (initial call +
one per tool result + final answer). Even warm — seller settles in
"seconds" each (`paid.py:97`) — 10 seller invokes plus ≥6 model
calls exceed 30s, which is exactly what live showed (>29s, lower
bound only; no per-turn duration histogram exists in-repo, and none
is invented here). No single-call guarantee exists either: a first
paid call against a cold seller can consume ≈24.7s on one invoke
(Plan 61 §11), and the 2s pre-warm can only trigger/overlap that
cold start, never complete it.

## 2. Verified current state (anchors re-checked 2026-12-14)

| Piece | State today | Anchor |
|---|---|---|
| Sync chat flow | `POST /chat`: auth dep → `_require_sub` → `_resolve_session` (create/continue; foreign 403 generic, unknown 404 generic) → per-session `threading.Lock` → settings snapshot → mint `task_id` (uuid4) → `ledger.set_cap` → build `invocation_state` → append user history → `turn_runner.run` → `_release_unsettled` → trace record (swallowed on failure) → append assistant history → 200 `{task_id, session_id, status, outcome}`. Runner exception propagates as 500 and records no trace. | `main.py:404-461` |
| Runner | `StrandsTurnRunner.run`: tools factory → seller pre-warm → `build_agent(...)` (fresh Agent per turn, no history passed) → blocking `agent(message, invocation_state=...)` → `TurnOutcome(text=str(result), commits=_commits_from_agent_state(...))`; `unsettled` always `[]` in production (hook settles per completed call). | `turn_runner.py:166-191`, `agent.py:79-120` |
| Session/settings stores | **In-memory only** (`InMemorySessionStore`, `InMemorySettingsStore`, dict+lock). No Dynamo implementation exists in `stores.py`; the `user-settings` table in `infra/src/main.ts:34` has no buyer-api consumer. On Lambda, sessions/settings live per execution environment (Plan 52 R3) — they can vanish or split across environments. `SessionRecord.agent_state` is a small dict `{product_id, locked_store, coupon_code}` mutated only by `commit_order`/`clear_product_lock`; `history` is appended but **never read by the runner** (fresh agent, single message). | `stores.py:17-100`, `main.py:422,453-460`, `tools.py:55-82` |
| Ledger (durable part) | `Ledger` protocol is only `set_cap/reserve/settle/remaining`. Dynamo item `pk=TASK#<id>, sk=LEDGER` holds cap/spent/reserved + `reservations{tool_use_id: amount}`; **no user, status, outcome, or tool names**; settled reservations are REMOVEd. `LEDGER_BACKEND=dynamo` is set on both buyer stacks. | `ledger.py:5-9`, `dynamo_ledger.py:44-45,85,104,132-137`, Plan 59 §1 |
| Ledger idempotency (scope!) | Reserve is idempotent **per `(task_id, tool_use_id)`**: Dynamo condition `attribute_not_exists(reservations.#tid)`; re-reserve of the same id returns the standing reservation. Settle is idempotent per same pair (second settle no-ops once REMOVEd). This dedupes hook+executor double-entry within one agent run — it does **not** dedupe across runs, because Strands mints a new `toolUseId` per invocation. | `dynamo_ledger.py:97-121,140-175`, `paid.py:20-25`, `hooks.py:98-99` |
| Paid executor | `reserve → unsigned call → 402 parse → verify_accepts vs published price → sign once → signed retry → settle success`; timeout at either send settles `success=False` once and returns `{"blocked": "timeout", "tool": ...}` to the model. No wrapper-level retry. | `paid.py:382-435` |
| Seller replay guard (scope!) | `InMemoryReplayStore.check_and_record(proof_hash, route)` rejects an exact proof replay with 402, per seller process, TTL-bounded. It gates *replays of the same proof*; a re-run signs a fresh proof, so it provides **zero** protection against turn-retry double-charging. | `seller_api/main.py:483-506,688-696` |
| Traces (Plan 59) | `sk=TRACE` record at finalize: `{task_id, user_id, created_at, status, cap_usdc, spend_total_usdc, commits, blocked}` — metadata-only by design; **message/assistant text is never recorded**, so a trace cannot serve as a poll outcome. Read path is admin-only `GET /admin/traces` (gateway JWT + `Admins` group, store-not-read for non-admins, fingerprint audit). Runner-exception path writes no trace. | `traces.py:26-35,169-207`, `main.py:437-452,499-534` |
| Frontend chat | Single in-flight fetch: `performTurn` awaits `sendChatMessage`; global `sending` boolean drives the thinking bubble and disables the composer. **No polling anywhere** (`AgentMarkdown.tsx` even notes no streaming/polling endpoint exists). 401 (send or panels) → `handleSessionExpired` (sign-in view, transcript preserved in App memory). 500/network → failed turn with retry button (retry = new send, new server task). Conversations + tokens are **memory-only**: reload loses everything (copy in `ChatPanel.tsx:290` says so); app always boots to sign-in. CORS already allows `GET` on both buyer stacks (Plan 59). | `App.tsx:257-352,146-153,28-31`, `apiClient.ts:119-129`, `ChatPanel.tsx:332-346,157-171`, `buyer-lambda.ts:108-113`, `buyer-api.ts:102-107` |
| Infra (Lambda) | `BuyerLambdaStack`: one Function (1024MB, **29s**, x86_64, buyer-payment role), one shared `HttpLambdaIntegration` (payload 2.0, no timeout), 4 routes (`POST /chat`, `PUT /settings`, `POST /admin/invites`, `GET /admin/traces`) under one `HttpJwtAuthorizer`; explicit task-ledger grant; CORS `allowMethods [GET,POST,PUT,OPTIONS]`, no wildcard. Image `CMD ["app.handler"]`, CDK cmd override pins the same handler. | `buyer-lambda.ts:69-174`, `buyer-lambda/Dockerfile:19,36` |
| Infra (Fargate) | `BuyerApiStack`: ECS task behind ALB, fronted by HttpApi+JWT+VPC link; same 4 routes; no timeout/idle props anywhere. | `buyer-api.ts:45-176` |
| Benchmarks | `benchmarks/run.py` calls `build_agent` **in-process** (`run_case`, `asyncio.to_thread`), never HTTP/`POST /chat`. No gateway exists in that path. | `run.py:106-159,240-256` |
| Frozen feature steps | `features/steps/buyer_steps.py:1623` posts sync to `/chat` via TestClient and asserts the terminal outcome in the same call. Any breaking change to `POST /chat`'s response shape ripples into the frozen-suite harness. | read this session |
| SCP service allowance | Coordinator-verified allowed list (Plan 52 header): APIGW REST+HTTP, Lambda, S3, Bedrock, DynamoDB, Cognito, KMS, Secrets Manager, Logs; denied: ELB + CloudFront. **SQS is on neither list** — its allowance under the fellowship SCP is unverified. | Plan 52 header/provenance |

Consequences that shape every option below:

1. **A poll outcome cannot reuse the TRACE record** (metadata-only,
   no text). A new owner-readable task record is required under
   every async option (§6.1).
2. **The worker cannot share memory with the API.** Sessions and
   settings are in-memory in the API process; a worker Lambda is a
   different function/environment. The worker needs two things the
   API must hand over durably: the settings snapshot (already a
   per-turn copy — snapshot at enqueue, never re-read at execution)
   and `agent_state` (small dict; and its updated value must be
   persisted somewhere the *next* turn's API can read). History is
   not needed for execution (runner never reads it) but is part of
   the session record's coherence. This makes durable sessions a
   prerequisite decision (§6.4, Q3), not an implementation detail.
3. **Exactly-once paid execution must be designed, not assumed.**
   Queue/InvokeAsync delivery is at-least-once (AWS docs §11);
   ledger idempotency is per-`tool_use_id` within one run; the
   seller replay store only catches exact proof replays. A naive
   "retry the turn" can silently double-charge (fresh proof, fresh
   settle). The claim-once protocol in §6.3 is the control.
4. **The sync contract is load-bearing outside the web app**
   (feature steps, curl demos in the enunciate evidence). Migration
   shape (§6.5) matters as much as the queue choice.

## 3. Evaluation criteria

Each option (§4) is scored on the same axes: latency budget math
against the 30s cap; cost at fellow scale (Plan 48 §1.11 ≈US$20
budget context); failure semantics incl. paid-call idempotency;
frontend delta; trace compatibility (Plan 59 records); migration
(sync path kept? hybrid?); Fargate parity; test strategy without
live AWS in gates (ADR 0005); slice split/effort.

## 4. Options

### 4.1 Option A — 202 + queue → worker Lambda → poll (RECOMMENDED, conditional)

**Shape.** `POST` (async form, §6.5) authenticates, resolves the
session, snapshots settings, mints `task_id`, writes the task record
(`status=queued`), calls `ledger.set_cap`, enqueues `{task_id}`
only, and returns **202** `{task_id, session_id, status:"queued"}`
in well under the gateway window. A worker Lambda (same buyer image,
second Function, §6.6) consumes the queue with batch size 1, claims
the task (status `queued→running`, conditional), runs the **same**
`StrandsTurnRunner` against the stored snapshot/`agent_state`,
finalizes exactly as sync does (release unsettled → trace →
persist outcome + final `agent_state`), and writes
`status=completed` with the outcome. `GET /chat/tasks/{task_id}`
(same gateway JWT + app auth dep; **own-user only** — foreign or
unknown id → generic 404, §6.2) returns the task record; the
frontend polls it (§6.7). Admins keep using Plan 59 traces
(metadata); the poll endpoint stays owner-only even for admins
(their debugging surface remains `/admin/traces`).

**Latency math.** POST path is API-Lambda work only (auth, session
read, 2–3 Dynamo writes, one queue send) — milliseconds warm;
cold-start Strands import is the only slow component and it is
already paid today. Worker budget decouples from the gateway
entirely: Lambda timeout quota is 1800s (`gettingstarted-limits`,
§11); §6 proposes worker timeout 600s, queue visibility 660s, and
an in-worker turn deadline decision (Q6; recommendation 240s —
the observed failing turn is >29s and single calls are seconds warm
/ 24.7s cold, so 240s is generous headroom, not a promise derived
from a histogram that does not exist). Poll adds 0–2s detection
latency at a 2s interval; user-perceived total ≈ POST + queue
delivery (typically sub-second to seconds with batching window 0;
§11 ESM docs warn a configured batch window on low traffic can
delay invocation up to ~20s — pinned to 0) + turn + ≤1 poll
interval. The 30s cap binds **no** leg: every gateway request is a
short POST or GET.

**Cost (list-price anchors, us-east-1, labeled estimates).** SQS
standard $0.40/M requests and FIFO $0.50/M after 1M free/month
(pricing page confirms the 1M free tier, §11); one turn ≈ 1 send +
1 receive + 1 delete ⇒ at fellow volume (≪100k turns/mo) queue
cost rounds to **$0**. Worker Lambda: $0.20/M requests (1M free) +
$0.0000166667/GB-s x86 (400k GB-s free) — a 60s × 1GB turn is 60
GB-s (≈$0.001); even 10k such turns/mo ≈ $3 after free tier. Polls:
HTTP API $1.00/M after 1M free (Plan 52 D8) + millisecond Lambdas —
$0 at this scale. Total async increment ≈ **$0–4/mo worst-case**,
inside the fellow budget and far below the Fargate pair's
≈$33/mo ALB line (Plan 52 D8).

**Failure semantics / idempotency (the critical axis).** Delivery
is at-least-once: AWS states the SQS→Lambda handler "must be able
to process the same message multiple times" and recommends
idempotent functions (§11). §6.3's claim-once protocol gives:
duplicate delivery while `running`/`completed`/`failed` → ack,
**no execution, no new payments**; worker crash mid-turn → the
redelivery (after visibility expiry) finds `running`+stale →
transitions to `failed`, releases still-reserved ledger entries
(`ledger.settle(..., was_cancelled=True)` per remaining
`reservations` key — note the ledger stores no tool names, so the
worker must call the ledger protocol directly, not
`BudgetGuardCore.settle_for`, which no-ops on unknown tool names),
and writes a failed outcome. Payments **already settled** before
the crash stay settled (`spent_usdc` counts them; USDC settles are
not refundable by this system) — the poll outcome must surface
partial spend honestly (§6.2) rather than pretend free. Double
*execution* is prevented; partial-spend-on-crash is admitted and
quantified as the residual window (crash between a settle and the
outcome write — small against a 240s turn, nonzero, recorded R3).
Queue poison (message that can never be claimed, e.g. worker code
bug at claim) → DLQ after `maxReceiveCount`; claim bugs must fail
the task, not loop the message (§6.3).

**Frontend.** New poll loop (§6.7): thinking bubble persists across
polls (it is driven by `sending`, which now spans POST+polls);
401 mid-poll reuses `handleSessionExpired` verbatim and **resumes**
polling after re-sign-in while the task id is still in App memory
(transcript state already survives auth-view switches); reload
loses the task id with everything else memory-only (v1 accepted,
Q8). Retry button appears only on terminal failure and means a new
POST/new task (same semantics as today's retry).

**Traces.** Worker finalize writes the Plan 59 TRACE exactly as
sync does (same fields, same swallow-on-failure posture) — admin
surface unchanged. Execution-failure traces are a decision (Q7;
recommendation: write `status="failed"` traces for observability,
extending the status vocabulary the future panel must handle).

**Migration.** Additive endpoints first; sync `POST /chat` keeps
working for feature steps/curl/short turns (§6.5). No hybrid
deadline-switching (a turn cannot migrate mid-flight; speculative
parallel sync+async would double-pay). Retirement of sync is a
later human decision, not smuggled in.

**Fargate parity.** The same endpoints deploy on `BuyerApiStack`
(short POST/GET through ALB — the caps in §1 stop binding because
no request waits for a turn). Execution consumer differs: a
Fargate-side poller (background thread in the buyer task, or a
second task) consuming the same FIFO queue claims via the same
protocol — claim-once makes the two consumers safe against each
other (only one ever executes a given task). Fargate consumer
slice is deferred (Lambda is the live path); the contract is
parity-ready by construction.

**Tests.** Fake queue seam + fake Dynamo Table (Plan 59 precedent),
counting runner, TestClient poll flows, worker-handler units with
synthetic SQS events, duplicate/redelivery/crash-mid-turn cases,
frontend vitest with fake timers — full strategy in §7. No live
AWS/LLM in gates; live smoke post-deploy is human-authorized
(Plan 51 G1 precedent).

**Effort.** 4 implementation slices after S0 (§8): backend
endpoints/store, infra queue+worker, worker handler, frontend
polling. Largest of the viable options, because it is the only one
that also fixes ordering (FIFO per-session) and failure visibility
(DLQ) properly.

### 4.2 Option B — Streaming behind API Gateway (REJECTED on evidence)

**Shape as proposed.** Lambda response streaming carries tool/model
progress (or the final answer) over the single `POST /chat`
connection; no queue, no poll.

**Evidence against (three independent blockers, any one suffices):**

1. **HTTP API (v2) has no streaming transfer mode.** The v2
   `Integration`/`CreateIntegrationRequest` shapes in the pinned
   botocore 1.44.23 service model contain `TimeoutInMillis` but
   **no** response-transfer field (probe this session, §11); the
   REST (`apigateway`) model's `Integration` does carry
   `responseTransferMode` (`BUFFERED|STREAM`). Streaming behind
   *this* gateway therefore means migrating the buyer API from
   HTTP API to REST API — new authorizer model, new CORS/integration
   wiring — before streaming even exists.
2. **Python managed runtime cannot stream.** AWS documents:
   "Lambda supports response streaming on Node.js managed runtimes.
   For other languages, including Python, you can use a custom
   runtime … or use the Lambda Web Adapter" (§11). The buyer image
   is the managed Python RIC (`public.ecr.aws/lambda/python:3.13`,
   Plan 52 §9). A custom runtime or the web-adapter layer (rejected
   in Plan 52 D2 for the region×arch×runtime ARN matrix + subprocess
   shape) is a new runtime-maintenance surface.
3. **The app path is buffered end-to-end.** Mangum translates
   ASGI⇄payload-2.0 buffered events (`handler = Mangum(app)`);
   production runs a blocking `agent(message)` call that returns
   final text (`turn_runner.py:184`). Nothing emits incremental
   chunks today; `agent.stream()` exists upstream but is unwired,
   and wiring tool-loop events into an HTTP byte stream is new
   protocol design, not a knob.

**Worse failure semantics even if built:** streamed responses "are
not interrupted when the invoking client connection is broken" and
bill for full duration (§11) — a disconnect loses the result with
no poll recovery, strictly worse than A/C. REST streaming also
still faces integration-timeout configuration (the REST model's
doc notes >29s needs Regional/private API settings) — not a free
pass. **Verdict: rejected.** Revisit only if a future slice moves
the buyer to REST + a streaming-capable runtime for frontend-UX
reasons unrelated to the 30s cap; it is not a turn-shape fix.

### 4.3 Option C — `lambda:InvokeAsync` from the API + poll (viable fallback)

**Shape.** Identical API/frontend/poll/task-record design to A,
except enqueue = the API Lambda calling `lambda:Invoke` with
`InvocationType="Event"` on the worker function instead of
`SendMessage` to SQS. No public Function URL is involved (a public
Function URL cannot carry the Cognito JWT authorizer — function
URLs offer `NONE` or IAM auth only — so any "Function URL" reading
of this option must still sit behind the HTTP API + poll; a
browser-direct Function URL variant is rejected on auth grounds).

**Latency/cost.** Identical worker budget (≤1800s) and poll math.
Saves SQS request charges (pennies at this scale; both round to $0
under free tiers) and removes queue/ESM/DLQ resources. Adds an
IAM grant (`lambda:InvokeFunction` on the worker ARN for the
buyer-payment role) and the async-invoke request charge
($0.20/M, 1M free; payload ≤256KB charged as 1 request, §11 —
the `{task_id}`-only payload is trivially inside).

**Failure semantics — weaker ops, same idempotency burden.**
Async invokes are queued by the Lambda service itself (§11) with a
bounded retry policy (`MaximumRetryAttempts` 0–2, max event age)
and an optional on-failure destination. Without a destination,
exhausted events vanish except metrics/logs; with one, a second
queue/resource reappears (erasing the simplicity win). There is
**no per-session ordering**: concurrent invokes for one session
can interleave (A's FIFO group serialization has no equivalent),
so the session-consistency burden falls entirely on the claim
protocol + durable session versioning. Claim-once (§6.3) applies
unchanged — retries of the *invoke* must never re-execute a
claimed/settled turn.

**When C wins:** if the SQS SCP check (R1) fails, Lambda is already
allow-listed (Plan 52 header) and C is deployable with zero new
services. **Verdict: ranked #2 — the named fallback, triggered by
evidence (SCP), not by preference.**

### 4.4 Option D — Accept 30s + deadline-aware degradation (mitigation, not a fix)

**Shape.** Keep sync `POST /chat`; add a deadline guard: a
`BeforeToolCall`-style hook (the `BudgetGuard` pattern,
`hooks.py:145-153`, is the precedent) that cancels paid tools with
a structured `{"blocked": "deadline", ...}` result once elapsed >
budget, and shrink per-call httpx timeouts to the remaining budget
so calls *start* only if they can plausibly finish. The model then
answers from completed calls only (partial ranking).

**Quantified.** §1's arithmetic is the quantification: worst-case
seller-wait 250s vs a 29s ceiling; even capping each call at the
remaining budget cannot rescue the **first** cold call
(24.7s single invoke + signed retry + model rounds already
overflows), and any call *started* just before the deadline can
still be gateway-cut mid-settle — the degraded answer never
arrives, which is today's failure wearing a planner. Degradation
also corrupts the comparison the enunciate scenarios exist to
demonstrate (skipping 2 of 4 shipping quotes can flip the winner;
L29–39, L79–81 of the challenge). Per-call adaptive timeouts turn
cold multi-tool turns into guaranteed `blocked: timeout` results
— honest, but the demo's headline scenario (compare finalists'
delivered prices) silently becomes partial.

**Verdict: ranked #3 as a standalone answer (insufficient);
adopted as a complement inside A** — an in-worker turn deadline
(Q6) reusing the same blocked-result honesty, where exceeding it
degrades a 240s turn instead of truncating a 29s one. Effort as a
standalone slice is small (one hook + timeout plumbing); that
smallness is precisely its danger (it is shippable while solving
nothing structural).

## 5. Ranked comparison

| Axis | A: 202+SQS-FIFO+poll | B: streaming | C: InvokeAsync+poll | D: accept 30s+degrade |
|---|---|---|---|---|
| Beats 30s cap | Yes — no leg waits | Only via REST migration + custom runtime | Yes (same as A) | No — mitigates probability |
| Paid double-charge safety | Claim-once; duplicates acked | n/a (single execution, result lost on disconnect) | Claim-once; duplicates acked | Single execution; gateway-cut settles invisible |
| Ordering per session | FIFO group = session (serialized) | n/a | None — claim protocol only | In-process lock (today, per-env) |
| Failure visibility | DLQ + task `failed` outcome + traces | Client disconnect = loss | Destination config or metrics-only | Gateway 503 (today) |
| New services | SQS (+DLQ) | REST API + runtime change | None | None |
| SCP risk | **SQS allowance unverified (R1)** | REST allowed; runtime risk | Lambda already allowed | None |
| Cost @ fellow scale | ≈$0–4/mo | REST + streaming GB charges | ≈$0–3/mo | $0 (turns lost) |
| Frontend delta | Poll loop (medium) | Stream reader (medium+) | Poll loop (medium) | None |
| Migration risk | Additive endpoints (low) | Gateway migration (high) | Additive (low) | None (problem remains) |
| Fargate parity | Same endpoints; Fargate consumer later | ALB+REST rewrite | Same endpoints; task-role invoke | ALB idle still caps |
| Effort | 4 slices + S0 | Unknown/new runtime | 3 slices + S0 | 1 slice |
| **Rank** | **1 (conditional on R1 check)** | **4 — reject** | **2 — fallback** | **3 — complement only** |

## 6. Recommended design (option A, normative sketch for slice specs)

Slice specs (§8) freeze the exact shapes; the invariants below are
the contract those specs must preserve. Deviating from an invariant
is a new human-gate decision.

### 6.1 Task record (new, on `task-ledger`)

`pk=TASK#<task_id>, sk=TASK` (same table as LEDGER/TRACE items;
`grantReadWriteData` already covers it on both buyer stacks —
Plan 59 §D-D). Fields (exact sketch): `task_id`, `user_id` (sub),
`session_id`, `status` ∈ `queued|running|completed|failed`,
`created_at`, `updated_at`, `started_at` (nullable), `cap_usdc`
(Decimal via `str()` boundary, ledger precedent), `message`,
`invocation_state` (the exact dict built at enqueue — settings are
never re-read by the worker), `agent_state` (snapshot at enqueue),
`agent_state_final` (worker-written at completion), plus terminal
fields `outcome` (completed: today's `_chat_response` outcome
object verbatim `{text, clarification, commits, blocked}`;
failed: empty outcome + `blocked:[{"blocked":"execution_failed"}]`
sketch) and `spend_total_usdc` (terminal only, cap − remaining
after release — the honest partial-spend number). Message text
lives here (owner-readable) and **nowhere else new**: TRACE stays
metadata-only. TTL: none in v1 (traces have none either); a
retention decision is future work, recorded.

Store seam mirrors Plan 59: `TaskStore` protocol
(`create` conditional / `get` / `claim` / `complete` / `fail`) with
`InMemoryTaskStore` (memory backend, lock) and `DynamoTaskStore`
(same lazy Table resolution as ledger/traces; importing
`buyer_api.main` never imports boto3). Resolution mirrors
`_resolve_trace_store` exactly.

### 6.2 Endpoints (both buyer stacks, same JWT authorizer)

| Route | Behavior |
|---|---|
| `POST /chat/tasks` (new, additive) | Auth dep 401 → sub 401 → session resolve (403/404 generic, as today) → **no session lock held across the turn** → snapshot settings → mint task → `create` TASK(queued) → `ledger.set_cap` → enqueue `{task_id}` (FIFO: group=`session_id`, dedup=`task_id`) → **202** `{task_id, session_id, status:"queued"}`. Enqueue failure → TASK marked `failed` (spend 0) + generic 500. Unauthenticated ⇒ no task created, nothing enqueued (enunciate L71 leg, §9). |
| `GET /chat/tasks/{task_id}` (new) | Auth dep 401 → sub 401 → consistent read → unknown **or** `user_id != sub` → generic **404** (existence-oracle-free; stricter than the session 403 precedent — pinned in tests) → 200: while non-terminal `{task_id, session_id, status}`; terminal completed = today's `_chat_response` body **verbatim** (`status` here is the *task* status — see shape note); terminal failed = `{task_id, session_id, status:"failed", outcome:{...empty...}, spend_total_usdc}`. Store fault → generic 500, no exception text. |
| `POST /chat` (existing, unchanged in phase 1) | Byte-identical behavior; shares the extracted finalize helper (§6.3). |

*Shape note (decision for slice spec, recommendation pinned):*
today's `ChatResponse.status` is the **outcome** status
(`completed|clarification|cancelled`, `TurnOutcome`). Poll needs
both vocabularies. Recommendation (less breaking for the frontend):
completed poll body keeps today's `status` meaning (outcome status)
and adds `task_status:"completed"`; non-terminal bodies carry
`task_status` only; failed body carries `task_status:"failed"` plus
the empty outcome. The slice spec must pin ONE shape; frontend
types (`ChatResponse` today) evolve additively. Flagged here so
the vocabulary collision is a visible design point, not a footnote
(Q2 covers endpoint naming too).

### 6.3 Worker protocol (claim-once; identical for Lambda/Fargate consumers)

1. Receive message `{task_id}` (batch size 1). Read TASK
   (consistent). Missing ⇒ ack-drop with generic log (API-crash
   window R4; an orphan message must never execute blind).
2. **Claim**: conditional update `status: queued→running` +
   `started_at` (condition `status = queued`). Condition failure ⇒
   read state: `running` fresh ⇒ ack-skip (duplicate); `running`
   stale (age > visibility+grace, §6.6) ⇒ reap: release remaining
   reservations via `ledger.settle(task_id, tid, False, True)` per
   key, write `failed` outcome with partial spend, ack;
   `completed|failed` ⇒ ack-skip. **No path re-executes a claimed
   task.**
3. Build `TurnRequest` from the record (message, task_id,
   session_id, user_id, stored `invocation_state`, stored
   `agent_state` copy, Dynamo ledger, settings snapshot rebuilt
   from the stored invocation fields — slice spec pins the
   reconstruction; cap is **not** re-set: API set it at enqueue,
   worker re-setting would race its own reservations).
4. Pre-warm sellers (existing `_warm_sellers`), run the turn
   (in-worker deadline guard, Q6/D-complement). Runner exception ⇒
   reap-style finalize: release all still-reserved entries, write
   `failed` outcome (partial spend surfaced), **no TRACE** in v1
   unless Q7 says otherwise, ack (poison is the task's failure,
   not the queue's — redelivering raises cost, not correctness,
   only until maxReceiveCount; claim-once already prevents
   re-execution, so acking terminal-failed is the honest fast path).
5. Finalize in today's exact order: `_release_unsettled(runner-
   reported)` → TRACE record (swallow+generic-log on failure) →
   conditional `running→completed` write (outcome +
   `agent_state_final` + spend). If the conditional write fails
   (reaper won while a hung call overran visibility — §6.6 numbers
   make this a pathology, not a path), the worker logs generically
   and discards; settled spend is already in the ledger and the
   failed outcome's spend was computed at reap time (may understate
   a late settle — recorded honestly in R3).

Sync `POST /chat` (§6.5 phase 1) shares step 5's helper; its
exception semantics stay today's (500, no trace) — frozen legs
depend on it.

### 6.4 Prerequisite S0 — durable sessions (and settings-read coherence)

Without this, async guarantees degrade to "works while the API
Lambda env is warm-reused" — today's R3 luck, made load-bearing.
Normative minimum for S0: `DynamoSessionStore` implementing the
existing `SessionStore` protocol over `task-ledger`
(`pk=SESSION#<session_id>, sk=SESSION`: owner_sub, agent_state,
history, `version` counter). Worker write-back = conditional on
`version` (optimistic concurrency; FIFO per-session serialization
makes contention ≈0 in the async path; sync/async races during
transition are detected, not silently lost — slice spec pins the
conflict outcome). `threading.Lock` semantics do not transfer;
the lock becomes: FIFO group ordering (async) + version condition
(cross-path). Settings: the async path needs no settings store in
the worker (snapshot rides the TASK record), so Dynamo settings
are **not** on the async critical path — but the API-side
in-memory settings store remains an env-split hazard for the
snapshot itself (PUT in env A, snapshot read in env B). The
`user-settings` table exists unused; S0 scope decision (Q3):
recommend including `DynamoSettingsStore` in S0 (same module,
same slice family) since Plan 62 already investigates settings
load coherence. History item-size (Dynamo 400KB) and the
session-lock removal are recorded risks (R5); MVP conversations
are far below both.

### 6.5 Migration: additive first, sync retirement later

- **Phase 1 (this decision):** add `POST /chat/tasks` +
  `GET /chat/tasks/{id}`; web switches to them; sync `POST /chat`
  untouched (feature steps, curl demos, short-turn callers keep
  working; its 30s ceiling remains documented behavior, Plan 52
  R2). Rollback = web config/flag back to sync (server paths are
  additive).
- **Phase 2 (later human decision, not this spec):** either retire
  sync (breaking `POST /chat` → 202; feature steps migrate to poll
  in that slice — harness change flagged at that gate) or keep both
  permanently (dual-path maintenance cost accepted knowingly).
- **Rejected:** hybrid sync-with-speculative-async (double-pay
  risk), hybrid by client flag predicting duration (unpredictable —
  duration is model/tool-dependent), big-bang cutover in the first
  slice (frozen-suite harness ripple + no rollback).

Naming is a Q2 sub-decision: peer brief's `POST /chat` (202) is the
phase-2 end-state shape; recommendation is phase-1 additive
`/chat/tasks` resources (REST-clean: a task is a resource;
GET-by-id exists; sync `/chat` keeps its frozen meaning).

### 6.6 Infra sketch (slice S2 freezes numbers)

FIFO queue + DLQ (redrive `maxReceiveCount=3` ⇒ poison/claim-bugs
land in DLQ visible, never silently dropped; executions remain
claim-once regardless), `VisibilityTimeout` = worker timeout +
60s grace (recommendation: worker 600s ⇒ visibility 660s —
visibility must exceed function timeout or the message reappears
mid-execution; §11), ESM `BatchSize=1`,
`MaximumBatchingWindowInSeconds=0` (batching a 240s turn behind
others is pure latency), worker Function timeout 600s (quota
1800s headroom; Q6), same buyer image with CDK cmd
`['worker.handler']` (new `worker.py` in the buyer-lambda runtime
dir + one COPY line in `buyer-lambda/Dockerfile`; secrets-loader
ordering identical — loader before any `buyer_api` import, since
`signer.py` reads env at import, Plan 52 D4), IAM: API role
`sqs:SendMessage` on the queue ARN only; worker role
(existing buyer-payment role: task-ledger RW already granted) +
ESM polling rights via CDK grants; routes for the two new
endpoints on **both** buyer stacks (parity; Fargate poll routes
are inert until a Fargate consumer exists) under the existing JWT
authorizer; CORS already allows GET+POST (§2). SCP sweep in infra
tests must include the new types (SQS queue/DLQ are not in the
Plan 52 forbidden list, but the test must say so explicitly).
**Gate: coordinator verifies SQS allowance (R1) before S2 starts;
if denied, S2 becomes option C's infra (InvokeAsync destination =
Dynamo write by worker — worker unchanged, enqueue seam swaps).**

### 6.7 Frontend sketch (slice S4 freezes details)

`apiClient`: `createChatTask(token, req) → 202 body`,
`getChatTask(token, taskId) → poll body` (reuse `requestJson`/
`ApiError` mapping; 404 joins the status union). `App.performTurn`:
POST → store `{taskId, sessionId}` on the `LocalTurn` (new
optional fields), keep `sending=true`, start/continue a poll loop
(`setTimeout` chain, interval 2000ms recommendation, token
refreshed per poll via existing `resolveToken`): `queued|running`
→ keep thinking bubble; `completed` → existing outcome rendering
path verbatim (`TurnOutcomeView` unchanged); `failed` → error
bubble **without** the retry affordance conflating poll-transport
errors (network `ApiError(0)` on a *poll* ≠ turn failure: keep
polling next tick; only terminal `failed` fails the turn); 401 on
any poll → stop loop, `handleSessionExpired` (existing), and
**resume loop after successful re-sign-in** for in-memory pending
turns (auth success already re-renders App with transcript intact).
Composer/`sending` semantics unchanged (global single-flight, as
today). Reload: pending task ids vanish with all memory-only state
(today's documented posture — v1 copies stay truthful: add nothing
to storage; sessionStorage persistence was considered and rejected
for v1 because it contradicts the memory-only token/session design
(Plan 55 D6 cleanup); a "my recent tasks" list endpoint is the
honest recovery path — future slice, Q8). Retry on terminal-failed
= new POST (new task, new possible payments — pt-BR copy must not
promise "resume").

## 7. Test strategy (no live AWS/LLM in gates — ADR 0005)

| Slice | Locks (fake seams only) |
|---|---|
| S0 durable stores | Fake Table: session CRUD + owner/unknown semantics identical to in-memory legs; version-conflict conditional failure; settings snapshot coherence across two store instances over one fake Table (the env-split repro, offline). Existing in-memory tests stay untouched-green. |
| S1 backend | TestClient with fake runner + fake queue seam: 202 shape; enqueue message = `{task_id}` only; enqueue-failure → `failed` + spend 0 + 500; unauthenticated ⇒ counting fakes prove no task/no enqueue/no `set_cap`; poll: queued→running (no outcome leak), completed body == today's `_chat_response` verbatim (golden compare vs sync path with same fake outcome), failed body + partial spend after a settle-then-crash fake runner; foreign/unknown poll → identical generic 404 (body-equal assertion); store explosion → generic 500. Mutation pins on status-transition conditions and owner check (the survivors that matter). |
| S2 infra | `node:test` template assertions (Plan 52 harness): FIFO queue + DLQ + redrive count; ESM batchSize/window; worker timeout/visibility numbers; routes×2 stacks with JWT authorizer on every route; IAM action scoping (SendMessage only on queue ARN; no `sqs:*`); SCP type sweep incl. new SQS types allowed-listed explicitly; default synth template-count parity rules per Plan 52 D8 precedent. |
| S3 worker | Synthetic SQS events + fake runner + fake Table/ledger: claim-once (second delivery executes **zero** times — counting runner proof), stale-running reap (reservations released, partial spend in outcome, no re-execution), runner-exception reap, conditional-complete race discard, TRACE written-and-swallowed parity with sync finalize, `agent_state` write-back version condition. Cron-of-fakes: a settle-then-crash runner proves spend counted exactly once across redeliveries. |
| S4 frontend | vitest + fake timers: poll cadence; thinking bubble across queued→running→completed; poll 401 → sign-in + resume-after-re-login (task id in memory); poll network error ≠ turn failure; terminal failed bubble; reload loses pending (asserted posture, §6.7); retry = new POST (no task-id reuse). |
| Gates (each slice) | `./scripts/gates/check.sh` exit 0 (behavior+lint+complexity+deps+duplication+mutation per ADR 0005) + `npm test --prefix infra` where infra is touched. Suites frozen legs (ACC-001…086) zero-delta unless a slice spec explicitly binds new proposed ids (§10) after human freeze. Live verification (one real multi-tool turn, traces + poll sequence) is a post-deploy, human-authorized smoke — never a gate. |

## 8. Risks

- **R1 — SQS under the fellowship SCP is unverified (§2).** If
  denied, option A cannot deploy in-account; option C (Lambda
  already allow-listed) replaces the enqueue seam with no worker/
  endpoint/frontend changes. *Mitigation is procedural: coordinator
  verifies before S2 (one policy read / trial synth-deploy in the
  coordinator's deploy step). This spec's ranking is conditional on
  that check — stated, not buried.*
- **R2 — Durable-session prerequisite cost (S0).** Session version
  semantics replace the threading lock; sync/async cross-path races
  during phase 1 need the version-conflict outcome pinned in S0's
  spec. Deferring S0 makes async correctness depend on Lambda
  env-reuse luck (§2 consequence 2).
- **R3 — Crash-after-settle partial spend.** Claim-once prevents
  double-charging; it cannot refund settles from an attempt that
  died before writing its outcome. The failed outcome surfaces
  `spend_total_usdc` so the user/admin sees paid-without-answer
  turns instead of hiding them. Window shrinks with worker
  reliability (no 29s truncation pressure anymore) but never
  reaches zero — on-chain settles are irreversible in this system.
- **R4 — API crash between TASK create and enqueue** leaves a
  `queued` task nobody will execute (no message exists to
  redeliver). Window is milliseconds on a warm env; a sweeper
  (poll-side lazy `queued`-too-old ⇒ `failed`) is a recorded
  follow-up, not v1 scope. Worker-side missing-TASK ack-drop (§6.3
  step 1) covers the mirror-image orphan.
- **R5 — Indefinite retention + item growth.** TASK records carry
  message text indefinitely (traces set the no-TTL precedent);
  session history in one Dynamo item approaches the 400KB ceiling
  only at demo++ scale. Both recorded; neither blocks v1.
- **R6 — Dual-path maintenance (phase 1).** Sync and async finalize
  share a helper, but two contracts live until the phase-2
  decision; every buyer change is tested against both. Accepted
  knowingly as the price of zero frozen-suite breakage.
- **R7 — FIFO dedup window.** Enqueue dedup (`task_id`) holds for
  the documented 5-minute FIFO interval; retries after that rely
  on claim-once, not dedup. Correctness never depends on dedup —
  it is an optimization, and the spec treats it that way.
- **R8 — Poll load/throttling.** 2s polls × concurrent turns are
  trivial at fellow scale (account throttle 10,000 rps, §11);
  no backoff machinery in v1 beyond the fixed interval.

## 9. Enunciate alignment (read-only; L71/L48)

- **L71** (verbatim in `DONT-MODIFY-*.md:71`): "Repita o pedido com
  o token de uma conta convidada e autenticada e **mostre a tarefa
  em execução**" — show the task in execution. The synchronous
  shape cannot literally satisfy this (no observable in-flight
  task; the UI shows a spinner over one fetch). Option A's poll
  surface (`queued → running → completed`, trace id correlatable)
  is the honest implementation of the enunciate's own wording:
  the task *is* the unit of execution, visible while it runs.
  The same line's first half — unauthenticated call returns 401
  and "não criou tarefa nem iniciou compra" (created no task,
  started no purchase) — is pinned as an S1 test (§7) and holds
  identically on the async path (auth dep precedes create/enqueue).
- **L48** requires token validation on every route that starts
  tasks, configures the spend cap, or drives the buyer. Both new
  routes authenticate (gateway JWT + app dep); poll is a read but
  reveals outcome text, so owner-only enforcement is the correct
  reading, stricter than the letter.
- **L71/L72 budget-evidence lines** (cap outside chat; blocked
  purchase record): unchanged — cap is still set server-side from
  settings snapshot before any execution (§6.2), now at enqueue;
  blocked/timeout results still reach the model and the trace.

## 10. Decision questions for the human gate (recommendation first)

One gate at a time (coordinator marshals, Plan 19). Each answer
below is a freeze act for its slice spec (§7), nothing more.

- **Q1 — Option: approve A (202+SQS-FIFO+poll) as ranked #1,
  conditional on the coordinator verifying SQS is SCP-allowed
  before S2, with C (InvokeAsync) as automatic fallback if denied?**
  *Recommend: yes.* Alternative: pick C now to skip the check —
  trades FIFO ordering + DLQ visibility for pennies; only worth it
  if the coordinator already knows SQS is denied.
- **Q2 — Migration shape: additive phase 1 (`POST /chat/tasks` +
  poll; sync `/chat` untouched, retirement decided later) vs
  breaking `POST /chat → 202` now?** *Recommend: additive.* The
  breaking shape is cleaner long-term but ripples into frozen
  feature steps (`buyer_steps.py:1623`) in the first slices with
  no rollback. Sub-decision included here: pin the poll body shape
  (§6.2 shape note) in S1's spec.
- **Q3 — Approve prerequisite S0 (Dynamo-backed session store;
  settings store included?) before async execution slices?**
  *Recommend: yes, both stores in S0* (one stores module, fixes
  Plan 52 R3 + the snapshot env-split hazard together; Plan 62 is
  the adjacent investigation). Alternative: snapshot-carried
  `agent_state` with in-memory sessions retained — async then
  silently depends on env-reuse luck (§2 consequence 2); rejected
  as design, acceptable only as an explicit human deferral.
- **Q4 — Approve claim-once semantics: a crashed mid-turn task
  ends `failed` with partial `spend_total_usdc` surfaced, and is
  never auto-retried (user retry = new paid task)?**
  *Recommend: yes.* This is the "never double-charge" guarantee's
  exact boundary (R3). Alternative (memoized paid-call replay for
  true exactly-once retries) is a larger design (settled-call
  registry + resource caching) — named future work if the human
  wants retry-without-repay.
- **Q5 — FIFO (group=session, dedup=task_id) vs standard queue?**
  *Recommend: FIFO.* Ordering per session replaces the in-process
  lock's meaning; cost delta is $0 at this scale (R7). Standard
  only if SQS-FIFO were SCP-denied while standard allowed
  (unlikely split; coordinator check covers both).
- **Q6 — Worker numbers: timeout 600s, visibility 660s, in-worker
  turn deadline 240s as `blocked:"deadline"` (option D inside A)?**
  *Recommend: yes as starting pins for S2/S3 specs* — ceilings,
  not measurements; the first live smoke (§7) is where a human
  revises them with evidence. Any smaller worker timeout must
  keep `visibility > worker timeout` invariant.
- **Q7 — Execution-failure traces: write Plan 59 TRACE records
  with `status="failed"` for failed tasks (extending today's
  outcome-status vocabulary `completed|clarification|cancelled`)?**
  *Recommend: yes* — admins otherwise cannot see paid-but-failed
  turns in their panel. Alternative: poll-only visibility (today's
  no-trace-on-exception parity).
- **Q8 — Reload recovery: accept v1 = reload abandons the pending
  turn client-side (server completes; admin trace exists; user
  re-login shows nothing), with a "my recent tasks" list as a
  follow-up slice?** *Recommend: yes for v1.* Alternative:
  sessionStorage task-id persistence now — contradicts the
  memory-only session design; list endpoint is the honest path.

## 11. Gherkin delta proposal — PROPOSED ONLY (requires human freeze)

**No `.feature` file is written or edited by this spec.** Numbering
note (collision hazard, coordinator to confirm at freeze): frozen
features run ACC-001…086 (`features/009`); ACC-087…090 are reserved
by Plan 60 §5 for its S4 freeze; Plan 59's earlier ACC-079…082
proposals were superseded in numbering by Plan 60 and remain
unfrozen. Proposals below therefore start at **ACC-091** (human may
renumber at freeze; ids are placeholders until then).

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-091 | Authenticated async create → 202 queued; poll transitions queued→running→completed with the verbatim sync outcome shape | §6.2/§6.3; L71 "tarefa em execução" |
| ACC-092 | Unauthenticated async create → 401, no task record, no enqueue, no ledger cap, no purchase started | L71 first half; L48 |
| ACC-093 | Foreign-user poll (valid token, other user's task) → generic 404 identical to unknown id; no outcome content revealed | §6.2 |
| ACC-094 | Duplicate queue delivery of a claimed/completed task → task executes exactly once; each paid tool settles at most once (counting fakes) | §6.3 claim-once; R3 boundary |
| ACC-095 | Worker crash after a settle, before outcome → task `failed`, reservations released, partial `spend_total_usdc` > 0 surfaced, no re-execution on redelivery | §6.3 step 4; Q4 |
| ACC-096 | Multi-tool turn exceeding 30s of tool/model work completes via async path with all funded comparisons present (the §1 live failure, as acceptance) | §1; Plan 52 §13.7(c) option 1 |

Zero-delta requirement for implementation slices: ACC-001…086
unchanged (sync path §6.5 phase 1) unless the human freeze for a
specific slice explicitly binds a delta — in which case deferred
ids (087…090, 091…) are frozen by the human, never by a coder.

## 12. Slice split (path-disjoint order; specs freeze per slice)

| Slice | Scope | Touches | Depends on |
|---|---|---|---|
| S0 | Durable `SessionStore` (+ `SettingsStore` per Q3) over `task-ledger`; version-conflict semantics | `apps/buyer-api/src/buyer_api/stores.py` (+new dynamo module), `main.py` resolution, tests + root mirror | — (first) |
| S1 | `TaskStore` + `POST /chat/tasks` + `GET /chat/tasks/{id}` + enqueue **seam** (fake in tests; no AWS) + sync finalize extraction | `apps/buyer-api/**`, `tests/test_buyer_hardening.py` mirror | S0 contract; snapshot fields frozen in §6.1 |
| S2 | Infra: FIFO queue+DLQ, worker Function+ESM, IAM, 2 routes ×2 stacks, CORS verify, SCP sweep | `infra/src/stacks/{buyer-lambda,buyer-api}.ts`, `infra/test/**` | R1 check (Q1); §6.6 numbers (Q6) |
| S3 | Worker handler (`worker.py`, claim-once protocol §6.3) + composition; runtime Dockerfile COPY | `apps/buyer-api/**` (worker module), `infra/runtime/buyer-lambda/Dockerfile`, tests | S1 + S2 shapes |
| S4 | Frontend polling (§6.7) | `apps/web/**` only | S1 contract (mockable in parallel with S2/S3) |

Parallel-safe after their contracts freeze: S1 ∥ S2 (disjoint
paths: `apps/**` vs `infra/**`; shared literal risk = the §6.1
field names, frozen above). S3 waits for both shapes. S4 needs
only S1's HTTP contract. One human approval gate at a time across
sessions (Plan 19); thresholds are never renegotiated in-loop
(ADR 0005; max 2 loop-backs per cause, Plan 15).

## 13. Sources

- Repo anchors (verified 2026-12-14, §1–§2): Plan 52 §13/§13.7,
  Plan 61 §11, Plan 59 §1/§D-B/§D-C, `buyer_api/{main,turn_runner,
  paid,hooks,stores,traces,tools,agent}.py`,
  `shared_python/{ledger,dynamo_ledger}.py`, `seller_api/main.py`
  (replay store :483-506), `apps/web/src/{App.tsx,apiClient.ts,
  types.ts,components/ChatPanel.tsx}`,
  `infra/src/stacks/{buyer-lambda,buyer-api}.ts`,
  `infra/runtime/buyer-lambda/Dockerfile`, `benchmarks/run.py`,
  `features/steps/buyer_steps.py:1623`,
  `DONT-MODIFY-desafio-agentic-payments-x402.md` L48/L71 (verbatim).
- Botocore 1.44.23 service-model probes (this session, repo venv):
  `apigatewayv2` `Integration`/`CreateIntegrationRequest` members
  (no transfer-mode field; `TimeoutInMillis` =
  `IntegerWithLengthBetween50And30000` "[50-30000]");
  `apigateway` `Integration.responseTransferMode`
  (`BUFFERED|STREAM`) and timeout documentation (“increase … only
  for Regional or private APIs”); `lambda` `InvocationType` enum
  (`Event|RequestResponse|DryRun`).
- AWS documentation (accessed 2026-12-14):
  Lambda response streaming — Python managed-runtime limitation,
  custom-runtime/Web-Adapter alternatives, disconnect billing
  (https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html);
  API Gateway Lambda streaming transfer format + supported-
  combination table (https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode-lambda.html);
  Lambda quotas — 1800s timeout, 1MB async / 6MB sync payloads
  (https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html);
  async invocation semantics, service-side queue, 202
  (https://docs.aws.amazon.com/lambda/latest/dg/invocation-async.html);
  SQS→Lambda ESM — at-least-once, idempotency recommendation,
  batching-window low-traffic delay note, visibility semantics
  (https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html);
  SQS FIFO queues — dedup/groups
  (https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues.html);
  API Gateway quotas — 10,000 rps/account-region
  (https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html).
- Pricing pages (accessed 2026-12-14; list-price anchors labeled
  estimates in §4): Lambda requests $0.20/M, x86 duration
  $0.0000166667/GB-s, free tiers 1M requests / 400k GB-s, async
  event chunking (https://aws.amazon.com/lambda/pricing/);
  SQS 1M requests/month free tier, per-request metering
  (https://aws.amazon.com/sqs/pricing/); HTTP API $1.00/M after
  1M free (Plan 52 D8 cost note, same pricing family).

## 14. Handoff

```
goal: spec-only async chat turn shape (options A-D ranked, recommendation-first) — docs/plans/63-async-chat-turns.md
acceptance: none bound (ADR 0005 item 3 — QA verdict is human review of this doc; §11 ACC-091…096 PROPOSED only, requires human freeze; implementation slices freeze their own acceptance per §7)
diff: docs/plans/63-async-chat-turns.md only (spec-only; no code, no features/**, no infra, no DONT-MODIFY)
gates: N/A (spec slice; verification = anchors §1-§2 re-checkable in worktree + botocore/AWS-docs probes §13, dated 2026-12-14)
loops: 0
pending: human gate Q1-Q8 (§10) → S0 spec → S1/S2 (parallel-safe) → S3 → S4 per §12; R1 SQS-SCP check gates S2 (fallback = option C seam swap)
risks: R1 SCP unknown · R2 session prerequisite · R3 crash-after-settle partial spend (never double-charge ≠ never partial-spend) · R4 orphan queued task · headline: ledger idempotency is per-tool_use_id within one run — queue retries must be claim-once or paid turns double-charge
```

## 15. S2 freeze (2026-12-14, coordinator-approved numbers)

Human gate discharged per Plan 67 §12 (Q1 = yes, SQS SCP verified;
Q6 numbers approved). This appendix freezes the coordinator's S2
numbers verbatim and **supersedes** the §6.6 sketch and the §12 S2/S3
rows where noted below; §6.6/§12 bodies are unedited. S2 is infra
synth only — no deploy, no AWS calls. S1 owns the app-side enqueue
contract; S3 owns worker logic, ack semantics (§6.3), and the
in-worker deadline.

| Item | Frozen value | Owner stack |
|---|---|---|
| Main queue | `buyer-chat-tasks.fifo`; FIFO `true`; `VisibilityTimeout` 660s; `MessageRetentionPeriod` 1209600s (14 days); `ContentBasedDeduplication` `false`; `RedrivePolicy` → DLQ, `maxReceiveCount` 3 | `BuyerApiStack` |
| DLQ | `buyer-chat-tasks-dlq.fifo`; FIFO `true`; `VisibilityTimeout` 660s; `MessageRetentionPeriod` 1209600s (14 days) | `BuyerApiStack` |
| Worker Function | Image `infra/runtime/buyer-worker/Dockerfile`; CDK cmd override `['app.worker_handler']`; memory 1024; timeout 600s; `x86_64`; `ReservedConcurrentExecutions` 10 | `BuyerLambdaStack` |
| Event source | `SqsEventSource` on main queue: `BatchSize` 1, `MaximumBatchingWindowInSeconds` 0; partial-batch reporting **not** enabled in S2 | `BuyerLambdaStack` |
| Queue env | `CHAT_TASK_QUEUE_URL` = main queue URL on API Lambda, Fargate buyer container, and worker Lambda (9 keys each) | both |
| Routes | `POST /chat/tasks`, `GET /chat/tasks/{task_id}` (§6.2 spelling) under the existing JWT authorizer | both |
| Wiring | No new stack; required `chatTaskQueue: sqs.Queue` prop; `main.ts` wires `buyerApiStack.chatTaskQueue`; default synth template count unchanged (Plan 52 D8) | `BuyerLambdaStack` / `main.ts` |

Contract:

- **Ownership.** `BuyerApiStack` owns the FIFO queue + DLQ and is
  always deployed in the default synth (constructed before
  `BuyerLambdaStack` in `main.ts` and in both Jest harnesses); it
  exposes `chatTaskQueue` (and the DLQ if useful).
  `BuyerLambdaStack` receives the queue via the new required props
  field (cross-stack intrinsic) and owns the worker Function + ESM.
  `ContentBasedDeduplication=false` because the dedup id is
  `task_id` per §6.2, applied app-side in S1.
- **Worker image + stub.** NEW `infra/runtime/buyer-worker/Dockerfile`
  — a variant of `buyer-lambda/Dockerfile` (same pinned base image,
  same COPY closure) carrying a stub `app.py` instead of the API
  `app.py` copy. CDK cmd `['app.worker_handler']` **supersedes**
  §6.6's sketch `['worker.handler']`. `infra/runtime/buyer-worker/app.py`
  defines `worker_handler(event, context=None)`; inside the function
  it lazily imports `buyer_api.worker.handler` (the S3 contract name,
  frozen here) and delegates if importable, otherwise returns a
  structured not-implemented event dict containing at least `status`
  and the record count. The stub must **not** import `buyer_api` at
  module top level (signer env-at-import, Plan 52 D4); S3 owns
  `buyer_api.worker` logic and replaces/augments this delegation.
- **Env parity.** `CHAT_TASK_QUEUE_URL` is a new frozen name (no
  prior contract exists in `apps/**`). Worker env = current API
  Lambda env set (8 keys) + `CHAT_TASK_QUEUE_URL` = 9 keys; Fargate
  buyer container env (8 keys) + `CHAT_TASK_QUEUE_URL` = 9 keys.
- **Roles / IAM.** Reuse the shared buyer-payment role
  (`KmsStack.buyerPaymentRole`) for API Lambda + worker Lambda +
  Fargate task — it is already a single role object, so grants land
  as a union on every principal of that role; a per-function split
  would need a new role and is out of S2 scope, recorded honestly.
  API grant: `sqs:SendMessage` on the main queue ARN only. Worker
  consume: CDK `grantConsumeMessages` set (`sqs:ReceiveMessage`,
  `sqs:DeleteMessage`, `sqs:ChangeMessageVisibility`,
  `sqs:GetQueueAttributes`, `sqs:GetQueueUrl`) scoped to the queue
  ARN, plus whatever synth shows for the DLQ — the coder probes and
  pins the actual statements, no wildcards. No `sqs:*` actions, no
  `*` SQS resources anywhere.
- **CORS correction.** The peer-brief premise `[POST,PUT,OPTIONS]`
  is stale: both stacks already pin `[GET,POST,PUT,OPTIONS]`
  (`buyer-lambda.ts`, `buyer-api.ts`,
  `lambda-stacks.test.ts` `EXPECTED_BUYER_CORS_CONFIGURATION`).
  S2 makes **no** CORS change.
- **SCP sweep.** No ELB/CloudFront resources are introduced; SQS
  queue/DLQ (`AWS::SQS::Queue`) and `AWS::Lambda::EventSourceMapping`
  types are explicitly allowed in the sweep assertions.

Jest acceptance (coder scope): extend `infra/test/lambda-stacks.test.ts`;
minimal count/env/route updates in `infra/test/app-stacks.test.ts`
(buyer Fargate routes 5→7, env 8→9 keys, `/tasks` assertions rescoped
to non-buyer templates). Assertions: queue attrs (FIFO, visibility
660, retention 1209600, `RedrivePolicy` `maxReceiveCount` 3 targeting
the DLQ), DLQ FIFO, ESM `BatchSize` 1 + window 0 + `EventSourceArn`
refs queue, worker timeout 600 + cmd `app.worker_handler` + reserved
10, API function still 29s/`app.handler`, routes ×2 stacks with JWT
on every route, IAM scoping (`SendMessage` scoped, no `sqs:*`
wildcard actions, no `*` SQS resources — scan the KmsStack-synthesized
role policies, where the shared-role statements land), env sets exact
(API 9, worker 9, Fargate container 9), CloudFront count 0 in both
buyer stacks, ELB count in `BuyerLambdaStack` 0, queues only in
`BuyerApiStack` (count 2), ESM only in `BuyerLambdaStack` (count 1),
no reserved Lambda env keys on any function.

Existing-test fallout the coder must handle: `lambdaFunction()` /
`onlyResource` helpers assume exactly 1 Lambda function in
`BuyerLambdaStack` (now 2 — distinguish by `ImageConfig.Command`);
`assertLambdaRoutes` must target the API integration only;
cross-cutting `/tasks` bans rescoped; the standalone
`BuyerLambdaStack` grant test must supply a queue.

S3 handoff correction: S3 implements `buyer_api.worker.handler` and
adjusts the buyer-worker stub/`Dockerfile` — **not**
`infra/runtime/buyer-lambda/Dockerfile` as §12 sketched.

Rollback / risks (one line each): queue + routes are additive —
rollback removes them without touching sync paths; default synth
(`LAMBDA_HOSTING` unset) gains queues + routes in `BuyerApiStack`
but no worker/ESM; shared-role union grants (above) are S2's
accepted least-privilege ceiling; DLQ consume grant is pinned from
actual synth at code time, not assumed here.

```
goal: S2 infra freeze for async chat turns (Plan 63 option A) — docs/plans/63-async-chat-turns.md §15
acceptance: this §15 frozen numbers + Jest assertions above (ADR 0005 item 3 — coder codes against this freeze; no coder started by this specifier slice)
diff: specifier slice = docs/plans/63-async-chat-turns.md §15 append only; coder diff bounded to infra/src/stacks/{buyer-api,buyer-lambda}.ts, infra/src/main.ts, infra/runtime/buyer-worker/{Dockerfile,app.py}, infra/test/{lambda-stacks,app-stacks}.test.ts
gates: coder gates = ./scripts/gates/check.sh exit 0 + npm test --prefix infra green, synth only (no deploy, no AWS calls); specifier slice gates N/A (docs-only append)
loops: 0
pending: coordinator code gate → S2 coder; S3 implements buyer_api.worker.handler on the frozen stub contract
risks: shared buyer-payment role = union grants across API/worker/Fargate (split needs new role) · DLQ grant pinned from synth, not pre-assumed · §6.6 worker.handler sketch superseded by app.worker_handler
```

## 16. S1 outcome (async endpoints + enqueue seam + sync finalize extraction, gauntlet complete)

> Executed 2026-12-14 on branch `slice/async-s1-endpoints` under the
> coordinator relay (async ownership forked; merges route to the MAIN
> coordinator only — this slice never self-merges, never deploys).
> Sequence: coder (TDD; loop-back 1 step-cap, loop-back 1 test-gate
> route-pin) → cleaner → architect → hardender (mutation loop 1) →
> QA. Downstream roles received diff + raw gate output only. Human
> gate (Plan 67 §12 CONFIRMED) already in force: option A backbone,
> additive phase-1 (sync `/chat` untouched), claim-once, FIFO,
> 600/660/240 pins for S2/S3, failed TRACE posture for S3, A2 adopted
> in-program (WS slices separate — not S1), Q12 pointer+poll (poll
> GET is the source of truth).

**Delivered (§6.2/§12 S1):** `POST /chat/tasks` (same JWT auth dep:
401 dep → 401 sub → session resolve 403/404 generic → no session lock
→ settings snapshot → mint → S0b `TaskStore.create` TASK(queued)
with §6.1/Plan 68 §5 carriage verbatim (`schema_version=1`,
`settings_snapshot` + exact `invocation_state` (no cap),
`agent_state` deepcopy, `session_version` int CAS anchor from the
S0a session record, `cap_usdc` float, `message`) → `ledger.set_cap`
→ enqueue → **202** `{task_id, session_id, status:"queued"}` exactly;
enqueue/set_cap failure → TASK `failed` spend `0.0`
(`blocked:[{"blocked":"enqueue_failed"}]`) + generic 500, no seam
text leaked; S1 never runs the agent (counting-runner pin = 0)).
`GET /chat/tasks/{task_id}` owner-only poll: 401 unauthenticated /
missing-sub; unknown **or** foreign → ONE identical generic 404
`Task not found` (byte-equal pinned, existence-oracle-free); store
fault → generic 500. Poll shapes pinned per §6.2 shape-note
recommendation: queued/running `{task_id, session_id, task_status}`
only (no outcome leak); completed = today's `_chat_response` body
verbatim (sync 4-key outcome) + `task_status:"completed"`, top-level
`status` = stored outcome status when present else `"completed"`;
failed `{task_id, session_id, status:"failed",
task_status:"failed", outcome:{...empty...},
spend_total_usdc}`. Sync finalize extraction: `_finalize_turn`
(release unsettled → metadata TRACE swallow, returns spend/None)
shared by sync now and the S3 worker (§6.3 step 5); sync
`POST /chat` byte-behavior preserved (existing `test_chat`
untouched-green).

**Enqueue seam decision (new `buyer_api/enqueue.py`):**
`TaskEnqueuer.enqueue(task_id, *, session_id)` — message body is
exactly `{"task_id": ...}`; `session_id` travels only as the FIFO
group id, `task_id` as dedup id (§6.2). Resolution mirrors the
store resolvers (`_resolve_task_enqueuer`): injected enqueuer wins;
else non-empty **`CHAT_TASK_QUEUE_URL`** (pinned literal S2 sets per
stack; `AWS_REGION`/`SQS_ENDPOINT_URL` honored) selects
`SqsTaskEnqueuer` whose boto3 client is built lazily on first
enqueue (importing `buyer_api.enqueue`/`buyer_api.main` constructs
no boto3 client — probe-pinned); **unset/empty fails closed**:
`FailClosedTaskEnqueuer` raises instead of no-op-202 (a silent no-op
would orphan the task queued forever, §8 R4), so create surfaces
failed-task + generic 500 until S2 wires the env var. Sync path
never touches the seam. No AWS/SQS in gates (fake client/fake
boto3 module only). Composition fence honored: additive route/
resolver/finalize edits in `main.py` reusing S0b
`_resolve_task_store`; `_resolve_session`/`_persist_session`
untouched.

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test (2636 passed, 20 skipped) / PASS lint / PASS complexity
(0 at/over CRAP 10) / PASS deps (4/4) / PASS duplication (0.71% <
0.8) / PASS mutation (survived=0 unchecked=0)`. Frozen suite (QA,
public interfaces): 80 passed, 20 skipped, 0 failed —
`features/**` zero-delta confirmed. Mutation path: 22 survived +
10 unchecked (`_poll_outcome`/`_poll_spend`/`_poll_body` defaults,
`_finalize_turn` spend/created_at, `_task_unavailable` no-tests,
lazy `_sqs_client` boto3 branch) → hardender root-mirror pins
(fake-boto3 lazy-client counts) → re-run PASS, no equivalents.
Architect PASS (non-blocking: botocore-at-import precedent,
dual closure/`app.state` access, structural `object` client seam).
QA verdict: **PASS**, 0 bounce to coder; black-box HTTP probes
(a)–(e) + completed/failed/enqueue-failure shapes all green.

**Loops:** coder-cap 1; test-gate route-pin 1 (root-mirror
authorizer route set +2 paths); cleaner-cap 1 (3 simplifications,
principal-verified by gate re-runs); architect-cap 1 (report
complete; import probes closed by principal); mutation 1
(hardender). No cause hit the 2-loop escalation cap.

```
goal: Plan 63 S1 — POST /chat/tasks (202, snapshot carriage, FIFO enqueue seam, fail-closed default) + owner poll GET /chat/tasks/{id} + shared _finalize_turn; sync /chat untouched phase-1
acceptance: Plan 63 §6.2/§7 S1 row verified; frozen ACC-001…086 zero-delta (features untouched); ACC-091…096 PROPOSED only — NOT written, binding status pending human freeze (Plan 63 §11)
diff: apps/buyer-api (new enqueue.py; main.py additive routes/resolver/finalize; test_chat_tasks), tests/ mirrors (test_chat_tasks_hardening, test_buyer_hardening route pin), this plan outcome — PR on slice/async-s1-endpoints, no merge, no deploy
gates: check.sh PASS test/lint/complexity/deps/duplication/mutation (survived=0 unchecked=0), exit 0; features 80 passed/20 skipped/0 failed (QA)
loops: coder-cap 1, test-gate 1, cleaner-cap 1, architect-cap 1, mutation 1; QA bounce 0
pending: human freeze ACC-091…096 (external) → MAIN-coordinator merge gate → S2 (set CHAT_TASK_QUEUE_URL + queue/worker infra; SQS-FIFO) ∥ S3 spec must pin whether worker stores outcome.status (see risks); S4 consumes task_status for non-terminal polls
risks: completed-poll status falls back to "completed" when stored outcome lacks status (S3 must store it for clarification fidelity) · failed blocked literal "enqueue_failed" is S1-specific (worker failures use §6.1 execution_failed sketch) · endpoints-before-S2-env deploy would fail closed 500 (honest, sequenced by coordinator) · duplication margin 0.71% vs 0.8 ceiling — watch next slices
```

## 17. S2 queue-move fix freeze (2026-12-14, LIVE deploy failure)

**Failure (main coordinator deploy 2026-12-13, twice):**
`cdk deploy BuyerLambdaStack` pulls `SellerApiStack` as a dependency
because the queue ARN is owned by `BuyerApiStack` and
`BuyerApiStack` consumes `SellerApiStack`'s URL export
(chain `SellerApiStack → BuyerApiStack → BuyerLambdaStack`), so
deploy hits `CREATE_FAILED elasticloadbalancing:DescribeTargetGroups`
(explicit SCP deny). The Fargate path can **never** deploy in this
fellowship account, so the Lambda variant must stand alone:
dependency-free of both `SellerApiStack` **and** `BuyerApiStack`.
This appendix supersedes the §15 ownership contract only; every
§15 number (names, 660s, 14d, redrive 3, batch 1, window 0,
worker 600s/1024/reserved 10, 9-key env, routes) is unchanged
except as listed below. Human authorization discharged by the
fork-async-ownership coordinator relay (2026-12-14); merges route
to the MAIN coordinator only; **no deploy in this slice** (main
redeploys `BuyerLambdaStack` on top after merge; `SellerApiStack`
is `ROLLBACK_COMPLETE` auto-rolled — do not touch it).

| Item | Frozen value | Owner stack |
|---|---|---|
| Lambda-path queue | `buyer-chat-tasks.fifo` + `buyer-chat-tasks-dlq.fifo`; FIFO; visibility 660s; retention 14d; `ContentBasedDeduplication=false`; redrive `maxReceiveCount` 3 | `BuyerLambdaStack` |
| Fargate queue | `buyer-chat-tasks-fargate.fifo` + `buyer-chat-tasks-fargate-dlq.fifo`; same numbers; redrive 3 | `BuyerApiStack` |
| Env | `CHAT_TASK_QUEUE_URL` = the owning stack's own queue URL (API Lambda, worker Lambda, Fargate container; 9 keys each) | both |
| ESM | `EventSourceArn` = `BuyerLambdaStack`'s own queue (same-stack Ref, never an import) | `BuyerLambdaStack` |
| Props | required `chatTaskQueue` prop **removed** from `BuyerLambdaStackProps`; `main.ts` drops the one wiring line (flagged necessary consequence of the prop removal — the only out-of-listed-scope touch) | `BuyerLambdaStack` / `main.ts` |
| IAM | `KmsStack` buyer-payment role grants scoped to **both** queue ARNs exactly (literal `buyer-chat-tasks.fifo` + literal `buyer-chat-tasks-fargate.fifo`), same exact 6-action set (`SendMessage` + consume 5), no wildcards, no DLQ ARNs | `KmsStack` |
| Exports | `BuyerApiStack` exports nothing the Lambda path consumes; no cross-stack ref from `BuyerLambdaStack` to `BuyerApiStack`/`SellerApiStack` anywhere (env, ESM, grants) | `BuyerLambdaStack` |

Sidereal notes the coder must honor:

- **No CDK cycle.** Grants on the shared `KmsStack` role must stay
  literal-ARN (pseudo-parameter `formatArn`), never the queue
  token — a token grant from `BuyerLambdaStack`/`BuyerApiStack`
  into `KmsStack` for a queue owned by the granting stack would
  cycle through the key/role dependency. The `KmsStack`-owned
  grants use the same literal pattern on its own stack.
- **Co-pin requirement.** Queue-name literals exist in (at least)
  four places post-fix: `buyer-lambda.ts`, `buyer-api.ts`,
  `kms.ts`, and the jest suites. Each stack file single-sources
  its own name as a module constant; `kms.ts` carries both
  literals (its grants cover both queues — see the 3rd point
  below). The jest suites pin the exact literals, so a rename in
  any one place fails a template assertion somewhere. A
  duplicated literal that can drift silently is a cleaner bounce.
- The bye `chatTaskQueue` prop also removes the standalone
  throwaway-queue-Stack test scaffolding in
  `lambda-stacks.test.ts` (the queue now exists inside
  `BuyerLambdaStack` itself) and the `chatTaskQueue` construction
  byte in `cognito-invites.test.ts` (mechanical drop; that suite's
  assertions are untouched).

Jest acceptance (coder scope, extends §15):

- `BuyerLambdaStack` template asserts **zero dependency** on
  `SellerApiStack`/`BuyerApiStack`: scan the whole synthesized
  template JSON for `Fn::ImportValue` referencing either stack
  (assert absent) — this is the dependency assertion the live
  failure demands; plus positive pins: own queue + DLQ present
  with §15 attrs, ESM `EventSourceArn` refs the own queue logical
  id, `CHAT_TASK_QUEUE_URL` refs the own queue (Ref/GetAtt, not
  an import), routes ×2 present.
- `BuyerApiStack` template asserts its queue names are the
  distinct `-fargate` literals (count 2 queues, names pinned) so
  both stacks coexist in one account without collision.
- Default synth (`LAMBDA_HOSTING` unset) still yields 7 templates
  valid; gated synth (`LAMBDA_HOSTING=1`) includes both queue
  pairs correctly. Default-synth byte-identical claim for
  `KmsStack` softens to: KMS template gains the two literal SQS
  statements in both modes (grants are unconditional in
  `KmsStack` — the Fargate path needs its grant even when the
  Lambda stacks are absent, and a role grant on a not-yet-created
  queue ARN string is harmless). The coder updates any
  byte-identical wording the evidence falsifies and pins the
  new shape instead of deleting the claim silently.
- Shared-role SQS assertion updated: both ARNs present exactly,
  action set still exactly the 6, no `sqs:*`, no `*` resources,
  no DLQ ARNs.

Rollback / risks (one line each): queue move is additive —
rollback restores §15 wiring without touching sync paths;
`BuyerApiStack` queue rename means a redeploy of that stack
replaces its queue (Fargate path never deployed here — accepted,
recorded); default synth gains the KMS SQS statements (§ above).

Scope (hard): `infra/src/stacks/{buyer-lambda,buyer-api,kms}.ts`,
`infra/test/**`, this §17 append, plus the single `main.ts`
wiring-line drop flagged above. **Nothing under `apps/**`.**
Gates: `npm test --prefix infra` green +
`./scripts/gates/check.sh` exit 0 (hygiene; TS is outside the
Python mutation/complexity scope). QA required with synth
dependency evidence; no deploy, no merge.

```
goal: S2 queue-move fix freeze (Plan 63 §17) — BuyerLambdaStack owns its queue; Fargate queue renamed distinct; KMS dual-ARN grants
acceptance: this §17 + §15 numbers unchanged (ADR 0005 item 3 — human authorization via coordinator relay 2026-12-14; no .feature touched)
diff: freeze slice = docs/plans/63-async-chat-turns.md §17 append only; coder diff bounded to infra/src/stacks/{buyer-lambda,buyer-api,kms}.ts, infra/src/main.ts (one wiring line), infra/test/** 
gates: coder gates = npm test --prefix infra green + ./scripts/gates/check.sh exit 0; synth dependency assertion (zero Fn::ImportValue to SellerApiStack/BuyerApiStack in BuyerLambdaStack template)
loops: 0
pending: coordinator code gate → S2 coder → cleaner → architect → hardender → qa → PR to MAIN coordinator (no deploy, no merge)
risks: BuyerApiStack queue rename replaces its queue on redeploy (Fargate never deployed here) · KmsStack gains unconditional SQS statements in default synth (§ above) · literal co-pin across 4 places must not drift
```

## 18. S3 outcome (worker handler + claim-once execution, gauntlet complete)

> Executed 2026-12-14 on branch `slice/async-s3-worker` under the
> coordinator relay (async ownership forked; merges route to the MAIN
> coordinator only — this slice never self-merges, never deploys).
> Sequence: coder (TDD; loop-back 1 step-cap, loop-back 1 test-gate
> env-leak) → cleaner (CRAP extraction) → architect → hardender
> (mutation loop 1; coder retired 6 equivalents by construction) →
> QA. Downstream roles received diff + raw gate output only. Human
> gate (Plan 67 §12 CONFIRMED) already in force: A backbone + A2
> in-program (WS emitter is S5b — this slice emits NO WS frames),
> claim-once, FIFO, worker 600s/visibility 660s/in-worker deadline
> 240s (Q6), failed TRACE rows (Q7), additive sync untouched.

**Delivered (§6.3 worker protocol):** new
`apps/buyer-api/src/buyer_api/worker.py` — `handler(event, context)`
SQS batch contract (records processed in order; malformed/missing
ack-dropped, never raises for task-level faults): pre-read →
`TaskStore.claim(task_id, now)` exact Plan 68 §4.4 conditionals
(`already_running`/`terminal`/`missing` → ack, NO execution;
`stale_running` → reap: release standing reservations via
`ledger.settle(task_id, tid, False, True)` per §6.3, partial spend
surfaced, failed TRACE, `fail` with the stale `started_at` token) →
TASK snapshot **only** (`settings_snapshot` +
`invocation_state` + trio `agent_state` + `session_version` anchor;
worker has no settings-store dependency by construction, and never
re-sets the cap S1 set at enqueue) → session restore via S0a
`SessionStore` (missing/foreign → execution-failed; anchor mismatch
→ execute from TASK snapshot but discard write-back) → run reuses
`StrandsTurnRunner` with `PaidTools` bound to the EXISTING `task_id`
(reserve/settle against that task's ledger; production
`tools_factory` mirrors `infra/runtime/buyer-api/app.py`) → shared
S1 `_finalize_turn` (release unsettled → TRACE, swallow posture) →
`TaskStore.complete(token=started_at, outcome verbatim incl.
`status` for S1 poll fidelity)` / `fail(token, blocked)`; wrong-token
completions discard safely (result `discarded`, session untouched).
In-worker deadline 240s (Q6): checked around the blocking agent run
(`==240` completes, `>240` fails `blocked:"deadline"` + failed
TRACE + released reservations + session untouched) — documented
honestly in the module docstring: `StrandsTurnRunner.run` is one
blocking call with no mid-tool interrupt seam today, so the guard
is a run-boundary check; a mid-tool hang is bounded externally by
worker 600s / visibility 660s / stale-reap 720s. Runner exception
and claim faults fail the task the same way (`execution_failed`,
failed TRACE per Q7/Plan 59 seams, settled spend surfaced, standing
reservations released, no secret text in results/logs). Session
write-back after a successful conditional complete: wholesale trio +
user/assistant history appends (`task_id`/`commits`/`blocked`,
Plan 69 §D-C shape), CAS `save` with reload-retry-once on
`SessionVersionConflict`, discard-with-generic-log otherwise (TASK
outcome is already truth). Claim-once is THE paid-idempotency
control (double delivery executes zero additional paid calls —
counting-fake pin) on top of S1 per-`(task,tool_use)` ledger keys.

**Reservation enumeration (recorded seam):** the `Ledger` protocol
exposes no enumeration, so reap/release reads standing reservation
ids read-only via existing seams in order (`reservation_ids` →
`_reservations` → `_get_item` → structural `_table`) and mutates
only through public `settle`. Architect judged this acceptable
non-blocking debt for S3 (protocol addition is a foundation-package
decision; follow-up recorded); silent-empty fallback pinned by tests.

**Stub narrowing + Dockerfile decision (§15 follow-ups (b)/(c)):**
`infra/runtime/buyer-worker/app.py` now swallows ONLY
`ImportError` (`ModuleNotFoundError` subclass incl.) with
`exc.name == "buyer_api.worker"` → structured `not_implemented`;
every transitive import failure RAISES (visible Lambda error →
SQS retry/DLQ, never silent ack-delete). Handler-absent edge pinned
knowingly (present worker module without `handler` surfaces with
that same name and is swallowed as `not_implemented`; shipped module
defines `handler`). Lazy import kept (no top-level `buyer_api`);
secrets-loader ordering owned by `buyer_api.worker`'s default
builder (seller-address loader runs BEFORE lazy signer-chain
imports — required because `signer.py` reads env at import; the
package `__init__` eager hooks/tools exports moved to the existing
PEP 562 lazy pattern for the same reason, public surface preserved).
**Dockerfile unchanged (zero diff, sha256-verified by QA):** S2's
COPY closure already copies the whole `buyer_api` package
(`worker.py` included automatically) with the same pip pins
(boto3/strands/httpx/x402/fastapi/mangum) — no new dependency.

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test (2887 passed, 20 skipped) / PASS lint / PASS complexity
(0 at/over CRAP 10; cleaner extracted handle_record 10.0 → 5) /
PASS deps (4/4) / PASS duplication (0.74% < 0.8) / PASS mutation
(survived=0 unchecked=0; 6141 killed, 2 pre-existing timeouts in
signer/stores outside gate counting)`. Frozen suite (QA, public
interfaces): 80 passed, 20 skipped, 0 failed — `features/**`
zero-delta confirmed; ACC-091…096 PROPOSED only, NOT written.
Mutation path: 293 survived + 19 unchecked →
hardender root-mirror pins → 6 equivalent → coder retired by
construction → re-run PASS. Architect PASS (non-blocking notes:
reservation-enumeration private seams, loader/tools-factory pinned
duplication vs buyer-api runtime app.py, stale "stub" comment in
Dockerfile header, handler-absent predicate edge — all recorded
above). QA verdict: **PASS**, 0 bounce to coder; black-box probes
(claim-once double delivery, stale 719/720, deadline 240/241,
settle-then-crash, wrong-token discard, sync 401/200) all green.

**Loops:** coder-cap 1; test-gate env-leak 1 (worker loader test
mutated real `os.environ`, poisoning seller hardening — fixed
test-side with save/restore); cleaner-cap 1 (CRAP extraction landed,
principal-verified by gate re-runs); architect-cap 1 (report
complete); mutation 1 (hardender internal loops + coder
equivalent-retirement + hardender re-run). No cause hit the 2-loop
escalation cap. A coordinator PAUSE (power loss) halted the slice
after the coder stages; worktree verified byte-identical on resume
before cleaner proceeded.

```
goal: Plan 63 S3 — buyer_api.worker.handler claim-once execution (600/660/240 pins, failed TRACE, snapshot-only TurnRequest, _finalize_turn shared, wrong-token discard) + buyer-worker stub catch narrowing; sync untouched, no WS frames
acceptance: Plan 63 §6.3/§7 S3 row verified (claim-once double-delivery zero extra paid calls, stale reap boundary 719/720, deadline 240/241, wrong-token discarded, session CAS write-back + anchor discard); frozen ACC-001…086 zero-delta (features untouched, QA 80/20); ACC-091…096 PROPOSED only — NOT written, binding status pending human freeze (Plan 63 §11)
diff: apps/buyer-api (new worker.py; __init__.py lazy hooks/tools exports; test_worker.py), infra/runtime/buyer-worker/app.py (Dockerfile zero-diff), tests/test_buyer_worker_hardening.py mirror, this plan outcome — PR on slice/async-s3-worker, no merge, no deploy
gates: check.sh PASS test (2887/20)/lint/complexity/deps/duplication (0.74%)/mutation (survived=0 unchecked=0), exit 0; features 80 passed/20 skipped/0 failed (QA)
loops: coder-cap 1, test-gate 1, cleaner-cap 1, architect-cap 1, mutation 1; QA bounce 0
pending: human freeze ACC-091…096 (external) → MAIN-coordinator merge gate → main deploys BuyerLambda+worker (SSO currently expired; deploy is main's step, never this slice's); S4 frontend polling + S5b WS emitter remain separate slices; fake-seam Dynamo parity only — post-deploy live smoke (one real multi-tool turn) is human-authorized, never a gate
risks: deadline enforced at run boundary only (mid-tool hang bounded by 600/660/720 externals, honestly documented) · reservation enumeration relies on existing ledger seams (silent-empty fallback for a future ledger shape exposing none) · loader/tools-factory duplication vs buyer-api runtime app.py can drift (both pinned by tests) · duplication margin 0.74% vs 0.8 ceiling — watch next slices
```

## 19. Live-probe loop-back: Dynamo reserved-word alias fix (gauntlet complete)

> Executed 2026-12-14 on branch `slice/dynamo-reserved-alias` under
> the coordinator relay (loop-back from the S3 live probe; merges route
> to the MAIN coordinator only — this slice never self-merges, never
> deploys). Sequence: coder (TDD; loop-back 2 step-cap, principal
> closed verification-only remainder by gate invocation) → cleaner
> (ruff fixes; docstring loop 1) → architect (PASS, principal closed
> 4 verification items) → hardender (mutation PASS, all manual
> mutants killed) → QA (PASS, loop-back 1 qa-cap). Downstream roles
> received diff + raw gate output only.

**Live failure (main coordinator deploy probe 2026-12-13, real
DynamoDB):** `POST /chat/tasks` → 202, worker invoked, logs
`chat task claim failed` + `chat task failure write failed`, queue
drained (ack-drop), task stuck `queued`. Root cause:
`ValidationException: Attribute name is a reserved keyword; reserved
keyword: status` — `DynamoTaskStore` used bare `status` in
Update/Condition expressions at claim/complete/fail. The fake-table
seams in gates cannot validate reserved words, so every gate was
green while live DynamoDB rejected every transition; the worker's
claim-exception path then tried to `fail()` the task with the same
broken expression, swallowed that failure, and ack-dropped the
message — permanent queued limbo. The stuck probe task
(`3b461e2c-…`) stays `queued` harmless; no data fix in scope.

**Delivered:**
- `tasks.py`: `#status` alias + `ExpressionAttributeNames={"#status":
  "status"}` at every status-bearing site — claim (`SET #status =
  :running…`, `#status = :queued`), complete (`SET #status =
  :completed…`, `#status = :running AND started_at = :exp`), fail
  (both condition branches + `SET #status = :failed…`, one names
  dict on the shared update call).
- `worker.py`: claim() exceptions (non-conditional `ClientError`
  e.g. `ValidationException`, contention `RuntimeError`, schema
  errors) now log the generic `chat task claim failed` line and
  **bare-raise** — Lambda fails, SQS redelivers, DLQ after
  `maxReceiveCount` 3 (S2 §15) — instead of fail-ack-drop into
  limbo. `_fail_after_claim_error` removed. Conditional claim
  *return* outcomes (`already_running`/`terminal`/`missing` ack
  no-execution; `stale_running` reaps) unchanged. Pre-read `get()`
  fault handling unchanged (out of scope, recorded). Known
  tradeoff, accepted per frozen brief: a poison-schema task DLQs
  instead of writing a `failed` outcome.
- Regression pins (apps suites + root mirrors, mutmut-collected):
  recorded-call assertions on every claim/complete/fail-queued/
  fail-running update (`#status` in Update **and** Condition,
  names equality, bare-status regex absent, no `SET status`);
  worker raise contract pinned in both suites (propagates, generic
  log only, runner 0, `fail` never called, task unchanged) beside
  the unchanged ack pins for `already_running`/`terminal`.
- New repo-scope guard `tests/test_dynamo_reserved_words_hardening.py`:
  AST string-level scan of shipped sources (`apps/buyer-api/src`,
  `apps/seller-api/src`, `packages/shared-python/src`) asserting no
  bare whole-token reserved-word attribute in Dynamo expressions,
  with non-vacuity assertions. Honest limitation in its docstring:
  the fake table cannot validate reserved words; live DynamoDB
  remains the final proof (main coordinator re-probe post-deploy).

**Reserved-word audit (QA-confirmed row by row; official AWS list
fetched 2026-12-14):**

| Site | Verdict |
|---|---|
| `tasks.py` create `attribute_not_exists(pk/sk)` | clean (`pk`/`sk` not reserved) |
| `tasks.py` claim/complete/fail | **was the bug** — fixed with `#status` alias |
| `stores.py` session create `attribute_not_exists(pk)`; save `SET agent_state/history/version/updated_at`, condition `version = :oldv` | clean — `VERSION` is **not** in the official AWS reserved-word list (V-words run `VACUUM…VOID`) |
| `traces.py` / settings store / session `get_item`/`put_item`/`scan` | no expressions |
| `worker.py` `get_item` only | no expressions |
| `shared_python/dynamo_ledger.py` `cap_usdc/spent_usdc/reserved_usdc/reservations/remaining_usdc` + `#tid` alias | clean (compound tokens are not whole-token reserved words) |
| `seller_api/main.py` `get_item` (Key only) / `scan` (`ConsistentRead`, `ExclusiveStartKey`) | no expressions; `item["name"]` is a dict access, not an expression |

Seller/shared code untouched (audit found no same bug there).

**Gates (principal re-run, `scripts/gates/check.sh`, exit 0):**
`PASS test (2897 passed, 20 skipped) / PASS lint / PASS complexity
(0 at/over CRAP 10) / PASS deps (4/4) / PASS duplication (0.73% <
0.8) / PASS mutation (survived=0 unchecked=0; 6118 killed of 6121,
3 pre-existing timeouts in untouched signer/stores/traces)`. Frozen
suite (QA, public interfaces): 80 passed, 20 skipped, 0 failed —
`features/**` zero-delta; ACC-091…096 PROPOSED only, NOT written.
Hardender manual mutants all killed: alias-removal at
claim/complete/fail (update + condition, 7 sites), names-removal
×3, worker raise→return-`failed`, log garble/removal,
condition-value swap. QA black-box probes: recorded expressions
verbatim `#status` at all 4 sites with names
`{'#status': 'status'}` and no bare `status`; claim-raise →
`RuntimeError` propagates, runner 0, `fail` never called, secret
absent from logs; `already_running`/`terminal` → ack, runner 0.
Architect PASS (no new imports, deps 4/4 KEPT; sole code note was
the stale `handle()` docstring, fixed by cleaner loop 1).

**Loops:** coder-cap 2 (step-cap cause at cap; remainder was
verification-only, closed by principal gate invocation + guard
mutant/revert self-check: bare-`SET status` → guard 2 failed,
revert → 2 passed); cleaner docstring 1; qa-cap 1. No cause
escalated; QA bounce 0.

```
goal: Plan 63 §18 live-probe loop-back — Dynamo #status alias at DynamoTaskStore claim/complete/fail + worker claim-exception raise-to-SQS + recorded-expression pins + repo-scope reserved-word guard; seller/shared audited untouched
acceptance: live ValidationException root cause fixed at all status sites; claim faults redeliver/DLQ instead of ack-drop limbo; conditional ack paths unchanged; frozen ACC-001…086 zero-delta (features untouched, QA 80/20); ACC-091…096 PROPOSED only — NOT written
diff: apps/buyer-api (tasks.py, worker.py, test_task_store.py, test_worker.py), tests/ mirrors (test_task_store_hardening, test_buyer_worker_hardening, new test_dynamo_reserved_words_hardening), this §19 — branch slice/dynamo-reserved-alias, NO commit/push/PR by this slice (gauntlet_main must not commit/push; MAIN coordinator owns commit/PR/merge), NO deploy
gates: check.sh PASS test (2897 passed, 20 skipped)/lint/complexity/deps (4/4)/duplication (0.73%)/mutation (survived=0 unchecked=0; 6118 killed, 3 pre-existing timeouts), exit 0; features 80 passed/20 skipped/0 failed (QA)
loops: coder-cap 2 (closed by principal verification), cleaner docstring 1, architect 0 (PASS; principal closed VERSION/handler/partial-batch/seller-scan items), mutation 0 (no survivors in touched lines), qa-cap 1; QA bounce 0
pending: MAIN coordinator commit/push/PR + merge gate → main redeploys BuyerLambdaStack(+worker) and re-probes a FRESH task live (one real multi-tool turn: queued→running→completed via poll) — live DynamoDB is the final reserved-word proof; stuck probe task 3b461e2c-… stays queued (no data fix, harmless); human freeze ACC-091…096 (external)
risks: guard is string-level only (dynamically built expressions in unscanned roots would evade it; current code style is constant expressions) · poison-schema claim faults DLQ without a failed-task outcome (accepted brief tradeoff; generic log only) · pre-read get() faults still ack task_unavailable (unchanged, out of scope) · docs/plans/68 historical table still shows bare status expressions (doc debt, outside slice scope)
```

## 20. S4 freeze (frontend polling, apps/web only — poll-only, no WS)

> Frozen 2026-12-14 on branch `slice/async-s4-polling` under the
> coordinator relay (merges route to the MAIN coordinator only — this
> slice never self-merges, never deploys). Sequence: specifier freeze
> (this §20) → coder → cleaner → architect → hardender → QA.
> Downstream roles receive diff + raw gate output only (author ≠
> reviewer, ADR 0005). Human gate already discharged: Plan 67 §12
> CONFIRMED (Q2 additive phase-1 retained, Q8 reload-abandon v1, Q12
> pointer+poll — S4 is poll-only, NO WS code, S5c later). This
> appendix freezes S4 normatively (§6.2/§6.7/§7-S4-row + pins below);
> it implements nothing and edits no `features/**`. ACC-091…096 stay
> PROPOSED, binding pending human freeze (coordinator marshals);
> frozen ACC-001…086 zero-delta.

**Verified implemented contract (S1, `main.py` `_poll_body` :398-422,
create :795-859 — trust these anchors):**

- `POST /chat/tasks` → 202 `{task_id, session_id, status:"queued"}`
  exactly. Enqueue/`set_cap` failure → TASK `failed` spend 0 +
  generic 500 (NO `task_id` in body, NO 501 anywhere in the contract).
- `GET /chat/tasks/{id}`: 401 unauthenticated; unknown OR foreign →
  identical generic 404; store fault → generic 500.
- Non-terminal (`queued`/`running`): `{task_id, session_id,
  task_status}` ONLY (no outcome leak).
- Completed: sync `_chat_response` body verbatim `{task_id,
  session_id, status:<outcome status
  completed|clarification|cancelled, fallback "completed">,
  outcome:{text,clarification,commits,blocked}}` +
  `task_status:"completed"`.
- Failed: `{task_id, session_id, status:"failed",
  task_status:"failed", outcome:{text,clarification,commits,blocked},
  spend_total_usdc}`.
- Discriminator is `task_status`, never `status` (vocabulary collision
  §6.2 shape note).

**Frozen pins (normative for the S4 coder):**

1. **Default path = async-only.** Composer send → `POST /chat/tasks`.
   NO automatic sync fallback: §6.7 describes async as the path with
   no fallback branch; §6.5 rollback is an ops config/flag act, not
   per-request fallback; the implemented contract has no 501 and
   `enqueue_failed` is not client-visible (generic 500, no `task_id`),
   so a fallback trigger cannot be detected honestly.
   `sendChatMessage` stays exported from `apiClient` as the documented
   rollback seam; App stops calling it.
2. **`apiClient` additions** (reuse `requestJson`/`ApiError`; 404
   already in the status union): `createChatTask(token, ChatRequest)`
   → `POST /chat/tasks` → `ChatTaskCreated {task_id, session_id,
   status:"queued"}`; `getChatTask(token, taskId)` → `GET
   /chat/tasks/{encodeURIComponent(taskId)}`. Type the poll body so
   completed carries `ChatResponse` fields + `task_status:"completed"`,
   failed carries `status`/`task_status` `"failed"` + `outcome` +
   `spend_total_usdc`, non-terminal carries `task_status` only
   (discriminated union or optional-fields interface — coder's choice,
   behavior pinned by tests).
3. **Poll schedule (frozen):** `setTimeout` chain, next delay starts
   only after the previous poll settles (no overlap). Delays: 1000ms,
   2000ms, then 5000ms capped. Max elapsed 600000ms from successful
   202 (aligned worker 600s timeout): if a poll settles non-terminal
   at/after cap, stop and fail the turn with the CAP copy (pin 5);
   a terminal result arriving at/after cap still wins.
4. **Token:** `resolveToken()` before create and before EVERY poll GET
   (existing App resolver; Amplify refresh when configured, held/dev
   token fallback).
5. **Turn lifecycle** (`LocalTurn` gains optional `taskId`, `sessionId`,
   `failureMessage`):
   - Send appends the pending turn immediately (`response:null`,
     `failed:false`, `createdAt`) — or, for retry of an existing turn,
     resets that turn to pending (`response:null`, `failed:false`,
     `failureMessage` cleared). Thinking bubble persists via existing
     `sending` state. Single-flight guards unchanged (new-message /
     retry during poll are already no-ops: composer disabled +
     `sending` guard — recorded as the “cancel on new message” pin).
   - POST 202: `conversation.sessionId ← body.session_id` (“open”,
     first-turn label truncation as today); `turn.taskId ←
     body.task_id`.
   - POST `ApiError`: EXACTLY today's catch semantics applied to the
     pending turn (no double-append): 403/404 → `sessionId` null +
     conversation closed; failed flag = (`status` 500 || 0); 401 →
     `handleSessionExpired`; else `setError(toUiError(...))`.
   - Poll completed: `turn.response ← {task_id, session_id, status,
     outcome}` from body (`status` kept when
     completed|clarification|cancelled else `"completed"` fallback),
     `failed:false`; existing `TurnOutcomeView` renders verbatim
     (commits chips/blocked/clarification/cancelled unchanged).
   - Poll failed (`task_status` `"failed"`): `turn.failed=true`,
     `response` stays null, `failureMessage = "Algo deu errado ao
     concluir sua mensagem. Tente novamente."` Error bubble, retry
     offered. Outcome subdict NOT rendered.
   - Poll 404 `ApiError`: terminal — `turn.failed=true`,
     `failureMessage = "Não foi possível encontrar sua mensagem.
     Tente novamente."` No banner, no conversation close (task
     vanished; should not happen for owner).
   - Poll 401 `ApiError`: stop loop, `handleSessionExpired()`
     (existing flow), turn left pending (`failed:false`). DEVIATION
     recorded: §6.7 sketch's resume-after-re-login is NOT implemented
     — shipped Plan 69 `applySignedInToken` resets the slate on
     sign-in (account-switch safety); re-login hydrates fresh,
     in-flight display abandoned, server task still completes/traces.
   - Poll transient `ApiError(0)` network and `ApiError(500)` store
     fault: NOT turn failure — keep polling on next backoff tick
     (§6.7) until terminal or cap.
   - Poll any other `ApiError` (403/422): terminal failed bubble with
     the default existing copy (`failureMessage` absent; pin 5 last
     bullet governs rendering).
   - Cap exceeded: `turn.failed=true`, `failureMessage = "Sua
     mensagem ainda está sendo processada. Se ela não aparecer, tente
     novamente."`
   - Error bubble copy precedence: `turn.failureMessage ??` existing
     `"Não foi possível enviar sua mensagem. Tente novamente."`
     (existing `ChatPanel` pin preserved when `failureMessage` absent).
6. **Cancellation:** one timeout handle + cancelled flag checked after
   every `await`; cancel on terminal outcomes, 401-stop, cap, and App
   unmount (`useEffect` cleanup). No leaked intervals/timers
   (`setTimeout` chain only).
7. **Reload (Q8 v1):** memory-only — persist nothing (no
   `localStorage`/`sessionStorage`); pending ids vanish on reload,
   server task completes and traces; existing conversation-note copy
   unchanged and truthful.
8. **Retry on terminal-failed** = existing `onRetry` turn semantics →
   `performTurn` → NEW `POST /chat/tasks` (new `task_id`, new possible
   payments; NEVER reuse the old `taskId` for polling; copy never
   promises “resume”).
9. **Byte-preserved surfaces:** settings load-on-login, invites, auth
   flows, session restore/hydrate — no behavior change (settings-load
   slice merged; `App.test` pins must stay green). NO WS code. NO
   markdown-renderer changes.
10. **Tests required** (vitest, fake timers driving the REAL production
    poll path — extraction of a small poll helper is coder's choice,
    test-only reimplementation is not): queued→running→completed
    renders outcome (incl. commits chip); failed renders error bubble
    with FAILED copy; poll 401 → session-expired sign-in; poll 404 →
    not-found bubble; unmount stops polling (no further GET after
    unmount + timer advance); backoff delays 1s→2s→5s-capped asserted
    via fake timers; transient poll network error does not fail turn;
    blank message makes no call; retry issues a NEW POST (no task-id
    reuse); `apiClient` create/poll URL/method/bearer/encoding + 401/404
    `ApiError` mapping. Existing suites green; pins updated ONLY where
    send-path intentionally changed, each justified in the coder
    handoff. Gates: vitest + typecheck 0 + build green + bundle secret
    grep NONE.
11. **Acceptance binding:** Plan 63 §6.2/§6.7/§7-S4-row + this §20;
    frozen ACC-001…086 zero-delta (`features` untouched); ACC-091…096
    remain PROPOSED pending human freeze (coordinator marshals).
12. **Scope:** `apps/web/**` implementation + this §20 append only. NOT
    backend/infra/features. No commit/push/deploy/PR by this slice.

```
goal: Plan 63 S4 — frontend polling (apps/web only, poll-only, no WS): async-only send via POST /chat/tasks + setTimeout poll of GET /chat/tasks/{id} to terminal/cap
acceptance: Plan 63 §6.2/§6.7/§7-S4-row + this §20 frozen pins (ADR 0005 item 3 — coder codes against this freeze; human gate discharged Plan 67 §12); frozen ACC-001…086 zero-delta (features untouched); ACC-091…096 PROPOSED only — NOT written, binding pending human freeze (coordinator marshals)
diff: specifier slice = docs/plans/63-async-chat-turns.md §20 append only (no code, no features/**); coder diff bounded to apps/web/** only — no backend/infra/features, no WS code, no markdown-renderer changes
gates: pending coder — vitest + typecheck 0 + build green + bundle secret grep NONE (no code yet; specifier slice gates N/A, docs-only append)
loops: 0
pending: coordinator code gate → S4 coder → cleaner → architect → hardender → QA; human freeze ACC-091…096 external (coordinator marshals); S5c WS later, not S4
risks: poll 401 abandons in-flight display on re-login (Plan 69 slate-reset deviation; server task still completes/traces) · reload abandons pending ids (Q8 v1 memory-only) · no sync-fallback trigger exists in contract (no 501; enqueue_failed not client-visible) — async-only is honest by construction
```

## 21. S4 outcome (frontend polling, gauntlet complete)

> Executed 2026-12-14 on branch `slice/async-s4-polling` under the
> coordinator relay (merges route to the MAIN coordinator only — this
> slice never self-merges, never deploys, and per §19 precedent makes
> no commit/push/PR). Sequence: specifier §20 freeze → coder (TDD;
> loop-back 1 step-cap, resumed) → cleaner (loop-back 1 step-cap;
> loop-back 1 duplication-gate) → architect-light → hardender (QA
> bounce loop 1, test-only pins) → QA (cap-resume 1) PASS → principal
> final-tree evidence. Downstream roles received diff + raw gate
> output + frozen ids only. Human gate Plan 67 §12 CONFIRMED in
> force (Q2 additive phase-1 retained, Q8 reload-abandon v1, Q12
> pointer+poll — S4 is poll-only, NO WS code, S5c later).

**Delivered (§20 pins 1–9):** `apiClient.createChatTask` (POST
`/chat/tasks` → 202 `{task_id, session_id, status:"queued"}`) +
`getChatTask` (GET `/chat/tasks/{encodeURIComponent(id)}`, bearer);
poll body typed as a `task_status`-discriminated union (`queued`/
`running` ids-only; `completed` = sync `ChatResponse` fields +
`task_status:"completed"`; `failed` = `status:"failed"` + outcome +
`spend_total_usdc`); `sendChatMessage` retained exported uncalled
(§20 pin 1 rollback seam). New `lib/chatPolling.ts` production
helper: `setTimeout` chain (next delay after settle, no overlap),
delays 1000→2000→5000ms capped, `resolveToken` before every GET,
600000ms elapsed cap (terminal at/after cap wins), classification
completed/failed/401-expired/404-not-found/0+500-transient-continue/
other-terminal, cancel flag checked after every `await` +
`clearTimeout`. `App.performTurn`: pending turn appended (or reset
on retry) immediately with thinking bubble held by `sending`;
202 stores `sessionId`/`taskId`; POST `ApiError` keeps today's exact
catch semantics on the pending turn; poll completed fills
`turn.response` (status picked when
completed|clarification|cancelled else `"completed"`, rendered
verbatim by untouched `TurnOutcomeView` incl. commits
chips/blocked/clarification/cancelled); poll failed/404/capped set
`failed=true` with the three frozen pt-BR copies (404: no banner,
no close); poll 401 stops + `handleSessionExpired` (turn pending;
§20 resume deviation — re-login slate-reset per Plan 69); unmount
cancels via effect cleanup; fresh-token ref prevents stale-token
polls. `ChatPanel.LocalTurn` gains optional
`taskId`/`sessionId`/`failureMessage` (copy precedence
`failureMessage ??` existing default). Settings load-on-login,
invites, auth, session restore byte-preserved; nothing persisted
(Q8 memory-only); retry = NEW POST (new task_id, never re-poll).

**Cleaner:** single runtime home for `TURN_STATUSES` in `types.ts`
(local duplicates in `ChatPanel.tsx`/`chatPolling.ts` deleted);
duplication loop-back extracted `backgroundError` (App.tsx
epoch/401 catch preamble clone) + hoisted one `captureFetch` in
`apiClient.test.ts` — assertions byte-unchanged. Deferred
(non-gated): `patchTurn` turn-map dedup, session-expired copy const,
transient-branch merge.

**Gates (evidence on final tree):** web vitest **19 files / 182
tests passed** (174 coder + 8 hardender pins: exact 599999/600000ms
cap boundary both sides, status-pick clarification/cancelled/unknown
helper+UI, capped-copy UI, POST-401→sign-in, poll-404 negatives) /
typecheck exit 0 / build exit 0 (pre-existing >500kB chunk warning
only) / bundle secret grep NONE (real `dist/` re-grepped
principally) / WebSocket + storage greps NONE. Aggregate
`./scripts/gates/check.sh` on the python-identical tree (S4 touches
zero Python): PASS test (2897 passed, 20 skipped) / PASS lint /
PASS complexity (0 at/over CRAP 10) / PASS deps (4/4) / PASS
mutation (survived=0 unchecked=0; 6117 killed, 4 timeouts) — summary
verbatim `FAIL duplication (exit 1)` at 0.82% PRE-cleaner-fix,
loop-back re-run then PASS, and final-tree
`duplication.sh` re-run **PASS 0.76%** (220 dup lines / 28894).
Anomaly recorded: the aggregate script echoed exit 0 despite the
FAIL summary line — per-gate summary treated as truth, script
propagation out of slice scope (coordinator awareness). Frozen
suite (QA run): 80 passed, 20 skipped, 0 failed — `features/**`
zero-delta confirmed. Architect-light PASS 7/7 (acyclic,
`types.ts` leaf, manifests unchanged). QA verdict: **PASS** after
hardender re-verification (pins a–e each PASS with file:line).

**Loops:** coder-cap 1; cleaner-cap 1; duplication-gate 1;
QA test-strength bounce 1 → hardender 1; qa-cap-resume 1. No cause
hit the 2-loop escalation cap.

```
goal: Plan 63 S4 — frontend polling (apps/web only, poll-only, no WS): async-only send POST /chat/tasks 202 + setTimeout poll GET /chat/tasks/{id} (1000→2000→5000 capped, 600000ms cap, token per poll) to terminal; sync /chat untouched server-side, sendChatMessage kept as uncalled rollback seam
acceptance: Plan 63 §6.2/§6.7/§7-S4-row + §20 pins 1-12 verified (coder+hardender tests, QA PASS); frozen ACC-001…086 zero-delta (features untouched, QA 80 passed/20 skipped); ACC-091…096 PROPOSED only — NOT written, binding pending human freeze (coordinator marshals)
diff: apps/web (App.tsx performTurn rewrite, apiClient.ts +2 fns, types.ts poll union + TURN_STATUSES, ChatPanel.tsx LocalTurn fields/copy precedence, new lib/chatPolling.ts) + web tests (App/apiClient/ChatPanel/chatPolling suites, 182 total), docs §20 freeze + this §21 — branch slice/async-s4-polling, NO commit/push/PR by this slice (MAIN coordinator owns; merges route to ses_d94ba993 only), NO deploy/publish
gates: vitest 19 files/182 tests PASS; typecheck 0; build 0; bundle secret grep NONE; check.sh summary PASS test/lint/complexity/deps/mutation (survived=0 unchecked=0) + duplication final-tree PASS 0.76% (loop-back fixed; aggregate pre-fix FAIL 0.82% superseded by isolated re-runs); features 80/20 (QA)
loops: coder-cap 1, cleaner-cap 1, duplication-gate 1 (0.82%→loop-back→0.76%), test-strength 1 (QA bounce→hardender pins a–e→QA PASS), qa-cap 1; no cause at escalation cap
pending: MAIN coordinator commit/push/PR + merge gate (merge-ready = shadcn P2 dispatch trigger per coordinator note) → main publishes web after merge (no deploy in slice); human freeze ACC-091…096 (external); S5c frontend WS client later (terminal outcome stays pointer+poll per Q12)
risks: check.sh echoed exit 0 despite duplication FAIL in summary (per-gate summary is truth; script propagation bug out of scope) · duplication margin thin 0.76% vs 0.8% (~10 lines — deferred dedups restore headroom if taken) · LocalTurn taskId/sessionId write-only but §20-mandated · poll-401/reload abandon in-flight display (server task completes/traces; Q8 v1) · first poll fires 1000ms after 202
```


## 22. Addendum — token-delta streaming is a separate backend decision (flagged, not implemented)

S5c (Plan 67 §17) deliberately does NOT implement token-delta
streaming. The WS frames already defined in Plan 67 §14.1 carry
tool-phase pt-BR copy only (`start`/`done`/`blocked` boundaries);
no frame type carries model text deltas, and the frontend renders
exactly that phase copy in the thinking bubble while poll remains
the only terminal-outcome truth (Q12). Token deltas would require a
new backend decision (worker `stream_async` → WS delta frames), with
three options sketched here for a future human gate: (i) the worker
forwards model text deltas as a new frame type over the existing
socket — cheapest transport, but it couples the worker loop to
streaming-callback plumbing, ordering/backpressure decisions, and
partial-text persistence/privacy choices (partial assistant text
would traverse the socket and possibly logs before any terminal
record exists); (ii) Lambda response-streaming direct-to-browser —
rejected in Plan 63 §4.2 / Plan 67 §4.3 for duration/auth reasons
(the async worker exists precisely because one Lambda cannot hold a
browser stream for a whole agentic turn, and the Cognito query-token
auth model is frozen for the WS API); (iii) keep poll + phase
progress (current) and revisit only on human UX evidence that
phase copy is insufficient. Disposition: flagged for a future human
gate; no slice is authorized by S5c, and no frontend change is
needed until a delta frame type is frozen server-side.
