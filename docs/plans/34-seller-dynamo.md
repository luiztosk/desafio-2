# 34 — Seller DynamoDB catalog/coupon reads (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D7 as written;
> Q1–Q4 all "approve as written"** (persisted by `gauntlet_main`).
> This spec is the slice's frozen acceptance (§4). No `.feature` file
> is changed by this document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance, author ≠
> reviewer), ADR 0004 (monorepo dependency direction), ADR 0001 (oracle
> is sole price truth; `commit_order` carries no prices), frozen
> ACC-025…030/063/064 (`features/005-x402_seller_and_signer.feature`,
> Plan 14 F1/F7; semantics in Plan 18 §2.1–2.6 + D3), Plan 18 §2.4–2.6
> (resource semantics this slice must not change), Plan 25 D1/D2/D4
> (seeded `product-catalog`/`coupons` tables + item shapes), Plan 27
> §0/§4/§6 (duck-typed injected low-level client, hand-written fake,
> lazy construction, no-`boto3`-at-import precedent).
> Provenance: `gauntlet_specifier`, 2026-12-11; loop count 0; branch
> `slice/seller-dynamo` at base `1e321ab` (verified in-worktree);
> `docs/plans/34*` did not exist before this draft.
> **Frozen-acceptance statement:** resource semantics are already
> frozen (ACC-025…030/063/064). This spec proposes **no**
> `features/**` delta and forbids editing it. The frozen bindings keep
> exercising the **default sim-data path** (§2/D6); QA's verdict is on
> §4 of this spec, clean-context (diff + raw gate output + this spec
> only, Plan 15).
>
> **Adoption statement:** this spec adopts the coordinator brief's
> recommendations (items 1–8) with the evidence-based refinements
> stated inline and collected here — each is a deviation from the
> brief's summary, not from its intent, and each lands as a §7 human
> question where it is a real choice:
> 1. Table-name envs follow the `.env.example` `DYNAMODB_*_TABLE`
>    precedent (`DYNAMODB_PRODUCT_CATALOG_TABLE` /
>    `DYNAMODB_COUPONS_TABLE`), **not** Plan 25 D4's seed-script names
>    (`PRODUCT_CATALOG_TABLE`/`COUPONS_TABLE`); defaults are the same
>    physical names, so both namings resolve identically when unset
>    (D1, Q1).
> 2. `boto3` reaches the seller env via `shared-python`'s **declared**
>    dep (Plan 27 coordinator-S0 landed `boto3>=1.35,<2` in
>    `packages/shared-python/pyproject.toml`; `uv.lock` verified), not
>    by accident — the recommendation is still to declare it in the
>    seller's own pyproject (D5, Q3).
> 3. Aggregate `/gates` PASS is pinned **seller-scoped + no-new-failures
>    vs the recorded baseline**, not absolute: Plan 18 §10 records the
>    aggregate exit-1 expected-scoped baseline (lint 43 + complexity 15
>    pre-existing outside seller; mutation `unchecked=110` all
>    pre-existing `shared_python.in_memory_ledger`). Mutation
>    acceptance for this slice is `seller_api` survived=0 /
>    unchecked=0, scope-qualified (D7, §4).
> 4. Helper compatibility is pinned to **zero restates** of existing
>    tests — including the root hardening spy/monkeypatches this slice
>    may not edit — rather than restating composition assertions with
>    cause (D6).

**Goal.** Switch seller-api's catalog/coupon **reads** from sim-data
imports to the Plan 25-seeded DynamoDB tables `product-catalog` /
`coupons` when configured, with the **default remaining today's
sim-data behavior byte-identical**. No resource semantics change: the
paid routes, payment-gate order, eligibility/shipping math, and frozen
ACC expectations are untouched; only the data source behind catalog
and coupon lookups becomes selectable. Injection is the seam (fake
low-level client in offline tests, zero AWS/network); production
`boto3` construction is lazy and confined to the dynamo backend.

