# 47 — Seller gate logging: facilitator discard reasons to structured logs (working spec)

> **Status: APPROVED (gate recorded by `gauntlet_main`, 2026-12-12).**
> Human authorization relayed in the coordinator brief: proceed;
> delivery (commit + push branch `slice/seller-gate-logging` + PR to
> `main` on QA pass, never push `main`, never merge) is authorized,
> and the brief IS the gate approval for D1–D6 as recommended in §4.
> Zero-delta frozen disposition (§2/D5) approved on that basis. The
> coder implements §3/§5 under this record.
> Authority: ADR 0005 (pinned gates only truth; frozen human acceptance
> before coding; author ≠ reviewer), ADR 0001 (oracle sole price truth;
> `commit_order` carries no prices — untouched), Plan 42 D7 + §9
> (register gate reason-logging as the immediate follow-on slice,
> realizing the §5 tail-note caplog pin), Plan 40 §7.4 (its "quotes the
> facilitator `invalidReason` via seller logs" claim is inaccurate
> against current code — this slice makes it true after landing),
> Plan 18 §2.3 (gate order proof → replay → verify → settle; fail-closed
> 402, ACC-063), Plan 15 (handoff template, §10), Plan 19 §1 (branch +
> PR-only delivery), Plan 41 §1 / Plan 44 (aggregate-gates baseline
> caveat, §8).
> Provenance: `gauntlet_specifier`, 2026-12-12; branch
> `slice/seller-gate-logging`; loop count: 1 (initial spec). Inventory
> re-verified this session against this worktree (read-only).
> Slice allowlist (proposed): `apps/seller-api/src/seller_api/main.py`
> (logging lines + logger import only),
> `apps/seller-api/tests/**` (new `test_gate_logging.py` + fake
> extension in `conftest.py`), `tests/test_seller_hardening.py`
> (root mutation mirror), this plan.
> Forbidden: `features/**` (zero delta, D5), `packages/**`,
> `apps/buyer-api/**`, `benchmarks/**`, `infra/**`, root
> `pyproject.toml` / `uv.lock`, `scripts/**`, `.kilo/**`, any key value
> anywhere (repo/docs/chat/logs).

**Human goal:** when the facilitator verify or settle fails, the seller
gate today discards `invalid_reason` / `invalid_message` /
`error_reason` / `error_message` (and any exception) and returns a bare
402, so an operator cannot tell a forged proof from a drained
facilitator from a CDP 401 (Plan 42 D7/§9 risk 3). Log those reason
fields — and exception type/message — at each failure exit, as
structured records on the standard module logger. Externally visible
behavior is otherwise **identical**: same statuses, bodies, headers,
gate order, and call counts; **no field added to any wire response**.
Offline gates stay the only acceptance truth (ADR 0005).

## 1. Inventory (verified 2026-12-12, this worktree)

### 1.1 Gate code today (`apps/seller-api/src/seller_api/main.py`)

| Fact | Anchor |
|---|---|
| `VerifyResult` carries `is_valid`, `requirements`, `invalid_reason`, `invalid_message`, `payer` | `:443-449` |
| `SettleResult` carries `success`, `response_header`, `error_reason`, `error_message` | `:452-457` |
| Adapter `verify`/`settle` faithfully pass reasons/messages through (incl. adapter-originated `undecodable_payload`); transport exceptions propagate | `:566-600` |
| `_check_payment`: no-proof → 402 (`:653-654`), replay → 402 (`:657-658`), verify exception → 402 (`:659-662`), then one combined branch `result is None or not result.is_valid or not _requirements_match(...)` → 402 (`:663-668`). **No reason is read, nothing is logged** | `:645-669` |
| `_settle_or_402`: settle exception → 402 (`:679-682`); `result is None or not result.success` → 402 (`:683-684`). **No reason is read, nothing is logged** | `:672-685` |
| Imports at top are stdlib + fastapi/x402 only; **no `import logging`, no logger anywhere in the file** | `:17-47` |

### 1.2 Logging house style in `apps/` (grep-verified)

Zero `logging.getLogger` / `logger.` usage in any `apps/` source file.
The only `import logging` occurrences in the repo are in tests
(`apps/seller-api/tests/test_facilitator_adapter.py:10`,
`tests/test_seller_hardening.py:12`), used for `caplog` levels. There
is therefore **no existing house logger pattern to copy** inside the
seller; §3.2 pins the standard pattern as new house style for this
module. The seller also has no logging configuration today (no
handlers, no `basicConfig`) — importing the module must stay
configuration-free (library-style; the host owns config).

