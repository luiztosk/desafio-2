# 61 — Haiku 4.5 `<function_calls>` leak: root-cause research (issue #70)

> **Status: RESEARCH COMPLETE 2026-12-13 — read-only investigation. No
> code changes, no model calls, no AWS spend.** This document is the
> deliverable; it authorizes nothing by itself. A fix slice follows only
> after the human freezes acceptance in response to the issue #70
> comment (human workflow: comment before any fix slice).
> Authority: ADR 0005 (pinned gates are the only truth; frozen human
> acceptance before coding), Plan 51 §1.3/§2 (agent wiring as believed;
> corrected by §2 here), Plan 24 §7 (live Strands behavior unverified
> offline — the gap this bug lived in).
> Provenance: `gauntlet_main`, research-only slice 2026-12-13, branch
> `docs/haiku-toolcall-research`; issue:
> https://github.com/luiztosk/desafio-2/issues/70

**Headline root cause (one line): the deployed agent sends Bedrock no
tools at all — every buyer tool is a plain undecorated Python callable,
and Strands 1.69.0 silently drops plain callables at registration, so
the `Converse` request contains no `toolConfig`, the model imitates its
pretraining tool-call XML as plain text (inventing tool names), and
nothing ever executes.** Proven offline in this worktree (§2) — no
model call was needed or made.

## 1. Symptom (issue #70, reproduced live 2026-12-13)

Deployed buyer chat intermittently returns raw tool-call XML as visible
assistant text, e.g. two consecutive blocks
`<function_calls><invoke name="get_checkout_context">…` and
`<function_calls><invoke name="search_products"><parameter
name="query">fone de ouvido</parameter></invoke></function_calls>`,
with `status=completed`, `commits=[]`, and English markup inside a
pt-BR conversation. Coordinator reproduction and human task
`3bf4b378-706a-4606-8718-4fcd7d4e37c0` show the identical pattern.

Two details in that sample are diagnostic before any code reading:

- `search_products` is **not a tool this codebase offers** (the offered
  set is `get_checkout_context`, `commit_order`, `clear_product_lock`
  plus the three paid tools — `apps/buyer-api/src/buyer_api/agent.py:79-84`,
  `packages/shared-python/src/shared_python/profiles.py:11-17`). A model
  copying tool schemas cannot invent that name; a model imitating a
  training format can.
- Two invokes serialized into one text turn is transcript imitation,
  not a structured `tool_use` response (which arrives as typed content
  blocks and stops the turn for execution).

## 2. Root cause, proven offline (no model call)

### 2.1 What the current code hands Strands

- `build_agent` passes a bare model-ID string and plain callables:
  `Agent(model=model, tools=[get_checkout_context, commit_order,
  clear_product_lock, *resolved], system_prompt=SYSTEM_PROMPT, …)`
  (`agent.py:58,77-93`). The repo never constructs `BedrockModel`
  explicitly and pins no `temperature`/`top_p` (Plan 51 §1.3, re-verified
  by grep over `apps/buyer-api/src` and `benchmarks/`).
- The free trio in `tools.py:27,51,67` are **plain functions** — no
  `@strands.tool` decorator, no `strands` import in the module (by
  design, Plan 23 D7 lazy import). Their first parameter is
  `tool_context` (the Strands-injected context name — see §6 F1).
- The paid tools are **bound methods** of `PaidTools`
  (`tools.py:89-111`), injected by the composition root
  (`infra/runtime/buyer-api/app.py:69-80`, `StrandsTurnRunner(tools_factory=_tools_factory)`).
  Bound methods are also plain callables to Strands.

### 2.2 What Strands 1.69.0 (pinned) does with plain callables

Empirical check in this worktree (`.venv`, `strands-agents 1.69.0` per
`apps/buyer-api/pyproject.toml:8` and `uv.lock`), constructing the real
`Agent` exactly as `build_agent` does and inspecting the registry and
the offline `format_request` output — **construction only, zero network**:

```
WARNING:strands.tools.registry:tool=<<function get_checkout_context …>> | unrecognized tool specification
WARNING:strands.tools.registry:tool=<<function commit_order …>> | unrecognized tool specification
WARNING:strands.tools.registry:tool=<<function clear_product_lock …>> | unrecognized tool specification
registry keys: []
tool specs: []
request keys: ['modelId', 'messages', 'system', 'inferenceConfig']
has toolConfig: False
inferenceConfig: {"maxTokens": 64000}
```

The bound-method paid trio fails identically
(`tool=<<bound method PaidTools.aggregator_coupons …>> | unrecognized
tool specification`, registry `[]`). A `@tool`-decorated control
function in the same harness registers normally and its
`format_request` **does** carry `toolConfig` with
`toolChoice: {"auto": {}}` — so the drop is specific to undecorated
callables, not to this model or request shape.