## 1. Verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `apps/seller-api/src/seller_api/main.py:39-47` | Imports `CATALOG` (`sim_data.catalog`), `COUPON_DB` (`sim_data.coupons`), `POSTAL_CODE_DISTANCE_KM`/`SHIPPING_BASE`/`SHIPPING_COST_PER_KM`/`MARA_STORES_FREE_SHIPPING_THRESHOLD` (`sim_data.postal_code_distance`), `MARA_BELOW_THRESHOLD_SHIPPING`/`MARA_STORES` (`shared_python.oracle`). |
| `main.py:112-258` (helpers) | `_catalog_subtotal` (direct `CATALOG.get`, → `_UnknownReference` ⇒ 422), `_aggregator_items` (COUPON_DB insertion order; unknown product → `[]`), `_category_matches` (direct `CATALOG[...]["category"]` index), `_coupon_eligible`, `_select_best_coupon` (strict-`>` stable max over `COUPON_DB.items()` — tie = insertion order, Plan 18 §2.4), `_applicable_resource`, `_shipping_cost` (oracle formula; mara threshold from sim-data constant, below-threshold flat from oracle), `_shipping_resource`. |
| `main.py:480-600` (`create_app`) | Construction-injection seam (`seller_address`, `facilitator`, `replay_store`, `facilitator_url`); env read inside `create_app` (`SELLER_ADDRESS`); per paid route: `_check_payment` (verify) → build resource → `_settle_or_402`; `ValueError` from resource builders → 422 **pre-settle**. Module ends `app = create_app()` (:600). |
| `main.py:319-339` (`HttpFacilitatorAdapter`) | Lazy-client precedent: `_facilitator_client()` imports/builds only on first use; module import never constructs transports. The dynamo adapter mirrors this shape (D4). |
| `apps/seller-api/tests/conftest.py` | `FakeFacilitator` + `build_client()` through `create_app`; fresh `InMemoryReplayStore` per client. `test_resources.py` pins insertion-order aggregator lists, the `_select_best_coupon` tie (ACC-029 `PRIMEIRA30`), DELTA-1 ACC-030 legs (`ELETRO10` / hardware `null`), shipping formula rows, 422-without-settlement rows. |
| `tests/test_seller_hardening.py` (root, **outside this slice's manifest**) | Imports `_select_best_coupon` (4-arg) directly; spies `main_module._select_best_coupon` with a 4-parameter function; `monkeypatch.setitem`s `COUPON_DB` (new keys) and `CATALOG["fone-xyz"]["price_brl"]`. These are live constraints: legacy sim-data call shapes and per-call global reads must survive unchanged (D6). No direct calls to `_catalog_subtotal`/`_aggregator_items`/`_category_matches`/`_coupon_eligible`/`_applicable_resource`/`_shipping_resource` exist in any test (grepped). |
| `features/steps/seller_steps.py:77-82` | Frozen bindings build `create_app(seller_address, facilitator, replay_store)` only → default backend ⇒ frozen suite stays on sim-data untouched (D6/D7). |
| `packages/sim-data/src/sim_data/{catalog,coupons,postal_code_distance}.py` | `CATALOG` = 104 products, fields `name`/`brand`/`price_brl`/`weight_kg`/`category`/`stores` (key = `product_id`, outside record). `COUPON_DB` = 10 coupons, insertion order `PRIMEIRA30, DESCONTO20, BLACK20, ELETRO10, GAMER10, SOFT10, CASA20, JOGO20, TECH25, SETUP25`; exactly `PRIMEIRA30`/`DESCONTO20`/`BLACK20` carry `category: None`. Postal: 3 entries; `SHIPPING_BASE`/`SHIPPING_COST_PER_KM` per store; mara threshold `150.0`. **No seeded table exists for any shipping/postal constant** (Plan 25 D1 creates only the 4 tables). |
| Plan 25 D1/D2/D4 (`docs/plans/25-infra-seeding.md`) | Tables: `product-catalog` (pk `product_id` S, `DESTROY`), `coupons` (pk `coupon_code` S, `DESTROY`). Item shapes (low-level): product `{product_id:S, name:S, brand:S, price_brl:N, weight_kg:N, category:S, stores:L<S>}`; coupon `{coupon_code:S, store:S, discount_pct:N, first_purchase_only:BOOL, min_total_brl:N}` + `category:S` **only when non-null** (omitted entirely for the 3 above, never `NULL`). Numerics rendered `toFixed(2)` strings. Seed-script envs: `PRODUCT_CATALOG_TABLE`/`COUPONS_TABLE`, defaults = physical names. `infra/src/seed/mapping.ts` verified present in-worktree. |
| `.env.example:16-17` | Operator precedent: `DYNAMODB_USER_SETTINGS_TABLE=`, `DYNAMODB_TASK_LEDGER_TABLE=` (comment: "set by CDK outputs at deploy time"). No seller catalog envs exist today. |
| `apps/seller-api/pyproject.toml` + `uv.lock` (verified) | Seller declares `fastapi`, `uvicorn`, `x402[fastapi]==2.31.0`, `pydantic`, `shared-python`, `sim-data` — **no `boto3`** (dropped in 4.3a when unused). `uv.lock`: `boto3` 1.44.23 present via **declared** edges of `shared-python` (`boto3>=1.35,<2`, Plan 27 S0) and `buyer-api` (`boto3>=1.35,<2`); seller's lock entry has no `boto3` edge. |
| Root `pyproject.toml` (verified, read-only here) | Import contracts: `seller_api` forbids only `buyer_api` (`include_external_packages=true`, no contract names `boto3`) ⇒ importing `boto3` would pass the deps gate even undeclared (D5 rejects relying on that). `[tool.mutmut] source_paths` already includes `src/seller_api` (directory symlink root) ⇒ new code in `main.py` is mutation-scoped with no root edit. Coverage `source` already includes `apps/seller-api/src`. |
| Plan 27 §0/§4/§6 (`docs/plans/27-dynamo-ledger.md`) | Precedent adopted: injected duck-typed low-level `boto3` client, hand-written fake, lazy construction, pin N3 (no `boto3`/session/construction at module import). **Deviation:** Plan 27 imports `botocore.exceptions.ClientError` to classify conditional-write failures; this slice has **read-only** ops and no conditional classification, so it imports **neither** (D4) — service errors propagate (D2/D4). |
| Plan 18 §9/§10 (baseline) | Post-4.3b aggregate `/gates` exit 1, expected-scoped: PASS test/deps/duplication; FAIL lint (43, pre-existing outside seller), complexity (15 pre-existing ≥ CRAP 10 outside seller; seller max 7.0), mutation (`survived=0`, `unchecked=110` all pre-existing `shared_python.in_memory_ledger`). Seller scope green under every gate covering it. This slice's acceptance is measured against this baseline (D7). |
| Branch/environment | `slice/seller-dynamo` at `1e321ab`; seller package is exactly `src/seller_api/{__init__.py,main.py}` (600 lines); tests: `conftest.py`, `test_402_response.py`, `test_facilitator_adapter.py`, `test_offers.py`, `test_payment_verify.py`, `test_resources.py`. |

## 2. Decisions

### D1 — Config seam: backend env + table envs, fail-fast at construction

New `create_app` parameters (all keyword, alongside the existing seam):

```python
def create_app(
    *,
    seller_address: str | None = None,
    facilitator: FacilitatorPort | None = None,
    replay_store: ReplayStore | None = None,
    facilitator_url: str | None = None,
    catalog_backend: str | None = None,
    dynamo_client: DynamoClient | None = None,
    product_catalog_table: str | None = None,
    coupons_table: str | None = None,
) -> FastAPI: ...
```

Resolution (performed **once, inside `create_app`**, mirroring the
`SELLER_ADDRESS` resolution — never at module import beyond the
existing module-level `app = create_app()` call):

| Setting | Param | Env | Default |
|---|---|---|---|
| Backend | `catalog_backend` | `SELLER_CATALOG_BACKEND` | `simdata` |
| Catalog table | `product_catalog_table` | `DYNAMODB_PRODUCT_CATALOG_TABLE` | `product-catalog` |
| Coupons table | `coupons_table` | `DYNAMODB_COUPONS_TABLE` | `coupons` |

Param wins when not `None`, else env, else default. Table defaults are
the Plan 25 D1 physical names. Empty-string env values are treated as
unset (the `os.getenv(...) or default` idiom already used by
`HttpFacilitatorAdapter`).

**Backend values (pinned, exact-match):** `"simdata"` | `"dynamo"`.
Any other resolved value ⇒ **`ValueError` at `create_app`**
(fail-fast, message contains the offending value) — never per-request,
never silent fallback to sim-data (a typo'd deploy env must not
silently serve seed data). **Inconsistent injection likewise fails
fast:** `dynamo_client` provided while the resolved backend is not
`"dynamo"` ⇒ `ValueError` (a silently ignored fake would let a test
believe it exercised Dynamo while serving sim-data — a false-green
hazard). Table-name params/envs are inert strings: allowed in any
mode, consulted only in dynamo mode (rollout sets them before flipping
the backend). The backend switch is therefore the **single** behavior
switch; injecting the client never switches it implicitly.

### D2 — Read path: GetItem/Scan, one normalization site, missing-item matrix

A `CatalogSource` protocol (structural, mirroring `FacilitatorPort`):

```python
class CatalogSource(Protocol):
    def get_product(self, product_id: str) -> dict | None: ...
    def list_coupons(self) -> dict[str, dict]: ...
```

Two implementations: the sim-data source (D6 — legacy globals) and
`DynamoCatalogSource(client, product_catalog_table, coupons_table)`.
**All** catalog/coupon reads in the paid handlers go through the
resolved source; helper math (subtotal sum, eligibility predicates,
stable-max selection, shipping formula) is unchanged in logic.

**Dynamo read contract** (low-level client; kwargs pinned, tests assert
them — §2/D7):

- Product: `get_item(TableName=<catalog table>, Key={"product_id": <id>}, ConsistentRead=True)`. Response `{}` / no `Item` ⇒ `None`. Seeded-then-read freshness is required at deploy smoke; volume is one read per paid request leg.
- Coupons: `scan(TableName=<coupons table>, ConsistentRead=True)`, paging on `LastEvaluatedKey` → `ExclusiveStartKey` until absent (10 seeded items fit one page today; the loop is the correct client contract and is mutant-pinned by a two-page fake, D7). No `Limit`, no filter expression: aggregator and applicable both consume the full coupon set, exactly as sim-data dicts do today.
- **No caching, no prefetch at construction.** Every paid request reads current table state (stateless-source precedent, Plan 27 §1). Construction performs zero client calls (D4).

**Normalization — the single `Decimal`→`float` site** (adapter-side;
helpers see sim-data-shaped plain dicts, so `_coupon_eligible` /
`_catalog_subtotal` arithmetic is literally untouched):

- Product item → `{name: str, brand: str, price_brl: float(Decimal), weight_kg: float(Decimal), category: str, stores: list[str]}` — the `product_id` key is **dropped** (mirrors sim-data records, where the key lives outside). `float(...)` applied only to the two `N` fields.
- Coupon item → `{store: str, discount_pct: float, first_purchase_only: bool, min_total_brl: float, category: str | None}` keyed by `coupon_code`; **absent `category` attribute ⇒ `None`** (Plan 25 D2 omission for `PRIMEIRA30`/`DESCONTO20`/`BLACK20` — never a `NULL` value, never a missing key in the normalized dict: helpers do `coupon.get("category")` today, and the normalized shape keeps the key present-with-`None` to match sim-data records exactly).
- Seeded numerics are 2-decimal strings (Plan 25 D2), so `float(Decimal("4500.00"))` round-trips the sim-data floats the legacy math already consumed; no new rounding is introduced anywhere (legacy `round(…, 2)` boundaries unchanged).

**Missing-item semantics (identical to today, per leg):**

| Leg | Dynamo outcome | Pinned result |
|---|---|---|
| Applicable / shipping cart product | `get_product` → `None` | `_UnknownReference` → **422 pre-settle**, no resource (ACC-029/030 legs use known products; semantics preserved) |
| Aggregator `?product_id=` | `get_product` → `None` | `[]` → **paid 200** `{"coupons": []}` (ACC-027 shape; settle still occurs) |
| Aggregator without `product_id` | scan only | all coupons (sorted, D3) |
| Applicable category check | product already validated by the subtotal pass | direct index on the normalized record (no defensive branch — see R3 for the delete-between-reads race) |
| Empty cart (applicable/shipping) | zero `get_product` calls; scan still runs for applicable | subtotal `0.0`, `best_coupon=None` (today's empty-cart semantics) |

**Shipping constants never switch.** `POSTAL_CODE_DISTANCE_KM`,
`SHIPPING_BASE`, `SHIPPING_COST_PER_KM`,
`MARA_STORES_FREE_SHIPPING_THRESHOLD` (sim-data), `MARA_BELOW_THRESHOLD_SHIPPING`/`MARA_STORES`
(shared oracle constants), and `SHIPPING_ETA_DAYS`/`SHIPPING_METHODS`
(in-code) have **no seeded table** (Plan 25 D1) and remain
sim-data/in-code sourced on **both** backends. Only the subtotal fed
into `_shipping_cost` switches source; the formula and its
unknown-store/postal ⇒ 422 behavior are backend-independent. D7 pins
identical shipping money rows over a dynamo-fed subtotal.

**Error propagation:** transport/service errors from `get_item`/`scan`
propagate uncaught (post-verify, pre-settle ⇒ 402-withheld-resource
invariant holds trivially: no settle is reached). No fallback to
sim-data on error, no `ClientError` classification (read-only ops —
the Plan 27 exception machinery is unneeded here), no 422 conflation
(an outage is not an unknown reference).

### D3 — Coupon ordering on the dynamo path: `coupon_code` ascending

DynamoDB `Scan` order is undefined; sim-data dict insertion order is
load-bearing today (aggregator output order; `_select_best_coupon`
tie-break — Plan 18 §2.4: ACC-029's `PRIMEIRA30` beats `ELETRO10` at
equal 10% **because** it precedes it in `COUPON_DB`).

**Pinned rule:** `DynamoCatalogSource.list_coupons()` returns its dict
built in **`coupon_code` ascending** (lexicographic) order — the
adapter sorts before constructing the dict. Nothing else sorts:
`_select_best_coupon` keeps strict-`>` stable max over the supplied
mapping; `_aggregator_items` keeps mapping order. The sim-data path is
untouched (insertion order, byte-identical outputs).

**Honest divergence (accepted, pinned in D7 tests):** on the dynamo
path the ACC-029-shaped cart (libre, `fone-xyz` ×1 = 200.00, first
purchase) yields **`ELETRO10` / 180.00 / `rules_applied=[]`** — sorted
order puts `ELETRO10` before `PRIMEIRA30`, and at equal `discount_pct`
the first-seen wins. Money is identical (180.00); the winning code and
`rules_applied` differ from the sim-data path (`PRIMEIRA30` /
`["first_purchase"]`). Aggregator list order and `limit` composition
likewise differ on the dynamo path (e.g. `limit=1` → `BLACK20`).
Frozen ACCs bind the **default sim-data path** only (D6), so no frozen
expectation moves; the divergence is deterministic, documented here,
and asserted explicitly in the new tests (never by re-deriving it from
the implementation). Rejected alternative: preserving insertion order
via a sequence attribute — Plan 25 D2 seeded items carry none, and
adding one is an infra change outside this slice's manifest.

### D4 — Client seam: injected duck-typed low-level client, lazy `boto3`

```python
class DynamoClient(Protocol):  # structural; boto3.client("dynamodb") satisfies it
    def get_item(self, *, TableName: str, Key: dict, ConsistentRead: bool) -> dict: ...
    def scan(self, *, TableName: str, ConsistentRead: bool,
             ExclusiveStartKey: dict | None = None) -> dict: ...
```

- `create_app(dynamo_client=…)` injects the client (production
  composition root passes `boto3.client("dynamodb")`); tests inject a
  hand-written fake (Plan 27 §6 precedent) — **zero network/AWS in
  tests**, no moto (**rejected**: absent dep, heavy tree, S0 churn —
  Plan 27 gate decision).
- **Production adapter constructs `boto3` lazily, mirroring
  `HttpFacilitatorAdapter._facilitator_client()`:** the dynamo source
  holds `client=None` until first read, then `import boto3` +
  `boto3.client("dynamodb")` (default credential/region env chain; no
  explicit region/config in this slice). **No `boto3` import, session,
  or client construction at module import** (Plan 27 N3 precedent,
  strengthened: this slice imports no `botocore` either — D2). Even
  `create_app(catalog_backend="dynamo")` with no injected client
  constructs nothing until the first paid request reads.
- Facilitator gate order untouched: per paid request, proof → replay →
  verify → **build resource (dynamo reads here)** → settle. Unpaid
  requests never touch the table source (D7 pins zero client calls on
  the 402 path).
- Placement: all new code in `apps/seller-api/src/seller_api/main.py`
  beside `HttpFacilitatorAdapter` (single-file seller precedent; the
  `src/seller_api` mutmut/coverage directory roots already include
  it). Rejected: a new module — splits the seam for no gate benefit.

### D5 — Declared dependency: seller declares `boto3`

**Recommendation (adopted): declare `"boto3>=1.35,<2"` in
`apps/seller-api/pyproject.toml`** — verbatim mirror of
`apps/buyer-api/pyproject.toml` and (post-Plan-27-S0)
`packages/shared-python/pyproject.toml` — by the **coder** (in-manifest
file), with the root `uv.lock` regeneration landed by the
**coordinator as principal-S0**, not by the coder (§3 box; Plan 27
§7 precedent). Expected lock delta: only the `seller-api → boto3`
edge; resolved `boto3`/`botocore` stays 1.44.23. Any version bump
during regen is stop-and-report.

Rejected: relying on the transitive edge via `shared-python`.
Verified facts: the deps gate would **pass** either way (no import
contract forbids `seller_api → boto3`; only `seller_api → buyer_api`
is forbidden) — so the gate cannot catch the reliance. But an
undeclared direct use breaks silently if `shared-python` ever drops
its dep, and violates the Plan 27 gate's stated principle (the
declared dep exists so the module uses the real surface honestly).
Pre-S0, the slice branch's root env already resolves `boto3` via
shared/buyer, so coder tests run offline; the deps gate is final only
on the integrated branch (§4 precondition).

### D6 — Default identity: sim-data path byte-identical, zero test restates

- The resolved source defaults to the sim-data source reading the
  module globals `CATALOG`/`COUPON_DB` **per call** (never a snapshot
  copy captured at construction): `tests/test_seller_hardening.py`'s
  `monkeypatch.setitem` on `COUPON_DB` and `CATALOG["fone-xyz"]`
  mutations must remain visible to already-built apps — they are,
  under per-call global reads, exactly as today.
- Helper signatures gain an optional source parameter defaulting to
  the legacy behavior (`source=None` ⇒ sim-data globals); the legacy
  4-argument `_select_best_coupon(store, subtotal, cart, first)` call
  shape and its spy-compatibility are preserved on the sim-data path
  (the applicable builder keeps the legacy call when the resolved
  source is sim-data, and passes the source explicitly only on the
  dynamo path). Direct-call tests (hardening's `_select_best_coupon`
  rows) keep working with no restate.
- `features/steps/seller_steps.py` builds the default app ⇒ frozen
  ACC-025…030/063/064 exercise sim-data; **no `.feature` delta, no
  binding edit** (D7). Existing seller tests pass **unweakened** —
  composition assertions included, zero restates (the brief permitted
  restating composition-type assertions with cause; this design needs
  none, which is stronger).

### D7 — Acceptance shape (binary) and frozen-suite statement

**Frozen acceptance:** ACC-025…030/063/064 semantics (Plan 18
§2.1–2.6, D3) are the contract; this slice changes only the data
source behind them. **No `features/**` delta is proposed or
permitted.** QA's verdict is on §4 clean-context (ADR 0005 item 3:
model-written tests supplement, never replace, the frozen bindings +
§4 commands).

