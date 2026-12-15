# 67 — WebSocket streaming for buyer chat: research-only evaluation (issue #70 follow-up / Plan 63)

> **Status: RESEARCH-ONLY. No code, no AWS calls made by this slice
> (coordinator-probed facts are cited as such), no deploy. This
> document authorizes nothing by itself; Plan 63's human gate
> (Q1–Q8) still stands, amended by §7 below.**
> **Verdict (one line): the human's shape works only in amended
> form — keep the synchronous buyer→tools wait inside a decoupled
> worker (Plan 63 option A backbone), and use WebSocket purely as
> a worker→browser progress-push channel (new option A2) fed by
> worker-native tool-lifecycle hooks — not by model-emitted
> progress tool-calls, and never as a per-message execution
> transport, which re-imposes the same ~29s bound that broke.**
> Evidence base (accessed 2026-12-14): `AGENTS.md`, ADR 0005,
> `docs/plans/63-async-chat-turns.md` (options A–D, Q1–Q8),
> `docs/plans/52-lambda-hosting-variant.md` §13/§13.7 (30s hard-cap
> falsification), `docs/plans/61-haiku-toolcall-leak.md` (tool
> registration fix, `read=25s`, 24.7s cold seller invoke),
> `docs/plans/48-desafio1-stack-research.md` (Desafio-1 inventory),
> `apps/buyer-api/src/buyer_api/{main,turn_runner,hooks,agent,tools}.py`,
> `apps/web/src/{App.tsx,apiClient.ts,components/ChatPanel.tsx}`,
> `infra/src/stacks/buyer-lambda.ts`, Gabriel Missio starter
> (`gabrielmissio/aws-agentic-app-starter@main`, read via `gh api`),
> Desafio-1 (`luiztosk/scholarship-fde-agentic-payments-challenges`,
> branch `fellow/luiz-henrique-desafio-1` @ `28ff96e`, read via
> `gh api`), AWS docs/pricing pages and botocore service models
> (§10). Coordinator-verified account facts (2026-12-14, us-east-1):
> WebSocket API creation succeeds under the fellowship SCP (probe
> API created then deleted by the coordinator); SQS list-queues is
> allowed.
> Human proposal under evaluation (2026-12-13, verbatim intent):
> "use streaming (ws) for buyer -> frontend (chat messages), and
> for buyer->tools just wait for the response, then continue using
> the tools in thinking process. agent dont need to reveal thinking
> process to user to achieve this, we could just hide thinking and
> use a small tool call to inform the user of progress,
> periodically, to keep the stream open. would that work?"
> Provenance: `gauntlet_main`, research-only slice 2026-12-14,
> branch `docs/ws-streaming-research`. Authority: ADR 0005
> (pinned gates are the only truth; frozen human acceptance before
> coding; author ≠ reviewer).

**Goal of this research.** Decompose the proposal into its three
independent problems (§2), check the two named precedents (§3),
score four transport/execution shapes against the live failure
(§4), specify keepalive/connection mechanics (§5), price the SCP
posture (§6), and state what adoption would change in Plan 63
(§7–§8). The live failure being solved is Plan 52 §13's:
authenticated multi-tool chat (aggregator + 4× `shipping_quotes`)
exceeded the 29s Lambda / 30s HTTP-API window and the gateway
returned 503 while server work completed invisibly (Plan 63 §1).

## 1. Current sync shape (anchors re-checked 2026-12-14)

| Piece | State today | Anchor |
|---|---|---|
| `POST /chat` | Auth dep → session resolve → settings snapshot → mint `task_id` → `ledger.set_cap` → `turn_runner.run` (blocking, in-process) → trace → 200 `{task_id, session_id, status, outcome}`. One HTTP request spans the whole turn. | `main.py:445-502` |
| Runner | `StrandsTurnRunner.run`: `agent(message, invocation_state=...)` blocking call (`turn_runner.py:184`); returns final text only. Strands Python 1.69 (pinned venv, probed this session) also exposes `Agent.stream_async` (async iterator of lifecycle events) and `invoke_async` — both unwired today (grep: zero hits in `apps/**`). | `turn_runner.py:166-191`, `agent.py:79-120` |
| Hooks | `BudgetGuard` adapter already subscribes to `BeforeToolCallEvent`/`AfterToolCallEvent` (`hooks.py:135-164`) — the exact lifecycle surface a progress emitter needs. Pinned SDK event fields probed this session: `BeforeToolCallEvent{selected_tool, tool_use, invocation_state, cancel_tool}`, `AfterToolCallEvent{…, result, exception, duration}`; `BeforeModelCallEvent`/`AfterModelCallEvent` also exist. | `hooks.py:128-167` |
| Buyer→tools | Already synchronous in-process: `reserve → unsigned call → 402 parse → sign → signed retry → settle`, httpx `read=25s` per send (`paid.py`, budget comment Plan 61 §11). There is no network hop between browser and tools beyond the single `/chat` request. | Plan 61 §11; Plan 63 §2 |
| Frontend | `performTurn` awaits `sendChatMessage` (`apiClient.ts:122-131`); global `sending` boolean drives the thinking bubble and disables the composer (`App.tsx:258-341`, `ChatPanel.tsx:332-346`). No polling, no streaming parser (`AgentMarkdown.tsx` comment: "no streaming/polling endpoint is [available]"). Memory-only tokens/conversations; reload loses everything. | Plan 63 §2 |
| Infra | Buyer Lambda 29s, one shared `HttpLambdaIntegration` (payload 2.0, no timeout prop) behind HTTP API + JWT authorizer (`buyer-lambda.ts:87,136-142`). Plan 52 §13.7: HTTP-API integration timeout hard-caps at 30s service-side (CDK 29s); `TimeoutInMillis=120000` undeployable by any mechanism. | Plan 52 §13.7(a) |

## 2. Decomposition: three problems the proposal conflates

### 2.1 (a) Browser↔backend transport — WS push vs poll vs SSE

This leg is about *visibility speed*, not correctness. Today the
browser learns nothing until the single response arrives (or the
gateway kills it at ~30s). Three ways to learn progress:

- **Poll** (Plan 63 A): browser `GET /chat/tasks/{id}` every ~2s.
  Stateless, survives disconnect/reconnect trivially (task id in
  memory resumes polling, Plan 63 §6.7), detection latency ≤1
  interval. Cost: a handful of short GETs per turn.
- **Server push over WebSocket**: worker/backend sends frames on
  an already-open connection. Zero detection latency, progress
  text can be tool-specific. Cost: connection state must live
  somewhere (§5), auth moves to the handshake (browsers cannot set
  `Authorization` on a WS connect — token via query string, as in
  Desafio-1 §3, or a short-lived ticket).
- **SSE over HTTP** (Gabriel pattern, §3): one-way server→browser
  stream on a normal `fetch` POST with `Authorization` header —
  auth identical to today's REST calls. Requires a streaming
  execution path end-to-end (§4, options B/D), which is the
  expensive part, not SSE itself.

Transport choice does not, by itself, bound or unbound execution
time. That is problem (b).

### 2.2 (b) Agent execution duration — the binding constraint

A buyer turn's duration is seller waits plus model rounds: worst
case `5 paid calls × 2 invokes × read=25s = 250s` of seller-wait
alone, plus ≥6 Bedrock Converse calls (initial + one per tool
result + final) for the observed failing turn (Plan 63 §1 budget
arithmetic). Warm settles take seconds each; the live turn still
exceeded 29s. Any shape whose execution lives inside one gateway
route invocation inherits that route's integration timeout:

| Execution host | Duration bound | Source |
|---|---|---|
| HTTP API route → Lambda (today) | 30s integration (CDK 29s), Lambda pinned 29s | Plan 52 §13.7(a) triple proof |
| **WebSocket route → Lambda (per-message)** | **29s integration** (`TimeoutInMillis` 50–29,000ms for WebSocket APIs, default 29s) | botocore `apigatewayv2` service model, probed this session (§10): *"Custom timeout between 50 and 29,000 milliseconds for WebSocket APIs and between 50 and 30,000 milliseconds for HTTP APIs. The default timeout is 29 seconds for WebSocket APIs and 30 seconds for HTTP APIs."* |
| REST API route → Lambda, buffered | 29s default; >29s only for Regional/private APIs | botocore `apigateway` model, probed this session (§10) |
| REST API route → Lambda, streaming transfer | First byte within the integration window; stream then runs to the **Lambda function timeout** (Gabriel precedent: 60s function, comment "the chat function streams, so it is exempt" from the buffered 29s ceiling) | §3, §4 option D |
| Function URL → Lambda (direct or streaming invoke) | **Lambda timeout only** (no gateway integration in the path when browser-direct; quota 1800s per Plan 63 §4.1/§13, async-invoke doc: "Each invocation can run up to the function timeout… up to 30 minutes for event functions") | §4 option B |
| Queue → worker Lambda (Plan 63 A) | Worker timeout (recommended 600s), visibility 660s, in-worker deadline 240s | Plan 63 §4.1/§6.6 |

**Key consequence.** A WebSocket used as the *execution*
transport (one message = one route Lambda invocation running the
agent loop) is bounded at 29s — one second *worse* than today's
HTTP-API bound, and ~8× under the 250s worst-case seller-wait
bound. The live failing turn (>29s, lower bound only) fails there
too. WS only helps duration if execution is *decoupled* from the
route invocation (worker) and WS is demoted to a push channel the
worker writes to out-of-band via `@connections`
(`PostToConnection`) — §4 option A2. That decoupling, not the
socket, is what beats the cap. (Unverified technicality, recorded
so no design depends on it: whether a WS route Lambda keeps
running and may still `PostToConnection` after its 29s integration
timeout fires is not promised by the fetched docs; a sound design
must never require zombie execution past the integration bound —
and even if frames escaped, there would be no durable outcome,
no claim-once guard, and no recovery on disconnect.)

### 2.3 (c) Progress signaling — model tool-calls vs worker-native events

The human proposal's literal mechanism — "a small tool call to
inform the user of progress, periodically", emitted by the agent
and intercepted by the worker without executing real work —
evaluates as **unsound as the primary mechanism**, for four
independent reasons:

1. **The longest silences are model-silent by construction.** A
   paid tool call blocks inside one tool execution for up to
   `2 × 25s` of seller-wait. During that window the model cannot
   emit anything — it is waiting for the tool result. Progress
   calls can only occur *between* model rounds, i.e. precisely
   when the user least needs them. The mechanism cannot cover
   the intervals that exceed 30s.
2. **Narration reliability is model-discretionary.** Whether the
   model calls a progress tool, when, and with what text is a
   sampling choice, not a program guarantee. Plan 61 is the
   local cautionary tale: with tools absent from the request the
   model imitated tool-call XML as text and invented tool names
   (`search_products`). A seventh "progress" tool also pollutes
   tool-choice for the real tools (budget guard, commit flow)
   that Plan 61 just spent a slice making trustworthy.
3. **Every progress call costs a full model round.** Strands'
   loop re-invokes Converse with the tool result (initial call +
   one per tool result + final, Plan 63 §1). Each progress
   emission therefore adds latency (a Bedrock round-trip), input
   tokens (history + tool specs resent every call; the tool-use
   preamble alone is 496 tokens for Haiku 4.5 under `auto`, Plan
   61 §2.4), and consumes whatever turn/token ceiling applies —
   spent on narration instead of the comparison the turn exists
   to produce.
4. **"Intercepted without executing" is not free either.** In
   Strands the tool body *is* the interception point; a progress
   tool whose body posts a WS frame and returns `{"ok": true}`
   still feeds that result back for another model round. There
   is no silent-tool channel that bypasses the loop.

**Sound alternative — worker-native lifecycle events.** The
existing `BudgetGuard` hook adapter (`hooks.py:135-164`) already
proves the pattern in production shape: `BeforeToolCallEvent` /
`AfterToolCallEvent` fire deterministically at every tool
boundary regardless of model narration, with zero extra model
calls. A sibling progress hook (same adapter shape, strands-free
core over an injected emitter seam) can, on `BeforeToolCall`,
emit `{type:"progress", task_id, seq, tool:<name>}` and on
`AfterToolCall` emit completion of that step; the worker
translates the tool name to fixed pt-BR status copy server-side
(user-facing string, AGENTS.md exception 2 — the frontend never
renders raw tool names or model text as status). Optionally,
`BeforeModelCall`/`AfterModelCall` add model-round granularity,
and `stream_async` events (`textDelta`, tool-use blocks — probed
§1) could feed token-level display later; neither is needed for
v1 progress. Granularity limit, stated honestly: events occur at
tool/model boundaries, so inside one 25s seller call the user
sees "Using shipping_quotes…" and then silence until it settles —
which is still strictly more liveness than today's static bubble,
and a background heartbeat thread posting ping frames during the
blocking call is possible but is complexity v1 does not need.
"Hide thinking" is honored by construction: no reasoning/text
deltas are sent at all, only curated status frames.

## 3. Precedents: Gabriel starter and Desafio-1

### 3.1 Gabriel Missio starter — SSE over REST + Lambda streaming, not WebSocket

Repo `gabrielmissio/aws-agentic-app-starter@main` (177 blobs,
read-only via `gh api` this session). The chat path is:

```
Browser fetch POST /chat (Authorization: ID token)
  → REST API (apigateway.RestApi, CognitoUserPoolsAuthorizer)
  → LambdaIntegration {proxy:true, responseTransferMode: STREAM}
      + lambda:InvokeWithResponseStream permission on the route ARN
  → Node.js 22 BFF Lambda (awslambda.streamifyResponse +
    HttpResponseStream.from) — timeout 60s
  → InvokeAgentRuntimeCommand (SigV4) → AgentCore Runtime container
      (Express POST /invocations, agent.stream(prompt, {limits,
       cancelSignal}) → `data: {json}\n\n` SSE)
  → BFF re-wraps each chunk as SSE `event: chunk {content}`
  → Browser reader unwraps envelope → stream-parser.ts
    parseAgentCoreStream → onToken/onToolStart/onThinking/
    onStatus/onComplete/onError
```

