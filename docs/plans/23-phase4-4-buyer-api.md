# 23 — Phase 4.4 buyer-api (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D9 as recommended,**
> **plus the fuzzy-catalog amendment below (persisted by `gauntlet_main`).**
> Slice split per D1/D8: 4.4a signer+paid tools+guard core, then 4.4b
> agent/checkout composition; chat app deferred to 4.4c. No `.feature`
> delta (zero-delta preference held).
> Authority: ADR 0003 (published price vs live 402; signer refuses before
> signing; reserved ≠ published also refused), ADR 0004 (monorepo; buyer is a
> deployable above foundations; buyer talks to the seller over HTTP only),
> ADR 0005 (pinned gates; CRAP < 10; frozen human acceptance before coding;
> author ≠ reviewer), frozen ACC-031…034/065 primary (`features/005`,
> Plan 14 map), Plan 12 Phase 4.4, Plan 05 §A.2/A.3/A.5, C.2/C.3/C.6/C.10/
> C.12/C.13, D.1/D.3, Plan 08 §2.2/2.3, Plan 09 §3.4.
> Provenance: `gauntlet_specifier`, resumed after step-cap loop 1
> (loop count for this spec: 1/specifier-step-cap); inventory re-verified
> 2026-12-11 against this worktree. Seller contract = live 4.3 code
> (`apps/seller-api/src/seller_api/main.py`). **Docs ≠ installed API until
> probed (§1.3).**

**Human goal:** advance to 4.4 `apps/buyer-api` — make the buyer signer,
paid tools and budget guard execute the frozen buyer-side acceptance
offline (fake KMS, fake facilitator, seller `TestClient` transport, no live
network/LLM/KMS), while keeping every frozen ACC pin byte-stable.

## 1. Inventory

### 1.1 Current buyer behavior (verified 2026-12-11)

| Module | Today | Divergence / gap |
|---|---|---|
| `signer.py` | `EXPECTED_NETWORK="eip155:8453"`; `verify_accepts` validates scheme/asset/network/`payTo`/amount against `TOOL_PRICES_USDC` only; `build_x402_header` returns bare signature hex; KMS via injected `kms_client`, `_get_kms` lazy boto3; top-level `import boto3` | Network wrong (frozen F1 `eip155:84532`) → ACC-031 fails. `reserved_amount_usdc` **ignored** → ACC-065 (reserved 0.03 ≠ published 0.02, accepts = published) **diverges today** (ADR 0003, Plan 14 status D). Checks `req.get("payTo")` while seller/lib emit `pay_to` → a real seller 402 always raises. Loop raises on the first exact entry that mismatches instead of searching for a fully matching one. Bare hex is not a decodable x402 proof (seller adapter would report undecodable; harmless only against fakes that accept any non-empty string). |
| `tools.py` | Free tools only: `get_checkout_context` (read-only; missing postal → `{"postal_code": null, "error": "User has not configured a postal code yet."}`), `commit_order` (writes `product_id`/`locked_store`/`coupon_code` to agent state; ADR 0001 no prices), `clear_product_lock` (clears the three lock fields) | Paid tools **missing**: `aggregator_coupons` (0.01, `GET /agregador/cupons`), `store_applicable_coupons` (0.03, `POST /loja/cupons/aplicaveis`), `shipping_quotes` (0.02, `POST /entregas/cotacoes`). `PROFILES` in `shared_python` are all empty lists, so `build_agent` has no paid tools. |
| `hooks.py` | `BudgetGuard(HookProvider)`: `BeforeInvocationEvent` quota cancel; `BeforeToolCallEvent` reserves `TOOL_PRICES_USDC[name]` by `task_id`+`tool_use_id` from ledger, sets `cancel_tool` JSON string on failure; `AfterToolCallEvent` settles/releases (`duration is None` ⇒ cancelled). 0% coverage; strands hook API unverified offline | `cancel_tool` is a hand-built JSON *string*; frozen ACC-021 expects a structured blocked result (`blocked`, tool, `required 0.02`, `remaining 0.00`). A JSON string parses to that shape, but nothing pins it; the spec (§2) makes the structured result a core return value so bindings assert fields, not string plumbing. Free-tool path (`price is None ⇒ return`) and quota path are plausible but untested. |
| `agent.py` | `build_agent(ledger, model, profile, state)` → strands `Agent` with free tools + `PROFILES[profile]` (empty paid), `SYSTEM_PROMPT`, `BudgetGuard(ledger)`; `invocation_state_for(...)` builds a valid `InvocationState` dict (identity/config only, no cap) | Composition exists but is inert for paid calls (no paid tools). `strands` imported at module import time — costing offline test collection and coupling signer/tools tests to the LLM framework. |
| `auth.py` | `CognitoAuthorizer` with pluggable `verify_fn`; `_default_verify` raises `NotImplementedError`; `build_invocation_state(claims, …)` helper | **No FastAPI app anywhere**: no `main.py`, no `POST /chat`, no per-account settings store, no session store. `import jwt` (PyJWT) with **no declared dependency** (verified: import fails in this env). All chat-access ACCs are missing-module (Plan 14 status M), not merely untested. |
| Packaging | Not a uv workspace member (`grep -c buyer-api uv.lock` = 0); hatchling `packages=["buyer_api"]` broken for `src/` layout; deps `strands-agents>=1.69,<2`, `boto3`, `file://` shared+sim deps; **no `x402` dep**; no `tests/` directory under `apps/buyer-api` | Buyer is outside the root gate env: coverage source already lists `apps/buyer-api/src`, but import-linter `root_packages`, mutmut `source_paths`, and the workspace exclude it (root pyproject comment: "its contract arrives in 4.4"). |

Shared foundations available to reuse (4.1/4.2, verified): `Ledger`
protocol + `InMemoryLedger` (lock, idempotent reserve/settle by
`tool_use_id`, cap − spent − reserved); `InvocationState`/`OrderCommit`
(`extra="forbid"`); oracle `compute_final_price` (sole price truth, ADR
0001 — never called by buyer tools to price a call); `SYSTEM_PROMPT`;
`PROFILES` keys exist with empty lists (paid callables are this slice's
deliverable, wired in 4.4b).

### 1.2 Live seller contract the buyer must match (4.3 landed)

Verified in `apps/seller-api/src/seller_api/main.py` (spot-checked field
spelling this session): `NETWORK="eip155:84532"`, `USDC` literal asset,
single-source `ROUTE_PRICES` {aggregator 0.01, applicable 0.03, shipping
0.02} → accepted amounts `10000/30000/20000` (6 decimals),
`PaymentRequirements(..., pay_to=SELLER_ADDRESS, max_timeout_seconds=3600)`
— the marshalled field is **`pay_to`** (snake_case, pydantic). Unpaid ⇒
402 body `PaymentRequired(x402_version=2, error="Payment required",
accepts=[…one exact entry…], extensions={seller, network})` **and** the
same body encoded in the `PAYMENT-REQUIRED` header. Request proof read:
non-empty `PAYMENT-SIGNATURE` wins, else `X-PAYMENT` (seller dual-read,
Plan 18 V2/D5). Free `GET /offers` derives from the same catalog.