**New offline tests** (`apps/seller-api/tests/test_dynamo_catalog.py`,
fake low-level client seeded with native-shaped items built from
sim-data records — `Decimal(str(x))` numerics, `category` key omitted
for the 3 `None` coupons, mirroring Plan 25 D2; fake serves scan pages
in storage order to prove adapter sorting):

1. **Backend resolution:** param `dynamo` + injected fake ⇒ dynamo
   served; env `SELLER_CATALOG_BACKEND=dynamo` (+ injected fake) ⇒
   dynamo served; env/param `simdata`/unset ⇒ legacy outputs (insertion
   order, ACC-029 `PRIMEIRA30` tie) with the fake never injected;
   unknown value (param and env) ⇒ `ValueError` at `create_app`;
   client injected without `dynamo` backend ⇒ `ValueError`.
2. **Wire pins:** `get_item` kwargs (`TableName` default
   `product-catalog`, `Key={"product_id": …}`, `ConsistentRead is True`);
   `scan` kwargs (`TableName` default `coupons`); custom table names
   via param and via env reach the fake (param overrides env);
   two-page scan (fake `LastEvaluatedKey`) ⇒ all 10 coupons returned.
3. **Aggregator (dynamo):** all-coupons list in ascending code order;
   product-store filter (sorted subset); unknown product ⇒ paid 200
   `{"coupons": []}` with settle called; `limit=1` ⇒ `["BLACK20"]`
   (sorted-path pin, D3).