Anchors: `infra/src/stacks/bff-stack.ts:292` (`RestApi`),
`:344-348` (Cognito authorizer), `:352-361` (`InvokeWithResponseStream`
permission + `ResponseTransferMode.STREAM`), `:214` (BFF timeout
60s), `:381-383` (comment: buffered REST ceiling is a hard 29s;
"the chat function streams, so it is exempt");
`chatbot-bff/src/handler.ts` (`streamifyResponse`, `HttpResponseStream.from`,
SSE `session`/`chunk`/`done`/`error` events, claims→`userId` fail-closed);
`chatbot-bff/src/agent-client.ts` (`InvokeAgentRuntimeCommand` streaming);
`agent/src/index.ts` (`agent.stream(prompt, {limits, cancelSignal})`,
`data:` SSE writes, `AbortController` on response `close` cancels the
loop so a departed client stops Bedrock billing);
`chatbot-frontend/src/lib/api.ts` (`sendMessageBff` envelope unwrap);
`chatbot-frontend/src/lib/stream-parser.ts` (`parseAgentCoreStream`:
`modelStreamUpdateEvent`→text/tool deltas, `beforeToolCallEvent`→
`onToolStart`+`onStatus("Using …")`, error-carrying events→`onError`,
`TRUNCATING_STOP_REASONS`→`TurnLimitError`, empty-turn→`EmptyReplyError`,
`<thinking>` filter stripping reasoning from visible text);
`chatbot-frontend/src/components/ChatExperience.tsx` (streaming bubble
with `status` + `ToolBadge`, `onThinking` only sets a status label —
reasoning text itself never rendered).

What transfers to desafio-2: the SSE envelope discipline, the
callback taxonomy (token/tool/status/complete/error), tool-start
status mapping, thinking-hide filtering, and the error-event surfacing
(our equivalent: `outcome.blocked`). What does **not** transfer:
AgentCore Runtime as the long-lived execution host (desafio-2 runs
the agent in-process in its own Lambda/Fargate; there is no
AgentCore tier), the Node.js streaming runtime (desafio-2 is Python —
 §2.2/Plan 63 §4.2 managed-runtime blocker), and the REST gateway
(desafio-2 is HTTP API v2, which has no streaming transfer mode at
all — botocore-probed in Plan 63 §4.2). Gabriel's duration safety
comes from the AgentCore container + streaming BFF, not from SSE
the browser protocol: SSE is only the last hop.

### 3.2 Desafio-1 — WebSocket exists, is partial, and was never the live path

Repo `luiztosk/scholarship-fde-agentic-payments-challenges`, branch
`fellow/luiz-henrique-desafio-1` @ `28ff96e` (Plan 48 inventory +
re-read this session):

- **Infra** (`infra/lib/api-stack.ts`): `apigwv2.WebSocketApi` with
  `$connect`/`$disconnect`/`$default` → one `WebSocketFn`
  (Node 20, 256MB, **2 min timeout**), stage `prod`,
  `autoDeploy:true`, `webSocketUrl` output,
  `grantManageConnections(WebSocketFn)`, plus an explicit
  `addPermission` for all routes with the comment that CDK only
  creates the `$connect` permission, else API Gateway returns
  `Internal server error` — the "partial" defect Plan 48 §1.5/R-F
  recorded (`$default` fails in production). Connections table
  `conexoes` (pk `connection_id`, TTL `expira_em`) in
  `infra/lib/database-stack.ts`.
- **Handler** (`api/websocket/index.ts`): `$connect` validates the
  Cognito ID token from `queryStringParameters.token`
  (`CognitoJwtVerifier`, tokenUse `id`), `PutItem` into `conexoes`
  `{connection_id, usuario_id, conversa_id, conectado_em,
  expira_em=now+1h}` (explicit comment: do not `postToConnection`
  during `$connect` — the connection is not yet ready, `410 Gone`);
  `$disconnect` deletes the row; `$default` loads the connection
  (401 if absent), handles `action:"ping"`→`{type:"pong"}`, else
  builds a synthetic REST chat event
  (`authorizer.claims.sub` from the stored connection) and
  **synchronously invokes the chat Lambda**
  (`InvokeCommand` RequestResponse on `CHAT_FUNCTION_NAME`), then
  posts exactly **one** final frame `{type:"chat", …payload}` (or
  `{type:"error"}` on failure). No incremental progress frames
  exist: the WS layer is a transport wrapper around a sync call.
- **Frontend never uses it.** `frontend/hooks/use-chat.ts` sends
  `fetch POST {apiUrl}/chat` + `GET /conversas` against the REST
  API (`api/index.ts` → `InvokeAgentRuntime`, AgentCore-hosted
  agent, `agent/index.ts` `agent.stream(...)` server-side);
  `frontend/public/config.json` carries only the REST `apiUrl` —
  no `webSocketUrl` is consumed anywhere in `frontend/app|hooks|lib`
  (grep-verified this session). Chat execution duration in D1 is
  carried by AgentCore Runtime + the chat Lambda's 2 min timeout,
  not by the WS route (whose 29s integration default would latent-
  fail any `$default` turn longer than 29s had the frontend used it).

Honest reading: Desafio-1 demonstrates WS connection bookkeeping
(`$connect` auth + connections table + `postToConnection` helper —
all reusable shapes for §5) and simultaneously demonstrates the
anti-pattern Plan 48 R-F warned against: a half-surface shipped
beside a working REST path, where `postToConnection` after a
synchronously-awaited chat buys nothing over the REST response.
Desafio-2 should copy the bookkeeping, not the execution shape.

## 4. Options matrix

Scored on: beats the 30s cap on the §1 live turn; paid
double-charge safety; disconnect/reload semantics; D2 Python
feasibility; gateway migration; frontend delta; effort. (Plan 63
options A–D are superseded in lettering here only where noted;
Plan 63 §4.2's Option B "streaming behind API Gateway" splits
into B and D below, and Plan 63 §4.3's rejected browser-direct
Function URL reading is re-examined in B.)

### 4.1 Option A — Plan 63 baseline: 202 + SQS-FIFO worker + poll

Unchanged from Plan 63 §4.1/§6: short POST enqueue → worker Lambda
(600s timeout, claim-once) runs the same blocking
`StrandsTurnRunner` → owner-only `GET /chat/tasks/{id}` poll
(2s). Beats the cap (no leg waits), ordering via FIFO group,
DLQ visibility, disconnect/reload safe (durable task record;
poll resumes in-memory after re-login). SQS SCP allowance is now
**coordinator-verified** (list-queues allowed, §6), resolving
Plan 63 R1's unknown; option C (InvokeAsync) remains the named
fallback if a later deploy-time check contradicts it. Frontend
delta: poll loop with today's thinking bubble unchanged
(Plan 63 §6.7). This option alone fixes the defect; everything
below is either an addition to it (A2) or a different trade.

### 4.2 Option A2 — A backbone + WebSocket push progress (worker `postToConnection`, poll remains outcome truth)

Identical execution/failure semantics to A (the worker is the
single executor; claim-once unchanged), plus: a WS API
(`$connect`/`$disconnect` only for lifecycle — **no `$default`
execution route**), a connections registry (§5), and a
progress emitter inside the worker: a hook adapter beside
`BudgetGuard` (`hooks.py` pattern, strands-free core + injected
emitter seam) translating `BeforeToolCall`/`AfterToolCall`
(and optionally model-call boundaries) into sequenced
`{type:"progress", task_id, seq, status}` frames posted via
`ApiGatewayManagementApiClient` (`PostToConnectionCommand`,
error `410 Gone` ⇒ delete stale connection row). The browser
keeps the Plan 63 poll loop as the outcome source of truth; WS
frames carry only progress + a terminal `completed|failed`
pointer `{task_id}` — on terminal frame the client fetches the
outcome via the existing poll endpoint verbatim (no outcome
chunking protocol, no second outcome shape to freeze). If WS is
down/absent, poll alone still completes the UX (detection
latency ≤2s worse). This is the human proposal's shape with
§2.3's correction applied: worker-native events instead of
model progress tool-calls; tools still waited on synchronously
inside the worker; thinking never leaves the worker.

### 4.3 Option B — Function URL + Lambda response streaming (direct)

Execution streams from a single Lambda invocation to the browser
(no queue, no poll). Duration: bounded only by the Lambda
timeout (quota 1800s, Plan 63 §4.1/§13) — beats 30s. Two corrections
to Plan 63 §4.3's treatment, stated explicitly: (i) auth is
*possible* without a gateway authorizer — Function URLs offer
`NONE` or IAM auth only, but the buyer app already verifies the
Cognito ID token itself (`_verify_fn` PyJWT dep, `main.py` auth
dependency), so a `NONE` URL behind fail-closed app verification
(401 before any task/spend, L71/L48 posture) is coherent — at the
price of a public unauthenticated edge whose only gate is app
code, plus pinned Function-URL CORS; (ii) the real blockers are
elsewhere: Python managed runtimes cannot stream responses
(AWS Lambda docs, §10: Node.js managed runtimes only; Python
needs a custom runtime RIC or the Lambda Web Adapter — Plan 52
D2 already rejected the adapter for its region×arch×runtime ARN
matrix + subprocess shape, and a custom RIC is a new
maintenance surface), and Mangum (payload-2.0 buffered,
`handler = Mangum(app)`) cannot emit chunks at the event
boundary — true streaming needs a raw streaming handler fed by
`stream_async` events (§1, feasible SDK-side) instead of
FastAPI-through-Mangum. Failure semantics are strictly worse
than A/A2: streamed responses "are not interrupted when the
invoking client connection is broken" and bill full duration
(Lambda docs, §10) — a disconnect mid-turn loses the result
with no durable task to poll, and paid settles already made are
invisible to the user (Plan 63 §4.2 same argument). **Verdict:
duration-viable, ranked below A2 on failure semantics + runtime
cost; revisit only for token-level UX with loss-on-disconnect
explicitly accepted.**

### 4.4 Option C — APIGW WebSocket API, per-message Lambda runs the turn

Each WS message invokes the route Lambda, which runs the agent
loop and replies via route response / `postToConnection`.
Duration bound: WS integration timeout **50–29,000ms, default
29s** (botocore §2.2) — the observed failing turn exceeds this
today, and the 250s worst-case bound exceeds it ~8×. Raising the
Lambda timeout (Desafio-1 used 2 min) does not raise the
integration bound; Plan 52 §13.1's both-move-together logic
applies verbatim. Even setting the zombie-execution technicality
aside (§2.2, unverified and not designable-on), C has at-least-
once route semantics with no queue/DLQ, no per-session ordering,
no durable outcome on disconnect, and double-charge exposure on
client retry (fresh `toolUseId`s, Plan 63 §2) — every weakness
Plan 63 §4.1's claim-once design exists to prevent, with none of
its mitigations. Auth precedent exists (D1 query-token
`$connect` validation, §3.2) but solves only the handshake, not
the bound. **Verdict: rejected as an execution shape. WS earns
its place only as A2's push channel.**

### 4.5 Option D — SSE via REST API + Lambda streaming (Gabriel shape transplanted)

Migrate buyer from HTTP API v2 to REST API
(`responseTransferMode: STREAM`, `InvokeWithResponseStream`
permission — Gabriel `bff-stack.ts:352-361`), stream SSE from
the BFF-equivalent Lambda to the browser. Duration: first byte
must land inside the REST integration window (29s default;
>29s Regional/private only, botocore §2.2); thereafter the
stream runs to the Lambda timeout (Gabriel: 60s function exempt
from the buffered ceiling). Feasibility blockers are B's, plus
gateway migration: HTTP API has no streaming transfer mode
(botocore-probed Plan 63 §4.2), so authorizer (HTTP JWT →
REST Cognito model), CORS, and both buyer stacks (Lambda +
Fargate/VPC-link parity, ALB ~60s idle default still lurking on
the Fargate path, Plan 63 §1) all change — for a Python runtime
that still cannot stream without a custom RIC/adapter, and with
B's disconnect-loss semantics (no durable outcome; Gabriel
mitigates only because his agent tier can observe socket close
and abort — a Python Lambda cannot). REST also costs
$3.50/M calls vs HTTP $1.00/M (pricing page §10; ~$0 at fellow
scale either way). **Verdict: duration-viable, strictly more
migration than B for the same payoff and the same Python
blocker; ranked below B. The Gabriel pattern is sound *for a
Node + AgentCore stack*; transplanting it to D2 Python buys the
migration without the tiers that made it work.**

### 4.6 Ranked comparison

| Axis | A: 202+SQS+poll | A2: A + WS push | B: Function URL streaming | C: WS per-message | D: REST SSE streaming |
|---|---|---|---|---|---|
| Beats 30s on live turn | Yes | Yes (via A) | Yes (Lambda-bound) | **No — 29s WS integration** | Yes (first-byte caveat) |
| Double-charge safety | Claim-once | Claim-once (unchanged) | Single exec; disconnect loss | Weakest (retry = new paid run) | Single exec; disconnect loss |
| Disconnect/reload | Durable task; poll resumes | Durable task; poll fallback | Result lost | Result lost | Result lost |
| Python feasibility today | Yes (blocking runner reused) | Yes (hooks + boto mgmt API; blocking runner) | No — custom RIC/adapter + raw handler | Yes but bound fails | No — same + gateway migration |
| New services | SQS+DLQ | + WS API + connections store | Function URL (+runtime work) | WS API | REST API (replace HTTP) |
| SCP posture | Verified (§6) | Verified (WS create probed) | Lambda allowed; URL type unprobed | Verified create | REST allowed (Plan 52 header) |
| Frontend delta | Poll loop | Poll loop + WS client/status line | Stream reader | WS client | Stream reader (Gabriel parser port) |
| Effort after S0 | 4 slices (Plan 63 §12) | A + ~1.5–2 slices (§7) | Runtime project + handler rewrite | Small code, wrong outcome | Gateway migration + runtime project |

**Ranking: 1 = A2 if the human values live tool-status enough
to pay its slice (§7 Q9); 1-equivalent/simple default = A
(poll-only ships the fix with least surface); 3 = B; 4 = D;
5 = C (rejected as execution shape; WS retained only inside
A2).** Poll-only A already satisfies Plan 63 §9's L71 reading
("mostre a tarefa em execução" — queued→running→completed is
observable); A2 improves *what* the running state says
(tool-level status, zero detection latency), not whether the
turn completes.

## 5. Keepalive and connection mechanics (A2 design constraints)

