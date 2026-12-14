# 60 — Per-store product pricing and best-offer presentation (working spec)

> **Status: SPEC ONLY — human gate DECIDED 2026-12-13 (Q1–Q7, §7;
> Q6 tie = present both offers, §3.4; budget-degradation ACC-087…
> proposed for S4 freeze, §5). No code, data, seed, or `.feature`
> file is changed by this document.** Authority: ADR 0005,
> Plan 12 (Phases 2/4), Plan 14 (frozen acceptance ACC-001…078), Plan 15
> (role protocol), Plan 17 §1 (the decision this spec proposes to
> supersede), Plan 19 (parallel-slice safety), Plan 41 §4 (caveats).
> Provenance: `gauntlet_specifier`, branch `docs/catalog-store-pricing-spec`,
> 2026-12-13. Human direction (2026-12-13): the buyer is a shopping
> **helper**, not the final purchase; the catalog exists to present the
> **best offer combining store price + shipping + coupons**, which
> presupposes a saved product price **per store**.
>
> **Recommendation-first:** §0 is the decision list (all DECIDED, §7).
> §1 proves the current state with file:line anchors. Code follows
> only via S1–S4 (§6) against the re-frozen literals (§5).

## 0. Verdict and decisions for the human gate

**Verdict: YES — save the product price per store.** Today there is
exactly one global BRL price per product, so across stores the product
price cancels out of every comparison: the "best offer" can only ever
be decided by shipping and coupon differences (Plan 17 froze this
deliberately: "One price per product — there is **no per-store price**;
the per-store fork is availability + shipping + coupon",
`docs/plans/17-phase4-2-sim-data-catalog.md` §1). That was a defensible
scope cut for the x402 plumbing_demo, but it contradicts the human
direction for the helper: a best-offer presentation whose first term
(store price) is structurally identical everywhere cannot demonstrate
the challenge scenario ("Qual loja oferece o menor preço final?",
`DONT-MODIFY-desafio-agentic-payments-x402.md:21`, worked example at
`:29` where store A's public R$200 free-shipping offer beats store B's
coupon-discounted R$180 + R$28 shipping) and cannot exercise a
`decision_driver: "price"` case on price at all (§1.6).

Decisions (recommendation first; each needs an explicit human answer):

| # | Decision | Specifier recommendation |
|---|---|---|
| D1 | Is per-store price needed? | **Yes** (verdict above). Supersede Plan 17 §1's "no per-store price" explicitly; record in the gate note. |
| D2 | Storage shape | **Option A (§2.1):** replace scalar `price_brl`/`price` with `prices_by_store: {store: BRL}` on the product record. One Dynamo item per product, partition key unchanged. Reject a new store×product table (Option B) for this slice — no per-offer attributes (stock/ETA) exist yet to justify it. |
| D3 | Price derivation | **DECIDED by human 2026-12-13: seeded random multiplier ×0.8–1.2 per (product, store) pair, uniform (§2.3).** Anchor = current global `price_brl`; multiplier derived deterministically from `SHA256("{store}:{product_id}")` so regeneration reproduces identical literals; snapped to BRL 2dp; values re-derived at S1 from the seed, then frozen as literals. Supersedes the earlier tier-multiplier candidate (0.95/1.00/1.05) — `price_tier` ordering is no longer monotonic (§2.3). |
| D4 | Legacy fixtures `fone-xyz`/`fone-abc` | **Re-freeze honestly (§5):** let their per-store prices diverge like every other product and amend ACC-035…043/062 numbers. The zero-delta alternative (fixtures exempt from the seeded derivation) is offered but creates two price classes in one catalog — not recommended; D3 as decided applies to fixtures too. |
| D5 | Best-offer computation home | **Shared oracle, buyer-side presentation (§3).** One deterministic `rank_offers`-style function in `shared_python.oracle`, reused by buyer presentation and the evaluator. **No new seller endpoint and no new paid route** (challenge fixes three paid routes; a fourth breaks ACC-025). Seller keeps serving per-store coupon/shipping resources; buyer loops stores. |
| D6 | Buyer access to per-store prices for presentation | **DECIDED (Q5 YES): new free (non-x402) `GET` catalog endpoint (§4)** — not an `/offers` extension, not behind payment, not a buyer-side sim-data import (ADR 0004 buyer↔seller-over-HTTP direction, `apps/buyer-api/src/buyer_api/paid.py:64`). Presentation prompt amendment approved (§3.2). Per-store prices are public catalog data (challenge: publish price/coverage free, `DONT-MODIFY…:45`). |
| D7 | Currency/rounding | **BRL 2dp for all product/shipping/total money; USDC 6dp only for x402 access fees (§3.3).** The brief's "USDC 6dp" applies to route prices (10000/30000/20000 smallest units), never to catalog totals. No BRL→USDC conversion anywhere. |
| D8 | Acceptance impact | **Re-freeze required (§5).** Changing oracle literals changes frozen ACC numbers; per ADR 0005 item 3 that is an acceptance-level change needing human freeze approval before any coder starts. Zero-delta is only possible under D4's rejected variant and only for the legacy-fixture ACCs — the expanded-catalog tests, seed pins, and `EXPECTED_COMMITS` price-driver cases still move. |
| D9 | Slice order | **Sequential S1→S4 (§6), never parallel** (shared oracle/sim-data literals and `features/` — Plan 19 path-disjointness fails by construction). |
| D10 | Delivery of this spec | Doc-only slice. Commit/push/PR of this branch follow the coordinator's human authorization; this spec itself changes no behavior and needs no gate run beyond a clean `git status` showing only this file. |

## 1. Current state — evidence

### 1.1 One global price per product, in three synchronized copies

- **Sim-data (source of the demo catalog):** every product carries a
  scalar `price_brl` plus a `stores` availability list —
  `packages/sim-data/src/sim_data/catalog.py:5,8` (`"price_brl": 4500.00`,
  `"stores": ["china_store", "libre_store", "mara_stores"]`), repeated
  for all 104 products (`catalog.py:1-834`). Tests pin the exact field
  set `{name, brand, price_brl, weight_kg, category, stores}` and the
  scalar's type/positivity/2dp invariant:
  `packages/sim-data/tests/test_catalog.py:139,192-194`.
- **Oracle (sole price truth, literal copy):** `CATALOG` in
  `packages/shared-python/src/shared_python/oracle.py:10-829` mirrors
  the same 104 products with scalar `"price"` (`oracle.py:11,16`) plus
  `"stores"` (`oracle.py:19`). The copy exists by value because
  `shared_python` must not import `sim_data` (import-linter, ADR 0004;
  rationale at `oracle.py:939-945` for shipping, Plan 16 §2 for the
  catalog). Drift risk is managed by pinning the same numbers in tests
  on both sides — the pattern any per-store change must preserve.
- **Dynamo seed (generated copy):** `infra/scripts/generate_seed.py:16,27`
  serializes sim-data `CATALOG` verbatim into
  `infra/src/seed/snapshot.ts`; `infra/src/seed/mapping.ts:4-11,33`
  maps scalar `price_brl` to a Dynamo `N` attribute; the table is
  `product-catalog` with partition key `product_id`
  (`infra/src/main.ts:40-46`); the bundle hash
  `seedBundleSha256` (`mapping.ts:75-87`) fingerprints the seeded
  shape and is emitted as a CloudFormation output
  (`infra/src/main.ts:65-67`).

### 1.2 Store entities: three ids, display names, unused price tiers

Stores are the closed set `china_store` / `libre_store` / `mara_stores`
(display names `ChinaStore` / `TiendaLibre` / `LojasMara`):
`packages/sim-data/src/sim_data/store_profiles.py:1-20`. That file
already **hints** at per-store pricing intent —
`china_store.price_tier = "low_plus_tax"`, `libre_store.price_tier =
"highest"`, `mara_stores.price_tier = "high"` (`store_profiles.py:5,11,17`)
— but nothing reads `price_tier`: it is descriptive metadata only, and
the scalar `price_brl` is identical at every store that sells the
product. Verified counts on the current catalog: 104 products, 212
store appearances (china 68, libre 72, mara 72; 36 products at all
three stores, 36 at two, 32 at one). Any per-store schema therefore
backfills 212 prices, of which 104 already exist as the global anchor.