4. **Applicable (dynamo):** ACC-029-shaped cart ⇒ `ELETRO10` / 180.00 /
   `[]` (D3 divergence pin); no-first-purchase `fone-xyz` ⇒ `ELETRO10` /
   180.00; hardware-only ⇒ `null` / 1000.00; empty cart ⇒ `null` / 0.0;
   mixed-category cart blocks category coupon; unknown product ⇒ 422,
   verify called once, settle never called.
5. **Shipping (dynamo-fed subtotal):** libre `01310-000` + `fone-xyz` ⇒
   8.25 both methods (eta 7/2); mara `fone-abc` at exactly 150.00 ⇒
   0.00; mara below threshold ⇒ 20.00; unknown product / unknown
   postal ⇒ 422 without settlement. Constants come from sim-data/
   in-code on this path too (D2) — identical money rows to
   `test_resources.py`.
6. **Gate order:** unpaid dynamo request ⇒ 402 and **zero** client
   calls (no `get_item`/`scan` recorded); forged-proof (fake
   facilitator invalid) ⇒ 402, zero client calls.
7. **Normalization units:** `get_product` returns `float` `price_brl`
   (isinstance pin — kills a missing-`float()` mutant);
   category-less coupon item ⇒ `category is None` and category-free
   eligibility works (covered end-to-end via `PRIMEIRA30` rows).
