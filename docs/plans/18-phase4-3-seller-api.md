# 18 — Phase 4.3 seller-api (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D8 as recommended**
> (incl. DELTA-1 freeze amendment to ACC-030, applied in 4.3b with its
> bindings; persisted by `gauntlet_main`). Slice split per D8: 4.3a
> contract & payment gate, then 4.3b resources & gate expansion.
> No code, test, or `.feature` file is changed by this document itself.
> Authority: ADR 0003 (static published price vs live 402), ADR 0004
> (monorepo; seller above foundations), ADR 0005 (gates), frozen
> ACC-025…030/063/064 (`features/005-x402_seller_and_signer.feature`, Plan 14
> F1/F7), Plan 05 §C.4/§C.12, Plan 09 §3.3, Plan 12 Phase 4.3.
> Provenance: `gauntlet_specifier`, 2026-12-11; loop count 0.
> External references re-verified 2026-12-11 — see Appendix A. Docs
> describe the x402 v2-era API; §1.3 inventories what the pinned range
> actually resolves to today. **Docs ≠ installed API until probed.**

**Human goal (2026-12-11):** advance to 4.3 `apps/seller-api`, using the
newly linked x402 references (PoC, sellers quickstart, buyers quickstart
for 4.4 context). Close the Plan 12 Phase 1 baseline gaps for the seller:
wrong network literal, stub verifier, no `shared_python` import, broken
hatchling packaging, no workspace membership — while keeping every frozen
ACC pin byte-stable.

## 1. Inventory

### 1.1 Current behavior (verbatim from `apps/seller-api/src/main.py`, 200 lines)

| Route | Today |
|---|---|
| `GET /offers` (free) | `{"routes":[{"route":…,"price_usdc":0.01/0.03/0.02}×3],"currency":"USDC","network":"eip155:8453","seller":SELLER_ADDRESS}`. Prices are literals duplicated here, not derived from `ROUTE_PRICES`. No `coverage`/`refresh` (ACC-025 gap, Plan 14 status D). |
| Paid routes unpaid | HTTP 402, JSON body `PaymentRequired(x402_version=2, error="Payment required", accepts=[PaymentRequirements(scheme="exact", network=NETWORK, asset="USDC", amount=<smallest-unit str>, pay_to=SELLER_ADDRESS, max_timeout_seconds=3600)], extensions={"seller":…, "network":…})`. No `PAYMENT-REQUIRED` header. |
| Paid routes "paid" | `PaymentVerifier._default_verify` accepts **any non-empty string**. No facilitator call, no settle, no amount/asset/recipient check, no replay guard. ACC-063/064 currently fail by construction. |
| `GET /agregador/cupons` | Ignores all input; returns 2 hardcoded coupons (missing `BLACK20`/`ELETRO10` from sim-data; carries seller-only `valid_until="2027-12-31"`). |
| `POST /loja/cupons/aplicaveis` | Reads `{store, cart, customer_profile}` but `cart` is unused; `subtotal = 200.0` hardcoded ("fone-xyz reference price"); first store-matching coupon with a crude first-purchase check wins; `rules_applied=["first_purchase"]` iff a coupon matched. ACC-029/030 pass only for the fone-xyz fixture (Plan 14 known risk). |
| `POST /entregas/cotacoes` | Reads `{store, postal_code, cart}` but ignores `postal_code`/`cart`; returns flat per-store table (`SHIPPING_OPTIONS`, standard/express cost+eta). Diverges from the frozen oracle shipping formula (F2). |

Bugs vs frozen pins: `NETWORK = "eip155:8453"` (Base **mainnet**) vs frozen
F1 `eip155:84532` (Base Sepolia) — ACC-025/026 fail today. `ASSET="USDC"`
is a literal name, not a contract address — but frozen ACC-026 pins
`asset USDC` in the accepts entry, so the literal stays (see §1.3).

### 1.2 Packaging / installed x402 (verified 2026-12-11)

- `apps/seller-api/pyproject.toml`: `x402>=2.30,<3`, `fastapi>=0.165,<1`,
  hatchling `packages=["src"]` (wrong for `src/main.py` layout; Plan 12
  baseline gap).
- Seller is **not** a uv workspace member: root `pyproject.toml`
  `members = [shared-python, sim-data]` only; `grep -c seller-api uv.lock`
  = 0; root `.venv` has **no `x402` and no `fastapi`** installed
  (`ModuleNotFoundError`). The declared pin is currently neither locked
  nor installed anywhere in the gate environment.
