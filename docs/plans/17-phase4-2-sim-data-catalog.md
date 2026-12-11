# 17 — Phase 4.2 sim-data catalog expansion (working spec)

> **Status: APPROVED at human gate 2026-12-11 — all D1–D9 as recommended.**
> The §7 Gherkin rewrites are human-frozen; their application to
> `features/*.feature` and the BDD bindings land with the 4.2b oracle-sync
> slice (they presuppose it, §7), keeping the running suite green meanwhile.
> No code, test, or `.feature` file is changed by this document itself.
> Authority: ADR 0005, Plan 12 Phase 4.2, Plan 14 (F3/F4), Plan 16
> §2/§3.4, Plan 09 §3.2. Provenance: `gauntlet_specifier`, 2026-12-11;
> loop count 0; approved by the human 2026-12-11 (persisted by
> `gauntlet_main`).
>
> **Human goal (2026-12-11, paraphrase of intent):** keep the 3 stores
> (`china_store` / ChinaStore, `libre_store` / TiendaLibre, `mara_stores` /
> LojasMara); the 2-product catalog is too small for a believable demo.
> Expand with real, hot, Black-Friday-type products (electronics à la
> Kabum!, hardware, gamer/office furniture, software mostly games), real
> names/brands, invented model-friendly ids, and a per-product array of
> store ids that sell it. Keep sim-data as text/code literals (the JSON
> single-source folder stays a recorded future direction, Plan 16 §2).
> Values must be DynamoDB-item-ready because slice 4.6 will seed them and
> users will browse/interact with them through the agent.

## 1. Product schema decision

One `CATALOG` dict in `packages/sim-data/src/sim_data/catalog.py`, keyed by
product id. Each value carries **exactly** these fields (no more, no fewer):

| Field | Type | Rule |
|---|---|---|
| `name` | `str` | Short real display name incl. brand/model (verbatim display-name exception). No marketing tail, no prices. |
| `brand` | `str` | Real brand for new products (`Sony`, `Kingston`, …); legacy fixtures keep `XYZ` / `ABC`. |
| `price_brl` | `float` | Simulated plausible BRL, 2 decimals, round numbers (multiples of 10.00 except frozen legacy). One price per product — there is **no per-store price**; the per-store fork is availability + shipping + coupon. |
| `weight_kg` | `float` | Simulated plausible kg, > 0. Descriptive only: frozen shipping (F2) is weight-independent. |
| `category` | `str` | Closed set of 4: `electronics`, `hardware`, `furniture`, `software`. |
| `stores` | `list[str]` | Non-empty subset of `{china_store, libre_store, mara_stores}`; no duplicates; canonical order `china_store, libre_store, mara_stores` filtered to the subset. |

Category boundary rules (pinned by the §3 list, not by intuition at coding
time):

- `electronics` — consoles, phones/tablets, TV/audio, smart-home speakers,
  wearables (legacy `fone-*` fixtures live here, as frozen).
- `hardware` — PC components (GPU/CPU/SSD/RAM) and peripherals
  (mouse, monitor, headset).
- `furniture` — gamer/office chairs, desks, monitor arms.
- `software` — game titles/editions, subscriptions, productivity suites.

**Id pattern (new products).** `prod_` + 9 chars:
`^prod_(1|2|3|4)[0-9]{3}(el|hw|fu|so)[0-9a-z]{3}$` — category series digit
(`1` electronics, `2` hardware, `3` furniture, `4` software) + zero-padded
sequence within category + category code + fixed 3-char disambiguator.
Examples: `prod_1001el482`, `prod_2005hw904`, `prod_4001so745`. Length 14,
no UUIDs, no runtime generation (no `random`/`uuid`/time): the coder
transcribes §3 literals verbatim. The digit/code redundantly encode the
category at creation; the `category` field is authoritative and tests pin
that they agree. Ids are immutable once seeded (slice 4.6) and never reused;
a recategorized product keeps its id. The two legacy keys `fone-xyz` /
`fone-abc` are a frozen exemption, listed explicitly in tests (§6).

**DynamoDB readiness (seeding itself is slice 4.6, out of scope).** Every
field is a plain `str`, `float`, or `list[str]` — DynamoDB `S`/`N`/`L`
items with no nested maps, sets, or Python-only types. One item per product:
partition key `product_id` = the CATALOG dict key (the seeding code derives
it from the key; the literal does not duplicate it inside the value, so the
two cannot drift). A demo-facing item therefore reads e.g.
`product_id=prod_2005hw904, brand=Logitech, category=hardware,
price_brl=50.00, stores=[china_store, libre_store, mara_stores],
weight_kg=0.09` — browsable as-is.