8. **Import isolation (Plan 27 N3 spirit):** subprocess (clean env, no
   AWS vars): import `seller_api.main`, build a dynamo app over a fake,
   exercise one read ⇒ `'boto3' not in sys.modules` and
   `'botocore' not in sys.modules` (in-process checks are polluted by
   sibling imports — subprocess pinned, buyer-hardening precedent).

Model-written tests supplement this spec; they are not a substitute
for §4's commands.

## 3. File manifest (exact coder file list)

Create:

| Path | Content |
|---|---|
| `apps/seller-api/tests/test_dynamo_catalog.py` | D7 fake client + dynamo-path tests (imports `FakeFacilitator` from the existing `conftest`, per `test_resources.py` precedent; `conftest.py` itself unchanged). |

Modify:

| Path | Change |
|---|---|
| `apps/seller-api/src/seller_api/main.py` | D1–D4+D6 seam: `DynamoClient`/`CatalogSource` protocols, `DynamoCatalogSource` (lazy `boto3`, GetItem/Scan+pagination, normalization, code-sorted `list_coupons`), sim-data source (per-call globals), optional source params on resource helpers/builders, `create_app` params + resolution + fail-fast. Payment gate helpers untouched. |
| `apps/seller-api/pyproject.toml` | Add `"boto3>=1.35,<2"` to `dependencies` (only change; D5). |

