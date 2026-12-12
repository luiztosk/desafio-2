# 39 — Local Dynamo shim removal (trivial note spec)

> **Status: APPROVED at human gate 2026-12-12 — Q1–Q3 as
> recommended (§10 gate record). Coder may start.**
> Authority: AGENTS.md, ADR 0005 (pinned gates, frozen human
> acceptance, author ≠ reviewer), Plan 36 D4/D7/D8/D9/D11 + §5 gate
> record (local stack, D8 smoke, R1 posture), Plan 37 (faithful
> resource/`Table` dialect + G6 reserve guard; §5 composition, §7
> "`infra/local/**` removal is a later slice", §9 exit), Plan 25 D1
> (four-table schemas), Plan 15 (loops: max 2 per cause → escalate),
> Plan 19 §2 (path-disjoint slices).
> Provenance: `gauntlet_specifier`, 2026-12-12; branch
> `slice/local-shim-removal` at base `main @ 9234a91` (verified this
> session: `git log` head = merge of PR #27, clean tree).

**Frozen-acceptance statement.** No `features/**` delta; no new
bindings. ACC-001…066 are exercised only indirectly, via the Plan 36
D8 smoke through already-landed bindings (Plan 36 D10 posture).
QA's verdict is on §5 of this spec, clean-context.

**Goal.** Delete the local-only DynamoDB dialect adapter that Plan 36
needed only because the production path was broken, now that PR #27
(Plan 37) landed the fix in production. Afterwards the local buyer
boot resolves its ledger exactly like production: env → factory →
`boto3.resource(...).Table(...)` → `DynamoLedger(table)`. Nothing in
`apps/**` or `packages/**` changes — production is the fixed reference.

## 1. What the shim translates today (verified, `infra/local/buyer_app.py`)

`LocalDynamoClientAdapter` (lines 30–132) wraps
`boto3.client("dynamodb", region_name=AWS_REGION,
endpoint_url=DYNAMODB_ENDPOINT_URL)` and hand-rolls the marshaling
boto3's resource serializer now owns:

- **Requests (plain → wire):** `_to_wire` maps plain values to
  AttributeValue dicts — `str → {S}`, `Decimal/int/float → {N: str(v)}`,
  `bool → {BOOL}`, `None → {NULL: True}`, `dict → {M}`, `list/tuple →
  {L}` (recursive) — applied to `Key` in `get_item`/`update_item` and
  to every `ExpressionAttributeValues` entry in `update_item`.
  `TableName`, `ConsistentRead`, `UpdateExpression`,
  `ConditionExpression`, `ExpressionAttributeNames`, `ReturnValues`
  pass through unchanged.
- **Responses (wire → plain):** `_from_wire`/`_plain_item` invert the
  above (`{N} → Decimal`, `{S} → str`, `{M}/{L}` recursive) on
  `Item` (get) and `Attributes` (update), so `DynamoLedger`'s plain
  surface works against the low-level client.
- It is injected at line 139: `create_app(..., dynamo_client=
  LocalDynamoClientAdapter())`.

**Not the shim — stays (Plan 36 D4 local fakes, required for local
boot without Cognito/LLM):** `local_verify_fn` (any non-empty Bearer →
`{"sub": "local-user"}`) and `LocalDeterministicRunner` (canned
`TurnOutcome`, no LLM). The removal is **only** the adapter class.

## 2. Why removable now

- Plan 37 §5/§9 exit evidence (PR #27, merged): `DynamoLedger` now
  sits on a resource `Table` (no `TableName` in the shared protocol),
  the G6 reserve guard replaced the grammar-invalid arithmetic
  condition, plain-surface Stubber legs **and** the mandatory
  DynamoDB-Local lifecycle passed on the production factory path.
  That Local run proved boto3's internal serializer — it is Plan 37's
  to carry, not this slice's to redo beyond the §5 D8 re-verification.
- Production factory (verified `apps/buyer-api/src/buyer_api/main.py`
  lines 196–237): `_dynamo_client_for` returns
  `boto3.resource("dynamodb", region_name=AWS_REGION,
  endpoint_url=DYNAMODB_ENDPOINT_URL).Table(table_name)`;
  `_resolve_ledger` (`LEDGER_BACKEND=dynamo`, default table
  `DYNAMODB_TASK_LEDGER_TABLE` or `"task-ledger"`) builds
  `DynamoLedger(client)`. With `dynamo_client=` omitted and the
  already-correct compose env (§3), the local boot takes this exact
  path — byte-identical names to a production local run.

## 3. Exact diff pin for the coder (file-by-file)

| File | Change (complete) |
|---|---|
| `infra/local/buyer_app.py` | Delete `LocalDynamoClientAdapter` entirely (class, `__init__`, `_to_wire`, `_from_wire`, `_plain_item`, `get_item`, `update_item`). Remove `dynamo_client=LocalDynamoClientAdapter()` from the `create_app(...)` call, leaving `app = create_app(verify_fn=local_verify_fn, turn_runner=LocalDeterministicRunner(), remaining_credits=1000)`. Remove now-unused imports `os`, `Decimal`, `boto3` (verified: used only inside the adapter). Update the header comment: note the adapter was removed per Plan 39 / PR #27 (production `Table` dialect); the remaining fakes stay LOCAL-ONLY. **Touch nothing else in the file** — `local_verify_fn`/`LocalDeterministicRunner` bytes unchanged. |
| `infra/local/seller_app.py` | **Untouched.** Verified this session (17 lines): it defines only `LocalFakeFacilitator` (Plan 36 D3, injected to avoid Sepolia/CDP) and `create_app(facilitator=LocalFakeFacilitator())`. It carries **no Dynamo adapter**; seller Dynamo consumption landed via PR #26/#27 on the env-driven production path, not via a local adapter here. |
| `infra/local/docker-compose.yml` | **Unchanged.** Buyer env already correct (lines 30–36): `LEDGER_BACKEND=dynamo`, `DYNAMODB_ENDPOINT_URL=http://dynamodb-local:8000`, `DYNAMODB_TASK_LEDGER_TABLE=task-ledger`, `AWS_REGION=us-east-1`, dummy `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY=local`. If the coder proves otherwise → STOP + escalate, never a silent edit. |
| `.env.example`, `README.md` | **Unchanged.** Verified: the `.env.example` LOCAL-ONLY section (lines 25–43) already lists the same names/values; no wiring name changes in this slice. |
| `apps/**`, `packages/**` | **No edits — production is the fixed reference.** A production bug discovered here = STOP + escalate with evidence, never fix in-slice. |

## 4. Scope guards (binding)

- **Allowed:** `infra/local/**` (in practice only `buyer_app.py`) +
  `docs/plans/39*` only. `.env.example`/`README.md` local-run notes
  only if wiring names change (they do not, §3).
- **Forbidden:** `apps/**`, `packages/**`, `infra/src/**`,
  `features/**`, root configs (`pyproject.toml`/`uv.lock`),
  `scripts/gates/**`, `.kilo/**`. No model-written tests required or
  accepted as a substitute (ADR 0005 item 3).

## 5. Acceptance (binary; mirror of Plan 36 D9/D8)

All must pass; raw outputs quoted verbatim in the handoff/PR; QA
re-runs clean-context (diff + raw gate output + this spec, Plan 15):

1. `docker compose -f infra/local/docker-compose.yml config` → exit 0.
2. Fresh boot with `up -d --build …` (stale-cache masking is R2), then
   `run --rm init` → exit 0, stdout verbatim:
   `product-catalog: 104 items`, `coupons: 10 items`, `total: 114 items`.
3. Plan 36 D8 steps verbatim, pinned expectations unchanged: seller
   offers 200; unpaid paid route 402; paid via fake facilitator 200,
   first coupon `PRIMEIRA30`, 10 coupons; buyer `/chat` 401 without
   token, 200 with `Bearer local-token` in the pinned shape
   (`text: "local smoke: deterministic turn complete"`); `/settings`
   round-trip; web 200.
4. `./scripts/gates/test.sh` → PASS with Python untouched (no Python
   scope change expected; mutation baseline is Plan 37's PASS — run
   `test.sh` at minimum, and `check.sh` no-new-vs-baseline if
   feasible; quote verbatim).
5. Grep proof: `LocalDynamoClientAdapter`, `_to_wire`, `_from_wire`
   absent from `infra/local/buyer_app.py`.
6. Diff-stat touches only §4-allowed paths; `apps/`, `packages/`,
   `infra/local/seller_app.py`, `infra/local/docker-compose.yml`,
   `features/` diffs empty.

**Docker unavailable in the env:** STOP and report honestly — the
config-only claim floor (§5.1, Plan 36 D9.1) is all that may be
claimed; never claim a boot.

## 6. Risks

- **R1 — Production-path regression exposed by D8.** The env-driven
  factory path is now exercised locally for the first time without
  the shim. Any failure: STOP + escalate with evidence; loop-back
  per cause, max 2 (Plan 15); never patch production in-slice.
- **R2 — Stale image cache masking the shim.** A cached buyer image
  without the deletion would fake a pass — hence the mandatory fresh
  `--build` boot in §5.2 and the grep proof in §5.5.
- **R3 — Fakes mistaken for production.** Unchanged Plan 36 R1
  posture: `local_verify_fn`/`LocalDeterministicRunner` remain
  local-only fakes under `infra/local/`; the LOCAL-ONLY header stays.

## 7. Out of scope

Live facilitator / Sepolia / AWS / LLM (none touched — fakes stay);
production web build; the 4.4c-b composition root; any seller change;
re-proving Plan 37's serializer/Local evidence beyond §5.

## 8. Human gate questions (principal marshals; no coding before approval)

- **Q1 — Approve Plan 39 as written?** *Recommended: approve* —
  single-file deletion, production path already proven by Plan 37,
  acceptance is the D8 re-run (§5).
- **Q2 — Confirm `seller_app.py` untouched and the local fakes
  (`local_verify_fn`, `LocalDeterministicRunner`,
  `LocalFakeFacilitator`) stay?** *Recommended: confirm* — seller has
  no Dynamo adapter (§3 evidence); the fakes are Plan 36 D4/D3, not
  the shim.
- **Q3 — Delivery authorization?** *Recommended: commit on
  `slice/local-shim-removal`, push the branch only (never `main`),
  open a PR with verbatim §5 outputs; never merge* (Plan 19 §1).

## 9. Handoff (principal collects)

```
goal: slice/local-shim-removal (Plan 39, Q1-Q3 in §8)
acceptance: none newly bound (no features/** delta); §5 binary set is the verdict
diff: <stat + paths; §4-allowed only; apps/packages/seller_app/compose diffs empty>
gates: <verbatim §5 outputs incl. config exit, fresh --build boot, init counts, D8 curls, grep proof; or the config-only claim-floor sentence>
loops: <n>/<cause>    pending: <text>
risks: R1 production regression (STOP+escalate) · R2 stale cache (fresh --build) · R3 fakes-as-production
```

## 10. Gate record (human freeze)

Recorded by `gauntlet_main`, 2026-12-12 (question-tool gate in the
slice session; human answered all three as recommended):

- **Q1:** Approve Plan 39 as written.
- **Q2:** Confirm `seller_app.py` untouched + local fakes stay.
- **Q3:** Delivery authorized — commit on `slice/local-shim-removal`,
  push branch only, PR to `main` with verbatim outputs; never merge.