## 2. Catalog size, mix, and store-overlap design

**32 products total**: 30 new real products + 2 retained legacy fixtures.
The legacy pair is **not** counted as hot-catalog content; it exists only
because frozen ACC-035…042/044/045/047 pin `fone-xyz`=200.00 /
`fone-abc`=150.00 in both the sim-data catalog and the oracle's literal
copy (§5, decision D1).

| Category | New | Legacy | Total |
|---|---:|---:|---:|
| electronics | 7 | 2 | 9 |
| hardware | 8 | 0 | 8 |
| furniture | 6 | 0 | 6 |
| software | 9 | 0 | 9 |
| **Total** | **30** | **2** | **32** |

Store-overlap classes (of the 32): **all 3 stores ×12, exactly 2 stores
×12, single store ×8** (china-only 2, libre-only 3, mara-only 3). Per-store
shelf sizes: `china_store` 20, `libre_store` 24, `mara_stores` 24 items.
Consequences the demo/agent can exercise: the same product forked across
stores with different shipping/coupons; products forcibly exclusive to one
store (no fork possible); every store missing something the others have.

Price spread: 50.00 … 6000.00 BRL. Six new products below 150.00 (incl.
the ACC-062 fixture) so the LojasMara paid-below-threshold leg and cheap
demo purchases are exercisable; exact-threshold pins already exist via
`fone-abc` (150.00) and `prod_3006fu257` (150.00); coupon minimums stay
reachable across the range (§4).

## 3. Concrete product list (coder transcription source)

Simulated prices are round BRL numbers near the observed live ranges in
Appendix A — never copied live prices (fictitious-data rule). Weights are
simulated plausible values. `stores` uses the short forms C/L/M =
`china_store` / `libre_store` / `mara_stores` in canonical order.

### 3.1 Electronics (new)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_1001el482` | Sony PlayStation 5 Slim Digital 825GB | Sony | 4500.00 | 3.9 | C, L, M |
| `prod_1002el917` | Nintendo Switch 2 256GB | Nintendo | 4000.00 | 0.6 | L, M |
| `prod_1003el263` | Samsung Galaxy A17 128GB | Samsung | 950.00 | 0.2 | C, L, M |
| `prod_1004el730` | Apple iPhone 16e 128GB | Apple | 3300.00 | 0.2 | L |
| `prod_1005el158` | JBL Tune 530BT Wireless Headphones | JBL | 190.00 | 0.2 | C, L, M |
| `prod_1006el624` | Amazon Echo Dot (5th Generation) | Amazon | 390.00 | 0.3 | C, L |
| `prod_1007el395` | Samsung 32-inch LED Smart TV | Samsung | 1000.00 | 3.8 | M |

### 3.2 Hardware (new)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_2001hw847` | NVIDIA GeForce RTX 5060 Ti 16GB Graphics Card | NVIDIA | 6000.00 | 1.2 | L, M |
| `prod_2002hw519` | AMD Ryzen 5 5500 Processor | AMD | 650.00 | 0.3 | C |
| `prod_2003hw286` | Kingston NV3 1TB SSD | Kingston | 1000.00 | 0.05 | C, L, M |
| `prod_2004hw661` | Kingston FURY Beast 16GB DDR5 Memory | Kingston | 450.00 | 0.05 | C |
| `prod_2005hw904` | Logitech M170 Wireless Mouse | Logitech | 50.00 | 0.09 | C, L, M |
| `prod_2006hw377` | Redragon Cobra Chroma RGB Gaming Mouse | Redragon | 90.00 | 0.12 | C, M |
| `prod_2007hw728` | AOC AGON G50 24-inch Gaming Monitor | AOC | 650.00 | 3.5 | M |
| `prod_2008hw143` | Havit Fuxi H3 Wireless Gaming Headset | Havit | 170.00 | 0.3 | C, L, M |

**`prod_2005hw904` is the ACC-062 fixture product** (price 50.00 < 150.00,
sold by `mara_stores`): frozen below-threshold shipping 20.00 (Plan 16
§3.4) ⇒ final price 70.00 under standard shipping. It is the *designated*
fixture; other sub-150 mara-sold products are incidental and must not be
used by the ACC-062 binding.