- Ephemeral probe (`uv run --with "x402[fastapi,evm]>=2.30,<3"`, no repo
  files changed) resolved **x402 2.31.0** and confirmed both surfaces:

  | Surface (2.31.0) | Available? |
  |---|---|
  | Legacy `from x402 import PaymentRequired, PaymentRequirements` | Yes. Fields: `x402_version, error, resource, accepts, extensions`; `scheme, network, asset, amount, pay_to, max_timeout_seconds, extra`. Current code imports fine against 2.31.0. |
  | v1 compat `PaymentRequiredV1`/`PaymentRequirementsV1` | Yes (`max_amount_required`, …) — not used by seller; v2 `amount` is the frozen field (ACC-026). |
  | `x402.http.middleware.fastapi.PaymentMiddlewareASGI` | Yes (needs the `fastapi` extra). |
  | `x402.http.RouteConfig` / `PaymentOption` | Yes: `RouteConfig(accepts, resource, description, mime_type, …)`; `PaymentOption(scheme, pay_to, price, network, …)` — `price` is a `$`-string/Money, **not** our Decimal catalog. |
  | `x402.server.x402ResourceServer` (`verify_payment`, `settle_payment`, `create_payment_required_response`, `find_matching_requirements`, hooks) | Yes. |
  | `x402.mechanisms.evm.exact.ExactEvmServerScheme` | Only with extra: `x402[evm]` (`ImportError: Install with pip install x402[evm]` otherwise). Current seller deps lack `[evm]` — middleware adoption forces an extra. |
  | Header constants | `PAYMENT-REQUIRED`, `PAYMENT-SIGNATURE`, `PAYMENT-RESPONSE` (v2) **and** legacy `X-PAYMENT`, `X-PAYMENT-RESPONSE` all exported by `x402.http`, with `encode/decode_payment_required_header` helpers. |

**Migration decision:** keep the declared `>=2.30,<3` range as the base,
but pin **exact** at implementation time (§3): `x402[fastapi,evm]==2.31.0`
(or the version resolved then, recorded in `uv.lock` + pyproject in the
same commit). No major-version migration is needed — the docs'
v2-era API and the current hand-rolled import coexist in 2.31.0. What
must change is the verifier, not the schema classes. Whether the
*schemes* import (`[evm]` extra) is required depends on D1.

### 1.3 Divergences vs quickstart/PoC → decisions (rationale = frozen pins)

| # | Divergence | Keep / fix | Rationale |
|---|---|---|---|
| V1 | Docs/PoC: `PaymentMiddlewareASGI` + `x402ResourceServer` + `ExactEvmServerScheme`; seller: hand-rolled per-route `verifier.verify()` before handler | **Fix partially (D1):** hand-rolled FastAPI wiring kept; crypto delegated to resource-server primitives behind an injected port. Full middleware only if the 4.3a spike proves frozen-shape compatibility. | Frozen ACC-026 pins the 402 **body** (`x402_version=2`, `error`, accepts `amount`); ACC-027/063/064 name the **`X-PAYMENT`** header. Middleware emits `PAYMENT-REQUIRED` header semantics and its own unpaid body — compatibility is unproven. Coding to the docs first and discovering a frozen conflict second is the expensive order. |
| V2 | Header names: docs v2 `PAYMENT-SIGNATURE` request / `PAYMENT-REQUIRED` response; frozen scenarios + current code `X-PAYMENT` | **Fix (D5): accept both** on request (`PAYMENT-SIGNATURE` preferred iff non-empty, else `X-PAYMENT`); **emit** `PAYMENT-REQUIRED` header (encoded 402 body) alongside the frozen body. | Frozen wording wins for what tests assert; emitting the v2 header is additive and lets the 4.4 buyer use the documented lifecycle. Both constants exist in 2.31.0 (§1.2). |
| V3 | Amount field: v1 `maxAmountRequired` vs v2 `amount` | **Keep v2 `amount`** (already correct). | Frozen ACC-026 examples pin `10000/30000/20000` under `amount`. |
| V4 | Facilitator calls: docs verify-then-settle-after-successful-response; seller: none (accept-anything stub) | **Fix:** port with `verify` before resource, `settle` after handler success, before response is sent. Settle failure ⇒ resource withheld, 402 (see §2.3). | ACC-063 (forged/mismatched ⇒ 402, no resource) is unimplementable with the stub. Settle-after-success is the docs lifecycle and the only point where "resource delivered ⇒ paid" holds. |
| V5 | Network literal `eip155:8453` vs frozen `84532` | **Fix to `eip155:84532`** everywhere in seller (buyer side is 4.4). | F1 (Plan 14) + docs CAIP-2 table agree; `8453` in code is simply wrong (mainnet). |
| V6 | Asset `"USDC"` literal vs docs (scheme-resolved contract address) | **Keep literal `USDC`** in accepts, per frozen ACC-026. | The facilitator/scheme resolves the token from network+asset name in v2 exact EVM; changing to a contract address would break the frozen pin and ACC-031/032's buyer-side expectations (4.4). Flagged as freeze-review item only if a real facilitator rejects the literal (out of slice, §7). |
| V7 | Price source: docs `price="$0.001"` per route config; PoC `PRICE_PER_REQUEST` env; seller duplicated literals (`ROUTE_PRICES` vs `/offers` literals) | **Fix:** single in-code catalog `ROUTE_PRICES` (Decimal) is the only source; `/offers` and accepts both derive from it. Env override (`SELLER_ADDRESS`, `FACILITATOR_URL`) only for identity/endpoint, never price. | ADR 0003: seller must keep `/offers` synchronized with real route prices — one source makes drift a compile-time impossibility, not a convention. Env-priced routes would let deploys silently diverge from the buyer catalog. |
| V8 | PoC free listing shape (`GET /` → `availableResources`) vs our `/offers` | **Keep frozen `/offers` shape** (§2.1), extended only with `coverage`/`refresh`. | ACC-025 pins routes/prices/currency/network/seller; shape change would need a freeze delta for zero benefit. |
| V9 | Docs multi-network (EVM+SVM), `upto`/`batch-settlement` schemes, Bazaar extensions, paywall UI (PoC) | **Out of scope** (§7). Single network, `exact` only. | Frozen ACCs pin exactly one accepts entry, scheme `exact`. |