Mechanism in the pinned SDK: `ToolRegistry.process_tools` has no
plain-callable case (accepted forms are module/path strings, dicts,
modules, `AgentTool` instances — i.e. `@tool`-decorated — tool
providers, and agent instances; `strands/tools/registry.py` docstring
and cases); anything else logs
`tool=<%s> | unrecognized tool specification` (`registry.py:156`) and
is skipped. `BedrockModel.format_request` then omits `toolConfig`
entirely when `tool_specs` is empty (`strands/models/bedrock.py`
`format_request`: `toolConfig` is emitted only `if tool_specs`).
**The deployed `Converse` request therefore contains no tools and no
tool-use preamble** — Plan 51's 496-token preamble term (§2.3 there)
describes the intended shape, not the wire shape today.

### 2.3 Why the failure looks exactly like the symptom

- **XML leak:** with no `toolConfig`, Bedrock is in plain-text mode.
  Claude's tool calls in pretraining are serialized in exactly this
  `<function_calls><invoke name=…>` markup; the API harness normally
  translates that into structured `tool_use`/`toolUse` blocks. Given
  no tools to translate against, the model emits the markup as text
  and keeps generating (multiple fake invokes in one turn).
- **Invented names / English fragments:** imitation is unconstrained
  by any schema (hence `search_products`), and the markup vocabulary
  is English regardless of conversation language.
- **`commits=[]`:** `commit_order` is the only writer of
  `product_id`/`locked_store`/`coupon_code` in `agent.state`
  (`tools.py:58-61`), and `_commits_from_agent_state`
  (`turn_runner.py:79-96`) reads exactly that state. A tool that is
  never registered can never execute, so commits are empty **by
  construction**, not by model choice.
- **Intermittency:** tool absence is constant; only the surface varies
  with sampling (no temperature is pinned — the offline request carries
  only `maxTokens: 64000` from Strands' model-info limits,
  `model_info.json` `claude-haiku-4-5`). Sometimes the model answers in
  plain text, sometimes it imitates XML invokes; both modes have zero
  tools available. Phrasing-sensitive XML episodes are consistent with
  this.
- **Why gates missed it:** production-adjacent tests inject fakes —
  `StrandsTurnRunner` is exercised "solely with a fake `agent_factory`;
  they never call it with a real agent" and live behavior is explicitly
  "unverified offline" (`turn_runner.py:100-107`). No gate asserts the
  registry is non-empty or that `format_request` carries `toolConfig`.
  The warning is a log line, not an error, so construction "succeeds".

### 2.4 Upstream corroboration

- Strands issue #1286 (`<function_calls>` span in streamed text,
  closed): a maintainer's trace analysis shows all events carry one
  `event_loop_cycle_id` (no tool execution cycle), the literal
  `<function_calls>` appears **nowhere in the SDK**, and once a model
  puts protocol text in a text block the SDK passes it through
  verbatim — there is no text-tool-call parser and no config that
  suppresses it. Whether the model emits text-form calls is
  provider/model-side. https://github.com/strands-agents/harness-sdk/issues/1286
- Strands issue #3882 (open): Llama/Qwen on Bedrock Converse emit raw
  text tool calls; "Strands never executes the tool in either case" —
  same SDK pass-through, different models.
  https://github.com/strands-agents/harness-sdk/issues/3882
- Bedrock client-side tool-use docs: the model only requests tools
  that are supplied in `toolConfig`; `toolChoice: auto` is the
  default, and unsupported `any`/`tool` settings fail loudly with
  `ValidationException` (never silent text fallback) — i.e. with a
  correct `toolConfig`, a forced-choice problem would error visibly,
  not leak XML. https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use-client-side.html
- Anthropic tool-use docs: Haiku 4.5 carries a 496-token tool-use
  system preamble under `tool_choice=auto` (588 under forced choices),
  i.e. forced choice is a supported mode for this model on the Messages
  API; Strands' `model_info.json` entry for `claude-haiku-4-5` likewise
  carries no `forcedToolChoice: false` restriction.
  https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview
  (Plan 51 §2.2/§2.3 already recorded the preamble figures.)

## 3. Desafio-1 precedent (primary prior art)

Repo `luiztosk/scholarship-fde-agentic-payments-challenges`, branch
`fellow/luiz-henrique-desafio-1`, path `Desafio-1/luiz-henrique/`.
Human recall ("had to change chat format to accommodate Haiku 4.5")
maps to commit **`ed4bc99` (2026-11-17) "fix(agent): ground purchase
IDs and simplify checkout prompt"**, whose `agent/index.ts` diff is the
format change. Honest negative: `git log -S "function_calls"` over the
full D1 history returns **nothing** — D1 never documented the literal
leak string; what it changed is the chat/tool format bundle below.
Quote of the remedy-relevant hunks (`agent/index.ts`):

```diff
-    model: new BedrockModel({ modelId: MODEL_ID, region: REGION }),
+      model: new BedrockModel({
+        modelId: MODEL_ID,
+        region: REGION,
+        temperature: 0,
+      }),
```

```diff
+function toConversation(
+  messages: unknown,
+): Array<{ role: 'user' | 'assistant'; content: Array<{ text: string }> }> {
+  …
+    out.push({ role, content: [{ text }] });
```