### 3.3 Furniture (new)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_3001fu562` | Secretlab TITAN Evo Gaming Chair | Secretlab | 3500.00 | 28.0 | L |
| `prod_3002fu918` | ThunderX3 TC5 Gaming Chair | ThunderX3 | 1200.00 | 17.0 | C, L, M |
| `prod_3003fu274` | DT3 Diana Gaming Chair | DT3 | 900.00 | 15.0 | L, M |
| `prod_3004fu689` | Herman Miller Aeron Office Chair | Herman Miller | 6000.00 | 18.0 | L |
| `prod_3005fu831` | Secretlab MAGNUS Pro Desk | Secretlab | 4000.00 | 35.0 | M |
| `prod_3006fu257` | ELG F80N Monitor Arm | ELG | 150.00 | 1.8 | C, L, M |

### 3.4 Software (new; mostly games)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_4001so745` | Grand Theft Auto VI - PlayStation 5 | Rockstar Games | 450.00 | 0.1 | C, L, M |
| `prod_4002so386` | EA Sports FC 27 - PlayStation 5 | Electronic Arts | 320.00 | 0.1 | L, M |
| `prod_4003so651` | Mario Kart World - Nintendo Switch 2 | Nintendo | 440.00 | 0.1 | L, M |
| `prod_4004so924` | The Legend of Zelda: Ocarina of Time - Nintendo Switch 2 | Nintendo | 440.00 | 0.1 | C, L |
| `prod_4005so418` | Marvel's Spider-Man 2 - PlayStation 5 | PlayStation | 140.00 | 0.1 | C, M |
| `prod_4006so772` | God of War Hits - PlayStation 4 | PlayStation | 60.00 | 0.1 | C, L, M |
| `prod_4007so239` | Ghost of Tsushima - PlayStation 4 | PlayStation | 70.00 | 0.1 | C, M |
| `prod_4008so586` | Microsoft 365 Family (1 Year) | Microsoft | 300.00 | 0.01 | L, M |
| `prod_4009so913` | Xbox Game Pass Ultimate (1 Month) | Xbox | 60.00 | 0.01 | C, L |

### 3.5 Legacy fixtures (retained verbatim; only `brand` + `stores` are new)

| key | name | brand (new) | price_brl | weight_kg | category | stores (new) |
|---|---|---|---:|---:|---|---|
| `fone-xyz` | Fone XYZ | XYZ | 200.00 | 0.3 | electronics | C, L, M |
| `fone-abc` | Fone ABC | ABC | 150.00 | 0.25 | electronics | C, L, M |

**Keep/rename recommendation (decision D1):** keep both legacy keys, names,
prices, and weights byte-identical in sim-data; frozen scenarios and the
oracle copy are untouched. Renaming to `prod_*` ids or real products would
force a frozen amendment across ACC-035…042 (and any case fixtures citing
them) for zero behavioral gain; the cost is 2 fictitious rows among 32 in
the demo shelf, explicitly the price of not breaking frozen acceptance.
If the human prefers a clean shelf, that is a deliberate frozen-amendment
decision (§9 D1), not a 4.2 coder choice.

## 4. Coupons

Existing coupons stay semantically unchanged (frozen):
`PRIMEIRA30` (libre_store, 10%, first-purchase-only, min 100.00) and
`DESCONTO20` (mara_stores, 15%, min 200.00). Two minimal additions, each
justified by a named gap — no others:

| code | store | discount_pct | first_purchase_only | min_total_brl | category (new field) | Justification |
|---|---|---:|---|---:|---|---|
| `PRIMEIRA30` | libre_store | 10.0 | true | 100.0 | `null` | frozen, unchanged |
| `DESCONTO20` | mara_stores | 15.0 | false | 200.0 | `null` | frozen, unchanged |
| `BLACK20` | china_store | 20.0 | false | 300.0 | `null` | china_store coverage (every store gets ≥1 unrestricted coupon); Black-Friday demo code; 20% matches ChinaStore's "larger coupons" profile |
| `ELETRO10` | libre_store | 10.0 | false | 100.0 | `electronics` | ACC-043 category fixture (F4): discount **only** on `category == electronics` |

