# 79 — Green/blue flow: one product task per turn (human model, diagrammed)

> **Status: DOCS-ONLY diagram spec. No code, no `features/**`, no
> `presentation/` edit in this slice.** This document diagrams the
> human model below faithfully; only presentation ambiguities are
> resolved, and every such choice is flagged in §6. The pt-BR lines in
> §7 are slide/script-ready text for a later presentation slice
> (companion-language rule: slides pt-BR, companions English —
> `presentation/AGENT.md`, `presentation/gauntlet.md`).
> Branch `docs/green-blue-flow`, base `main` `ffebd48`.
> Authority: ADR 0005 (pinned gates are the only truth; a model
> summary never replaces gate output downstream); Plan 02 (state
> lifetimes); Plan 63 (task/budget substrate); Plan 77 §9–§10 (live
> chat evidence + catalog-tool fix record); Plan 78 (widget/Sheet
> housing, P2-3).
> Evidence base re-read at `ffebd48`:
> `apps/buyer-api/src/buyer_api/{tools,agent,hooks,paid,main,stores}.py`,
> `packages/shared-python/src/shared_python/prompts.py` (the prompt
> lives in shared-python, not in buyer-api — peer-brief path
> corrected here), `apps/web/src/components/{TurnOutcomeView,OutcomeEntries}.tsx`,
> `apps/web/src/App.tsx` (side panel), `presentation/{AGENT,gauntlet}.md`,
> `features/003-state_and_context.feature` (frozen ACC-012 new-session
> semantics), `apps/web/src/components/ChatPanel.tsx` ("Nova conversa").

## 1. Human model (verbatim substance)

- A **per-turn budget** exists for **optimizing one product task**:
  the user points to a product, the agent finds its exact id in the
  **free** catalog, and only then the main use case starts.
- **GREEN (free, pre-task):** resolve the product id (fuzzy
  search/detail, zero spend).
- **FORK:** is the user already set on a store (and that store sells
  the product)?
  - **B (store chosen):** exact store endpoint (paid) + shipping
    endpoint (paid). No aggregator.
  - **A (open):** best offer across ALL stores after coupons +
    shipping: aggregator coupons for the product (paid) →
    optionally the exact endpoint per store if budget allows →
    shipping on finalists → converged best.
- Both forks **converge briefly** (finalist comparison including
  shipping), then present a composed answer **within budget**
  (reason enough in-turn, balanced answer, tools used effectively).
- **D SUCCESS:** show the result in the widget; a right-side feed of
  previous best picks is housed behind the Sheet user panel when it
  lands (Plan 78 P2-3 — **future housing, not current**). After
  showing the result, a **new `product_id` can be set in agent state
  (no new session)** → the cycle repeats from GREEN.
- **C FAILURE:** correction loop back to **before-blue** (retry with
  a new tool set/conditions), or admit defeat honestly.
- **NEW SESSION RESET (first-class user action, not an error
  path):** clicking **"Nova conversa"** at any point starts a fresh
  session — the `product_id` lock and the conversation history are
  cleared (start from zero = intentional disambiguation), while the
  user's configuration (postal code/CEP, shipping method, customer
  profile, per-turn spend cap) **survives**. Frozen ACC-012
  (`features/003-state_and_context.feature:53-58`). Within-session
  cycling (D → set another `product_id` → GREEN) needs no new
  session; the reset is the deliberate alternative to it, and the
  diagram draws it as a dashed edge into GREEN (§2, ASM-10).

## 2. Diagram