i.e. the runtime stopped flattening history into one prompt string and
passed **structured Converse messages**
(`[{role, content: [{text}]}]`) to `agent.stream(...)`, with
`stripFabricatedTurns` cutting model-fabricated `user:`/`assistant:`
transcript continuations, deterministic guards/fallbacks, and a system
prompt that added an explicit flow, "Uma ferramenta por vez" (one tool
at a time) and "Nunca escreva \"user:\" ou \"assistant:\"". Tools there
were explicit `new ZodTool({name, description, inputSchema, callback})`
objects (`@strands-agents/sdk ^1.0.0`, `agent/package.json`) — always
registered `AgentTool` instances, never plain callables. D1's own
status doc records the working end state: same model ID
(`us.anthropic.claude-haiku-4-5-20251001-v1:0`), `temperature: 0`,
deployed runtime verified (`docs/MODELO-BEDROCK-TOOLS.md` §1, branch
`fellow/luiz-henrique-desafio-1`).

Item-by-item D1-working vs D2-current diff (§5 expands):

| Aspect | Desafio-1 (TS, working) | Desafio-2 (Python, broken) |
|---|---|---|
| Tool registration | explicit `ZodTool` objects | plain functions / bound methods → **dropped** |
| Model construction | `new BedrockModel({modelId, region, temperature: 0})` | bare string, no params |
| Message format | structured `[{role, content:[{text}]}]` history | single string, fresh agent per turn |
| Reply hygiene | `stripFabricatedTurns` + purchase/registration guards | none — raw `str(result)` (`turn_runner.py:72-76`) |
| System prompt | pt-BR, explicit flow, one-tool rule | short English, names tools that are absent |

## 4. Config audit (current code, this worktree)

| Item | Current | Evidence |
|---|---|---|
| Model | `us.anthropic.claude-haiku-4-5-20251001-v1:0` (default param + `.env.example` `STRANDS_MODEL`) | `agent.py:58`; CRIS id itself is not implicated — same id worked in D1 |
| Model params | none: no `temperature`/`top_p`/`max_tokens`; bare string via `Agent(model=…)` | `agent.py:77-93`; offline request = only `maxTokens: 64000` |
| `tool_choice` | not set by repo; Strands would send `{"auto": {}}` **iff** specs existed | `bedrock.py format_request` (control check §2.2) |
| Tool specs | **none reach Bedrock** — registry empty for all 6 tools | §2.2 offline proof |
| Tool bodies | designed for Strands injection (`tool_context.agent/invocation_state`); shapes are `@tool`-compatible | `tools.py:27-73`; Strands 1.69 `ToolContext(agent, invocation_state, …)` (`strands/types/tools.py:185`) |
| Paid-tool signatures | `(task_id, tool_use_id, inp)` — `task_id`/`tool_use_id` are server-side values that must **not** become model-facing parameters | `tools.py:89-111` (fix-slice design constraint, §6 F1) |
| System prompt | English, 11 lines; instructs using tools by name (`Read them via get_checkout_context`, `calling commit_order once, last`) but no tools are offered; no language rule, no flow sequence | `packages/shared-python/src/shared_python/prompts.py:1-11` |
| Invocation shape | fresh `Agent` per turn; `agent(message_string, invocation_state=…)`; no history | `turn_runner.py:142-154` |
| Prompt caching | none configured (Plan 51 §1.3) — irrelevant to this bug; preamble absence is a symptom, not a cause | grep-verified in Plan 51 |

## 5. Repro analysis (why each symptom follows)

Covered in §2.3; summary mapping: XML text = untethered imitation
(no `toolConfig`); invented `search_products` = imitation without
schema; English markup = training-format vocabulary; `commits=[]` =
`commit_order` unreachable; intermittency = sampling variance over a
constant absence (unpinned temperature), so "sometimes works" turns
are turns where the model chose plain-text answering — tools execute
in **no** mode today, including the non-leaking ones. This also means
benchmark/live LLM claims in prior plans were never exercised against
real tool specs; Plan 51's cost model remains valid as an estimate of
the intended shape once F1 lands.

## 6. Recommended fix options, ranked

Each option: change, risk, verification. F1 is the root-cause fix;
F2/F3 are hardening that only make sense with it. **Do not ship F4
alone** (see its note).