## 2. Target design

### 2.1 `GET /offers` (ACC-025, F7)

Keep today's top-level shape; fix network; derive prices from
`ROUTE_PRICES`; add the two frozen-mandatory per-route fields (presence
frozen, values ours per F7):

```json
{"routes":[
  {"route":"/agregador/cupons","price_usdc":0.01,"coverage":"all_stores","refresh":"static"},
  {"route":"/loja/cupons/aplicaveis","price_usdc":0.03,"coverage":"per_store_cart","refresh":"static"},
  {"route":"/entregas/cotacoes","price_usdc":0.02,"coverage":"per_store_postal_code","refresh":"static"}],
 "currency":"USDC","network":"eip155:84532","seller":"<SELLER_ADDRESS>"}
```

Values are pinned here so tests assert exact strings, not mere presence:
`coverage` describes what the paid resource varies over; `refresh:"static"`
states the ADR 0003 truth (prices change only on deploy). No auth.

### 2.2 402 construction (ACC-026) — single price source

One function builds requirements from `(route_name, ROUTE_PRICES[route],
NETWORK="eip155:84532", USDC, SELLER_ADDRESS, max_timeout_seconds=3600)`;
`/offers` reads the same `ROUTE_PRICES`. Body stays exactly today's
`PaymentRequired` v2 shape (incl. `extensions={"seller","network"}` —
unpinned by frozen text, harmless to keep). Response additionally sets
the `PAYMENT-REQUIRED` header to the encoded body (helper from §1.2;
coder verifies its encoding against 2.31.0 in the spike). Amounts:
`10000 / 30000 / 20000` smallest units (6 decimals) — unchanged.

### 2.3 Verification flow (ACC-027/028/063/064) — offline-deterministic

Seller-side port, injected at app construction (generalizes today's
`PaymentVerifier(verify_fn=…)` seam; Plan 09 mocks-not-network):

```
FacilitatorPort (Protocol):
  verify(payload: str, requirements: PaymentRequirements) -> VerifyResult
  settle(payload: str, requirements: PaymentRequirements) -> SettleResult
ReplayStore (Protocol):
  check_and_record(proof_hash: str, route: str) -> bool   # True = first sight
```

Production adapter wraps the pinned lib's resource server /
`HTTPFacilitatorClient(FacilitatorConfig(url=FACILITATOR_URL))`
(default `https://x402.org/facilitator`, per docs testnet; env-overridable).
Tests inject a fake port + in-memory store — **no live network in any
gate** (Plan 09 §3.3 pattern: fake `verify_fn`).

Per paid request, in order:

1. Read proof: non-empty `PAYMENT-SIGNATURE` wins, else `X-PAYMENT`;
   both absent/empty/whitespace ⇒ unpaid path (ACC-028): 402 per §2.2,
   no facilitator call.
2. Replay gate: `proof_hash = sha256(payload)`; if `ReplayStore` has seen
   it ⇒ 402, no resource, **no facilitator call** (ACC-064 deterministic
   seller-side, independent of facilitator/onchain nonce behavior).
   Record the hash at this point (before verify) so concurrent replays
   cannot both pass; records expire after `max_timeout_seconds`.
3. Facilitator `verify(payload, requirements_for(route))`. Any negative
   or exception ⇒ 402, no resource (ACC-063: forged, wrong amount,
   wrong asset, wrong recipient — the fake port in tests returns
   per-defect results; the seller additionally re-checks the returned
   requirements' amount/asset/network/pay_to against §2.2 before
   trusting a positive, so a buggy/mocking facilitator cannot smuggle a
   mismatched proof past ACC-063).
4. Handler builds the resource (§2.4–2.6). Only on success:
   facilitator `settle(payload, requirements)`. Settle failure/exception
   ⇒ resource withheld, 402 with the §2.2 body (unpinned by frozen text;
   chosen so "no settle ⇒ no resource" is total). On success ⇒ 200
   resource (+ `PAYMENT-RESPONSE` header iff the settle result carries
   one; additive, unpinned).
5. `GET /agregador/cupons` is the only GET paid route; POST bodies are
   parsed **after** payment gates 1–3 (today's order is already
   verify-then-parse; keep it — a forged proof must not even reach
   `request.json()` error paths).