Legend: **green = free** (zero spend, always), **blue = paid-task**
(spends from this turn's budget), **yellow diamonds = forks**,
**green/red terminals = D success / C failure**, violet = in-turn
reasoning (no spend of its own), grey = turn entry, **white dashed
= "Nova conversa" new-session reset** (user action, any point).

```mermaid
flowchart TD
    START["User points to a product<br/>one turn = one task_id, one budget"]
    RESET["RESET - user action, any point<br/>Nova conversa (reset)<br/>fresh session: lock + history cleared<br/>user config survives (CEP, profile, cap)"]
    GREEN["GREEN - free, pre-task<br/>Resolve exact product_id<br/>catalog search / detail - zero spend"]
    FOUND{"Exact product_id<br/>found?"}
    FORKSTORE{"Store already chosen<br/>and sells this product?"}
    BEXACT["B - paid<br/>Exact store coupons<br/>store_applicable_coupons"]
    BSHIP["B - paid<br/>Shipping for the chosen store<br/>shipping_quotes"]
    AGG["A - paid<br/>Aggregator coupons for the product<br/>aggregator_coupons"]
    BUDGETOK{"Budget allows an<br/>exact check per store?"}
    EXACT["A - paid, optional<br/>Exact coupons per finalist store<br/>store_applicable_coupons"]
    ASHIP["A - paid<br/>Shipping on the finalists<br/>shipping_quotes per finalist"]
    CONVERGE["Converge briefly<br/>Compare finalists incl. shipping<br/>store price - discount + shipping"]
    PRESENT["Present composed answer<br/>within this turn's budget"]
    OUTCOME{"Outcome?"}
    DSUCCESS["D - success<br/>Show result in the widget<br/>previous best picks feed: future Sheet housing"]
    NEWPROD["Set a new product_id in agent state<br/>same session - no new session"]
    CFAIL["C - failure<br/>Correction loop: back to before-blue<br/>retry with new tool set / conditions"]
    DEFEAT["Admit defeat honestly<br/>name what is blocked or partial<br/>never invent a full ranking"]

    START --> GREEN
    RESET -.->|"Nova conversa (reset)"| GREEN
    GREEN --> FOUND
    FOUND -->|"yes - exact id"| FORKSTORE
    FOUND -->|"no - not found"| CFAIL
    FORKSTORE -->|"B yes - store set and sells it<br/>no aggregator"| BEXACT
    BEXACT --> BSHIP
    BSHIP --> CONVERGE
    FORKSTORE -->|"A no - open search<br/>or store does not sell it"| AGG
    AGG --> BUDGETOK
    BUDGETOK -->|"yes - budget allows"| EXACT
    EXACT --> ASHIP
    BUDGETOK -->|"no - skip exact checks"| ASHIP
    ASHIP --> CONVERGE
    CONVERGE --> PRESENT
    PRESENT --> OUTCOME
    OUTCOME -->|"D success"| DSUCCESS
    DSUCCESS --> NEWPROD
    NEWPROD -->|"new product set<br/>cycle repeats"| GREEN
    OUTCOME -->|"C failure"| CFAIL
    CFAIL -->|"retry - new tool set / conditions"| FORKSTORE
    CFAIL -.->|"if the product itself<br/>was mis-resolved"| GREEN
    CFAIL -->|"or"| DEFEAT

    classDef green fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#14532d
    classDef blue fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
    classDef fork fill:#fef9c3,stroke:#ca8b04,stroke-width:2px,color:#713f12
    classDef success fill:#bbf7d0,stroke:#15803d,stroke-width:2px,color:#14532d
    classDef failure fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#7f1d1d
    classDef reason fill:#ede9fe,stroke:#7c3aed,stroke-width:2px,color:#4c1d95
    classDef neutral fill:#f3f4f6,stroke:#6b7280,stroke-width:2px,color:#111827
    classDef reset fill:#ffffff,stroke:#374151,stroke-width:2px,stroke-dasharray:6 4,color:#111827

    class START neutral
    class RESET reset
    class GREEN green
    class FOUND,FORKSTORE,BUDGETOK,OUTCOME fork
    class BEXACT,BSHIP,AGG,EXACT,ASHIP blue
    class CONVERGE,PRESENT reason
    class DSUCCESS,NEWPROD success
    class CFAIL,DEFEAT failure
```

Rendered PNG (same source, committed only if visually clean — see
§8): `docs/assets/green-blue-flow.png`.

Reading notes:

- The diagram is a **per-turn** picture: one turn carries one
  `task_id` and one budget (ASM-1, §6). GREEN inside a turn is free;
  BLUE is the only spending phase.
- `FOUND → no` and `CFAIL -.-> GREEN` are the only edges not named
  in the human sketch; both are flagged (ASM-4, ASM-5).
- `OUTCOME` is a modelled judgement in this diagram, **not** a code
  state machine today (§5, row `OUTCOME`).
- `RESET` is an external user action available **at any point**, drawn
  once with a dashed edge into GREEN (ASM-10) — it is not a step in
  the turn sequence and not an error path: "Nova conversa" clears
  lock + history by design while user configuration survives
  (frozen ACC-012).

## 3. State table

| State (node) | Spend class | Tools / inputs used in this state | Exit condition |
|---|---|---|---|
| START | none (turn minted) | User message; server mints `task_id`, snapshots settings, sets the ledger cap (substrate, §4) | Turn execution begins |
| RESET | free (user action, any point) | "Nova conversa" button → fresh local conversation → next turn creates a new session record (lock trio null, history empty); settings re-snapshotted per turn | Fresh session → `GREEN` with cleared lock/history and surviving user config |
| GREEN | **free — always 0** | Free catalog detail read; spoken name → slug `product_id` | An exact `product_id` is resolved → `FOUND` yes |
| FOUND | free (decision) | Catalog result (`not_found` / store list) | yes → `FORKSTORE`; no → `CFAIL` (ASM-4) |
| FORKSTORE | free (decision) | Conversation (store named?) + free catalog `prices_by_store` (store sells it?) | B → `BEXACT`; A → `AGG` |
| BEXACT | blue (paid) | `store_applicable_coupons(store, cart)` | Best applicable coupon + discounted subtotal → `BSHIP` |
| BSHIP | blue (paid) | `shipping_quotes(store, postal_code, cart)` | Shipping options for the chosen store → `CONVERGE` |
| AGG | blue (paid) | `aggregator_coupons(product_id)` | Per-store coupon list for the product → `BUDGETOK` |
| BUDGETOK | free (decision against remaining budget) | Remaining ledger balance vs exact/shipping prices | yes → `EXACT`; no → `ASHIP` (skip exact) |
| EXACT | blue (paid, optional, per store) | `store_applicable_coupons` per finalist store | Exact-verified coupon/subtotal per store → `ASHIP` |
| ASHIP | blue (paid, per finalist) | `shipping_quotes` per finalist store | Delivered-price terms for finalists → `CONVERGE` |
| CONVERGE | reasoning (no spend of its own) | Tool results so far; rank by total = price − discount + shipping (then lowest shipping, then highest discount) | Finalists comparable incl. shipping → `PRESENT` |
| PRESENT | free (presentation) | Composed text answer; blocked/partial terms named when present | Answer composed within budget → `OUTCOME` |
| OUTCOME | decision (modelled, not coded) | Whether the composed answer stands (D) or not (C) | D → `DSUCCESS`; C → `CFAIL` |
| DSUCCESS | free (presentation) | Result shown in the widget/outcome surface; previous-picks feed is **future** Sheet housing | Result shown → `NEWPROD` |
| NEWPROD | free (state write) | New `product_id` set in agent state, same session | New product set → `GREEN` (cycle repeats) |
| CFAIL | free (decision) | Failed/partial evidence from this turn | retry → `FORKSTORE` (before-blue); mis-resolved product → `GREEN` (dashed, ASM-5); or → `DEFEAT` |
| DEFEAT | free (terminal for this turn) | Honest partial/blocked presentation; no invented full ranking | Turn ends without a claimed full convergence |

## 4. Budget semantics

**GREEN is 0, always.** The free catalog read never reserves, signs,
settles, or spends: `catalog_product` is absent from
`TOOL_PRICES_USDC` (`hooks.py:26-30`), so the BudgetGuard no-ops for
it (`hooks.py:69-71`), and its body never calls the paid executor
(`tools.py:123-152,232-272`). The same holds for the free trio
(`get_checkout_context`, `commit_order`, `clear_product_lock`).
GREEN therefore cannot consume the turn budget no matter how many
detail reads it takes; its cost is latency/tokens, not USDC.

**BLUE spends from one per-turn cap, enforced backend-side, never
by the model or the chat text.** At turn start the server snapshots
the user's settings (`per_turn_spending_usdc`, default `0.05` USDC —
`stores.py:35`) and calls `ledger.set_cap(task_id, cap)` for the
newly minted `task_id` — sync `POST /chat` at `main.py:731-732`,
async `POST /chat/tasks` at `main.py:810-812,843` (the worker never
re-sets it, Plan 63 §6.3). The cap is **not** in `invocation_state`
and cannot be claimed from chat arguments (Plan 02 canonical note;
`hooks.py:14-15,65-67`). Before every paid call the guard reserves
the published price — aggregator `0.01`, exact `0.03`, shipping
`0.02` USDC (`hooks.py:26-30`) — and returns a structured
`{"blocked": "budget", ...}` result instead of calling the seller
when the reservation does not fit; the executor then runs
reserve → unsigned 402 → verify → sign once → signed retry → settle
(`paid.py:393-446`). A new turn (including a new product in the same
session) is a new `task_id` with a freshly snapshotted cap (ASM-1).