### 1.3 Test seams today

- `apps/seller-api/tests/conftest.py:26-62`: `FakeFacilitator`
  ( scripted `FacilitatorPort`). Params today: `verify_valid`,
  `verify_requirements`, `verify_exc`, `settle_success`,
  `settle_header`, `settle_exc`. Hardcoded: invalid ⇒
  `invalid_reason="forged_proof"`, no `invalid_message`; settle fail ⇒
  `error_reason="settle_failed"`, no `error_message`. **No
  result-`None` modes.**
- `apps/seller-api/tests/test_payment_verify.py`: pins the wire side of
  every leg below (402 shape, settle-never-called, replay-once) — the
  rows §5 builds on without modifying their assertions.
- `tests/test_seller_hardening.py:62-107`: a **separate local**
  `FakeFacilitator` copy (root mirror; mutmut collects only root
  `tests/`). It already has `verify_none_result`,
  `verify_none_requirements`, `settle_none_result` flags the apps
  fake lacks, and the same hardcoded `"forged_proof"` /
  `"settle_failed"` reasons. The mirror deliberately duplicates the
  fake rather than importing the apps `conftest` (module-basename
  collision under prepend collection — see the local-fake rationale
  in `test_facilitator_adapter.py` C6 rows); this slice extends both
  copies identically (§3.4) and adds no third fake class.

## 2. Frozen disposition (DRAFT — zero delta)

**Zero delta. No new, amended, or retired frozen scenario.**
Rationale (same shape as Plan 42 §2): logging is operator-side
observability **below** the wire. Every frozen seller ACC asserts
status/body/headers and facilitator call counts through the
`FacilitatorPort` seam; none asserts log output, and the 402 body,
`PAYMENT-REQUIRED` header, resource bodies, and `PAYMENT-RESPONSE`
header are byte-identical by construction (§3 — log calls sit
immediately before the existing `return _x402_response(...)` exits and
change no return value). `features/**` is therefore **forbidden** in
this slice, and no Gherkin delta is proposed. The leg/level/field
pins live in supplement tests (§5), killed by mutation (§6), like
Plan 42's precedence pins.

## 3. Slice content

### 3.1 Failure legs in scope (pinned)

Exactly seven legs emit one record each, at the moment the gate
decides 402. The current combined verify branch (`:663-668`) and the
settle branch (`:683-684`) are decomposed into the legs below with
**identical short-circuit order and outcome** (`result is None` is
tested before any attribute access, exactly as today): a request
reaches at most one leg, and every leg returns the same
`_x402_response(route_name, seller_address)` as today.

| Leg | `gate_event` | Fires when | Reason fields logged |
|---|---|---|---|
| L1 | `verify_exception` | `facilitator.verify` raises (`:659-662` catch) | `exc_type`, `exc_message`; all reason fields `None` |
| L2 | `verify_no_result` | verify returns `None` | all reason fields `None`; event alone distinguishes it (no attribute access on `None`) |
| L3 | `verify_invalid` | `result.is_valid` is `False` (any requirements state) | `invalid_reason`, `invalid_message` verbatim |
| L4 | `verify_requirements_mismatch` | `is_valid` is `True` but `_requirements_match(result.requirements, expected)` is `False` (incl. `result.requirements is None`) | `invalid_reason`, `invalid_message` verbatim — normally both `None` on a valid verdict; logged as-is, never synthesized |
| L5 | `settle_exception` | `facilitator.settle` raises (`:679-682` catch) | `exc_type`, `exc_message`; all reason fields `None` |
| L6 | `settle_no_result` | settle returns `None` | all reason fields `None` |
| L7 | `settle_failed` | `result.success` is `False` | `error_reason`, `error_message` verbatim |