Schema change: every coupon gains a `category` key — `null` means
unrestricted (all pre-existing coupons), a category string restricts.
Field set per coupon is exactly `{store, discount_pct,
first_purchase_only, min_total_brl, category}` in sim-data (the oracle copy
uses its existing `min_total` key name; that naming divergence predates
this slice and is a sync-slice concern, §5). Note `ELETRO10` on `fone-xyz`
yields the same 180.00 pickup arithmetic as ACC-036 by coincidence (both
10% over the same base); the mechanisms differ (category vs
first-purchase), and the ACC-043 negative leg is what kills a
category-ignoring mutant — the positive leg alone would not.

Worked demo arithmetic (pickup, pre-oracle-sync expectations):
`BLACK20` on `prod_2003hw286` (1000.00, china_store) → 800.00;
`ELETRO10` on `fone-xyz` (200.00, libre_store) → 180.00;
`ELETRO10` on `prod_2003hw286` (hardware, libre_store) → 1000.00 undiscounted.

## 5. Oracle copy-sync obligation

**4.2 changes nothing in `packages/shared-python`.** The oracle keeps its
literal copies by value (ADR 0004 import-linter: `shared_python` must not
import `sim_data`): `CATALOG` with the 2 legacy products under key `price`,
`COUPON_DB` with the 2 legacy coupons, shipping literals, and
`coupon_applies` with no category concept. Until a follow-up sync lands,
every new `prod_*` id is browsable demo data but **not committable**
(`compute_final_price` raises `ValueError: Unknown product_id`), and
`ELETRO10`/`BLACK20` are inert data. That is the honest 4.2 exit state;
"user buys a real product through the agent" additionally needs the sync
slice below **and** DynamoDB seeding (4.6).

**Follow-up slice (recommend 4.2b, its own gauntlet slice before any
demo claim).** It must, by value-copy (never by import):

1. Add all 30 new products to oracle `CATALOG` (`price` key; `brand` and
   `stores` copied too so the copy stays faithful, even though pricing
   does not read them yet).
2. Add `BLACK20` and `ELETRO10` to oracle `COUPON_DB`, and a `category`
   key to every coupon (`null` for the unrestricted three).
3. Extend `coupon_applies`: a coupon applies only if store matches,
   first-purchase rule holds, pre-discount subtotal ≥ minimum, **and**
   (`category is null` or product category equals it). Frozen
   ACC-035…042 amounts must be unchanged (legacy coupons are `null`).
4. Change no shipping values and no signatures.
5. Land the ACC-043/ACC-062 BDD bindings (hardender, after the §7 freeze).

Availability enforcement (rejecting a commit whose `stores` excludes the
commit store) is **not** part of that sync by default: no frozen scenario
demands it, and adding a new `ValueError` to the price oracle needs its
own frozen scenario. Whether the oracle or a later buyer layer (4.4/4.6)
enforces `stores` is decision D6.

**Bundling question (decision D6):** folding the sync into 4.2 was
considered and is **not recommended**: category-aware `coupon_applies` is
price-truth behavior in the package frozen in 4.1 with its own mutation
obligations; ADR 0005 slice discipline keeps data literals (4.2) apart
from oracle logic (4.2b). The cost is one extra loop through the gauntlet;
the benefit is a clean author/reviewer split and zero risk to the frozen
oracle pins.

## 6. Test plan (Plan 09 §3.2, Plan 14 homes)

All tests live in `packages/sim-data/tests/` and import only `sim_data`
literals — no cross-package import of `shared_python` (import-linter), no
randomness, time, or network. Cross-copy consistency is pinned by *values*
on each side (Plan 16 §2 drift guard), never by importing the other copy.

### `test_catalog.py`

- Loads; exactly 32 entries; the 30 new ids exactly match §3 (full id set
  pinned — catches accidental deletion/renaming).
- Legacy exemption exact: `fone-xyz`/`fone-abc` present with unchanged
  name/price/weight/category; every *new* id matches the §1 regex and the
  category series/code agrees with its `category` field.
- Every product: exact field set `{name, brand, price_brl, weight_kg,
  category, stores}`; types `str, str, float, float, str, list[str]`;
  name/brand non-empty; price > 0 and rounded to 2dp; weight > 0;
  category in the closed set of 4; per-category counts
  `{electronics: 9, hardware: 8, furniture: 6, software: 9}`.
- `stores`: non-empty, duplicate-free, subset of the 3 store ids, in
  canonical order; per-store counts `{china_store: 20, libre_store: 24,
  mara_stores: 24}`; overlap classes `{all-3: 12, two: 12, one: 8}`.
