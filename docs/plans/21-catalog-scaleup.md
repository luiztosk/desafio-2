# 21 — Catalog scale-up: 32 → 104 products, 4 → 10 coupons (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D6 all as recommended**
> (104/10 totals; §4 coupon percentages; split A → B; D4 binding-only
> ACC-027 update authorized, zero `.feature` text change; §3 names/brands
> approved; per-row exact mutation pins). Persisted by `gauntlet_main`.
> No code, test, or `.feature` file is changed by this document itself. Authority: ADR 0005, Plan 12 Phase 4.2/4.2b
> precedent (Plan 17 §10–§11), Plan 14 frozen suite (ACC-001…066 untouched),
> Plan 18 §2.4/§2.6 (seller applicable/aggregator). Provenance:
> `gauntlet_specifier`, branch `slice/catalog-scaleup`, base `9c0bd91`
> (= `origin/main`, principal-verified), 2026-12-11.
>
> **Goal:** scale the demo shelf **append-only** to **≥100 products** and
> **≥10 coupons**, with the existing 32 products and 4 coupons byte-identical
> (entry literals unchanged; verifiable by git diff showing additions only).
> Recommended exact totals: **104 products, 10 coupons** (§2, §4).

## 1. Schema, identifiers, verified current state

Schema, id pattern, category set, and store canonical order are inherited
unchanged from Plan 17 §1 (human-frozen 2026-12-11):

- Product fields exactly `{name, brand, price_brl, weight_kg, category,
  stores}`; `category` ∈ `{electronics, hardware, furniture, software}`.
- New ids match `^prod_(1|2|3|4)[0-9]{3}(el|hw|fu|so)[0-9a-z]{3}$` (series
  digit + sequence + category code + 3-char disambiguator, lowercase
  `[0-9a-z]`, length 14, no runtime generation).
- `stores` is a non-empty, duplicate-free subset of
  `{china_store, libre_store, mara_stores}` in that canonical order.
- Simulated `price_brl` for new rows: multiples of 10.00, 2 decimals.
  `weight_kg` > 0, plausible, descriptive only (frozen shipping is
  weight-independent).
- Coupon fields exactly `{store, discount_pct, first_purchase_only,
  min_total_brl, category}` in sim-data (`category` is `null` or a category).

Verified against `packages/sim-data/src/sim_data/catalog.py` /
`coupons.py` on this branch (principal-verified, re-checked by specifier):
32 products — electronics `prod_1001`…`1007` + legacy `fone-xyz`/`fone-abc`
(9), hardware `prod_2001`…`2008` (8), furniture `prod_3001`…`3006` (6),
software `prod_4001`…`4009` (9); 4 coupons (`PRIMEIRA30`, `DESCONTO20`,
`BLACK20`, `ELETRO10`).

**Next sequences (this spec):** electronics `1008`+, hardware `2009`+,
furniture `3007`+, software `4010`+. Nothing is renumbered, re-priced,
re-categorized, or re-stored. Frozen literals include `fone-xyz` 200.00 /
`fone-abc` 150.00, `prod_2005hw904` 50.00 at `mara_stores` (ACC-062), and
all four coupon semantics in Plan 17 §4.

## 2. Totals design and derived counts

**104 products total = 32 existing + 72 new** (+18 per category — the
smallest symmetric increment that clears 100 with margin for gate swaps):

| Category | Existing | New | Total |
|---|---:|---:|---:|
| electronics | 9 (7 + 2 legacy) | 18 (`1008`–`1025`) | **27** |
| hardware | 8 | 18 (`2009`–`2026`) | **26** |
| furniture | 6 | 18 (`3007`–`3024`) | **24** |
| software | 9 | 18 (`4010`–`4027`) | **27** |
| **Total** | **32** | **72** | **104** |

### Store-overlap pattern (applied identically to each 18-row block)

Rows within each block follow this position pattern (C = `china_store`,
L = `libre_store`, M = `mara_stores`, canonical order when expanded):

| Position | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Stores | CLM | CL | L | CLM | LM | M | CLM | CM | C | CLM | CL | L | CLM | LM | M | CLM | CM | C |

Per block: all-3 ×6 (positions 1, 4, 7, 10, 13, 16); two-store ×6
(CL ×2 = positions 2, 11; LM ×2 = 5, 14; CM ×2 = 8, 17); single ×6
(L ×2 = 3, 12; M ×2 = 6, 15; C ×2 = 9, 18). Per store per block:
6 (all-3) + 4 (two-store pairs containing it) + 2 (singles) = 12.

### Derived overlap and per-store totals (arithmetic shown)

- New overlap: all-3 = 4 blocks × 6 = **24**; two-store = 4 × 6 = **24**
  (CL 8, LM 8, CM 8); single = 4 × 6 = **24** (C-only 8, L-only 8, M-only 8).
- Existing overlap (Plan 17 §2, verified): all-3 12, two 12, single 8
  (china-only 2, libre-only 3, mara-only 3).
- **Grand overlap: all-3 = 36, two-store = 36, single = 32** (C-only 10,
  L-only 11, M-only 11). Check: 36 + 36 + 32 = 104 ✓
- New per-store shelf additions: 4 × 12 = 48 per store.
  Existing shelves: china 20, libre 24, mara 24.
- **Grand per-store shelves: china_store 68, libre_store 72, mara_stores 72.**
  Check by overlap: 36×3 + 36×2 + 32×1 = 108 + 72 + 32 = 212
  appearances; 68 + 72 + 72 = 212 ✓; products 104 ✓.

