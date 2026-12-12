# 37 — DynamoDB dialect fix: faithful resource/Table adoption (working spec)

> **Status: APPROVED at re-gate #2 2026-12-12 (RQ5/RQ6 as
> recommended, §10) — G6 guard frozen atop re-gate #1. Coder resumes
> G6 implementation.** Loop 1/2 (cause: Local arithmetic
> ConditionExpression) closed by amendment + probes + this re-gate.
> §10). Loop 1/2, NEW cause: Local arithmetic ConditionExpression**
> (coder faithfully STOPPED per §2 pin; evidence §0.5). Round 2
> approved RQ1–RQ4 as recommended 2026-12-12 (§10 record) and stands
> except the reserve guard + §2 diff-pin, superseded by §1 D5/§2
> pending RQ5/RQ6. Coder resumes only after re-gate #2 is recorded.
> Authority: AGENTS.md, ADR 0005 (pinned gates, frozen human acceptance,
> author ≠ reviewer), ADR 0001 (oracle sole price truth — untouched),
> Plan 05 §C.6 (`Ledger`, both implementations), Plan 15 (roles/loops),
> Plan 19 §2 (path-disjoint parallel slices; **one human gate at a
> time** — a parallel seller-dynamo session exists, coordinator
> marshals), Plan 20 (ledger semantics), Plan 25 D2 (seed `Number`
> shapes), Plan 27 §4/§6 (injected **low-level** client decision;
> byte-identical mirror pair; N1 pins; N3 import pin), Plan 32
> (buyer `_resolve_ledger`/`_dynamo_client_for`, precedence D2, import
> pins D6), Plan 34-on-PR-#26 (`origin/slice/seller-dynamo` @ `13d6e52`,
> in review — read via `git show`, never merged/checked out here),
> Plan 36-on-PR-#25 (`origin/slice/local-stack`, in review — D4 shim,
> D7 env; same read-only rule).
> Provenance: `gauntlet_specifier`, 2026-12-12; loop 1/2 (cause: gate
> deviation, original C-draft loop 0); branch
> `slice/dynamo-dialect-fix` at base `main @ 65aa699` (verified: HEAD,
> clean tree; no partial Plan 37 existed). Seller Dynamo code does
> **not** exist on this base (§0) — see the sequencing constraint (§8).
>
> **Frozen-acceptance statement:** this spec proposes **no**
> `features/**` delta (Q5). The Dynamo legs of ACC-015…ACC-019
> (`features/004-spend_cap.feature:21,28,35,42,49`, landed Plan 27) and
> the seller legs ACC-025…030/063/064 (Plan 34) are **non-regression
> targets only**: observable behavior is byte-identical (§4), only the
> client dialect at the production factories changes. QA's verdict is
> on §9 of this spec, clean-context (diff + raw gate output + this spec
> only, ADR 0005 item 4).