Precedence notes, pinned: L2 before L3/L4 (a `None` result has no
`is_valid`); L3 before L4 (an invalid verdict with mismatched
requirements is `verify_invalid`, matching today's `or` order);
L4's reasons are whatever the result carries — in production a valid
verdict carries `None`/`None`, so the record's diagnostic content is
the event itself ("facilitator said valid, requirements differed");
the mismatched-field detail and the requirements objects are **not**
logged (§3.3 denylist). Adapter-originated failures
(`undecodable_payload` from `HttpFacilitatorAdapter`) flow through
L3/L7 with their reason strings — correct, they are discard reasons
at the gate like any facilitator verdict.

**Out of scope legs — no record, pinned by negative tests (§5 N1–N3):**

- **No-proof** (`_read_proof` returns `None`, incl. empty/whitespace
  headers, `:653-654`): no facilitator call happened, there is no
  reason field to surface, and an unpaid browse/retry is routine
  client behavior — logging it would be pure volume an attacker can
  inflate unauthenticated. Unpaid ≠ failure.
- **Replay** (`check_and_record` returns `False`, `:657-658`):
  excluded because this slice's scope is facilitator discard reasons
  (D7); a replay rejection carries no facilitator reason/message/
  exception, and its only useful identifier is the proof hash, which
  §3.3 forbids logging. A route-only record would add noise for what
  is usually an innocent client retry. Revisit only as its own
  decision, never piggybacked here.
- **Success legs** (verify pass, settle pass, 200 paths): no record.
  Logging successes would double log volume on the happy path and
  tempt alerting on noise; the `PAYMENT-RESPONSE` header already
  evidences success.

### 3.2 Logger, level, and record shape (pinned)

- **Logger:** module-level `logger = logging.getLogger(__name__)` in
  `main.py` (stdlib `import logging` in the top import block), i.e.
  logger name **`seller_api.main`**. No handler/`basicConfig` added;
  importing the module configures nothing. `create_app` signature and
  all other behavior unchanged.
- **Level:** **`WARNING` for all seven legs** (uniform). Rationale:
  the seller ships with no logging config, so `INFO` records would be
  invisible under the default root level in production — the exact
  silent-401 blindness D7 exists to fix — while `ERROR` over-signals
  routine client-forged proofs and would pollute operator alerting.
  `WARNING` is the visible-by-default level for "expected but
  operator-relevant rejection".
- **Call form:** lazy %-formatting only (no f-strings/concatenation in
  the log call), one call per leg, immediately before the existing
  `return _x402_response(...)`. The existing `except Exception:
  # noqa: BLE001` clauses gain `as exc` and keep their comments and
  fail-closed returns; the compact `return` shape becomes
  log-then-return with no other statement added. No `exc_info`
  (traceback explicitly **not** attached: `type(exc).__name__` +
  `str(exc)` carry the diagnostic value without stack noise or the
  captured-frame surface; tests pin `record.exc_info is None`).
  A small private log-helper(s) inside `main.py` is permitted if the
  decomposition would otherwise breach CRAP < 10 (§8) — helper shape
  is coder/cleaner territory; the pinned strings/fields below are not.
- **Message templates** (exact; `%s` args in the order shown):

  | Legs | Template |
  |---|---|
  | L2/L3/L4 | `payment gate verify rejected route_name=%s gate_event=%s invalid_reason=%s invalid_message=%s` |
  | L1 | `payment gate verify exception route_name=%s gate_event=%s exc_type=%s exc_message=%s` |
  | L6/L7 | `payment gate settle rejected route_name=%s gate_event=%s error_reason=%s error_message=%s` |
  | L5 | `payment gate settle exception route_name=%s gate_event=%s exc_type=%s exc_message=%s` |

- **Structured fields:** every record also carries `extra={...}` with
  this uniform schema (values `None` where a leg has no such field):

  ```python
  {
      "route_name": route_name,          # ROUTE_PRICES key, e.g. "shipping_quotes"
      "gate_event": <leg event string>,  # §3.1 table
      "invalid_reason": ..., "invalid_message": ...,
      "error_reason": ...,   "error_message": ...,
  }
  ```

  Exception legs (L1/L5) additionally carry `"exc_type":
  type(exc).__name__` and `"exc_message": str(exc)`; non-exception
  legs must **not** carry `exc_type`/`exc_message` keys. The message
  is the human-readable rendering visible under default formatting;
  the `extra` fields are the machine-readable contract — tests pin
  both (§5). Exactly **one** record per failed request.

### 3.3 Secret-safety policy (decision D2 — read before implementing)

**Decision: facilitator-supplied reason/message/exception strings
pass through verbatim. Seller-held secret values are never logged.**
No redaction, allowlist, or truncation is applied to
`invalid_reason` / `invalid_message` / `error_reason` /
`error_message` / `str(exc)`.

Justification: (i) these strings *are* the diagnostic payload D7
exists to surface — a reason enum or a facilitator 401 message is
useless if dropped, and an allowlist would silently lose every
future facilitator reason code (the next silent-401 class);
(ii) reason codes are short enum-like tokens and messages are
written by the facilitator/CDP transport about *its* verdict, not
buyer-controlled input; (iii) logs are operator-side only (never
wire — §5 asserts reason strings are absent from responses), and
log custody/retention is an operator responsibility, same class as
the facilitator's own dashboard.

**Hard denylist — never logged on any leg, no exceptions:**
the proof payload in any form (raw `X-PAYMENT` / `PAYMENT-SIGNATURE`
header value, decoded `PaymentPayload`, signature, `authorization`
dict), the SHA-256 `proof_hash` (a correlator for the proof),
`Authorization` / CDP headers or JWTs, `CDP_API_KEY_ID` /
`CDP_API_KEY_SECRET` values or any other env secret, key material,
and the `PaymentRequirements` objects (expected or returned).
**`payer` is excluded**: not a reason field, usually `None` on the
invalid legs that matter, and it would add per-payer correlation to
logs for zero diagnostic gain on the failure legs.

**Residual risk, stated knowingly:** verbatim `str(exc)` trusts the
facilitator client stack (lib/httpx/SDK) not to embed header or
credential material in exception text. Current paths do not (Plan 42
§3.3 names-only discipline; lib errors carry status/URL-class text),
and the alternative (type-only logging) was rejected because it
deletes the 401-vs-unreachable distinction that is this slice's
entire purpose. If a future facilitator error format is found to
echo credentials, the fix is a redaction decision at that time —
not pre-emptive opacity here. Sentinel tests (§5) pin the
seller-held classes; they cannot prove vendor strings clean on
unscripted paths, and no test claims otherwise.

### 3.4 Fake extension (preferred approach — pinned)

Extend **both existing fakes in place**, identically; do not add a
third fake class in the logging tests (drift risk, Plan 42 §5
duplication margin):

- `apps/seller-api/tests/conftest.py` `FakeFacilitator`: add optional
  keyword fields `invalid_reason: str | None = None`,
  `invalid_message: str | None = None`, `error_reason: str | None =
  None`, `error_message: str | None = None`, plus
  `verify_none_result: bool = False` and `settle_none_result: bool =
  False` (mirroring the hardening fake's existing flags, closing the
  current divergence).
- Semantics (back-compatible): an explicit non-`None` scripted field
  wins verbatim and is returned regardless of the valid/success
  flag; when unset, legacy defaults hold byte-for-byte — invalid ⇒
  `invalid_reason="forged_proof"`, messages `None`; settle fail ⇒
  `error_reason="settle_failed"`, message `None`; valid/success ⇒
  reasons `None`. `verify_none_result` / `settle_none_result`
  short-circuit-return `None` (counting the call first), exactly as
  the hardening fake does today.
- `tests/test_seller_hardening.py` `FakeFacilitator`: add the four
  reason/message fields with the same semantics/defaults (its
  none-result flags already exist). Existing rows in both files keep
  passing unmodified — defaults are the contract.

### 3.5 What does not change

Gate order (proof → replay → verify → settle), replay recording
before verify, `_x402_response` bodies/headers, `_paid_response`,
adapter selection/passthrough (Plan 42), `create_app` signature,
`/offers`, prices, and all call counts. The diff to `main.py` is
confined to: top-of-file `import logging` + module logger, `as exc`
bindings, the §3.1 branch decomposition, and the seven log calls.
No new dependency (`logging` is stdlib; root `pyproject.toml` /
`uv.lock` untouched).

## 4. Human decisions (recommendation-first)

- **D1 — Legs and out-of-scope.** *Recommend §3.1 exactly*: seven
  facilitator-failure legs logged (exception / no-result /
  invalid-or-failed / requirements-mismatch on verify; exception /
  no-result / failed on settle); no-proof, replay, and success legs
  emit nothing, pinned by zero-record negatives. Alternative: also
  log replay (rejected: no facilitator reason exists, identifier is
  the forbidden proof hash). Alternative: merge no-result into
  invalid/failed (rejected: a `None` verdict is a port-contract
  break, not a facilitator verdict — the distinct event is the
  diagnostic).
- **D2 — Secret policy.** *Recommend §3.3*: verbatim passthrough of
  facilitator reason/message/exception strings; hard denylist for
  seller-held secrets; `payer` and proof hash excluded; no
  `exc_info`. Alternative: reason-code-only logging (rejected:
  loses the operator message that distinguishes 401/float/kind —
  Plan 42 §7 debugging needs it). Alternative: redaction/truncation
  (rejected: opaque, untestable against future reason codes;
  residual vendor-string risk accepted knowingly, §3.3).
- **D3 — Logger/level/shape.** *Recommend §3.2*: `seller_api.main`
  via `logging.getLogger(__name__)`, uniform `WARNING`, four pinned
  message templates, uniform `extra` schema + exception-only
  `exc_type`/`exc_message`, exactly one record per failure.
- **D4 — Fake extension.** *Recommend §3.4*: extend both existing
  fakes identically with back-compatible defaults; no new fake
  class; no cross-suite import (basename-collision precedent).
- **D5 — Frozen disposition.** *Recommend zero delta* (§2): no
  `features/**` edits, no hardender feature delta, no re-freeze;
  human acknowledges wire-identity at this gate. (Approval recorded
  by principal in header, 2026-12-12.)
- **D6 — Delivery.** Branch `slice/seller-gate-logging`: commit +
  push branch + `gh` PR to `main` on QA PASS + gates, executed by
  the principal under the relayed authorization; never push `main`,
  never merge (Plan 19 §1).

## 5. Offline test plan (supplement; frozen ACCs remain acceptance)

All offline: `create_app` + `TestClient` with the scripted fakes,
zero network. Coder owns `apps/seller-api/tests/test_gate_logging.py`
(new file) + the `conftest.py` fake extension (§3.4); root-mirror
rows go in `tests/test_seller_hardening.py` (§6 killers). Capture
with `caplog.at_level(logging.WARNING, logger="seller_api.main")`
and filter records to that logger.

**Shared wire-identity helper** (every leg row): status `402`;
`error == "Payment required"`; single accept with the route's exact
amount; `extensions == {"seller": TEST_SELLER, "network":
"eip155:84532"}`; `PAYMENT-REQUIRED` header decodes to the body;
resource keys (`coupons`/`best_coupon`/`options`) absent; and the
scripted reason/message/exception sentinels **and** the proof
sentinel absent from `response.text` and every response header
value (logging must never reach the wire). Existing call-count pins
(verify once, settle never on verify legs; settle once on settle
legs) are re-asserted per row.

**Sentinels (distinct values per field, so field-swap mutants die):**
proof header value `sentinel-proof-do-not-log-…`, reason codes
`sentinel_invalid_reason_…` / `sentinel_error_reason_…`, messages
`sentinel-invalid-message-…` / `sentinel-error-message-…`, exception
message `sentinel-exc-message-…` (distinct per leg family where the
table says so). Disposition per §3.3: proof sentinel **absent** from
`caplog.text`, every `record.getMessage()`, and every `extra` value
on **every** leg; reason/message/exception sentinels **present
verbatim** in both the message and the matching `extra` field (this
presence is what pins the verbatim policy against a redaction
mutant).

| # | Home | Pins |
|---|---|---|
| L1 | `test_gate_logging.py` | `verify_exc=RuntimeError(<exc sentinel>)`, proof sentinel header → wire helper; exactly 1 record, name `seller_api.main`, level `WARNING`, `exc_info is None`; `gate_event="verify_exception"`, `route_name="shipping_quotes"`, `exc_type="RuntimeError"`, `exc_message` = sentinel verbatim in field + message; four reason fields `None`; proof sentinel absent; settle calls `[]` |
| L2 | same | `verify_none_result=True` → 1 record, `gate_event="verify_no_result"`, reason fields `None`, no `exc_*` keys, proof sentinel absent, wire helper |
| L3 | same | `verify_valid=False` + scripted `invalid_reason`/`invalid_message` sentinels → `gate_event="verify_invalid"`, both fields verbatim in `extra` and message, `error_*` fields `None`. **Parametrized over all three routes** (GET aggregator / POST applicable / POST shipping) asserting `route_name` equals the route key per row — kills a hardcoded-route mutant |
| L4 | same | (a) `verify_valid=True` + `mismatched_requirements(amount="9999")`, reasons unset → `gate_event="verify_requirements_mismatch"`, `invalid_reason is None`, `invalid_message is None`, wire helper; (b) same mismatch + scripted `invalid_reason`/`invalid_message` sentinels → both fields verbatim on the mismatch leg (kills a hardcode-`None`-on-mismatch mutant). `verify_requirements=None` shape covered by the hardening fake's existing none-requirements row pattern — add the logging assertion there if the mirror row needs it (M4) |
| L5 | same | valid verify, then `settle_exc=RuntimeError(<exc sentinel>)` → 1 record, `gate_event="settle_exception"`, `exc_type`/`exc_message` verbatim, reason fields `None`, proof sentinel absent, wire helper |
| L6 | same | `settle_none_result=True` (valid verify) → `gate_event="settle_no_result"`, reason fields `None`, no `exc_*` keys, wire helper |
| L7 | same | `settle_success=False` + scripted `error_reason`/`error_message` sentinels → `gate_event="settle_failed"`, both fields verbatim in `extra` and message, `invalid_*` fields `None`, wire helper |
| N1 | same | No proof header (and empty-header variant) → 402, **zero** `seller_api.main` records at `WARNING`+ |
| N2 | same | Same proof twice: first → 200, second → 402 (replay); **zero** records across both requests |
| N3 | same | Successful paid request → 200; **zero** records |
| M1–M7 | `tests/test_seller_hardening.py` | Mirror of L1–L7 (one row per leg, reusing the local extended fake + `build_client`): each asserts count == 1, logger name, `WARNING`, exact `gate_event`, the leg's reason/exc fields verbatim, and proof-sentinel absence. These are the mutation killers (§6); N-rows mirrored at least for replay (N2) |

`caplog` text assertions must read the rendered message
(`record.getMessage()` / `caplog.text`), not `record.msg` alone, so
a mutant that drops the %-args while keeping `extra` (or vice versa)
dies on one side or the other.

## 6. Mutation scope (hardender)

Repo mutation gate PASS required at hardender exit (ADR 0005);
mutmut collects root `tests/`, so the M-rows are the killers.
Named mutants and their killing tests:

| Mutant | Killed by |
|---|---|
| Log call deleted (per leg, ×7) | L1–L7 / M1–M7 record-count == 1 |
| `gate_event` string swapped (verify↔settle, invalid↔mismatch, no-result↔failed) | exact `gate_event` assert per leg |
| Wrong field logged (reason↔message swap; `invalid_*` fed from `error_*` or vice versa; hardcode `None` on L4) | distinct sentinels per field, asserted on the exact `extra` key; L4(b) |
| `route_name` hardcoded/misbound | L3 three-route parametrization + `route_name` assert on every leg |
| Level `WARNING` → `INFO`/`ERROR` | `levelno == logging.WARNING` assert per leg |
| Logger renamed (not `__name__` / `seller_api.main`) | `caplog` logger filter + `record.name` assert |
| Message %-arg order swapped (`reason`/`message`, `type`/`exc_message`) | exact `getMessage()` assert per template family |
| Proof logged instead of/in addition to reason | proof sentinel absent on every leg; reason sentinel present |
| `result is None` guard dropped/reordered (attribute on `None`) | L2/L6 (would raise out of the gate instead of 402) |
| Requirements-mismatch leg folded into invalid (event lost) | L4 `gate_event` assert |
| Log added to no-proof/replay/success legs | N1/N2/N3 zero-record asserts |
| `exc_info=True` attached / `exc_type` from `str(type(exc))` | `record.exc_info is None`; `exc_type == "RuntimeError"` exact |

No mutation claim is made for stdlib `logging` internals or for
facilitator-side message content (vendor strings, §3.3). Gate
minimum: **0 survived** in seller scope.

## 7. Operator note (post-landing; no runbook change in this slice)

After landing, Plan 42 §7 step-4 diagnosis gains the seller-log
source its D7 gap lacked: a `verify_exception` record's `exc_message`
localizes CDP 401/transport failures, `verify_invalid` quotes the
facilitator `invalidReason`/`invalidMessage` (making Plan 40 §7.4's
claim true), and `settle_failed` quotes `errorReason`/`errorMessage`.
Operators read host logs; agents run nothing live in this slice.

## 8. Exit criteria

(1) L1–L7 + N1–N3 rows pass in full; every pre-existing seller and
hardening row passes unmodified (fake defaults byte-identical).
(2) Wire identity: §5 wire helper holds on every leg; `features/**`,
`packages/**`, `apps/buyer-api/**`, `benchmarks/**`, `infra/**`,
`scripts/**`, root `pyproject.toml`/`uv.lock` untouched (diff
stat = allowlist only). (3) Proof/`payer`/hash sentinels absent on
every leg; reason/exception sentinels present verbatim (D2).
(4) Mutation **0 survived** in seller scope + deps + duplication +
coverage/CRAP gates PASS verbatim at hardender exit, CRAP < 10
strict on the touched functions (decomposition helper allowed, §3.2)
— scoped green minimum; the pre-existing aggregate lint/complexity
FAILs (Plan 41 §1 baseline, still recorded in Plan 44: lint FAIL,
complexity FAIL on `benchmarks/` rows) may keep the full `/gates`
exit at 1 and must be **reported as such with verbatim counts**,
never quoted as slice failures, never hidden, and no new
lint/complexity finding may appear in touched files. (5) QA
clean-context PASS on diff + raw gate output. (6) Delivery only
after QA PASS + gates: commit branch `slice/seller-gate-logging`,
push branch only, `gh` PR to `main`, no merge — executed by the
principal under the relayed authorization (D6).

## 9. Out of scope & risks

**Out:** no-proof/replay/success logging (D1); redaction/truncation
machinery (§3.3); logging configuration/handlers (host-owned);
facilitator adapter changes (Plan 42 landed selection/passthrough
untouched); requirements-diff detail on L4; payer/proof-hash
correlation fields; buyer/smoke changes; any `features/**` delta;
agent-run live calls of any kind.

**Risks:**
1. **Verbose facilitator messages** — a downstream message could be
   long or contain operator-sensitive internal detail; accepted
   under verbatim passthrough (§3.3) with log custody on the
   operator. No truncation pin exists to regress.
2. **Vendor exception strings** — the documented residual risk of
   `str(exc)` verbatim (§3.3): a future lib/SDK error format echoing
   headers would leak into logs. Mitigation is vigilance at upgrade
   time (sentinel rows make any *seller-side* regression loud).
3. **Log volume** — one `WARNING` per failed paid attempt;
   unauthenticated attackers can force verify attempts only by
   presenting proofs (replay-cached), so volume tracks real gate
   traffic. No rate limiting in scope.
4. **CRAP growth** in `_check_payment`/`_settle_or_402` from the
   branch decomposition — ceiling is < 10 strict (ADR 0005);
   §3.2 permits a private helper, cleaner-verified.
5. **Mirror drift** — two `FakeFacilitator` copies (§3.4): the
   extension must land identically in both, or M-rows stop mirroring
   L-rows; reviewer checks the pair in one diff.
6. **Rollback** — unset = revert the branch (no config surface was
   added); logs simply stop. No env flag to strand.

## 10. Handoff

```
goal: docs/plans/47-seller-gate-logging.md ONLY (this working spec);
  no code, no features edits, no tests, no live calls
acceptance: none applied — zero-delta frozen disposition drafted in §2
  for human acknowledgment (D5); seller ACCs unaffected by construction
diff: this plan file only (slice implementation after principal
  confirms the relayed human gate approval record — PROVISIONAL)
gates: none run (spec-only); evidence was read-only source reads
  (seller main.py gate + VerifyResult/SettleResult, conftest and
  test_payment_verify FakeFacilitator seams, test_seller_hardening
  header/fake, apps-wide logging grep — no logger exists today)
loops: 1 (initial spec)
pending: principal transcribes the relayed human gate approval
  (proceed + D6 delivery authorization) into the slice record,
  lifting PROVISIONAL; D1–D4 as recommended in §4
next (not in slice): coder implements §3 on branch
  slice/seller-gate-logging (allowlist in header); Plan 42 §7 live
  proof then gains seller-log diagnosis per §7 above
risks: verbatim vendor exception strings (§3.3 residual); CRAP growth
  in gate functions; mirror-fake drift; log volume on failed attempts
```