The symmetry is deliberate: any row can be audited against its block
position, and test pins (§6) are sums of the pattern above.

## 3. New product rows (coder transcription source)

`stores` uses C/L/M per §2, expanded in canonical order
(`china_store, libre_store, mara_stores` filtered). Category is the section
category for every row in it. Prices are simulated round BRL (Appendix A);
weights are simulated plausible values. Disambiguators are unique across
the whole catalog and disjoint from all existing suffixes.

### 3.1 Electronics — `prod_1008`…`prod_1025` (category `electronics`)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_1008el3x9` | Samsung Galaxy S25 256GB | Samsung | 3800.00 | 0.2 | C, L, M |
| `prod_1009el8m2` | Xiaomi Redmi Note 14 128GB | Xiaomi | 1100.00 | 0.2 | C, L |
| `prod_1010el5q7` | Samsung Galaxy Fit3 Smartwatch | Samsung | 210.00 | 0.03 | L |
| `prod_1011el9w4` | Apple iPhone 17 256GB | Apple | 6200.00 | 0.2 | C, L, M |
| `prod_1012el2n8` | Amazon Fire TV Stick HD | Amazon | 300.00 | 0.05 | L, M |
| `prod_1013el6r3` | JBL Flip 7 Portable Speaker | JBL | 650.00 | 0.7 | M |
| `prod_1014el8t5` | Samsung 50-inch Crystal UHD 4K Smart TV | Samsung | 2600.00 | 12.0 | C, L, M |
| `prod_1015el4v9` | Samsung Galaxy A57 5G 128GB | Samsung | 2200.00 | 0.2 | C, M |
| `prod_1016el1z6` | Motorola Moto G35 5G 128GB | Motorola | 900.00 | 0.2 | C |
| `prod_1017el7b2` | Apple Watch Series 11 45mm | Apple | 3200.00 | 0.05 | C, L, M |
| `prod_1018el3d8` | Xiaomi Poco X7 256GB | POCO | 1600.00 | 0.2 | C, L |
| `prod_1019el9f5` | Sony WH-1000XM6 Wireless Headphones | Sony | 2400.00 | 0.3 | L |
| `prod_1020el2h7` | LG 55-inch UHD 4K Smart TV | LG | 2800.00 | 14.0 | C, L, M |
| `prod_1021el6j4` | Anker Soundcore P20i True Wireless Earbuds | Anker | 150.00 | 0.05 | L, M |
| `prod_1022el8s1` | Philips TAT1109 True Wireless Earbuds | Philips | 100.00 | 0.05 | M |
| `prod_1023el4a9` | Amazon Echo Show 5 (3rd Generation) | Amazon | 630.00 | 0.4 | C, L, M |
| `prod_1024el5c6` | Garmin Forerunner 255 Smartwatch | Garmin | 2200.00 | 0.05 | C, M |
| `prod_1025el1e3` | Roku Streaming Stick HD 2025 | Roku | 200.00 | 0.03 | C |

### 3.2 Hardware — `prod_2009`…`prod_2026` (category `hardware`)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_2009hw6t8` | AMD Ryzen 7 5800X3D Processor | AMD | 2400.00 | 0.3 | C, L, M |
| `prod_2010hw3n5` | ASRock Radeon RX 7600 Challenger Pro 8GB Graphics Card | ASRock | 3000.00 | 0.8 | C, L |
| `prod_2011hw9q2` | NVIDIA GeForce RTX 5070 12GB Graphics Card | NVIDIA | 5200.00 | 1.1 | L |
| `prod_2012hw4r7` | Kingston KC3000 2TB SSD | Kingston | 1800.00 | 0.06 | C, L, M |
| `prod_2013hw8v3` | XPG Spectrix D35G 8GB DDR4 Memory | XPG | 250.00 | 0.05 | L, M |
| `prod_2014hw2x6` | Corsair Vengeance RGB 32GB DDR5 Memory | Corsair | 900.00 | 0.1 | M |
| `prod_2015hw7z4` | Logitech G PRO X Superlight 2 Wireless Mouse | Logitech | 900.00 | 0.06 | C, L, M |
| `prod_2016hw5b1` | Razer DeathAdder V3 Wireless Mouse | Razer | 700.00 | 0.07 | C, M |
| `prod_2017hw1d9` | Samsung Odyssey G5 27-inch Gaming Monitor | Samsung | 1800.00 | 5.5 | C |
| `prod_2018hw6f3` | LG UltraGear 27-inch QHD Gaming Monitor | LG | 2200.00 | 5.0 | C, L, M |
| `prod_2019hw3h8` | HyperX Cloud III Wireless Headset | HyperX | 800.00 | 0.35 | C, L |
| `prod_2020hw9j5` | ASUS TUF Gaming B650M-Plus Motherboard | ASUS | 1300.00 | 1.0 | L |
| `prod_2021hw4k2` | Gigabyte P650G 650W Power Supply | Gigabyte | 320.00 | 1.4 | C, L, M |
| `prod_2022hw8m7` | Corsair RM850e 850W Power Supply | Corsair | 800.00 | 1.6 | L, M |
| `prod_2023hw2p4` | Western Digital Black SN7100 1TB SSD | Western Digital | 700.00 | 0.05 | M |
| `prod_2024hw5s9` | Logitech MX Master 3S Wireless Mouse | Logitech | 650.00 | 0.14 | C, L, M |
| `prod_2025hw1t6` | Razer BlackWidow V4 Mechanical Keyboard | Razer | 1100.00 | 1.2 | C, M |
| `prod_2026hw7w3` | Attack Shark X11 Wireless Gaming Mouse | Attack Shark | 250.00 | 0.08 | C |