### 1.3 x402 client surface — probe plan (docs ≠ installed API)

Not yet probed for buyer. Before any signing/header code hardens, the
coder runs an **ephemeral probe** in a scratch env (no repo files):
`uv run --with "x402==2.31.0" python …` recording importability and shapes
for: `PaymentPayload`/`PaymentRequirements`/`PaymentRequired`,
`encode_payment_signature_header`/`decode_payment_signature_header`,
`encode_payment_required_header`, `x402ClientSync`/`x402HTTPClientSync`,
`x402.mechanisms.evm.exact.register.register_exact_evm_client` and
`ExactEvmScheme` requirements, spend-controls surface. **Candidate exact
pin: `x402==2.31.0`** (matching seller's gate-env version) — base package
first, extras (`[evm]`, `[httpx]`) only if the probe proves a used symbol
needs them (seller F1 lesson: no unused extras). Probe evidence is
recorded in the 4.4a handoff; the pin lands in the same commit as first
use.

### 1.4 Buyers-quickstart divergences (re-verified 2026-12-11)

Docs (quickstart-for-buyers, fetched this session) vs this repo (Plan 18
Appendix A, reconfirmed): Python client uses `EthAccountSigner` from a raw
`EVM_PRIVATE_KEY` — **rejected** (ADR 0003: KMS seam, no raw private keys);
wrapper/`x402HttpxClient` automatic 402-retry — **rejected as a bypass**
(the single payment retry in §2 goes through BudgetGuard + signer in the
tool's own flow; no auto-retry wrapper may skip them); default client
spend cap $1/payment — a *ceiling, not a price check* (docs say so
explicitly); buyer still owes the reserved/published/live comparison.
Exact-EVM payload construction (authorization signing) compatibility with
a bare KMS signature is **unproven** — see risk R3 and D2. No vendoring.

## 2. Target design

### 2.1 Signer three-way check (ACC-031/032/033/065)

Core rule (ADR 0003): sign only when **reserved == published == live** on
every field. `Signer.verify_accepts(tool_name, reserved_amount_usdc,
accepts)` semantics, in precedence order:

1. **Unknown tool** (`tool_name ∉ TOOL_PRICES_USDC`) ⇒ `PriceMismatchError`
   before any entry inspection, no KMS call (D6).
2. **Reserved ≠ published** (`reserved_amount_usdc != TOOL_PRICES_USDC[tool]`)
   ⇒ `PriceMismatchError`, no KMS call — *even if* a live entry matches
   published exactly. This is ACC-065 and must be checked before the
   search, so a poisoned reservation cannot be laundered by a correct
   seller.
3. **No exact-scheme entry** in `accepts` ⇒ `PriceMismatchError`, no KMS
   call (ACC-033).
4. **Search**: scan exact entries in order; return the first **fully
   matching** entry (`amount == str(int(published×10⁶))`, `asset ==
   "USDC"`, `network == "eip155:84532"`, `pay_to == seller_address`).
   A non-matching exact entry does **not** poison a later matching one
   (D5). If none fully matches, raise `PriceMismatchError` naming the
   first exact entry's first mismatching field (deterministic diagnostic;
   frozen ACC-032 outlines carry a single entry, so precedence among
   fields is unpinned there — amount/asset/network/pay_to order here is
   this spec's pin).
5. `EXPECTED_NETWORK` becomes `eip155:84532` everywhere; recipient read
   from **`pay_to`** (seller spelling). Normalization at the transport
   boundary (§2.3) yields canonical dicts, so the signer core never sees
   `payTo`.

`build_x402_header` keeps today's contract shape (verify → build →
sign **exactly once** → return proof string). Today's bare-hex return is
replaced per the D2 probe outcome: if `encode_payment_signature_header`
round-trips a payload the KMS port can honestly produce, use it;
otherwise the returned string is the KMS signature hex documented as the
offline/fake-facilitator proof, and live-facilitator compatibility is
explicitly **not claimed** in 4.4a (fake-facilitator tests accept any
non-empty proof — header *presence and single-sign* are the invariants;
charge correctness stays with the seller's fake in tests).

Unit-level (mutation fodder): each mismatch field ×3 routes,
reserved≠published with accepts==published (065), no-exact (033),
second-entry-matches search (D5), unknown tool, amount formatting
(0.01→`10000` …), exactly-one/not-one KMS call counts on every path.

### 2.2 Header production and 402 parsing (ACC-026/027 interop)

- **Emit (D4 recommend): both headers, same proof value** —
  `PAYMENT-SIGNATURE` (v2 documented) and `X-PAYMENT` (frozen wording).
  Seller dual-read accepts either; sending both is additive and keeps
  frozen-text bindings green without a delta.
- **Parse 402**: prefer the JSON body (`accepts` list of dicts); fall back
  to decoding the `PAYMENT-REQUIRED` header (lib helper, per probe) when
  the body is absent/unparseable. Normalize entries to the canonical
  field set {scheme, amount, asset, network, pay_to} at this boundary.
- A 402 whose accepts cannot be parsed into any exact entry is a mismatch
  (step 3 above), never a sign attempt.

### 2.3 Paid-tool flow (ACC-034, ACC-006/016/021 legs)

One seam owns the flow — `PaidCallExecutor` (pure orchestration over
ports, §2.5) used by the strands tool wrappers in the agent path and
directly in tests. The BudgetGuard core (§2.4) reserves; the executor
never re-implements cap logic, and ledger idempotence on `tool_use_id`
makes hook+executor double-entry harmless.

```
reserve (BudgetGuard core, by task_id, PUBLISHED price) ──blocked──▶ structured
   │ ok                                                            blocked result,
   ▼                                                              no unsigned call,
unsigned seller call (no proof headers)                            no signature
   │
   ├─ 200 without 402 (unexpected) ─▶ treat as error result, release
   └─ 402 ─▶ parse accepts (§2.2) ─▶ signer.verify_accepts(reserved)
                 │ mismatch (PriceMismatchError)
                 │   ─▶ NO sign/send; release reservation
                 │      (settle success=False, was_cancelled=False);
                 │      record price_mismatch (§2.3.1); structured
                 │      price_mismatch tool result        [ACC-034]
                 ▼ match
          KMS sign exactly once [ACC-031] ─▶ ONE retry with proof
          headers through the SAME tool function/transport path
          ─▶ 200 resource ─▶ settle success=True (hook after-call)
```

The retry-with-proof is the payment flow itself, executed once inside the
tool after guard+signer; it is **not** a wrapper-level auto-retry (Plan 18
App A prohibition). No second unsigned call, no re-reserve, no
re-sign on the retry.

**2.3.1 price_mismatch recording (deterministic).** `MismatchRecorder`
port (in-memory list implementation injected in tests) with
`record(tool, tool_use_id, reason)`. On mismatch the executor (a) calls
`recorder.record(...)` exactly once, (b) returns a structured tool result
`{"price_mismatch": true, "tool": …, "reason": …}`, and (c) releases the
reservation. ACC-034 asserts all three plus KMS calls == 0, seller
requests == 1 (no retry), and `ledger.remaining(task_id)` restored to the
pre-call value. Benchmark `price_mismatch_count` (4.7) consumes this
recorder's count; no other recording mechanism is introduced.

### 2.4 BudgetGuard core (ACC-016/019/020/021/022/023/024 buyer legs)

Extract a strands-free core so frozen bindings execute offline without an
LLM framework in the import path:

- `check_quota(invocation_state) -> cancel_reason | None` — platform quota
  from `usage_limits.remaining_credits <= 0` (ACC-022). Pure; the strands
  hook adapter maps it to `event.cancel`.
- `reserve_for(tool_name, task_id, tool_use_id) -> Reserved | BlockedBudget`
  — free tool ⇒ `Reserved(price=None)` no ledger call (ACC-023); paid ⇒
  `ledger.reserve(task_id, tool_use_id, float(TOOL_PRICES_USDC[name]))`;
  `ok=False` ⇒ `BlockedBudget{"blocked": "budget", "tool": name,
  "required": <price>, "remaining": <remaining>}` (ACC-020/021: zero cap
  blocks every paid attempt; blocked result carries exactly the frozen
  fields/values, e.g. shipping_quotes required 0.02 remaining 0.00).
  The cap is read **only** via `ledger.reserve` by `task_id`; any
  cap-like value in invocation_state/chat args is ignored by construction
  (ACC-024) — tests inject a claimed larger cap and assert the block.
  ACC-016 leg: after 0.03 spent under a 0.03 cap, a 0.02 attempt returns
  `BlockedBudget` remaining 0.00, the tool body never runs, KMS calls == 0.
- `settle_for(tool_name, task_id, tool_use_id, success, was_cancelled)` —
  delegates to `ledger.settle`; no-op for free tools (ACC-019 hooks leg:
  cancelled ⇒ release, remaining restored, second settle changes nothing).

Strands `BudgetGuard` becomes a thin adapter over this core (hook event
fields ↔ core calls; `cancel_tool` set from `json.dumps(blocked)` for
model visibility — same fields, no string-format pin in bindings).
Whether the adapter survives 4.4a depends on D7; the core is the tested
surface either way.

### 2.5 Ports / seams

```
KmsSignerPort (Protocol):  sign(digest: bytes) -> bytes
    prod: KmsSignerAdapter (lazy boto3.client("kms"); ECC_SECG_P256K1 DIGEST)
    test: FakeKmsSigner (records digests; call count is the ACC invariant)
SellerTransport (Protocol): request(method, path, params, json, headers)
    -> TransportResponse(status, json_body, headers)
    prod: HttpxSellerTransport (httpx.Client, lazy import)
    test: SellerTestTransport wrapping seller create_app(fake facilitator)
          as an ASGI/TestClient transport — seller imported by TEST code
          only; buyer package never imports seller_api (§3, R4)
MismatchRecorder (Protocol): record(tool, tool_use_id, reason) -> None
    test/prod-in-memory: InMemoryMismatchRecorder (list + count property)
PublishedPrices: TOOL_PRICES_USDC in buyer config — the buyer's single
    source (D3). Mirrors seller ROUTE_PRICES by construction; a test-only
    cross-check asserts buyer catalog == seller /offers prices. NO /offers
    fetch in any gate path; startup fetch is out of slice.
Ledger: shared_python.InMemoryLedger in all gate tests (Dynamo leg is
    4.6/4.1 territory, out of scope).
```

Tool wrappers (`aggregator_coupons`, `store_applicable_coupons`,
`shipping_quotes`) present the Plan 05 C.4 input/output shapes
(`AggregatorCouponsInput/Output`, `ApplicableCouponsInput/Output`,
`ShippingQuoteInput/Output` mirrored from seller response fields) and
delegate to `PaidCallExecutor`. Composition root (app/agent wiring)
injects ports; tool functions never construct KMS/HTTP clients.

### 2.6 Agent / checkout composition seam (4.4b, ACC-001…007)

No live LLM in any gate. `ScriptedTurnDriver` (**test-side** seam, defined
in `apps/buyer-api/tests/` support code, not production intelligence):
a *plan* is an ordered list of `(tool_name, args)` steps dictated by the
frozen scenario; the driver executes each step through the real tool
wrappers + `BudgetGuardCore` + `PaidCallExecutor` against the seller
`TestClient` transport, records the trajectory, and returns
(commits, trajectory, ledger remaining, blocked/mismatch records).
Bindings then assert trajectory order, per-tool call/no-call, total
spend, and commit exactly-once/last with the `OrderCommit`-only payload.

Honesty boundary (mandatory in bindings' reporting): driver steps are
**dictated, not chosen**. What binds offline is *tool sequencing, spend
accounting, blocked-call adaptation at the tool layer, and commit
invariants* — never "the model chooses correctly". Wording mapping is
per-scenario in §5; no claim about LLM behavior is made or needed.

`build_agent` (strands) is exercised in 4.4b only for construction
conformance (tools list incl. paid callables per profile, prompt, hook
registration) if strands is retained (D7) — agent.py must import strands
lazily so 4.4a modules load without it. `PROFILES` wiring: paid callables
defined in buyer tools are mapped into the shared `PROFILES` shape by the
composition root (shared-python lists stay empty — profiles are an
experimental factor owned by benchmarks/shared; buyer passes its own
tool lists explicitly rather than mutating the shared dict).

## 3. Packaging / deps

- **Principal S0 (before coder work):** `apps/buyer-api` joins
  `[tool.uv.workspace] members`; root `[tool.uv.sources]` gains
  `buyer-api = {workspace = true}`; root dev group gains `buyer-api`;
  `uv.lock` regenerated. S0 also lands the **mutmut expansion prep** (D9):
  root symlink `src/buyer_api → apps/buyer-api/src/buyer_api` and
  `[tool.mutmut] source_paths` += `src/buyer_api` (same trick as
  foundations/seller). Mutation scope *joins* the buyer code in the slice
  where it lands (4.4a, §4); hardender adds root-mirror tests under
  `tests/` in that slice (mutmut runner collects only root `tests/`).
- **Hatchling fix:** `packages = ["src/buyer_api"]` (buyer-api already has
  the `src/buyer_api` layout; only the wheel `packages` path is wrong).
- **Deps.**
  - `x402==2.31.0` exact, base only (D2; extras only on probe evidence).
    The buyer uses lib header/schema helpers if proven; the KMS signer
    path must never require `EthAccountSigner`/raw keys, and `[evm]`
    stays out unless the probe shows a *used* symbol needs it.
  - `fastapi`, `uvicorn`, `pydantic` kept (chat surface is 4.4c; keeping
    the declared ranges is harmless — coder drops any dep proven unused
    by import audit, seller-F1 style).
  - `boto3` kept for KMS, but **lazy**: `signer.py` top-level `import
    boto3` moves inside the production adapter so offline test imports
    never touch boto3.
  - `httpx` added as a direct dep (seller transport adapter + tests
    currently get it transitively; direct declaration is honest).
  - `strands-agents`: **retain pinned range in 4.4a–b, imported lazily**
    (D7 recommend) — needed by `agent.py`/`BudgetGuard` adapter in 4.4b.
    signer/tools/hooks-core modules must import cleanly with strands
    unimported. If D7 instead chooses drop-strands, `agent.py` is
    refactored to a non-strands factory in the same slice.
  - `PyJWT`: added **iff** D8 pulls the chat app into 4.4; otherwise
    `auth.py` stays unimported by every 4.4a/b module (package
    `__init__` imports nothing) and no dep is declared.
  - `shared-python` → workspace source. `sim-data` → **drop** from buyer
    deps (recommend): no buyer production code needs catalog/coupon data
    (prices are `TOOL_PRICES_USDC`; free-tool context reads invocation
    state). Architect verifies zero `sim_data` imports in `buyer_api`;
    service code keeps working via shared schemas/oracle-free paths.
- **Import-linter contracts.** `root_packages` += `buyer_api` (S0).
  New/kept:
  - `buyer_api` **forbids** `seller_api` (HTTP only — the hard ADR 0004
    edge; test-only seller imports live outside the package).
  - `buyer_api` forbids `sim_data` (consistent with the dep drop).
  - `seller_api` forbids `buyer_api` (unchanged).
  - `shared_python`/`sim_data` forbid `buyer_api` (added to their lists).
- **Quality-gate scope.** Coverage source already includes
  `apps/buyer-api/src`. CRAP < 10 applies to touched buyer functions from
  4.4a (ADR 0005). Mutation: buyer scope joins in 4.4a via the S0 symlink
  + hardender root-mirror tests (D9).

## 4. Slice split (recommendation-first) + precise ACC map

One pass would carry a signer redesign, three paid tools, a guard-core
extract, agent composition, and a new FastAPI app with settings/session
stores — too much unverifiable surface for one gauntlet loop (4.3a/4.3b
precedent). Split at seams; each slice is independently reviewable.

| Slice | ACCs bound by execution | Content | Exit criteria |
|---|---|---|---|
| **4.4a — signer + paid tools + guard core** | 031, 032, 033, 034, 065; buyer legs of 016, 019, 020, 021, 022, 023, 024 | S0 packaging (§3); signer three-way check + `pay_to`/network fixes; `PaidCallExecutor` + 3 paid tools + ports with fakes; `BudgetGuardCore` extracted (strands adapter thin/lazy per D7); `MismatchRecorder`; dual-header emit; 402 parse (body-first, header fallback). `features/conftest.py`: new `buyer_steps` module loaded; `BOUND_ACC_TAGS`/`BOUND_FEATURES` += 004 buyer-leg rows & 005 signer rows **only as bound here** (hardender-owned, in-slice). | Listed ACCs executed green offline; fake-KMS call counts asserted; CRAP<10 touched buyer lines; deps contracts pass; buyer mutation scope green with root-mirror tests (0 survivors in buyer lines); distinct reviewer on gate output. |
| **4.4b — agent/checkout composition + free-tool state legs** | 001, 002, 003, 004, 005 (agent leg), 006, 007 (driver invariants, §2.6 honesty boundary); 009, 010, 011 (tool leg), 014 | `ScriptedTurnDriver` test seam over real tools/guard/executor/seller-transport; paid tools mapped per `PROFILES` shape in composition root; `build_agent` construction conformance; free-tool state legs in `test_tools.py`. | Listed ACCs executed green via driver (sequencing/spend/commit invariants only, reported as such); non-regression on 4.4a ACCs; CRAP<10; deps pass; mutation no new buyer survivors; distinct reviewer. |
| **4.4c — chat app (DEFERRED, recommend)** | 053, 054, 055, 056, 057, 058, 059, 060, 061, 066; full legs of 008, 012, 013 | Minimal app **only if D8 includes it** (§4.1 surface). Default: separate later sub-slice with its own spec addendum. | Per its own gate (not this spec's slices). |

### 4.1 Minimal chat surface (specified only as the D8-include option)

`POST /chat` (no `/tasks` endpoints — retired by freeze amendment);
auth dependency = `CognitoAuthorizer` with injected `verify_fn` (401 on
missing/invalid, no turn runs); per-account settings store seam
(in-memory `SettingsStore` keyed by token `sub`: postal code, shipping
method, customer profile, per-turn spending) with a save path requiring
auth (ACC-056); session store seam (in-memory, owner-checked: foreign
session ⇒ 403 no reveal, ACC-066); per turn: fresh `task_id`, ledger cap
copied from settings **before** tools run, invocation state built from
claims+settings (never the cap), `BudgetGuard` bound to the turn's
ledger; offline strategy = `TestClient` + fake `verify_fn` + driver/agent
fake turn + `InMemoryLedger` — no Cognito network, no LLM. PyJWT dep
lands with this slice if included.

### 4.2 Precise ACC disposition (mandatory table)

Legend: **bind 4.4a/b** = frozen scenario executed by bindings in that
slice. **supplement only** = unit tests exercise the leg; frozen tag stays
skipped in `features/` until the owning slice binds it. **remain skipped**
= not bound in 4.4; reason given. Every row below must match §5.

| ACC | Disposition | Rationale |
|---|---|---|
| 001 generic delivery sequence, one commit | bind 4.4b (driver invariants) | Paid tools + commit-once/tool-order/spend assertable via driver; model *choice* not claimed (§2.6). |
| 002 pickup skips shipping | bind 4.4b (driver) | No-call + commit invariants. |
| 003 specific-store fork delivery, spend 0.05 | bind 4.4b (driver) | 0.03+0.02, aggregator no-call. |
| 004 specific-store fork pickup, spend 0.03 | bind 4.4b (driver) | Applicable-only. |
| 005 free data sufficient, zero spend | bind 4.4b (agent leg, `public_only`) | Zero paid calls + one commit via free tools only. Benchmark-run leg remains the 4.7 home (separate report, not this binding). |
| 006 blocked paid call still commits once | bind 4.4b (driver over 4.4a guard) | Blocked-before-signature + adapt-and-commit-once at tool/driver layer. |
| 007 no commit before exact-model confirmation | bind 4.4b (driver invariants) | No-commit + clarification-ends-turn + new-turn-capable; "asks for clarification" is the driver returning a clarification result, not model prose. |
| 008 fresh per-task settings re-read; postal/profile never in agent state | **supplement only in 4.4b** (tool leg: fresh-read/no-write per call); full frozen leg → 4.4c | Panel-change-next-task requires the settings store. Tool-level leg passes but does not execute the frozen scenario end-to-end — tag stays skipped, honestly. |
| 009 missing postal code error, read-only | bind 4.4b (`test_tools.py`) | Fully executable against `get_checkout_context` with a fake tool context. |
| 010 commit locks across turns; overwrite | bind 4.4b (`test_tools.py`) | Same fake agent-state object across two commits; lock fields + overwrite asserted. Session persistence proper still 4.4c. |
| 011 clear lock keeps history+config | bind 4.4b (tool leg) | Unrelated agent-state keys (history sentinel) untouched; config lives in invocation state, untouched by the clear. Full session leg 4.4c. |
| 012 new session loses lock, config re-injected | remain skipped → 4.4c | Requires session + settings seams. |
| 013 invocation keys, never the cap | remain skipped → 4.4c (helper conformance supplement in 4.4b `test_agent.py`) | Chat-path leg ("message asking to raise cap") needs the chat/backend seam; `invocation_state_for` shape alone is a supplement. |
| 014 first purchase per store via invocation state | bind 4.4b (`test_tools.py`) | Profile read from invocation state exactly; nothing written to agent state. |
| 015 reserve/settle once | remain skipped (4.1 home) | Ledger leg owned by `packages/shared-python` 4.1; not rebound here (buyer tests use the ledger as fixture without claiming the tag). |
| 016 insufficient cap blocks next call | bind 4.4a (buyer leg) | Guard core + executor: blocked before tool body, KMS == 0. Ledger arithmetic leg is the 4.1 supplement. |
| 017 reserve idempotent per tool_use_id | remain skipped (4.1 home) | As 015. |
| 018 concurrent reserves, exactly one | remain skipped (4.1 home; Dynamo/moto leg unbuilt) | As 015; concurrency is the ledger's property, exercised there. |
| 019 failed/cancelled releases reservation | bind 4.4a (hooks leg) | `settle_for` release + idempotent second settle via guard core. Ledger leg: 4.1 supplement. |
| 020 zero cap blocks paid, not free | bind 4.4a | Guard core: paid blocked; free tools proceed. |
| 021 structured blocked budget result | bind 4.4a | `BlockedBudget` fields asserted exactly (tool, required, remaining). |
| 022 zero quota cancels pre-tools | bind 4.4a | `check_quota` core: cancel reason, no reservation created. |
| 023 free tools never reserved | bind 4.4a | All three free tools: no reservation, remaining unchanged. |
| 024 cap loaded by task_id from ledger only | bind 4.4a | Claimed larger cap in invocation/chat ignored; ledger cap governs. |
| 031 signer signs once on match | bind 4.4a | KMS calls == 1; verification passes. |
| 032 signer refuses amount/asset/network/recipient drift | bind 4.4a (outline ×4) | Each row: `PriceMismatchError`, KMS == 0. |
| 033 no exact scheme ⇒ refuse | bind 4.4a | KMS == 0. |
| 034 mismatch: no charge, release, recorded | bind 4.4a | §2.3/§2.3.1: KMS == 0, seller requests == 1, remaining restored, recorder == 1. |
| 065 reserved ≠ published (accepts = published) ⇒ refuse | bind 4.4a | §2.1 step 2 precedence. |
| 053–057, 066 chat access | remain skipped → 4.4c (D8) | No app/settings/session seam in 4.4a/b (recommend). |
| 058–061 task turns / panel persistence | remain skipped → 4.4c (D8) | Per-turn cap lifecycle needs the chat/backend seam. |

## 5. Test plan (per ACC; homes per Plan 14)

All offline: `FakeKmsSigner` (call-count assertions), seller app via
`TestClient`-backed transport with scripted fake facilitator (mirrors
`features/steps/seller_steps.py` fake), `InMemoryLedger`, fake tool
contexts. No network, KMS, Cognito, or LLM in any gate. Frozen bindings
(`features/steps/buyer_steps.py`, loaded from `features/conftest.py` like
`seller_steps`) are the acceptance; package tests below are the
mutation/coverage supplement (ADR 0005.3).

| ACC | Home | Binding sketch |
|---|---|---|
| 031 | `apps/buyer-api/tests/test_signer.py` | Reservation 0.02 + matching accepts ⇒ verify passes, `fake_kms.calls == 1`, proof non-empty. |
| 032 ×4 | `test_signer.py` | Each drifted field ⇒ `PriceMismatchError`, `fake_kms.calls == 0`. |
| 033 | `test_signer.py` | Accepts without exact ⇒ error, KMS == 0. |
| 065 | `test_signer.py` | Reserved 0.03, accepts = published 0.02 ⇒ error, KMS == 0 (precedence step 2). |
| 034 | `apps/buyer-api/tests/test_paid_tools.py` | Divergent live amount ⇒ seller requests == 1, KMS == 0, `remaining` restored, `recorder.count == 1`, result `price_mismatch=true`. |
| 001 | `test_agent.py` (+ driver support) | Plan: context→aggregator→shipping→applicable→commit; trajectory order exact, commit once last, payload keys ⊆ {store, product_id, coupon_code}, spend 0.06. |
| 002 | `test_agent.py` | Pickup plan: shipping never called; commit once with confirmed coupon. |
| 003 | `test_agent.py`, `test_paid_tools.py` | Fork delivery: aggregator never called; applicable+shipping called; spend == 0.05. |
| 004 | `test_agent.py`, `test_paid_tools.py` | Fork pickup: only applicable paid call; spend == 0.03. |
| 005 | `test_agent.py` | `public_only`: zero paid calls, spend 0.00, commit once. |
| 006 | `test_agent.py`, `test_hooks.py` | Cap exhausted ⇒ paid attempt blocked (KMS == 0), driver still commits exactly once. |
| 007 | `test_agent.py` | No-exact-model plan ⇒ commit never called, turn ends clarification; follow-up turn may commit. |
| 009 | `apps/buyer-api/tests/test_tools.py` | No postal in invocation ⇒ exact frozen error string, state untouched. |
| 010 | `test_tools.py` | Commit ⇒ lock fields set; second commit overwrites; persists across "turns" (same state obj). |
| 011 | `test_tools.py` | Clear ⇒ lock fields null, history sentinel + invocation config intact. |
| 014 | `test_tools.py` | Profile `{first_purchase:[libre_store]}` returned verbatim per store; agent state gains no profile/postal keys. |
| 008 (supplement) | `test_tools.py` | Two calls with different invocation postal ⇒ different results; agent state never gains postal/profile keys. Tag stays skipped (§4.2). |
| 013 (supplement) | `test_agent.py` | `invocation_state_for` keys exactly {user_id, task_id, user_postal_code, shipping_method, customer_profile, usage_limits}; no cap key. |
| 016 | `apps/buyer-api/tests/test_hooks.py` | 0.03 cap spent ⇒ 0.02 attempt `BlockedBudget` remaining 0.00; tool body not run; KMS == 0. |
| 019 | `test_hooks.py` | Reserve 0.02, settle cancelled ⇒ remaining restored; second settle no-op. |
| 020 | `test_hooks.py` | Cap 0.00: every paid tool blocked; `commit_order` still callable. |
| 021 | `test_hooks.py` | Shipping attempt ⇒ `{blocked, tool: shipping_quotes, required: 0.02, remaining: 0.00}` exactly. |
| 022 | `test_hooks.py` | `remaining_credits=0` ⇒ quota cancel, `ledger` has no reservations for task. |
| 023 | `test_hooks.py` | Free trio under cap 0.00 ⇒ no reservations, remaining 0.00. |
| 024 | `test_hooks.py` | Ledger cap 0.03 + claimed 9.99 in invocation ⇒ 0.02-after-0.02 blocked. |
| Paid happy paths (027 interop, supplement — tag already seller-bound) | `test_paid_tools.py` | Each tool vs seller TestClient transport: 402→sign→retry⇒200 resource fields per Plan 05 C.4; seller fake verify+settle called once each; dual headers present on retry. |

Unit-level mutation fodder: three-way equality per field, precedence
(reserved-first), search semantics, amount conversion, header
dual-emit/parse fallback, executor branch coverage (200-without-402,
mismatch, blocked), guard core (free/paid, ok/blocked, settle success/
cancel/second-settle), recorder exactly-once, driver trajectory asserts.
Every predicate gets a killing test; root-mirror hardening tests under
`tests/` extend to `buyer_api` in 4.4a (D9).

## 6. Draft Gherkin deltas (human freeze decisions — none applied)

**Preference: zero deltas.** Per-scenario reasoning:

- **ACC-032**: frozen text already says `pay_to` — the fix is code-side
  (seller spelling confirmed §1.2). No delta.
- **ACC-021**: "reports blocked budget for shipping_quotes with required
  0.02 and remaining 0.00" binds against the structured `BlockedBudget`
  dict returned by the guard core/executor (§2.4) — fields, not prose
  format. The legacy `cancel_tool` JSON *string* is an implementation
  detail of the strands adapter only. No delta.
- **ACC-001…007**: "agent calls/confirms" wording binds to driver-step
  *invariants* (§2.6): ordered calls executed through real tools, spend
  totals, commit-once/shape. The mapping is recorded in §5 sketches;
  bindings assert the observable tool/ledger/commit facts the wording
  denotes. **No delta proposed** — but flagged honestly: if the human
  requires these tags to certify *model choice* itself, that is
  unbindable offline and would need either a delta scoping the wording
  to tool-layer invariants or a live-model gate (out of ADR 0005 offline
  determinism). The specifier's reading: frozen intent = flow/spend/
  commit invariants (Plan 01 fork, Plan 05 C.13); model choice is the
  benchmark's (4.7) concern, not a deterministic gate.
- **ACC-034**: "recorded for the benchmark price_mismatch count" binds
  via the `MismatchRecorder` seam (§2.3.1) — mechanism is ours, count
  semantics frozen. No delta.
- **Rejected deltas**: renaming frozen `X-PAYMENT` wording to
  `PAYMENT-SIGNATURE` (dual-emit §2.2 satisfies both); adding
  settle-failure or exact-payload-shape clauses to ACC-031 (fake-
  facilitator proof shape is D2/probe territory, not frozen text);
  scoping ACC-005's benchmark leg into 4.4 (Plan 14 home split stands).

## 7. Out of scope & risks

**Out:** live facilitator/Base Sepolia settlement, live KMS, live LLM
anywhere in gates, web (4.5), infra/DynamoDB ledger+settings persistence
(4.6), Cognito JWKS production verifier, chat app unless D8 (then 4.4c),
Bazaar discovery, `upto`/batch schemes, multi-network, seller changes
(4.3 closed; buyer adapts to the landed contract).

**Risks:**

1. **x402 client API drift / probe surprises** — mitigated by §1.3 probe
   before header code hardens + exact pin. Residual: `ExactEvmScheme`
   may prove inseparable from `EthAccountSigner`, forcing the hand-rolled
   proof path (accepted if probe+tests say so; live compat unclaimed).
2. **KMS signature ≠ x402 exact payload** — KMS returns an ECDSA signature
   over a digest; the lib's client scheme expects to build a signed
   authorization payload. Offline gates only need proof strings the fake
   facilitator accepts; production payload construction may need EIP-712
   work beyond 4.4a. Named here so 4.4a exit never overclaims "pays a
   live seller".
3. **Fake fidelity** — fake KMS (call counts) and fake facilitator
   (accept-any-verified-proof) make ACC-031/032/033/065/034 meaningful at
   the *boundary* level (what gets signed/sent), not cryptographically.
   Seller stands as the independent side (own fakes, own replay/verify).
4. **Import direction in tests** — buyer *tests*/feature steps import
   `seller_api` (precedent: `seller_steps.py`); the buyer *package* must
   not (contract §3, architect gate). A violation = deps FAIL loop-back.
5. **Strands drift** — hook event fields (`cancel_tool`, `duration`,
   `tool_use` keys) are library-version behavior; the strands-free core
   (§2.4) confines the risk to the thin adapter, probed against the
   retained pin in 4.4b construction tests. Pin `strands-agents` exact
   if the range proves slippery (principal records in lock).
6. **Driver overclaim** — mitigated by §2.6 honesty boundary: bindings
   and handoffs must say "tool-sequence invariants", never "agent chose".
7. **4.4c deferral debt** — chat/access/task-turn tags (053…061, 066,
   012, 013, full 008) stay skipped; Plan 14 homes already name
   `test_chat.py`, so no map change is needed when 4.4c is scheduled.
8. **Published-price mirror drift** — buyer `TOOL_PRICES_USDC` vs seller
   `ROUTE_PRICES` are two literals; test-only cross-check (§2.5) catches
   drift in gates, and signer refusal is the runtime backstop.

## 8. Human decisions (recommendation-first)

- **D1 — Slice split.** *Recommend:* 4.4a signer+paid tools+guard core,
  4.4b agent/checkout+free-tool legs, 4.4c chat deferred (§4). Alternative:
  single 4.4 slice (rejected: probe+signer+tools+agent+app in one loop).
- **D2 — x402 adoption depth.** *Recommend:* probe-first (§1.3); pin
  `x402==2.31.0` exact, **no `[evm]`/`[httpx]` extras unless a used symbol
  requires them**; hand-rolled KMS proof path retained; never
  `EthAccountSigner`. Switching to lib client schemes requires probe
  evidence that a KMS-backed signer can satisfy them — then re-review.
- **D3 — Published-price source.** *Recommend:* buyer-configured
  `TOOL_PRICES_USDC` is the single gate-path source (deterministic,
  offline; ADR 0003 "price of the plan"). `/offers` fetch at wiring time
  optional later; never in tests/gates.
- **D4 — Header emit.** *Recommend:* send **both** `PAYMENT-SIGNATURE`
  and `X-PAYMENT` (same value) on the proof retry. Alternative:
  `X-PAYMENT` only (frozen-minimal, off the documented v2 path).
- **D5 — Exact-search semantics.** *Recommend:* return the first fully
  matching exact entry; a mismatching exact entry does not poison a
  later match; if none matches, raise citing the first exact entry's
  first mismatching field (§2.1.4). Alternative: first-exact-or-fail
  (today's loop; rejected — a multi-entry seller response with one bad
  entry would falsely refuse a payable call).
- **D6 — Unknown tool/route.** *Recommend:* unknown tool ⇒
  `PriceMismatchError` pre-search, no sign (extends today's behavior);
  unparseable/no-exact 402 ⇒ mismatch path (§2.3). Never sign on
  uncertainty.
- **D7 — Strands + driver seam.** *Recommend:* retain `strands-agents`
  (pinned range; lazy imports; core strands-free) and bind ACC-001…007
  via the §2.6 scripted driver (invariants only). Alternative: drop
  strands in 4.4a and refactor `agent.py` (accepted only if the human
  prefers no LLM-framework dep; 4.4b construction conformance is then
  dropped with it).
- **D8 — Chat app in/out.** *Recommend:* **defer** chat/settings/session
  (053…057, 058…061, 066, full 008/012/013) to sub-slice 4.4c — a separate
  seam (app + two stores + PyJWT) that would blow the 4.4a/b budget and
  blur the signer gate. If included now, §4.1 is the minimal surface.
- **D9 — Mutation timing.** *Recommend:* principal S0 lands the
  `src/buyer_api` symlink + `source_paths` in **4.4a**; buyer scope joins
  mutation with 4.4a code; hardender's root-mirror tests land in-slice
  (§3/§5). Alternative: deferring expansion to 4.4b (rejected: signer
  predicates are exactly what mutation exists to kill; 4.3b precedent).

## Appendix A — External references

- **Buyers quickstart** — https://docs.x402.org/getting-started/quickstart-for-buyers
  (accessed 2026-12-11; Python tabs used). Divergences dispositioned in
  §1.4: `EthAccountSigner`/raw key rejected (KMS seam, ADR 0003);
  auto-retry wrappers rejected as guard bypasses; $1 client ceiling ≠
  price check; `PAYMENT-SIGNATURE`/`PAYMENT-REQUIRED`/`PAYMENT-RESPONSE`
  header lifecycle adopted via D4 dual-emit (§2.2). No vendoring.
- **Plan 18 Appendix A carryover** (sellers quickstart, PoC, installed-API
  probe method): seller side closed in 4.3; its dual-read/emit contract
  (§1.2 here) is the interop target. Buyer-side client surface is probed
  per §1.3 — docs describe the current v2-era API; the ephemeral probe,
  not the docs, decides D2.
- **Repo pointers:** ADR 0003 (three-way rule), ADR 0002 (cap never in
  invocation state), ADR 0001 (`commit_order` carries no prices; oracle
  sole price truth), Plan 14 (ACC→home map), Plan 05 C.4 (paid-tool
  schemas), Plan 03 (guard/ledger), `features/steps/seller_steps.py`
  (fake-facilitator TestClient pattern reused by buyer transport).

## 9. Human gate record + fuzzy-catalog amendment (2026-12-11)

Approved via the `question` tool (principal `gauntlet_main`): D1/D8 split
with chat deferred to 4.4c; D2–D6 signer/x402 semantics; D7 strands-lazy +
driver seam + zero deltas; D9 mutation expansion in 4.4a. The human's D5
reply described **product resolution**, distinct from spec D5 (signer
search over live 402 `accepts` exact entries — unchanged). Clarified and
approved as an amendment (recorded here by the principal):

- **Fuzzy catalog resolution (4.4b bindable leg, ACC-001/007):**
  deterministic fuzzy match over the sim-data catalog `name`/`brand`/model
  text (`prod_*` ids; catalog entries carry `name`, `brand`, `category`,
  `stores` — no separate model field, so model text matches against
  `name`). Multiple candidates above the cutoff ⇒ **clarification**: no
  `commit_order`, the turn ends (ACC-007). Exactly one candidate above the
  cutoff ⇒ resolved; **thereafter the product is referred to only by its
  `product_id`** (`prod_…` / frozen fixture ids such as `fone-xyz`).
- **Placement:** a catalog-resolution seam used by the 4.4b
  `ScriptedTurnDriver` (test/support code; a production free tool over an
  *injected* catalog port is acceptable strengthening, but the buyer
  package still must not import `sim_data` — §3 contract stands; test code
  may read `sim_data.CATALOG` as `seller_steps.py` does). The seam must be
  deterministic (normalized token/substring scoring with a pinned cutoff;
  no LLM choice claimed — driver honesty boundary §2.6 stands).
- Zero-candidate queries also resolve to clarification (no commit), same
  ACC-007 leg.

## 10. Slice 4.4a exit record (2026-12-11, signer + paid tools + guard core)

Gauntlet sequence completed scoped-green (loop counts: specifier 1/step-cap,
coder 1/step-cap, cleaner 1/step-cap, architect 1/step-cap — all closed on
resume; hardender mutation rounds 1–3 for cause `buyer-mutation-survivors`):

- **principal S0** — buyer-api joins uv workspace (root dev + sources),
  `uv.lock` regenerated; import-linter `root_packages` += `buyer_api`,
  new contract `buyer_api` forbids `seller_api`/`sim_data` (seller→buyer
  stays forbidden); mutmut expansion prep: root symlink `src/buyer_api` +
  `[tool.mutmut] source_paths` += `src/buyer_api`. Deps PASS (4 KEPT).
  Principal re-locked after coder dep changes (`x402==2.31.0` exact base,
  `httpx` direct, `sim-data` dropped from buyer deps — zero `sim_data`
  imports in package, verified by architect).
- **coder** (probe evidence: base `x402` 2.31.0 imports and round-trips
  `PaymentPayload(payload={"signature": <KMS hex>})`; `[evm]`/
  `EthAccountSigner` path rejected; seller wire emits `payTo` → transport
  normalization to canonical `pay_to` required) — signer three-way check
  with §2.1 precedence (unknown → reserved≠published → no-exact →
  first-fully-matching), `pay_to` fix, `eip155:84532`, lazy-boto3 KMS
  adapter; strands-free `BudgetGuardCore` + lazy strands adapter;
  `PaidCallExecutor` + 3 paid tools + ports (fake KMS/seller transport in
  tests), dual-header emit, body-first 402 parse. Buyer tests 41 passed,
  buyer ruff clean. Live-facilitator compatibility explicitly not claimed.
- **cleaner** — `ruff format` on buyer scope; scoped duplication PASS
  (1 inherent protocol-signature clone, 0.39%); repo duplication PASS
  (0.42%, incl. buyer/seller fake-mirror clones under threshold). Buyer
  CRAP ≥10 only on coverage-0 deferred paths (`build_agent` → 4.4b
  coverage; `auth.py` → revert, below).
- **architect** — PASS (deps 4 KEPT verbatim; direction/cycles clean;
  test-only `seller_api` imports confined to tests). Loop-backs to coder
  4.4b: drop unused direct deps `uvicorn`/`pydantic` (F1 lesson); revert
  `auth.py` to HEAD (4.4a diff exceeded lint-only — removed undeclared
  `import jwt`; auth stays untouched/deferred to 4.4c).
- **hardender** — frozen bindings for ACC-031/032/033/034/065 +
  016/019/020/021/022/023/024 buyer legs (`features/steps/buyer_steps.py`,
  conftest loader/tags; features 40 passed / 38 skipped); root-mirror
  `tests/test_buyer_hardening.py` (169 tests). Mutation buyer scope:
  119 → 5 → **2 survivors**, both dispositioned **equivalent** by the
  principal (httpx except-branch `None`/`""` collapse at the
  `isinstance(dict)` guard; normalize-lambda hardcoded-`None` default
  identical at every reachable call site — killing either would require
  production edits, prohibited for hardender). Overall mutation gate
  FAIL solely from 25 pre-existing `in_memory_ledger` survivors
  (unchecked=0). Prescribed combined-pytest order hits the pre-existing
  `conftest` basename collision (seller identical); features-first order
  green (250 passed).
- **qa** (`/review-clean`) — PASS: 15 in-scope executions green (ACC-032
  ×4 rows incl. `eip155:1`), no `eip155:8453` literal, no raw-key signer,
  no package `seller_api` import, no live-settlement overclaim;
  seller/oracle non-regression within the same run.

**4.4b prep (principal):** coder 4.4b carries fuzzy-catalog driver leg
(§9), `build_agent` construction coverage, free-tool state legs, and the
architect loop-backs (unused deps, `auth.py` revert). Chat app stays
deferred to 4.4c (D8). *Postscript (principal correction):* the `auth.py`
loop-back was dispositioned KEEP-as-explicitly-justified-fix (architect
4.4b PASS branch) — unused undeclared `import jwt`/`import time` removal,
logic unchanged; not reverted.

## 11. Slice 4.4b exit record (2026-12-11, agent/checkout composition)

Gauntlet sequence completed scoped-green (loops: coder 0;
cleaner 1/step-cap closed on resume with final gates re-run by principal
verbatim; architect PASS clean; hardender 0 kill loops; qa PASS):

- **coder** — fuzzy catalog seam + `ScriptedTurnDriver` (test-support
  only; deterministic token scoring, cutoff strictly >0.5 over
  name+brand; pinned queries: `"Fone XYZ"`→`fone-xyz`, `"PlayStation 5"`→
  Ambiguous (4 candidates), gibberish→NotFound; thereafter product_id
  only); ACC-001…007 driver invariant tests; `build_agent` construction
  conformance via fake strands seam; free-tool legs ACC-009/010/011/014 +
  supplement-008. Architect loop-backs closed: `uvicorn`/`pydantic`
  dropped from buyer deps (zero package imports, grep-proven; principal
  re-locked); `auth.py` kept as justified fix (above). Buyer tests
  59 passed, buyer ruff clean. No 4.4a production logic modified.
- **cleaner** — format + ACC-003/006 setup dedup in test_agent (scoped
  duplication 0.72%→0.29%, residual protocol-signature clone inherent);
  buyer CRAP max **9.0**, zero buyer functions ≥10 (buyer coverage now
  ~100% incl. auth/agent via hardening+construction tests); repo
  complexity FAIL only on 5 pre-existing `benchmarks/` functions
  (aggregate 182, evaluator 110/90, run_case 56, main 20).
- **architect** — PASS clean: deps 4 KEPT verbatim; package imports no
  `seller_api`/`sim_data` (test-only, incl. driver.py catalog read);
  all declared buyer deps used (several lazily); dep removals correct;
  shared `PROFILES` unmutated. No loop-backs.
- **hardender** — bindings ACC-001…007 + 009/010/011/014 landed
  (`buyer_steps.py` extended, driver path-loaded; features 51 passed /
  27 skipped, +11 executions exactly as scoped; ACC-008/012/013 remain
  skipped for 4.4c). Mutation re-confirmation: buyer_api **2 survivors**
  (the same dispositioned equivalents), unchecked=0; 25 pre-existing
  `in_memory_ledger` survivors remain the sole aggregate-FAIL cause.
- **qa** (`/review-clean`) — PASS: 11 scoped ids executed green;
  4.4a + seller/oracle non-regression reconciled (51 = 11 + 15 + 25);
  honesty boundary verified in driver/steps (dictated steps, product_id
  after resolution, no LLM-choice claim).

**Phase 4.4 (4.4a + 4.4b) complete.** Deferred to 4.4c by human D8:
chat app (`POST /chat`, settings/session stores, PyJWT) — ACC-053…057,
058…061, 066, full 008/012/013. Carried pre-existing gate debt unchanged
in kind: lint/complexity failures outside buyer scope (benchmarks),
mutation `in_memory_ledger` survivors (25), 2 equivalent buyer mutants
documented above. Next per Plan 12 order: 4.5 `apps/web`.

## 12. Integration record — origin/main merge (2026-12-11)

Coordinator-directed integration post PR #6 review: merged `origin/main`
(`7c7dd9d`, incl. PR #4 catalog scale-up 32→104 products / 4→10 coupons /
oracle sync / seller_steps D4 extension, and PR #5 gauntlet_main steps)
into `slice/4-4-buyer-api` by merge commit (no textual conflicts:
`features/conftest.py` buyer-side only, `seller_steps.py` main-side only —
BOUND_ACC_TAGS union verified intact, seller D4 extension unregressed).
This plan renumbered 19→23 (main's 19 is agent-manager-worktrees) with
internal references updated (`Plan 19`→`Plan 23` in buyer-owned files).

Semantic check (full gates, clean cache): catalog growth broke **no
frozen ACC expectation** — all bound features still pass (final prices,
best_coupon selections, spend totals unchanged). Two buyer-owned test
expectations legitimately derived from catalog size and were fixed to
derive from sim-data instead of hardcoding (`test_paid_tools.py`
aggregator happy path; `tests/test_buyer_hardening.py` mirror) — flagged
here, no assertion weakened, no `.feature` edited.

ACC-051 leg 5 disposition: shared `PROFILES` remain unpopulated by design
(buyer composition passes its own tool lists; §2.6/§3), so the strict-xfail
in `benchmarks/tests/test_evaluator.py` stays untouched and still xfails
correctly — no XPASS.

Post-integration gates (verbatim): test PASS (925 passed, 27 skipped,
1 xfailed); deps PASS (4 KEPT); duplication PASS (0.32%); lint FAIL
(28 pre-existing outside buyer; buyer scoped clean); complexity FAIL
(4 pre-existing benchmarks functions ≥10 repo-wide; buyer max 9.0);
mutation FAIL `survived=2 unchecked=0` — the 25 pre-existing
`in_memory_ledger` survivors are gone (ledger hardening merged), leaving
exactly the 2 documented buyer equivalents (`httpx_13`, `normalize_42`),
disposition unchanged.

## 13. Equivalent-mutant acceptance (human decision 2026-12-11)

The two remaining buyer mutation survivors are accepted as equivalent
mutants (adjudicated by `gauntlet_hardender` rounds 1–3, §10; QA PASS
both slices):

- `buyer_api.paid.xǁHttpxSellerTransportǁrequest__mutmut_13` — the
  `except`-branch `body = None` → `""` mutation collapses at the sole
  downstream `isinstance(body, dict)` guard; no observable seam differs.
- `buyer_api.paid.x__normalize_entry__mutmut_42` — the object-branch
  `get` lambda's hardcoded `None` default is identical at every reachable
  call site (all pass no explicit default); no observable seam differs.

Explicit consequence: merging PR #6 moves main's mutation gate from
PASS (`survived=0 unchecked=0`, Plan 20 §7) to FAIL scoped to exactly
these 2 documented equivalents (`survived=2 unchecked=0`), until/unless
a future behavior-identical refactor slice removes them (ledger Plan 20
§7 precedent). The human accepted the merge as-is on 2026-12-11
("document the matter and merge"); no gate threshold text was changed.