- **F1 — Register the tools (root cause).** Decorate the free trio with
  Strands' `@tool` (the `tool_context` parameter name is the SDK's
  injected-context convention in 1.69 — excluded from the generated
  schema, supplied at call time; verify for `commit_order`'s
  `OrderCommit` pydantic parameter). For paid tools, expose
  model-facing `@tool` wrappers whose schemas contain only the
  business input (`inp` fields); source `task_id`/`tool_use_id` from
  invocation state / tool context server-side, never from model
  parameters (today's `(task_id, tool_use_id, inp)` signature must not
  leak into the schema). Keep `PaidCallExecutor` flow unchanged.
  - *Risk:* schema generation for pydantic/dataclass inputs; the
    `BudgetGuard` hook and ledger reservations will fire on real tool
    events for the first time — hook wiring (`hooks.py`) must be
    re-verified, not assumed. Registration failures must become loud
    (assert non-empty registry at construction in tests).
  - *Verification:* offline gate test — registry contains exactly the
    profile's tool names; `format_request` snapshot carries
    `toolConfig` with those specs and `toolChoice auto`; mocked-model
    loop test (Strands `MockedModelProvider` pattern, cf. upstream
    #1286 analysis) executes `commit_order` and yields a commit with
    **no** `<function_calls>` in text. Then Plan 51 G1 smoke
    (2 case-runs ≈ US$0.01, human-authorized) as the live check.
- **F2 — D1 hardening bundle.** Explicit
  `BedrockModel(model_id=…, temperature=0)` (region from env) instead
  of a bare string, and structured conversation messages (history as
  `[{role, content:[{text}]}]`) instead of a single string if/when
  history is passed. Mirrors the D1 `ed4bc99` remedy.
  - *Risk:* low; temperature 0 changes sampling only.
  - *Verification:* offline `format_request` shows `temperature: 0`;
    G1 smoke.
- **F3 — Reply-hygiene guard (defense in depth).** Detect
  `<function_calls>`/fabricated-turn markers in outcome text, strip to
  a visible fallback (D1 `stripFabricatedTurns` analogue), never
  surface raw XML.
  - *Risk:* masks residual model-side text-call emission if treated
    as the fix; keep only as a safety net after F1, with the guard
    firing counted/logged.
  - *Verification:* unit tests with canned XML text outcomes.
- **F4 — Prompt/temperature only — NOT sufficient alone.** Rewriting
  the system prompt ("never emit XML, call tools instead") or pinning
  temperature cannot create tools that are not in the request; it can
  only change how often the absence is visible. Explicitly rejected as
  the sole fix.
- **F5 — Change provider/API path (e.g. Anthropic Messages API or raw
  Converse).** No evidence it is needed: Bedrock Converse with a real
  `toolConfig` is the supported path (AWS docs §2.4) and is what D1 ran
  successfully on the same model. Revisit only if F1 fails its live
  smoke.

**Recommended slice:** F1 (+F2 same slice if acceptance stays small),
with frozen acceptance proposed for human freeze: (a) construction
asserts the 6 profile tool names registered; (b) offline
`format_request` toolConfig snapshot; (c) mocked-loop commit executes;
(d) no `<function_calls>` in any outcome text; then gates, then G1
smoke. F3 as a follow-up slice.

## 7. What this research did not do (scope honesty)

- **No model calls, no AWS calls, no AWS spend, no code changes.**
  The §2.2 proof is local construction + `format_request` inspection
  against the pinned SDK in `.venv`.
- Live behavior of decorated tools (context injection for
  `commit_order`, hook firing, paid-tool wrapper design) is **not**
  verified — that is the fix slice's test burden (F1 verification).
- D1 contains no literal `<function_calls>` documentation (`git log -S`
  empty); the precedent claim is the format-change bundle in `ed4bc99`,
  quoted in §3 — not a claimed identical symptom write-up.
- Strands issue #6236 (Haiku **5.5** forced-choice table error) is
  cited only for model-info mechanics; it does not concern Haiku 4.5
  behavior. https://github.com/strands-agents/harness-sdk/issues/6236

## 8. Sources (accessed 2026-12-13)

- Issue #70: https://github.com/luiztosk/desafio-2/issues/70
- Desafio-1 repo/branch/path above; commit `ed4bc99`
  "fix(agent): ground purchase IDs and simplify checkout prompt"
  (agent `BedrockModel{temperature: 0}`, `toConversation` structured
  messages, `stripFabricatedTurns`); `docs/MODELO-BEDROCK-TOOLS.md` §1;
  `agent/package.json` (`@strands-agents/sdk ^1.0.0`, `ZodTool` usage in
  `agent/index.ts`).
- Strands harness-sdk issues #1286 (text-form `<function_calls>`
  pass-through; no SDK parser), #3882 (raw-text tool calls never
  execute), #6236 (Haiku 5.5 forced-choice table — mechanics only).
- Bedrock client-side tool use:
  https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use-client-side.html
- Anthropic tool use overview (Haiku 4.5 preamble 496 auto / 588 forced):
  https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview
- Pinned local SDK (offline evidence): `strands-agents 1.69.0` —
  `strands/tools/registry.py:156` (unrecognized-specification drop),
  `strands/models/bedrock.py` `format_request` (toolConfig only if
  specs), `strands/models/model_info.json` (`claude-haiku-4-5`),
  `strands/types/tools.py:185` (`ToolContext`).
- Code anchors (this worktree, 2026-12-13):
  `apps/buyer-api/src/buyer_api/{agent,tools,turn_runner}.py`,
  `packages/shared-python/src/shared_python/{prompts,profiles}.py`,
  `infra/runtime/buyer-api/app.py`, `apps/buyer-api/pyproject.toml`,
  `docs/plans/51-benchmark-cost-estimate.md` §1.3/§2.2/§2.3.

## 9. Handoff