**Aggregator-vs-exact under budget pressure (human rule, as
diagrammed):** in fork A the aggregator call comes first because it
is the cheapest way to see coupons for the product across stores
(`0.01`, one call). The exact endpoint (`0.03` **per store**) is
taken only "if budget allows" — diagrammed as the `BUDGETOK`
diamond reading the remaining balance. Interpretation flagged as
ASM-6: "allows" must leave room for the shipping calls that fork A
still owes on its finalists (`0.02` each), or the exact checks can
starve the very comparison they feed. At the default `0.05` cap
this is already tight (aggregator + one exact = `0.04`, leaving
`0.01` — not enough for one shipping quote at `0.02`; fork B's
exact + shipping = `0.05`, exactly the default). No allocation
policy is coded today (§5): the model chooses the order and the
guard only hard-stops overspend; blocked terms must then be
presented as partial, never as a full ranking
(`prompts.py:19-22`).

## 5. Mapping: graph node → implementation today → gaps

Verified at `ffebd48`. "Today" means the landed code on this base,
not the human model.

| Node(s) | Implementation today (tools / endpoints / state fields) | Gaps (honest) |
|---|---|---|
| START | `POST /chat` (sync) or `POST /chat/tasks` + owner poll (async, Plan 63): session resolve → settings snapshot → mint `task_id` (uuid4) → `ledger.set_cap` → build `invocation_state` → run turn (`main.py:720-753,795-859`). One fresh `Agent` per turn (`build_agent`, `agent.py:96-147`). | None for the substrate. Note the runner is a single blocking agent call; there is no coded GREEN→BLUE state machine — the model drives tool order in-turn. |
| RESET | "Nova conversa" button (`ChatPanel.tsx:346-350`, `onNewConversation`) → `handleNewConversation` creates + activates a fresh local conversation (`App.tsx:358-363`; untouched placeholder has `sessionId === null`, `App.tsx:202-205`). The next turn resolves/creates a **new session record**: `agent.state` trio re-initialized null and history empty (`agent.py:141-146` defaults; Plan 02 lifetimes). User configuration survives because every turn re-snapshots settings from the settings store (postal code, shipping method, profile, `per_turn_spending_usdc` — `main.py:730,809-812`) — exactly frozen ACC-012 (`features/003-state_and_context.feature:53-58`, BDD-bound). | None structural — this edge is implemented today. Distinction that matters: RESET is a **new session** (history gone), unlike NEWPROD's within-session cycling (history kept) and unlike ACC-011 `clear_product_lock`, which clears the lock but preserves history/config in-session. The button is a frontend action, not an agent tool; no server "reset session" endpoint is needed or used. |
| GREEN | Model-facing free `catalog_product(product_id, store?)` wrapper (`tools.py:232-279`), inserted after the free trio for every profile (`agent.py:80-93,134-138`); internal read `GET /catalog/products/{id}` (free, `tools.py:137-139`); never `executor.execute`. Spoken name → slug is a **prompt rule** (`"fone xyz" -> "fone-xyz"`, `prompts.py:11-15`). Free trio `get_checkout_context` supplies postal code/shipping/profile from `invocation_state` (read-only, `tools.py:32-53`). | **No fuzzy search.** The seller exposes only exact-id detail (`GET /catalog/products/{id}`) and `GET /offers` (route prices, not products); Plan 77 §10 search verdict: detail-only. "Fuzzy search" in the diagram label is the human wording; today the model slugifies and the read either hits or honestly returns `not_found` (`tools.py:254-259`). |
| FOUND | `not_found` / `store_not_found` (with `available_stores`, no prices) / success payload from the wrapper (`tools.py:254-272`); prompt: relay honestly, never invent prices (`prompts.py:13-15`). | Exit condition is model judgement, not a coded branch. No retry-with-corrected-slug loop is coded; the in-turn model loop is the only retry (see CFAIL). |
| FORKSTORE | No coded fork. The model reads the conversation; `catalog_product(store=...)` can validate "sells it" for free (`store_not_found`, `tools.py:265-271`). Ranking rule in prompt: total, then shipping, then discount (`prompts.py:9-10`). | **Deterministic fork absent.** Nothing in code forces B when a store is named (or A when it is not); Plan 02's proposed `lock_product` tool is **not implemented** — see NEWPROD. |
| BEXACT | `store_applicable_coupons` → `POST /loja/cupons/aplicaveis` (paid `0.03`, challenge-mandated path verbatim) via `applicable_request` (`paid.py:227-236`, `tools.py:187-207`). | Tool-choice is the model's; a B turn *can* still call the aggregator first. "No aggregator" on fork B is prompt/model discipline, not enforcement. |
| BSHIP | `shipping_quotes` → `POST /entregas/cotacoes` (paid `0.02`) via `shipping_request` (`paid.py:239-248`, `tools.py:210-230`); postal code from `invocation_state` via `get_checkout_context`. | Same model-choice caveat. If the user has no postal code configured, the context tool returns its not-configured error and the model must ask/adapt (Plan 77 §8 second root cause). |
| AGG | `aggregator_coupons(product_id)` → `GET /agregador/cupons` (paid `0.01`) via `aggregator_request` (`paid.py:220-224`, `tools.py:170-184`); coupons listed per store selling the product. | None structural; choice/order is the model's. |
| BUDGETOK | Remaining balance is ledger truth (`cap − reserved/settled` by `task_id`); guard reserves per call and blocks overspend with structured `blocked` (`hooks.py:56-84`). Prompt: adapt and commit with what you have (`prompts.py:4-5,19-22`). | **No budget-allocation policy for A.** No code decides "exact is worth it here" or reserves shipping money first; the model improvises under a hard stop, and can spend the cap on exact checks and then be blocked on shipping (partial ranking). ASM-6 interpretation is not coded. |
| EXACT | Same exact endpoint as BEXACT, called per finalist store (`0.03` each). | No finalist-selection code; "finalists" are whatever the model picked from the aggregator result within the remaining cap. |
| ASHIP | Same shipping endpoint as BSHIP, per finalist (`0.02` each). | Same caveat; under the default cap this state is frequently unfundable after AGG+EXACT (§4 arithmetic). |
| CONVERGE | Prompt ranking: total (price − discount + shipping), then lowest shipping, then highest discount; exact ties presented as ties, never a forced single winner in presentation (`prompts.py:9-10,16-18`). Prices/shipping come only from tool results; the order system recomputes from the commit (`prompts.py:23-26`). | Ranking is model reasoning over tool results, not a coded comparator in the turn path (the deterministic oracle recomputes at commit/evaluation time, Plan 02). |
| PRESENT | Assistant text = composed answer; `commit_order` (free) records `{product_id, locked_store, coupon_code}` in `agent.state` and is called once, last (`tools.py:56-74`, `prompts.py:23-26`). Blocked tools listed, ranking marked partial with the missing term named (`prompts.py:19-22`). | "Balanced answer / tools used effectively" is prompt discipline (`temperature=0`, `agent.py:127`), not a coded quality gate. |
| OUTCOME | Runner outcome `{text, commits, blocked}` (+ clarification/cancelled defaults) surfaces to the caller (`main.py:793`; Plan 63 poll shapes). | **No coded D/C judgement.** Success/failure here is the diagram's modelled reading of the outcome; nothing branches on it in code (see DSUCCESS/CFAIL realities). |
| DSUCCESS | Result shows inline in the transcript: `TurnOutcomeView` text + verbatim commit chips (store/product/coupon, `OutcomeEntries.tsx:48-66`) and blocked rows (`TurnOutcomeView.tsx:34-52`). Commit chips also render in the admin trace panel. | **No result widget and no previous-picks feed today.** The right-side surface is still the inline `side-panel` aside (`App.tsx` `side-panel`, Plan 71 shape); the Sheet is vendored (`components/ui/sheet.tsx`) but **not wired** — Plan 78 P2-3 (Sheet + state lifting + menu launcher) has not landed at this base. Feed housing behind the Sheet is future, exactly as the human model states. |
| NEWPROD | `agent.state` trio `{product_id, locked_store, coupon_code}` is initialized per agent build (`agent.py:141-146`) and persisted on the session record across turns (Plan 02 layering; Plan 63 S0 durable sessions). Writes happen **only** in `commit_order` (sets all three) and `clear_product_lock` (clears all three) — `tools.py:68-83`; prompt: call `clear_product_lock` first for another product (`prompts.py:27`). | **Lock-on-read gap (peer-brief "A2"):** resolving a product in GREEN does **not** write `product_id` to `agent.state`; Plan 02's `lock_product(product_id, store)` proposal (§"product_id lock", `docs/plans/02-postal-code-state-and-agent.md:51-78`) was never implemented. The lock is therefore only ever the *commit* lock. A same-session next turn must re-resolve/slugify unless the previous commit left the trio set. There is also no dedicated "set new product" tool (ASM-8). |
| CFAIL | In-turn reality: structured `blocked` (budget/timeout), `price_mismatch`, or error results return to the model (`paid.py:400-428`), which retries with other tools/conditions inside the same turn or presents partial (`prompts.py:19-22`). Cross-turn reality: a failed/unsatisfactory turn is retried as a **new turn = new `task_id`, new cap** (frontend retry = new POST, Plan 63 §6.7; async claim-once forbids re-executing the same task, Plan 63 §6.3). | **No coded correction loop** back to a pre-BLUE point. The loop exists only as (a) the model's in-turn tool loop against the same un-refilled budget, and (b) a fresh user turn with a fresh budget — which can double-spend across turns by design (claim-once protects within a task, not across user retries). |
| DEFEAT | Honest partials are coded prompt law: blocked tools listed, missing term named `unverified`, partial never presented as full (`prompts.py:19-22`); not-found relayed, prices never invented (`prompts.py:13-15`); blocked entries render verbatim in the UI (`OutcomeEntries.tsx:19-46`). | Tension flagged (ASM-9): the prompt also says "adapt and commit with what you have" — so a defeated *full ranking* may still end in a commit. The diagram's DEFEAT means "no claimed full convergence", not necessarily "no commit". |