Replay-store choice is D2. In-memory per-process is the recommendation:
the seller is a single deployable (ADR 0004), expiry bounds growth, and
the facilitator/onchain nonce is a second line of defence in production.
DynamoDB (ADR 0002 pattern) is rejected for this slice — it would import
infra/4.6 concerns into a behavior slice; revisit only if deployment
becomes multi-instance.

### 2.4 Applicable coupons — cart-aware (ACC-027/029/030)

Input (Plan 05 C.4.2, today's handler shape kept):
`{"store": str, "cart": [{"product_id": str, "qty": int}], "customer_profile": {"first_purchase": [store, …]}}`.

- **Subtotal** = Σ `catalog[product_id].price_brl × qty` over the cart
  (sim-data catalog, §3/D3), `round(…,2)`. Unknown `product_id` ⇒ 422
  (unpinned; fail loud, never price at 0). Empty cart ⇒ subtotal `0.0`,
  no coupon can meet any `min_total_brl` ⇒ `best_coupon=null`.
- **Coupon eligibility** (per coupon in sim-data `COUPON_DB` order):
  `coupon.store == store`; `subtotal >= coupon.min_total_brl`;
  category: `coupon.category is None` or **every** cart item's catalog
  `category == coupon.category` (single-item carts — the frozen cases —
  reduce exactly to the oracle's `coupon_applies`); first-purchase:
  if `coupon.first_purchase_only` then `store ∈ customer_profile["first_purchase"]`.
- **Selection:** highest `discount_pct`; ties broken by sim-data
  insertion order (stable max — **never sort**). This is load-bearing:
  for ACC-029 (fone-xyz 200.00, libre_store, first purchase) both
  `PRIMEIRA30` (10%, first-purchase) and `ELETRO10` (10%, electronics)
  are eligible, and frozen ACC-029 demands `PRIMEIRA30` → `180.00`.
  Stable-order max over `COUPON_DB` (PRIMEIRA30 first) yields exactly that.
- **Output:** `{"best_coupon": code|null, "subtotal_after_discount": round(subtotal×(1−pct/100),2) or subtotal, "rules_applied": [...]}`.
  `rules_applied` pinned minimal-deterministic: `["first_purchase"]` iff
  the chosen coupon is `first_purchase_only` (and thus the profile gate
  fired), else `[]`. ACC-029 ⇒ `180.00` ✓; ACC-030 (no first purchase) ⇒
  `PRIMEIRA30` ineligible, `ELETRO10` category-eligible but… ACC-030
  expects `null`/200.00 at libre_store for fone-xyz **without** first
  purchase — `ELETRO10` would match! **Resolution:** ACC-030's frozen
  text predates `ELETRO10` (4.2b). The seller must not invent a rule to
  exclude it. This is a genuine frozen-vs-data conflict → **human
  decision D6/§6**: either (a) freeze-amend ACC-030's expectation, or
  (b) seller applicable-coupons considers only coupons whose
  `first_purchase_only` profile gate is satisfiable-by-profile… no.
  Honest options are (a) amend ACC-030 (ELETRO10 ⇒ best `ELETRO10`,
  180.00) or (b) categoriezed coupons are excluded from seller
  applicable-coupons until buyer flow uses them. Specifier recommends
  (a) as a draft delta in §6 — but it is the human's freeze call; until
  decided, 4.3b cannot claim ACC-030 green with real sim-data. See §8 D6.

### 2.5 Shipping quotes — oracle-consistent (ACC-027)

Input `{"store", "postal_code", "cart"}` (C.4.3). Output
`{"store","postal_code","options":[{"method","cost","eta_days"}×2]}`.
Cost semantics pinned to the **oracle (F2)**, not today's flat table:
`cost = SHIPPING_BASE[store] + SHIPPING_COST_PER_KM[store] × POSTAL_CODE_DISTANCE_KM[postal_code]`
(method-independent: standard cost == express cost), except
`mara_stores`: cart catalog subtotal (pre-discount, §2.4 pricing) ≥ 150.00
⇒ 0.00, else 20.00 flat (F3; note sim-data's `postal_code_distance.py`
lacks the below-threshold constant — oracle `MARA_BELOW_THRESHOLD_SHIPPING`
has it; seller takes the value from shared oracle constants via D3, §3).
Unknown store/postal_code ⇒ 422. `eta_days` stays seller presentation
data (oracle is eta-free): standard/express per store as today
(china 15/3, libre 7/2, mara 5/2) — pinned so ACC-027 bindings assert
exact options. Rationale: the buyer compares quotes against
`compute_final_price`; a seller quoting the old flat table would make
quote≠final systematically.

### 2.6 Aggregator coupons (ACC-027)

`GET /agregador/cupons?product_id=&limit=` (C.4.1). Semantics:
`product_id` given ⇒ coupons whose `store ∈ catalog[product_id].stores`;
absent ⇒ all sim-data coupons; unknown product ⇒ empty list (200, after
payment). `limit` default 20, caps the list. Output items exactly the
frozen fields `{store, code, discount_pct, valid_until, first_purchase_only}`
— `valid_until` is **not** in sim-data (verified 2026-12-11), so the
seller stamps its presentation constant `"2027-12-31"` (today's literal)
on every item (D3 note; adding the field to sim-data is a foundation
change, rejected here).

## 3. Packaging / deps

- **Workspace:** `apps/seller-api` joins `[tool.uv.workspace] members`;
  root `[tool.uv.sources]` gains `seller-api = {workspace = true}` and
  root dev group gains `seller-api` (mirrors shared/sim pattern, pulls
  fastapi/x402/httpx into the gate env so `scripts/gates/test.sh` runs
  seller tests offline).
- **seller deps:** `fastapi`, `uvicorn`, `pydantic`, `boto3` (drop if
  unused after landing — coder verifies), `x402[fastapi,evm]==<exact>`
  (§1.2; `[evm]` only if D1's spike needs `ExactEvmServerScheme` —
  hybrid adapter may not need it; pin what the spike proves, no unused
  extra), plus `shared-python` and `sim-data` as workspace sources.
- **Hatchling fix:** restructure `src/main.py` → `src/seller_api/main.py`
  (+`__init__.py`), `packages=["src/seller_api"]`; run target
  `seller_api.main:app`. Mirrors buyer-api layout; root coverage source
  already includes `apps/seller-api/src`.
- **Import contracts (D3):** root_packages += `seller_api`. Allowed:
  `seller_api → shared_python`, `seller_api → sim_data` (Plan 05 C.12:
  "deterministic data from `packages/sim-data/`" — seller reading
  sim-data is the designed direction; the prohibition runs the other
  way: existing shared↔sim_data contracts unchanged). Forbidden
  (new): `seller_api → buyer_api`, `sim_data → seller_api`,
  `shared_python → seller_api`. Seller imports `sim_data` for
  catalog/coupons/shipping-distance **data** and `shared_python` for
  schema/oracle constants (shipping threshold values, `CartItem` shape)
  — never the reverse. The literal-copy divergence between
  `shared_python.oracle` (price/min_total) and `sim_data`
  (price_brl/min_total_brl) is bridged in the seller by reading sim_data
  field names; the oracle remains sole price truth for `commit_order`
  (ADR 0001) — seller coupon/shipping selection mirrors its rules
  (§2.4/2.5) but never calls it to price a resource.
- **Quality-gate scope (D4):** coverage already includes seller src.
  Mutation expands in 4.3b: add root symlink `src/seller_api →
  apps/seller-api/src/seller_api` (same trick as foundation symlinks,
  root pyproject comment) and extend `[tool.mutmut] source_paths`;
  runner stays `python -m pytest -q`. CRAP < 10 applies to seller
  functions from 4.3a (ADR 0005 ceiling).

## 4. Slice split (recommendation-first: two sub-slices)

One pass would carry a wire-protocol spike + packaging restructure +
three resources + gate-scope expansion — too much unverifiable surface
for one gauntlet loop. Split at the verifier seam:

| Slice | ACCs | Content | Exit criteria |
|---|---|---|---|
| **4.3a — contract & payment gate** | 025, 026, 028, 063, 064 | Workspace/packaging/x402 exact pin; network fix; `/offers` coverage/refresh from single source; 402 body+header; dual-header read; `FacilitatorPort`+`ReplayStore` (in-memory) with fake in tests; resource handlers stubbed to today's flat data behind the new gate **only as needed to prove 027-shaped smoke** (full semantics in 4.3b). Spike (D1): middleware-vs-hybrid evidence recorded in slice notes. | Listed ACCs green offline; CRAP<10 touched; deps contracts pass; distinct reviewer on gate output (Plan 12). Mutation: no new survivors in touched lines (foundation scope unchanged). |
| **4.3b — resources & gate expansion** | 027, 029, 030* | sim-data-backed aggregator/applicable/shipping per §2.4–2.6; seller_api mutation symlink + scope; fakes extended for per-defect ACC-063 rows on POST routes. | ACCs green (*030 per D6 outcome); mutation no new survivors in seller lines; CRAP<10; deps contracts; distinct reviewer. |

*If D6(a) freeze-amendment is approved, the amended ACC-030 binds in 4.3b;
if D6(b), 4.3b binds ACC-030 as frozen by scoping applicable search.*

## 5. Test plan (per ACC; homes per Plan 14)

All offline: FastAPI `TestClient` (httpx via root dev deps, §3) + fake
`FacilitatorPort` (scripted verify/settle results incl. per-defect and
settle-failure cases) + in-memory `ReplayStore`. No KMS, no network, no
facilitator URL contacted in tests.

| ACC | Home | Binding sketch |
|---|---|---|
| 025 | `apps/seller-api/tests/test_offers.py` | GET /offers unauthenticated ⇒ 200, exact §2.1 body for a configured seller/network fixture; each entry has coverage+refresh. |
| 026 | `test_402_response.py` | Outline ×3 routes: no header ⇒ 402, `x402_version=2`, `error="Payment required"`, accepts scheme/network/asset/amount/pay_to exact; `PAYMENT-REQUIRED` header present and decodes to same body. |
| 027 | `test_402_response.py` | Outline ×3: fake facilitator verifies + settles ⇒ 200 with resource fields per frozen row (aggregator 5 fields; applicable 3 fields; shipping option fields). |
| 028 | `test_payment_verify.py` | Empty/whitespace `X-PAYMENT` (and empty `PAYMENT-SIGNATURE`) ⇒ 402, no resource, fake facilitator never called. |
| 029 | `test_402_response.py` | fone-xyz×1 cart, first-purchase libre ⇒ `PRIMEIRA30`, `180.00` (tie-break §2.4). |
| 030 | `test_402_response.py` | Bound per D6 outcome (see §2.4/§6). |
| 063 | `test_402_response.py` + `test_payment_verify.py` | Outline ×4 frozen rows: fake verify negative / mismatched-requirements positive ⇒ 402, no resource keys in body; settle never called. |
| 064 | `test_402_response.py` + `test_payment_verify.py` | Same proof twice ⇒ 2nd is 402; assert facilitator verify called exactly once across both. |
| 065 | — | **Boundary:** buyer signer reserved-amount (Plan 14 home is buyer `test_signer.py`, phase 4.4). Seller's obligation is only published==accepts amounts (§2.2); no 065 binding here. |

Unit-level (mutation fodder): amount conversion, subtotal sum,
eligibility predicates (store/category/min_total/first-purchase),
stable-tie selection, shipping formula incl. mara threshold boundary
150.00, replay hash/TTL, header precedence. Every predicate above gets a
killing test — model-written tests supplement, never replace, the frozen
bindings (ADR 0005.3).

## 6. Draft Gherkin deltas (human freeze decisions — none applied)

Preference: **zero deltas.** Outlines 026/027/063 concretize in bindings
without text changes. Exactly one candidate is unavoidable if real
sim-data serves ACC-030 (see §2.4):

- **DELTA-1 (draft, only if D6a chosen):** ACC-030 expectation amended —
  no-first-purchase libre cart with fone-xyz now matches category coupon
  `ELETRO10` (10%) ⇒ `best_coupon="ELETRO10"`, subtotal `180.00`; a true
  no-match leg needs a cart/store combo where no coupon is eligible
  (e.g. libre_store, hardware-only cart below/above all rules — coder
  proposes exact fixture at freeze review). *Not* applied by this spec.

Explicitly **rejected** deltas: renaming `X-PAYMENT`→`PAYMENT-SIGNATURE`
in frozen text (dual-read §2.3 satisfies both; churn without gain);
pinning coverage/refresh **values** in ACC-025 (F7 leaves values open;
§2.1 pins them in this spec instead); adding settle-failure semantics
(unpinned behavior, §2.3 choice documented here first).

## 7. Out of scope & risks

**Out:** buyer signer/client (4.4; buyers-quickstart divergences noted
in Appendix), web (4.5), infra seeding/DynamoDB replay store (4.6),
live facilitator/Base Sepolia integration test, mainnet, Bazaar/
discovery extensions, paywall UI (PoC-only), multi-network/`upto`/
batch schemes, sim-data schema changes (e.g. `valid_until` field).

**Risks:**
1. **x402 lib drift vs docs** — mitigated by exact pin + §1.2 probe +
   4.3a spike (D1) before verifier code hardens. Residual: 2.31.0's
   `verify_payment` result shapes are probed, not yet exercised.
2. **Offline determinism** — fake port must model verify/settle faithfully
   enough that ACC-063 rows mean something; seller-side re-check (§2.3.3)
   keeps the security property testable even if the fake is naive.
3. **Replay store choice** — in-memory is per-process; multi-instance
   deploy would silently weaken ACC-064. Recorded; facilitator nonce is
   the production backstop; revisit trigger stated in §2.3.
4. **Static-price tension (ADR 0003)** — `/offers` static `"static"`
   refresh vs live accepts: single-source catalog (§2.2) prevents
   seller-side drift; buyer-side enforcement is 4.4 (signer + ACC-065).
5. **ACC-030/ELETRO10 conflict** (§2.4) — the one place real 4.2b data
   breaks a frozen expectation; blocked on D6, not on coder discretion.
6. **Middleware temptation** — adopting `PaymentMiddlewareASGI` wholesale
   could silently change 402 body/header semantics away from frozen
   pins; D1 spike gates it.

## 8. Human decisions (recommendation-first)

- **D1 — Verifier architecture.** *Recommend:* hybrid (§1.3 V1/§2.3):
  hand-rolled FastAPI wiring, lib resource-server primitives behind
  `FacilitatorPort`. Alternative: full `PaymentMiddlewareASGI` — allowed
  only if 4.3a spike demonstrates (i) accepts legacy `X-PAYMENT` proofs,
  (ii) 402 body satisfies ACC-026 exactly, (iii) fake facilitator
  injectable offline, (iv) settle-after-success holds. Spike evidence
  recorded in 4.3a; switching costs re-review of §2.3.
- **D2 — Replay mechanism.** *Recommend:* seller-side in-memory
  hash store, recorded pre-verify, TTL = `max_timeout_seconds`
  (§2.3.2). Alternatives: facilitator-only (rejected: not
  offline-deterministic, ACC-064 untestable), DynamoDB (rejected: infra
  creep, revisit on multi-instance).
- **D3 — Seller data source.** *Recommend:* `sim_data` import allowed
  for catalog/coupon/distance data (Plan 05 C.12), `shared_python` for
  schemas/oracle constants; contracts per §3. Alternative: shared-only
  literal copies (rejected: re-creates today's drift bugs; oracle copy
  already diverges in field names).
- **D4 — Gate-scope expansion.** *Recommend:* mutation expands to
  `seller_api` in 4.3b via root symlink (§3); CRAP<10 from 4.3a.
  Alternative: defer mutation to 4.4+ (rejected: seller predicates in
  §5 are exactly what mutation exists to kill).
- **D5 — Headers.** *Recommend:* dual-read request headers +
  emit `PAYMENT-REQUIRED` (§1.3 V2). Alternative: `X-PAYMENT` only
  (frozen-minimal; leaves 4.4 buyer off the documented path).
- **D6 — ACC-030 vs ELETRO10.** *Recommend:* DELTA-1 (§6a): freeze-amend
  ACC-030 to the category-coupon reality. Alternative (§6b): seller
  applicable-coupons excludes category-restricted coupons for now.
  **4.3b exit blocked until decided either way.**
- **D7 — Unknown refs ⇒ 422** (product/store/postal_code in paid
  resources; §2.4/2.5). *Recommend* 422 over silent-empty pricing.
- **D8 — Slice split.** *Recommend:* 4.3a/4.3b per §4. Alternative:
  single slice (rejected: spike+packaging+resources+gates in one loop).

## Appendix A — External references (re-verified 2026-12-11)

- **Sellers quickstart** — https://docs.x402.org/getting-started/quickstart-for-sellers
  (accessed 2026-12-11). FastAPI tab used: `x402[fastapi]`,
  `PaymentMiddlewareASGI`, `x402ResourceServer` +
  `ExactEvmServerScheme`, `RouteConfig(accepts=[PaymentOption(scheme=
  "exact", price=…, network="eip155:84532", pay_to=…)])`, facilitator
  `https://x402.org/facilitator` (testnet), 402 via `PAYMENT-REQUIRED`
  header, retry with `PAYMENT-SIGNATURE`, verify via facilitator, settle
  after successful response. Divergences dispositioned in §1.3 (V1–V9).
- **PoC** — https://github.com/gabrielmissio/poc-x402 (accessed
  2026-12-11; `index.mjs`/`config.mjs` read via raw). Express
  `paymentMiddleware` paywall on `GET /weather`, Base Sepolia
  `eip155:84532`, `PRICE_PER_REQUEST` env (default facilitator
  `https://x402.org/facilitator`), free `GET /` resource listing ≈ our
  `/offers` concept, paywall UI package. Used as lifecycle evidence
  only; Express/paywall/env-pricing rejected per §1.3 (V7/V8).
- **Buyers quickstart** — https://docs.x402.org/getting-started/quickstart-for-buyers
  (accessed 2026-12-11; 4.4 context only). Divergences to carry into 4.4,
  not 4.3: default client spend cap $1 per payment (ceiling ≠ price
  check — ADR 0003 signer comparison still required), `EthAccountSigner`
  from raw private key (repo uses KMS — never conflate), automatic
  402-retry client wrappers (repo buyer must interpose BudgetGuard +
  signer before any retry). Seller-visible contract from this doc:
  buyers send `PAYMENT-SIGNATURE` and read `PAYMENT-REQUIRED`/
  `PAYMENT-RESPONSE` — hence D5 dual-read/emit.
- **Installed-API probe** — 2026-12-11, ephemeral env
  `x402[fastapi,evm]>=2.30,<3` ⇒ 2.31.0; surface inventory in §1.2.
  Root lock/venv contain no x402 (seller not a workspace member yet).

## 9. Slice 4.3a exit record (2026-12-11, contract & payment gate)

Gauntlet sequence completed scoped-green:

- **principal S0** — seller-api joins uv workspace (root dev + sources),
  `uv.lock` regenerated (x402 2.31.0); import-linter `root_packages` +=
  `seller_api`, contracts extended (foundation/sim-data forbid
  `seller_api`/`buyer_api`; `seller_api` forbids `buyer_api`;
  `include_external_packages=true`). Deps 3 KEPT over 26 files.
- **coder** (loop 1: step-cap exhaustion mid-verification, closed on resume;
  loop 1 `seller-adapter-crap` closed by 10 adapter tests) — packaging
  restructure `src/seller_api` (`packages=["src/seller_api"]`), pin
  `x402[fastapi]==2.31.0` (no `[evm]` extra; spike evidence in handoff:
  lib header round-trip exact, hybrid needs no `ExactEvmServerScheme`),
  `boto3` dropped, hybrid gate per §2.3 (dual-read headers, pre-verify
  replay, verify+recheck, settle-after-handler withholds on failure),
  `/offers` + 402 from single `ROUTE_PRICES`. Seller tests 38 passed.
- **cleaner** (loop 1: step-cap, closed on resume) — `ruff format` on
  `main.py`; flagged coverage-driven CRAP in the production adapter
  (looped to coder, above). Scoped duplication 0 clones.
- **architect** — PASS; port layering clean (facilitator client confined to
  adapter); F1: direct `httpx2` dep redundant (transitive via
  `x402[fastapi]` → `fastapi[standard]`; zero imports) — rides 4.3b hygiene;
  F2: inline coupon walk is 4.3b's deliverable; F3 stale comment fixed by
  principal.
- **hardender** — PASS scoped: mutation unchanged (survived=0,
  unchecked=110 all pre-existing `in_memory_ledger`); seller predicate
  killing-test readiness audited (gaps listed for 4.3b: `_requirements_match(None)`,
  `amount_smallest_unit` edges, replay exact-expiry boundary); pollution
  fix re-verified. Recorded: 4.3b mutation expansion needs root-mirror
  tests or runner fix (mutmut runner collects only root `tests/`).
- **qa** (`/review-clean`) — PASS: ACC-025/026/028/063/064 verified by
  execution (seller tests 38 passed; features 19 passed/53 skipped
  non-regression); no `8453` literal remains; single price source verified.

Final aggregate `/gates` (exit 1, expected-scoped): PASS test (245 passed,
53 skipped), PASS deps, PASS duplication; FAIL lint (43, all pre-existing
outside seller), complexity (15 pre-existing ≥ CRAP 10 outside seller;
seller max 7.0), mutation (survived=0, unchecked=110 pre-existing
foundation). Strictly better than post-4.2b baseline on every gate.

**4.3b prep (principal):** root symlink `src/seller_api` +
`[tool.mutmut] source_paths` += `src/seller_api` (D4 expansion); coder
drops redundant direct `httpx2` (F1, principal re-locks); ACC-030 DELTA-1
concretization approved at gate (true-null leg: libre hardware cart, no
first purchase ⇒ `null`, subtotal unchanged) — applied by hardender with
bindings.

## 10. Slice 4.3b exit record (2026-12-11, resources & gate expansion)

Gauntlet sequence completed scoped-green:

- **coder** (loop 1: step-cap exhaustion, closed by principal lock/ruff
  verification) — §2.4–2.6 sim-data-backed resources replacing all flat
  literals (aggregator filter/limit, cart-aware applicable with stable-tie
  selection, oracle-formula shipping with mara 150.00 boundary), unknown
  refs ⇒ 422 pre-settle, F1 `httpx2` direct dep dropped (tests green on
  transitive resolution), DELTA-1 expectations pinned in package tests.
- **cleaner** — I001 + SIM103 fixed (negation semantics proved + suite
  re-run); scoped duplication 0 clones; seller CRAP max 7.0 (93 functions
  checked repo-wide, 15 pre-existing ≥10 outside seller).
- **architect** — PASS; deps 3 KEPT over 26 files/35 dependencies; seller
  imports sim_data data + shared oracle constants only, oracle never
  called to price; no `httpx2` direct dep/import.
- **hardender** (mutation loop 2, closed in-slice) — DELTA-1 applied to
  ACC-030 only (single feature hunk; legs: ELETRO10 180.00 / hardware null
  1000.00), bindings for ACC-027/029/030 landed (`features/steps/
  seller_steps.py`); root-mirror `tests/test_seller_hardening.py` (131
  tests) kills the expanded seller mutation scope: 799 mutants total,
  `seller_api` 0 survivors / 0 unchecked (28 survivors round 1 killed).
  White-box spy killers noted by QA as brittleness-acceptable (supplement,
  never replace, exact-body HTTP assertions).
- **qa** (`/review-clean`) — PASS: ACC-027×3, ACC-029, ACC-030×2 executed
  green; ACC-025/026/028/063/064 non-regression; no leftover flat literals;
  features 25 passed / 50 skipped.

Final aggregate `/gates` (exit 1, expected-scoped): PASS test (422 passed,
50 skipped), PASS deps, PASS duplication; FAIL lint (43, all pre-existing
outside seller), complexity (15 pre-existing ≥ CRAP 10 outside seller),
mutation (survived=0; unchecked=110 all pre-existing
`shared_python.in_memory_ledger` — the sole reason the mutation script
prints FAIL). Seller scope is fully green under every gate that covers it.

**Phase 4.3 complete** (4.3a + 4.3b). Next per Plan 12 order: 4.4
`apps/buyer-api` (ACC-031…034, ACC-065 signer) with the buyers-quickstart
divergences already inventoried in Appendix A. Carried risks: in-memory
per-process replay store (facilitator nonce is the production backstop);
live facilitator never contacted in gates (fake ports by design).