Generated/untracked, not part of the diff: none new (test gate
artifacts under `scripts/gates/artifacts/` are gate output).

> **Coordinator (principal) S0 action items — NOT coder scope:**
> (1) **Lock:** after the coder's pyproject edit, regenerate root
> `uv.lock` (`uv lock`), verify `uv lock --check` + root-env sync,
> record resolved `boto3`/`botocore` (expected 1.44.23, edge-only
> delta; any bump = stop-and-report), land on `main`, merge into
> `slice/seller-dynamo` before the final architect/QA gate (§4).
> (2) **Operator envs:** append `SELLER_CATALOG_BACKEND=`,
> `DYNAMODB_PRODUCT_CATALOG_TABLE=`, `DYNAMODB_COUPONS_TABLE=` to
> `.env.example` (root config — coordinator-owned; coder forbidden).
> (3) **Mutation collection verify-only:** confirm at integration
> whether the mutmut runner collects `apps/seller-api/tests/`
> (Plan 18 §9–10 needed a root mirror historically). If it does not,
> the coordinator lands a root mirror of the new test file
> (`tests/test_dynamo_catalog_hardening.py`, distinct basename per
> Plan 27 loop-2 precedent; content-identical except fixture wiring)
> before the final mutation gate. `rm -rf mutants/` before evidence
> runs (Plan 20/27 stale-cache lesson). No root `pyproject.toml` edit
> is needed or permitted in-slice either way (directory symlinks
> already cover `src/seller_api`).