- **Idle/lifetime.** API Gateway closes WS connections with
  code 1001 after **10 minutes idle** or at the **2-hour maximum
  connection lifetime** (AWS WS overview doc, §10, fetched
  verbatim). During a turn, worker progress frames (tool
  boundaries, seconds-scale; longest single-tool silence bound
  ≈ `2 × read=25s` + settle) keep the connection active. Between
  turns the browser pings (e.g. every 5 min, and on
  `visibilitychange` return); ping/pong control frames are
  unmetered (pricing page, §10). At 2h the client reconnects
  proactively (new `connectionId`, §5 registry row replaced) —
  transparent to any in-flight task, which lives in DynamoDB,
  not the socket.
- **Connections registry.** D1's shape (pk=`connection_id`,
  TTL `expira_em`, §3.2) answers "which user owns this
  connection" but the A2 worker holds only `task_id → user_id`
  (Plan 63 §6.1 TASK record) and needs the inverse lookup.
  Design: items keyed by connection with a `user_id` GSI
  (D1 `conversas` already uses a `usuario_id-index` GSI —
  precedent), or `pk=USER#<sub>, sk=CONN#<connectionId>`.
  `$disconnect` carries only `connectionId`, so the GSI-keyed
  form (lookup by connection → delete; lookup by user → all live
  connections incl. multi-tab/device) is the honest minimum.
  TTL (e.g. 2h+ε, matching max lifetime) sweeps rows whose
  `$disconnect` never fired; `PostToConnection` `410 Gone`
  during fan-out deletes the row immediately. Storage home —
  reuse `task-ledger` with `CONN#` partition keys vs a dedicated
  connections table (D1 precedent) — is a slice-spec decision
  (§7 Q11); note `task-ledger` TTL must be enabled on the chosen
  attribute either way, and Plan 59's trace/ledger items carry
  no TTL today.
- **Message size / metering.** Progress frames are tiny
  (<1KB). The binding numbers (pricing page, §10): WS messages
  up to 128KB, **metered in 32KB increments** (a 33KB message
  bills as two). Terminal outcomes are *not* sent as WS bodies
  in A2 (pointer + poll fetch, §4.2), so outcome-size chunking
  (seq/total reassembly protocol) is mooted; if a future slice
  wants inline outcomes, text splitting at ≤32KB frames with
  `seq/total` is the constraint to design against.
- **Ordering/dedup.** Single worker invocation emits frames
  sequentially (hooks fire synchronously in the agent thread),
  each carrying `{task_id, seq}` with a per-task monotonic
  counter; the client drops `seq ≤ lastSeen` (reconnect-safe).
  No replay log in v1: on (re)attach the client asks the poll
  endpoint for current status (the durable truth) — WS is an
  accelerator, never the record.
- **Reconnect/resume with memory-only tokens.** D2 tokens live
  only in App memory (reload ⇒ sign-in; Plan 63 §2). WS
  handshake auth must therefore ride the query string (D1
  precedent) or a one-time ticket minted by an authenticated
  HTTP call — browsers cannot set the `Authorization` header on
  `new WebSocket(...)`. On 401/session-expired the client closes
  the socket, runs today's `handleSessionExpired`, and after
  re-sign-in reconnects fresh and resumes the in-memory pending
  `task_id` exactly as Plan 63 §6.7 poll-resume does. Reload
  still abandons the pending turn client-side (Q8 posture
  unchanged — WS does not fix reload; only a "my recent tasks"
  list endpoint does). Query-string tokens appear in access
  logs; a ticket (short-lived, single-use, minted via the
  existing JWT-authenticated HTTP API) is the stricter v1
  choice — flagged for the slice spec, not decided here.