State-field summary (Plan 02 lifetimes, as landed): `invocation_state`
(per turn, fresh: `user_id`, `task_id`, `user_postal_code`,
`shipping_method`, `customer_profile`, `usage_limits` —
`agent.py:150-165`) never carries the cap and never persists;
`agent.state` (durable per session: `product_id`, `locked_store`,
`coupon_code`) is written only by `commit_order`/`clear_product_lock`.

## 6. Assumptions / interpretation flags

The human model is diagrammed faithfully; the following are the
**only** interpretation choices made, each a presentation ambiguity
resolved visibly rather than silently. None changes GREEN/BLUE
spend classes, the fork, or the D/C outcomes.

- **ASM-1 — "Per-turn budget" = per `task_id`.** Each turn mints one
  `task_id` and snapshots one cap (`main.py:731-732,810-843`), so
  "one product task" is one turn's optimization goal. A new product
  asked in a later turn of the same session gets a **new** budget;
  there is no multi-turn product-task envelope in code.
- **ASM-2 — "Fuzzy search" label kept, implementation marked.**
  The GREEN label retains the human "search / detail" wording.
  Today there is no search endpoint (Plan 77 §10); resolution is
  model slugification + exact detail read. Flagged in §5, not
  silently reworded in the diagram.
- **ASM-3 — Fork B requires the conjunction.** B is taken only when
  a store is already chosen **and** the free catalog shows that
  store selling the product. A named store that does not sell it
  falls through to A (open across all stores). The human text
  states the fork question with "(and that store sells the
  product)?" — the fall-through target is the interpretation.
