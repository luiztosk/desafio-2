# 27 — DynamoDB ledger (`DynamoLedger`), slice spec (working spec)

> **Status: APPROVED at human gate 2026-12-11, with the Q2 amendment
> recorded in §4/§10 (coordinator-S0 `boto3` declaration; supersedes the
> spec's original zero-dep recommendation). The coder may start.** Loop-back
> 1/2 (cause: Q2 amendment) closed by that amendment; loop 2/2 (cause:
> duplicate-basename collection) closed by the §6/§7/§8/§10 option-(b)
> rename amendment (global `--import-mode=importlib` S0 rejected, §10).
> Authority:
> ADR 0005 (pinned gates, frozen human acceptance, author ≠ reviewer),
> ADR 0004 (monorepo; `shared_python` is the foundation — nothing imports
> it that it imports back), Plan 12 Phase 4 item 1 (`packages/shared-python`),
> Plan 05 §C.6 (`Ledger` protocol; both implementations), Plan 08 §2.1
> (`DynamoLedger` missing-module spec), Plan 15 (roles/loops), Plan 19 §2
> (one human gate at a time; root-config changes are coordinator S0),
> Plan 20 (in-memory semantics + pins this slice mirrors), Plan 25 D1
> (synthesized `task-ledger` table this slice consumes).
> Provenance: `gauntlet_specifier`, 2026-12-11; branch `slice/dynamo-ledger`
> at `12d7036` (verified: `main` = `12d7036 Merge pull request #10`).
>
> **Frozen-acceptance statement:** this spec proposes **no** `features/**`
> delta. It provides the Dynamo leg of already-frozen ACC-015…ACC-019
> (`features/004-spend_cap.feature`; Plan 14 map: `test_ledger_dynamo.py`
> (moto), subphase 4.1 — the moto assumption is superseded by the §10 gate
> outcome (declared `boto3` + offline fake seam, §4; no moto), and the
> file-name assumption is decided in §10 Q5). QA's verdict is on §8 of this
> spec, clean-context (diff + raw gate output + this spec only, Plan 15).

**Goal.** Add `DynamoLedger`, a second `Ledger` implementation over the
synthesized `task-ledger` table, observably identical to `InMemoryLedger`
on the typed `Ledger` contract (`ledger.py:6-9`), testable fully offline
via a hand-written fake — with exactly one gate-approved declared
dependency, `boto3`, landed by the coordinator as principal-S0 (§4/§10;
**no moto**). No buyer composition switch, no deployment:
production wiring (constructing a real client and injecting it) is a later
slice (§7).

## 0. Verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `infra/src/main.ts:17-24` (synthesized, Plan 25 D1) | Table `task-ledger`, partition key `pk` (S), sort key `sk` (S), `PAY_PER_REQUEST`, `RETAIN`. No other key/attribute shape is synthesized for it. |
| Plan 25 D1 / Plan 03:101-104 / Plan 08 §2.1 | Value convention `pk = TASK#<task_id>`, `sk = LEDGER`. Plan 05 §D.1 "keyed by `task_id`" is shorthand for this. |
| Plan 08 §2.1 | Attribute names `cap_usdc`, `spent_usdc`, `reserved_usdc`, `reservations` (map `tool_use_id` → amount); `set_cap` by `put_item`; `reserve` by conditional `update_item`; test file `packages/shared-python/tests/test_dynamo_ledger.py`. |
| Plan 03:101-127 (sample only) | Uses attribute shorthand `spent`/`reserved`, keeps cap in `self.cap` (not in the item), and returns `(False, …)` on *any* conditional failure — which misclassifies an idempotent re-reserve. Superseded by D3/D4 (see below). |
| `in_memory_ledger.py` (post-Plan-20-§7 refactor) | Invariant: `set_cap` inserts cap/spent/reserved/reservations atomically; readers direct-index. `settle` outcome depends only on `success` (`was_cancelled` ignored); zero-amount settle pops the entry then no-ops on totals. |
| `tests/test_ledger_hardening.py` (811 lines, 75 tests, Plan 20) | The mirror matrix source (§6). No ledger tests exist under `packages/shared-python/tests/` today (only `test_schemas.py`, `test_oracle.py`). |
| `uv.lock` + pyprojects (grepped) | **`boto3` 1.44.23 / `botocore` 1.44.23 present** in the rootenv resolution, solely via `apps/buyer-api/pyproject.toml:9` (`boto3>=1.35,<2`). `packages/shared-python/pyproject.toml` declares only `pydantic>=2.10,<3`; root `pyproject.toml` declares no `boto3`. **Gate amendment 2026-12-11 (§4/§10):** `boto3` will be declared by `packages/shared-python` via coordinator principal-S0 (shared pyproject + root `uv.lock`), exact constraint `boto3>=1.35,<2` mirroring buyer-api. **`moto` absent everywhere** (0 matches in `uv.lock` and every pyproject) **and stays absent** (gate chose declared-`boto3` + fake, not moto). Plans 08/09/14 assumed `moto`; Phase 1 pinning (Plan 12) never pinned it. |
| Root `pyproject.toml:73-80`, `src/` layout (verified by `readlink`) | `[tool.mutmut] source_paths = ["src/shared_python", …]` — **directory** roots, and `src/shared_python` is a symlink to `packages/shared-python/src/shared_python`. A new module file there is **already** in mutation scope; coverage `source` likewise already includes `packages/shared-python/src`. **No `source_paths` expansion is needed** (corrects the slice brief's premise; gate Q4). |
| `scripts/gates/test.sh`, `mutation.sh` | Test gate: `coverage run -m pytest -q --ignore=mutants` from repo root (collects `tests/` and package tests; `mutants/` tree ignored). Mutation runner: `python -m pytest -q` (root `pyproject.toml:80`). |
| `apps/buyer-api/src/buyer_api/signer.py:118-135` (precedent) | Lazy/injected AWS client: module imports and offline tests never require AWS libraries, credentials, or client construction; the `boto3` client is built only by the production adapter. Buyer tests pin `'boto3' not in sys.modules` on core imports (`tests/test_buyer_hardening.py:1555`). **Amended for this slice (§4):** the declared-`boto3` decision permits importing `botocore.exceptions` metadata only — still no `boto3` import, session, or client construction at module import (pin N3). |

## 1. Placement, class, constructor

**Recommendation: confirm `packages/shared-python/src/shared_python/dynamo_ledger.py`,
class `DynamoLedger`, constructor injection only.**

```python
class DynamoLedger(Ledger):
    def __init__(self, client: DynamoClient, table_name: str = "task-ledger") -> None: ...
```

- Class name `DynamoLedger` (Plan 05 §C.6, Plan 08 §2.1 — the only name
  any plan uses). Subclassing `Ledger` mirrors `InMemoryLedger(Ledger)`
  and makes the `runtime_checkable` protocol check meaningful.
- `client` is injected (D2); `table_name` defaults to the synthesized
  physical name `task-ledger` (Plan 25 D1) so the default is pinned by a
  test, overridable per deployment. The instance holds no ledger state
  beyond `_client`/`_table_name` — no lock, no cache (Plan 03 pitfall:
  "do not cache the ledger per invocation"; the conditional write is the
  correctness mechanism).
- **Rejected:** reading `DYNAMODB_TASK_LEDGER_TABLE` from env in the
  constructor (Plan 08 §2.1 mentions the env var — hidden global, hurts
  offline tests; env → client/table construction belongs to the future
  composition root, which already lives in buyer-api with its `boto3`
  dep). **Rejected:** constructing a default `boto3` client inside this
  module (breaks the import-without-client-construction precedent,
  §0/§4 — the declared dep permits `botocore.exceptions` metadata only).
  **Rejected:** eager export from
  `shared_python/__init__.py` — `__init__.py` is out of this slice's file
  list (§7); import path is `shared_python.dynamo_ledger.DynamoLedger`.

## 2. Item design

**Recommendation: one item per task, reservations as a map attribute on
that item. No transactions, no second table, no per-reservation items.**

| Aspect | Pinned design |
|---|---|
| Table | `task-ledger` (Plan 25 D1, verified above) |
| Key | `pk = f"TASK#{task_id}"` (S), `sk = "LEDGER"` (S) |
| `cap_usdc` | Number (`Decimal`) — overwritten by every `set_cap` |
| `spent_usdc` | Number (`Decimal`) — starts `0`, grows on successful settle |
| `reserved_usdc` | Number (`Decimal`) — starts `0`, ± on reserve/settle |
| `reservations` | Map (S → Number): `tool_use_id` → reserved `Decimal` |

Rejected alternatives, with reasons: **per-reservation items**
(`sk = RES#<tool_use_id>`) — reserve/settle then span two items and need
`TransactWriteItems` for atomicity; a lone conditional update on the
task item is strictly simpler and atomic by service guarantee.
**Separate reservations table** — same transaction problem plus a table
infra does not synthesize. **Plan 03 shorthand** (`spent`/`reserved`,
cap held outside the item) — rejected: Plan 08 §2.1 names are the later,
more specific spec, and the cap *must* live in the item so the reserve
condition reads the same item it guards (Plan 05 §C.6). Map-size risk is
accepted and bounded: reservations exist only between reserve and settle
inside one turn, for the handful of paid tools (0.01/0.03/0.02 USDC) —
nowhere near DynamoDB's 400 KB item limit. If a future flow holds masses
of pending reservations per task, that is a new spec, not this slice.

### 2.1 Semantics mirror (in-memory → Dynamo → pin)

| # | `InMemoryLedger` observable behavior (source) | Dynamo requirement | Test pin (§6) |
|---|---|---|---|
| 1 | `set_cap` writes cap; `setdefault` spent/reserved/reservations to `0/0/{}` — re-`set_cap` **overwrites cap, preserves** spent, reserved, and pending reservations (`in_memory_ledger.py:22-27`; hardening §12 incl. negative remaining after lowering cap) | Single `UpdateItem` (D3): `SET cap_usdc=:cap, spent_usdc=if_not_exists(spent_usdc,:zero), reserved_usdc=if_not_exists(reserved_usdc,:zero), reservations=if_not_exists(reservations,:empty)` — upsert creates the item, re-cap touches only the cap | Hardening §1, §12 ported verbatim; wire pin on the exact expression/values |
| 2 | `reserve` on known task, idempotent by `tool_use_id`: repeat returns `(True, current remaining)`, **second amount ignored** (even `999.0`, `0.0`) (`:36-39`; hardening §5) | Conditional update fails on `attribute_not_exists(reservations.#tid)`; consistent re-read sees the reservation → `(True, float(cap-spent-reserved))` from the re-read item (D4) | Hardening §5 ported; ACC-017 numbers (cap 0.05, 2× 0.02 → remaining 0.03) |
| 3 | `reserve` insufficient: `(False, remaining)`, no reservation created, id reusable (`:42-44`; hardening §2–§4) | Same conditional failure, re-read shows no such reservation and `spent+reserved+amt > cap` → retries exhaust → `(False, float(remaining))` (D4) | Hardening §2, §3, §4 ported; ACC-016 numbers (cap 0.03 spent, 0.02 asked → `(False, 0.0)`) |
| 4 | `reserve` unknown task raises `KeyError(task_id)` (direct `_caps[task_id]` index, `:35`; hardening §10) | Condition requires `attribute_exists(cap_usdc)`; failure + re-read finds **no item** → `raise KeyError(task_id)` (same type and args) | Hardening §10 ported (`pytest.raises(KeyError)`, plus `excinfo.value.args == (task_id,)`) |
| 5 | `settle(success=True)`: `spent += amt; reserved -= amt`; failure: `reserved -= amt` only; **`was_cancelled` never branched on** — `(True, True)` still charges, `(False, True)` still just releases (`:67-72`; hardening §7, "depends only on success") | Pre-read amt from the map, one conditional update pinned to that amt: success SETs both totals, non-success SETs `reserved_usdc` only; both `REMOVE reservations.#tid`. `was_cancelled` accepted, unreferenced | Hardening §6, §7 (all 4 combos) ported; ACC-015/ACC-019 numbers |
| 6 | `settle` unknown task / unknown `tool_use_id` / `amt == 0` → silent no-op; **but a zero reservation entry is still popped** (`:60-66`; hardening §9, §13) | No item or no map entry → return without writing. Zero amt flows through the same update (`± :zero` + `REMOVE`) — totals unchanged, entry gone, id reusable | Hardening §9, §13 ported (incl. zero-reserve idempotency + re-reserve after zero settle) |
| 7 | Double-settle: second is a no-op (entry already popped) (`:64`; hardening §8) | Second settle's pre-read finds no entry → no-op; racing twin loses the pinned condition → re-read finds no entry → no-op (D4) | Hardening §8 ported (all 4 first/second combos × double call) |
| 8 | `remaining`: unknown task → exactly `0.0` (`float`); known → `float(cap - spent - reserved)`, may go negative after cap lowered (`:74-82`; hardening §1, §12) | Consistent `GetItem`; no item → `return 0.0`; else direct-index the three Numbers (set_cap invariant, Plan 20 §7 lesson — no defensive `.get` defaults, which became equivalent mutants there) | Hardening §1, §12 ported; `isinstance(result, float)` pins kept |
| 9 | Zero/negative amounts accepted mechanically: zero reserve exists and is idempotent; negative reserve *increases* remaining, settle treats it symmetrically (hardening §13, §14) | Identical arithmetic in the condition/SETs (`Decimal(str(-5.0))` etc.); no validation added — validation would diverge from the pinned matrix | Hardening §13, §14 ported unchanged |
| 10 | `Decimal(str(x))` on every float input; `float(Decimal)` only at return boundaries; no quantisation (hardening §15: tenths/hundredths exact) | D5. DynamoDB Numbers are `Decimal` end-to-end | Hardening §15 ported; wire pins assert `Decimal` instances in values |
| 11 | Tasks independent; same `tool_use_id` on two tasks independent (hardening §16) | Distinct `pk` values; map is per-item | Hardening §16, §17 ported |
| 12 | Re-reserve same id after settle counts fresh (hardening §11) | Settle `REMOVE`s the map entry → next reserve's `attribute_not_exists` passes | Hardening §11 ported |

Deliberate non-mirrors (typed-contract boundary, gate Q3): Plan 20 §19's
dict-artifact probes — `None`/unhashable task ids and unhashable
`tool_use_id` — are **excluded** from the Dynamo matrix. The `Ledger`
protocol types both ids as `str`; a Dynamo key/attribute-name cannot
honestly represent `None` or a list, and coercing (`TASK#None`) would
silently collide distinct ids. No runtime type guards are added (they
would *also* diverge, e.g. in-memory accepts `None`). Empty-string,
unicode, padded, and `str`-subclass ids **are** included (valid Dynamo
S values; `f"TASK#{task_id}"` preserves str-subclass equality, matching
`test_str_subclass_and_plain_str_ids_name_the_same_task`). Concurrent
`set_cap`/`reserve` race (§19) keeps its legal-outcomes assertion,
adapted in §6.

## 3. Concurrency design

**Recommendation: single-item conditional `UpdateItem` for every write;
`TransactWriteItems` never needed.** Every operation touches exactly one
item, and DynamoDB single-item updates are atomic with condition
evaluation against the item's pre-update state. The in-process lock of
`InMemoryLedger` is replaced by the service-side condition; the ledger
instance stays stateless and shareable. All decisions read with
`ConsistentRead=True` — no eventual-consistency read ever feeds a
reserve/settle decision.

Pinned wire contract (`TableName`/`Key` per §1/§2 on every call;
`Key = {"pk": f"TASK#{task_id}", "sk": "LEDGER"}`):

| Op | Request (pinned literals; tests assert these byte-exactly) |
|---|---|
| `set_cap` | `update_item(UpdateExpression="SET cap_usdc = :cap, spent_usdc = if_not_exists(spent_usdc, :zero), reserved_usdc = if_not_exists(reserved_usdc, :zero), reservations = if_not_exists(reservations, :empty)", ExpressionAttributeValues={":cap": Decimal(str(cap_usdc)), ":zero": Decimal("0"), ":empty": {}}, ReturnValues="ALL_NEW")` — no condition (always applies; upsert semantics reproduce the `setdefault` trio). Returns `None`. |
| `reserve` | `update_item(UpdateExpression="SET reserved_usdc = reserved_usdc + :amt, reservations.#tid = :amt", ConditionExpression="attribute_exists(cap_usdc) AND attribute_not_exists(reservations.#tid) AND spent_usdc + reserved_usdc + :amt <= cap_usdc", ExpressionAttributeNames={"#tid": tool_use_id}, ExpressionAttributeValues={":amt": Decimal(str(amount))}, ReturnValues="ALL_NEW")` |
| `settle` (pre-read amt) | success: `UpdateExpression="SET spent_usdc = spent_usdc + :amt, reserved_usdc = reserved_usdc - :amt REMOVE reservations.#tid"`; non-success: `"SET reserved_usdc = reserved_usdc - :amt REMOVE reservations.#tid"`; both: `ConditionExpression="attribute_exists(reservations.#tid) AND reservations.#tid = :amt"`, `ExpressionAttributeNames={"#tid": tool_use_id}`, `ExpressionAttributeValues={":amt": <stored Decimal as-is>}`, `ReturnValues="ALL_NEW"` |
| `remaining` / re-reads | `get_item(Key=…, ConsistentRead=True)` |

**Reserve algorithm (bounded, 3 update attempts):** try the conditional
update. Success → `(True, float(cap-spent-reserved))` from the returned
`ALL_NEW` attributes (direct index). Conditional failure → consistent
re-read classifies: no item → `raise KeyError(task_id)`; `tool_use_id`
in `reservations` → `(True, float(remaining))` from the re-read (the
idempotent path — this is where Plan 03's sample diverges and is
superseded); otherwise, attempts remain → retry the update; attempts
exhausted → `(False, float(remaining))` from the last re-read. Each
retry is sound because a lost race means another write progressed; the
bound (3) caps pathological contention deterministically, with **no
sleep/backoff** (nondeterministic, untestable offline; rejected).

Linearization notes the coder need not re-derive: two concurrent
distinct-id reserves that together exceed the cap — exactly one wins the
condition (ACC-018). Two concurrent same-id reserves — one wins; the
loser's re-read sees the reservation → `(True, …)`. If the original
settles *between* the loser's failed update and its re-read, the loser
retries as a fresh reserve with its own amount — which is exactly the
in-memory outcome under the after-settle serialization (in-memory §5
pins the before-settle serialization). Both are legal; no outcome
outside the in-memory legal set is reachable.

**Settle algorithm (bounded, 3 attempts):** each attempt starts with a
consistent pre-read (the amount exists only in the map). No item or no
entry → return `None` (the unknown/double-settle no-ops). Otherwise
issue the pinned conditional update for that amount. Conditional failure
(concurrent twin settle, or remove+re-reserve) → next attempt re-reads
and re-classifies. After 3 failed attempts: final consistent re-read —
entry gone → return `None`; entry still present → `raise RuntimeError`
(message contains `"contention"`). **Recommendation:** accept this one
new failure mode, reachable only under >3-way contention on the same
`tool_use_id` and pinned by fault injection (§6). Rejected: unbounded
retry (livelock risk, untestable bound) and silently returning while a
reservation survives (money-state lie).

**`set_cap` race:** unconditional single-item update — concurrent caps
serialize in DynamoDB write order, last-writer-wins on `cap_usdc` only;
spent/reserved/reservations are never clobbered by `if_not_exists`. A
reserve racing the *first* `set_cap` either sees no item → `KeyError`,
or the created item → normal path; never a partial item, because
`set_cap`'s upsert writes all four attributes atomically.

**Conditional-failure detection (DECISION, §4): typed `ClientError`.**
Catch `botocore.exceptions.ClientError` only; treat as conditional iff
`exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"`;
any other `ClientError` code re-raises, and non-`ClientError` exceptions
are never caught. The test fake raises genuine `ClientError` instances
(§6), so the production exception path is exercised verbatim.

## 4. Client seam and dependencies

**DECISION (human gate 2026-12-11, §10 Q2 — supersedes the spec's original
zero-dep recommendation): `packages/shared-python` declares `boto3`,
landed by the coordinator/main agent as principal-S0 (shared pyproject +
root `uv.lock`), NOT by the coder in this slice. The seam stays a
constructor-injected low-level `boto3` DynamoDB client; tests stay fully
offline via a hand-written fake implementing that client surface. No
`moto`, no network/AWS anywhere.**

Dependency pin (exact, coordinator S0): add `"boto3>=1.35,<2"` to
`dependencies` in `packages/shared-python/pyproject.toml` — verbatim
mirror of `apps/buyer-api/pyproject.toml:9` — and regenerate the root
`uv.lock`. Current resolved versions are `boto3`/`botocore` 1.44.23
(via buyer-api, §0); the S0 regen is expected to add only the
shared-python → `boto3` edge and keep 1.44.23. Coordinator records the
resolved versions in the handoff; any version bump during regen is
stop-and-report, never silent (§7 S0 box, §8 precondition).

```python
from typing import Protocol

class DynamoClient(Protocol):
    def get_item(self, *, TableName: str, Key: dict, ConsistentRead: bool) -> dict: ...
    def update_item(self, *, TableName: str, Key: dict, UpdateExpression: str,
                    ConditionExpression: str | None = None,
                    ExpressionAttributeNames: dict | None = None,
                    ExpressionAttributeValues: dict | None = None,
                    ReturnValues: str | None = None) -> dict: ...
```

(protocol members may be stated with `...` bodies; exact annotation
spelling is the coder's, the keyword surface above is pinned. The
protocol is satisfied structurally by `boto3.client("dynamodb")`, the
low-level client the future composition root injects.)

**Exception detection — DECISION: import and catch the real
`botocore.exceptions.ClientError`** (the module's only AWS import):

```python
from botocore.exceptions import ClientError

except ClientError as exc:
    if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
        raise
    # conditional-failure path (§3)
```

Rationale, against the §0 inventory: the gate-approved `boto3`
declaration exists precisely so this module uses the real boto3/botocore
surface instead of simulating it — `botocore` ships pinned alongside
`boto3` (co-resolved in `uv.lock`), and the fake (§6) raises genuine
`ClientError`s, so tests exercise the exact production exception type
and `.response` shape. The rejected alternative (duck-typed
`.response` sniffing on a generic `except Exception`) was the right
shape only under the superseded zero-dep recommendation; as a permanent
design it catches unrelated programming errors and weakens the contract
now that the dep is declared. Import discipline unchanged in spirit
(`signer.py` precedent): the module imports `botocore.exceptions`
metadata only — **never `boto3`, never a session/client construction,
never credential/region reads at import time**; constructing the ledger
over a fake needs no AWS configuration at all (pin N3, §6). The injected
low-level **client** (not resource/Table) stays chosen because: kwargs
are exactly DynamoDB's (`Decimal` values mandatory — floats raise before
any network call, which *protects* the exact-arithmetic contract instead
of silently serializing floats through a resource serializer);
`ConsistentRead`/`ReturnValues` are explicit; and the composition root
satisfies it with `boto3.client("dynamodb")` unchanged. Also rejected:
`moto`-backed tests (the gate chose NOT moto — absent dep, heavy tree,
S0 churn beyond the single approved `boto3` edge; §6 fake substitutes).

Consequence stated plainly: the fake proves ledger logic over the exact
pinned wire contract, with genuine `ClientError`s; real-service
atomicity rests on DynamoDB's documented single-item conditional-update
guarantee, not on any test. That was equally true under `moto` (which
models, not proves, the service). A deployed-table smoke belongs to the
later wiring slice (§7).

## 5. Decimal handling

- Inputs: `Decimal(str(cap_usdc))`, `Decimal(str(amount))` — identical
  to `in_memory_ledger.py`. Never `Decimal(float_value)` directly.
- Wire values are always `Decimal` (`:cap`, `:amt`, `:zero`; `:empty` is
  `{}`), never `float`/`int` money. Settle passes the **stored** map
  `Decimal` through as `:amt` unchanged (no round-trip conversion).
- Reads: low-level client returns `Decimal` for Numbers; arithmetic is
  `Decimal` throughout; `float(...)` applied once, at the return
  boundary, exactly as in-memory. **No quantisation anywhere** (mirror
  §15 tenth/hundredth exactness; DynamoDB's 38-digit Number precision is
  unreachable from `Decimal(str(float))` inputs).
- The one float hazard — a mutant or edit passing raw `float` in
  `ExpressionAttributeValues` — is pinned two ways: literal wire
  assertions compare against `Decimal("…")` values, and the fake (§6)
  asserts `isinstance(value, Decimal)` for every numeric value it
  receives.

## 6. Test plan

**Recommendation: port the Plan 20 matrix, don't rewrite it.** Coder
copies `tests/test_ledger_hardening.py` bodies into the new test file,
changing only fixture/import (`InMemoryLedger()` →
`DynamoLedger(FakeDynamoClient())`) and applying adaptations A1–A4 plus
new Dynamo-only tests N1–N5. Same test function names where applicable,
so §2.1's pin column maps 1:1.

**Files (byte-identical mirror pair, distinct basenames — loop 2/2, §10):**
`packages/shared-python/tests/test_dynamo_ledger.py` (Plan 08 §2.1 home,
name unchanged) and `tests/test_dynamo_ledger_hardening.py`
(mutation-facing root mirror — required
because the mutation runner's stats collection has historically been
root-`tests/`-focused, Plan 20 precedent; the test gate collects both,
so duplication costs nothing and the pair must stay identical in the same
change set). The root file carries the `_hardening` suffix (precedent:
`test_oracle_hardening.py`, `test_ledger_hardening.py`) so the two files
have **distinct basenames**: under pytest's default prepend import mode,
identically named files collected in one invocation collide
("import file mismatch"). The global `--import-mode=importlib` fix was
rejected at the gate (§10 loop 2/2) — the combined §8 command runs under
default import mode, no flag.

**Adaptations to the ported matrix:**

- **A1 — §19 exotic ids split:** keep empty-string, unicode, padded, and
  str-subclass lifecycle cases; drop the `None` rows and the unhashable
  tests (`test_none_task_id_is_independent_of_normal_tasks`,
  `test_unhashable_task_id_raises_type_error_everywhere`,
  `test_unhashable_tool_use_id_reserve_raises_settle_is_noop`, and the
  `None` parametrize row of `test_exotic_task_id_full_lifecycle`) per the
  §2.1 typed-contract carve-out (Q3).
- **A2 — instance independence split:** in-memory §1's
  `test_ledger_instances_are_independent` becomes two pins: two
  `DynamoLedger` instances over **separate** fakes are independent
  (incl. `KeyError` on the other instance's task); two instances over
  the **same** fake+table share state (documented divergence from
  in-memory — a shared DynamoDB table is the point).
- **A3 — concurrency (§18, §19 race):** same thread/barrier structure
  against the fake (its lock models DynamoDB per-item atomic update —
  the fake's fidelity contract below); §18 keeps the exact 10-succeed /
  10-rejected assertions (distinct-id conditional failures can only occur
  once the cap is exhausted, so the 3-attempt bound cannot starve a
  winner). §19 set_cap/reserve race keeps its legal-outcomes assertion.
- **A4 — ACC-exact small cases added:** ACC-015 (cap 0.06, reserve/settle
  0.03 → 0.03, double-settle no-op), ACC-016, ACC-017, ACC-018 (cap 0.03,
  two concurrent 0.02 reserves → exactly one `(True, …)`, other
  `(False, …)`), ACC-019 (as listed in §2.1).

**Test fake (in the test file, both copies):** `FakeDynamoClient` —
in-memory `dict[(pk, sk)] → item`, `threading.Lock` around every
operation, deep-copied returns. `get_item` returns `{"Item": …}` or `{}`
and records calls. `update_item` (1) records kwargs, (2) asserts numeric
values are `Decimal`, (3) dispatches on the four pinned
`UpdateExpression` literals of §3 (unknown expression → `AssertionError`),
evaluating the two pinned conditions against the stored item and raising
a genuine `botocore.exceptions.ClientError({"Error": {"Code":
"ConditionalCheckFailedException", "Message": "fake conditional
failure"}}, "UpdateItem")` (the real production exception type, §4)
with **no mutation** on failure, (4) applies the SET/REMOVE effect
(incl. `if_not_exists` for `set_cap`, map entry create/remove for
reserve/settle). Fault injection: `fail_next_updates(n)` makes the next
n updates raise conditional failure without applying (drives retry and
contention branches). A mutant that alters an expression literal, an
attribute name, an arithmetic operand, or a value type therefore fails
dispatch/assertion/the matrix — the string-mutant surface is pinned by
literal assertions, not by trust in the fake. Tests import
`botocore.exceptions` (for the genuine `ClientError`) and nothing else
AWS: no `boto3`, no `moto`, no sessions, no network.

**New Dynamo-only tests:** N1 wire pins per op (exact §3 kwargs incl.
`ConsistentRead is True`, `Key`, expressions, conditions,
`ExpressionAttributeNames`, `Decimal` values, `ReturnValues`); N2 default
table name (`task-ledger` on a default-constructed ledger, seen by the
fake) and custom `table_name` override; N3 import/construction isolation,
amended for the §4 decision (subprocess with AWS credential/region env
stripped: import `shared_python.dynamo_ledger`, assert `'boto3'` and
`'moto'` not in `sys.modules` — `botocore` **is** expected, via the
`ClientError` import — and construct+exercise `DynamoLedger` over the
fake with no credentials/region/network; mirroring the buyer pin's
spirit: no session/client construction at import);
N4 conditional-failure classification via injection (reserve:
fail-then-reservation-present → `(True, …)`; failures exhausted with
capacity gone → `(False, …)`; settle: 3 injected failures with entry
present → `RuntimeError` matching `"contention"`, entry intact, later
settle works); N5 non-conditional failures propagate unchanged: a
genuine `ClientError` with a different `Error.Code`, and a non-
`ClientError` exception raised by the fake, both propagate out of
`reserve`/`settle`/`set_cap` (only the conditional `ClientError` is
handled, §3/§4); plus
`isinstance(DynamoLedger(fake), Ledger)` runtime-protocol pin.

**Mutation-scope note (corrected premise):** no `source_paths` expansion
exists to land — §0 verified the directory symlink already covers new
files, and coverage `source` likewise. Coordinator action is verify-only
(§8: `mutmut results` must actually list `dynamo_ledger` mutants; delete
the stale `mutants/` cache before evidence runs, Plan 20 §7). The
would-be brief change (adding a file path to `source_paths`) is rejected
as wrong-granularity; recorded as Q4. If — contrary to verification — a
run shows the module unmutated, that is a gate gap: STOP, escalate to the
coordinator with gate output, do not edit root `pyproject.toml` in-slice.

Model-written tests supplement this spec; they are not a substitute for
§8's commands (ADR 0005 item 3).

## 7. Scope guards

- **Allowed (coder diff):** create
  `packages/shared-python/src/shared_python/dynamo_ledger.py`; create
  `packages/shared-python/tests/test_dynamo_ledger.py`; create
  `tests/test_dynamo_ledger_hardening.py` (byte-identical content,
  distinct basename per §6/§10 loop 2/2). Nothing else.
- **Forbidden:** `apps/buyer-api/**` (no composition switch — buyer keeps
  its current ledger wiring), `in_memory_ledger.py` and every other
  `packages/**/src/**` file (incl. `shared_python/__init__.py`),
  `infra/**`, `features/**`, `scripts/gates/**`, `docs/plans/27*` edits by
  the coder. Root `packages/shared-python/pyproject.toml`/`uv.lock` are
  principal-S0 territory: the gate-approved `boto3` declaration (§4) is
  landed **only** by the coordinator (box below) — the coder must NOT
  edit either file in the slice diff, and any other perceived dependency
  need stops the slice for a gate decision, never a silent edit.
- **Out of scope / deferred:** deployment and real-table smoke; buyer-api
  composition (`boto3.client("dynamodb")` injection point); `moto` in any
  form (gate decision §10 Q2: NOT moto); BDD bindings for ACC-015…019
  (hardender/QA territory in a
  later slice); `__init__` export; `user-settings`/`product-catalog`/
  `coupons` consumers.

> **Coordinator (principal) S0 action item — integration precondition,
> NOT coder scope (§4/§10 Q2):** (1) add `"boto3>=1.35,<2"` to
> `dependencies` in `packages/shared-python/pyproject.toml` (mirrors
> `apps/buyer-api/pyproject.toml:9` verbatim); (2) regenerate the root
> `uv.lock` (`uv lock`), verify with `uv lock --check` + root-env sync,
> and record the resolved `boto3`/`botocore` versions in the handoff
> (expected: 1.44.23, unchanged — lock gains the shared-python → `boto3`
> edge only; any bump is stop-and-report); (3) land on `main` and merge
> into `slice/dynamo-ledger` before the architect/QA final gate runs
> (§8). Interim note: until (3), the slice branch's root env already
> resolves `boto3`/`botocore` via buyer-api, so the coder's offline tests
> run; but a standalone install of `shared-python` pre-S0 lacks the
> declared dep (module import of `botocore.exceptions` would fail) —
> hence (3) is a hard precondition for integration, owned here.

## 8. Exit criteria (binary; QA re-runs clean-context)

```bash
uv run pytest packages/shared-python/tests/test_dynamo_ledger.py tests/test_dynamo_ledger_hardening.py -q  # default import mode, no flag; offline, no AWS creds/network
./scripts/gates/test.sh        # PASS; coverage.txt shows dynamo_ledger.py at 100% branch coverage
./scripts/gates/mutation.sh    # PASS: survived=0 unchecked=0 (rm -rf mutants/ first); results list dynamo_ledger mutants
./scripts/gates/deps.sh        # PASS on the integrated branch (S0 boto3 edge merged, §7 box); contracts kept
./scripts/gates/complexity.sh  # no dynamo_ledger function at/over CRAP 10 (repo-wide pre-existing fails are baseline, §7/Plan 20 §7)
./scripts/gates/check.sh       # no new failures vs pre-slice baseline recorded at slice start
```

Plus QA PASS on diff + raw gate output (clean context, Plan 15). Any
surviving mutant claimed equivalent goes through the Plan 20 adjudication
path (documented proof, human decision) — thresholds never renegotiate
in-loop; 2 failed loops per cause → escalate to the human (§7).

**Integration precondition (§7 S0 box):** the deps/architect gates are
final only on the integrated branch (coordinator S0 `boto3` declaration
landed on `main` and merged into this slice). Pre-S0 runs rely on the
root env's buyer-api-resolved `boto3`/`botocore` (§0) and prove the coder
diff offline; they do not satisfy the deps gate's declared-dependency
check. QA receives the coordinator's recorded resolved versions with the
gate output.

## 9. Risks and open questions for the human gate

Recommendation first on each; approving the spec = approving D1–D5 (§1–§5)
as written (human freeze act, ADR 0005 item 3). **Outcomes recorded in
§10 (human gate 2026-12-11); Q2 below is the pre-gate recommendation,
superseded by §10/§4.**

- **Q1 — Item design (§2):** single item per task, `reservations` map
  attribute, Plan 08 attribute names (`cap_usdc`/`spent_usdc`/
  `reserved_usdc`). *Recommend: approve as written.* Alternative:
  per-reservation items + transactions (rejected: complexity without
  benefit at this scale); Plan 03 shorthand (rejected: cap outside item
  weakens the reserve condition).
- **Q2 — Zero-dep seam (§4), superseding the Plan 08/09/14 `moto`
  assumption:** duck-typed injected client + hand-written fake, no
  `boto3` declaration in shared-python, no `moto`. ACC-018's "Dynamo leg"
  is then fake-backed (logic over the pinned wire contract; real-service
  atomicity by DynamoDB guarantee, smoke deferred to wiring). 
  *Recommend: approve.* Alternative: gate a `moto` (and/or shared-python
  `boto3`) dependency as an S0 change — needs a version pin, lock churn,
  and coordinator serialization; say the word and this spec is amended
  before coding.
- **Q3 — Typed-id carve-out (§2.1):** `None`/unhashable ids excluded from
  the Dynamo matrix (no coercion, no guards); empty/unicode/padded/
  str-subclass included. *Recommend: approve.* Alternative: define a
  coercion/guard contract — new behavior needing its own freeze.
- **Q4 — Mutation scope correction (§0/§6):** verified directory symlink
  ⇒ no S0 `source_paths` change; coordinator verifies `dynamo_ledger`
  mutants appear in `mutmut results`. *Recommend: confirm.* This
  contradicts the slice brief's premise on inspected evidence
  (`readlink src/shared_python`, root `pyproject.toml:74-79`).
- **Q5 — Test file name:** `test_dynamo_ledger.py` (Plan 08 §2.1) in both
  homes vs Plan 14's `test_ledger_dynamo.py`. No `.feature` edit either
  way; ACC-015…019 legs are provided by these files' tests.
  *Recommend: `test_dynamo_ledger.py`.*
- **Q6 — Bounded contention escape (§3):** retry bound 3 everywhere;
  settle raises `RuntimeError("…contention…")` after 3 pinned failures
  with the reservation still present. *Recommend: approve.* Alternative:
  unbounded retry (rejected: livelock/untestable).

**Residual risks (accepted, recorded):** R1 fake-vs-service fidelity —
expression semantics (`REMOVE` leaving an empty map, `if_not_exists` on
the map attribute, condition evaluation order) are implemented in the
fake from the pinned contract and asserted as literals; a real-table
smoke at wiring time is the only true check, and §3's design avoids the
one genuinely tricky area (SET-clause self-reference snapshot semantics)
by pre-reading settle amounts. R2 — ACC-018 real-service leg unproven
until deployment (mitigated by §10 Q2's explicit acceptance). R3 — map-attribute
growth if a future flow parks many reservations per task (§2 bound).
R4 — injected `boto3` client thread-safety is the composition root's
property, not asserted here.

## 10. Gate decision record (human gate, 2026-12-11)

Loop-back 1/2 (cause: Q2 amendment) closed by this record + the §4/§6/§7/§8
amendments landing with it. Loop-back 2/2 (cause: duplicate-basename
collection) closed by the record below. Coordinator question labels are cross-referenced
where they renumber §9 (coordinator "Q3/Q4" = spec Q6/Q4).

| Spec §9 question | Gate outcome |
|---|---|
| Q1 — Item design (§2) | **Approved as-is** (coordinator Q1 "Approve as-is"). |
| Q2 — Client seam / dependencies (§4) | **Custom answer, verbatim: "escalate and ask main agent to add boto3 dep"** — i.e. escalate to the main agent/coordinator (principal-S0) to ADD the `boto3` dependency, superseding the spec's zero-dep fake-seam recommendation. NOT moto, NOT declared by the coder in-slice. Implemented as §4 + §7 S0 box: coordinator declares `"boto3>=1.35,<2"` in `packages/shared-python/pyproject.toml` + regenerates root `uv.lock` (expected resolved `boto3`/`botocore` 1.44.23, unchanged); seam = injected `boto3` low-level client, tests offline via fake; exception detection = genuine `botocore.exceptions.ClientError` (§4). |
| Q3 — Typed-id carve-out (§2.1) | **Approved as-is** (covered by coordinator Q1 "Approve as-is"). |
| Q4 — Mutation scope verify-only (§0/§6) | **Approved** (coordinator Q4): no `source_paths` change; coordinator verifies `dynamo_ledger` mutants appear. |
| Q5 — Test filename `test_dynamo_ledger.py` (§6) | **Approved** (part of coordinator Q1 "Approve as-is"); **amended by loop 2/2 below** — package file keeps `test_dynamo_ledger.py`, root mirror renamed `test_dynamo_ledger_hardening.py`. |
| Q6 — Bounded retry / settle `RuntimeError` (§3) | **Approved as specified** (coordinator Q3 "retry/RuntimeError: Approve as specified"). |

Everything not listed here is unchanged from the approved spec (item
design, pinned concurrency expressions, Decimal rules, test matrix, scope
guards, exit criteria), except the minimal consistency amendments §10 Q2
forced in §0, §1, §3, §6 (N3/N5/fake exception), §7, and §8.

**Loop 2/2 record (cause: duplicate-basename collection, 2026-12-11).**
Option (a) — a global `--import-mode=importlib` S0 change — was
**REJECTED by the coordinator (verified on `main`)**: it produced 10
collection errors in the buyer/seller/gates suites, which rely on
prepend import mode. Option (b) adopted instead: the root mirror is
renamed `tests/test_dynamo_ledger.py` →
`tests/test_dynamo_ledger_hardening.py` (precedent
`test_oracle_hardening.py`/`test_ledger_hardening.py`), while
`packages/shared-python/tests/test_dynamo_ledger.py` keeps its name;
the two files' contents stay byte-identical. Amended accordingly: §6
mirror naming, §7 allowed-file list, §8 combined command
(`uv run pytest packages/shared-python/tests/test_dynamo_ledger.py
tests/test_dynamo_ledger_hardening.py -q`, default import mode, no
flag), and the header loop note. (§0 cites only the package file name,
which is unchanged.) Acceptance is unchanged — same matrix, same
content, distinct basenames.