- ACC-062 data leg: `prod_2005hw904` exists with name
  `Logitech M170 Wireless Mouse`, brand `Logitech`, price 50.00,
  `mara_stores ∈ stores` (uniqueness of the *designation* is pinned by
  this exact-id assertion, not by counting sub-150 products).
- Spot pins (one per category, exact full dict) so a value mutation in any
  category fails loudly without duplicating the whole table in the test.

### `test_coupons.py`

- Exact code set `{PRIMEIRA30, DESCONTO20, BLACK20, ELETRO10}`.
- Legacy entries exact (all §4 fields, `category is None`).
- Every coupon: exact field set incl. `category`; store ∈ 3 stores;
  0 < discount_pct < 100; min_total_brl ≥ 0; category is `None` or in the
  closed set; each store has ≥ 1 unrestricted (`category is None`) coupon.
- Fixture pins: `ELETRO10` == (libre_store, 10.0, False, 100.0,
  `electronics`); `BLACK20` == (china_store, 20.0, False, 300.0, `None`).
  *(ACC-043 data leg.)*

### `test_shipping.py`

- Drift-guard exact pins from `postal_code_distance.py` (Plan 16 §2):
  `SHIPPING_BASE` {china 5.00, libre 8.00, mara 0.00},
  `SHIPPING_COST_PER_KM` {china 0.03, libre 0.05, mara 0.00},
  distances {01310-000: 5.0, 01001-000: 1.0, 20000-000: 430.0},
  `MARA_STORES_FREE_SHIPPING_THRESHOLD` == 150.00. The 20.00
  below-threshold amount is **not** re-pinned here: it is an oracle-side
  frozen literal (Plan 16 §3.4); sim-data owns the threshold, the oracle
  owns the amount (decision D8).
- `STORE_PROFILES` / `SHIPPING_TABLE` load with exactly the 3 store keys
  (legacy flat table pinned as-is; its divergence from the distance
  formula is pre-existing and out of scope, §8).
- ACC-042 data leg: `fone-abc` price == threshold (150.00) and sold by
  `mara_stores`. ACC-062 data leg: fixture price < threshold and sold by
  `mara_stores`, so the binding's `price + 20.00` reading is determinate.

**Legs closed by 4.2:** ACC-043 data leg (coupon + category field + both
products exist with the §7 relationship); ACC-062 binding *unblocked*
(fixture designated; oracle amount leg already closed in 4.1). Neither
scenario's BDD binding closes in 4.2 — both need the §5 sync first.

## 7. Proposed Gherkin deltas — DRAFT ONLY, requires human freeze