### 3.3 Furniture — `prod_3007`…`prod_3024` (category `furniture`)

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_3007fu8x4` | DXRacer Formula Gaming Chair | DXRacer | 1400.00 | 17.0 | C, L, M |
| `prod_3008fu3n7` | AKRacing Core EX Gaming Chair | AKRacing | 1600.00 | 20.0 | C, L |
| `prod_3009fu9q5` | Steelcase Series 1 Office Chair | Steelcase | 3000.00 | 15.0 | L |
| `prod_3010fu4r2` | Herman Miller Sayl Office Chair | Herman Miller | 4500.00 | 16.0 | C, L, M |
| `prod_3011fu8v6` | ThunderX3 XCore Gaming Chair | ThunderX3 | 1000.00 | 16.0 | L, M |
| `prod_3012fu2x9` | Secretlab MAGNUS Pro XL Sit-to-Stand Desk | Secretlab | 5500.00 | 45.0 | M |
| `prod_3013fu7z3` | DT3 Diana XL Gaming Chair | DT3 | 1100.00 | 17.0 | C, L, M |
| `prod_3014fu5b8` | Elements Astra Gaming Desk | Elements | 1800.00 | 28.0 | C, M |
| `prod_3015fu1d4` | Multilaser Monitor Arm | Multilaser | 120.00 | 1.5 | C |
| `prod_3016fu6f7` | Husky Gaming G500 Chair | Husky | 900.00 | 15.0 | C, L, M |
| `prod_3017fu3h2` | Secretlab Premium Footrest | Secretlab | 600.00 | 3.0 | C, L |
| `prod_3018fu9j6` | DT3 Evo Gaming Desk | DT3 | 1500.00 | 25.0 | L |
| `prod_3019fu4k8` | Herman Miller Embody Office Chair | Herman Miller | 7500.00 | 22.0 | C, L, M |
| `prod_3020fu8m5` | Steelcase Leap Office Chair | Steelcase | 5500.00 | 18.0 | L, M |
| `prod_3021fu2p1` | Mancer Phoenix Gaming Chair | Mancer | 800.00 | 14.0 | M |
| `prod_3022fu5s7` | Elements Venus Gaming Chair | Elements | 850.00 | 14.0 | C, L, M |
| `prod_3023fu1t3` | Multilaser Gaming Desk | Multilaser | 1200.00 | 25.0 | C, M |
| `prod_3024fu7w9` | DXRacer King Series Gaming Chair | DXRacer | 2200.00 | 24.0 | C |

### 3.4 Software — `prod_4010`…`prod_4027` (category `software`)

Physical-disc games weigh 0.1 kg; digital licenses, subscriptions, and
gift cards weigh 0.01 kg (Plan 17 convention).

| prod_id | name | brand | price_brl | weight_kg | stores |
|---|---|---|---:|---:|---|
| `prod_4010so6x2` | Elden Ring: Shadow of the Erdtree - PlayStation 5 | Bandai Namco | 350.00 | 0.1 | C, L, M |
| `prod_4011so3n9` | Black Myth: Wukong - PlayStation 5 | Game Science | 400.00 | 0.1 | C, L |
| `prod_4012so9q4` | Call of Duty: Black Ops 7 - PlayStation 5 | Activision | 450.00 | 0.1 | L |
| `prod_4013so4r8` | Ghost of Yotei - PlayStation 5 | PlayStation | 440.00 | 0.1 | C, L, M |
| `prod_4014so8v5` | Death Stranding 2: On the Beach - PlayStation 5 | PlayStation | 450.00 | 0.1 | L, M |
| `prod_4015so2x7` | Super Mario Bros. Wonder - Nintendo Switch | Nintendo | 350.00 | 0.1 | M |
| `prod_4016so7z1` | Donkey Kong Bananza - Nintendo Switch 2 | Nintendo | 440.00 | 0.1 | C, L, M |
| `prod_4017so5b6` | The Legend of Zelda: Tears of the Kingdom - Nintendo Switch | Nintendo | 400.00 | 0.1 | C, M |
| `prod_4018so1d3` | Forza Horizon 6 - Xbox Series X | Xbox | 400.00 | 0.1 | C |
| `prod_4019so6f9` | Microsoft Office Home & Student 2024 | Microsoft | 900.00 | 0.01 | C, L, M |
| `prod_4020so3h5` | Windows 11 Pro (Digital License) | Microsoft | 1200.00 | 0.01 | C, L |
| `prod_4021so9j2` | Xbox Game Pass Ultimate (3 Months) | Xbox | 160.00 | 0.01 | L |
| `prod_4022so4k7` | PlayStation Store Gift Card BRL 100 | PlayStation | 100.00 | 0.01 | C, L, M |
| `prod_4023so8m4` | Nintendo eShop Gift Card BRL 100 | Nintendo | 100.00 | 0.01 | L, M |
| `prod_4024so2p8` | Adobe Creative Cloud (1 Year) | Adobe | 1400.00 | 0.01 | M |
| `prod_4025so5s3` | Spotify Premium (12 Months) | Spotify | 250.00 | 0.01 | C, L, M |
| `prod_4026so1t7` | Kaspersky Premium Antivirus (1 Year) | Kaspersky | 200.00 | 0.01 | C, M |
| `prod_4027so7w5` | EA Sports FC 27 - Nintendo Switch 2 | Electronic Arts | 320.00 | 0.1 | C |

## 4. New coupon rows (append after the frozen four, in this order)

Insertion order is behavior (Plan 18 §2.4 tie-break, §5.1): the six rows
below are appended **after** `ELETRO10` in both `COUPON_DB` copies, in
exactly this sequence. Field set in sim-data is exactly
`{store, discount_pct, first_purchase_only, min_total_brl, category}`.

| # | code | store | discount_pct | first_purchase_only | min_total_brl | category |
|---|---|---|---:|---|---:|---|
| 5 | `GAMER10` | libre_store | 10.0 | false | 1500.0 | hardware |
| 6 | `SOFT10` | libre_store | 10.0 | false | 200.0 | software |
| 7 | `CASA20` | mara_stores | 20.0 | false | 500.0 | furniture |
| 8 | `JOGO20` | mara_stores | 20.0 | false | 300.0 | software |
| 9 | `TECH25` | china_store | 25.0 | false | 500.0 | electronics |
| 10 | `SETUP25` | china_store | 25.0 | false | 800.0 | hardware |

**Totals: 10 coupons** — libre_store 4 (`PRIMEIRA30`, `ELETRO10`,
`GAMER10`, `SOFT10`), mara_stores 3 (`DESCONTO20`, `CASA20`, `JOGO20`),
china_store 3 (`BLACK20`, `TECH25`, `SETUP25`). Every store keeps ≥1
unrestricted (`category: null`) coupon (the frozen three). Each new coupon
is genuinely winnable at the seller applicable endpoint in its niche
(proof in §5.1): libre hardware ≥1500 no-first → `GAMER10`; libre
software ≥200 no-first → `SOFT10`; mara furniture ≥500 → `CASA20`; mara
software ≥300 → `JOGO20`; china electronics ≥500 → `TECH25`; china
hardware ≥800 → `SETUP25`. At the oracle, any code committed explicitly
applies subject to its own store/category/first/minimum gates.

Libre percentages never exceed the frozen 10% ceiling. Mara (20% > frozen
15%) and china (25% > frozen 20%) percentages exceed their store ceilings
**only behind category + minimum-total gates** proven safe in §5.1; this
is decision D2 with an explicit strict-ceiling fallback.

## 5. Do-not-break derivation (verified against source)

### 5.1 Seller applicable-coupons winner selection (Plan 18 §2.4)

Mechanism (`apps/seller-api/src/seller_api/main.py`): eligibility =
store match ∧ cart subtotal ≥ `min_total_brl` ∧ every cart item's category
matches the coupon `category` (or coupon category is `None`) ∧
first-purchase gate (`_coupon_eligible`, `_category_matches`). Winner =
highest `discount_pct`, ties keep `COUPON_DB` insertion order via strict
`>` replacement, never a sort (`_select_best_coupon`, main.py:185–197).
Consequences: (a) a new coupon appended after the frozen four can never
win a tie against a frozen coupon; (b) a new coupon with pct **above** the
relevant frozen winner breaks that cart **iff it is eligible on it**;
(c) any eligible new coupon breaks a frozen `best_coupon: None` cart.

#### Inventoried frozen carts (all must keep their exact winner/subtotal)

Source: `apps/seller-api/tests/test_resources.py` (~116–262),
`tests/test_seller_hardening.py` (~928–1216, 1458–1464, 1517–1541),
`apps/seller-api/tests/test_402_response.py` (~101–209).

| Store | Cart (subtotal) | First | Frozen winner → after-discount |
|---|---|---|---|
| libre | `fone-xyz` ×1 (200.00) | libre | `PRIMEIRA30` → 180.00, rules `[first_purchase]` (ACC-027/029 tie vs `ELETRO10`, insertion order) |
| libre | `fone-xyz` ×1 (200.00) | none / other store / missing profile key | `ELETRO10` → 180.00 (ACC-030 amendment legs; profile-shape variants) |
| libre | `fone-xyz` + `prod_2003hw286` mixed (1200.00) | none | `None` → 1200.00 |
| libre | same mixed (1200.00) | libre | `PRIMEIRA30` → 1080.00, `[first_purchase]` |
| libre | `prod_2003hw286` ×1 hardware (1000.00) | libre | `PRIMEIRA30` → 900.00, `[first_purchase]` |
| libre | `prod_2003hw286` ×1 hardware (1000.00) | none | `None` → 1000.00 (DELTA-1 null leg) |
| libre | `prod_4006so772` ×1 software (60.00) | libre | `None` → 60.00 (below every minimum) |
| libre | empty (0.00) | libre | `None` → 0.00 |
| libre | monkeypatched `fone-xyz` 33.337 / 199.99 | libre | `None` → 33.34 / `PRIMEIRA30` → 179.99 (rounding rows) |
| mara | `fone-xyz` ×1 (200.00) | none / mara | `DESCONTO20` → 170.00 (exact-minimum boundary) |
| mara | `prod_1005el158` ×1 electronics (190.00) | none | `None` → 190.00 (just below `DESCONTO20` minimum) |
| china | `prod_4006so772` ×5 software (300.00) | none | `BLACK20` → 240.00 (exact-minimum boundary) |
| china | `fone-xyz` ×2 electronics (400.00), incl. string-qty variant | none | `BLACK20` → 320.00 |

Max frozen subtotal per store: libre 1200.00, mara 200.00, china 400.00.
These maxima are the binding floors for above-ceiling percentages.

#### Binding constraint per store and per new coupon

- **libre_store — pct ceiling 10% (never exceeded).** Any new libre coupon
  with pct > 10 eligible at min ≤ 200 on electronics/`None` carts breaks
  the 180.00 legs; pct > 10 at min ≤ 1000 on hardware breaks the 900.00
  leg; pct > 10 at min ≤ 1200 category-free breaks the 1080.00 leg. The
  two new libre rows avoid this by pct = 10 (tie backstop) **and** gates:
  - `GAMER10` (10%, hardware, min 1500): binding gate is **min floor
    1500 > 1200** (largest frozen libre cart) + category. On `fone-xyz`
    200: category + min blocked. On hardware 1000 (first or not): min
    blocked — this is what preserves the DELTA-1 `None` leg. On mixed
    1200: category (not all hardware) + min blocked. On software 60 /
    empty: category + min blocked.
  - `SOFT10` (10%, software, min 200): binding gates are **category**
    (blocks every electronics/hardware/mixed frozen cart — the seller
    every-item rule) and **min 200 > 60** (blocks the software-60 cart;
    also blocks empty). Tie backstop: pct 10 = ceiling, appended last.
- **mara_stores — `DESCONTO20` 15% at min 200.** A new mara coupon with
  pct > 15 breaks the 170.00 cart iff eligible at subtotal 200; *any*
  eligible new mara coupon (any pct) breaks the 190.00 `None` cart.
  - `CASA20` (20%, furniture, min 500): **category + min floor** bind —
    both frozen mara carts are electronics at ≤200, doubly blocked.
    Min 500 > 200 is what licenses pct 20 > 15.
  - `JOGO20` (20%, software, min 300): **category + min floor** bind —
    frozen mara carts are electronics (also 300 > 200). Licenses pct 20.
- **china_store — `BLACK20` 20% at min 300.** A new china coupon with
  pct > 20 breaks the 240.00 cart iff eligible at 300, and the 320.00
  cart iff eligible at 400 on electronics/`None`.
  - `TECH25` (25%, electronics, min 500): **min floor 500 > 400 binds**
    on the `fone-xyz` ×2 electronics cart (category matches there — the
    floor is the only protection, with 100.00 margin); category + min
    block the software-300 cart. Licenses pct 25 > 20.
  - `SETUP25` (25%, hardware, min 800): **category + min floor** bind on
    both frozen china carts (software 300; electronics 400).

Monkeypatched injecting tests (`TESTHIGH50`, `TESTEMPTY`, `TESTXXXX`,
`FAKE00…` in `tests/test_seller_hardening.py`) inject their own coupons
and assert on those; the new rows are ineligible on their carts by the
gates above (`FAKE*` test is aggregator-side, §5.2).

### 5.2 Aggregator exact-list assertions that WILL change (test-only updates)

Mechanism: `/agregador/cupons` returns `COUPON_DB` insertion order,
optionally filtered by the product's `stores`, capped at limit 20
(Plan 18 §2.6; cap pinned at `tests/test_seller_hardening.py:878`).
With 10 coupons (≤ cap) the absent-limit, `limit=100`, and invalid-limit
rows return **all 10**. Seller **production code must not change** — it
already reads sim-data literals. Every exact assertion below must be
updated by the coder (expected new values follow from §2/§4 insertion
order: `PRIMEIRA30, DESCONTO20, BLACK20, ELETRO10, GAMER10, SOFT10,
CASA20, JOGO20, TECH25, SETUP25`):

| File | Assertion | New expected |
|---|---|---|
| `apps/seller-api/tests/test_resources.py:64` | libre-only filter (`prod_1004el730`) | `[PRIMEIRA30, ELETRO10, GAMER10, SOFT10]` |
| `apps/seller-api/tests/test_resources.py:65` | mara-only filter (`prod_1007el395`) | `[DESCONTO20, CASA20, JOGO20]` |
| `apps/seller-api/tests/test_resources.py:66–71` | all-stores filter (`fone-xyz`) | all 10, insertion order above |
| `apps/seller-api/tests/test_resources.py:87,91` | limit `None` / `100` rows | all 10 (limit 0/1/2 rows unchanged) |
| `apps/seller-api/tests/test_402_response.py:65–96` | ACC-027 exact aggregator JSON | append the 6 new item dicts `{store, code, discount_pct, valid_until: "2027-12-31", first_purchase_only}` in order |
| `tests/test_seller_hardening.py:796–827` | exact aggregator items | same 6 appended dicts |
| `tests/test_seller_hardening.py:836–841` | product-filter parametrize | `prod_1004el730` → libre 4 above; `prod_1007el395` → mara 3 above; `fone-xyz` → all 10 |
| `tests/test_seller_hardening.py:859,864,865` | limit rows `None` / `100` / `"abc"` | all 10 (rows 0/−1/1/2 unchanged) |
| `tests/test_seller_hardening.py:897–899` | cap-twenty monkeypatch test | **last element changes**: 4 frozen + 6 new + `FAKE00…FAKE09` = cap 20 → `codes(default)[-1] == "FAKE09"` (was `FAKE15`); `[0]` and limit-3 rows unchanged |

Unchanged (winners preserved by §5.1): all applicable-coupon assertions
in the three files above, `features/005` ACC-027/029/030 winner legs,
and `test_offers.py` (its `all_stores` token is an offer-coverage
fixture, not a coupon list).

> **HUMAN-GATE CONFLICT (decision D4):** the ACC-027 BDD binding
> `features/steps/seller_steps.py:175–206` also asserts the exact
> 4-coupon aggregator list. This slice's rule is **no `features/**`
> edits**, yet that binding will go red the moment coupons grow, and
> exit requires QA PASS. The Gherkin text in `features/*.feature` does
> not enumerate the list (the expectation lives only in binding code).
> Recommend the human authorize a **binding-only** update (append the
> 6 item dicts in `seller_steps.py`; zero `.feature` text change, no
> freeze amendment) inside Slice A. Without it, ACC-027 cannot pass —
> see D4.

### 5.3 Oracle copy-sync facts (no behavior change to frozen amounts)

`packages/shared-python/src/shared_python/oracle.py` holds literal copies
by value (ADR 0004 import-linter forbids importing `sim_data`): `CATALOG`
keyed with `price` (not `price_brl`) and legacy `fone-*` entries carrying
only `{name, price, weight_kg, category}` — the standing exemption; new
rows copy `brand` + `stores` too (Plan 17 §5). `COUPON_DB` uses `min_total`
(not `min_total_brl`) — the pre-existing naming divergence is preserved,
never "fixed" in this slice. `coupon_applies` already implements the
category check (4.2b: `coupon.get("category")`, oracle.py:298–300), the
first-purchase gate, and `price >= min_total` on the single product.
Frozen ACC-035…043/062 amounts are computed from explicit
`coupon_code` lookups on frozen rows; new ids/codes are inert for them.
Note the standing semantic difference (not introduced here): the oracle
tests minimums against one product's price, the seller against the cart
subtotal with the every-item category rule.

### 5.4 Frozen features

**No `features/*.feature` changes in this slice.** ACC-043 (`ELETRO10`
legs) and ACC-062 (`prod_2005hw904` 50.00 → 70.00) fixtures, the
`features/006` header fixture lines, and all ACC-001…066 scenarios stay
byte-identical. The only contemplated `features/**` touch is the
binding-only `seller_steps.py` update gated by D4 (§5.2), which changes
no scenario text.

## 6. Coder transcription plan (on human freeze)

Append-only discipline: new sim-data entries are inserted after
`prod_4009so913` (before the legacy `fone-*` block, whose literals stay
byte-identical); oracle entries are appended after `prod_4009so913` in
oracle order (legacy `fone-*` first, untouched); coupons append after
`ELETRO10` in both copies. Git diff must show additions only in the two
data files.

**Forbidden:** `apps/seller-api/src/**` (production), `features/*.feature`,
`benchmarks/**`, root `pyproject.toml` / `uv.lock`, `scripts/gates/**`.
Allowed: the two sim-data sources, the oracle source (literal copies
only — no logic, signature, or shipping change), and the test/binding
files listed below.

### Slice A — sim-data + seller-visible surface

1. `packages/sim-data/src/sim_data/catalog.py` — append the 72 rows of
   §3 verbatim (`price_brl` key).
2. `packages/sim-data/src/sim_data/coupons.py` — append the 6 rows of §4
   verbatim (`min_total_brl` key), in §4 order.
3. `packages/sim-data/tests/test_catalog.py` — extend `EXPECTED_NEW_IDS`
   with all 72 ids; entry count 32 → **104**; per-category counts →
   `{electronics: 27, hardware: 26, furniture: 24, software: 27}`;
   per-store counts → `{china_store: 68, libre_store: 72, mara_stores: 72}`;
   overlap → all-3 36 / two 36 / one 32. Legacy-exact, ACC-062-leg, and
   existing spot-pin tests unchanged; add one exact-dict spot pin per
   category from the new rows (e.g. first row of each §3 block).
4. `packages/sim-data/tests/test_coupons.py` — exact code set → all 10;
   per-store counts `{libre_store: 4, mara_stores: 3, china_store: 3}`;
   add exact-dict pins for the 6 new codes; frozen + `BLACK20`/`ELETRO10`
   + ACC-043-leg tests unchanged.
5. Seller test-only updates per §5.2: `apps/seller-api/tests/test_resources.py`,
   `apps/seller-api/tests/test_402_response.py`,
   `tests/test_seller_hardening.py` (including `FAKE15` → `FAKE09`).
6. `features/steps/seller_steps.py` — **only if D4 is authorized**:
   append the 6 item dicts to the ACC-027 expected list (§5.2). No
   `.feature` edit under any decision.

### Slice B — oracle copy-sync (4.2b precedent)

7. `packages/shared-python/src/shared_python/oracle.py` — literal copies
   only: 72 `CATALOG` entries (`price` key; `brand` + `stores` included)
   and 6 `COUPON_DB` entries (`min_total` key), values from §3/§4.
   No change to `coupon_applies`, shipping, or signatures.
8. `packages/shared-python/tests/test_oracle.py` — add an exact-dict
   pin **per new row** (72 products + 6 coupons; parametrized table
   transcribed from §3/§4). Existing spot pins (incl. legacy exemption
   at ~340–346) unchanged.
9. **Root mirror (mutation requirement):** mutmut collects only root
   `tests/` (Plan 17 §11). The same per-row exact-dict table must exist
   in a root-collected file — new `tests/test_oracle_scaleup_pins.py`
   (recommended, bounds the diff) or appended tables in
   `tests/test_oracle_hardening.py`. Rationale: 4.2b's four spot pins
   sufficed for 30 rows that shipped with them already pinned in-scope;
   for 72 *new* literal rows, spot pins alone cannot kill a literal
   mutant in an unpinned row. **Requirement: every literal in every new
   oracle row is covered by ≥1 exact-equality assertion in a
   root-collected test file**, targeting touched-scope mutation
   **0 survived / 0 unchecked**. `tests/test_oracle_hardening.py`
   category/coupon-function tests are unchanged (logic untouched).

No new dependencies; no schema change; no Drizzle/DynamoDB work (seeding
remains slice 4.6, out of scope).

## 7. Split recommendation and coordinator exit

**Assess single-slice against the coder step cap (25):** one pass would
touch 2 sim-data sources + oracle + 2 sim-data tests + package oracle
tests + a new root pin file + 3 seller test files (+1 binding) ≈ 10
files, transcribe 72 product rows × 2 source copies + 2 test tables and
6 coupon rows × 2 + 2 — roughly 320 literal blocks with three-copy drift
risk and a near-certain QA/cleaner loop. That exceeds a safe single
coder pass.

**Recommendation: split A → B, following the 4.2 → 4.2b precedent.**

- **Slice A (§6 items 1–6)** lands the full shelf where the seller API
  and demo browsing read it: sim-data is the live source for
  `apps/seller-api`, so the aggregator immediately serves 104 products'
  stores and all 10 coupons, with seller tests updated to match.
- **Slice B (§6 items 7–9)** copy-syncs the oracle. Until B lands, new
  `prod_*` ids raise `Unknown product_id` in `compute_final_price` —
  the same honest, documented intermediate state as Plan 17 §5 (data
  browsable, not yet committable). **No "buy a new product" demo claim
  until B.**

**Coordinator exit interpretation (decision D3):** Slice A's PR meets
the ≥100 products / ≥10 coupons exit *in this slice's PR* (counts are
sim-data facts, pinned by tests and visible via the seller API). If the
human requires *committable-in-one-PR*, collapse A+B into a single
slice and accept the cap risk + probable extra loop. Either way, B (or
the merged equivalent) must land before 4.6 seeding reads the catalog.

## 8. Open decisions for the human gate (recommendation first)

- **D1 — Exact totals.** *Recommend: 104 products (72 new, +18/category,
  pattern §2) and 10 coupons.* Alternative: bare-minimum 100/10
  (+17/category) — zero margin for gate swaps.
- **D2 — Coupon percentages.** *Recommend: §4 as written* — libre ≤10%
  (ceiling-respecting), mara 20% / china 25% only behind the §5.1
  category+minimum gates. Fallback if the human wants strict per-store
  ceilings everywhere: drop `CASA20`/`JOGO20` to 15% and
  `TECH25`/`SETUP25` to 20% — frozen carts stay safe (tie-break), but
  those four coupons become tie-shadowed at the seller endpoint
  (winnable only as explicitly committed oracle codes).
- **D3 — Split vs single.** *Recommend: split A → B (§7).* Single-slice
  alternative collapses the boundary at cap risk; the ≥100/≥10 exit is
  met by A either way, committability only after B.
- **D4 — `features/steps/seller_steps.py` binding update.** *Recommend:
  authorize the binding-only append (§5.2): no `.feature` text changes,
  no freeze amendment, ACC-027 expectation extended to the 10-coupon
  list.* Alternative: keep `features/**` wholly untouched and accept a
  red ACC-027 — exit QA PASS is then impossible; not recommended.
- **D5 — Names/brands.** *Recommend: approve §3 as the transcription
  source (real hot-seller names, simulated prices).* Swap candidates if
  the human prefers only currently-listed models: `prod_1019el9f5`
  (WH-1000XM6), `prod_1017el7b2` (Apple Watch Series 11),
  `prod_4018so1d3` (Forza Horizon 6), `prod_4012so9q4` (Black Ops 7);
  also confirm gift cards/subscriptions belong in `software` (§3.4) and
  furniture long-tail brands (`Elements`, `Mancer`, `Husky`,
  `Multilaser`) are acceptable demo trademarks.
- **D6 — Mutation pinning strength.** *Recommend: per-row exact-dict
  pins in root-collected tests (§6 item 9)* — full table duplication,
  but the only guarantee of 0 survived/0 unchecked over 72 new oracle
  rows. Alternative: 4.2b-style spot pins only, accepting possible
  surviving literal mutants in unpinned rows.

## 9. Exit criteria

- [x] ≥100 products (this spec: **104**) and ≥10 coupons (this spec:
      **10**), counts pinned in sim-data tests
      (categories 27/26/24/27; shelves 68/72/72; overlap 36/36/32;
      coupons per store 4/3/3).
- [x] Frozen 32 products + 4 coupons byte-identical entry literals —
      git diff on `catalog.py`/`coupons.py`/`oracle.py` shows additions
      only; `fone-*` 200.00/150.00, `prod_2005hw904` 50.00 mara, and the
      four coupon semantics unchanged; no `features/*.feature` diff.
- [x] Scoped tests green: sim-data, shared-python oracle, seller-api,
      root seller hardening (+ root oracle pins in Slice B); frozen
      winner carts of §5.1 unchanged (180.00/170.00/240.00/320.00/900.00/
      1080.00 legs and every `None` leg).
- [x] Mutation touched scope (oracle, Slice B): **0 survived /
      0 unchecked**; deps PASS; QA PASS (incl. ACC-027 under D4).

## Appendix A — Web research (Plan 17 method; accessed 2026-12-11)

Method (Plan 17 Appendix A): live retailer bestseller pages were read to
select hot product *names*; observed live prices were used only to
sanity-check simulated round prices, never copied. Debt notes are
recorded per source; weights throughout §3 are simulated plausible
values, not sourced specifications.

| Source | What was consulted | Range informing §3 (names only; sim prices rounded) |
|---|---|---|
| KaBuM! "Mais Vendidos" (`kabum.com.br/promocao/maisvendidos`) — fresh fetch 2026-12-11 | PS5 Slim Digital 825GB and disc editions headlining; Switch 2 + FC 27 bundle; Zelda: Ocarina of Time (existing row); ASRock RX 7600 Challenger Pro; Ryzen 7 5800X3D; MSI B550M/A520M boards; Gigabyte P650G 650W; XPG Spectrix D35G; Attack Shark X11 mouse; Ergofirst arm; SAROS PS5; God of War Laufey pre-sale; live coupon codes (invented codes in §4, none copied) | GPU ≈ 3000 → sim 3000; PSU ≈ 320 → sim 320; boards/CPU in existing 900–2400 band |
| Amazon.com.br bestsellers — Eletrônicos (`/gp/bestsellers/electronics`) — fresh fetch 2026-12-11 | Echo Dot/Show 5, Galaxy Fit3, Galaxy A17 (existing), Galaxy A57 5G, Moto G35, iPhone 15/16/17, Fire TV Stick HD, Roku Streaming Stick HD 2025, Soundcore P20i, Philips TAT1109, JBL Tune 530BT (existing) | phones 900–6200 → sim 900/2200/6200; Echo Show 5 ≈ 629 → sim 630; sticks ≈ 200–300 → sim 200/300; wearables/earbuds 100–210 → sim as listed |
| Plan 17 Appendix A (KaBuM!/Amazon, 2026-12-11) — reused where still valid | PS5/Switch 2 consoles, Kingston NV3/FURY, RTX 5060 Ti, Ryzen 5 5500, Logitech M170, monitors, chairs/desks, GTA VI / FC 27 / Mario Kart World / Spider-Man 2 / PS4 hits, Microsoft 365, Game Pass | anchors the existing 32; new rows reuse the same price bands per class |

**Debt notes:** (1) Pichau returned HTTP 403 in Plan 17 and was not
retried; no Pichau data is used. (2) Furniture rows (chairs/desks beyond
the KaBuM!-listed arms) and software subscriptions/gift cards are
plausible round BRL prices without a captured live anchor this pass.
(3) A few names are plausible next-generation models without a captured
listing (`WH-1000XM6`, `Apple Watch Series 11`, `Forza Horizon 6`,
`Black Ops 7`) — see D5 swap candidates. (4) Live prices drift; the demo
must not imply affiliation with any brand, and §3 prices are fictitious
simulated values.

## Appendix B — Frozen-cart inventory sources

Winner legs: `apps/seller-api/tests/test_resources.py:116–262`;
`apps/seller-api/tests/test_402_response.py:101–209` (ACC-027/029,
DELTA-1/ACC-030 legs). Mirrored at root:
`tests/test_seller_hardening.py:928–1216` (eligibility, mixed-category,
rounding rows), `:1458–1464` (direct `_select_best_coupon` `None`/
`ELETRO10`), `:1517–1541` (profile-shape `ELETRO10`). Oracle legs:
`packages/shared-python/tests/test_oracle.py` (spot pins ~291–346;
category/coupon pins in `tests/test_oracle_hardening.py` ~408–561).
Frozen Gherkin: `features/006-oracle_commit_and_evaluation.feature`
(ACC-035…043, ACC-062; header fixtures lines 6–10),
`features/005-x402_seller_and_signer.feature:55–69` (ACC-027/029/030
winner legs). Aggregator exact lists: §5.2 table.

## 10. Slice exit record (2026-12-11, catalog scale-up)

Gauntlet sequence completed scoped-green, loops **0 at every boundary**:

- **specifier** — this spec; D1–D6 approved at the human gate 2026-12-11, all
  as recommended (104/10; §4 coupons; split A → B; D4 binding-only ACC-027
  update; §3 names; per-row mutation pins) (0).
- **coder A** — sim-data append 72 products + 6 coupons, sim-data tests,
  seller test-only updates, ACC-027 binding (D4); scoped 245 passed (0).
- **coder B** — oracle literal copies only (+72/+6, 0 deletions), per-row
  exact pins in package tests + root mirror
  `tests/test_oracle_scaleup_pins.py`; scoped 310 passed (0).
- **cleaner** — 0 edits; pinned ruff PASS on touched files, duplication PASS
  (0 clones), touched-scope CRAP < 10 (0).
- **architect** — PASS; deps 3 contracts KEPT / 0 broken; literal-only oracle
  diff; no forbidden imports either direction (0).
- **hardender** — mutation touched scope 0 survived / 0 unchecked over the
  whole repo run (764 killed); no tests needed, no production edits (0).
- **qa** (`/review-clean`, diff + raw gates + frozen ids only) — PASS:
  independent transcription check 72+6 rows vs §3/§4 mismatches `[]`;
  oracle cross-copy mismatches `[]`; ACC-027/029/030/035..043/062 PASSED by
  execution; frozen coupon winners unchanged (0).

Final aggregate `/gates` (re-run verbatim after rebase onto `bf127ae`,
2026-12-11): PASS test, PASS deps, PASS duplication, PASS mutation
(`survived=0 unchecked=0`); FAIL lint (41 pre-existing findings, **none in
touched files** — touched-files ruff PASS) and FAIL complexity (14
pre-existing CRAP ≥ 10 rows, all in untouched `apps/buyer-api/**` +
`benchmarks/**`). No regression vs the `9c0bd91` baseline; the two FAILs are
pre-existing untouched scope, routed to their owning slices (4.4 buyer-api,
benchmarks evaluator), not this one.

**Effect:** catalog 104 products / 10 coupons, append-only; frozen 32
products + 4 coupons byte-identical (zero-deletion diffs on all three data
files); new `prod_*` ids committable through the oracle; ACC-027 binding
extended to the 10-coupon list under D4 with zero `.feature` text change.
Delivery: branch `slice/catalog-scaleup` pushed, PR to `main` opened; not
merged (coordinator/human review).
