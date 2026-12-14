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