- **ASM-4 — GREEN not-found exits to C.** The human sketch names C
  as the failure outcome without a GREEN exit; `FOUND → no → CFAIL`
  is added so GREEN has a defined failure exit. It spends nothing.
- **ASM-5 — "Back to before-blue" = the FORKSTORE diamond.** Retry
  re-enters at the last free decision before BLUE spend. The one
  dashed exception (`CFAIL -.-> GREEN`) covers a mis-resolved
  product, where retrying the fork cannot help; this edge is an
  interpretation, drawn dashed so it cannot be mistaken for the
  stated loop.
- **ASM-6 — "Budget allows" is read against remaining balance
  including upcoming shipping.** Diagrammed as a free decision on
  the ledger remainder. Whether that remainder must also cover
  finalists' shipping (`0.02` each) is the flagged interpretation;
  no allocation policy is coded today (§4–§5).
- **ASM-7 — D's "widget + feed" is future housing.** Today the
  result is inline outcome text + commit chips in the transcript;
  the previous-picks feed behind the Sheet user panel is Plan 78
  P2-3 future work, drawn inside DSUCCESS as text so the node
  stays one node. Nothing in the diagram claims it exists.
- **ASM-8 — "Set a new `product_id`" = next-turn text + commit
  writes.** No set-product tool exists; the cycle repeats when the
  user, in the same session, points to another product (prompt:
  `clear_product_lock` first, `prompts.py:27`). The lock-on-read
  gap (§5 NEWPROD) is why the diagram shows the write **after** D,
  not at GREEN.