```
goal: research-only root-cause investigation for issue #70 (Haiku 4.5 <function_calls> leak) + Desafio-1 precedent + ranked fix options (docs/plans/61-haiku-toolcall-leak.md)
acceptance: none bound (ADR 0005 item 3 — QA verdict is human review of this doc + the issue #70 comment; fix slice needs its own frozen acceptance)
diff: docs/plans/61-haiku-toolcall-leak.md only (research-only; no code, no model calls, no AWS calls)
gates: N/A (research slice; verification = offline Agent construction + format_request inspection against pinned strands-agents 1.69.0, dated 2026-12-13)
loops: 0
pending: human freezes fix acceptance (proposed §6: registry/toolConfig/mocked-loop/no-XML gates) → F1 (+F2) fix slice → gates → Plan 51 G1 smoke (~US$0.01, human-authorized); F3 guard as follow-up safety net
risks: BudgetGuard hook + paid-tool wrappers have never fired live (F1 must re-verify, §6); temperature/history hardening (F2) unproven until smoke; prompt-only F4 explicitly insufficient alone
headline: root cause is undecorated plain-callable tools silently dropped by Strands 1.69 — zero tools in the Converse request; D1 remedy = explicit ZodTool registration + BedrockModel temperature 0 + structured messages (ed4bc99); recommended fix = F1 @tool registration with model-facing schemas only, verified offline then G1 smoke
```

## 10. Fix-slice outcome — F1+F2 implemented (2026-12-13, branch `slice/haiku-tool-registration`)

Human freeze (coordinator brief, 2026-12-13): F1+F2 only, frozen slice
acceptance REG-01..07 (§9 pending item, narrowed per §6: structured-history
half of F2 is a no-op — no history is passed today, `TurnRequest.message`
is a single string). Gauntlet sequence run with clean-context roles:
specifier -> coder -> cleaner -> architect (report-only) -> hardender ->
QA. **QA verdict: BOUNCE on REG-07 only** (see gates below); REG-01..06 PASS.

Implementation (touches only `apps/buyer-api/**`, `tests/test_buyer_hardening.py`
mirror, `benchmarks/tests/test_run.py` harness pins; seller/packages/web/
infra/features untouched — `git diff HEAD` on those paths is 0 lines):

- `buyer_api/tools.py`: plain free functions and `PaidTools` internal
  `(task_id, tool_use_id, inp)` API unchanged in signature/behavior (direct
  callers: driver, benchmarks, evaluator). New lazy helpers (strands imported
  only inside functions — Plan 23 D7 preserved, `import buyer_api` stays
  strands-free): `free_model_tools()` applies `@tool(context=True)` to the
  free trio; `PaidTools.model_tools()` returns `@tool(context=True)` closures
  exposing only business inputs (`aggregator_coupons(product_id, limit)`,
  `store_applicable_coupons(store, cart, customer_profile)`,
  `shipping_quotes(store, postal_code, cart)`), sourcing `task_id` from
  `tool_context.invocation_state` and `tool_use_id` from
  `tool_context.tool_use["toolUseId"]` server-side. One widening: plain
  `commit_order` coerces a dict `commit` to `OrderCommit` at entry, because
  the Strands loop delivers pydantic `model_dump()` dicts (probe-proven;
  direct `OrderCommit` callers unaffected).
- `buyer_api/agent.py`: `_resolve_profile_tools` semantics unchanged; bound
  `PaidTools` methods in the resolved profile are translated to that
  owner's `model_tools()` wrappers (cached per owner per call), all other
  entries pass through unchanged; tools = `[*free_model_tools(), *translated]`.
  String model -> `BedrockModel(model_id=model, temperature=0)` (lazy import,
  default id `us.anthropic.claude-haiku-4-5-20251001-v1:0` unchanged,
  maxTokens untouched); non-string model instances pass through.
- Tests: new `apps/buyer-api/tests/test_tool_registration.py` (37 tests)
  offline proofs — registry == exactly the 6 names under profile `all`
  (per-tool parametrized pins, REG-01/05), `public_only` == trio only,
  `format_request` snapshot (toolConfig names in order, `toolChoice auto`,
  `temperature 0`, maxTokens present, REG-02), schema-leak pins (no
  `task_id`/`tool_use_id`/`inp`/`tool_context`; business fields present,
  REG-03), mocked-model loop executing `commit_order` end-to-end via
  scripted Bedrock-style events (REG-04), text-only `<function_calls>` fake
  executing nothing with registry still == 6 (REG-06), plus wrapper
  delegation/defaults, cache/passthrough, and model-branch pins
  (hardender-added). Existing construction-pin tests updated only where the
  pinned shape legitimately changed (Agent-bound tools are now `AgentTool`
  wrappers; string model is now `BedrockModel`): `test_agent.py`,
  `test_ledger_composition.py`, hardening mirror, benchmarks harness pins
  (identity -> names/order; inventory assertions unchanged).