Forbidden (coder diff): `packages/**` (sim-data/shared read-only),
`apps/buyer-api/**`, `apps/web/**`, `infra/**` (seed shapes consumed,
never edited), `features/**`, `scripts/gates/**`, root
`pyproject.toml`/`uv.lock`/`.env.example`, root `tests/**`, `.kilo/**`,
`AGENTS.md`, `kilo.json`. Any perceived need outside the manifest
stops the slice for a gate decision — never a silent edit.

## 4. Acceptance / verification (binary exit)

All commands verbatim from repo root; QA re-runs the same set
clean-context (divergence = loop back to the coder):

```bash
uv run pytest apps/seller-api/tests/test_dynamo_catalog.py -q   # D7 new tests, offline, no AWS
uv run pytest apps/seller-api/tests/ tests/test_seller_hardening.py -q  # existing seller suite + root hardening, unweakened
./scripts/gates/test.sh        # PASS (behavior + coverage artifacts)
./scripts/gates/deps.sh        # PASS on the integrated branch (S0 lock merged, §3 box)
rm -rf mutants/ && ./scripts/gates/mutation.sh   # seller_api scope: survived=0 unchecked=0 (grep mutation.txt for seller_api lines; repo-wide pre-existing unchecked=110 in shared_python.in_memory_ledger is baseline, Plan 18 §10)
./scripts/gates/complexity.sh  # no seller_api function at/over CRAP 10 (repo-wide pre-existing fails are baseline)
./scripts/gates/check.sh       # no new failures vs pre-slice baseline recorded at slice start (expected-scoped PASS, Plan 18 §10)
```

Plus QA PASS on diff + raw gate output (clean context, Plan 15).
**Integration precondition (§3 S0 box):** deps/mutation finality
requires the coordinator lock regen merged; pre-S0 runs rely on the
root env's shared/buyer-resolved `boto3` and prove the coder diff
offline only. Loop-back per Plan 15: 2 failed loops for the same
cause → stop and escalate to the human; thresholds are never
renegotiated inside a loop. Backend-selection branches (D1) and the
normalization/pagination branches (D2) must be mutant-killable by the
D7 tests — a survivor claimed equivalent goes through documented
adjudication, never a silent threshold edit.

## 5. Out of scope and deferred wiring (explicit)

1. **Deployment wiring:** real `boto3.client("dynamodb")` composition
   at a deployable entrypoint, region/credential provisioning, CDK
   env injection (Plan 25 §5 wiring). This slice proves the seam
   offline only; a deployed-table smoke is operator territory.
2. **Shipping/postal data migration:** no table exists for postal
   distances or shipping constants (§1); migrating them needs its own
   infra spec. Both backends keep them in-code/sim-data (D2).
3. **Buyer/web consumption** of the tables, `user-settings` reads,
   sessions, GSIs/streams/TTL: untouched, unmandated.
4. **Write paths:** the seller never writes these tables; seeding
   stays Plan 25 D4 (operator-run write mode).
5. **Coupon sequence attribute** to erase the D3 ordering divergence:
   an infra/seed change; rejected here (D3).
6. **Caching / read-through optimization** of repeated `get_item`
   calls within one request (e.g. category re-reads): accepted cost
   at current scale (104 products, 10 coupons); revisit only on
   measured need.