**Goal.** Fix the verified dialect mismatch that makes every production
DynamoDB path fail before any network call: `DynamoLedger` (and, on
PR #26, `DynamoCatalogSource`) speak **plain** values, while the
production factories hand them a **low-level** `boto3.client("dynamodb")`
expecting AttributeValue dicts. **Adopt design A faithfully**: put
`DynamoLedger` on a boto3 resource `Table` (production factory builds
`boto3.resource(...).Table(table_name)`; `TableName` disappears from
the shared protocol, §1–§2), prove the Table boundary with committed
plain-surface tests **and** a mandatory recorded DynamoDB-Local
lifecycle (boto3's internal serializer is otherwise unproven, §6) —
so the Plan 36 `infra/local/` shim adapter becomes removable in a
**later** slice (`infra/local/**` is forbidden here, §7). The human
gate chose A over the specifier's C recommendation, overturning the
Plan 27 §4 low-level-client decision as a gate act (§10 record).

## 0. Verified inventory (2026-12-12, this worktree + `git show` of PR branches)

### 0.1 Buyer/shared bug (base `main @ 65aa699`)

| Source | Verified fact |
|---|---|
| `packages/shared-python/src/shared_python/dynamo_ledger.py:25-37` | `DynamoClient` Protocol is the **plain** surface: `get_item(*, TableName, Key: dict, ConsistentRead)`, `update_item(*, TableName, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None, ExpressionAttributeValues=None, ReturnValues=None)`. |
| `dynamo_ledger.py:46-55,65-80,87-102,146-157` | Plain sends: `Key={"pk": f"TASK#{task_id}", "sk": "LEDGER"}`; `:cap` values are bare `Decimal` (`Decimal(str(cap_usdc))`, `:75`); `:empty` is `{}` (`:77`); names/conditions plain. Reads index plain `Item`/`Attributes` (`:55,113`; `_remaining_from_item :58-59`). |
| `apps/buyer-api/src/buyer_api/main.py:196-206` | `_dynamo_client_for` returns raw `boto3.client("dynamodb", region_name=AWS_REGION or None, endpoint_url=DYNAMODB_ENDPOINT_URL or None)` — the **low-level** client (AttributeValue dicts in/out). `_resolve_ledger :209-224` hands it straight to `DynamoLedger(client, table_name)` (`:221-224`); injected `dynamo_client=` wins verbatim (`:198-199`, Plan 32 D2). |
| Specifier probe (re-run 2026-12-12, `uv run python`, dummy creds/region, no network reached) | `DynamoLedger(real_client).set_cap("task-1", 10.0)` → **`ParamValidationError`**: `Key.pk/sk: value TASK#task-1/LEDGER type str, valid dict`; `ExpressionAttributeValues.:cap/:zero: Decimal, valid dict`. Exactly the principal-verified bug. First production `set_cap` in `/chat` (`main.py:260`) fails identically. |
| Masking fakes | `packages/shared-python/tests/test_dynamo_ledger.py:60` + `tests/test_dynamo_ledger_hardening.py:60` (`FakeDynamoClient` plain surface; pair verified **byte-identical** by `diff` this session, Plan 27 §6) and the verbatim copy in `apps/buyer-api/tests/test_ledger_composition.py:72` (PR #22) all accept plain kwargs — the pre-fix production path was never exercised. |
| PR #25 shim (read-only evidence) | `origin/slice/local-stack:infra/local/buyer_app.py` `LocalDynamoClientAdapter` hand-rolls `_to_wire`/`_from_wire` and injects itself via `dynamo_client=` — proof the seam works; proof also that the proper home is `packages/**` (shim now exists only because the factory path is broken). Plan 36 D4/D7 document it; removal is a later slice (§7). |

### 0.2 Seller audit (PR #26 @ `13d6e52`, `git show origin/slice/seller-dynamo:` — **not** on base `main`)

Base check this session: `grep DynamoCatalogSource apps/seller-api/src/seller_api/main.py`
→ absent on `main @ 65aa699`. All line numbers below are on the PR
branch file `apps/seller-api/src/seller_api/main.py` as read via
`git show`; sibling evidence: `docs/plans/34-seller-dynamo.md` on that
branch (Plan 34 D2/D4), tests
`apps/seller-api/tests/test_dynamo_catalog.py` (`FakeDynamoClient`
plain, `:103-149`) and root mirror `tests/test_dynamo_catalog_hardening.py`
(same plain fake — it lives at repo-root `tests/`, **not** under
`apps/seller-api/tests/`).

| Path (PR #26 lines) | Marshaling evidence | Verdict |
|---|---|---|
| `DynamoClient` Protocol `:122-132` | Plain `get_item(*, TableName, Key, ConsistentRead)` + `scan(*, TableName, ConsistentRead, ExclusiveStartKey=None)` — same plain contract as buyer `DynamoClient`. | Same defect class (contract sound; factory violates it). |
| Factory `_dynamo_client()` `:175-180` | Lazily `boto3.client("dynamodb")` raw — **no** `region_name`, **no** `endpoint_url` (buyer factory at base `main.py:202-206` passes both from env). Boto3's default chain may still resolve a region from env/profile, but `DYNAMODB_ENDPOINT_URL` is not a boto3-standard env var — a DynamoDB-Local endpoint is unobtainable on this path. | **BROKEN** — returns wrong-dialect client; plus construction gap (endpoint), §1 D5. |
| `get_product` `:182-198` | Request: `Key={"product_id": product_id}` plain (`:185`), `ConsistentRead=True`. Specifier probe with a real client: `get_item(...Key={"product_id":"fone-xyz"})` → **`ParamValidationError`** (`Key.product_id str, valid dict`), pre-network. Response side (if request ever passed): `item["name"]`/`item["stores"]` would be `{"S":…}`/`{"L":…}` dicts leaking into helpers expecting `str`/`list[str]`; `float(item["price_brl"])` (`:194`) on `{"N":"4500.00"}` → `TypeError` (probe). | **BROKEN** (request + response). |
| `list_coupons` scan loop `:200-224` | First request is valid-shaped (only `TableName`+`ConsistentRead`, `:204-207`; probe passed validation and reached signing). Response reads break immediately: `entry["coupon_code"]` (`:216`) is a dict used as sort/dict key, `float(item["discount_pct"])` (`:219`) → `TypeError` on `{"N":…}`, `item["first_purchase_only"]` (`:220`) dict instead of `bool`. Pagination: `LastEvaluatedKey` plain pass-back as `ExclusiveStartKey` (`:208-212`) → probe: **`ParamValidationError`** (`ExclusiveStartKey.coupon_code str, valid dict`) on page 2. | **BROKEN** (response + page-2 request; page-1 request alone is valid-shaped). |
| Normalization site `:191-198,217-223` | Single `Decimal→float` site expects plain `Decimal` (`float(item["price_brl"])`, `float(item["discount_pct"])`, `float(item["min_total_brl"])`) — correct **iff** a plain surface is restored below it (resource `Table` deserializes to exactly that, probe 6). Seeded wire is `{N: toFixed(2)}` (`infra/src/seed/mapping.ts:21-23,33-49`). | Sound design; broken only by the missing Table layer (phase ii, §1 D4). |

**Expected verdict confirmed: BROKEN on all three paths.** No
safe-by-design reading survives the probes. Seller already imports
`shared_python.oracle` (PR #26 `main.py:39`, direction-clean) and PR #26
declared `boto3>=1.35,<2` in `apps/seller-api/pyproject.toml` — the
resource construction needs no new dependency edge and no seller
pyproject change (RQ2).

### 0.3 Serializer / Stubber evidence (specifier probes, re-run 2026-12-12 via `uv run python`)

1. **TypeSerializer roundtrip:** `Decimal("0.1")→{N:"0.1"}`, `{}→{M:{}}`,
   `{"a":Decimal("1.5")}→{M:{a:{N:"1.5"}}}`, nested reservations map and
   `Decimal("4500.00")→{N:"4500.00"}→Decimal("4500.00")`, `True→{BOOL:True}`,
   `list[str]→{L:[{S:…}]}` — all exact. **Float → `TypeError`**
   ("Float types are not supported. Use Decimal types instead") —
   the Plan 27 §4 protection (no silent float serialization) now sits
   inside boto3's resource serializer (proven by Local run, D3).
2. **Import cost:** in a fresh interpreter `'boto3' in sys.modules` is
   `False` before, `True` after `from boto3.dynamodb.types import
   TypeSerializer` — any top-level import of the serializer module
   breaks pin N3 (`test_dynamo_ledger.py:1180` asserts `'boto3' not in
   sys.modules` after import+exercise of `DynamoLedger` over a plain
   fake; `'botocore' in sys.modules` at `:1182`). Lazy import inside
   the existing `ClientError` import `:20`). Under amended design A
   our code imports no serializer at all — N3 stands as written.
3. **Stubber, low-level client:** hooks `before-parameter-build`;
   `expected_params` are compared **as passed to the client method**,
   pre-serialization/validation. Probe: plain `DynamoLedger.set_cap`
   against wire `expected_params` → `StubAssertionError` showing the
   received plain `Decimal`/str kwargs (loud failure); the same call
   hand-sent in AttributeValue shape → matched OK. **Stubber is strong
   for design C/B** (wire shapes pinned at the exact boundary).
4. **Stubber, resource client (design A probe):** `Table.update_item`
   with a plain `float` EAV reached the Stubber hook **as plain**
   (`received {':cap': 10.0}`) — matching plain `expected_params`
   passes and boto3's internal serializer is never exercised at the
   stub point. **Stubber-only is weak for design A**; DynamoDB-Local
   would be mandatory there. (Spec/test implication recorded in D1.)
5. **Error type:** resource/low-level `ClientError` preserves
   `exc.response["Error"]["Code"]` (Plan 27 §4 mechanism,
   `dynamo_ledger.py:62-63`).
6. **Resource probes (added 2026-12-12 amendment, `uv run python`):**
   (a) `Table.update_item` against a Stubber-staged
   `ConditionalCheckFailedException` on the underlying client surfaces
   a genuine `botocore.exceptions.ClientError` with
   `exc.response["Error"]["Code"] == "ConditionalCheckFailedException"`
   — `_is_conditional_failure` works unchanged under A (coder
   re-verifies as first task, §6); (b) Stubber on `table.meta.client`
   sees **plain** Table-boundary params (`get_item` expected
   `Key={"pk":"TASK#t",…}` plain matched) while the Wire-shaped
   `service_response` is deserialized by the resource layer to plain
   `Decimal`/`dict` returns; (c) `Table.scan(ExclusiveStartKey=
   {"coupon_code":"A20"})` plain-boundary matched, `Items` returned
   plain (`Decimal`, `bool`, `str`), absent `LastEvaluatedKey`
   stays absent. **Under A the resource layer is the marshaler;
   our code contains no conversion code.**

### 0.4 Baseline (re-verify at coder start, do not trust blindly)

Plan 32 exit record (`docs/plans/32-dynamo-consumption.md`), §12: test
PASS, deps PASS, duplication PASS thin (88 lines, 0.79% vs 0.8%
threshold), mutation PASS `0/0`, lint FAIL pre-existing, complexity
FAIL `benchmarks/`-only. The coder records fresh baseline counts
before editing; exit is **no-new-vs-baseline** (§9). Environment:
Docker 29.9.2 available this session; `amazon/dynamodb-local:2.6.1`
image present (Plan 36 D2 pin); no AWS creds/network in any test.
`packages/shared-python` already declares `boto3>=1.35,<2` (Plan 27
S0) — **no dep change in this slice**.

### 0.5 Local arithmetic-condition failure (round 3, coder evidence + specifier probe)

Coder (verbatim, trusted): *"production-faithful-A code done, scoped
242 passed. Mandatory DynamoDB-Local via _resolve_ledger: set_cap(10.0)
remaining=10.0 OK; first reserve -> ClientError ValidationException
"Invalid ConditionExpression: Syntax error; token: '+', near:
spent_usdc + reserved_usdc". Isolation: no-arithmetic condition OK;
pinned arithmetic FAIL."* Root: Plan 27 §3 reserve condition
`attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid)
AND spent_usdc + reserved_usdc + :amt <= cap_usdc` — DynamoDB
**ConditionExpression has no attribute arithmetic** (SET
UpdateExpression does); the defect is dialect-independent (A/B/C all
inherit it) and fakes mask it by Python evaluation. Settle condition
(exists+equality) is valid. Specifier re-probe 2026-12-12 (one
ephemeral `amazon/dynamodb-local:2.6.1`, raw client, verbatim):
old condition → `ValidationException | Invalid ConditionExpression:
Syntax error; token: "+", near: "spent_usdc + reserved_usdc"`;
chained/if_not_exists arithmetic in SET also rejected (`token: "-",
near: ") - if_not_exists"` / `"spent_usdc - reserved_usdc"` — single
binary op only); missing-attribute SET arithmetic →
`ValidationException | The provided expression refers to an attribute
that does not exist`; missing-attribute comparison in a condition →
`ConditionalCheckFailedException`. The guard adjudicated at that
probe (G1-final, since superseded by G6 per principal bounce below)
was probed end-to-end green on the same Local (create,
reserve-ok/insufficient, settle-failure/success, re-cap recompute,
negative + zero reserve, legacy heal — all verbatim in session log).
**Round-3-bounce extension (2026-12-12, principal finding + specifier
interleaving probe):** G1-final assign-from-live has a structural
window (§1 D5). G6 OCC expressions probed with **sequential
interleavings simulating races** (raw client, Local): (a) reserve(10)
before `set_cap(6)` passes legally vs old cap; `set_cap(6)` first →
remaining −1, reserve(10) → `ConditionalCheckFailedException`;
reserve interleaved between OCC get/update → OCC conditional-fails,
retries, lands remaining −4 ✓. (b) reserve before birth →
conditional-fail; OCC create race → first create lands, second
conditional-fails on `attribute_not_exists(cap_usdc)`, retry lands ✓.
ACC-018 shape: reserve(10) OK (remaining 0), second → conditional-fail.
Negative −5/settle-fail/zero ✓. Legacy: pre-heal reserve
conditional-fail, OCC heal writes remaining 7.0, post-heal reserve OK.

## 1. Decision D1 — dialect home: **A faithful. `DynamoLedger` on a resource `Table`** (RQ1)

**Gate-mandated:** the human chose A ("DynamoLedger on boto3 resource
Table; overturns Plan 27 §4; DynamoDB-Local evidence mandatory; seller
Table rewrite") over this specifier's C recommendation. Within A, the
recommendation-first sub-choices are pinned below; RQ1 (§10) lets the
human override toward the labeled A-subvariant (resource-backed facade)
if the faithful-Table churn proves unwanted at re-gate.

**Pinned signature:** `DynamoLedger.__init__(self, table)` — the
constructor takes **only** a Table-like object. The `table_name`
parameter is **removed** (a resource `Table` already carries its bound
name; boto3 `Table.name`). The factory owns table-name-from-env exactly
as today: buyer `_resolve_ledger` computes
`env.get("DYNAMODB_TASK_LEDGER_TABLE") or "task-ledger"`
(`main.py:220`) and the factory builds that named `Table` (§5). The
Plan 27 N2 default-name pin therefore moves: shared tests pin the fake
Table's bound name; the `"task-ledger"` default literal is pinned at
the buyer factory legs (§6).

**New protocol (replaces `DynamoClient`, §2):** `DynamoTable` —
`get_item(*, Key, ConsistentRead)`,
`update_item(*, Key, UpdateExpression, ConditionExpression=None,
ExpressionAttributeNames=None, ExpressionAttributeValues=None,
ReturnValues=None)`. **`TableName` is gone from every call, pin, and
fake.** A real `boto3.resource(...).Table(...)` satisfies it
structurally (probe 6).

**`DynamoLedger` body diff is pinned minimal** (§2 per-method):
drop `TableName=` kwargs and replace `_client`/`_table_name` with the
single `_table`; **everything else byte-identical** — update
expressions, conditions, `Decimal(str(x))` sites, retry bounds,
classification, return arithmetic. This is the honest cost accounting
vs the C-draft: expressions/conditions/Decimal are *not* restated, but
every recorded-kwargs pin loses `TableName`, every fake becomes a
Table fake (no `TableName` dispatch key), and the ctor call sites
change. C (adapter) and B (ledger marshals) are recorded as
gate-rejected alternatives (§10 Q1 outcome); the Plan 27 §4
low-level-client rationale (`:273-278`) is superseded by this gate act
— recorded as a human decision, not an ADR 0005 threshold relaxation
(§10 risks).

### D2 — Buyer composition under A (RQ1/RQ4)

**Recommend:** `_dynamo_client_for(env, dynamo_client, table_name)`
returns a resource `Table`; lazy
`boto3.resource("dynamodb", region_name=env AWS_REGION or None,
endpoint_url=env DYNAMODB_ENDPOINT_URL or None)` on the dynamo branch
only (§5 code shape). This widens the draft guard by **one call-site
line**: `_resolve_ledger` gains the `table_name` argument at its single
`_dynamo_client_for(...)` call (`main.py:221`) and drops the
`table_name` argument to `DynamoLedger(...)` (`:224`) — flagged
explicitly for RQ4. The injected seam keeps the parameter name
`dynamo_client=` (Plan 32 D2 stability) but its **contract becomes
Table-surface**: injected plain fakes in `test_ledger_composition.py`
legs (c)/(d)/(f)/(i) restate to a Table fake (§6 — honestly: those
legs were byte-identical under C, restate under A; (d)'s observable
becomes the bound Table name / factory-constructed Table). Explicit
`ledger=` precedence (Plan 32 D2) unchanged. Import pins unchanged:
no `boto3`/`dynamo_ledger` at `buyer_api.main` import or on the default
path (subprocess pins `test_ledger_composition.py:525-566` byte-stable);
all AWS surface stays lazy on the dynamo branch.

### D3 — Evidence under A (RQ3)

**Recommend:** committed Table-boundary tests (plain `Table` surface,
Stubber on `table.meta.client` pinning plain boundary params +
`ClientError` classification, §6) **plus mandatory recorded
DynamoDB-Local lifecycle** — because Stubber at
`before-parameter-build` sees plain params and **cannot** prove
boto3's internal serialization (probe 4: a `float` EAV would pass a
plain-matched stub). Precisely what is proven where: ledger logic +
expressions/conditions/Decimal-vs-plain at the `Table` call boundary
→ committed tests; `Decimal→{N}`, plain→AttributeValue wire,
service-side condition evaluation → **only** the Local run. The
`float→TypeError` serializer protection is now boto3-resource-internal;
ledger code never emits float (`Decimal(str(x))` unchanged), so the
Local run is the pin — stated, not implied. **Docker unavailable at
coder run = STOP/escalate (loop), never a Stubber-only PASS** (§9).
Committed docker-pytest is **rejected** (gate portability: `test.sh`
must stay offline/hermetic in any environment; a present-but-skipped
docker test would silently waive the mandatory proof). A
`skipif`-docker committed variant is recorded in RQ3 as an available
weaker alternative — recommendation: no.

### D4 — Seller phase (ii) under A: **recommend S1 faithful-A** (RQ2)

Options, honestly labeled:

- **S1 — faithful-A seller Table rewrite (RECOMMENDED).**
  `DynamoCatalogSource(product_table, coupons_table)` built from an
  injected resource-like (`dynamo_resource=` param replacing
  `dynamo_client` — a resource's `.Table(name)` is the natural
  two-table seam); `get_product` → `product_table.get_item(Key=
  {"product_id": …}, ConsistentRead=True)`; `list_coupons` →
  `coupons_table.scan(ConsistentRead=True, ExclusiveStartKey=<plain
  or omitted>)` with plain `Items`/`LastEvaluatedKey` (probe 6c).
  `_build_catalog_source`/`create_app` wiring changes; PR #26 tests
  restate wholesale to Table fakes. Scope = seller dynamo sections,
  **not** factory-only. Region/endpoint on the same construction
  lines: lazy `boto3.resource("dynamodb", region_name/os env…).Table(…)`
  ×2 (buyer-mirrored names, §5).
- **S2 — A-subvariant (NOT faithful-A Table-direct):** a
  resource-backed plain facade in `shared_python` dispatching
  `TableName→resource.Table(name)` and exposing the current plain
  protocol (`get_item`/`update_item`/`scan`); consumers unchanged;
  marshaling by boto3's resource serializer (no
  `TypeSerializer` in our code). Satisfies "resource underneath"
  with factory-lines-only seller scope — but the consumer-facing
  surface is not the Table API the human named. Labeled honestly:
  S2 is to A what an adapter is to B.
- **S3 — defer seller ownerless:** PR #26's production path stays
  broken-by-dialect with no owner; cost restated under A unchanged
  from the C-draft (§0.2 verdicts stand regardless of design).

**Which governs — Q1 label vs Q3 approval:** recommend **S1**, because
the Q1 label the human selected *explicitly includes* "seller Table
rewrite" — it is the more specific, A-aware expression of intent for
seller. Q3's factory-lines scope was approved under the C premise
(`DynamoWireAdapter` wrap) that the same gate rejected; an approval
whose premise was voided cannot govern the replacement design. Q3's
*durable* content (seller is in-scope; region/endpoint honoured;
post-PR-#26 sequencing) carries into S1; its *scope shape* does not.
RQ2 (§10) puts S1/S2/S3 back to the human with this reasoning — the
human may override to S2/S3 at re-gate.

### D5 — Reserve guard (round 3, RQ5): **G6 = G5 OCC `set_cap` + remaining-only** (supersedes G1-final)

**Adjudication (principal bounce):** G1-final's assign-from-live
recompute has an inherent derived-attribute **window**: between P1
(cap overwritten) and Prem, stored `remaining_usdc` is stale vs the
new cap (reserve(10) passes `13>=10` though true remaining is −1 —
observable divergence, ACC-016 class), and a brand-new item has no
`remaining_usdc` until Prem (reserve → conditional-fail → retries →
`(False, computed)`, outside §19's legal set). Birth `if_not_exists`
defaults fix (b) only; no ordering fixes (a) in that shape — the
window is structural (cap and remaining cannot recompute atomically
with grammar-valid single-op arithmetic). **G6 eliminates the window
by construction** and drops the sum attribute (OCC computes
`remaining` directly in Python): every write is a single conditional
update evaluated atomically against current stored state.
Pinned exact expressions (Local-interleaving-probed, §0.5 ext.;
`ReturnValues="ALL_NEW"` on **every** update below):

| Op | UpdateExpression (exact) | ConditionExpression (exact) | EAVs |
|---|---|---|---|
| `set_cap` (new item: no `cap_usdc` in consistent get) | `SET cap_usdc = :cap, spent_usdc = if_not_exists(spent_usdc, :zero), reserved_usdc = if_not_exists(reserved_usdc, :zero), reservations = if_not_exists(reservations, :empty), remaining_usdc = :remaining` | `attribute_not_exists(cap_usdc)` | `:cap`, `:zero`, `:empty`, `:remaining` |
| `set_cap` (existing item) | same SET as above | `cap_usdc = :oldcap AND spent_usdc = :oldspent AND reserved_usdc = :oldreserved` | above + `:oldcap`, `:oldspent`, `:oldreserved` (from the get) |
| `reserve` | `SET reserved_usdc = reserved_usdc + :amt, reservations.#tid = :amt, remaining_usdc = remaining_usdc - :amt` | `attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid) AND remaining_usdc >= :amt` | `:amt`; names `#tid` |
| `settle` success | `SET spent_usdc = spent_usdc + :amt, reserved_usdc = reserved_usdc - :amt REMOVE reservations.#tid` (**unchanged**) | `attribute_exists(reservations.#tid) AND reservations.#tid = :amt` (unchanged) | `:amt`; `#tid` |
| `settle` failure | `SET reserved_usdc = reserved_usdc - :amt, remaining_usdc = remaining_usdc + :amt REMOVE reservations.#tid` | same as success (unchanged) | `:amt`; `#tid` |

**`set_cap` algorithm (pinned; gate-visible change: `set_cap` is no
longer one unconditional update):** up to **3 attempts** (house bound,
mirroring reserve/settle): (1) consistent `get_item`; (2) compute in
Python `remaining_new = Decimal(str(cap)) − spent − reserved` (missing
totals default `Decimal(0)`); (3) single conditional update per table
branch above. `ConditionalCheckFailedException` (via existing
`_is_conditional_failure`) → re-read and retry. Exhausted (3
conditional failures) → `RuntimeError("set_cap contention")`
(mirroring settle's contention escape; `match="set_cap contention"`
pinned) — **never a silent or stale write**. Non-conditional errors
propagate. Return arithmetic everywhere stays **computed**
`cap-spent-reserved` (`_remaining_from_item`, unchanged code); stored
`remaining_usdc` is guard+invariant only, never the return source.
Psum/Prem and `spent_plus_reserved_usdc` are **deleted** (no sum attr
under G6).

**Invariant + race argument (byte-identical semantics, §4):**
`remaining_usdc = cap_usdc − spent_usdc − reserved_usdc` whenever a
completed `set_cap` has run. Base: the OCC update writes cap and
`remaining_new` (computed from the same get's totals) in **one**
conditional write — no window exists at any interleaving. Reserve:
reserved `+=amt`, remaining `−=amt` under `remaining >= :amt`.
Settle-success: spent/reserved net 0, remaining untouched ✓.
Settle-failure: reserved `−=amt`, remaining `+=amt` ✓. Race vs an
in-flight OCC `set_cap`: a reserve either (i) lands before the OCC
update — evaluated against the *old* cap/remaining, a legal
serialization (set_cap has not taken effect yet), and the OCC
condition then fails on changed totals → retry recomputes from live
state; or (ii) lands after — evaluated against the new state,
exactly the old arithmetic condition's verdict. This is precisely
the old condition's atomic semantics, re-expressed: the old guard
compared `spent+reserved+amt <= cap` atomically per write; G6
compares the maintained equivalent `remaining >= amt` atomically per
write, with `set_cap` never able to leave remaining stale. ACC-018
(two reserves, exactly one wins) intact: loser re-evaluates against
winner's decrement. Interleaving-probed on Local (§0.5 ext.):
overwrite-window (a) both orders + OCC-retry, birth (b) both races,
ACC-018 shape, negative/zero, legacy heal.

**Edges (probed or follows):** negative reserve −5: `remaining >= −5`
passes, SETs move remaining by −(−5) ✓. Zero reserve: `remaining >= 0`
gate ✓. Negative remaining after cap-lowering: OCC writes it
(Python-computed) ✓; reserve 0.0 then fails `0 >= neg` →
`(False, computed)` exactly as old condition ✓. Idempotent
re-reserve: `attribute_not_exists(reservations.#tid)` fails →
re-read path unchanged ✓.

**Legacy stance (pinned):** items lacking `remaining_usdc` (written
before this guard; real legacy items always carry cap/spent/reserved
from the old `set_cap`): direct reserve → missing-attribute comparison
is **false** → `ConditionalCheckFailedException` (§0.5) → ledger
retry returns `(False, computed-remaining)` — never corruption.
Heal = next `set_cap`: OCC get computes `remaining_new` from stored
totals (derived attr absence irrelevant) and the existing-branch
conditional update writes it (probed). Production is `set_cap`-first
per turn (`buyer main.py:260`); matrix always `set_cap`-first; no
working production data exists. Exotic partial item (cap present,
totals absent): existing-branch condition can never match →
`RuntimeError("set_cap contention")` after 3 attempts — pinned,
never silent wrong-state. Missing-attribute SET arithmetic is
unreachable: reserve/settle SETs run only under conditions requiring
the attributes (a completed OCC `set_cap` wrote them).

**Rejected:** G1-final(+birth `if_not_exists` defaults) — fixes (b)
birth but **not (a)** overwrite window (structural, §1 D5);
G2 split comparisons (`spent+amt<=cap AND
reserved+amt<=cap`) — counterexample: cap=10, spent=9, reserved=9
(remaining −8): both pass for amt=1 (9+1≤10 twice) → over-cap reserve
succeeds; also each side is itself arithmetic in a condition —
grammar-invalid anyway. G3 post-write check+rollback — non-atomic:
intermediate over-cap state is observable, rollback races retries and
breaks idempotency classification. G4 transact/extra items — same
grammar limit inside transactions; scope explosion for zero gain.

## 2. Table contract (exact; replaces `DynamoClient` in `dynamo_ledger.py`)

```python
from typing import Protocol

class DynamoTable(Protocol):
    def get_item(self, *, Key: dict, ConsistentRead: bool) -> dict: ...
    def update_item(
        self,
        *,
        Key: dict,
        UpdateExpression: str,
        ConditionExpression: str | None = None,
        ExpressionAttributeNames: dict | None = None,
        ExpressionAttributeValues: dict | None = None,
        ReturnValues: str | None = None,
    ) -> dict: ...
```

`TableName` is gone everywhere. `DynamoLedger.__init__(self, table:
DynamoTable)` stores only `_table` (typo-free `_table_name` state is
deleted with the parameter, D1).

**Per-method body diff (round-3 REPLACED pin; QA diff-checks this
character):** protocol/ctor/TableName changes as before, **plus**
expressions now change per D5 — this supersedes the round-2
"expressions byte-identical" pin and the Plan 27 §3 reserve condition
(grammar-invalid, §0.5; supersession recorded for RQ6).

| Method (current lines) | Change under A+D5 — nothing else moves |
|---|---|
| `_get_item` (`:49-55`) | Drop `TableName=self._table_name,`; `Key`/`ConsistentRead=True`/`response.get("Item")` identical. |
| `set_cap` (`:65-80`) | Drop `TableName=`; **becomes OCC: consistent get + Python-computed `:remaining` + single conditional update (D5 branches), ≤3 attempts, exhaust → `RuntimeError("set_cap contention")`**; P1 SET terms otherwise identical; `ReturnValues="ALL_NEW"` pinned on the update. |
| `reserve` (`:82-114`) | Drop `TableName=`; **condition becomes `remaining_usdc >= :amt` form and SET gains `remaining_usdc - :amt` term (D5)**; retry/re-read classification identical. |
| `_settle_update` (`:117-131`), `_key` (`:46-47`), `_remaining_from_item` (`:58-59`), `remaining` (`:171-175`) | **Unchanged** (no client/table kwargs; return arithmetic computed, never stored-attribute reads). |
| `settle` (`:133-169`) | Drop `TableName=`; success SET/condition **unchanged**; failure SET gains `remaining_usdc + :amt` term (D5); contention escape identical. |
| `_is_conditional_failure` (`:62-63`) | **Unchanged.** Verified (probe 6a): resource actions propagate the genuine client `ClientError` with identical `.response["Error"]["Code"]`; coder re-proves it as the first committed Stubber leg (§6) before relying on it. |

Response handling is unchanged in kind: resource deserializes
`Item`/`Attributes` to plain values (`Decimal` numbers, nested maps —
probe 6b), so `_remaining_from_item` arithmetic and `reserve`'s
`response["Attributes"]` indexing (`:113`) work verbatim. No
try/except is added anywhere; non-conditional `ClientError`s and
non-`ClientError` exceptions propagate exactly as today (Plan 27 N5).

## 3. Decimal rules (unchanged outcomes; serializer is now boto3-resource-internal)

- `DynamoLedger` inputs stay `Decimal(str(x))` (`dynamo_ledger.py:75,83`)
  — float money never reaches the resource layer from ledger code
  (boto3's serializer would `TypeError` on float, probe 1 — now an
  internal guarantee, proven on the Local run per D3, not by our code).
- Plain `Decimal` → `{N: str(d)}` via the resource serializer,
  preserving exponent (`Decimal("10.0")→"10.0"`); `{}` (`:empty`,
  `:77`) → `{M:{}}`; nested `reservations` map `tool_use_id→Decimal`
  → `{M:{tid:{N:…}}}` roundtrip (probes 1, 6b).
- Wire `{N: "4500.00"}` (seed `toFixed(2)`, `mapping.ts:22,33`) →
  resource-deserialized `Decimal("4500.00")` → seller's single
  `float(...)` sites (PR #26 `:194,219,221`) unchanged — same floats
  the sim-data path feeds helpers today, no new rounding anywhere.
- Settle passes the stored map `Decimal` through as `:amt`
  (`dynamo_ledger.py:124,155`) exactly as today (Plan 27 §5).
- Round 3: `remaining_usdc` is `Decimal` under identical rules
  (serializer-internal, never float); stored value is guard-only —
  every return still computes `cap−spent−reserved` in code (§4).

## 4. Observable semantics byte-identical (non-regression list)

The dialect switch changes **no** `DynamoLedger` observable behavior
(§2 diff is `TableName=` removals + ctor/protocol only); the full
Plan 20/27 matrix stays the pin (stable test bodies, restated fakes/
pins per §6): `set_cap` upsert semantics (re-cap
overwrites cap only); `reserve` idempotency by `tool_use_id` (second
amount ignored), insufficient → `(False, remaining)`, unknown task →
`KeyError(task_id)` with `args == (task_id,)`; `settle` success/failure
by `success` only (`was_cancelled` unbranched), unknown/double/zero
settle no-ops (zero entry still popped); `remaining` unknown → `0.0`,
negative remaining after cap-lowering; zero/negative amounts accepted
mechanically; 3-attempt bounds and settle `RuntimeError("…contention…")`
escape; task independence. Seller (phase ii, S1): default sim-data
path byte-identical; dynamo-path missing-item matrix and coupon
ordering (Plan 34 D2/D3) unchanged — normalization receives the same
plain shapes (resource-deserialized `Decimal`/`bool`/`list[str]`)
the PR #26 fakes supplied. Round 3 (D5/G6): guard expressions changed,
observable semantics unchanged **including races** — OCC `set_cap`
has no derived-attribute window; invariant + interleaving argument +
legacy stance pinned and Local-probed in §1 D5/§0.5.

## 5. Composition specs

**Buyer (phase (i)):** composition/factory **unchanged by round 3**
(D5 guard lives entirely inside `DynamoLedger` expressions, §1).
`_dynamo_client_for` (`main.py:196-206`) gains a
`table_name` parameter; its one call site and the `DynamoLedger`
construction in `_resolve_ledger` (`:220-224`) change with it — the
flagged widening (D2/RQ4):

```python
def _dynamo_client_for(env, dynamo_client, table_name):
    """Injected Table when given, else the lazy production resource factory."""
    if dynamo_client is not None:
        return dynamo_client
    import boto3  # lazy: production dynamo path only (signer.py precedent)

    resource = boto3.resource(
        "dynamodb",
        region_name=env.get("AWS_REGION") or None,
        endpoint_url=env.get("DYNAMODB_ENDPOINT_URL") or None,
    )
    return resource.Table(table_name)
```

```python
# _resolve_ledger, dynamo branch (unchanged env literals/precedence, Plan 32 D2):
table_name = env.get("DYNAMODB_TASK_LEDGER_TABLE") or "task-ledger"   # :220 unchanged
client = _dynamo_client_for(env, dynamo_client, table_name)          # :221 gains arg
from shared_python.dynamo_ledger import DynamoLedger  # lazy, unchanged :222
return DynamoLedger(client)                                          # :224 drops table_name
```

Injected `dynamo_client=` keeps its name; contract is now Table-surface
and the injected object is used as-is (bound name is the caller's
construction — §6 (d) restatement). Import pins: subprocess legs
(`test_ledger_composition.py:525-566`) unaffected — `buyer_api.main`
still imports no `boto3`/`botocore`/`dynamo_ledger` at import or on the
default path; `boto3.resource` construction makes no network call
(composition-time errors still surface at first ledger op — Plan 32 D4
boundary unchanged). In-process `sys.modules` absence is never asserted
(existing (h) legs are subprocess; new Stubber legs import `boto3`
in-process per the (g) precedent `:457,475,505`).

**Seller (phase (ii), S1-recommended):** construction becomes lazy
resource + two Tables, region/endpoint honoured on the same lines:

```python
def _dynamo_resource(self):  # replaces _dynamo_client, PR #26 :175-180
    if self._resource is None:
        import boto3

        self._resource = boto3.resource(
            "dynamodb",
            region_name=os.getenv("AWS_REGION") or None,
            endpoint_url=os.getenv("DYNAMODB_ENDPOINT_URL") or None,
        )
    return self._resource
# DynamoCatalogSource holds product_table/coupons_table =
# resource.Table(product_catalog_table) / .Table(coupons_table)
```

`create_app` gains keyword `dynamo_resource=None` (resource-like with
`.Table(name)`) **replacing** `dynamo_client` under S1 (fail-fast rule
PR #26 `:654-658` re-pinned to the new seam: resource provided while
backend ≠ `dynamo` → `ValueError`); lazy-on-first-read and
constructed-once preserved. `os` already imported (PR #26 `:18`).
Seller subprocess pin (injected-fake read never imports boto3) stands
under S1 with a fake resource. If RQ2 picks S2 instead, this section's
seller shape is replaced by the labeled facade variant — no other
section's buyer content changes.

## 6. Test plan

No new test file (existing pair files carry the mutation-facing
matrix, Plan 27 §6). All committed tests offline, dummy creds/region.

**Committed — shared package pair** (`test_dynamo_ledger.py` ≡
`tests/test_dynamo_ledger_hardening.py`, byte-identical sync, §7):
the Plan 20/27 matrix **bodies/assertions stand** (semantics §4 are
D5-identical); the restatement is the seam plus the D5 guard:
`FakeDynamoClient` → `FakeDynamoTable` (same locked
in-memory store, same expression dispatch, same genuine `ClientError`
injection, **no `TableName` in recorded kwargs or store key** — store
keyed by the fake's bound `name`, default `"task-ledger"`; **fake
models OCC `set_cap` faithfully: the fake's per-op lock serializes
get+conditional-update exactly as the service serializes single-item
updates — dispatch asserts the D5 exact literals (both `set_cap`
condition branches), evaluates the OCC condition against stored
cap/spent/reserved at update time, and writes Python-computed
`:remaining`; fake reserve condition evaluates
`remaining_usdc >= :amt` with stored-attribute maintenance in
reserve/settle-failure exactly per D5 table — this restores the fake
as a faithful, grammar-shaped model, and the Python-evaluation masking
that hid §0.5 is now pinned against Local, not trusted**); N1 wire
pins restate to Table-boundary kwargs with the **new D5 expression
literals** (no `TableName`) and **`set_cap` call sequence pinned:
1 consistent `get_item` + 1 conditional `update_item` per attempt**
(retry attempts only under injected conditional failures); fault-injection
legs: OCC exhaust (all attempts conditional-fail → `RuntimeError`
match `"set_cap contention"`, no partial write), OCC retry-then-land,
non-conditional error propagation on the OCC update; N2 restates
to bound-name pins (fake default name + factory-side default in buyer
legs); N3 import pin byte-identical in substance (`boto3` absent after
import+exercise over the fake — `dynamo_ledger.py` still imports only
`botocore.exceptions`); N4/N5 classification legs unchanged in
assertions, now also proving probe 6a end-to-end:
**first coder task — Stubber leg**: real `resource.Table` +
`Stubber(table.meta.client)` `add_client_error(
ConditionalCheckFailedException)` → `reserve` idempotent/insufficient
classification through the resource layer; `set_cap` via factory-built
Table with plain-boundary `expected_params` (probe 6b shape);
non-conditional error propagation through the resource.

**Committed — buyer** (`apps/buyer-api/tests/test_ledger_composition.py`):
`FakeDynamoClient` (copy at `:72`) → Table fake wholesale; legs
(c)/(d)/(f)/(i) restate to the Table surface (same assertions:
identity, precedence, cap-first ordering, ACC numbers; (d) observes
bound Table name); (g) factory legs (`:456-517`) restate to
`boto3.resource` monkeypatch returning a fake resource whose
`.Table(name)` records the name and returns the Table fake — kwargs
assertions become `(("dynamodb",), {region_name, endpoint_url})` +
recorded table name; raising-factory leg unchanged in substance.
Add Stubber-through-factory legs: `_resolve_ledger(environ=dynamo…)`
with the **real** factory-built Table, stubbed at `table.meta.client`,
covering `set_cap` + reserve conditional classification. Subprocess
(h) pins byte-identical. Honest count: this file's seam restatement is
wholesale, not (g)-only — the C-draft's "injected legs untouched"
claim is **deleted** under A. Root mirror `tests/test_buyer_hardening.py`:
synced for every restated composition assertion (conditional file,
§7).

**Committed — seller (phase (ii) only, S1):** `FakeDynamoClient`
(PR #26 `test_dynamo_catalog.py:103-149`) → fake resource returning
fake Tables (product/coupon stores, plain surface, two-page scan);
all dynamo legs restate to Table calls with identical money/order
assertions (Plan 34 D3 divergence pins stand); lazy leg restates to
resource construction-once + region/endpoint kwargs; Stubber legs
through the factory-built Tables (`get_item`/`scan`, probe 6b/6c
shapes); root mirror `tests/test_dynamo_catalog_hardening.py`
assertion-synced. Under S2 this bullet is replaced by facade legs —
RQ2 decides.

**Recorded evidence — DynamoDB-Local, MANDATORY under A (D3/RQ3):**
throwaway script from `/tmp`, never in the diff:
`docker run -d --rm --name plan37-dynamo -p 18000:8000 amazon/dynamodb-local:2.6.1`;
create `task-ledger` (`pk:S/sk:S`), `product-catalog` (`product_id:S`),
`coupons` (`coupon_code:S`); drive the **production factory paths**
(buyer `_resolve_ledger` dynamo branch with `DYNAMODB_ENDPOINT_URL`:
`set_cap→reserve→settle→remaining`, insufficient, idempotent
re-reserve, unknown-task `KeyError`; phase (ii): seller source over
seed-shaped rows `{N:"4500.00"}`, omitted `category`, real two-page
scan) — **round 3: MUST go fully green end-to-end** (reserve/settle/
idempotent/insufficient/unknown all exercised; coder re-runs and
records verbatim — a `set_cap`-only green run is a FAIL). This is the only proof boto3's resource serializer emits
valid wire shapes and the service evaluates conditions (§0.3.4).
Capture **verbatim** `docker --version` + lifecycle stdout in
handoff/PR; record `docker rm -f` cleanup. **Docker unavailable =
STOP/escalate as a loop (gate does not pass on Stubber alone)** —
no downgrade wording, no fabricated output. Committed docker-pytest
rejected (D3); `skipif`-docker variant available only if RQ3 chooses
it explicitly.

## 7. Scope guards

**Allowed (phase (i)):**

- `packages/shared-python/src/shared_python/dynamo_ledger.py` — `DynamoTable`
  Protocol replaces `DynamoClient`; `DynamoLedger(table)` ctor;
  `TableName=` removals only per §2 table (the C-draft's
  byte-unchanged-body claim is **deleted**; QA diff-checks the §2
  character instead).
- `packages/shared-python/tests/test_dynamo_ledger.py` +
  `tests/test_dynamo_ledger_hardening.py` — Table-fake + N1/N2 pin
  restatement (§6), **byte-identical pair** (Plan 27 §6; `diff` proof, §9).
- `apps/buyer-api/src/buyer_api/main.py` — `_dynamo_client_for` factory
  + its one call site + `DynamoLedger(client)` construction (§5;
  flagged widening, RQ4).
- `apps/buyer-api/tests/test_ledger_composition.py` — wholesale Table-fake
  restatement + Stubber legs (§6).
- `tests/test_buyer_hardening.py` — root-mirror sync for restated
  composition assertions (conditional, §6).
- `docs/plans/37*` (this spec; re-gate record is principal territory).

**Allowed additionally (phase (ii), conditional on RQ2 + §8 sequencing):**

- S1: `apps/seller-api/src/seller_api/main.py` — `DynamoCatalogSource`
  Table rewrite + `_build_catalog_source`/`create_app` seam
  (`dynamo_resource=`), seller dynamo sections only (§5).
- S1: `apps/seller-api/tests/test_dynamo_catalog.py` +
  `tests/test_dynamo_catalog_hardening.py` — fake-resource/Table-fake
  restatement + Stubber/Table-boundary legs (§6).
- S2 (only if RQ2 overrides): facade added in `dynamo_ledger.py` +
  seller factory lines only + its tests restated at the facade seam.

**Forbidden:** `infra/local/**` (Plan 36 shim on PR #25; removal is a
later slice after this lands + PR #25 merges, noted per Q7);
`features/**`; root `pyproject.toml`/`uv.lock`; `scripts/gates/**`;
every other `packages/**` file (incl. `shared_python/__init__.py`);
buyer `agent.py`/`hooks.py`/`turn_runner.py`/`signer.py`/`paid.py`/
`tools.py`; seller helpers/default sim-data path (S1 may touch only
the dynamo source + its wiring seam); `infra/**` (all);
`benchmarks/**`; `.env.example`; any pyproject (§0.4).
Any must-edit outside this list = STOP + escalate with cause.

**Mutation scope:** `shared_python`/`buyer_api`/`seller_api` already
in scope via symlink roots (`pyproject.toml:73-79`, Plan 27 §0/§6).
**Round-3 scope delta: none** — same files (§7 lists stand);
`dynamo_ledger.py` expression changes live inside the already-allowed
file, the three fake copies restate condition logic in place, no new
files; seller unaffected (no such condition anywhere in seller reads;
S1 phase (ii) unchanged).
Honest mutant-surface delta vs C: there is **no conversion code of
ours to mutate** (boto3-internal) — `DynamoLedger` mutants die on the
Table-boundary matrix (expressions/conditions/Decimal/retry
unchanged; kwargs-shape mutants die on recorded-kwargs pins minus
`TableName`); factory mutants (table_name threading, resource kwargs)
die on buyer (g)/Stubber legs. Clean-cache run must list
`dynamo_ledger` mutants killed (§9).

## 8. Sequencing constraint (pinned honestly)

Seller `DynamoCatalogSource` does not exist on base `main @ 65aa699`
(PR #26 in review). Therefore exit splits:

- **(i) Buyer+shared exit — achievable pre-merge, on this base.** Full
  §9 gate set for the phase-(i) diff + Table-boundary Stubber legs +
  **mandatory** Local ledger evidence. (Under S1, phase (ii) needs no
  shared change beyond what (i) lands — seller Tables come from the
  same resource factory pattern in seller code.)
- **(ii) Seller exit — only after PR #26 merges AND this branch merges
  `origin/main` and re-audits** the seller diff against the audited
  `13d6e52` surface (§0.2 line numbers re-verified at that point). Then:
  S1 Table rewrite per RQ2 (or S2 facade if overridden), region/
  endpoint honoured, seller test restatements, seller-scoped gates,
  Local seller evidence. **No seller edits before the narrow re-gate
  AND before the PR #26 merge**; coordinator marshals the single human
  gate against the parallel seller session (Plan 19 §2) — phase (i) is
  path-disjoint from the seller session, phase (ii) is sequenced after
  it by construction.
- If PR #26 stalls or lands changed: phase (ii) re-audits (new verdict
  table appended by the specifier/principal) — recorded risk, **not**
  silent drop. Phase (i) alone is mergeable; the PR body must then
  carry the phase-(ii) follow-up note verbatim (Q7 stands, §10).

## 9. Exit criteria (binary; QA re-runs clean-context)

Phase (i) — all must pass on the phase-(i) diff:

```bash
uv run pytest packages/shared-python/tests/test_dynamo_ledger.py tests/test_dynamo_ledger_hardening.py apps/buyer-api/tests/test_ledger_composition.py -q
diff packages/shared-python/tests/test_dynamo_ledger.py tests/test_dynamo_ledger_hardening.py   # byte-identical mirror, Plan 27 §6
./scripts/gates/test.sh        # PASS; dynamo_ledger.py + buyer_api/main.py at 100% branch coverage
rm -rf mutants/ && ./scripts/gates/mutation.sh   # PASS: survived=0 unchecked=0; dynamo_ledger mutants listed+killed
./scripts/gates/deps.sh        # PASS; contracts kept (shared_python imports no boto3 at module level — botocore only, N3)
./scripts/gates/check.sh       # no new failures vs coder-recorded baseline (§0.4): lint/complexity pre-existing counts IDENTICAL; duplication PASS (thin margin — adjudicate, never silent)
```

Plus, all binary-required for phase (i) PASS: Table-boundary Stubber
legs green in the scoped run (§6, incl. resource `ClientError`
classification leg + OCC exhaust/retry fault-injection legs);
**expression-string pins**: D5 exact literals
present byte-for-byte in `dynamo_ledger.py` + fake dispatch (QA greps
the old arithmetic condition **absent**); `set_cap` call sequence
(get+conditional update per attempt) pinned in N1; **DynamoDB-Local recorded
evidence verbatim AND fully green** (`docker --version` + complete
lifecycle stdout through the production factory incl.
reserve/settle/idempotent/insufficient/unknown, §6) — a
`set_cap`-only green run is a FAIL; **docker unavailable =
escalate/loop, phase does not pass**; QA PASS on diff + raw gates (clean context).
Diff-shape checks (QA greps): `git diff --stat` touches only §7-allowed
paths; `git diff -- packages/shared-python/src/shared_python/dynamo_ledger.py`
shows **only** §2-pinned character (protocol swap, ctor, `TableName=`
removals, docstring, D5 guard expressions per §2 round-3 table) — any
other expression/condition/Decimal/retry change fails QA; `git diff -- infra/ features/ apps/seller-api/ pyproject.toml uv.lock scripts/gates/`
is **empty** in phase (i).

Phase (ii) — after §8 merge+re-audit, same command shape scoped to
seller (`apps/seller-api/tests/test_dynamo_catalog.py
tests/test_dynamo_catalog_hardening.py` + full `check.sh`
no-new-vs-baseline), seller Table-boundary legs green, Local seller
evidence recorded verbatim (mandatory, same docker rule). Phase (ii)
incomplete at PR time ⇒ PR body carries the follow-up note (§8) —
never a silent omission.

Loops: max 2 per cause, then escalate to the human with raw gate
output (ADR 0005/Plan 15); thresholds never renegotiated in-loop.

## 10. Gate records (original + narrow re-gate, both 2026-12-12)

### Original gate record (2026-12-12, question tool, verified labels)

| Question | Outcome (verbatim label) | Status under this amendment |
|---|---|---|
| Q1/Q2/Q4/Q5 (bundled) | **"Prefer design A (resource)"** — DynamoLedger on boto3 resource Table; overturns Plan 27 §4; DynamoDB-Local evidence mandatory; seller Table rewrite | **Governs.** Spec rewritten to faithful A (§1–§9). |
| Q3 seller extension incl. region/endpoint | APPROVED as written | Approval stands for *content* (seller in scope; region/endpoint honoured; post-merge sequencing); its C-premise scope shape (factory-lines wrap) is void — re-gated as RQ2. |
| Q6 scope as-written | APPROVED | Drafted for C — premise void, re-gated as RQ4 (§7 widened list). |
| Q7 delivery pre-auth | APPROVED | **Stands** (premise-independent); re-confirmed inside RQ4. |

Loop ledger: loop 1/2, cause = gate deviation (design C → mandated A),
closed by this amendment + the narrow re-gate below. No cause exceeded
1 loop; no threshold was relaxed; Plan 27 §4 is superseded by recorded
human gate act. Approving the re-gate = approving amended D1–D4 + §2–§9 as
written (human freeze act, ADR 0005 item 3); coder starts only after
the principal records RQ outcomes here.

### Narrow re-gate record (2026-12-12, question tool, principal)

| Question | Outcome (verbatim label) |
|---|---|
| RQ1 buyer faithful-A (§1–§2) | **"Approve faithful-A (Recommended)"** — `DynamoLedger(table)`, `DynamoTable` Protocol, body diff = `TableName=` removals + ctor only. Resource-facade override **not** taken. |
| RQ2 seller (§1 D4/§5/§8) | **"Approve S1 rewrite (Recommended)"** — faithful-A seller Table rewrite incl. `dynamo_resource=` seam + region/endpoint, post-PR-#26-merge sequencing. S2/S3 **not** taken. |
| RQ3 evidence (§1 D3/§6/§9) | **"Approve as written (Recommended)"** — committed Table-boundary tests + mandatory recorded DynamoDB-Local; docker unavailable = STOP/escalate. `skipif`-docker variant **not** taken. |
| RQ4 scope + carried (§7/Q5/Q7) | **"Approve amended spec (Recommended)"** — widened §7 frozen; Q5 (no Gherkin delta) + Q7 (delivery pre-auth) carried standing. |

**Frozen.** Phase (i) coder may start on base `main @ 65aa699`;
phase (ii) seller S1 only after PR #26 merges AND this branch merges
`origin/main` + re-audits (§8). Loop ledger final for specifier:
1/2 (cause: gate deviation), closed.

### Re-gate #2 record (2026-12-12, question tool, principal)

Loop 1/2 NEW cause (Local arithmetic ConditionExpression) amended
(round 3: G1-final → principal bounce → G6 OCC, interleaving-probed
§0.5 ext.) and re-gated:

| Question | Outcome (verbatim label) |
|---|---|
| RQ5 G6 OCC guard (§1 D5) | **"Approve G6 (Recommended)"** — OCC `set_cap` ≤3 attempts → `RuntimeError("set_cap contention")` exhaust; remaining-only derived attribute; legacy stance + pinned residual divergences accepted. |
| RQ6 §2 supersession + scope | **"Approve supersession (Recommended)"** — D5 expressions supersede Plan 27 §3 condition (§2 diff pin replaced, QA literal-check); same §7 files; Q5/Q7 carried. |

**Frozen (round 3).** Coder implements D5 G6 exact literals; exit
requires OCC fault-injection legs green + **fully-green** mandatory
DynamoDB-Local lifecycle incl. interleaving shapes (§9). Loop 1/2
on this cause closed; no cause outstanding. G1-final/Psum/Prem/sum
attribute: rejected, must not appear in code (QA greps).

### Narrow re-gate questions (recommendation-first)

- **RQ1 — Buyer/shared faithful-A (§1–§2):** `DynamoLedger(table)` on
  `DynamoTable` Protocol, `TableName` gone, body diff = removals only;
  factory owns env table name. *Recommend: approve as written.*
  Override available: A-subvariant resource-backed plain facade in
  `shared_python` (consumers unchanged, resource underneath — labeled
  **not** faithful-A Table-direct) if the human prefers minimizing
  fake restatement over the named Table surface.
- **RQ2 — Seller (D4/§5/§8):** **S1 faithful-A Table rewrite**
  (incl. `dynamo_resource=` seam replacing `dynamo_client`, region/
  endpoint on the construction lines, post-PR-#26-merge sequencing).
  *Recommend: approve S1* — the Q1 label explicitly named "seller
  Table rewrite"; Q3's durable content carries, its C-shaped scope
  does not. Overrides: S2 labeled facade (factory-lines seller scope)
  or S3 defer (recorded ownerless cost, §0.2 verdicts stand).
- **RQ3 — Evidence under A (D3/§6/§9):** committed Table-boundary
  Stubber/plain-fake matrix **plus mandatory recorded DynamoDB-Local
  lifecycle**; docker unavailable = STOP/escalate, never Stubber-only
  PASS; committed docker-pytest rejected. *Recommend: approve.*
  Weaker alternative available explicitly: committed `skipif`-docker
  variant (risks silent waiver of the mandatory proof — not
  recommended).
- **RQ4 — Scope + carried items (§7, Q5/Q7):** widened §7 list
  (buyer factory **+ call-site line**, wholesale composition-fake
  restatement, conditional root mirrors, phase-(ii) seller scope per
  RQ2); **Q5 carried** (no `features/**` delta; ACC legs
  non-regression; QA on §9); **Q7 carried standing** (commit
  `slice/dynamo-dialect-fix`, push branch only, PR via `gh` with
  verbatim gates + loops + shim-removal follow-up note, no merge,
  merge `origin/main` + re-run if advanced). *Recommend: approve as
  written (including RQ1–RQ3 recommendations).*

### Round 3 gate record (2026-12-12, loop 1/2 NEW cause)

Coder stopped faithfully per §2 pin on Local
`ValidationException` (§0.5 verbatim) — correct STOP, no silent fix.
Round-2 approval (RQ1–RQ4, §10 table below) stands except reserve
guard + §2 diff-pin.

- **RQ5 — Approve G6 guard (D5):** OCC `set_cap` (≤3 attempts,
  exhaust → `RuntimeError("set_cap contention")` — `set_cap` no longer
  one unconditional update; gate-visible), remaining-only derived
  attribute, D5 exact expression strings, legacy stance (`set_cap`
  heals from totals; direct legacy reserve → `(False, computed)`;
  exotic partial item → contention `RuntimeError`), **no residual
  race divergence** (window-free by construction, interleaving-probed
  §0.5 ext.), G1-final(+birth) rejected for structural window (a).
  *Recommend: approve as written.*
- **RQ6 — Approve §2 supersession:** expressions may change per D5
  (Plan 27 §3 reserve condition superseded — grammar-invalid on a
  real service; `set_cap` OCC algorithm added); **everything else in
  the §2 pin stands** (protocol, ctor, TableName removals,
  classification/retry bounds elsewhere, return arithmetic).
  *Recommend: approve as written.*

Risks updated: drift invariant is construction-maintained + Local-
probed (sum/remaining writers enumerated in D5); legacy items pinned
above; Local evidence is now proven load-bearing (it caught what
242 fake tests could not) — docker-dependency risk accepted at RQ3,
unavailability = escalate stands.

**Residual risks (accepted, recorded):** R1 — Plan 27 §4 supersession
is a human gate act recorded here (not a threshold relaxation); the
§2 diff-character pin is the safeguard against scope creep inside it.
R2 — PR #26 lands changed: phase (ii) re-audit (§8). R3 — Duplication:
Table fake now exists in **three** copies (package pair counts as one
content ×2 files, buyer composition, seller phase-ii) against a
0.79%-vs-0.8% margin — adjudicate at exit; never silent. R4 — Docker
is load-bearing for mandatory evidence: absent daemon = escalate
loop, delivery waits (env verified Docker-present this session).
R5 — Gate marshaling vs the parallel seller session (Plan 19 §2): this
re-gate waits its turn; phase (ii) never edits seller files
concurrently. R6 — Resource `ClientError` equivalence is probe-verified
(§0.3.6a) and re-pinned by the first committed Stubber leg; if that leg
contradicts, STOP + escalate (expected: none).

## 11. Handoff (principal collects; coder starts only after RQ freeze)

```
goal: slice/dynamo-dialect-fix (Plan 37 round-3 AMENDED, faithful A + G6 OCC guard; RQ5/RQ6 in §10)
acceptance: none newly bound; ACC-015…019 + ACC-025…030/063/064
  non-regression (byte-identical observable behavior, §4); QA on §9
diff: <stat + paths; §7-allowed only; phase (i)/(ii) split; dynamo_ledger
  diff = §2 character only; infra/features empty; seller empty in (i)>
gates: <verbatim §9 output per phase; baseline recorded at coder start;
  Table-boundary Stubber + MANDATORY DynamoDB-Local evidence verbatim (§6)>
loops: <n>/<cause>    pending: <text; phase-(ii) status per §8/RQ2>
risks: R1 PR26 drift · R3 duplication (3 Table-fake copies) · R4 docker load-bearing
  · R5 gate marshaling (see §10)
```