Offline proof evidence (zero network/AWS/model calls): registration suite
37 passed; `test_tools`+`test_turn_runner` 14 passed; builder/profile
subsets in `test_agent`/`benchmarks`/`test_buyer_hardening` all passing.
Cleaner: dead `FREE_TRIO` constants/imports removed, stale docstring fixed,
hardening name-comprehension factored to one helper (behavior-preserving;
lint PASS after). Architect: PASS in dependency scope (deps gate PASS,
4 contracts kept; lazy-strands isolation subprocess-verified; retained risk:
a bound `PaidTools` method whose name is absent from `model_tools()` raises
`KeyError` before construction — fail-fast with today's 3 profiles).

Gates (principal-run `./scripts/gates/check.sh` on the final tree, exit 1):

```
FAIL test       (225 failed, 1769 passed, 20 skipped)
PASS lint
PASS complexity
PASS deps
PASS duplication
FAIL mutation   (stats collection aborted by a pre-existing failing test)
```

REG-07 (check.sh exit 0) therefore FAILS strictly as written, but QA
attribution — verified by principal stash-baseline on unmodified HEAD
`e7f9c1e` — assigns every remaining failure to the pre-existing
seller/sim-data catalog-shape drift (Plan 60 per-store pricing:
`prices_by_store` vs seller `price_brl`/`stores` reads, `KeyError` at
`seller_api/main.py:277/309`; benchmarks price pins 205.15 vs 180.29),
not to this diff: at HEAD, lint PASS + ledger-identity PASS (both
slice-caused items, since fixed), while paid-shipping, seller-dynamo and
benchmark price-pin tests FAIL identically. Mutation gate is unproven
until that baseline is fixed (stats abort); buyer_api is in mutmut scope
(`src/buyer_api` in `[tool.mutmut]`), and hardender verified REG-05 pins
by inspection + leak/coercion probes.

Disposition (coordinator, option A — human freeze F1+F2 recorded
2026-12-13): scoped-green sequential delivery per S1/S2 precedent.
Branch rebased onto `origin/main` @ `1608049` (incl. S2 PR #76, clean
pop, no conflicts). Rebased gates: test FAIL 9 failed / 1994 passed /
20 skipped; lint PASS; complexity PASS; deps PASS; duplication PASS;
mutation FAIL (stats abort — full mutation PASS not claimed; touched-line
mutant evidence is the hardender pin table above). The 9 reds are exactly
the S3-owned buyer/evaluator/benchmark price legs:
`test_paid_tools::{aggregator,applicable}_happy_path` (2),
`test_evaluator::test_acc048_*` (2) + `test_acc050_*` (1),
`test_run::{aggregate_skips,aggregate_excludes,main_end_to_end_pin}` (3),
`test_seller_happy_paths_dual_header_once_each` (1) — all reproduced
identically on unmodified `origin/main` by principal stash-baseline and
independently by QA (catalog `stores` KeyError / per-store price-pin
drift, untouched lines). Scoped QA re-verdict: **PASS-scoped** —
REG-01..06 PASS, REG-07 PASS-scoped (waived-by-sequencing, conditions
a–c verified: touched areas green — registration/tools/turn_runner/agent
77 passed incl. ACC-001..007 driver legs post-S2). Delivery:
commit + push + PR to `main` from this branch (never merge from the
slice session). Post-merge live check remains Plan 51 G1 smoke
(~US$0.01, human-authorized) — not run here, no live calls made.

## 11. Follow-up slice outcome — paid-tool timeouts + seller pre-warm (2026-12-14, branch `slice/paid-tool-timeout`)

Live evidence after §10 merged (coordinator, deployed, 2026-12-13): tools
execute now, but paid seller calls time out (buyer logs show the model
narrating coupon-fetch timeouts). Seller Lambda cold invoke measured
24.7s (secrets fetch + imports + CDP verify/settle), warm settles take
seconds — both exceed the httpx default 5s read timeout in
`HttpxSellerTransport`. Frozen acceptance TMO-01..16 (specifier, frozen
by the coordinator brief = human approval under overnight deploy
authority); gauntlet run specifier -> coder -> cleaner -> architect ->
hardender -> QA, author != reviewer throughout. QA verdict: **PASS-
scoped** (conditions below). Delivery on QA pass per brief: commit +
push branch + PR to `main`; never main/merge; **no deploy** — the
coordinator redeploys BuyerLambda on top and live-retests.

Implementation (touches only `paid.py` + `turn_runner.py` + tests;
seller/infra/`agent.py`/`tools.py`/`hooks.py`/`main.py`/`features/**`
zero-diff, QA-pinned):

- `buyer_api/paid.py`: `HttpxSellerTransport` builds its lazy client
  with explicit `httpx.Timeout(connect=5, read=25, write=10, pool=5)`
  (injected clients untouched; `import buyer_api.paid` stays httpx-free).
  New `SellerTimeoutError`: the transport converts every
  `httpx.TimeoutException` subclass to it (`str(exc)` only, chained);
  non-timeout errors propagate unchanged. The `SellerTransport`
  protocol gained optional `timeout=None`, forwarded to the client
  only when not `None`. `PaidCallExecutor.execute` catches
  `SellerTimeoutError` at BOTH `_send` sites (unsigned and signed
  retry): settles exactly once `success=False` and returns exactly
  `{"blocked": "timeout", "tool": <tool>}` as the model-visible tool
  result — parallel to the budget block; no exception escapes (pre-fix
  it bubbled through the tool to a `/chat` 500). `warm_seller()` issues
  exactly one `GET /offers` (free route) with per-request `timeout=2.0`
  on the same transport, swallows every transport `Exception`, ignores
  status, and performs no reserve/settle/sign/record (never spend).
  Budget math is documented in a comment at the transport: HTTP API
  caps ~30s and the buyer Lambda is pinned at 29s (Plan 52 D7/R2), so
  the whole turn incl. model calls must fit 29s; `read=25s` is sized
  to the measured 24.7s cold invoke — a first paid call against a cold
  seller can consume nearly all of it on ONE of its two invokes, and
  multi-paid-tool turns can still be gateway-truncated (caller sees a
  gateway error, not the blocked dict); warm settles take seconds, so
  25s is cold-start headroom, not a promise; connect/write/pool
  5/10/5s are generous ceilings for small JSON bodies to one endpoint.
- `buyer_api/turn_runner.py`: `_warm_sellers(tools)` runs after
  `tools_factory(request)` and before `agent_factory`: it derives
  distinct `PaidTools` owners from bound-method `__self__` (the
  `agent.py` precedent), calls `owner.executor.warm_seller()` once per
  owner on the SAME transport instance the paid calls will use, and
  swallows all failures (missing/exploding warmers never fail the
  turn). Gating is inventory-presence, not profile resolution (prod
  profile is always `"all"`; cost bounded by the 2s warm timeout) —
  TMO-13. Zero infra wiring needed: the composition root already
  returns bound `PaidTools` methods per turn. `TurnOutcome.blocked`
  stays `[]` (TMO-07): populating it is a pre-existing gap for ALL
  blocked causes (budget blocks included) and needs a hook-level
  recorder follow-up (`hooks.py`, out of scope here).
- Tests: new `apps/buyer-api/tests/test_paid_timeout.py` (35 tests
  after hardender additions) + root mirror section in
  `tests/test_buyer_hardening.py` (30 `timeoutmirror` tests + the
  lazy-client factory pinning the TMO-01 values). Hardender added
  killing pins for survivors found by inspection (truthiness-vs-`None`
  timeout forwarding, hardcoded tool name, `except Exception`
  widening at both executor sites and the warm/runner layers,
  `tools or []` removal) and spot-checked M1-M6 mutants: M1-M5 killed
  only by the new tests, M6 already killed. Cleaner: lint/complexity/
  duplication PASS, no edits (`execute` CRAP 9.0 < 10 at 100% cov,
  `_warm_sellers` CRAP 7.0). Architect: PASS (4 deps contracts kept;
  retained risk: a renamed `warm_seller` degrades silently to
  no-pre-warm by design).

Gates (principal-run `./scripts/gates/check.sh` on the final tree,
exit 1):

```
FAIL test       (9 failed, 2059 passed, 20 skipped)
PASS lint
PASS complexity
PASS deps
PASS duplication
FAIL mutation   (stats collection aborted by a pre-existing failing test)
```

TMO-16 scoped-green: the 9 test failures are exactly the pre-recorded
baseline set on clean HEAD `d5181a1` (principal stash-free baseline +
QA reproduction): `test_paid_tools::{aggregator,applicable}_happy_path`
(2), `test_evaluator::test_acc048_*` (2) + `test_acc050_*` (1),
`test_run::{aggregate_skips,aggregate_excludes,main_end_to_end_pin}`
(3), `test_seller_happy_paths_dual_header_once_each` (1) — all
S3-owned seller/sim-data catalog drift, zero touched-area failures.
Full mutation PASS not claimed (stats abort unchanged); touched-line
mutant evidence is the hardender table above. Loops: 1 (cause: coder
step cap — same coder session resumed to completion; no gate bounce).

Risks recorded, not hidden: a signed-retry timeout may hide a
completed seller-side settlement behind the buyer-side release (same
semantics as the pre-existing non-200 retry release; only the seller
replay store mitigates exact replays); the 2s pre-warm can only
trigger/overlap seller cold start, never complete a 24.7s-class cold
invoke inside 2s, and whether API GW/Lambda finishes init after the
buyer-side disconnect is unproven; per-call 25s x 2 invokes x N paid
tools remains unbounded against the 29s/30s turn ceilings — the
blocked dict reaches the model only if the buyer Lambda survives to
return it; non-timeout transport errors (`ConnectError` etc.) still
propagate as before (deliberate scope); timeouts stay invisible in
`/chat` `outcome.blocked` and traces, same as budget blocks today.
No live calls were made in this slice.

## 12. Follow-up slice outcome — KMS signer emits lib-identical EIP-712 (2026-12-14, branch `slice/kms-eip712-signing`)

Live evidence after §11 merged (coordinator, deployed, 2026-12-13): the
deployed buyer paid call returned 402 and the seller's D7 logs showed the
CDP facilitator verify rejecting with `400 invalid_request
"/paymentPayload/payload": input does not contain discriminator property
"type"`. Offline diff: the production KMS path emitted payload keys
`[signature]` only (DER hex over `sha256` of the canonical payload dict,
no authorization object — the old module docstring admitted live
facilitator compatibility was not claimed), while the proven lib env-key
path (`scripts/smoke_live_x402.py` `ScriptEip712Signer`) emits
`{authorization:{from,to,value,validAfter,validBefore,nonce},
signature: 0x…}`. Frozen acceptance KMS-01..07 (coordinator brief = human
approval relay under morning deploy authorization); gauntlet run
coder -> cleaner -> architect -> hardender -> QA (diff + raw gates only
to reviewers), author != reviewer throughout. **QA verdict: PASS**
(KMS-01..07, independent lib-oracle probe). Delivery on QA pass per
brief: commit + push branch + PR to `main`; never main/merge; **no
deploy from this session** — live CDP proof is the coordinator's
post-deploy smoke with the funded wallet.

Implementation (touches only `signer.py` production; test doubles/tests
in `apps/buyer-api/tests/**`, `tests/test_buyer_hardening.py`,
`features/steps/buyer_steps.py` double only — no `.feature`, no
`paid.py`/`agent.py`/`tools.py`, seller/packages/web/infra zero-diff):

- `buyer_api/signer.py`: `sign_payment_payload` (sha256 canonical-JSON)
  deleted with its `hashlib`/`json` imports. `build_x402_header` now
  builds a lib `ExactEIP3009Authorization` (`from`=payer arg,
  `to`=seller, `value`=amount smallest unit, `validAfter="0"`,
  `validBefore=now+max_timeout` from the matched entry, lib
  `create_nonce()`), digests it via lib
  `hash_eip3009_authorization` (domain USDC/"2"/84532/verifyingContract=
  asset, exposed as `eip3009_digest`; lib-consistent route chosen over
  hand-rolled `eth_account` encoding so the settling oracle encodes),
  signs the digest exactly once through the unchanged `KmsSignerPort`,
  then converts the DER return: `decode_dss_signature` (lazy,
  errors -> `ValueError`), range check `1<=r,s<n`, low-s normalize,
  recid 0/1 selected by `eth_keys` recovery to the payer (fail loud
  `ValueError`, no header, if neither recovers — never a wrong-v
  signature). Inner payload is lib `ExactEIP3009Payload.to_dict()`
  (`{authorization, signature}` with `0x` 65-byte `r||s||v`, `v=27+recid`).
  All EVM/crypto imports stay lazy inside helpers (`import
  buyer_api.signer` pulls no `boto3`/`eth_keys`/`cryptography`/
  `x402.mechanisms.evm.*` — architect-probed). Port/adapter docstrings
  now state the DER contract (boto3 `Signature` is DER; adapter
  behavior unchanged). Module docstring honest boundary rewritten:
  EIP-712 claimed on offline recovery vectors; live CDP proof explicitly
  the coordinator's post-deploy smoke, not claimed here.
- Test fakes redesigned to the DER contract (production KMS returns
  DER): fixed scalar `0x11…` (address
  `0x19E7E376E7C213B7E7e7e46cc70A5dD086DAff2A` becomes `TEST_PAYER` in
  conftest/hardening/buyer-steps), real offline secp256k1 signing via
  `cryptography` `Prehashed(SHA256())`, optional scripted-DER override.
  Pinned vector (fixed authorization from that address, to
  `0x1111…`, value `"20000"`, validBefore `"2000000000"`, nonce
  `0x00…01`): lib digest
  `afd75006d03c640ea5aceb3620e865c8e03e5fd8c8ec950c95093ef3efa01dd4`
  (lib == signer helper == pinned literal == QA's independent probe);
  assembled signature for the test-key DER is
  `0x3aace963…58fa77fb1b` (`v=27`), recovering to the payer. New
  `test_signer_eip712.py` (13 tests) + hardening mirror pins cover
  lib-scheme equivalence except nonce, both recid parities, high-s
  normalization, top-bit/leading-zero DER, garbage/wrong-key/
  out-of-range fail-loud with exact messages.

Role evidence: cleaner PASS (lint/complexity/duplication; one new
`FakeKmsSigner` clone deduped to conftest, duplication back under
ceiling; `_signature_from_der` CRAP 8.12 < 10). Architect PASS (deps
4/4 kept; retained risk: `eth_keys` is transitive via `x402[evm]`,
declared nowhere directly — a future pin bump dropping it breaks
signing loudly at sign time, recorded not hidden). Hardender: scoped
mutmut on the new functions — 25 survivors in `_signature_from_der`
killed by tests through public behavior (exact error strings,
r/s inclusive bounds, low-s threshold at N/2 via algebraic genuine
signatures, payer case-insensitivity, 60-build recovery loop); sole
remaining survivor was the provably equivalent `continue`->`break`
(_27), looped back to coder once: recid recovery factored to
`_recover_payer_candidate` returning `|None` (behavior-preserving,
messages byte-identical), after which scoped mutation is 59/59 killed.
Loops: coder step-cap 1 (investigation only, resumed same session),
cleaner step-cap 1 (dedupe applied on resume), equivalent-mutant 1
(resolved). No gate bounce.

Gates (principal-run `./scripts/gates/check.sh` on the final tree,
**exit 0** — KMS-07 PASS unscoped):

```
PASS test       (2336 passed, 20 skipped)
PASS lint
PASS complexity (380 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (190 lines, 0.77%)
PASS mutation   (survived=0, unchecked=0)
```

Risks recorded, not hidden: live CDP acceptance is **unproven** until
the coordinator's post-deploy smoke (this slice claims offline vectors
only); production `sign_payment_payload` removal is a breaking API
change for any out-of-tree caller (repo grep: none); parity/top-bit
tests use bounded runtime searches (miss probability negligible);
`_signature_from_der` CRAP 8.12 leaves modest headroom. No live
KMS/AWS calls were made in this slice (fakes/stubs only).

