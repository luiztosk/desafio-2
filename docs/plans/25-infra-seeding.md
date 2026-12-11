# 25 — Phase 4.6 infra seeding, scoped (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D6 as written;
> Q2 = coder computes and pins `SeedBundleSha256`.** This spec is the
> slice's frozen acceptance (§4). No `.feature` file is changed by this
> document.
> Authority: ADR 0005 (pinned gates, frozen human acceptance, author ≠
> reviewer), Plan 12 Phase 4 item 6 (`infra/` — `cdk synth` gate, deployment
> manual), Plan 14 (frozen ACC-001…066 — none maps here, §4), Plan 15
> (roles/loops), Plan 19 §2 (infra seeding slice: `infra/**` disjoint,
> deployment wiring waits for 4.4/4.5 shapes), Plan 05 §A.2/A.3, §C.6,
> §D.1, Plan 08 §2.1/§2.5, Plan 17 §1 (DynamoDB-item-ready sim-data; "slice
> 4.6 will seed them"), Plan 03 §DynamoDB ledger (concrete key sample).
> Provenance: `gauntlet_specifier`, 2026-12-11; loop count 0; branch
> `slice/infra-seeding` at base `358a3a0` (= `origin/main`, verified);
> approved by the human 2026-12-11 (persisted by `gauntlet_main`).
>
> **Adoption statement:** this spec adopts the principal's recommended
> design (brief decisions 1–6) **without deviation**. Every refinement
> below is precision-only — concrete file names, the pinned hash
> canonicalization, dry-run output lines, and the enumerated test
> assertions — and is stated where it lands. Anything the human wants
> changed is a gate decision (§7), not a coder choice.

**Goal.** Scope Plan 12 Phase 4.6 to what is verifiable offline today:
CDK resources for the four DynamoDB tables the plans mandate or 4.6
implies, a checked-in TS seed snapshot of the landed sim-data catalog
(104 products, 10 coupons) with pure DynamoDB item mapping, a seed
script whose `--dry-run` mode is exercised now (write mode later,
operator-run), and a pinned offline synth gate. Full deployment wiring
(pinned CDK CLI, `cdk.json`, app stacks, actual deploy/seeding against
AWS) is explicitly later (§5).

## 1. Context and verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `infra/src/main.ts` | 16-line stub: `Challenge2Stack` with placeholder `SellerApiUrl`/`BuyerApiUrl` outputs only. Replaced wholesale (D5). |
| `infra/package.json` | `aws-cdk-lib ^2.160.0`, `constructs ^10.3.0`, `typescript ^5.4.0`, `@types/node ^20`; scripts `build`/`deploy`/`synth` = `tsc` / `npx cdk deploy --all` / `npx cdk synth`. **No `aws-cdk` CLI dependency, no lockfile.** |
| `infra/tsconfig.json` | `outDir: "cdk.out"` — collides with the synth output directory. Fixed by D5. |
| `packages/sim-data/src/sim_data/catalog.py` | `CATALOG` = **104 products** (counted this session); fields exactly `name`/`brand` (`str`), `price_brl`/`weight_kg` (`float`), `category` ∈ {electronics, hardware, furniture, software}, `stores` (`list[str]`, subset of the 3 store ids). One name carries an apostrophe (`Marvel's Spider-Man 2 …`, `prod_4005so418`) — generator quoting must survive it (D3). |
| `packages/sim-data/src/sim_data/coupons.py` | `COUPON_DB` = **10 coupons** (counted); fields exactly `store`, `discount_pct` (float), `first_purchase_only` (bool), `min_total_brl` (float), `category` (`str \| None`). Exactly 3 coupons have `category: None` (`PRIMEIRA30`, `DESCONTO20`, `BLACK20`) — the omission test set (D2/D6). |
| Plan 05 §D.1 / Plan 08 §2.5 | DynamoDB mandated tables are exactly `user-settings` and `task-ledger` (Plan 05 shorthand: `user-settings` keyed by `user_id`; `task-ledger` "keyed by `task_id`"). `product-catalog`/`coupons` are **not** in Plan 05 §D.1; they enter via Plan 17 §1 + this slice's brief (D1). |
| Plan 03 sample + Plan 08 §2.1 | Concrete `task-ledger` keys: `pk = TASK#<task_id>`, `sk = LEDGER` (Plan 03 `reserve` sample; Plan 08 §2.1 `set_cap`/`reserve`). Resolves Plan 05's shorthand (D1). |
| Plan 17 §1 | Sim-data values are DynamoDB-item-ready: plain `str`/`float`/`list[str]`, partition key `product_id` = `CATALOG` dict key, injected by the seeding code — never duplicated inside the record. |
| Environment | node `v24.22.3`; machine-global `cdk` = **2.1148.0** vs lib `^2.160.0` — skewed and unpinned, hence not a reproducible gate (D5 rationale). Root `.gitignore` ignores `package-lock.json`, `node_modules/`, `cdk.out/`, `dist/` at any depth (verified via `git check-ignore`); root configs are out of scope. |
| Repo gates | `scripts/gates/test.sh` (pytest+coverage) and `scripts/gates/check.sh` exist and are forbidden to edit. The duplication gate (`jscpd@4.0.5`) scans only `apps packages benchmarks` — `infra/` is outside its scope (§6, R1). |

## 2. Decisions

### D1 — Table set: 4 tables, nothing invented

One stack (D5), four `AWS::DynamoDB::Table` resources, all
`billingMode: PAY_PER_REQUEST`, `encryption: TableEncryption.AWS_MANAGED`
(explicit; the CDK default is AWS-owned — pinned explicitly so synth
output is deterministic), **no** GSIs, streams, TTL, or PITR (nothing
mandates them). Physical `tableName` is pinned exactly for every table:

| Physical name | Partition key | Sort key | `removalPolicy` | Authority |
|---|---|---|---|---|
| `task-ledger` | `pk` (S) | `sk` (S) | `RETAIN` | Plan 05 §D.1/§C.6, Plan 08 §2.1/§2.5. Value convention: `pk = TASK#<task_id>`, `sk = LEDGER` (Plan 03 sample + Plan 08 §2.1) — Plan 05's "keyed by `task_id`" is shorthand for this prefix form. The later `DynamoLedger` slice (Plan 08 §2.1) must consume exactly this. |
| `user-settings` | `user_id` (S) | — | `RETAIN` | Plan 05 §A.2/A.3 (postal code + quota source of truth), Plan 08 §2.5 (`pk user_id`). Attribute name is `user_id`, not `pk` — the asymmetry vs `task-ledger` is intentional and pinned. |
| `product-catalog` | `product_id` (S) | — | `DESTROY` | Not in Plan 05 §D.1. Justified by Plan 17 §1 (4.6 seeding intent) + this slice's brief. Derived, re-seedable data → `DESTROY`. |
| `coupons` | `coupon_code` (S) | — | `DESTROY` | Same justification as `product-catalog`. |

Explicitly **not** created: no session table (no plan mandates one), no
other tables. Seller/buyer/web/Cognito/KMS/Secrets stacks (Plan 08
§2.5 shapes) are later deployment wiring (§5) — deployment waits for
the 4.4/4.5 API shapes (Plan 19 §2).

### D2 — Item shapes: pure mapping, one conversion site

Representation at the mapping layer is DynamoDB `AttributeValue` maps
(`AttributeValue` from `@aws-sdk/client-dynamodb`, type-only import —
erased at runtime, so tests never load the AWS SDK). Two pure
functions in `infra/src/seed/mapping.ts`, with exported record types
`ProductRecord {name, brand: string; price_brl, weight_kg: number;
category: string; stores: string[]}` and
`CouponRecord {store: string; discount_pct, min_total_brl: number;
first_purchase_only: boolean; category: string | null}`:

- `productToItem(productId: string, record: ProductRecord)` →
  `{product_id: {S: productId}, name: {S}, brand: {S},
  price_brl: {N}, weight_kg: {N}, category: {S},
  stores: {L: [{S}…]}}`. The dict key is **injected** as `product_id`
  (Plan 17 §1: never duplicated inside the record). `stores` keeps
  snapshot order.
- `couponToItem(couponCode: string, record: CouponRecord)` →
  `{coupon_code: {S: couponCode}, store: {S}, discount_pct: {N},
  first_purchase_only: {BOOL}, min_total_brl: {N}}` plus
  `category: {S}` **only when non-null** — omitted entirely for the 3
  unrestricted coupons, never a `NULL` type.

Numeric rule (uniform, single site): every numeric field
(`price_brl`, `weight_kg`, `discount_pct`, `min_total_brl`) is rendered
by one internal formatter, `n.toFixed(2)` — a 2-decimal string such as
`"4500.00"`, `"28.00"`, `"0.05"`. This is float-artifact-safe for the
landed data (source values carry ≤2 decimals; §4 pins artifact-prone
ones) and is the **only** conversion site in the slice: the Python
generator emits raw numbers (D3), never formatted strings.

### D3 — Seed snapshot + generator (dev-time only)

- **Snapshot:** `infra/src/seed/snapshot.ts`, checked in, exporting
  `SEED_PRODUCTS: Record<string, ProductRecord>` (104 entries) and
  `SEED_COUPONS: Record<string, CouponRecord>` (10 entries) in sim-data
  dict order. Header (emitted by the generator, verbatim):
  `// GENERATED by infra/scripts/generate_seed.py — do not edit by hand.`
  plus a source/regeneration line. JS objects preserve insertion order
  for these non-numeric string keys, so order is stable end to end.
- **Generator:** `infra/scripts/generate_seed.py`, stdlib only
  (`json`, `pathlib`, `sys`). It resolves the repo root as
  `Path(__file__).resolve().parents[2]`, inserts
  `packages/sim-data/src` on `sys.path`, imports `CATALOG`/`COUPON_DB`,
  and writes the snapshot deterministically in dict order. It is
  dev-time only: never imported by synth or tests, and it **reads**
  sim-data, never writes it. String literals are emitted via
  `json.dumps(..., ensure_ascii=False)` (JSON-style double quotes) so
  apostrophes in names (`Marvel's …`) survive byte-exactly; record
  fields keep source order (`sort_keys=False`); `None`/`True`/`False`
  become `null`/`true`/`false`. Numbers are emitted raw
  (`4500.0`, `28.0`) — no rounding or formatting in Python (D2's
  single conversion site stays in TS).
- **Reproducibility is a gate step** (§4): re-running the generator
  after staging the snapshot must produce an empty `git diff`.

### D4 — Seed script (for later deploy; dry-run only in this slice)

`infra/src/seed/seed-dynamodb.ts` uses `@aws-sdk/client-dynamodb`
(**new devDependency, exact-pinned** per D5) and the D2 mapper — zero
duplicated conversion. Contract:

- Table names from env `PRODUCT_CATALOG_TABLE` / `COUPONS_TABLE`,
  defaulting to the pinned physical names `product-catalog` / `coupons`.
- `--dry-run` (the only mode exercised in this slice): builds all
  mapped items, prints exactly
  `product-catalog: 104 items`, `coupons: 10 items`, `total: 114 items`
  (counts derived from the mapped arrays), exits 0, fully offline — no
  client is constructed.
- Write mode (flag absent; **not run or tested against AWS here**):
  constructs `DynamoDBClient({})` (default credential chain / region
  env), sends `BatchWriteItem` in chunks of 25 `PutRequest`s
  sequentially, re-sends only `UnprocessedItems` up to 5 attempts per
  chunk, then throws. This mode is executed later by a human operator
  with credentials after deployment (§5); nothing in this slice's
  gates invokes it. It carries no secrets and reads none from Git.

### D5 — Stack, outputs, hash, and the offline synth gate

**Stack** (`infra/src/main.ts`, rewritten; construct ids pinned:
`TaskLedger`, `UserSettings`, `ProductCatalog`, `Coupons`): single
env-agnostic `Challenge2Stack` — no `env` prop, no context lookups, no
AWS calls at synth, so synth runs offline with no credentials. The
placeholder `SellerApiUrl`/`BuyerApiUrl` outputs are **removed** (fake
wiring). Real `CfnOutput`s, ids pinned: `TaskLedgerTableName`,
`UserSettingsTableName`, `ProductCatalogTableName`, `CouponsTableName`
(physical names), `SeedProductCount`, `SeedCouponCount` (stringified
snapshot lengths — 104/10 at current sim-data), and `SeedBundleSha256`
(below). The template therefore verifiably fingerprints the seed data
**without** embedding 114 items and without any Lambda/custom resource.

**Hash algorithm (pinned; implemented once in `mapping.ts` as
`seedBundleSha256(products, coupons)`, `node:crypto`):**

1. Map every record with D2's mappers.
2. Sort products ascending by `product_id`, coupons ascending by
   `coupon_code` (lexicographic).
3. Canonical payload: recursive canonical JSON of
   `{coupons: […], products: […]}` — object keys sorted recursively,
   arrays preserved in order, no whitespace, `JSON.stringify` scalar
   encoding. (`L` list order is semantic and preserved; single-key
   `AttributeValue` maps have nothing to reorder.)
4. `createHash('sha256').update(payload, 'utf8').digest('hex')`
   (lowercase hex, 64 chars).

Synth fails if mapping/snapshot is invalid (TS compile errors, wrong
counts in outputs) and the hash changes iff any mapped item changes —
an update-on-regen sentinel whose current value the coder computes,
pins in the D6 test, and records in the handoff (§7, Q2).

**The synth gate (brief-sanctioned offline equivalent of Plan 12's
"`cdk synth` gate"):** `npm run synth` = `tsc && node dist/src/main.js`
(`app.synth()` via the pinned `aws-cdk-lib` only), writing
`infra/cdk.out/`. Rationale, recorded here so the equivalence is
auditable: `infra/package.json` declares **no `aws-cdk` CLI
dependency** and all ranges are unpinned; the machine-global CLI
(2.1148.0, verified) is skewed against `aws-cdk-lib ^2.160.0` and is
not reproducible from the repo. `npx cdk synth` with a future pinned
CLI + `cdk.json` is later wiring (§5) and replaces this script then.

**`tsconfig.json` fix:** `outDir: "dist"` (was `"cdk.out"` — the
collision), `rootDir: "."` (project root, so output lands in
`dist/src/…` and `dist/test/…`), `include: ["src/**/*.ts",
"test/**/*.ts"]`, `types: ["node"]`; all other options unchanged.
Tests never import `main.ts` (importing it would synth); they import
`mapping.ts`/`snapshot.ts` only — both side-effect free.

**Pinning:** after `npm install`, the coder replaces every `^` range
in `infra/package.json` with the **exact resolved version**
(`aws-cdk-lib`, `constructs`, `typescript`, `@types/node`, and the new
`@aws-sdk/client-dynamodb`) and records resolved versions + node
version (`v24.22.3` in this environment) in the handoff/PR. The
locally generated `infra/package-lock.json` stays ignored/untracked
(root `.gitignore` is out of scope — root configs forbidden); the
exact pins in `package.json` are the committed pin for this slice.
No `uv.lock`/`pyproject.toml` changes. The existing `deploy` script
(`npx cdk deploy --all`) is left **untouched** and is explicitly
**not a gate and never invoked in this slice** (later wiring, §5).

**`package.json` scripts (pinned):**

```json
"build": "tsc",
"synth": "tsc && node dist/src/main.js",
"test": "tsc && node --test \"dist/test/*.test.js\"",
"seed:dry-run": "tsc && node dist/src/seed/seed-dynamodb.js --dry-run",
"deploy": "npx cdk deploy --all"
```

Tests use the Node built-in runner (`node:test`) — **zero** new test
dependencies. (Loop-1 precision fix, 2026-12-11: the originally frozen
`node --test dist/test/` form fails on node v24.22.3 — Node treats the
trailing-slash directory as an entry module and runs no tests. The
quoted glob above is the same discovery semantics with a working
invocation; acceptance is unchanged — same test files, same binary
exit. Diagnosed forms: explicit file and quoted glob pass 11/11;
no-slash directory also fails.)

### D6 — Acceptance shape (binary) and frozen-suite statement

**Frozen acceptance:** no ACC-001…066 scenario maps to `infra`
(infrastructure has no Gherkin; Plan 12's 4.6 exit is the synth gate).
This spec therefore proposes **no** `features/**` delta and forbids
editing it. QA's verdict is on §4 of this spec, clean-context
(diff + raw gate output + this spec only, Plan 15).

**Focused TS unit tests** (`infra/test/seed-mapping.test.ts`,
`node:test` + `node:assert/strict`) must pin, at minimum:

1. Counts: 104 products, 10 coupons; mapped partition keys
   duplicate-free (`product_id`/`coupon_code` sets sized 104/10).
2. `productToItem`: key injection (`product_id` S = dict key) on a
   sample incl. `prod_1001el482` and legacy `fone-xyz`; exact
   attribute set `{product_id, name, brand, price_brl, weight_kg,
   category, stores}`; `S` values exact.
3. 2-decimal `N` conversion: **every** numeric field of all 114 items
   matches `/^-?\d+\.\d{2}$/`; spot pins `"4500.00"` (price),
   `"28.00"` (weight 28.0), `"0.05"`, `"0.09"`, `"0.35"` (artifact-prone
   weights), `"150.00"`.
4. `stores`: `L` of `S` in snapshot order (multi-store sample);
   every store id across all products ⊆ `{china_store, libre_store,
   mara_stores}`; element order preserved vs snapshot.
5. Closed category set `{electronics, hardware, furniture, software}`
   across all products (and coupons when present).
6. `couponToItem`: `coupon_code` S = dict key for all 10; attribute
   set with `category` (e.g. `ELETRO10` → `{S: "electronics"}`) vs
   **omitted** for exactly `PRIMEIRA30`/`DESCONTO20`/`BLACK20` (assert
   `'category' in item === false` there and no `NULL` anywhere);
   `BOOL` pins (`PRIMEIRA30` true, `DESCONTO20` false); numeric pins
   (`"10.00"`, `"100.00"`).
7. Apostrophe survival: `SEED_PRODUCTS['prod_4005so418'].name ===
   "Marvel's Spider-Man 2 - PlayStation 5"`.
8. Hash sentinel: `seedBundleSha256(SEED_PRODUCTS, SEED_COUPONS)` equals
   the pinned hex constant in the test. Any sim-data change + regen
   must fail this test until the pin is deliberately updated in the
   same change set.

Model-written tests supplement this spec; they are not a substitute
for §4's commands (ADR 0005 item 3).

**Scope guards (slice diff):** `infra/**` + this spec only.
`packages/sim-data/**` is read-only (the generator reads, never
writes). Forbidden: `apps/**`, `packages/**`, `features/**`, root
configs (`pyproject.toml`, `uv.lock`, `.gitignore`, `kilo.json`,
`AGENTS.md`), `scripts/gates/**`. No AWS deploy, credentials, or
secrets anywhere; network use is limited to the one-time
`cd infra && npm install` of the declared dependencies. Loop-back per
Plan 15: 2 failed loops for the same cause → stop and escalate to the
human; thresholds are never renegotiated inside a loop.

## 3. File manifest (exact coder file list)

Create:

| Path | Content |
|---|---|
| `infra/scripts/generate_seed.py` | D3 generator (stdlib only, read-only vs sim-data). |
| `infra/src/seed/snapshot.ts` | Generated, checked in: `SEED_PRODUCTS` (104) + `SEED_COUPONS` (10), `GENERATED` header. Never hand-edited. |
| `infra/src/seed/mapping.ts` | `ProductRecord`/`CouponRecord` types, `productToItem`, `couponToItem`, `seedBundleSha256` (pure; type-only SDK import). |
| `infra/src/seed/seed-dynamodb.ts` | D4 seed script (`--dry-run` exercised; write mode dormant). |
| `infra/test/seed-mapping.test.ts` | D6 focused tests (`node:test`). |

Modify:

| Path | Change |
|---|---|
| `infra/src/main.ts` | Rewrite: 4 tables (D1) + pinned outputs incl. hash (D5); placeholder URL outputs removed. |
| `infra/package.json` | D5 scripts verbatim; exact version pins (no `^`); add `@aws-sdk/client-dynamodb` devDependency (exact). `deploy` script untouched. |
| `infra/tsconfig.json` | `outDir: "dist"`, `rootDir: "."`, `include` += `test/**`, `types: ["node"]`. |

Generated locally, ignored/untracked, **not** part of the diff:
`infra/package-lock.json`, `infra/node_modules/`, `infra/dist/`,
`infra/cdk.out/`. No other files. In particular: no `cdk.json`, no
lockfile committed, no `features/**` edit, no sim-data edit.

## 4. Acceptance / verification (binary exit)

All commands verbatim; every one must exit 0 (QA runs the same set
clean-context; divergence = loop back to the coder):

```bash
# from repo root (worktree):
cd infra && npm install          # one-time network use (D6 scope guard)
npm test                         # D6 tests: counts, shapes, 2dp, omission, hash pin
npm run synth                    # exit 0; writes cdk.out/
grep -c 'AWS::DynamoDB::Table' cdk.out/Challenge2Stack.template.json   # expect: 4
grep -Eo '"(task-ledger|user-settings|product-catalog|coupons)"' cdk.out/Challenge2Stack.template.json | sort -u   # expect: all 4 physical names
grep -c 'SeedBundleSha256' cdk.out/Challenge2Stack.template.json       # expect: >= 1 (Outputs)
npm run seed:dry-run             # exit 0, fully offline; prints 104 / 10 / total 114
cd ..                            # back to repo root
git add infra/src/seed/snapshot.ts && python3 infra/scripts/generate_seed.py && git diff --exit-code -- infra/src/seed/snapshot.ts   # expect: empty diff, exit 0
./scripts/gates/test.sh          # repo gate: PASS (infra slice touches no Python)
```

Additionally at QA: `./scripts/gates/check.sh` must show **no new
failures vs the pre-slice baseline** recorded at slice start (the
slice adds no Python/TS-gate surface; any new failure is a bounce).
The `git add` in the reproducibility step is a precision refinement
of the brief's "run + empty diff": the snapshot is new/untracked
during the slice, so staging first is what makes the diff check
binary before commit.

Expected template facts (QA greps, not just eyeballs): exactly 4
`AWS::DynamoDB::Table` resources; physical `TableName`s
`task-ledger`/`user-settings`/`product-catalog`/`coupons`;
`BillingMode: PAY_PER_REQUEST` on all four; key schemas per D1
(`pk`+`sk` on `task-ledger`, `user_id`, `product_id`, `coupon_code`);
Outputs contain the four table-name outputs, `SeedProductCount=104`,
`SeedCouponCount=10`, and a 64-hex-char `SeedBundleSha256`.

## 5. Out of scope and deferred wiring (explicit)

1. **Deployment wiring (later slice(s)):** pinned `aws-cdk` CLI
   devDependency + `cdk.json`, replacing the D5 synth script with
   `npx cdk synth`; `cdk bootstrap`/`deploy` executed manually by a
   human operator (Plan 05 §D.2 — never CI). The untouched `deploy`
   npm script belongs to that future, not to any gate here.
2. **App stacks:** seller/buyer/web/Cognito/KMS/Secrets (Plan 08 §2.5)
   once the 4.4/4.5 API shapes are frozen (Plan 19 §2).
3. **`DynamoLedger` consumption** (Plan 08 §2.1): reads `task-ledger`
   by the D1 `pk=TASK#<id>` / `sk=LEDGER` convention pinned here.
4. **Seller data-source switch:** seller-api currently serves sim-data
   in-process (4.3); reading `product-catalog`/`coupons` tables is
   later wiring, not this slice.
5. **Real seeding:** D4 write mode against a deployed stack, with
   human-provided credentials, after (1).
6. **Lockfile:** committing `package-lock.json` requires a root
   `.gitignore` change — coordinator/human territory, not this slice.
7. Any GSI/stream/TTL/PITR, session table, or additional table:
   requires its own spec; none is mandated by current plans.

## 6. Risks

- **R1 — Gate-scope surprise (verified non-issue, watch item):** the
  duplication gate scans only `apps packages benchmarks`, so the
  repetitive generated `snapshot.ts` cannot trip it today. If a later
  slice widens that scope, generated seed data will need an explicit
  gate decision — recorded here so nobody adds an exclusion silently.
- **R2 — Transitive float:** exact pins cover direct deps; transitive
  resolution still floats until a lockfile is committed (§5.6).
  Accepted for this slice; handoff records resolved versions.
- **R3 — Hash-pin friction (intended):** every sim-data change forces
  regen + snapshot + hash-pin update in one change set. That is the
  sentinel working as designed; skipping the regen is caught by §4's
  empty-diff step.
- **R4 — Float formatting:** `toFixed(2)` on values with ≤2 source
  decimals is exact rendering; D6 pins the artifact-prone weights
  (`0.35`, `0.09`, `0.05`) so a platform/JS change cannot drift
  silently.
- **R5 — Synth assembly offline:** env-agnostic stack (no lookups, no
  assets) keeps `app.synth()` fully offline; if a future edit adds a
  context lookup, synth breaks loudly in §4 — by design.
- **R6 — `DESTROY` tables:** `product-catalog`/`coupons` vanish with
  the stack; safe precisely because they are re-seedable derived data.
  `RETAIN` tables (`task-ledger`, `user-settings`) hold the
  non-reproducible state and are protected accordingly.

## 7. Open questions for the human gate

Recommendation first on each; approving the spec = approving D1–D6 as
written (human freeze act, ADR 0005 item 3).

- **Q1 — Adopt D1–D6 as recommended?** Including: the 2 tables beyond
  Plan 05 §D.1 (`product-catalog`, `coupons`, justified by Plan 17 +
  brief), `DESTROY` for both vs `RETAIN`, the D5 offline synth
  equivalence in place of the literal `npx cdk synth`, and no Gherkin
  delta (QA verdict on §4). *Recommend: approve as written.*
- **Q2 — Hash value provenance.** The `SeedBundleSha256` hex is
  computed by the coder at implementation time (algorithm pinned in
  D5) and pinned in the D6 test + handoff. *Recommend: coder-computes*
  (the specifier pinning a precomputed value would add a second,
  drift-prone transcription of the algorithm). Alternative: specifier
  precomputes and the gate compares — slower, no stronger guarantee.