Availability is the only per-store product attribute today:
`stores[]` filters the aggregator coupon list
(`apps/seller-api/src/seller_api/main.py:309-310`) and nothing else
pricing-related reads it.

### 1.3 Seller: three challenge routes, no per-store price anywhere

`apps/seller-api/src/seller_api/main.py` (route table `:4-7`, offers at
`:871-886`, paid routes at `:888-960`) implements exactly the three
challenge routes — `GET /agregador/cupons` (0.01 USDC),
`POST /loja/cupons/aplicaveis` (0.03 USDC), `POST /entregas/cotacoes`
(0.02 USDC) — and **no product-price endpoint, free or paid**.
`/offers` lists only those three routes' USDC access prices
(`main.py:64-69,877`), never catalog BRL prices.

Resource pricing is store-agnostic by construction:

- `_catalog_subtotal(cart)` sums `float(product["price_brl"]) * qty`
  with **no store parameter** (`main.py:261-278`, price at `:277`).
  Both paid resources that need a subtotal inherit the global price:
  applicable coupons (`main.py:367-397`) and shipping
  (`main.py:418-436`).
- `CatalogSource.get_product` returns the sim-data-shaped record
  (`main.py:119-126`); the Dynamo adapter reconstructs the scalar from
  the `product-catalog` item (`main.py:214-229`, `price_brl` at
  `:225`) — the single Decimal→float normalization site
  (`main.py:165-175`). A per-store map must be normalized there too.
- Coupon selection is per-store already (store match, `min_total_brl`
  vs subtotal, category, first-purchase: `main.py:326-342`; best =
  highest `discount_pct`, source order on ties: `main.py:345-364`) —
  but eligibility is evaluated against the **global-price subtotal**,
  so a coupon can appear/disappear at a store purely because that
  store's price crosses `min_total_brl` once prices diverge (§3.2).
- Shipping is per-store and CEP-driven (`main.py:400-415`): base +
  per-km × distance(postal_code), method-independent; LojasMara free
  at/above its threshold else a flat below-threshold cost. The
  subtotal feeding the LojasMara threshold is again the global one.

### 1.4 Buyer: paid tools exist, price presentation does not

Buyer paid tools are thin typed wrappers over the three seller routes
(`apps/buyer-api/src/buyer_api/tools.py:89-111`; request builders at
`apps/buyer-api/src/buyer_api/paid.py:184-212`; inputs at
`paid.py:162-181` — cart is `{product_id, qty}` only). There is **no
free catalog-read tool and no deterministic best-offer computation in
the buyer**: the agent tools are `get_checkout_context`,
`commit_order`, `clear_product_lock` plus the resolved paid profile
(`apps/buyer-api/src/buyer_api/agent.py:77-86`), and the system prompt
forbids price reporting entirely — "Do NOT report prices to the user.
The order system computes the final price at checkout"
(`packages/shared-python/src/shared_python/prompts.py:7`; commit
carries no prices, `prompts.py:8-9`, `tools.py:51-64`). So today's
"best offer" is an LLM judgment over coupon/shipping payloads whose
product-price term is identical per store, and the presented result
is a commit, not a ranked offer list. A helper that *presents* the
best offer needs both the per-store prices (§4, D6) and a deterministic
ranking (§3, D5) — neither exists yet, independent of the schema change.

`OrderCommit` itself needs **no change**: it already carries `store`
+ `product_id` + optional `coupon_code`
(`packages/shared-python/src/shared_python/schemas.py:12-21`), which
is exactly the key a per-store price lookup needs. ACC-044/045
(closed commit shape, rejects price fields) survive untouched.

### 1.5 Oracle final price and evaluator: store enters only via shipping/coupon

`compute_final_price(commit, inv)` (`oracle.py:980-998`):

```
catalog_subtotal = product["price"]                     # global, :985
if coupon_applies(...): subtotal -= coupon_discount     # :988-991
shipping = pickup ? 0 : base+per_km*distance(CEP)       # :993-996
            (mara: free >= 150 else 20.00 flat, :971-974)
return round(subtotal + shipping, 2)                    # :998
```

`coupon_applies` checks coupon-store match, category, first-purchase
profile, and `float(product["price"]) >= min_total` — again the global
price (`oracle.py:908-923`); the discount is `round(subtotal × pct,
2)` (`oracle.py:926-930`). Shipping constants are literal copies of
sim-data values (`oracle.py:939-977` vs
`packages/sim-data/src/sim_data/postal_code_distance.py:2-20`, duplicated
again in seller `main.py:400-415`).

The evaluator trusts nothing from the agent: it recomputes both
actual and expected commits through the same oracle and compares
within 0.01 BRL (`benchmarks/evaluator.py:47,68-75`). `EXPECTED_COMMITS`
(`packages/shared-python/src/shared_python/cases.py:10-32`) keys the
seven benchmark cases; two of them (`china-vs-libre-standard-01310`,
`china-vs-libre-pickup-01310`, `cases.py:36-60`) name a
`decision_driver: "price"` / `"free_sufficient"` cross-store comparison
on `fone-xyz` — a comparison the global price makes price-independent
by construction (pickup case: both stores price identically, so
"free data sufficient" can only mean "any store passes on price").

### 1.6 Challenge constraint (read-only)