7. Any `.feature` text/binding change, sim-data schema change
   (e.g. `valid_until` in tables — the presentation constant stays
   in-code, Plan 18 §2.6/D3-note).

## 6. Risks

- **R1 — Tie-break/order divergence (accepted, D3):** dynamo-path
  `best_coupon`/`rules_applied` and aggregator order differ from
  sim-data at equal discounts (money identical in the pinned rows).
  Deterministic and test-pinned; a future reader must not "fix" it by
  sorting the sim-data path.
- **R2 — Scan cost growth:** every paid applicable/aggregator request
  performs a full-table `Scan` (10 items today). Correct at seed
  scale; revisit trigger is coupon-table growth (pagination loop
  already bounds correctness, not cost).
- **R3 — Delete-between-reads race (applicable category check):** a
  product deleted between the subtotal `get_item` and the category
  `get_item` surfaces as a post-verify 500 (proof already
  replay-recorded, settle never reached — fail-closed, no resource,
  no charge). Legacy direct-index semantics had no reachable analogue
  (static in-process dict). Accepted; no retry/defensive branch
  (extra branches = mutant surface without a pinned contract).
- **R4 — Outage visibility vs availability:** dynamo service errors
  propagate as 500s (never silent sim-data fallback, never 422
  conflation). Deliberate: fallback would hide misconfiguration and
  diverge sources mid-incident. Deploy smoke (§5.1) is the mitigation.
- **R5 — Transitive-`boto3` fragility if Q3 is rejected:** the deps
  gate cannot catch an undeclared direct use (no contract names
  `boto3`); a future `shared-python` dep drop breaks dynamo mode
  silently until exercised. D5's declaration removes the hazard.
- **R6 — Float round-trip:** adapter `float(Decimal)` over
  Plan 25's 2-decimal strings reproduces the exact floats legacy math
  consumed from sim-data; no new hazard class (legacy boundaries
  already `round(…, 2)` — D2).
- **R7 — Import-time fail-fast via module-level `app`:** a garbage
  `SELLER_CATALOG_BACKEND` in a prod/test env raises at import of
  `seller_api.main` (through `app = create_app()`). Intended
  (fail-fast over serving wrong source); tests pin env changes via
  `monkeypatch` around `create_app`, never relying on import order.
- **R8 — Mutation-collector uncertainty:** whether mutmut's runner
  collects `apps/seller-api/tests/` was historically false (Plan 18
  §9). §3 S0(3) verifies at integration; if needed, the coordinator
  root mirror lands before the final gate — the coder does not edit
  root tests to chase it.

## 7. Open questions for the human gate

Recommendation first on each; approving the spec = approving D1–D7 as
written (human freeze act, ADR 0005 item 3).

- **Q1 — Config names and defaults (D1).** Backend env
  `SELLER_CATALOG_BACKEND` ∈ {`simdata`, `dynamo`}, default `simdata`;
  table envs `DYNAMODB_PRODUCT_CATALOG_TABLE` /
  `DYNAMODB_COUPONS_TABLE` defaulting to `product-catalog` / `coupons`
  (`.env.example` precedent; Plan 25 D4's seed-script names
  `PRODUCT_CATALOG_TABLE`/`COUPONS_TABLE` deliberately not reused —
  identical defaults make the divergence inert when unset).
  *Recommend: approve as written.* Alternative: adopt Plan 25's names
  verbatim for one vocabulary across infra + app.
- **Q2 — Dynamo-path ordering rule (D3).** `coupon_code` ascending,
  applied adapter-side; sim-data keeps insertion order untouched; the
  ACC-029-shaped tie therefore diverges (`ELETRO10` vs `PRIMEIRA30`,
  same 180.00) on the dynamo path only, deterministically pinned.
  *Recommend: approve.* Alternative: none available without a seed
  schema change (sequence attribute) — infra territory, new spec.
- **Q3 — `boto3` declaration direction (D5).** Coder declares
  `"boto3>=1.35,<2"` in `apps/seller-api/pyproject.toml` (in-manifest);
  coordinator-S0 regenerates root `uv.lock` (edge-only expected,
  1.44.23). *Recommend: approve.* Alternative: rely on the transitive
  edge via `shared-python` (deps gate passes either way; rejected per
  R5 — silent-break hazard the gate cannot see).
- **Q4 — Fail-fast strictness (D1).** Unknown backend value ⇒
  `ValueError` at `create_app` (never per-request, never fallback);
  `dynamo_client` injected without `dynamo` backend ⇒ `ValueError`;
  empty env ⇒ default. *Recommend: approve as written.* Alternative:
  fall back to `simdata` on unknown values (rejected: a typo'd deploy
  env must fail loud, not silently serve seed data).