- **ASM-9 — DEFEAT allows a partial commit.** "Admit defeat
  honestly" is diagrammed as ending the turn with no claimed full
  ranking. The landed prompt ("adapt and commit with what you
  have", `prompts.py:19-22`) may still commit a partial best; the
  diagram does not forbid that commit, it forbids presenting it as
  full convergence.
- **ASM-10 — RESET drawn once, dashed, into GREEN.** "At any point"
  is not drawn as an edge from every node (that would bury the turn
  flow); the single white-dashed `RESET` node with its dashed
  "Nova conversa (reset)" edge into GREEN carries the semantics:
  available anytime, first-class (not an error/C path), clears lock
  + history, user configuration survives (ACC-012). Within-session
  cycling (NEWPROD) remains the separate, history-preserving loop.

## 7. Slide-ready lines (pt-BR — presentation exception, do not translate)

Slide caption (2 lines; 33 visible tokens by the
`presentation/AGENT.md` §1 whitespace method — well under the
85-token design budget for the caption alone; the station's other
visible text still counts toward its own cap in the deck slice):

```text
Verde grátis resolve o produto; azul pago compara cupom e frete no orçamento do turno.
Loja fixa vai direto ao exato; aberto busca em todas — sucesso vira novo ciclo, falha volta honestamente.
```

Speaker line for the deck script (pt-BR, ~25s spoken):

> O orçamento é por turno: primeiro o verde, sem gastar nada, acha o produto exato; depois o azul gasta só onde muda a comparação — se a loja já está escolhida, confirma nela, se está aberta, compara todas com cupom e frete. Acertou, mostra o resultado e pode começar outro produto na mesma sessão; errou, volta antes do azul ou admite o limite sem inventar ranking.

## 8. Verification (filled at delivery; methods fixed here)

- **Render:** DONE — mermaid source extracted verbatim from §2 →
  local `mmdc` 11.12.0 (`/usr/local/bin/mmdc`, bundled Chromium)
  → `docs/assets/green-blue-flow.png` (1308×2888, final source
  with the RESET node). The PNG was viewed (Read tool) after each
  render before commit: all 18 nodes, every edge label (including
  the dashed "Nova conversa (reset)" edge into GREEN), and the
  loop-backs legible; no clipping or overlap. Clean, therefore
  committed.
- **Link check:** DONE (Plan 76 approach, throwaway script):
  `CHECKED 23 refs in docs/plans/79-green-blue-flow.md +
  docs/README.md:89-91 … HITS 0` (one SKIP: the pre-existing
  intentional `06-economic-viability.md` Missing register row —
  Plan 76 classification, untouched here; a whole-README naive run
  flags only that same known row).
- **Gates:** DONE — `./scripts/gates/check.sh` exit 0:
  `PASS test` (3254 passed, 29 skipped) / `PASS lint` /
  `PASS complexity` (0 at/over CRAP 10) / `PASS deps` (4/4) /
  `PASS duplication` (0.62% < 0.8) / `PASS mutation`
  (survived=0 unchecked=0), `CHECK_EXIT=0`. The run overlapped
  only docs edits (code zero-delta; `git status` proves the diff
  is docs-only). Verbatim lines in the PR body; this document does
  not self-certify.

## Handoff

```
goal: Plan 79 — diagram the human green/blue per-turn flow (GREEN free resolve -> FORK A/B paid -> converge -> D success widget/feed cycle / C failure pre-blue retry; RESET Nova conversa dashed edge into GREEN) as docs-only spec with state+budget tables, node->implementation mapping, flagged assumptions, pt-BR slide lines
acceptance: this file + docs/README.md §2 rows; no code, no features/**, no presentation/ edit; mermaid render-verified or honestly unrendered; check.sh exit 0
diff: docs/plans/79-green-blue-flow.md (new), docs/README.md (§2 rows 77/78/79), docs/assets/green-blue-flow.png (only if render clean)
gates: link-check hits 0 expected; ./scripts/gates/check.sh exit 0 expected (docs-only); render method/result in PR body — see §8
loops: 0 at spec time
pending: coordinator merges PR; later presentation slice may lift §7 lines into slides/script; P2-3 Sheet housing, lock-on-read, and A-budget allocation remain future slices (§5)
risks: fuzzy-search wording vs detail-only reality (ASM-2) · default-cap arithmetic starves fork-A shipping (§4) · OUTCOME/D/C are modelled, not coded branches (§5)
headline: green finds the product for free, blue spends one turn's cap where the comparison changes, success recycles the session into the next product, failure loops before blue or admits the limit honestly — and "Nova conversa" resets lock+history (config survives) from any point
```

## 9. ASM-6 correction (2026-12-15, Plan 77 §12.9)

ASM-6 is closed by the Plan 77 §12 budget discipline; the Fork A/Fork B
diagram semantics above are corrected as follows. The backend remains
prompt discipline under an unchanged hard guard — no backend cap change.

- **Fork B (store already chosen and selling the product):** call
  `store_applicable_coupons` for that store plus `shipping_quotes` only;
  never call `aggregator_coupons` on that path (0.03 + 0.02 = 0.05 USDC).
- **Fork A (no store chosen, or the chosen store does not sell the
  product):** call `aggregator_coupons` first (0.01 USDC), reserve
  0.02 USDC of shipping per finalist, and call
  `store_applicable_coupons` per store only when the remaining budget
  still covers that call (0.03 USDC) plus the reserved shipping. The
  gate is `remaining >= 0.03 + 0.02 × n_finalists` after the aggregator
  reservation; at the default 0.05 USDC per-turn cap the A path is
  therefore aggregator-only unless the user raises the cap.
- **Convergence:** the composed answer is presented within the cap;
  any ranking carrying an unverified or blocked term is labeled
  partial, never presented as full.