`DONT-MODIFY-desafio-agentic-payments-x402.md:9,21-29,45`: business
data may be fictional; product prices are in BRL ("Use reais para os
preços de produtos"); the three paid routes and their USDC example
prices are fixed; the buyer "compara as ofertas" and publishes
offer price/coverage free. Per-store BRL catalog prices are fully
inside the mandate; a fourth paid route or USDC-denominated catalog
prices would not be. This file is never edited.

## 2. Target data model

### 2.1 Recommended shape (Option A): `prices_by_store` on the product

Replace the scalar with a store-keyed map in all three copies:

```python
# sim-data catalog.py / oracle.py (field name price_brl -> prices_by_store; oracle "price" -> same)
"prod_1001el482": {
    "name": "Sony PlayStation 5 Slim Digital 825GB",
    "brand": "Sony",
    "prices_by_store": {"china_store": ..., "libre_store": ..., "mara_stores": ...},
    "weight_kg": 3.9, "category": "electronics",
    # "stores": [...] REMOVED — availability is the map's key set
}
```

Rules: keys ⊆ `{china_store, libre_store, mara_store}`, non-empty, no
duplicates possible (dict), canonical insertion order
china/libre/mara; every value BRL float > 0, 2dp. Availability
questions answer `store in prices_by_store` — one source of truth, no
`stores[]`/`prices` drift. `weight_kg`/`category` stay product-level
(current shipping is weight-independent, F2 frozen).

### 2.2 Option B (rejected for now): separate offer records

A `product-offers` table/record set keyed `(product_id, store)` (212
records). Cleaner if offers later gain stock/ETA/condition attributes,
and queries per store become native. Rejected here: it forces a new
Dynamo table + seed bundle + seller join (`get_product` →
`list_offers(product_id)`) in the same slice as the acceptance
re-freeze, doubling the blast radius for zero current benefit.
Revisit if a future slice adds per-offer attributes.

### 2.3 Derivation from current globals — DECIDED: seeded random ×0.8–1.2

**Human decision D3 (2026-12-13, relayed via coordinator):** per-store
prices are derived from the current global anchor by a random
multiplier in `[0.8, 1.2]` **per (product, store) pair**, uniform.
This replaces the tier-multiplier candidate previously proposed here
(0.95/1.00/1.05 keyed off `price_tier` hints); `price_tier` is
therefore no longer monotonic in price and should be dropped or
re-scoped to shipping/coupon profiling in S1 (gate Q3).

The derivation must be **deterministic and reproducible** — "random"
means pseudo-random from a fixed seed, never runtime randomness, so
oracle literals are stable across regenerations and auditable:

```
anchor(product)      = current global price_brl (pre-change literal, §1.1)
for store in product.stores:
    material         = f"{store}:{product_id}"          # UTF-8, e.g. "libre_store:fone-xyz"
    u64              = int.from_bytes(SHA256(material)[:8], "big")
    u                = u64 / 2**64                        # uniform in [0, 1)
    multiplier       = 0.8 + 0.4 * u                      # uniform in [0.8, 1.2)
    price_brl(store) = Decimal(anchor * multiplier) quantized to 2dp, ROUND_HALF_UP
```

Rules:

- **Generation-time only.** The formula runs once in S1 (a throwaway
  generation script or test vector computation, not shipped runtime
  code); the resulting 212 literals are transcribed into sim-data,
  copied by value into the oracle (Plan 16 §2 pattern), and frozen.
  Runtime code never derives prices — `compute_final_price` reads
  stored literals only. Re-running the formula before freeze must
  reproduce the identical literals (SHA-256 integer extraction is
  language-agnostic, unlike `hash()`/`PYTHONHASHSEED`-dependent seeds;
  do not use Python `hash()` or unseeded `random`).
- **Anchor:** every store for a product derives from that product's
  single current global price; no store is the guaranteed anchor, and
  the global scalar is deleted when `prices_by_store` lands (§2.1) —
  the pre-change literals remain recoverable from git history.
- **Rounding:** BRL 2dp `ROUND_HALF_UP` (D7). Prices are no longer
  round multiples of 10.00 (Plan 21 §1 convention ends with this
  change); tests pin `round(price, 2) == price` and `> 0` instead.
- **Expected spread effects (intended):** max/min store price for a
  3-store product can reach ×1.5 (1.2/0.8) and typically spans
  ×1.1–1.3. Consequences the gate accepts by deciding D3: (i) for most
  products the cheapest store **flips** versus today's shipping-only
  ranking — that is the point of the change; (ii) price spread
  (±20% of anchor) dwarfs shipping (≤ ~30 BRL) and usually coupons
  for expensive products, so `decision_driver: "price"` becomes real,
  while for cheap products (e.g. 50.00 anchor) shipping/coupon still
  contend; (iii) coupon `min_total_brl` eligibility and the LojasMara
  150.00 free-shipping threshold will cross differently per store —
  ACC fixtures in §5 must be re-chosen **after** seeing generated
  literals, never pre-committed blind.

Backfill procedure (coder slice S1, mechanical): compute the 212
values with the formula above, transcribe literals into sim-data,
copy by value into oracle. Verification: tests pinning total offer
count (212), per-store counts (68/72/72), a derivation-reproduction
test vector (formula → literal for a fixed sample pair, computed at
S1 — literals are chosen then, not in this spec), and shape
invariants (`test_catalog.py:225,235` precedent).

### 2.4 Backwards compatibility

- **Wire/internal:** `OrderCommit`, paid-tool inputs, and the three
  seller routes' request shapes are unchanged. Response shapes change
  only where a subtotal/discount is computed from price (values change,
  keys don't) plus the new free catalog read (D6/Q5).
- **Dynamo/seed:** `product-catalog` keeps partition key `product_id`;
  the item replaces `price_brl N` with `prices_by_store M`. The table
  has `RemovalPolicy.DESTROY` and is seed-rebuilt
  (`infra/src/main.ts:45`), so no in-place migration exists or is
  needed — but `seedBundleSha256` output changes by construction and
  `infra/test/seed-mapping.test.ts` pins (field sets, `TWO_DECIMAL`
  format, sample `4500.00`) must be updated in S2. Snapshot versioning:
  treat the sha change as the version signal; no separate version
  field is proposed (the bundle hash is already the fingerprint,
  `infra/src/main.ts:65-67`).
- **Compat variant (rejected, D4):** exempting the legacy fixtures from
  the seeded derivation (all stores at the anchor) would keep
  ACC-035…043/062 literals byte-identical while diverging the 102
  expanded products. Offered for completeness; not recommended (two
  catalog classes; the seven benchmark cases all use `fone-xyz`, so
  `EXPECTED_COMMITS` would still not exercise price divergence). D3 as
  decided applies the seeded derivation to **every** product,
  fixtures included.

## 3. Best-offer computation contract

### 3.1 Where computed

New deterministic function in `shared_python.oracle` (working name
`rank_offers(product_id, inv, candidate_coupons) -> list[OfferTotal]`),
the single implementation reused by buyer presentation and by the
evaluator's expected-commit derivation. The seller does **not** gain a
ranking endpoint (D5): it keeps answering per-store coupon/shipping
questions; the buyer loops the product's stores. Rationale: the oracle
is already "the sole source of price truth" (Plan 12 Phase 2) and the
evaluator already recomputes through it (`evaluator.py:68-69`);
duplicating ranking in seller + buyer + evaluator is exactly the
triplication the duplication gate punishes (Plan 41 §4).

### 3.2 Formula (extends `compute_final_price`, does not fork it)

For each store selling the product, with the existing rules unchanged
except the price source:

```
store_price   = prices_by_store[store]                       # BRL, was product["price"]
discount      = coupon_discount(code, store_price) if coupon_applies(code, store, store_price, profile)
                # eligibility min_total now vs store_price (oracle :923; seller :336)
shipping      = compute via existing rule (pickup 0; mara threshold vs store_price
                pre-discount, preserving oracle :996 / seller :406-408 semantics)
total         = round2(store_price - discount + shipping)    # BRL
```

`compute_final_price(commit, inv)` becomes the single-store case of
the same arithmetic (signature unchanged — `commit.store` selects the
price), so evaluator and benchmarks keep working without a forked
formula. Coupon *selection* per store stays the seller's existing
"highest eligible `discount_pct`, source order on ties" rule
(`main.py:352-364`); ranking compares the resulting **totals**, never
raw percentages (a 25% coupon on a high store price can lose to a 10%
coupon on a low one — the helper's whole point).

Inputs: `product_id`, `InvocationState` (CEP/postal code, shipping
method, customer profile — `schemas.py:24-39`), per-store applicable
coupon (from the paid tool or, in tests, the oracle mirror). Output:
ranked offers `{store, store_price, coupon_code|null, discount,
shipping, total}` with the winner first; presentation to the user is
the buyer's chat surface (prompt change in S3 — today's "do not report
prices" rule, `prompts.py:7`, is scoped to the *commit* path and must
be amended deliberately, not silently, since it exists so the agent
cannot influence measured price: the evaluator recomputes from the
commit regardless, `evaluator.py:42-44`).

### 3.3 Currency and rounding (correction to the brief)

Two disjoint money domains, already pinned in code — do not merge:

- **Catalog money (BRL):** store price, discount, shipping, total.
  All `round(..., 2)` (`oracle.py:930,998`; seller `main.py:278,394,411-415`).
- **x402 access money (USDC, 6dp):** route prices 0.01/0.03/0.02
  (`main.py:56-69`), wire amounts in smallest units
  `int(usdc × 10^6)` → `10000/30000/20000` (`main.py:81-82,92`;
  asserted in ACC-026). Buyer ledger/cap accounting is USDC and is
  untouched by catalog BRL changes.

### 3.4 Tie-breaking — DECIDED (Q6): present both tied offers

**Human decision Q6 (2026-12-13), overriding the earlier
canonical-single-winner proposal:** this is a recommendation service,
not the final purchase, so no canonical pick is forced on the user.

Ranking (`rank_offers`, user-facing): order by 1. lowest `total`
(BRL round2), 2. lowest `shipping`, 3. highest discount amount.
Offers equal through step 3 are **tied**: `rank_offers` returns both
(or all) tied offers flagged `tied: true`, and the presentation layer
shows both to the user. Canonical store order
(`china_store < libre_store < mara_stores`, the catalog's existing
canonical order) is used **only** as a stable sort key for display
ordering of non-tied offers — never to silently drop a tied offer.

Commit path (determinism preserved): when a single `commit_order` is
required (purchase simulation / evaluator replay), the canonical
order **is** applied inside commit selection to choose
deterministically among tied offers, so `compute_final_price` and
`EXPECTED_COMMITS` stay reproducible. Presentation shows both;
commit picks canonically. The two layers must not be conflated:
`rank_offers` never discards a tie, `commit_order` selection never
invents a price difference.

Pickup and delivery rankings are never mixed (shipping method is an
inv-level input). The LojasMara threshold and coupon `min_total_brl`
semantics in Q6's second half are unchanged: evaluated on the
pre-discount per-store price (§3.2).

## 4. API / wire deltas

| Surface | Delta | Anchor |
|---|---|---|
| Seller `CatalogSource.get_product` | Returns `prices_by_store` instead of `price_brl`; `stores` derived from keys | `main.py:119-126,214-229` |
| Seller `_catalog_subtotal(cart)` → `_catalog_subtotal(cart, store)` | Price lookup becomes per-store; unknown store-for-product → 422 (same `_UnknownReference` path) | `main.py:261-278` |
| Seller applicable/shipping resources | Request/response **keys unchanged**; `subtotal_after_discount` / shipping `cost` values recomputed per store | `main.py:367-436` |
| Seller aggregator filter | `product["stores"]` → keys of `prices_by_store` | `main.py:309-310` |
| Seller free catalog read (D6/Q5) | **DECIDED (Q5 YES): new free (non-x402) `GET` endpoint** exposing per-store prices for presentation — not an extension of `/offers` (ACC-025's three-route listing semantics untouched). Exact path/shape fixed in S2 (`GET /catalog/products`-style; specifier proposal, S2 confirms) | `main.py:871-886` |
| Dynamo `product-catalog` item | `price_brl N` → `prices_by_store M{store:N}`; PK `product_id` unchanged; seed `mapping.ts`/`snapshot.ts`/`generate_seed.py` regenerated | `mapping.ts:25-38`, `main.ts:40-46` |
| Buyer `paid.py` | No request-shape change (cart/store/CEP inputs already sufficient); new presentation consumes catalog read + ranked offers | `paid.py:162-212` |
| Buyer prompt/tools | Amend "do not report prices" scoping; optionally expose `rank_offers` result via existing context tool — no new paid tool | `prompts.py:7`, `tools.py:27-48` |
| Evaluator / `EXPECTED_COMMITS` | `compute_final_price` signature unchanged; expected commits for price-driver cases may flip store once prices diverge (§1.5, §5) — values re-derived, then frozen | `evaluator.py:68-69`, `cases.py:10-32` |

## 5. Acceptance impact — re-freeze required

**Plain statement (ADR 0005 item 3): the oracle is frozen acceptance.**
Plan 12 Phase 2 froze ACC-001…066 (now …078) with "oracle as the sole
source of truth for price" and Plan 17 §1 froze the global-price
schema at the human gate on 2026-12-11. Changing oracle price literals
changes the expected BRL in every scenario below; that is an
acceptance-level amendment requiring explicit human approval and
re-freeze **before** coding — not a coder-discretion refactor. There
is no zero-delta path that both diverges prices and keeps these
literals (except the rejected D4 variant, which only preserves the
legacy-fixture subset).

ACCs assuming the global price (numeric or decision-level):

| ACC(s) | Assumption | Effect of divergence |
|---|---|---|
| ACC-035, 036, 037, 038 (`006:21-50`) | `fone-xyz` = 200.00 at libre **and** mara (pickup) | Libre/mara literals split; each scenario keeps its current store's new price |
| ACC-039, 040 (`006:52-64`) | `fone-abc`/`fone-xyz` vs `DESCONTO20` min 200 at mara | Mara price decides eligibility at the boundary — values change, boundary semantics must be re-pinned |
| ACC-041 (`006:66-81`) | 200.00 + per-store shipping (china 205.15 / libre 208.25 …) | Shipping-only differences become price+shipping; outline rows re-derived |
| ACC-042, ACC-062 (`006:83-96`) | `fone-abc` 150.00 / `prod_2005hw904` 50.00 vs mara 150 threshold | Mara prices move across the free-shipping threshold — threshold-crossing cases must be re-chosen deliberately |
| ACC-043 (`006:98-105`) | `fone-xyz` 200 / `prod_2003hw286` 1000 at libre, `ELETRO10` | Libre literals split |
| ACC-029, 030 (`005:53-70`) | Seller subtotal from global price (200→180; 1000→null) | Libre values change; category/no-match semantics unchanged |
| ACC-048, 050 (`006:133-150`) | Evaluator sees 205.15 vs 208.25 | Reason strings re-derive from new oracle values |
| ACC-051 + cases (`006:152-158`) | 7 cases well-formed; `china-vs-libre-*` expected commits assume price-equal `fone-xyz` | Case validity unchanged, but `decision_driver` may flip (`price` ↔ `shipping`) once derived prices are known; `EXPECTED_COMMITS` re-derived in S3/S4. Q6 tie rule does not change ACC-051 validity — any exact tie in presentation shows both offers (ACC-084) while the expected commit still picks canonically (§3.4) |
| ACC-001 (`001:18-27`) | Generic flow "calls shipping quotes for the best offers" | No numeric BRL literal; flow gains a price term — binding text may need a ranked-offer step (unfrozen until gate) |
| ACC-005 (`001:56-62`) | "Sufficient free data → expected commit" | Free-sufficiency now requires per-store prices in free data (D6); expected commit may flip per derived prices |

Unaffected (no BRL catalog literal): ACC-002/003/004 (USDC spend
0.05/0.03 only), ACC-025–028/031–034/063–065 (x402 USDC terms),
ACC-044/045 (`OrderCommit` shape — store already carried,
`schemas.py:12-21`), ACC-046/047 (metadata/result closed sets).
ACC-041's shipping *rule* (base + per-km × CEP distance, F2) and
ACC-042/062's LojasMara threshold *rule* are unchanged — only the
price inputs they combine with move.

**Zero-delta vs re-freeze (plain recommendation: re-freeze).** Under
D3 as decided, every literal above is re-derived at S1 from the seed
(§2.3) and then frozen; the spec deliberately does **not** pre-commit
numbers, because ACC-039/040 (coupon minimum boundary) and
ACC-042/062 (LojasMara 150 threshold) can only be re-pinned sensibly
against the generated values. Zero-delta exists only under the
rejected D4 variant (fixtures exempt) and even then only for the
fixture ACCs — seed pins, schema tests, and evaluator reason strings
still move. Per ADR 0005 item 3, the amended literals and the new
scenarios need explicit human freeze approval before S1 starts —
**given at the 2026-12-13 gate for the re-freeze path and ACC-079…086
(Q4 YES, §7)**; the S1-derived literals themselves are frozen at the
S1-output gate, and ACC-087…090 (budget degradation) are frozen at
the S4 gate. This spec proposes, the human freezes. No `.feature`
file is written by this slice.

**Proposed Gherkin delta (for human freeze; NOT written here):** new
file `features/009-per-store-pricing.feature`, next free ids
ACC-079…, scenarios:

1. **ACC-079 — Price decides pickup ranking:** same product, pickup,
   two stores with different derived prices → lowest-price store wins
   (today: impossible — prices are equal by construction).
2. **ACC-080 — Price beats shipping:** cheaper store price outweighs
   its higher shipping; total (price + shipping) ranking asserted.
3. **ACC-081 — Coupon flips the winner:** store B's eligible coupon
   discount makes its total lower than store A's lower shelf price.
4. **ACC-082 — Coupon eligibility is per-store:** same product/cart,
   coupon `min_total_brl` met at one store's derived price, missed
   at another's → discount applies only where met.
5. **ACC-083 — LojasMara threshold on per-store price:** derived
   mara price ≥150.00 → free standard shipping; a second product
   <150.00 at mara → paid flat (re-pinned at S1 values).
6. **ACC-084 — Tied totals present both offers (Q6):** constructed
   exact-total tie (via test-local catalog fixture, oracle-test
   precedent) → `rank_offers` returns both offers flagged `tied`
   and the presentation shows both; no canonical winner is forced
   on the user. Commit selection over the same tie still resolves
   canonically (§3.4) so `compute_final_price`/`EXPECTED_COMMITS`
   stay deterministic.
7. **ACC-085 — Unknown store for product:** commit/store with no
   `prices_by_store` entry → oracle `ValueError` / seller 422, never
   priced at 0 or at another store's price.
8. **ACC-086 — Agent-reported price still ignored:** evaluator
   recomputes from commit + per-store oracle literals (extends
   ACC-048/050 semantics to divergent prices).

**Budget-limited degradation (human addition 2026-12-13; KPI
presentation cases — numbering/text proposed here, human freeze at
the S4 gate):** the full paid tool set costs 0.01 (aggregator) +
0.03 (per-store coupons) + 0.02 (shipping) = 0.06 USDC, above the
default per-task budget ("por tarefa", suggested 0.05,
`DONT-MODIFY…:46`; ACC-003/004 forks price the subsets at 0.05/0.03).
When the cap cannot fund every tool, the helper must degrade
**honestly**: rank from funded tools only, report blocked items,
never silently overspend or fabricate the missing term. Outcomes
must be KPI-visible (full / partial / blocked counts) so the
presentation layer can distinguish "best offer found" from "best
offer affordable to verify":

9. **ACC-087 — Cap below full set degrades to partial ranking:**
   task cap 0.05 USDC, generic delivery flow (full set 0.06) →
   agent funds aggregator + applicable (0.04) or another affordable
   subset in flow order, presents a partial ranking from funded
   data only, reports the unfunded shipping term as blocked, and
   spends ≤ cap (no signature after exhaustion; ACC-006/020/021
   semantics preserved).
10. **ACC-088 — Blocked items are reported, not hidden:** every
    presentation produced under a binding cap lists which tool(s)
    were blocked (name/route + cost) alongside the offers; a partial
    ranking is never presented as a full ranking.
11. **ACC-089 — KPI outcome recorded:** each run records exactly one
    outcome class — `full` (all needed tools funded), `partial`
    (≥1 funded paid tool, ≥1 blocked), `blocked` (a needed tool
    blocked with no paid data funded) — alongside `spend_usdc`
    (ACC-052 ledger truth), so benchmark aggregates can report
    full/partial/blocked counts per profile.
12. **ACC-090 — Zero-cap degradation:** cap 0 disables paid purchases
    (ACC-020) → presentation falls back to free catalog data only
    (per-store prices via the free GET read, Q5), ranks on price
    alone with shipping/coupon terms explicitly marked unfunded,
    and spends 0.00 USDC.

Plus literal amendments to ACC-029/030, ACC-035–041, ACC-042/043,
ACC-048/050, ACC-062 (values re-derived at S1, frozen at the gate
that approves S1 output — see §7 Q4).

## 6. Slice split (sequential; Plan 12 foundation order)

| Slice | Scope | Paths (disjointness) | Depends on |
|---|---|---|---|
| **S1 — oracle/schema + sim-data** | `prices_by_store` in sim-data `catalog.py` + oracle literal copy; seeded derivation (§2.3) transcribed as literals; `compute_final_price` per-store lookup; `rank_offers` in oracle; schema/test invariants; `price_tier` re-scope | `packages/sim-data/src/sim_data/catalog.py`, `packages/shared-python/src/shared_python/oracle.py`, their tests + root `*_hardening` mirrors | Human freeze (§7 gate) — S1 output literals are the freeze artifact |
| **S2 — seller + Dynamo + seed** | `_catalog_subtotal(cart, store)`, `DynamoCatalogSource` map normalization, aggregator filter by price keys, free catalog read (D6 surface as gated); seed `mapping.ts`/`snapshot.ts`/`generate_seed.py`, `seedBundleSha256` change | `apps/seller-api/src/seller_api/main.py`, `infra/src/seed/*`, `infra/scripts/generate_seed.py`, seller/infra tests | S1 shape + literals frozen |
| **S3 — buyer + evaluator** | Presentation consumes ranked offers + free catalog read; prompt scoping amendment; **budget-degradation honesty** (partial ranking from funded tools only, blocked items reported, KPI full/partial/blocked outcome with `spend_usdc` — §5 ACC-087…090; enforcement reuses existing cap hooks ACC-006/020/021, no new spend path); `EXPECTED_COMMITS` re-derived (possible store flips, `decision_driver` updates); evaluator tolerance/reason pins updated | `apps/buyer-api/src/buyer_api/{tools,paid,agent}.py`, `packages/shared-python/src/shared_python/{cases,prompts}.py`, `benchmarks/evaluator.py` | S1 literals + S2 wire |
| **S4 — benchmarks + acceptance bindings** | Apply frozen Gherkin delta (§5: ACC-079…086 as gated Q4, ACC-087…090 budget-degradation scenarios frozen at the S4 gate) to `features/*.feature` + step bindings; benchmark expectation updates incl. full/partial/blocked KPI aggregates; docs exit records | `features/**`, `benchmarks/tests/**` | S1–S3 green scoped gates |

**Path-disjointness: none — deliberately sequential.** S1–S4 share
the price literals and schema shape by construction (oracle copy ↔
sim-data ↔ seed snapshot ↔ seller reader), and S4 touches the shared
`features/` tree. Per Plan 19, parallel sessions require
path-disjoint slices with no dependency on in-flight output; that
test fails here, so S1–S4 run one at a time in foundation order
(Plan 12 Phase 4: shared-python → sim-data → seller → buyer →
benchmarks), each closing scoped-green before the next starts. No
slice may borrow literals from a later slice.

**Mutation / duplication risks (Plan 41 §4 caveats, binding here):**

- **Duplication margin thin** — 10 clones vs the 0.8% threshold at
  last wrap-up; verbatim-copy test fakes tip the gate. The oracle ↔
  sim-data ↔ seller literal triplication is pre-existing and forced
  by import-linter contracts, but S1 must not add a fourth copy:
  ranking arithmetic lives once in `oracle.py` (§3.1); seller keeps
  only its existing coupon/shipping mirrors. Prefer shared fakes in
  new tests.
- **Mutation blind spot** — mutmut collects root `tests/` only;
  app-tree tests cannot kill mutants. Root `*_hardening` mirrors are
  mandatory for S1–S3 production changes (new price lookup,
  eligibility flip, ranking tie-breaks are exactly the mutants that
  survive shallow tests).
- **Test-basename collisions** — duplicate basenames across
  package/root tests break prepend-mode collection; root mirrors use
  `*_hardening`. Do not retry global `--import-mode=importlib`.
- **CRAP < 10** — `rank_offers` must stay one small function;
  eligibility/tie-break branching belongs in existing
  `coupon_applies`/`_coupon_eligible` mirrors, not a new decision
  tree in buyer or evaluator.

**Effort estimate:** S1 medium (212 literal transcriptions + oracle
rework + hardening mirrors); S2 medium (seller signature change ripples
through applicable/shipping/aggregator + seed regeneration + infra
pins); S3 small–medium (prompt/presentation + expected-commit flips);
S4 small (bindings + literals). Total ≈ 4 sequential gauntlet slices;
the re-freeze gate (§7) is on the critical path before S1.

## 7. Gate questions — all DECIDED (human, 2026-12-13)

- **Q1 — DECIDED YES:** per-store pricing adopted; Plan 17 §1's
  "no per-store price" decision explicitly superseded (§0 D1).
- **Q2 — DECIDED Option A:** `prices_by_store` map on the product
  record (§2.1); no separate offer table in this work.
- **Q3 — DECIDED CONFIRMED:** seeded random ×0.8–1.2 per
  (product, store) from `SHA256("{store}:{product_id}")`, anchor =
  current global price, BRL 2dp `ROUND_HALF_UP`, fixtures included,
  `price_tier` dropped/re-scoped; best-store flips intended (§2.3).
- **Q4 — DECIDED YES (re-freeze):** amended ACC literals
  (ACC-029/030, 035–041, 042/043, 048, 050, 062) re-derived at S1
  from generated values (frozen at S1-output gate), plus ACC-079–086
  in new `features/009-per-store-pricing.feature` (§5). Zero-delta
  variant rejected. (ACC-087…090 budget-degradation scenarios,
  added 2026-12-13, freeze at the S4 gate.)
- **Q5 — DECIDED YES:** new free `GET` catalog endpoint (not an
  `/offers` extension) for buyer presentation (§4); presentation
  prompt amendment approved — scoped to presentation, never the
  commit path (§3.2).
- **Q6 — DECIDED with override:** LojasMara threshold and coupon
  `min_total_brl` semantics confirmed (pre-discount per-store
  price). **Tie rule overridden:** if totals tie after shipping
  and coupons, **present both offers** flagged `tied` — no canonical
  pick forced on the user; canonical order applies only inside
  commit selection for determinism (§3.4, ACC-084).
- **Q7 — DECIDED YES:** sequential S1→S4 (§6), scoped gates per
  slice, no parallel sessions on this work.

## 8. Directive check (ADR 0005 / Plan 12) — explicit flags

- **ADR 0005 item 3 (frozen human acceptance) — DIRECT CONFLICT if
  coded before re-freeze.** The oracle is the frozen price truth
  (Plan 12 Phase 2; ACC-035…043/062). Changing its literals under D3
  amends acceptance; §5/§7 Q4 re-freeze approval must precede S1.
  This spec changes no literals and no `.feature` files.
- **Plan 17 §1 frozen schema — superseded by gate Q1 (2026-12-13).**
  "One price per product — there is no per-store price" was
  human-approved 2026-12-11 and is explicitly superseded (§7 Q1);
  S1 may start only against the re-frozen literals (§5).
- **ADR 0005 item 2 (pinned gates)** — unchanged thresholds; each
  slice closes with scoped `/gates` evidence, CRAP < 10, mutation
  with no new survivors in touched lines (Plan 12 Phase 4 exit).
- **ADR 0005 item 4 (author ≠ reviewer)** — reviewers downstream
  receive diff + raw gate output + frozen ids only; the seeded
  derivation script (if kept as a test helper) is generation tooling,
  not a reviewer input substitute.
- **ADR 0004 dependency direction** — `shared_python` must not import
  `sim_data` and vice versa: literal-copy pattern preserved (§1.1);
  buyer talks to seller over HTTP only (`paid.py:64`), hence D6's free
  catalog read rather than a buyer-side sim-data import.
- **Plan 12 foundation order** — S1 (shared-python/sim-data) precedes
  seller precedes buyer precedes benchmarks (§6), matching Phase 4.
- **Challenge (`DONT-MODIFY…`, read-only)** — three paid routes and
  USDC access prices unchanged; product money stays BRL fictional
  (`:5,9,21-29`); no fourth paid route proposed (D5).
- **No-commit rule** — this spec slice is doc-only; commit/push/PR of
  the spec branch follows explicit human authorization relayed by the
  coordinator (Plan 19 marshaling), never a merge by the slice session.

## 9. Risks and open items

- **Generated literals may strand ACC fixtures:** after S1 derivation,
  required boundary conditions (coupon minimum, LojasMara threshold,
  exact tie) may not hold for the current fixture products. Mitigation
  in §5: re-pick fixtures at S1 against generated values, or use
  test-local oracle fixtures (existing precedent,
  `features/006…:7-8`, `test_oracle.py` local-catalog legs) — human
  chooses at the S4 freeze, not silently in code.
- **`EXPECTED_COMMITS` flips:** `china-vs-libre-*` and cap cases use
  `fone-xyz`; derived prices may flip the expected store and the
  `decision_driver`. S3 re-derives; a flip is a spec-correct outcome,
  not a regression — but benchmark history comparability breaks
  (note in S4 exit record).
- **Seed/dynamo drift:** three copies (sim-data, oracle, snapshot)
  must land in the same freeze; S2's `seedBundleSha256` change will
  look like a seed regression in infra tests until pins update —
  expected, recorded in §2.4.
- **Presentation vs commit-price firewall:** exposing ranked prices
  to the user (Q5) must not let agent-reported prices leak into
  evaluation; evaluator recomputation (`evaluator.py:68-69`) and
  ACC-086 keep the firewall. Prompt amendment wording is an S3
  review item for the cleaner/architect roles.
- **Budget-degradation honesty (ACC-087…090):** partial rankings
  under cap must never be presented as full rankings; S3 reuses the
  existing cap hooks (ACC-006/020/021) rather than a new spend path,
  and the KPI outcome class must come from ledger truth (ACC-052),
  not agent self-report.
- **Random-derivation auditability:** if the generation script is
  discarded after S1, reproducibility rests on §2.3's formula +
  pinned test vectors. Recommend keeping the vector test (formula →
  literal sample) permanently in both sim-data and oracle suites so a
  future "regenerate" cannot silently drift.

---

### S1 outcome (2026-12-13, slice/per-store-s1-oracle)

Implemented and QA-PASS (gauntlet sequence coder → cleaner → architect →
hardender → qa; loops: coder step-cap ×2 resumed, cleaner step-cap ×1
resumed, no gate-cause bounces).

- **Schema:** both catalogs carry `prices_by_store` (canonical china/libre/mara
  order); scalar price and `stores` deleted; `price_tier` dropped (Q3).
  Oracle copy uses entry key order `prices_by_store` first (cleaner:
  breaks the jscpd mega-clone the identical token shape created;
  duplication back to HEAD baseline 9 clones / 0.55%).
- **Derivation:** `sim_data.price_derivation.derive_price_brl` (generation-time
  only) + `packages/sim-data/scripts/generate_prices_by_store.py` (frozen
  anchor snapshot) reproduce all literals. Evidence: 104 products, 212
  offers, china 68 / libre 72 / mara 72; `fone-xyz` 175.14/182.01/216.53;
  `fone-abc` mara 125.04; `prod_2003hw286` libre 806.89; `prod_2005hw904`
  mara 42.79. QA independently recomputed all samples (hashlib+Decimal).
  No runtime randomness/`hash()` in shipped src (AST-verified).
- **Oracle:** `compute_final_price` per-store (unknown store raises
  `ValueError` even on pickup, ACC-085); `coupon_applies` minimum vs
  pre-discount per-store price; new `rank_offers` (total → shipping →
  discount → canonical display; Q6 ties flagged `tied=True`, never dropped).
- **Acceptance binding:** ACC-079..086 bound+passing (`features/009`);
  ACC-035..043 + ACC-062 bound+passing with re-derived literals (ACC-042
  fixture re-picked fone-abc → fone-xyz per §5 deliberate threshold
  re-choice); ACC-029/030 data legs pass, HTTP legs BLOCKED-BY-S2
  (`seller_api/main.py:277 KeyError price_brl`, expected sequential state).
  ACC-087..090 absent (S4 freeze). 6 skips in 006 are pre-existing unbound
  ACC-046/048/049/050/051/052.
- **Gates (scoped, S1 exit per §6):** scoped pytest 529 passed / 6 skipped;
  lint PASS; deps PASS (4 KEPT, architect PASS); duplication PASS (baseline);
  CRAP touched max 7.0 < 10; mutation on touched lines PASS — 26 manual
  mutants, 0 survivors (pinned mutmut runner is whole-suite and cannot pass
  until S2/S3 legs land; 4 hardender tests added, oracle.py at 100% cov).
  Full-repo gates remain red ONLY on S2/S3-owned legs (seller scalar reads,
  buyer/benchmark literals) — expected, recorded per ACC above.

---

### S2 outcome (2026-12-13, slice/per-store-s2-seller)

Implemented and QA-PASS (gauntlet sequence coder → cleaner → architect →
hardender → qa; loops: coder step-cap ×2 same-session resumed + 1
re-sliced fresh coder invocation for the dynamo-mirror remainder, which
was completed by the hardender in its owned `tests/**` scope; cleaner
step-cap with gates completed (no-op PASS); qa step-cap ×1 + fresh-qa
verdict invocation. No gate-cause bounces, no threshold renegotiated.
Delivery (commit/push/PR on this branch) per human authorization
2026-12-13; no deploy — coordinator deploys SellerLambda and runs the
seed after merge.)

- **Seller:** `CatalogSource.get_product` returns `prices_by_store`
  (sim-data record shape; Dynamo adapter normalizes the `M{store:N}`
  map to floats in the same key order — byte-identical outputs,
  parity-pinned by exact-equality tests). `_catalog_subtotal(cart,
  store)` prices per store; unknown store-for-product raises the
  existing `_UnknownReference` → 422 path (never 0, never another
  store's price). Applicable-coupon and shipping resources recompute
  subtotals per store with unchanged response keys, so coupon
  `min_total_brl` eligibility and the LojasMara 150.00 threshold now
  evaluate on the pre-discount per-store price (§3.2). Aggregator
  store filter derives from the price-map keys.
- **Free catalog read (Q5/D6, path fixed in S2):** `GET
  /catalog/products/{product_id}` — free (no x402 gate; recording-fake
  tests assert zero verify/settle calls), 200 with `product_id, name,
  brand, prices_by_store, weight_kg, category`, 404 for unknown
  products, served through the injected `CatalogSource` on both
  backends. `/offers` still lists exactly the three paid routes
  (ACC-025 semantics preserved; new route absent from `ROUTE_CATALOG`).
- **Seed/Dynamo:** `mapping.ts` emits `prices_by_store M{store:N}`
  (PK `product_id` unchanged); `snapshot.ts` regenerated by
  `infra/scripts/generate_seed.py` from S1 sim-data literals (script
  itself unchanged); `seedBundleSha256` pin updated to the new shape
  (`64e9658b…caf27ad`); infra seed-mapping suite 19/19.
- **Acceptance binding:** ACC-029/030 HTTP legs now bound and passing
  (`features/005`, `-m "ACC-029 or ACC-030"`: 3 passed — ACC-029
  PRIMEIRA30 → 163.81 on libre 182.01; ACC-030 ELETRO10 → 163.81 and
  prod_2003hw286 null → 806.89), unblocking the S1 BLOCKED-BY-S2 legs.
  ACC-025 unit-proven (pre-existing unbound tag, non-blocking per QA);
  ACC-039/040/042 seller legs and ACC-085 seller leg pass (boundary
  mirrors: min-total 199.99/200.00, mara 149.99/150.00, unknown-store
  422). `features/009` still 8 passed (no S1 regression).
- **Gates (scoped S2 exit per §6):** seller + both mirrors 464 passed;
  lint PASS; deps PASS (4 KEPT, architect PASS, no new imports);
  duplication PASS (13 clones / 0.56%, baseline — no new clones in
  touched files); CRAP touched max 7.0 < 10; mutation: whole-suite
  mutmut runner aborts on the first S3-owned buyer failure (cannot
  collect stats until S3 lands, S1 precedent) — 8 manual mutants on
  touched lines each killed by a named passing test (store-membership
  drop, first-store price, `<`→`<=` min-total, `>=`→`>` mara threshold,
  aggregator all-stores, Dynamo float drop, source-ignore,
  free-endpoint legacy shape). Full `check.sh`: PASS lint/complexity/
  deps/duplication; FAIL test + mutation ONLY on S3-owned legs —
  buyer `test_paid_tools` ×2 + `test_buyer_hardening` dual-header ×1
  (still reading `["stores"]`, `test_paid_tools.py:65`,
  `test_buyer_hardening.py:1322`) and benchmarks evaluator ×3
  (ACC-048/050 pins) + run ×3 — 9 failed / 1957 passed / 20 skipped.
  Infra full-suite `app-stacks` web-dist asset failure is
  environmental (missing `apps/web/dist` build in the worktree, zero
  seed references), not S2-caused and not part of `check.sh`.
- **Known minors pending:** stale "product's stores" docstring phrase
  in `_aggregator_items` (`main.py:304`, cleaner-noted optional
  micro-cleanup, behavior unaffected); ACC-025 pre-existing unbound
  BDD tag (bind in a later slice); S3 consumes the free catalog read
  and re-derives `EXPECTED_COMMITS`; S4 freezes ACC-087…090.

---

### S2-route follow-up outcome (2026-12-13, slice/catalog-route)

Live defect found post-merge of PR #76: the deployed SellerLambda
returned APIGW 404 `{message: Not Found}` for
`GET /catalog/products/fone-xyz` although the FastAPI route exists —
CDK HttpApi routes are enumerated in stack code and S2 scope did not
include stack route registration. Fixed infra-only; QA-PASS
(INFRA-CAT-1…10; gauntlet specifier → coder → cleaner → architect →
hardender → qa, 0 gate-cause loops).

- **Lambda:** one `CatalogProductRoute`
  (`GET /catalog/products/{product_id}`) on SellerLambdaStack reusing
  the sole Lambda integration; no authorizer, no CORS change, no x402
  gate (Q5 free endpoint; app-level route already shipped).
- **Fargate:** no code change — the ALB listener default-forwards
  every path to the container (`fargate-api.ts:122-138`; zero
  `ListenerRule` resources repo-wide). Parity is synth-pinned instead
  (0 ListenerRule, 1 Listener default-forwarding to the sole target
  group, 0 HttpApi resources).
- **Synth delta (HEAD → after):** seller-lambda +1
  `ApiGatewayV2::Route` +1 `Lambda::Permission`, removed 0, outputs
  identical; sole modified leaf is the container-assets 64-hex tag
  (build inputs `infra/runtime/` + `apps/` byte-identical — CAT-8
  exception adjudicated by QA). Seller-api template identical modulo
  the same tag.
- **Gates:** infra lambda-stacks suite 30/30; full infra suite 56/1
  (sole failure pre-existing `app-stacks` CannotFindAsset
  `apps/web/dist`, baseline-identical); `check.sh` lint/complexity/
  deps/duplication PASS, test+mutation FAIL only on the 9 pre-existing
  S3-owned Python legs (zero Python touched). Manual TS mutants
  M1–M7 (route delete/path/method/duplicate/CORS/Fargate path-rule/
  authorizer) all killed.
- **Delivery:** commit/push/PR on `slice/catalog-route` per coordinator
  authorization; no deploy — coordinator redeploys SellerLambdaStack
  after merge and verifies `GET /catalog/products/fone-xyz` → 200
  with `prices_by_store`.

---

### S3 outcome (2026-12-14, slice/per-store-s3-buyer)

Implemented and QA-PASS (gauntlet sequence coder → cleaner → architect →
hardender → qa; loops: coder step-cap ×1 resumed, cleaner step-cap ×1
resumed, qa step-cap ×1 with verdict delivered; **mutation-cause loops
×2** — see Gates. No threshold renegotiated. Delivery (commit/push/PR
on this branch) per human authorization relayed by the coordinator;
no deploy — coordinator deploys BuyerLambda on top after merge, no
destroy.)

- **Buyer presentation (Q5/§3.2/§3.4):** `SYSTEM_PROMPT` amended —
  presentation MAY report per-store BRL prices/totals from tool
  results (paid applicable/shipping + free catalog data); ranking by
  total (store price − discount + shipping) → lowest shipping →
  highest discount; exact ties present ALL tied offers (canonical
  order only in commit selection); the blanket "do not report prices"
  is removed, scoped to the commit path. Paid `@tool` wrapper
  docstrings (PR #78 shapes/registry untouched — exactly 6 model
  tools) state the per-store semantics; paid wire unchanged.
- **Free catalog read:** internal `PaidTools.catalog_product` (not a
  model tool) reads `GET /catalog/products/{id}` over the injected
  transport — never reserve/sign/settle/spend; honest error dicts on
  non-200/timeout/missing transport, never a fabricated price.
- **Degradation honesty (§5 ACC-087…090 behavior part; features are
  S4):** prompt now requires blocked paid tools to be listed with the
  ranking marked partial (missing term named unverified, never
  partial-as-full), reusing the existing ACC-006/020/021 blocked-dict
  hooks; no new spend path.
- **Evaluator:** no prod change needed — `compute_final_price`
  both-sides recompute was already per-store via the S1 oracle;
  `EXPECTED_COMMITS` recomputed for all 7 cases (china std 180.29,
  china pickup 175.14, libre+PRIMEIRA30 172.06, mara 216.53) — **no
  flips**, `cases.py` untouched. Agent-reported prices remain ignored
  (ACC-048/050 legs re-pinned to 180.29/190.26); run aggregates
  re-pinned (198.41 / 176.175 / 180.29).
- **Previously-red legs now green:** `test_paid_tools` aggregator
  (prices_by_store-keys derivation) + applicable (mara DESCONTO20 15%
  on 216.53 → 184.05), `test_buyer_hardening` dual-header derivation,
  evaluator ×3, run ×3 — baseline 9 failed → 0.
- **Gates (`./scripts/gates/check.sh` exit 0, principal run):** PASS
  test (2110 passed / 20 skipped), lint, complexity (364 functions,
  0 at/over CRAP 10), deps (4 KEPT), duplication (19 clones / 0.78%,
  baseline 18 / 0.75% — +1 transport-fake snippet clone in buyer
  tests, gate PASS), mutation (**survived=0**, unchecked=0; 1
  pre-existing `traces` timeout mutant uncounted by the gate).
  Mutation loops: first collectable mutmut run since S1/S2 reported
  survived=41 — 38 pre-existing on main in S1/S2/PR#78/PR#79 lines
  untouched by S3 (oracle ×8, derivation ×4, seller ×1, agent ×13,
  tools ×5, paid ×4, turn_runner ×2), 3 in S3's `catalog_product`.
  Loop-1 (hardender, tests-only): 40 killed by new root-mirror pins,
  1 proven equivalent — `derive_price_brl` mut6 omits explicit
  `"big"` (`int.from_bytes` default is already big-endian).
  Loop-2 (hardender, tests-only): killed via an AST pin asserting the
  explicit `"big"` byteorder per §2.3's formula (targeted mutmut run
  🎉); disclosed here and in the PR — a sim-data prod cleanup
  (drop the redundant arg) remains available to a future slice if
  preferred at PR review.
- **Acceptance:** QA PASS on fresh runs — features/009 8 passed;
  ACC-006/020/021 3 passed; ACC-001…066 unit-bound legs incl.
  ACC-048/049/050/051 pass (BDD legs for 046/048–052 remain
  pre-existing SKIP-unbound); ACC-079..086 regression-free;
  ACC-087..090 unwritten (S4 freeze), `features/**` untouched.

---

### S4 outcome (2026-12-14, slice/per-store-s4-benchmarks)

Implemented and QA-PASS (gauntlet sequence coder → cleaner →
architect-light → hardender → qa; loops: coder step-cap ×1 resumed,
cleaner step-cap with report delivered (no-op PASS), hardender
stale-coverage complexity ×1 + ruff ×1 resolved in-scope — **0
gate-cause loop-backs to the coder**, no threshold renegotiated.
Human freeze relayed 2026-12-14: ACC-087..090 APPROVED as proposed
in §5 (as amended) and Plan 62 config ACCs renumbered 087→097
(§5 collision note below). Delivery (commit/push/PR on this branch)
per coordinator authorization; **no merge from this session** —
the main coordinator session is the sole merging authority
(2026-12-14 rule); no deploy, no live benchmark runs.

- **Frozen acceptance:** `features/010-budget-degradation.feature`
  written once from §5 items 9–12 and frozen (never edited after);
  ACC-087..090 all **bound + passing** (4 passed, 0 skipped).
  Bindings (hardender scope: `features/steps/buyer_steps.py` budget
  section + additive `features/conftest.py` registration — file +
  4 tags, justification: the conftest binds per-scenario only via
  those two sets) run the real `PaidTools` flow over guard/ledger/
  seller transport with fake KMS: ACC-087 funding order 0.01+0.03,
  shipping blocked dict (required 0.02 > remaining 0.01), spend
  0.04 ≤ cap, exactly 2 signatures; ACC-088 blocked listing by
  name/route (production request builders) + cost alongside
  `rank_offers` offers; ACC-089 three real flows (caps
  0.06/0.05/0.00) through `outcome_class`/`aggregate`
  (`outcome_counts {full:1, partial:1, blocked:1}`,
  `total_spend_usdc` == ledger-spend sum); ACC-090 cap 0 — all
  paid blocked, KMS/settle calls 0, transport only the free
  `GET /catalog/products/fone-xyz` read, price-alone ranking,
  spend exactly 0.00. Presentation wordings ("marked partial")
  bind to the deterministic `outcome_class`/blocked-listing
  artifacts over the real flow — disclosed in-code, judged honest
  by QA under the ACC-001..007 dictated-driver precedent; no
  live-model wording is claimed (no live calls in gates).
- **Benchmarks KPI (`benchmarks/run.py`):** `outcome_class(result,
  needed_paid_tools)` — blocked-needed ∩ funded (spend > 0 or a
  non-cancelled needed trajectory entry) → `partial`;
  blocked-needed unfunded → `blocked`; else `full` (docstring
  records the unattempted-tool observability limit of the frozen
  `RunResult`). `_needed_paid_tools` derives from `PROFILES[profile]`
  minus `shipping_quotes` under pickup; caps never change
  needed-ness. `aggregate()` gains additive fields only —
  `"outcome_counts": {"full","partial","blocked"}` per profile and
  per-case `"outcome"` in `case_results`; `_print_summary`,
  `_collect_rows` (shared CASES × PROFILES, 35-run smoke) and
  `total_spend_usdc` unchanged. Exact-dict pins updated with S4
  justification comments. `evaluate_result` now fails an absent
  expected commit explicitly by name (fallback-dict behavior
  preserved) so benchmarks-local cases can aggregate.
- **Budget cases:** `benchmarks/budget_cases.py` (new, import-free
  data) — `budget-cap-0-05-partial-ranking` (0.05),
  `budget-cap-0-03-constrained` (0.03),
  `budget-zero-cap-price-only` (0.0), same dict/CaseMetadata shape.
  Disjoint from the shared 7-case grid (ACC-051 intact; packages
  untouched) and never collected by `_collect_rows`; exercised
  unit-level only under the fake executor.
- **Plan 62 renumber (collision resolved):** all six proposed
  config-load `ACC-087…` references → `ACC-097…` (§6 intro, §6.6,
  §6.7 handoff, §7 outcome) + one dated collision note:
  ACC-087..090 frozen here (`features/010`), ACC-091..096 reserved
  by Plan 63 proposals, config-load = ACC-097… still proposed
  pending its own freeze (no feature file written for it). Stale
  `ACC-087+` comments in `apps/**` tests are outside this slice's
  guard and remain flagged for their owner.
- **Gates (principal run, `./scripts/gates/check.sh` exit 0):**
  PASS test (2333 passed / 20 skipped — 20 pre-existing unbound;
  benchmarks/tests 75 passed, features combined 155/20), lint,
  complexity (399 functions, 0 at/over CRAP 10; touched max 9.0),
  deps (4 KEPT), duplication (20 clones / 0.74%, baseline — 0
  clones in touched benchmark files), mutation (survived=0,
  unchecked=0; 3944 mutants, 2 pre-existing timeouts — pinned
  mutmut scope is foundation packages only, so `benchmarks/`
  generates no mutants; hardender added truth-table pins in
  `benchmarks/tests/test_run.py` killing the classic
  `outcome_class` mutants semantically, disclosed rather than
  misread as gate coverage). QA verdict: **PASS** on fresh runs
  (features/010 4 passed; clause-by-clause §5 check; binding
  honesty audit; scope audit — only benchmarks/**, features/010,
  steps/conftest bindings, plans 60/62 touched).

---

**Handoff (specifier → human gate):** goal: per-store pricing spec;
acceptance: none changed in this doc slice (ACC-001…078 untouched;
re-freeze + ACC-079…086 approved Q4, literals frozen at S1-output
gate; ACC-087…090 freeze at S4 gate); diff: this file only;
gates: n/a (doc-only slice, no behavior change); loops: 0;
pending: S1 derivation + S1-output freeze, then S2–S4; risks: §9.