The following replaces the `@pending-fixture` bodies of ACC-043/ACC-062 in
`features/006-oracle_commit_and_evaluation.feature`. Nothing here is applied
until the human freezes it; the feature-file header comment ("Catalog
fixtures: fone-xyz 200.00 …") would also gain the two fixture lines at
freeze time. Both deltas presuppose the §5 oracle sync (they must not be
bound before it).

```gherkin
  @ACC-062
  Scenario: LojasMara standard shipping is paid below the 150 BRL threshold
    Given the fixture product prod_2005hw904 (Logitech M170 Wireless Mouse) priced 50.00 BRL and available at mara_stores
    And a commit of prod_2005hw904 from mara_stores with no coupon
    And shipping method standard and postal code 01310-000 in the invocation state
    When the oracle computes the final price
    Then the final price is 70.00 BRL

  @ACC-043
  Scenario: A category-restricted coupon applies only to its category
    Given the coupon ELETRO10 for libre_store restricted to the electronics category at 10 percent with a 100.00 BRL minimum
    And a commit of fone-xyz from libre_store carrying ELETRO10
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 180.00 BRL
    And a commit of prod_2003hw286 (Kingston NV3 1TB SSD, hardware category, 1000.00 BRL, available at libre_store) from libre_store carrying ELETRO10 with pickup receives no discount and its final price is 1000.00 BRL
```

Rationale for the minimal ACC-043 rewrite: the positive leg keeps the
frozen `fone-xyz`/180.00 arithmetic (only the coupon is named), and the
negative leg isolates *category* as the sole differing condition (same
store, same coupon, both prices ≥ the 100.00 minimum) — a store/minimum
failure cannot masquerade as a pass.

## 8. Out of scope and risks

**Out of scope for 4.2:** any `shared_python` change (§5); DynamoDB schema
and seeding (4.6); seller/buyer/agent availability enforcement and browsing
UX (4.3/4.4); per-store pricing (single `price_brl` by design);
reconciling or deleting the legacy flat `SHIPPING_TABLE`; the JSON
single-source migration (recorded future direction — explicitly not
designed here); renaming/retiring legacy fixtures; adding stores beyond
the kept 3; stock levels, images, URLs, descriptions, or barcode fields
(the `prod_*` id is the barcode surrogate); live-price refresh cadence.

**Risks:**

1. **Sim-data ⇄ oracle drift** until 4.2b: two literal copies can diverge
   silently; mitigated by exact value pins on both sides (§6), never
   eliminated while copies exist. Any §3 edit after 4.2b must land on both
   sides in the same change set.
2. **Trademark / display names.** Real brands and product names are used
   per the human goal (and fall under the repo's verbatim display-name
   exception), with **simulated** prices — the demo must not imply
   affiliation with Sony, Nintendo, etc., and live prices will drift from
   the round simulated ones. The human accepts this demo-tradeoff at the
   gate (D2).
3. **Fixture collision:** several non-designated products also satisfy
   "sub-150 at mara_stores"; only `prod_2005hw904` is pinned by ACC-062.
   Bindings or tests that search by predicate instead of id would be
   wrong — §6 pins by id.
4. **Weight realism:** furniture weighs 15–35 kg yet shipping is
   weight-independent (frozen F2), so a 35 kg desk ships for the same
   formula price as a mouse at the same store/postal code. Observable in
   the demo; changing it would reopen F2 — recorded, not acted on.
5. **Dead until synced/seeded:** between 4.2 and 4.2b+4.6 the expanded
   shelf cannot be purchased end-to-end; demo narration must not claim
   otherwise (§5).
6. **Id immutability:** once 4.6 seeds DynamoDB, renaming an id orphans
   demo data and any agent-locked references; §3 ids are therefore frozen
   at approval, typos included.

## 9. Open decisions for the human approval gate

Each item: recommendation first.

- **D1 — Legacy fixtures.** *Recommend: keep `fone-xyz`/`fone-abc`
  verbatim (add only `brand` + `stores`), exempt from the `prod_*`
  pattern.* Alternative: freeze-amend ACC-035…042 to real products/ids —
  larger frozen change, oracle + case-fixture churn, no behavioral gain.
- **D2 — Catalog content.** *Recommend: approve the 32-product list in §3
  (30 new real names/brands, simulated round prices, category mix
  9/8/6/9, overlap 12/12/8) as the transcription source, ids immutable.*
  Any swap at the gate should name the replacement row explicitly.
- **D3 — ACC-062 fixture.** *Recommend: `prod_2005hw904` Logitech M170 at
  50.00 ⇒ frozen final 70.00 (50.00 + 20.00).* Alternative sub-150
  mara products exist (§3) but none is as cleanly countable.
- **D4 — ACC-043 fixture + frozen amendment.** *Recommend: approve the
  §7 draft (`ELETRO10` on `fone-xyz` → 180.00; same coupon on
  `prod_2003hw286` → 1000.00 undiscounted) and remove `@pending-fixture`
  from both scenarios at freeze.* The amendment itself is the freeze act.
- **D5 — New coupons.** *Recommend: exactly the two additions in §4
  (`BLACK20` china coverage, `ELETRO10` category fixture); no further
  Black-Friday codes in 4.2.* More codes can be added later as pure data.
- **D6 — Oracle sync timing + availability enforcement.** *Recommend:
  separate follow-up slice 4.2b (§5) — products, coupons, category check,
  no shipping/signature changes; `stores` copied but not enforced by the
  oracle until a frozen scenario demands rejection.* Alternative: bundle
  sync into 4.2 (faster demo, muddier gates) or enforce availability in
  the oracle now (new `ValueError` behavior, needs its own ACC).
- **D7 — Schema shape.** *Recommend: fields and closed category set of §1
  (`stores` as canonical-ordered `list[str]`, `brand` included,
  `category: null` on unrestricted coupons).* 
- **D8 — Below-threshold amount home.** *Recommend: keep 20.00 oracle-side
  only; sim-data pins threshold + fixture (§6).* Alternative: mirror the
  constant into sim-data as a pin-only copy (extra drift surface).
- **D9 — Legacy `SHIPPING_TABLE`.** *Recommend: leave untouched in 4.2 and
  pin its current shape; schedule reconciliation separately.* It diverges
  from the frozen distance formula but no frozen scenario pins it.

## Appendix A — Web research (accessed 2026-12-11)

Method: live retailer bestseller/promotion pages were read to select hot
product *names*; observed live prices were used only to sanity-check the
simulated round prices in §3 (ranges below), never copied. Debt note:
Pichau (`pichau.com.br`) returned HTTP 403 on access; no Pichau data is used.

| Source | What was consulted | Observed range informing §3 |
|---|---|---|
| KaBuM! home + "Mais Vendidos" (`kabum.com.br`, `/promocao/maisvendidos`) | PS5 Slim Digital 825GB and disc editions headlining bestsellers; Switch OLED/2 bundles; Zelda: Ocarina of Time (Switch 2) 439.00; Kingston NV3 500GB/1TB 799.99/1,149.99; SAROS PS5 315.90; many live coupon codes on products (e.g. `ESQUENTA`) | PS5 ≈ 4,400–4,900 ⇒ sim 4500; NV3 1TB ≈ 950–1,150 ⇒ sim 1000; Switch 2 game ≈ 440 ⇒ sim 440 |
| KaBuM! Hardware promo (`/promocao/HARDWAREKABUM`) | RTX 5060 Ti 16GB listings; Ryzen 5/7/9 lines; Kingston NV3/A400; ASUS TUF B550M boards; Corsair CX650 PSU 359.99; Windows 11 Pro ESD 1,699.99 | RTX 5060 Ti 16GB ≈ 6,400 headline ⇒ sim 6000; PSU-class hardware ≈ 350–400 (not selected) |
| KaBuM! Mundo Gamer (`/mundos/gamer`) | Category structure: consoles, PCs, simulators, chairs/desks ("Horas de Gameplay"), DualSense editions, gift cards (PlayStation Store, Nintendo eShop, Xbox) | furniture + gift-card/subscription rows are first-class demo categories |
| KaBuM! Cupons (`/hotsite/cupons/`) | One coupon per purchase; coupons are frequently category/product-restricted and expire | supports §4: exactly one category-restricted fixture coupon, codes invented (no live code copied) |
| Amazon.com.br bestsellers — Eletrônicos (`/gp/bestsellers/electronics`) | Echo Dot 5th gen 389.00; Galaxy A17 128GB 956.84; Galaxy Fit3 207.00; JBL Tune 530BT 195.00; iPhone 16e 3,299.00; iPhone 15/16/17 3,799–6,221; Samsung 32" Smart TV 969.00; Kingston NV3 1TB 959.00 | phones 950–3,300 ⇒ sim 950/3300; Echo ≈ 390 ⇒ sim 390; 32" TV ≈ 970 ⇒ sim 1000 |
| Amazon.com.br bestsellers — Games (`/gp/bestsellers/videogames`) | PS5 Slim Digital 4,599 / disc 5,099; GTA VI (PS5) 449.90; DualSense 388.68; EA Sports FC 27 319.00; Mario Kart World 439.90; Spider-Man 2 promo 133.50; God of War Hits / Ghost of Tsushima ≈ 59 | GTA VI ≈ 450 ⇒ sim 450; FC 27 ≈ 320 ⇒ sim 320; legacy PS4 hits ≈ 60 ⇒ sim 60/70 |
| Amazon.com.br bestsellers — Computadores (`/gp/bestsellers/computers`) | Logitech M170 49.90; Ryzen 5 5500 652.88; Havit Fuxi H3 169.99; Redragon Zeus Lite 150.49; AOC AGON G50 24" 629.00; ELG F80N arm 154.63; Logitech MK250 combo 142.13 | mouse ≈ 50 ⇒ sim 50; Ryzen 5 ≈ 650 ⇒ sim 650; monitor ≈ 630 ⇒ sim 650; ELG arm ≈ 155 ⇒ sim 150 |

Uncertainty recorded: Kabum! listing pages did not expose prices for every
selected SKU on access (e.g. some chair/board listings); those simulated
prices (chairs, desk, RAM) are plausible BRL round numbers set by the
specifier without a captured live anchor. Weights throughout §3 are
simulated plausible values, not sourced specifications.

## 10. Slice exit record (2026-12-11, Plan 12 Phase 4.2)

Gauntlet sequence completed scoped-green, loop counts in parentheses:

- **coder** — §3/§4 transcribed + §6 tests; scoped pytest 30 passed, ruff clean (0).
- **cleaner** — 0 clones on `packages/sim-data`; CRAP vacuous (no functions in
  literals); fixed 2 pre-existing `sim_data/__init__.py` lint findings,
  behavior-preserving; catalog/coupon values unchanged (0).
- **architect** — PASS; deps 2 contracts KEPT; no `sim_data -> shared_python`
  import incl. new tests (grep evidence); no `shared_python` change (0).
- **hardender** — touched scope: 0 mutants generated, 0 survivors, 0 unchecked.
  Closed loop 1 `mutants-artifact-pollution`: `scripts/gates/test.sh` now runs
  pytest with `--ignore=mutants` (mutmut tree preserved); proved by
  mutation -> test -> test back-to-back PASS (1, closed).
- **qa** (`/review-clean`, diff+gates+ids only) — PASS: ACC-042/043/062 data
  legs verified by execution; independent transcription check 30/30 rows vs
  §3 tables, mismatches NONE; `features` 17 passed / 55 skipped (0).

Final aggregate `/gates` (exit 1, expected-scoped): PASS test (183 passed,
55 skipped), PASS deps, PASS duplication; FAIL lint/complexity/mutation on
pre-existing untouched scope only (lint 47 findings outside sim-data;
worst CRAP `benchmarks/run.py:144` 182; mutation survived=0 unchecked=110
all `shared_python.in_memory_ledger`). No regression vs the post-4.1
baseline; lint strictly improved by 2 (sim-data `__init__`).

**Pending (next slices):** 4.2b oracle copy-sync (30 products + BLACK20/
ELETRO10 + category-aware `coupon_applies`, no shipping/signature change)
with the §7 ACC-043/ACC-062 freeze applied and bindings landed; DynamoDB
seeding remains 4.6. Until 4.2b, new `prod_*` ids are browsable data, not
committable (`Unknown product_id`).

**Human direction (2026-12-11):** sim-data greenlit as-is for now; scale to
10s of coupons and 100s of products in a later data-only slice (after 4.2b
makes the shelf committable). Layout restructure under root `src/` was
considered and explicitly left as-is; the `src/` symlinks stay.

## 11. Slice 4.2b exit record (2026-12-11, oracle copy-sync)

Gauntlet sequence completed scoped-green:

- **coder** — oracle `CATALOG` +30 products (incl. `brand`/`stores`), `COUPON_DB`
  +`BLACK20`/`ELETRO10` + `category` keys, category-aware `coupon_applies`
  (`.get` defensive semantics; legacy entries byte-identical); 8 unit tests (0).
- **cleaner** — 0 clones; `coupon_applies` CRAP 7.0 < 10 at 100% coverage;
  fixed pre-existing `test_oracle.py` I001 (0).
- **architect** — PASS; deps 2 contracts KEPT; by-value literals only, no new
  edges, shipping/signatures untouched (0).
- **hardender** — 9 survivors in the new category branch killed in root
  `tests/test_oracle_hardening.py` (+14 tests). Root cause recorded: mutmut's
  runner collects only root `tests/` — package-test/feature legs do not run
  under mutation, so oracle legs must stay mirrored there (loop 1, closed).
  Applied §7 freeze verbatim to ACC-043/ACC-062 (tags removed, header lines
  added), landed bindings (`features/steps/oracle_steps.py`,
  `features/conftest.py` `BOUND_ACC_TAGS`); features 19 passed / 53 skipped.
- **qa** (`/review-clean`) — PASS: ACC-043/ACC-062 PASSED by execution,
  ACC-035..042 non-regression, oracle↔sim-data cross-check mismatches []
  (legacy `brand`/`stores` exemption in oracle copy).

Final aggregate `/gates` (exit 1, expected-scoped): PASS test (207 passed,
53 skipped), PASS deps, PASS duplication; FAIL lint (46 findings, all
pre-existing outside touched scope)/complexity (17 pre-existing ≥ CRAP 10
outside touched scope)/mutation (survived=0, unchecked=110 all untouched
`in_memory_ledger`). Strictly better than the post-4.1 baseline on every
gate; no regression.

**Effect:** new `prod_*` ids and `BLACK20`/`ELETRO10` are now committable
end-to-end in-process (oracle-enforced). DynamoDB seeding (4.6) and
availability *enforcement* (no frozen scenario demands it, D6) remain later
slices. Human direction pending: later data slice scales coupons to 10s and
products to 100s (§10).