- **Worker write path.** `apigatewaymanagementapi` client with
  `endpoint_url=https://{domain}/{stage}` (D1 helper shape,
  Python boto3 equivalent; D1's `$connect`-410 comment applies:
  never post during `$connect` itself). IAM:
  `execute-api:ManageConnections` scoped to the WS API execute
  ARN on the buyer-payment role (D1 `grantManageConnections`
  precedent). Fan-out failure on one stale connection must
  never fail the turn (swallow + row cleanup, mirroring Plan
  59's trace-write swallow posture).

## 6. Cost and SCP posture

- **SCP (coordinator-verified 2026-12-14):** WebSocket API
  creation **succeeds** under the fellowship SCP (probe created
  then deleted); SQS list-queues allowed. This resolves Plan 63
  R1 for the queue and removes the creation unknown for WS.
  Still unprobed (label, don't assume): Function URL creation
  (option B), REST API stage deployment under the same SCP
  (allowed-listed in Plan 52 header), connections-table TTL
  enablement. Deploy-time verification remains the arbiter for
  each adopted slice (Plan 52 R13.1 precedent).
- **WS pricing** (AWS pricing page, §10): messages
  **$1.00/M** (`18M/1M × $1.00 = $18` in the page's example) and
  connectivity **$0.25/M connection-minutes** (`21.6M/1M × 0.25
  = $5.40`); free tier 1M messages + 750,000 connection-minutes
  /mo for new customers (12 months — fellow-account eligibility
  not asserted here). Fellow scale estimate: 10k turns/mo ×
  ~10 frames = 100k messages ($0.10) + connections held only
  during turns (~10k minutes, ≈$0.003) — rounds to **$0**;
  worker Lambda duration dominates (Plan 63 §4.1: 60s×1GB
  turn ≈ $0.001) exactly as in A.
- **Gateway deltas:** HTTP API $1.00/M (Plan 52 D8) vs REST
  $3.50/M (pricing examples, §10) — option D's migration costs
  ~3.5× per call, still <$1/mo at fellow volume; the real cost
  of D is migration + runtime work, not requests. Function URLs
  (B) carry no gateway per-request charge, only Lambda
  request/duration — irrelevant at this scale vs the
  custom-runtime maintenance risk.
- **Concurrency:** worker needs no reservation (Plan 52 D7
  precedent: account-default concurrency; frontend is
  single-flight via `sending`, FIFO serializes per session).
  Shared account throttle 10,000 rps across HTTP/REST/WS APIs
  (limits page, §10) is orders of magnitude above fellow load.

## 7. Recommendation and Plan 63 impact

**Adopt Plan 63 option A as the backbone regardless; treat WS
push (A2) as a separable, post-A enhancement decided at the
Plan 63 gate (new Q9 below), not as a precondition.** The
human's core intuition — hide thinking, wait synchronously on
tools, surface only lightweight progress — is sound; its
literal mechanisms are not: progress comes from worker hooks
(§2.3), and the socket is a push channel for a decoupled worker
(§2.2), never the execution invoice. If the human prefers
streaming-shaped UX strongly enough to accept disconnect-loss,
option B (Function URL) is the honest streaming candidate —
with eyes open about the Python custom-runtime project it
entails; D (REST/SSE, Gabriel transplant) is B with extra
migration and no compensating gain on this stack.

Impact on Plan 63 Q1–Q8 (each answer remains a human freeze act
for its slice spec):

| Q | Effect of this research |
|---|---|
| Q1 (approve A; SQS check; C fallback) | **Check discharged**: SQS allowed + WS creation verified by coordinator (§6). Q1 simplifies to "approve A backbone (A2 push per Q9)"; C stays named fallback only if deploy-time evidence contradicts the probe. |
| Q2 (additive vs breaking migration) | **Unchanged, additive still recommended.** A2 adds a second additive surface (WS frame schema: `progress/completed/failed/error` + `{task_id, seq}`) to pin in the S1-family spec alongside the §6.2 poll-body shape note; sync `/chat` untouched in phase 1 either way. |
| Q3 (S0 durable sessions/settings) | **Unchanged prerequisite.** WS does not remove the API/worker memory split (Plan 63 §2 consequence 2); connections registry is orthogonal durable state (Q11). |
| Q4 (claim-once; crashed task = failed, never auto-retried) | **Unchanged, strengthened**: A2's WS layer must contain no execution route at all (D1 `$default` sync-invoke explicitly rejected); duplicate deliveries emit zero frames beyond current status. |
| Q5 (FIFO vs standard) | **Unchanged** (A2 inherits A's queue). |
| Q6 (worker 600s / visibility 660s / deadline 240s) | **Numbers unchanged.** A2 adds no timer pin in v1 (frames are tool-boundary-driven; §5 ping cadence is client-side). Note honestly: 240s deadline sits under the 250s theoretical worst bound — Plan 63 already frames these as ceilings to revise at first live smoke; A2 neither worsens nor fixes that. |
| Q7 (failed traces) | **Unchanged.** Terminal WS `failed` frame mirrors the poll failed body incl. partial `spend_total_usdc` surfacing (R3 honesty); UI copy remains pt-BR user-facing. |
| Q8 (reload abandons pending turn) | **Unchanged v1 posture.** WS improves re-login resume within a tab (task_id in memory, §5) but reload still loses it; "my recent tasks" list remains the honest follow-up. |

New gate questions proposed (recommendation first, for the
coordinator to marshal one-at-a-time per Plan 19):

- **Q9 — Adopt A2 WS push now, or ship A poll-only first and
  add push as a fast-follow slice?** *Recommend: ship A first*
  (poll-only delivers the >30s fix end-to-end; A2's emitter
  seam can be stubbed no-op in S3 at near-zero cost so the
  follow-up is purely additive). Alternative: adopt A2 in the
  same program if live tool-silent bubbles (static spinner for
  30–240s turns) are judged demo-blocking — then §8's S5
  slices join the program before S4 closes.
- **Q10 — Progress copy ownership: worker maps tool names to
  fixed pt-BR status strings (never model text, never raw tool
  names); frontend renders `status` verbatim.** *Recommend:
  yes* (Gabriel ToolBadge localization is the precedent shape;
  copy lives with the emitter, unit-tested as data).
- **Q11 — Connections storage: dedicated table (D1 `conexoes`
  precedent) vs `CONN#` items on `task-ledger`.** *Recommend:
  decide in S5a spec with TTL-enablement costed; lean dedicated
  table* (independent TTL/retention from ledger items whose
  no-TTL posture Plan 59 set deliberately).
- **Q12 — Terminal outcome delivery: WS pointer frame +
  poll fetch (recommended) vs inline outcome body with ≤32KB
  chunking.** *Recommend: pointer+poll* (one outcome shape,
  already frozen by S1; WS downgrade-to-poll is then free).

## 8. Slice split if A2 is adopted (Plan 63 §12 unchanged unless noted)

Plan 63 slices S0 (durable stores) → S1 (TaskStore + endpoints +
enqueue seam) → S2 (infra queue/worker/routes) → S3 (worker
handler) → S4 (frontend polling) proceed identically; S3 gains
one instruction: the `TurnRequest` carries an optional progress
emitter (no-op default so sync `POST /chat` and S4 polling are
unaffected). A2 adds, path-disjoint after S1's contract freeze:

| Slice | Scope | Touches | Depends on |
|---|---|---|---|
| S5a | Infra: WS API (`$connect`/`$disconnect` lifecycle Lambdas only — handshake auth + registry write/delete), connections store + TTL, worker `ManageConnections` grant | `infra/**`, runtime dirs | S1 contract (task/user ids); Q11 |
| S5b | Worker progress emitter: hook adapter beside `BudgetGuard` (strands-free core, injected `post_to_connection` seam for tests), tool→pt-BR status map (Q10), `seq` counter, Gone-cleanup | `apps/buyer-api/**` | S3 runner seam; fake connections client in gates |
| S5c | Frontend WS client: connect after login (ticket per §5), status line inside existing thinking bubble (`ChatPanel.tsx:332` `sending`-driven — status text replaces static dots), terminal pointer → existing poll fetch, reconnect/backoff, poll fallback | `apps/web/**` | S1 poll contract + frame schema freeze; mockable parallel with S5a/S5b |

Effort vs poll-only: S5b is the only backend logic (one hook
provider mirroring a proven adapter + a boto3 management-client
factory seam; mutation-killing tests on seq/copy/Gone paths per
ADR 0005); S5a is small CDK + two tiny handlers (D1 shapes);
S5c is the largest (connection lifecycle in a memory-only-token
app). Total A2 increment ≈ **1.5–2 slices** over A's 4+S0 —
buying immediate tool-level status during 30–240s turns, which
poll-only approximates with a static bubble + ≤2s detection
lag. That trade is a human UX judgment (Q9), not an engineering
necessity: **poll-only A is sufficient to close the defect this
research started from.**

## 9. What this research did not do (scope honesty)

- **No AWS calls, no deploy, no probe APIs** in this slice.
  Coordinator-verified facts (WS creation success, SQS
  list-queues allowed, account …5570 us-east-1) are cited as
  coordinator evidence, not re-verified here. Function URL
  creation/type behavior and REST-under-SCP deployability are
  labeled unprobed (§6).
- **No live turn measured.** Duration claims rest on Plan 52
  §13/§13.7, Plan 61 §11, and Plan 63 §1 arithmetic (worst-case
  bound, not a histogram — none exists in-repo).
- **Strands Python streaming is probed at SDK surface only**
  (pinned venv: `stream_async`/`invoke_async` exist, hook event
  fields listed §1). No agent was run; event payloads of
  `stream_async` in the buyer wiring (model context injection,
  `BudgetGuard` firing under async iteration) are unverified —
  option B/D feasibility inherits that as probe-before-hardening
  work, exactly as Plan 61 F1 did for registration.
- **WS post-integration-timeout execution** (§2.2) and the exact
  post-first-byte duration ceiling of REST streaming (§4.5) are
  marked unverified inference from fetched docs + Gabriel
  precedent; neither is load-bearing for the A/A2 recommendation.
- Gabriel/Desafio-1 reads are branch tips at access time
  (`main`, `fellow/luiz-henrique-desafio-1@28ff96e`); live
  deployments may have drifted (D1 audit discipline, Plan 48 §6).

## 10. Sources (accessed 2026-12-14)

- This repo: `docs/plans/{52,61,63,48}-*.md` (cited sections),
  `apps/buyer-api/src/buyer_api/{main,turn_runner,hooks,agent,tools}.py`,
  `apps/web/src/{App.tsx,apiClient.ts,components/ChatPanel.tsx,components/AgentMarkdown.tsx}`,
  `infra/src/stacks/buyer-lambda.ts`; pinned venv probe:
  Strands 1.69 `Agent.stream_async`/`invoke_async` signatures,
  `strands.hooks.events` field lists (this session, no network).
- Gabriel Missio starter (`gabrielmissio/aws-agentic-app-starter@main`,
  via `gh api`): `chatbot-bff/src/{handler,agent-client}.ts`,
  `agent/src/{index,agent}.ts`, `chatbot-frontend/src/lib/{api,stream-parser,bff-client}.ts`,
  `chatbot-frontend/src/components/{ChatExperience,ThinkingBubble,ToolBadge}.tsx`,
  `infra/src/stacks/bff-stack.ts`.
- Desafio-1 (`luiztosk/scholarship-fde-agentic-payments-challenges`,
  `fellow/luiz-henrique-desafio-1@28ff96e`, via `gh api`):
  `Desafio-1/luiz-henrique/api/websocket/index.ts`,
  `api/index.ts`, `agent/index.ts`,
  `infra/lib/{api-stack,database-stack}.ts`,
  `frontend/{hooks/use-chat.ts,public/config.json,app/page.tsx}`.
- Botocore service models (repo venv, this session):
  `apigatewayv2` `TimeoutInMillis` documentation (WS 50–29,000ms
  default 29s / HTTP 50–30,000ms default 30s; no
  response-transfer field on v2 `Integration`); `apigateway`
  REST `Integration` (`responseTransferMode STREAM|BUFFERED`,
  timeout >29s Regional/private only).
- AWS docs: Lambda response streaming (Node-managed-only;
  Python custom-runtime/Web-Adapter; disconnect billing)
  https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html ;
  custom-runtime streaming RIC endpoints
  https://docs.aws.amazon.com/lambda/latest/dg/runtimes-custom.html ;
  API Gateway streaming transfer format + combination table
  https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode-lambda.html ;
  async invocation (function-timeout bound)
  https://docs.aws.amazon.com/lambda/latest/dg/invocation-async.html ;
  WS API overview (routes, `@connections`, close code 1001 =
  10-min idle / 2h max lifetime)
  https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-overview.html ;
  API Gateway quotas (10,000 rps shared throttle)
  https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html .
- AWS pricing (list-price anchors, labeled estimates in §6):
  https://aws.amazon.com/api-gateway/pricing/ (WS messages
  $1.00/M + connection-minutes $0.25/M per page examples;
  128KB max message metered in 32KB increments; free tier
  1M messages + 750k connection-minutes; REST $3.50/M examples;
  HTTP $1.00/M). Function URL auth surfaces (`NONE`|IAM) as
  recorded in Plan 63 §4.3 (direct fetch of the Function URL
  docs page returned a redirect stub this session — cited via
  Plan 63, not re-fetched).

## 11. Handoff

```
goal: research-only evaluation of WS streaming proposal vs Plan 63 async question (docs/plans/67-ws-streaming-research.md)
acceptance: none bound (ADR 0005 item 3 — QA verdict is human review of this doc; Plan 63 Q1-Q8 remain the human gate, amended §7 with proposed Q9-Q12)
diff: docs/plans/67-ws-streaming-research.md only (research-only; no code, no AWS calls, no features/**, no DONT-MODIFY)
gates: N/A (research slice; verification = in-repo anchors §1 + gh api reads of Gabriel/D1 §3 + botocore/AWS-docs probes §10, dated 2026-12-14)
loops: 0
pending: human gate answered + confirmed 2026-12-14 (§12: Q1 yes, Q2=A2 now, Q3–Q8 yes, Q9–Q12 yes; PR #87 merged) → coordinator marshals S0 specifier dispatch (own slice session, Plan 19); exact Q10–Q12 literals freeze in S5a/S5b specs
risks: WS-direct fails 29s integration bound (§2.2 botocore) · model progress tool-calls unsound (§2.3: silent during long tool waits, extra rounds) · B/D blocked on Python streaming runtime · headline: worker decoupling beats the cap, socket only reports it — A2 = A + hook-fed push, poll stays outcome truth
verdict: user shape works amended — synchronous tool wait inside decoupled worker (A), WS as progress-push only via worker-native hooks (A2); Gabriel = REST SSE + AgentCore (not WS), D1 WS = partial/unused wrapper (copy bookkeeping, not execution)
```

## 12. Human gate record (2026-12-14)

Human answers received in session (verbatim): `q1 yes`, `q2 a2`,
`q3 - q8 yes`. **Confirmed correct by the human 2026-12-14**
("yes par.12 reading is correct, adopt a2 now. q9-q12 are also a
yes"; coordinator confirm same day, PR #87 merged at `0b994be`):

- **Q1 = yes**: Plan 63 option A backbone (202 + SQS-FIFO worker +
  poll, claim-once) approved; SQS/WS SCP check discharged (§6);
  option C remains named fallback only on contradictory
  deploy-time evidence.
- **Q2 = "a2"**: **option A2 adopted in-program now** (WS push
  joins the program now, resolving §7 Q9 toward "now", not
  fast-follow). Plan 63 Q2's additive migration shape is retained
  under A2 (additive `/chat/tasks` + poll endpoint, WS frame
  schema pinned in slice spec, sync `POST /chat` untouched in
  phase 1) — A2 is an additive layer, not a breaking cutover.
- **Q3–Q8 = yes**: S0 durable session+settings stores approved
  first; claim-once/no-auto-retry semantics; FIFO; worker numbers
  600s/660s + 240s in-worker deadline as starting pins; failed
  traces written; reload-abandons-pending v1 posture — each per
  Plan 63 §10 recommendation.
- **Q9–Q12 = yes** (confirmed 2026-12-14): Q9 A2 now (same act as
  Q2 above); Q10 worker-owned pt-BR status copy (tool→status map
  server-side, frontend renders verbatim); Q11 connections
  storage frozen in S5a spec (dedicated-table lean approved as
  the recommendation to pin); Q12 terminal pointer frame + poll
  fetch (single outcome shape). Exact literals/schemas freeze in
  their slice specs per ADR 0005 — these yeses approve the
  recommendations, not invented details.

Next gauntlet step: coordinator marshals S0 specifier dispatch
in its own slice session (Plan 19); S0 still needs its own
spec→freeze→coder sequence per ADR 0005.

## 13. S5a freeze: WS infra + connections storage (2026-12-14, draft)

Status: **draft** for human freeze review (ADR 0005). This section
freezes S5a only: `infra/**` implementation + synth tests + this
freeze. No worker emitter (S5b), no frontend WS client (S5c), no
deploy in this slice (the main coordinator deploys after merge).
The `$default` route is a stub-only placeholder ack; S5b owns
`$default` semantics. Desafio-1 precedent (§3.2/§5) is copied for
bookkeeping shape only (connections table, query-string token,
`postToConnection` helper shape), explicitly **not** for D1's
execution shape (`$default` sync-invoke of a chat Lambda).

Gate restated (§12, CONFIRMED 2026-12-14): Q9 = A2 now;
Q10 = pt-BR worker copy (S5b); Q11 = connections storage frozen
in S5a, dedicated-lean; Q12 = pointer+poll terminal (S5b/S5c).
Coordinator live facts (coordinator evidence, 2026-12-14):
WebSocket API creation **succeeds** under the fellowship SCP
(probe created+deleted); SQS is allowed.

### 13.1 Connections storage: dedicated table (Q11 confirmed)

Decision: a **dedicated** table, **not** task-ledger `CONN#` items.

Evidence: (a) Access patterns — `$connect` `PutItem` by
connection_id; `$disconnect` `DeleteItem` by connection_id only
(the event carries only `connectionId`); the S5b worker holds
`task_id → user_id` from the TASK record (Plan 63 §6.1) and needs
the **inverse** lookup `user_id → all live connection_ids`
(`Query` on the GSI), then `PostToConnection` each, with
410 Gone ⇒ `DeleteItem`. No pattern needs `task_id` on the
connection item; no pattern needs `Scan`. (b) Task-ledger posture:
the pk/sk ledger table carries TASK/LEDGER/TRACE/SESSION items
with **no TTL deliberately** (Plans 59/63); enabling TTL on that
table couples connection retention to ledger retention and risks
expiry-attribute accidents on task items. (c) Least privilege:
connect/disconnect Lambdas are granted **only** this table
(single `PutItem` / `DeleteItem` actions); on the task-ledger
they would need table-wide grants exposing message/outcome items.
(d) D1 precedent: a dedicated `conexoes` table.

Schema pinned: `tableName` `ws-connections`; pk `connection_id`
(S); `PAY_PER_REQUEST`; AWS_MANAGED encryption;
`RemovalPolicy.RETAIN`; GSI `user_id-index` (pk `user_id` S,
sk `connection_id` S); TTL attribute `expires_at` (Number, epoch
seconds) **ENABLED**. Item shape: `{connection_id: string (pk,
equals the API Gateway connectionId), user_id: string (Cognito
sub), connected_at: number (epoch s), expires_at: number (epoch s
= connected_at + 9000)}`. TTL 9000s = 2h maximum WS connection
lifetime + 30min grace; it sweeps rows whose `$disconnect` never
fired. RETAIN + PAY_PER_REQUEST matches the task-ledger /
user-settings precedent in `infra/src/main.ts`.

### 13.2 Auth: custom Lambda REQUEST authorizer on `$connect` only

JWT authorizers are **unavailable for WebSocket APIs**: pinned
venv botocore `apigatewayv2` service model (probed 2026-12-14)
documents `AuthorizerType` "Specify JWT to use JSON Web Tokens
(supported only for HTTP APIs)" and `JwtConfiguration` "Supported
only for HTTP APIs"; CDK 2.279 has no WebSocket JWT authorizer
construct (coder verifies at synth). IAM/SigV4 handshake auth is
unusable from browsers, and browsers **cannot** set an
`Authorization` header on `new WebSocket(url)` (§2.1/§5), so the
token rides the query string (D1 precedent:
`queryStringParameters.token`). Single token source frozen:
`?token=<Cognito ID token>`; non-browser clients use the same
form; **no header fallback path in v1**.

Authorizer contract (frozen):

- Reads **only** `event.queryStringParameters.token`;
  missing/empty ⇒ Deny.
- Verifies RS256 against Cognito JWKS
  `https://cognito-idp.{AWS_REGION}.amazonaws.com/{userPoolId}/.well-known/jwks.json`
  (kid match; JWKS cached at module scope; Node stdlib
  `createPublicKey`/`verify` only, no external dependencies):
  alg RS256, `iss` == issuer for the configured pool, `aud` ==
  configured user-pool client id, `token_use` == `id`,
  `exp > now` (leeway 0), `sub` non-empty string. **Any** failure
  (including JWKS fetch failure) ⇒ Deny policy. Fail closed.
- Allow: `{Version:'2012-10-17', Statement:[{Action:'execute-api:Invoke', Effect:'Allow', Resource: methodArn}]}`,
  `principalId` = sub, `context` = `{sub}`.
- Deny: same shape, `Effect:'Deny'`, `principalId:'anonymous'`.
  Never throws with token content; **never logs the token or the
  raw query string anywhere** (authorizer, handlers, stage
  access logs).
- Authorizer result caching **disabled** (TTL 0) if the CDK
  construct exposes it (coder verifies at synth;
  `AuthorizerResultTtlInSeconds` exists in the botocore model);
  the handshake re-validates per connect.
- Handshake-only semantics: token expiry does not close an
  established connection (≤2h maximum lifetime); reconnect
  requires a fresh token (S5c owns reconnect).

`$connect` reads `sub` from the authorizer context and fails
closed (missing/empty sub ⇒ non-200 rejection, no registry
write). **Exact frozen path** in the `$connect` Lambda event:
`event.requestContext.authorizer.sub` (flattened — the
authorizer's `context` map keys land directly under
`requestContext.authorizer`; `event.requestContext.authorizer.principalId`
also equals sub). Citations: WS Lambda REQUEST authorizer page
(`$connect`-only authorizer, `methodArn` ending `/$connect`,
query-string input, `principalId`/`policyDocument`/`context`
output) https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-lambda-auth.html ;
authorizer-output page ("calling
`$event.requestContext.authorizer.{{key}}`") https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-lambda-authorizer-output.html ;
WS mapping-template reference (`$context.authorizer.principalId`,
`$context.authorizer.{{property}}`) https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-mapping-template-reference.html ;
`$connect`/`$disconnect` page (auth performed only at connection
time) https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-route-keys-connect-disconnect.html .
This one path is the contract S5b/S5c inherit. Defence in depth:
the `$connect` route is unreachable without an Allow, so the
context is trustworthy only because the authorizer set it; the
handler must never derive `user_id` from client-supplied message
bodies or query parameters.

### 13.3 Infra shape: `BuyerWsStack` (acceptance for the coder)

- New stack `BuyerWsStack` in `infra/src/stacks/buyer-ws.ts`
  (style mirrors `buyer-lambda.ts`); props `{cognitoStack,
  kmsStack}` like `BuyerLambdaStackProps` minus seller fields.
  The `ws-connections` table is created **inside** this stack
  (not `Challenge2Stack`): self-contained and standalone-
  synthable (gated stacks carry their own resources;
  seller/buyer Lambda stacks are the precedent).
- `WebSocketApi` + exactly one `WebSocketStage`, pinned
  `stageName` `prod`, `autoDeploy` true (D1 stage precedent;
  deterministic stage literal for the S5b worker endpoint
  contract `https://{domain}/prod`). Access logs **minimal and
  token-safe**: the stage access-log format MUST NOT contain
  query-string or header fields; the coder implements it via a
  CDK-supported mechanism and the synth test pins the rendered
  format (no `querystring`, no `header`, case-insensitive); log
  group retention ONE_WEEK if a log group is created.
- Routes exactly: `$connect` (Lambda authorizer + connect
  integration), `$disconnect` (integration, **no** authorizer),
  `$default` (stub integration, **no** authorizer). Integrations:
  `WebSocketLambdaIntegration`.
- Four Node.js 20.x zip-asset functions from
  `infra/runtime/ws/` (256MB, 10s timeout, x86_64; one shared
  asset, distinct handler strings, separate roles per function):
  authorizer (`authorizer.handler`; env exactly
  `COGNITO_USER_POOL_ID` + `COGNITO_USER_POOL_CLIENT_ID` imported
  from CognitoStack exports; no Dynamo/AWS grants beyond basic
  execution); connect (`handlers.connect`; env exactly
  `DYNAMODB_WS_CONNECTIONS_TABLE`; IAM exactly
  `dynamodb:PutItem` on the table ARN); disconnect
  (`handlers.disconnect`; env exactly
  `DYNAMODB_WS_CONNECTIONS_TABLE`; IAM exactly
  `dynamodb:DeleteItem` on the table ARN); default stub
  (`handlers.defaultMessage`; **no env**, no
  Dynamo/execute-api/lambda:Invoke grants beyond basic
  execution).
- Handler behaviours frozen: connect — `connectionId` from
  `event.requestContext.connectionId`, `sub` from the path in
  §13.2 (fail closed), `PutItem {connection_id, user_id,
  connected_at: nowSec, expires_at: nowSec+9000}` (idempotent
  overwrite), **never** posts to the connection during `$connect`
  (D1 410 lesson), returns 200. disconnect — `DeleteItem
  {connection_id}` only, always 200 (missing row is success).
  default stub — ignores the body entirely (no execution, no
  echo/reflection of client content, no `postToConnection`, no
  invocation of any buyer function), returns 200 with body
  `{"type":"ack","route":"$default","status":"stub"}`.
- SDK assumption (explicit coder-verifiable pin): handlers use
  AWS SDK v3 DynamoDB DocumentClient `PutItemCommand` /
  `DeleteItemCommand`, on the assumption that the nodejs20.x
  managed runtime ships SDK v3. If the coder documents a
  different stdlib-only mechanism instead, it must be called out
  in the handoff as a deviation for architect review.
- Worker grant: `buyerPaymentRole` (`kmsStack.buyerPaymentRole`)
  gets exactly `execute-api:ManageConnections` scoped to this
  API's execute ARN at the connections route
  (`{wsApiArn}/prod/POST/@connections/*` shape via
  `wsApi.grantManageConnections(role)` or an equivalent explicit
  statement) — no wildcards beyond the connections-path suffix,
  no other execute-api actions. For the future S5b worker (same
  role); S5a adds the grant only.
- CORS: **none** (WS has no CORS preflight). Outputs: a
  `CfnOutput` for the WS stage URL/endpoint (name pinned by
  coder+test, intrinsic value asserted) for the S5b endpoint
  contract.
- No other resources: no ELB/ECS/EC2/CloudFront/VpcLink/REST/HTTP
  API; exactly 1 Api (`ProtocolType` WEBSOCKET), exactly 1 Stage,
  exactly 3 routes, exactly 1 Authorizer (REQUEST type on
  `$connect`), exactly 1 DynamoDB table.
- `main.ts` wiring: `BuyerWsStack` instantiated **only** inside
  the existing `if (lambdaHosting)` gate
  (`LAMBDA_HOSTING==='1'`), after `BuyerLambdaStack`, props
  `{cognitoStack, kmsStack}`. Default synth (7 templates,
  KmsStack byte-identical) MUST be unchanged by this slice.

### 13.4 Synth acceptance: `infra/test/buyer-ws.test.ts`

New file (`node:test` + Template harness mirroring
`lambda-stacks.test.ts` helpers locally). Pins: counts/routes/
authorizer placement as above (`$disconnect`/`$default` carry no
`AuthorizerId`); table (`ws-connections`, pk HASH
`connection_id` S, GSI `user_id-index` user_id HASH /
connection_id RANGE, TTL enabled on `expires_at`, `PAY_PER_REQUEST`,
SSE AWS_MANAGED); IAM exactness (exactly one statement carrying
`dynamodb:PutItem` on the table, exactly one carrying
`dynamodb:DeleteItem`; zero `dynamodb:*`/`*` actions in the WS
stack template; authorizer+default roles carry no
DynamoDB/execute-api statements; exactly one
`execute-api:ManageConnections` statement, in the KmsStack
template of the standalone test App, whose Resource references
the WsApi and contains `/prod/POST/@connections` with no bare
`*` resource and no `execute-api:*`); env pins (authorizer env
exactly the 2 Cognito keys importing CognitoStack exports, pool
id vs client id distinguished; connect/disconnect env exactly
`DYNAMODB_WS_CONNECTIONS_TABLE`; default env empty; no reserved
Lambda env keys on any of the 4 functions — same reserved-set
discipline as `lambda-stacks.test.ts`); function pins (Runtime
`nodejs20.x`, Handler set exactly `{authorizer.handler,
handlers.connect, handlers.disconnect, handlers.defaultMessage}`,
MemorySize 256, Timeout 10); stage pins (StageName `prod`,
AutoDeploy true, rendered access-log format contains neither
`querystring` nor `header`, case-insensitive); forbidden sweep
(zero ELB/ECS/EC2/CloudFront/VpcLink types; Api has no
CorsConfiguration and `ProtocolType` WEBSOCKET; output
intrinsic). One intentional difference from
`lambda-stacks.test.ts`: tables per stack == 1 here (that helper
forbids tables in Lambda stacks; do not edit that file).

### 13.5 Gates and out-of-scope

Gates: `npm test --prefix infra` green (new file included) +
repo gates `./scripts/gates/check.sh` exit 0. No changes under
`apps/**`, `packages/**`, `features/**`, or any existing infra
stack/test file except `infra/src/main.ts` gated wiring
(`infra/package.json` untouched — no new deps). **No deploy in
this slice.** Explicit non-goals: worker emitter +
`postToConnection` call sites (S5b), frontend WS client /
reconnect / ping cadence (S5c), ping/pong semantics on
`$default` (the stub acks everything; S5b/S5c define), outcome
frames (Q12 pointer+poll, S5b/S5c).

### 13.6 Handoff

```
goal: S5a freeze — WS infra + connections storage (docs/plans/67-ws-streaming-research.md §13)
acceptance: synth pins §13.4 (infra/test/buyer-ws.test.ts) + gates §13.5; decisions §13.1-§13.3 verbatim
diff: docs/plans/67-ws-streaming-research.md only (spec slice; no code, no features/**, no DONT-MODIFY)
gates: N/A (docs slice; coder gates are §13.5)
loops: 1 (specifier step-cap in first dispatch; no decision changed)
pending: human freeze review of §13 draft → coder implements §13 exactly in infra/** (BuyerWsStack + runtime/ws + buyer-ws.test.ts + main.ts gated wiring)
risks: authorizer-context path is flattened (requestContext.authorizer.sub, not .context.sub) — coder verifies against live $connect event · SDK-v3-in-managed-runtime assumption (PutItemCommand/DeleteItemCommand; deviation ⇒ architect review) · access-log format mechanism must render token-safe (no querystring/header) via a CDK-supported path · AuthorizerResultTtlInSeconds TTL-0 exposure in CDK construct to verify at synth · JWKS fetch failure must Deny, never throw/log token
```

## 14. S5b freeze: worker WS progress emitter (2026-12-14, draft)

Status: **draft** for human freeze review (ADR 0005). This section
freezes S5b only: the worker-side progress emitter in
`apps/buyer-api/**` + its tests + root mirrors + this freeze. No
infra edits (report only, §14.7), no frontend WS client (S5c), no
terminal pointer frame (§14.1), no deploy in this slice. Gate
restated (§12, CONFIRMED 2026-12-14): Q9 = A2 now; Q10 =
worker-owned pt-BR copy (this slice pins the literals); Q12 =
pointer+poll direction (S5b emits progress frames only; the
terminal pointer decision is explicitly deferred, §14.1). S5a is
merged (verified by the principal 2026-12-14): dedicated
`ws-connections` table (pk `connection_id`, GSI `user_id-index`,
TTL `expires_at`); `execute-api:ManageConnections` on
`buyerPaymentRole`; `BuyerWsUrl` output
`{apiId}.execute-api.{region}.{urlSuffix}/prod` with **no scheme**.
The worker env/grants delta is **out of S5b scope** (§14.7
coordinator follow-up); until it lands the production emitter
degrades to a no-op (§14.5) and poll remains the only truth.

### 14.1 Frame schema: exact wire contract (coder acceptance)

Every frame posted in S5b is one JSON object with **exactly these
7 keys, no others** (key order on the wire is not contractual;
tests compare parsed objects):

```json
{"type": "progress", "seq": 1, "task_id": "<task_id>", "tool": "shipping_quotes", "phase": "start", "message": "Consultando as opções de entrega...", "ts": "2026-12-14T20:17:39+00:00"}
```

| Key | JSON type | Frozen value |
|---|---|---|
| `type` | string | always `"progress"` in S5b |
| `seq` | integer | per-task monotonic counter starting at 1 (§5); increments only when a frame is emitted |
| `task_id` | string | the TASK record id (via `invocation_state`) |
| `tool` | string | observed tool name, verbatim (machine telemetry only, §14.2) |
| `phase` | string | `"start"` \| `"done"` \| `"blocked"` (§14.3) |
| `message` | string | pt-BR copy from the §14.2 table (tool+phase, or generic fallback) |
| `ts` | string | ISO-8601 UTC, producer format `datetime.now(UTC).isoformat()` (`+00:00` offset, never `Z`-rewritten); the core accepts an injectable `now_fn` (worker `now_fn` precedent) so tests pin exact values |

This schema supersedes the research sketches (`status` wording in
§4.2/§5): the field names are `tool` + `phase` + `message`; there
is no `status` key. Forbidden content (DECIDED): **no** user/chat
message text; **no** tool results or payloads; **no** tokens or
credentials; **no** emails and **no** `user_id` key or value; **no**
amounts, prices, cap, or spend figures. A frame carries
tool+phase+copy only; amounts stay in the poll outcome (S1 shape,
Q12 pointer+poll). The emitter computes no price (oracle
untouched; `commit_order` carries no prices — a frame structurally
cannot carry one).

Terminal pointer frame: **explicitly OUT of S5b scope.** No
`completed`/`failed`/`error` frame is emitted by this slice; poll
remains the terminal truth and S5c/a follow-up decides the
terminal pointer. Recorded honestly: §4.2 sketched a terminal
pointer inside A2 and §12 Q12 approved the pointer+poll direction;
S5b cuts terminal emission, it does not silently omit it.

### 14.2 pt-BR copy table: frozen literals (coder copies verbatim)

User-facing pt-BR copy is AGENTS.md exception 2; everything else
in this section is English. The frontend renders `message`
verbatim; the raw `tool` name is machine telemetry and is **never**
rendered as status. Ellipsis style, exact: every `start` string
ends with exactly three ASCII full stops `...` (U+002E ×3, no
space before them, no other ellipsis glyph); every `done` and
`blocked` string ends with a single `.`. The coder copies the 21
strings below byte-for-byte (accents included); tests assert them
as independent literals (§14.6), never by importing the impl map
as its own expected value.

| Tool | start | done | blocked |
|---|---|---|---|
| `aggregator_coupons` | `Buscando cupons em todas as lojas...` | `Cupons encontrados.` | `Não foi possível buscar os cupons.` |
| `store_applicable_coupons` | `Verificando cupons aplicáveis...` | `Cupons aplicáveis verificados.` | `Não foi possível verificar os cupons aplicáveis.` |
| `shipping_quotes` | `Consultando as opções de entrega...` | `Opções de entrega consultadas.` | `Não foi possível consultar as opções de entrega.` |
| `get_checkout_context` | `Consultando seu contexto de compra...` | `Contexto de compra consultado.` | `Não foi possível consultar seu contexto de compra.` |
| `commit_order` | `Confirmando sua escolha...` | `Escolha confirmada.` | `Não foi possível confirmar sua escolha.` |
| `clear_product_lock` | `Limpando a seleção atual...` | `Seleção limpa.` | `Não foi possível limpar a seleção atual.` |
| generic fallback (unknown tool) | `Processando...` | `Etapa concluída.` | `Não foi possível concluir esta etapa.` |

The paid trio is `aggregator_coupons`,
`store_applicable_coupons`, `shipping_quotes`; the free trio is
`get_checkout_context`, `commit_order`, `clear_product_lock`
(model tools today; `catalog_product` is internal-only, never a
model tool, and gets no copy row — if it ever fires a hook it
takes the generic fallback). Generic fallback applies when the
observed tool name is a string absent from the table; the frame's
`tool` field still carries the observed name verbatim.

### 14.3 Hook semantics: BudgetGuard seam reused, no model progress calls

Progress comes from worker-native lifecycle hooks only — there is
**no** model-emitted progress tool-call (§2.3 stands: the model is
silent during exactly the long seller waits). The pattern mirrors
`BudgetGuard` (`hooks.py:135-164`): a strands-free core
(`ProgressCore` in the new `progress.py`) plus a thin lazy strands
adapter built by a cached-class factory (`create_progress_hook`,
mirroring `create_budget_guard`/`_make_budget_guard_class`,
`hooks.py:117-172`); importing `progress.py` never imports
`strands`. Registration order is frozen: `BudgetGuard` first,
progress adapter after it (`build_agent` hooks list, §14.4), so
at `BeforeToolCall` time the budget guard has already run.

Mapping (frozen):

- `BeforeToolCall` → phase `"start"`, **except** when
  `event.cancel_tool` is truthy (the budget guard already
  cancelled the tool; the progress callback runs after it) →
  phase `"blocked"` and **no** start frame for that tool call.
- `AfterToolCall` → `"done"` on success; `"blocked"` when an
  exception is present **or** the tool was cancelled
  (`duration is None`), mirroring the settle precedent at
  `hooks.py:156-157` (`was_cancelled = event.duration is None`;
  `success = event.exception is None and not was_cancelled`).
  I.e. done ⟺ `exception is None and duration is not None`.
- The `AfterToolCall` result payload is **never inspected**: the
  adapter/core must not read `event.result`, and `blocked`-result
  dicts returned as ordinary tool results by the paid executor
  are not re-interpreted. Honest consequence, frozen: a paid tool
  returning `{"blocked": …}` with no exception and a duration set
  emits `"done"` (execution completed; the outcome truth stays in
  the poll body). The strands result shape is unknown offline and
  S5b does not guess it.
- Extraction mirrors `BudgetGuard`: tool name from
  `event.tool_use["name"]`; `task_id`/`user_id` from
  `event.invocation_state` (the dict the worker built from the
  TASK record). Missing/empty/non-string `task_id` or `user_id`
  (or a missing/non-string tool name) → skip the emit silently:
  no frame, no seq consumption, never crash the tool call.
  Adapter/core callbacks never raise into tool execution.
- Adapter construction is per Agent/turn: `build_agent` calls the
  factory once per construction when a sink is provided, and the
  fresh adapter+core owns the seq counter (starting at 0,
  pre-incremented per emitted frame). The delivery sink (§14.5)
  is stateless re seq, so reusing one production sink across
  turns still resets seq to 1 per task/turn.
- No model-boundary frames in S5b: `BeforeModelCall`/
  `AfterModelCall` are not subscribed (tool boundaries only).

### 14.4 Wiring seams (`apps/buyer-api` only)

- New module `apps/buyer-api/src/buyer_api/progress.py`,
  strands-free and boto3-free at top level (stdlib only). Frozen
  public names: copy maps `PROGRESS_COPY` (tool → phase → string)
  and `GENERIC_PROGRESS_COPY` (phase → string) holding the §14.2
  literals; sink classes `WsProgressEmitter` (production) and
  `DisabledProgressEmitter` (no-op); resolver
  `resolve_progress_emitter(environ=None)`; core `ProgressCore`;
  factory `create_progress_hook(emitter)`. Internal sink
  contract: `emit(*, user_id: str, frame: dict) -> None`, never
  raises (§14.5); `user_id` is a separate internal argument and
  is never copied into `frame`.
- `ChatTaskWorker.__init__` gains optional keyword
  `progress_emitter=None` appended after the existing parameters
  (existing constructor calls unchanged); stored as-is.
  `_run_claimed` passes it onto the `TurnRequest` (explicit
  `None` when unset). `_build_default_worker` resolves the
  production sink from env — `resolve_progress_emitter(environ)`
  with the `environ` it already threads — and passes it as
  `progress_emitter=`; the `progress` import there is lazy,
  inside the builder with the other heavy imports.
- `TurnRequest` gains a trailing field `progress_emitter: Any =
  None` (dataclass default; existing constructions unchanged).
- `StrandsTurnRunner.run` reads
  `getattr(request, "progress_emitter", None)` (duck-typed fake
  requests without the attribute behave as unset) and adds
  `progress=<sink>` to the `agent_factory` kwargs **only when
  set**. Unset → kwargs byte-identical to pre-S5b (no `progress`
  key), so the sync `POST /chat` path (`main.py` untouched,
  never sets the field) and existing fake `agent_factory`s are
  byte-unchanged.
- `build_agent(..., progress=None)` gains the optional parameter
  (appended after `paid_tools`); `create_progress_hook` is
  imported at agent top level from `.progress` (strands-free,
  mirroring the `create_budget_guard` import). Hooks list:
  `[create_budget_guard(ledger)]` plus
  `[create_progress_hook(progress)]` **iff** `progress is not
  None` — BudgetGuard first, progress second; the factory is not
  called when unset.
- Import hygiene (frozen): importing `buyer_api`,
  `buyer_api.worker`, `buyer_api.turn_runner`, `buyer_api.agent`,
  `buyer_api.progress`, or `buyer_api.main` constructs **no**
  boto3 client/resource and imports **no** `strands` (lazy
  patterns mirror `enqueue.py`/`hooks.py`). `__init__.py` is
  **zero-diff** in S5b (no new lazy exports). `tools.py`,
  `paid.py`, `signer.py`, `main.py` and every other buyer module
  are wire-unchanged; tool bodies never learn about progress.

### 14.5 Delivery semantics (production sink)

- Env (frozen names): `WS_API_ENDPOINT` and
  `DYNAMODB_WS_CONNECTIONS_TABLE`, **both** required.
  `resolve_progress_emitter(environ=None)` reads the given
  mapping or `os.environ`; a value that is missing, not a string,
  or empty after stripping counts as unset. Either unset →
  `DisabledProgressEmitter`: `emit` is a no-op returning `None`,
  zero boto3 construction (resolution and emit import no boto3),
  and the turn proceeds exactly as today (degrade-to-no-op).
- Endpoint normalization (frozen): strip whitespace; strip a
  leading `http://`/`https://` scheme (case-insensitive) if
  present; strip trailing `/`; the management client is built
  with `endpoint_url = "https://" + <rest>`. The S5a `BuyerWsUrl`
  value carries no scheme, so production normalizes to
  `https://{apiId}.execute-api.{region}.{urlSuffix}/prod`.
- `WsProgressEmitter(endpoint, table_name, *, table=None,
  management_client=None, region_name=None)` mirrors the
  `SqsTaskEnqueuer` lazy pattern (`enqueue.py:42-67`): injected
  fakes bypass boto3 entirely; otherwise the DynamoDB table
  resource
  (`boto3.resource("dynamodb", …).Table(table_name)`) and the
  `apigatewaymanagementapi` client
  (`boto3.client("apigatewaymanagementapi", endpoint_url=…, …)`)
  are built **lazily on first need inside emit** (`boto3`
  imported inside the builders only; `Key` likewise at emit
  time) and cached. The management client is built only when at
  least one connection exists to post to.
- Per-frame flow (frozen, sequential, fire-and-forget):
  1. One GSI lookup: `table.query(IndexName="user_id-index",
     KeyConditionExpression=Key("user_id").eq(user_id))` —
     `user_id` arrives internally from the TASK record via
     `invocation_state` (§14.3), never from the frame. Exactly
     one Query per emit, no pagination in v1 (per-user
     connection counts are tab/device-scale; TTL sweeps stale
     rows — recorded limit). Items without a non-empty string
     `connection_id` are skipped; order is the returned order.
  2. Serialize once: `json.dumps(frame, ensure_ascii=False)
     .encode("utf-8")`; the same bytes go to every connection.
  3. For each connection id, in order:
     `post_to_connection(ConnectionId=<id>, Data=<bytes>)` via
     the management client.
- 410 Gone handling (frozen detection shapes; any one matches):
  `getattr(exc, "status_code", None) == 410` (fake-friendly);
  or a botocore-shaped `exc.response` dict with
  `Error.Code == "GoneException"`; or
  `ResponseMetadata.HTTPStatusCode == 410`. Detection never
  raises on odd exception shapes. On a 410 post:
  `table.delete_item(Key={"connection_id": <id>})` for **that**
  connection only, then continue the fan-out.
- All other faults swallow: lookup failure, lazy-build failure,
  non-410 post failure, and delete failure after a 410 each
  produce exactly **one** generic log line per fault occurrence
  — `logger.warning("ws progress delivery failed")` on logger
  `buyer_api.progress`, with no ids, no `user_id`, no frame/
  message text, and no exception text interpolated — then
  execution continues (next connection, or return for
  lookup/build faults). `emit` never raises, never fails or
  blocks the turn/tool, and there are no retries, sleeps,
  threads, queues, or buffering anywhere in the sink.

### 14.6 Test acceptance (coder; fake-only, no AWS)

New apps suite `apps/buyer-api/tests/test_progress.py` plus a
root hardening mirror `tests/test_buyer_worker_progress_hardening.py`
following the `tests/test_buyer_worker_hardening.py` precedent
(mutmut collects root `tests/` only, so the mirror re-pins the
killing predicates with its own doubles and independent expected
literals — never importing expected copy from `buyer_api.progress`).
Additive edits to existing apps test files are allowed; no
existing assertion may be weakened. The coder pins, at minimum:

1. start/done/blocked frames for every §14.2 tool (paid trio +
   free trio), driven through the hook core/adapter mapping.
2. Exact pt-BR copy equality per tool+phase against the §14.2
   literals, plus the three generic-fallback strings for an
   unknown tool name (frame `tool` still the observed name).
3. Exact frame key set `{type, seq, task_id, tool, phase,
   message, ts}` and forbidden-content absence: with sentinel
   user text, tool-result content, token, email, `user_id`
   value, and amount strings planted in fake events/results/
   invocation extras, the serialized frame contains none of
   them and has no `user_id` key.
4. `seq` increments 1, 2, 3 across emitted frames of one task
   and resets to 1 for a fresh adapter/core (per turn); a
   skipped missing-id emit consumes no seq.
5. 410 → `delete_item` called for that connection only and the
   remaining connections still posted, in order — parametrized
   over all three §14.5 detection shapes (status_code attr,
   `GoneException` code, HTTPStatusCode 410).
6. Non-410 post failure swallowed: emit returns, the turn-level
   caller completes, exactly the generic log line (no sentinel/
   exception text), and later connections are still posted.
7. Delete failure after a 410 swallowed (generic line; fan-out
   continues); lookup (Query) failure swallowed (zero posts,
   generic line); lazy-build failure swallowed the same way.
8. Zero connections → zero post/delete calls and no failure log;
   with counting fake builders the management client is never
   constructed.
9. Env unset parametrized (endpoint missing/empty × table
   missing/empty): resolver returns the disabled no-op sink,
   emit does nothing, and zero boto3 client/resource
   construction occurs (counting fakes/patches prove it).
10. Endpoint normalization: no-scheme, `https://`, `http://`,
    trailing-slash, and padded values all build the management
    client with the single frozen `https://…/prod` endpoint_url.
11. Hook-core mapping with fake events (no Agent constructed;
    importing `strands.hooks` for the lazy adapter class is
    allowed, constructing `strands.Agent`/`BedrockModel` is
    not): normal Before → start; Before with truthy
    `cancel_tool` → single blocked frame, no start; After
    success → done; After with exception → blocked; After with
    `duration is None` → blocked; After whose result is a
    `blocked`-dict sentinel with exception `None` and duration
    set → done, sentinel absent from frame and logs; missing
    `task_id`/`user_id` on `invocation_state` → no frame.
12. `build_agent` wiring via the existing fake-Agent capture
    precedent (`test_agent.py` `_CapturingAgent`/`monkeypatch`
    on `strands.Agent`): with a sink, captured hooks are exactly
    [BudgetGuard, progress adapter] in that order; without,
    exactly [BudgetGuard] and the progress factory is never
    called.
13. Runner wiring: emitter set → fake `agent_factory` receives
    `progress=<the sink>` exactly; unset (`None`, and a
    duck-typed request lacking the attribute) → factory kwargs
    carry no `progress` key (byte-identical to pre-S5b).
14. Worker integration: the real `ChatTaskWorker` claimed path
    (fake stores/runner) puts the injected sink on the
    `TurnRequest`; core/adapter driven with the TASK record's
    `invocation_state` proves the sink is invoked with the TASK
    `user_id` (internal argument) and frame `task_id`; the sync
    path with emitter unset emits nothing (item 13 arm).
15. Import hygiene: importing `buyer_api.progress` (and worker/
    agent/turn_runner/main per existing suites) imports no
    `strands` and constructs no boto3 client/resource, proven
    with the existing fresh-import/counting precedents.
16. Regression: S3 worker suites (apps `test_worker.py` + root
    hardening) green and unchanged in behaviour; `features/**`
    zero-delta (frozen suite unaffected — sync path
    byte-unchanged, §14.8: no `.feature` edited, no ACC id
    proposed by this slice).

Gates: `./scripts/gates/check.sh` exit 0 (behavior + lint +
complexity CRAP < 10 + deps + duplication + mutation per
ADR 0005). **No live AWS, no live LLM, no real boto3 calls, no
`strands.Agent` construction in gates** — injected fake table/
management client/runner/agent-factory only. Copy literals,
phase branches, gone shapes, both-env-required, kwargs-only-
when-set, and hook order are explicit mutation targets.

### 14.7 Infra delta REPORT (coordinator follow-up; NOT S5b coder scope)

Verified against merged S5a (2026-12-14), reported for the MAIN
coordinator — **no stack edits in S5b, no deploy in this slice**:

- Worker env missing both vars: `buyer-lambda.ts`
  `functionEnvironment` (9 keys, shared by the API and worker
  Functions) contains neither `WS_API_ENDPOINT` nor
  `DYNAMODB_WS_CONNECTIONS_TABLE`. (Coordinator decision:
  worker-only env vs the shared 9-key map — S5b takes no side.)
- `buyerPaymentRole` missing DynamoDB grants on
  `ws-connections`: it needs `dynamodb:Query` on the table ARN
  **and** the `user_id-index` index ARN, plus
  `dynamodb:DeleteItem` on the table ARN. (The S5a
  `execute-api:ManageConnections` grant on the same role already
  exists and is sufficient for `postToConnection`; the
  connect/disconnect function roles' own Put/Delete grants do
  not cover the payment role.)
- `BuyerWsUrl` lives in `BuyerWsStack`
  (`{apiId}.execute-api.{region}.{urlSuffix}/prod`, no scheme),
  so wiring it (and the table name) into the worker env is a
  `main.ts` coordinator infra follow-up. Until then the
  production emitter no-ops safely (§14.5 degrade) and poll is
  the only progress truth.
- State merges route to the MAIN coordinator `ses_d94ba993`
  only. **NO deploy in S5b.**

### 14.8 Scope fence

Touch **only**: `apps/buyer-api/**` (`progress.py` new;
`worker.py`, `turn_runner.py`, `agent.py`; `hooks.py` seam only
if the coder documents necessity — expectation: zero diff,
BudgetGuard behaviour byte-unchanged either way; tests) +
`tests/` root mirrors (`test_buyer_worker_progress_hardening.py`
new) + this §14. Zero diff expected in `infra/**` — including
`infra/runtime/buyer-worker/app.py`: the delegating handler is
unchanged because composition needs no change (`handler` →
`buyer_api.worker._build_default_worker`, which resolves the
emitter; unset env disables it safely). No `apps/web`, no
seller-api, no `packages/**`, **no `features/**`** (zero-delta;
no new ACC ids proposed or frozen by S5b — any future Gherkin
delta needs its own human freeze), no `DONT-MODIFY` edit.
Explicit non-goals: terminal pointer frame (§14.1), frontend WS
client/ping/reconnect (S5c), `$default` semantics beyond the S5a
stub, heartbeat frames during long tool silence, Query
pagination, replay log, model-boundary frames.

### 14.9 Handoff

```
goal: S5b freeze — worker WS progress emitter (docs/plans/67-ws-streaming-research.md §14)
acceptance: §14.1-§14.6 pins verbatim (exact 7-key frame + forbidden content, §14.2 pt-BR copy literals, BudgetGuard-seam hook mapping, wiring seams, GSI/postToConnection delivery + 410 cleanup, fake-only test list); infra delta §14.7 reported not coded; draft pending human freeze, no .feature touched
diff: docs/plans/67-ws-streaming-research.md only (spec slice; no code, no features/**, no DONT-MODIFY)
gates: N/A (docs slice; coder gates are §14.6 — ./scripts/gates/check.sh exit 0, fake-only, no live AWS/LLM/boto3/strands-Agent)
loops: 0
pending: human freeze review of §14 draft → coder implements §14 exactly in apps/buyer-api/** + tests/ root mirror (zero infra diff) → MAIN coordinator ses_d94ba993 owns §14.7 env/grants wiring + merges + deploy; terminal pointer frame decided in S5c/follow-up
risks: live strands Before/After firing/cancel sequencing unverified offline (cancel_tool→blocked and duration-None→blocked pinned with fake events; first real-Agent firing order is post-deploy smoke, never a gate) · production emitter no-ops until §14.7 env/grants land (safe degrade; poll remains truth) · paid-executor blocked-result dicts emit done at the hook layer by the frozen never-inspect rule (outcome truth stays in poll) · one Query per frame, no pagination (per-user connections tab/device-scale by construction)
```

## 15. S5b outcome: worker WS progress emitter (2026-12-14)

> Executed 2026-12-14 on the S5b slice branch under the coordinator
> relay (merges route to the MAIN coordinator only; no deploy here).

**Delivered (per §14):**
- New `apps/buyer-api/src/buyer_api/progress.py`: strands-free `ProgressCore` + lazy
  strands adapter mirroring the `BudgetGuard` `create_*` pattern; `WsProgressEmitter`
  does one GSI `user_id`-index `Query` per frame → `postToConnection` fan-out,
  410→`DeleteItem` + continue, all other faults swallowed + single generic log
  `"ws progress delivery failed"`, fire-and-forget, no retries. Both env vars
  (`WS_API_ENDPOINT`, `DYNAMODB_WS_CONNECTIONS_TABLE`) required, else
  `DisabledProgressEmitter` no-op, zero boto3 construction (lazy on first emit).
- Wiring: trailing `TurnRequest.progress_emitter` default; `StrandsTurnRunner` passes
  `progress` kwarg only when set; `build_agent(progress=...)` appends adapter after
  `BudgetGuard` only when provided; `ChatTaskWorker` optional emitter +
  `_build_default_worker` lazy `resolve_progress_emitter(environ)`. Sync `/chat`
  unchanged (`main.py` zero-diff).
- Frame = exactly §14.1's 7 keys; no `user_id`/amounts/payloads; `event.result` never
  read; no terminal frame (deferred §14.1); pt-BR copy is §14.2 (referenced, not
  reprinted). Tests: new `apps/buyer-api/tests/test_progress.py` + root mirror
  `tests/test_buyer_worker_progress_hardening.py` (independent literals, §14.6 list).

**Sequence/loops:** specifier §14 freeze → coder (step-cap ×2 dispatches; substantively
complete, mechanical remainder closed by cleaner) → cleaner (lint 9 fixed, serialize
equivalent-restructure, mirror cache-reset fixture; 2 dispatches) → architect
PASS-with-notes (deps/contracts/§14/scope/reserved-words clean; 3 minor notes,
non-blocking) → hardener (1 killable survivor killed by mirror missing-duration pin;
8 true equivalents declared) → coder loop-back 1 (mutation: construction retirements —
module-level `_PROGRESS_DUMPS_KWARGS` unpack, direct attr access in adapter try,
`cancel_tool` omit-kwarg branch; wire-bytes identical) → QA PASS (8 independent
public-interface probes; frozen suite 80 passed/20 skipped/0 failed, zero features
delta). No cause hit the 2-loop cap — coder step-cap ×2 is a cap, not a gate failure.

**Gates (principal re-run verbatim):** `check.sh` exit 0 — PASS test/lint/complexity/
deps/duplication (0.72% < 0.8)/mutation (survived=0 unchecked=0; 6509 killed, 3
pre-existing timeouts uncounted).

**Infra delta STILL PENDING (§14.7; coordinator follow-up, zero infra diff here):**
worker env lacks `WS_API_ENDPOINT` + `DYNAMODB_WS_CONNECTIONS_TABLE`; `buyerPaymentRole`
lacks `dynamodb:Query`/`DeleteItem` on `ws-connections` (+GSI); `BuyerWsUrl`→worker-env
wiring is a `main.ts`/buyer-lambda follow-up owned by MAIN coordinator `ses_d94ba993`.
Until then production emitter no-ops safely, poll remains truth. NO deploy in this slice
(main deploys worker after merge + re-probe).

**Diff scope:** `apps/buyer-api` (`progress.py` new; agent/turn_runner/worker seams;
`test_progress.py` new) + `tests/test_buyer_worker_progress_hardening.py` + this plan
(§14+§15). Zero `infra/**`, `apps/web`, seller/packages, `features/**`, `hooks.py`/
`main.py`/`__init__.py`.

**Risks:** live strands firing/cancel ordering unverified offline (fake-event pins; first
real-Agent firing is post-deploy smoke, never a gate) · production delivery disabled
until §14.7 infra lands (safe degrade) · paid-executor blocked-result dicts emit `done`
at hook layer by frozen never-inspect rule (poll outcome stays truth) · one Query per
frame, no pagination (per-user connection scale) · duplication 0.72% vs 0.8 — watch next
slices.

### 15.1 Handoff

```
goal: Plan 67 §15 S5b outcome — worker WS progress emitter per frozen §14 (progress.py + wiring seams, sync /chat unchanged); docs-only append, no deploy
acceptance: §14.1–§14.6 verified (exact 7-key frame, §14.2 copy by reference, GSI Query/postToConnection + 410 cleanup, disabled-no-op env degrade); frozen features zero-delta (QA 80 passed/20 skipped/0 failed, no .feature touched, no ACC id proposed)
diff: apps/buyer-api (progress.py new; agent/turn_runner/worker seams; test_progress.py new) + tests/test_buyer_worker_progress_hardening.py + this plan §14+§15; zero infra/**, apps/web, seller/packages, features/**, hooks.py/main.py/__init__.py
gates: check.sh exit 0 — PASS test/lint/complexity/deps/duplication (0.72% < 0.8)/mutation (survived=0 unchecked=0; 6509 killed, 3 pre-existing timeouts uncounted), principal re-run verbatim
loops: coder step-cap ×2 (substantively complete, remainder closed by cleaner) + coder mutation loop-back 1; cleaner 2 dispatches; architect PASS-with-notes, hardener PASS, QA PASS; no cause hit the 2-loop escalation cap
pending: §14.7 infra follow-up owned by MAIN coordinator ses_d94ba993 (worker env WS_API_ENDPOINT + DYNAMODB_WS_CONNECTIONS_TABLE, buyerPaymentRole Query/DeleteItem on ws-connections + GSI, BuyerWsUrl→worker-env wiring in main.ts/buyer-lambda) → main merge + deploy + re-probe; until then emitter no-ops safely, poll is truth
risks: live strands firing/cancel ordering unverified offline (post-deploy smoke, never a gate) · production delivery disabled until §14.7 lands (safe degrade) · blocked-result dicts emit done by the never-inspect rule (poll stays truth) · one Query per frame, no pagination (per-user connection scale) · duplication margin 0.72% vs 0.8 — watch next slices
```

## 16. S5b infra wiring freeze: worker WS env + connections grants (2026-12-14, draft)

Status: **draft** for MAIN-coordinator merge sign-off. Coordinator-dispatched
micro-slice per §14.7 (peer request `amr_2766f54f20019577NfsC948w34`); docs
only, no code, **no deploy** (the MAIN coordinator redeploys after merge).
§14/§15 (S5b, PR #115 merged) precede this section; §16 follows them
without renumbering (sequential append; rebase resolution of the EOF
append conflict, loop-back 1 — both sides kept intact). Facts below are coordinator-verified
and cited, not re-derived: the S5b emitter (`apps/buyer-api/src/buyer_api/
progress.py`, PR #115) reads exactly `WS_API_ENDPOINT` +
`DYNAMODB_WS_CONNECTIONS_TABLE`, both required else `DisabledProgressEmitter`
no-op; its `_management_endpoint` strips scheme/padding/trailing `/` and
forces `https://` + rest; it queries `IndexName="user_id-index"` (user_id eq)
and `delete_item(Key={"connection_id": ...})` on Gone. Gate restated
(ADR 0005): frozen acceptance before coding; pinned gates are the only
truth; author ≠ reviewer (clean invocation, gate output only).

Decisions pinned (summary; rationale in §16.1–§16.2):

| # | Decision | Rejected |
|---|---|---|
| D1 | `wsStack: BuyerWsStack` is a **required** prop on `BuyerLambdaStackProps` | optional prop (silent disabled-emitter fallback) |
| D2 | New minimal public `wsUrl` on `BuyerWsStack`, single-sourcing the `BuyerWsUrl` composition (output consumes it too) | recomposing from `wsApi.apiId` in `buyer-lambda.ts`; `Fn::ImportValue` by guessed export name |
| D3 | `DYNAMODB_WS_CONNECTIONS_TABLE` on the worker is the literal `ws-connections` | `wsStack.connectionsTable.tableName` intrinsic |
| D4 | WS grants are explicit statements in `buyer-lambda.ts` via `Table.fromTableName` (task-ledger precedent); `kms.ts` untouched | `kms.ts` literals, unconditional or `allowLambdaSign`-gated |
| D5 | Synth pins are **additions** to `infra/test/lambda-stacks.test.ts` | new test file (duplicated App harness, split env truth) |

### 16.1 Env wiring: worker Function only (9-key API, 11-key worker)

Today `buyer-lambda.ts:118-129` builds one shared 9-key
`functionEnvironment` used by both Functions (`:146` API, `:166` worker).
Pinned split: the API Function keeps exactly those 9 keys; the worker
Function gets the same 9 **plus** exactly `WS_API_ENDPOINT` and
`DYNAMODB_WS_CONNECTIONS_TABLE` (11 keys). No other env key changes on
either function; reserved-key discipline unchanged.

- **D1 (required prop).** `BuyerLambdaStackProps` gains required
  `wsStack: BuyerWsStack`. Rationale: `BuyerLambdaStack` exists only
  inside `if (lambdaHosting)` in `main.ts:94-109`, co-gated with
  `BuyerWsStack` since S5a — there is no supported standalone mode
  without WS, and an optional prop would let a forgotten wiring compile
  into a silently disabled emitter (the emitter no-ops when either env
  is absent). Required matches the existing `cognitoStack`/`kmsStack`
  required props and forces every instantiation site to wire WS:
  `main.ts:99`, `infra/test/lambda-stacks.test.ts:37` and `:660`,
  `infra/test/cognito-invites.test.ts:34` (coder-verified sites, cited).
  In `main.ts`, `BuyerWsStack` is instantiated **before**
  `BuyerLambdaStack` (reversing today's `:99`-before-`:105` order) and
  passed as `wsStack`; both stay inside the `lambdaHosting` gate.
- **D2 (`wsUrl` single source).** `BuyerWsStack` gains
  `public readonly wsUrl: string`, assigned the exact existing
  composition `${wsApi.apiId}.execute-api.${region}.${urlSuffix}/prod`
  (`buyer-ws.ts:193-195`) — **no scheme**, which matches the emitter
  exactly (it re-adds `https://`). The `BuyerWsUrl` `CfnOutput` consumes
  `this.wsUrl` so the composition exists once. `buyer-lambda.ts` sets
  `WS_API_ENDPOINT: props.wsStack.wsUrl`; cross-stack consumption
  renders the `Fn::Join` importing the WsApi Ref export, value-identical
  to the `BuyerWsUrl` output composition (pinned §16.4 pin 3).
  **Correction (2026-12-14, loop-back 1):** the bare-`BuyerWsUrl`-
  `Fn::ImportValue` assumption was falsified at gated synth (EXIT 0,
  10 templates): worker `WS_API_ENDPOINT` renders
  `{"Fn::Join":["",[{"Fn::ImportValue":"BuyerWsStack:ExportsOutputRefWsApi88D84716259F97EF"},".execute-api.",{"Ref":"AWS::Region"},".",{"Ref":"AWS::URLSuffix"},"/prod"]]}`
  while the `BuyerWsUrl` output is the same `Fn::Join` with
  `{"Ref":"WsApi88D84716"}` in place of the ImportValue and **no**
  `Export.Name` (CDK auto-exported only the WsApi Ref token).
  Production code is **UNCHANGED** (D1–D4 stand; `wsUrl` single-source
  still prevents drift because any composition change renders in both
  templates and pin 3 compares them).
  Recomposed-in-`buyer-lambda` is rejected (duplicated composition,
  drift between output and env); importing by guessed export-name string
  is rejected (brittle, untyped). This is a **necessary-minimal
  deviation** from the peer touch list: today no public `wsUrl` exists
  (only `connectionsTable`/`wsApi`/`wsStage` + the output), so without
  it the only paths are recomposition or name-guessing. `buyer-ws.ts`
  change is limited to the property + output consuming it.
- **D3 (literal table name).** Worker's
  `DYNAMODB_WS_CONNECTIONS_TABLE: 'ws-connections'` is a plain literal,
  following the `task-ledger`/`user-settings` literal precedent in the
  same env map (`buyer-lambda.ts:121-122`). The literal is already
  pinned on both sides (`buyer-ws.ts:42` `tableName`, `buyer-ws.test.ts`
  table pin), so drift fails a synth test. No intrinsic, no new edge.

### 16.2 Grants on `buyerPaymentRole`: explicit statements in `buyer-lambda.ts`

Pinned: immediately alongside the task-ledger/user-settings grants
(`buyer-lambda.ts:63-72`), the coder adds
`dynamodb.Table.fromTableName(this, 'WsConnectionsTable', 'ws-connections')`
(creates **no** table resource in `BuyerLambdaStack` — the existing
zero-table pin must keep passing) and two explicit
`role.addToPolicy(new iam.PolicyStatement(...))` statements:

1. `actions: ['dynamodb:Query']`,
   `resources: [tableArn, `${tableArn}/index/user_id-index`]` — table
   ARN plus the **exact** index ARN only: no bare `*`, no
   `table/ws-connections/*`, no wildcard suffix on the index.
2. `actions: ['dynamodb:DeleteItem']`, `resources: [tableArn]` — table
   ARN only, no index resource.

No grant helper (`grantReadWriteData` etc.) for this table; no other new
DynamoDB action on `ws-connections` (no PutItem/GetItem/Scan/UpdateItem).
Statements render into the `KmsStack` role policy (shared-role precedent:
task-ledger grant, `buyer-ws.ts:180-191` ManageConnections) but their
resources are `fromTableName` literals.

**D4 rationale.** (a) Consumer-owned: only this stack's worker consumes
the table; the grant sits with its sibling grants in the same file,
exactly as Plan 59's ledger grant does. (b) Gating is inherent: the
stack is instantiated only under `LAMBDA_HOSTING==='1'`, so default
synth gains nothing — no flag logic needed. (c) `kms.ts` literals,
unconditional (S2/SQS precedent, `kms.ts:103-136`) are rejected: the
SQS unconditional rationale (`kms.ts:20-24` — the Fargate path needs its
grant even when Lambda stacks are absent) does **not** transfer; no
Fargate consumer of WS grants exists in this slice (Fargate buyer gets
no WS env, emitter stays disabled there — a future slice, not this one),
and unconditional statements would pollute the default-mode `KmsStack`
template with grants on a table the default synth does not create,
breaking the §16.4 default pin. `kms.ts` literals gated on
`allowLambdaSign` are also rejected: that flag denotes the Lambda
**trust principal** for key signing (`kms.ts:18,52-58`), not WS
authorization scope; the `fromTableName` path achieves identical
gating by stack existence with no `kms.ts` edit and no flag conflation.

### 16.3 Dependency direction (no cycle introduced)

Verified against `buyer-ws.ts`: `BuyerWsStack` props are
`{cognitoStack, kmsStack}` only; its template references Cognito env
imports (`:70-72`), its own table (`:85,91`), its own `wsApi` (`:184-188`,
rendered into the `KmsStack` template — the pre-existing, deployed-live
`KmsStack → BuyerWsStack` edge pinned at `buyer-ws.test.ts:382-414`), and
its own output tokens (`:193-195`, now via `wsUrl`). It never imports
`BuyerLambdaStack` or reads its outputs, and `kmsStack` is used only as
the role object for `addToPolicy` (rendered in `KmsStack`, not in the WS
template). New edges from this slice: `BuyerLambdaStack → BuyerWsStack`
**solely** via the `WS_API_ENDPOINT` (`BuyerWsUrl`) import. The table
env is a literal and the grants are `fromTableName` literals, so neither
adds a token edge (`KmsStack` gains no import from these statements).
Template graph stays acyclic: `BuyerLambda → {Kms, Cognito, Secrets,
SellerLambda, BuyerWs}`, `BuyerWs → Cognito`, `Kms → BuyerWs`
(pre-existing). Deploy order remains derivable; no cycle.

### 16.4 Synth acceptance: additions to `infra/test/lambda-stacks.test.ts`

**D5:** no new file. The env truth already lives there (9-key pin
`:129-141`, API test `:704`, worker test `:771`); a new file would
duplicate the whole App harness and split that truth. Coder updates:

- Top harness (`:37-42`) and standalone harness (`:660-665`): instantiate
  `BuyerWsStack` before `BuyerLambdaStack`, pass `wsStack`. The
  standalone App keeps its isolation property (no `BuyerApiStack` grant
  can leak in; `BuyerWsStack` contributes only ManageConnections to the
  role), so ws-connections grant pins there can only come from
  `buyer-lambda.ts`.
- `cognito-invites.test.ts:34`: mechanical `wsStack` pass only; no
  assertion changes (its exact Cognito action-set pin is unaffected).
- The `EXPECTED_BUYER_LAMBDA_ENV_KEYS` 9-key list and its comment are
  retained **for the API Function**; add `EXPECTED_BUYER_WORKER_ENV_KEYS`
  = the 9 + `DYNAMODB_WS_CONNECTIONS_TABLE` + `WS_API_ENDPOINT` (sorted).

Pins (all must kill their mutant):

1. API Function env keys exactly the 9; both WS keys explicitly absent.
2. Worker Function env keys exactly the 11.
3. Worker `WS_API_ENDPOINT` is exactly
   `Fn::Join ["", [Fn::ImportValue containing
   'BuyerWsStack:ExportsOutputRefWsApi', '.execute-api.',
   {Ref:'AWS::Region'}, '.', {Ref:'AWS::URLSuffix'}, '/prod']]` —
   value-identical to the `BuyerWsUrl` output composition in the
   `BuyerWsStack` template (same literal segments + same refs modulo
   ImportValue-vs-Ref on WsApi). Rationale: CDK decomposes composite
   cross-stack strings and exports the WsApi Ref (precedent: deployed
   ManageConnections grant pins exactly
   `BuyerWsStack:ExportsOutputRefWsApi...` at `buyer-ws.test.ts:401`);
   the output stays for coordinator/human reference, the env import is
   its cross-stack rendering, not a bare ImportValue of the output.
   The pin must also assert segment-for-segment equality between the
   env value and the `BuyerWsUrl` output so drift between them fails.
   Failed pin ≠ test edit: the pin still fails if segments change, a
   scheme is added, the apiId import disappears, or the stage literal
   changes.
4. Worker `DYNAMODB_WS_CONNECTIONS_TABLE === 'ws-connections'` (plain
   string, not an intrinsic object).
5. Grants, scoped to resources containing `ws-connections` in the
   `KmsStack` template (main harness **and** standalone App): exactly 2
   statements — one `dynamodb:Query` with exactly [table ARN, exact
   `.../index/user_id-index` ARN], one `dynamodb:DeleteItem` with
   exactly [table ARN]; action set on `ws-connections` resources exactly
   `{dynamodb:Query, dynamodb:DeleteItem}`; no bare `*`, no
   `ws-connections/*`, no wildcard suffix. (Global role actions beyond
   this scope — ledger/settings grants — are pinned by existing tests
   and unchanged.)
6. Existing shared-env pins updated accordingly: worker test renamed
   from "exact same 9-key set as the API function" to the 11-key pin;
   the dependency-scan pin (`:1206ff`) allowlists the single new
   `BuyerWsStack` import while still forbidding `SellerApiStack`/
   `BuyerApiStack` imports (scan stays non-vacuous).
7. Default mode where the harness can observe it: the flag-OFF
   `defaultKms` template (`:49-50`, `:1036ff`) contains no
   `ws-connections` — no WS statements, no Query/
   DeleteItem on the WS table (existing no-lambda-principal and
   unconditional-SQS pins unchanged). Template **count** is a
   `main.ts` property the stack-module harness cannot observe; it is
   pinned by the synth commands below instead.
8. `buyer-ws.test.ts`: no assertion change required — the existing
   `BuyerWsUrl` output pin (`:433-443`) now covers the composition via
   `wsUrl`. Coder must not weaken any existing pin in either file.

Synth commands (coder records output; both must exit 0):

```
npm test --prefix infra
./scripts/gates/check.sh
LAMBDA_HOSTING= CDK_OUTDIR=<dir-a> npm --prefix infra run synth   # default: exactly 7 *.template.json
LAMBDA_HOSTING=1 CDK_OUTDIR=<dir-b> npm --prefix infra run synth  # gated: exactly 10 *.template.json
```

### 16.5 Scope fence and gates

Touch list (exhaustive): `infra/src/stacks/buyer-lambda.ts`,
`infra/src/stacks/buyer-ws.ts` (`wsUrl` property + output only),
`infra/src/main.ts` (instantiation order + `wsStack` pass only),
`infra/test/lambda-stacks.test.ts`, `infra/test/cognito-invites.test.ts`
(mechanical pass only), and this Plan 67 §16 append. **Not touched:**
`infra/src/stacks/kms.ts`, `apps/**`, `features/**`, `packages/**`,
`infra/runtime/**`, `infra/package.json`, DONT-MODIFY. No deploy, no AWS
calls by the coder.

Gates: `npm test --prefix infra` green + `./scripts/gates/check.sh`
exit 0 + both synths above exit 0 with pinned counts (ADR 0005: gate
output is the truth; author ≠ reviewer). Before/after diff of gated
synth templates is limited to: worker Function env (+2 keys), the
`KmsStack` role policy (+2 `ws-connections` statements), the `BuyerWsUrl`
export the env import necessitates, and asset hash if any. Any other
diff (API env, routes, queues, trust principals, resource counts) fails
the slice.

### 16.6 Handoff

```
goal: S5b infra wiring freeze — worker WS env + connections grants (docs/plans/67-ws-streaming-research.md §16)
acceptance: synth pins §16.4 (infra/test/lambda-stacks.test.ts additions) + gates §16.5; decisions D1-D5 verbatim
diff: docs/plans/67-ws-streaming-research.md only (spec slice; no code, no features/**, no DONT-MODIFY)
gates: N/A (docs slice; coder gates are §16.4-§16.5)
loops: 1 (pin-3 mechanism falsified at gated synth; production unchanged, pin amended to value-identical rendered form)
pending: MAIN-coordinator merge sign-off of this §16 draft → coder implements §16 exactly in infra/** (buyer-lambda.ts + buyer-ws.ts wsUrl + main.ts order/pass + lambda-stacks/cognito-invites tests); MAIN redeploys gated stacks after merge — no deploy in this slice
risks: CDK decomposes the wsUrl composite cross-stack string to the WsApi Ref export Fn::Join (pin 3 as corrected loop-back 1); pin 3 compares env segments segment-for-segment to the BuyerWsUrl output, failed pin ≠ test edit · Fargate buyer keeps emitter Disabled (no WS env/grants there; future slice if wanted) · §16 must land after §15 at merge without renumbering
verdict: required wsStack prop + single-sourced wsUrl (worker-only 11-key env, literal table name) + fromTableName explicit Query/DeleteItem grants in buyer-lambda.ts (kms.ts untouched, default synth unchanged) — sole new edge BuyerLambda→BuyerWs via the WsApi-Ref Fn::Join value-identical to BuyerWsUrl, no cycle
```

## 17. S5c outcome: frontend WS progress consumption (2026-12-15)

> Executed on branch `slice/async-s5c-ws-client` (TDD; loop-back
> 1/2 after a tests-only first invocation hit its step cap). Scope
> fence honored: `apps/web/**` + this section + Plan 63 §22 only.
> No backend/infra/features changes, no new dependencies (native
> `WebSocket`), no commit/push/PR/deploy by the slice.

**Landed:** `lib/chatProgressWs.ts` — singleton-per-session manager
(`createChatProgressManager`, injectable `WebSocketLike` factory for
tests): silent no-op when `VITE_WS_URL` is unset; token resolved
fresh per attempt through the caller's resolver (App's
refresh-then-held-fallback); `?token=` query auth (§13.2) built by
`buildWsUrl` (scheme-less deployed `BuyerWsUrl` gains `wss://`);
strict pure `parseProgressFrame` (§14.1); active-task filter +
per-task seq dedup; epoch generation guard on `close()`; reconnect
budget frozen as: set on scheduling, cleared on successful
`onopen`, never rescheduled on a before-open failure (one reconnect
per post-open disconnect episode, then poll-only); no `console.*`
anywhere and no storage access in the module, so no token or
token-bearing URL is ever logged or persisted. Config: `wsUrl`
resolved from `VITE_WS_URL` in `app-config.ts` (runtime wins,
build-env fallback; `configured` unchanged), `VITE_WS_URL: ""` in
`public/config.js` and `.env.example`, and
`wss://*.execute-api.us-east-1.amazonaws.com` added to the
production CSP `connect-src` (pin updated in lockstep).
`types.ts` gains `WsProgressPhase`/`WsProgressFrame`. App wiring
(composition root only; ChatPanel untouched, existing
`thinkingStatusText` seam reused): manager created once via lazy
ref init; `onProgress` writes `frame.message` verbatim into
`thinkingText` only when it matches the in-flight task ref;
`ensureConnected()` on entering the authenticated shell and after
each 202 (task id known); socket closed on sign-out/session-expired
(both funnel through `clearSession`), on new conversation, and on
unmount; thinking text cleared at turn start and at every terminal
poll kind, in the catch path, and in `finally` — it never outlives
the turn. Poll and its classification are byte-untouched.

**Explicit non-goals:** no token-delta streaming (flagged in
Plan 63 §22 for a future human gate); frames never carry or decide
the outcome (poll is terminal truth, Q12); a WS failure of any kind
is invisible to the user (silent degrade to poll-only, no banner,
no failed turn).

**Evidence (actual run, this branch):** targeted lib suites green
first (`chatProgressWs` 40 tests, `app-config` 7, CSP 6,
`chatPolling` 18); `App.test.tsx` 56/56 passed (7 new S5c pins:
authenticated ensureConnected, in-flight frame renders verbatim,
foreign-task frame ignored, zero-frames completion, terminal poll
clears thinking text, poll-401 closes socket, sign-out closes
socket; the previously suspected traces-test pollution did not
reproduce post-wiring). Full web suite: **20 files, 346 tests —
345 passed, 1 failed**. The single failure is PRE-EXISTING on
`origin/main` HEAD and outside this slice's fence:
`tokens.test.ts` anti-drift ("zero raw hex") against
`presentation/slides/assets/deck.css`, which already contains raw
hex literals at HEAD (verified against the HEAD blob; file
untouched here). Typecheck exit 0; build exit 0 (only the
pre-existing >500 kB chunk warning; the `npm ci` esbuild
install-script note did not affect the build). Bundle grep:
test sentinel absent from `dist/assets/*.js`; the sole `token=`
occurrence is the code's own `?token=${encodeURIComponent(...)}`
construction. Built `dist/index.html` CSP carries the new
`wss://*.execute-api...` connect-src source.

**Handoff risks:** deploy MUST write the real `BuyerWsUrl` value
into runtime `config.js` as `VITE_WS_URL` or WS stays silently
disabled (poll-only, by design — no error surfaces); the token
rides the WS URL query string per the S5a freeze (§13.2), so WS
access logs at the API layer may contain it — accepted by the
freeze, revisit only with a plan change; the pre-existing
`tokens.test.ts` deck.css failure needs its own owner/slice
(presentation tree, outside S5c fence). Principal/QA may amend
this section.
