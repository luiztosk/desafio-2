# 35 — Live smoke script `scripts/smoke_live_x402.py` (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1=A (executor verbatim) + D2–D8 as recommended** (incl. env/secret refusal matrix §3.2). Persisted by `gauntlet_main`. No `.feature` file is changed by this document.
> Authority: ADR 0001 (oracle sole price truth; `commit_order` carries no
> prices), ADR 0003 (published vs live 402; signer refuses before signing),
> ADR 0005 (pinned deterministic gates; frozen human acceptance before
> coding; author ≠ reviewer), frozen ACC-001…066 (Plan 14) — **none
> touched, no delta proposed**.
> Provenance: `gauntlet_specifier`, 2026-12-11; base `main` @ `1e321ab`;
> branch `slice/live-smoke-script`; loop count 0.
> Slice allowlist (principal-verified): **new**
> `scripts/smoke_live_x402.py`, **new** `tests/test_smoke_live_x402.py`
> (root mirror), **this plan only**. Forbidden:
> `apps/**`, `packages/**`, `features/**`, `infra/**`, root configs,
> `scripts/gates/**`. **No live network in gates/tests; no key material
> anywhere.**

**Human goal:** a manual, operator-run smoke script that exercises the
real buyer→seller x402 path against a *deployed* seller (free `/offers`
→ unsigned 402 → reserve → signer verify → sign once → signed retry →
settle evidence), with a **dry-run default that touches nothing**. The
script must be honest about the one thing it cannot yet do live (§1.3):
the buyer KMS proof is **not** an EIP-712 ExactEVM authorization, so a
live facilitator will very likely reject it. This spec decides how that
gap is surfaced (D1) instead of hidden.

## 1. Inventory (verified 2026-12-11, this worktree)

### 1.1 Seller (`apps/seller-api/src/seller_api/main.py`)

| Fact | Anchor |
|---|---|
| `GET /offers` free: `{routes[{route,price_usdc,coverage,refresh}],currency:"USDC",network:"eip155:84532",seller}` from single-source `ROUTE_PRICES` (0.01/0.03/0.02) | `:52,60-72,503-518` |
| Paid: `GET /agregador/cupons` 0.01, `POST /loja/cupons/aplicaveis` 0.03, `POST /entregas/cotacoes` 0.02; unpaid ⇒ 402 `PaymentRequired` v2 + `PAYMENT-REQUIRED` header | `:389-400` |
| Proof read: non-empty `PAYMENT-SIGNATURE` else `X-PAYMENT` | `:403-410` |
| Gate order: proof → replay → facilitator `verify` (re-checked vs expected) → handler → `settle`; settle fail/exception ⇒ resource withheld, 402 | `:427-467` |
| 200 carries `PAYMENT-RESPONSE` **iff** the settle result carried a header (encoding failure ⇒ absent) | `:470-474,367-383` |
| Env: `SELLER_ADDRESS` (default `0x00…00`), `FACILITATOR_URL` (default lib `https://x402.org/facilitator`); asset literal `"USDC"` (Plan 18 V6) | `:54,328-331,487-496` |

### 1.2 Buyer (`apps/buyer-api/src/buyer_api/`)

| Fact | Anchor |
|---|---|
| `PaidCallExecutor{guard_core, signer, transport, recorder, payer=0x00…00}`: reserve → unsigned → non-402 = error+release → 402 body-first parse (`pay_to` normalized) → `verify_accepts` → sign once → retry with **both** `PAYMENT-SIGNATURE`+`X-PAYMENT` → 200 settles in ledger, returns **resource body only (headers discarded)** | `paid.py:281-378` |
| Request builders + inputs: `aggregator_request`/`applicable_request`/`shipping_request`, `AggregatorCouponsInput` etc. | `paid.py:162-212` |
| `TOOL_PRICES_USDC {aggregator_coupons 0.01, store_applicable_coupons 0.03, shipping_quotes 0.02}`; `BudgetGuardCore.reserve_for/settle_for` over a ledger, cap read only via ledger by `task_id` | `hooks.py:26-30,56-108` |
| `Signer.verify_accepts`: reserved==published==live on scheme/amount/asset/network/`pay_to`; `build_x402_header` signs exactly once, returns lib-encoded `PaymentPayload(payload={"signature": <hex>})` | `signer.py:172-246` |
| `KmsSignerAdapter(key_id)` — `ECC_SECG_P256K1`, `MessageType=DIGEST`, `ECDSA_SHA_256`, lazy boto3; env read at import: `X402_KMS_KEY_ID`, `SELLER_ADDRESS` (default `0x00…00`) — **script must pass explicit args, never rely on import-time constants** | `signer.py:46-47,118-170` |
| Deps: `x402==2.31.0` **base only** (no `[evm]` extra); seller `x402[fastapi]==2.31.0` | `apps/*/pyproject.toml:10` |

**Ledger API** (`packages/shared-python/.../in_memory_ledger.py`):
`set_cap(task_id, cap_usdc: float)`, `reserve(task_id, tool_use_id, amount)
-> (bool, remaining)`, `settle(task_id, tool_use_id, success,
was_cancelled)`, `remaining(task_id) -> float` (`0.0` for unknown task).
Script wiring: `InMemoryLedger.set_cap(task_id, price)` per run (§3.3).

### 1.3 The signer gap — probe evidence (2026-12-11, read-only, nothing installed)

`signer.py:19-29` (Plan 23): the KMS signature is over
`sha256(canonical payload dict)` (`sign_payment_payload`, `:204-208`),
**NOT** an EIP-712 ExactEVM authorization; live-facilitator compatibility
is explicitly **not claimed**; `EthAccountSigner`/raw keys rejected
(ADR 0003). Probe in the root env (`uv run python`, x402 **2.31.0**
importable via buyer+seller workspace dev deps — no install performed):

- Base surface OK: `PaymentPayload{x402_version,payload,accepted,resource,
  extensions}`, `PaymentRequirements{scheme,network,asset,amount,pay_to,
  max_timeout_seconds,extra}`, `x402.http` encode/decode helpers.
- `x402.mechanisms.evm.exact.*` **fails**: `ImportError: EVM mechanism
  requires ethereum packages. Install with: pip install x402[evm]`.
- Installed source (read, not imported) pins the live shape option B
  would need: `ExactEvmScheme.create_payment_payload` builds
  `authorization{from,to,value,validAfter,validBefore,nonce}` (+32-byte
  nonce, `valid_before = now+max_timeout`), signs the **EIP-712 digest**
  (`build_typed_data_for_signing`, domain `name/version/chainId/
  verifyingContract=asset`), payload =
  `{authorization:{from,to,value,validAfter,validBefore,nonce},
  signature:"0x…65-byte…"}`; facilitator side classifies 65-byte
  canonical low-`s` signatures over `hash_eip3009_authorization`.

Three blockers make B **impossible inside this slice's allowlist**:
(1) it needs the `[evm]` extra (`eth_abi`/`eth_utils` keccak) — a
buyer/root dep change, both forbidden here, and stdlib `hashlib.sha3_256`
is NIST SHA-3, **not** Keccak-256 (hand-rolled Keccak rejected);
(2) the seller's accepts carry asset literal `"USDC"` and no
`extra{name,version}` — the EIP-712 domain (contract address, token
name/version) must be resolved facilitator-side (`get_asset_info`
fallback exists in installed source, unimportable/untested here);
(3) KMS returns a DER ECDSA signature; Ethereum needs `r‖s‖v` — recovery
id `v` is not in DER and must be derived (ecrecover both parities vs the
payer address), none of which exists in the current signer. **No live
spend is expected or claimed under the recommended option A (§4 D1).**

### 1.4 Gate scope (verified — the script sits outside most gates)

| Gate | Scope (anchor) | Covers this slice? |
|---|---|---|
| test | `coverage run -m pytest -q --ignore=mutants` from root (`test.sh:12`); coverage `source` = `packages/{shared,sim}/src, apps/{buyer,seller}/src, benchmarks` (`pyproject.toml:42-50`) | **`tests/test_smoke_live_x402.py` is collected and run**; script lines are **not** in coverage source (execute ≠ counted) |
| lint | `ruff check apps packages benchmarks` (`lint.sh:7`) | **No** — neither `scripts/` nor `tests/` |
| complexity/CRAP | `crap.py SOURCE_DIRS` = buyer/seller/shared/sim src + benchmarks (`crap.py:20-26`) | **No** (`scripts/` absent) |
| mutation | `source_paths = src/{shared_python,sim_data,seller_api,buyer_api}` (`pyproject.toml:73-79`) | **No** — claim none |
| duplication | jscpd over `apps packages benchmarks` (`duplication.sh:8`) | **No** |

Quality is therefore assured by §5's offline predicate tests (run by the
test gate) **plus** coder-discipline manual re-runs recorded in the PR
(`ruff check` on both new files — the gate cannot see them). The gap is
**noted, not fixed, in this slice** (gate/config edits forbidden); a
future slice may add `scripts/` (+ `tests/`) to lint/coverage scope
(D8). No gate result for this slice may be quoted as covering the
script's own lines.

## 2. Frozen-acceptance disposition

**Zero Gherkin deltas; no ACC touched.** The script is a manual
operator tool, not acceptance. Its offline tests *supplement* the
already-bound legs they exercise through real classes (ACC-025
`/offers` shape, ACC-026/027 402→200, ACC-031…034/065 signer+executor,
ACC-016/021 guard) — those tags stay bound by their existing homes
(Plan 14); this slice's tests claim **no** ACC execution. Oracle
(`compute_final_price`) is never called by the script (ADR 0001);
prices come only from `TOOL_PRICES_USDC` reserve + live-402 compare
(ADR 0003).

## 3. Slice content

### 3.1 CLI shape (D2, D3)

`uv run python scripts/smoke_live_x402.py [--dry-run | --live]
[--route …] [--seller-base-url URL] [--buyer-wallet-address ADDR]
[--kms-key-id ID]` — import-safe module (`main(argv=None) -> int`,
`if __name__ == "__main__": raise SystemExit(main())`; tests load it via
`importlib.util.spec_from_file_location`). Flags/env (CLI wins over env):

| Input | Env fallback | `--live` requirement |
|---|---|---|
| seller base URL | `SELLER_BASE_URL` | **Explicit, non-empty** (flag or env); no silent localhost default in live |
| payer wallet | `BUYER_WALLET_ADDRESS` | **Required**, `0x`+40 hex, **refuse zero** `0x00…00` (case-insensitive) and the executor placeholder |
| KMS key id | `X402_KMS_KEY_ID` (existing signer env) | **Required non-empty**; passed explicitly to `KmsSignerAdapter(key_id=…)` |
| expected seller (`pay_to`) | `SELLER_ADDRESS` (existing) | If set, must equal `/offers.seller` (checked before the paid call); unset ⇒ `/offers.seller` is the expectation — but zero-seller from `/offers` ⇒ refuse |
| facilitator URL | `FACILITATOR_URL` | **Informational only** in this slice (printed in preflight; the executor never calls a facilitator — the seller does). Default shown: `https://x402.org/facilitator` |

`--dry-run` is the **default** (neither flag ⇒ dry-run); `--live` +
`--dry-run` together ⇒ argparse refusal (exit 2). **No `--route` in this
slice** (D2): the paid step is hardcoded to the cheapest, body-less
`aggregator_coupons` (`AggregatorCouponsInput(limit=20)`); other routes
need pinned sample cart/postal inputs and are deferred. No flag or env
accepts key material, ever (§3.2).

### 3.2 Safety design (D5)

- **Dry-run:** zero network, zero KMS/key reads, zero
  transport/signer construction (returns before any factory is touched).
  Prints the would-be sequence: `GET /offers`, unsigned
  `GET /agregador/cupons?limit=20`, signed retry sketch naming both
  headers (`PAYMENT-SIGNATURE`, `X-PAYMENT`) with placeholder
  `<redacted-proof-not-built-in-dry-run>`, resolved config with secrets
  shown as present/missing booleans only (never values for key id).
  Refuses (exit 2) if a raw-key env is present — same as live.
- **Live preflight refusals (exit 2, nothing sent, nothing signed):**
  missing/empty base URL, payer, or KMS key id; zero/malformed payer;
  `--kms-key-id` shaped like key material (`^(0x)?[0-9a-fA-F]{64}$`);
  any of `PRIVATE_KEY`, `EVM_PRIVATE_KEY`, `ETH_PRIVATE_KEY`,
  `PRIVATE_KEY_HEX`, `MNEMONIC`, `SEED_PHRASE` present in env (name
  printed, **value never printed**); unknown CLI args (argparse exit 2 —
  `--private-key …` cannot be smuggled).
- **Signer construction (live):** only
  `Signer(kms_signer=KmsSignerAdapter(key_id), seller_address=expected,
  key_id=…)`; the live builder (`build_live_components`) **refuses a
  non-`KmsSignerAdapter` port** (`isinstance` check) — fake ports exist
  only behind the test seam (§5), unreachable from the CLI (no flag
  selects them). Tests pin this refusal.
- **Exit codes:** `0` = dry-run complete, or live settled-with-evidence
  (§3.3); `1` = smoke abort (offers drift, blocked, price mismatch,
  unsigned≠402, retry≠200, 200 without settle evidence, KMS/transport
  exception — printed as `ABORT: <cause>`, never a traceback claim);
  `2` = refusal/usage. `--help` exits 0 (argparse).

### 3.3 Live flow (option A — executor verbatim)

1. **Preflight** (§3.2 refusals) → build `InMemoryLedger`,
   `BudgetGuardCore(ledger)`, `InMemoryMismatchRecorder`, recording
   transport wrapper (script-local decorator over
   `HttpxSellerTransport(base_url)` capturing last status+headers —
   needed because `execute` discards headers, `paid.py:378`),
   `PaidCallExecutor(guard_core, signer, transport, recorder,
   payer=BUYER_WALLET_ADDRESS)`.
2. **`GET /offers`** via the same transport (before any reserve/sign):
   require 200 and exact pins — chosen route present,
   `price_usdc == float(TOOL_PRICES_USDC["aggregator_coupons"])`,
   `currency=="USDC"`, `network=="eip155:84532"`, `seller` non-zero and
   (if `SELLER_ADDRESS` env set) equal to it. Any drift ⇒ abort exit 1,
   **KMS calls == 0, ledger untouched**.
3. **Ledger:** `task_id = uuid4().hex`, `tool_use_id = uuid4().hex`;
   `ledger.set_cap(task_id, 0.01)` (cap == published price: the minimum
   that proves reserve→settle accounting; D3-note in §4).
4. **`executor.execute("aggregator_coupons", task_id, tool_use_id,
   aggregator_request(AggregatorCouponsInput(limit=20)))`** — real
   reserve → unsigned 402 → `verify_accepts` → sign once → signed
   retry. **Expected live outcome under A:** facilitator verify rejects
   the sha256-KMS proof ⇒ seller withholds the resource (402) ⇒
   executor releases the reservation and returns an error result ⇒
   script prints `ABORT: retry_status_402 … no spend: settle was
   withheld by the seller`, exit 1. The smoke still proves
   offers→402→reserve→sign→retry→fail-closed-abort end to end.
5. **Settle evidence (strict, D6):** exit 0 only if the captured retry
   is 200 **and** carries a non-empty `PAYMENT-RESPONSE` header
   (case-insensitive) — the seller emits it only after a successful
   settle (`main.py:470-474`). 200 without the header ⇒ exit 1
   (`settled-not-evidenced`); resource body is printed either way.
   Abort also on: blocked-budget result, `price_mismatch` result
   (recorder count printed), unsigned≠402 error result.

Seams for tests (no CLI reachability): pure functions
`parse_config(argv, env)`, `preflight_refusals(config, env)`,
`dry_run_lines(config)`, `parse_offers(body, expected_seller)`,
`build_live_components(config, transport=None, signer_port=None)`
(live refusals apply when called from `main`), and
`run_smoke(config, transport, signer_port) -> int` used by `main`
(with real transport/KMS) and by tests (fakes).

## 4. Human decisions (recommendation-first)

- **D1 — Live signer: A / B / C.** *Recommend **A** for this slice:*
  reuse `PaidCallExecutor` verbatim; `--live` documents the expected
  verify-reject (facilitator rejects the sha256 proof ⇒ seller 402 ⇒
  abort without settling/spending); zero new deps; fits the allowlist.
  **B** (script-local EIP-712 ExactEVM builder over
  `KmsSignerAdapter` DIGEST signing) is the real fix but is a **future,
  separately-gated slice**: it needs the `[evm]` dep (+lock), EIP-712
  domain resolution for asset literal `"USDC"`, and DER→`r‖s‖v`
  recovery-id derivation (§1.3), each needing probe evidence first
  (scratch-env `[evm]` probe + facilitator `/verify`-only check against
  a deployed seller) before any settle is attempted. **C** (stop after
  unsigned-402 + facilitator `/verify` only) is **not** a standalone
  option — `/verify` needs a payload, so C only becomes meaningful as
  B's pre-probe diagnostic; as a slice it would re-prove what A's retry
  already proves. *Human may instead defer the whole slice until B is
  scoped — recorded here so that choice is explicit, not silent.*
- **D2 — Route choice.** *Recommend:* no `--route` this slice;
  `aggregator_coupons` only (cheapest, no body/sample-input surface).
  Alternative: add `--route` now with pinned sample inputs for the two
  POST routes (extra fixture surface; defer).
- **D3 — Config precedence/requirements.** *Recommend:* CLI > env >
  (live: refuse if absent) for base URL, payer, KMS key id; ledger cap
  == published price (0.01). Alternatives: env-only (no CLI overrides);
  larger cap (proves less, risks more).
- **D4 — `FACILITATOR_URL`.** *Recommend:* informational-only this
  slice (printed, never used by the script). Alternative: wire it now
  for a future verify-only mode (dead config until B/C exists).
- **D5 — Dry-run raw-key refusal.** *Recommend:* refuse in dry-run too
  (one refusal matrix, both modes; dry-run with a dirty env fails loud
  instead of looking clean).
- **D6 — Settle evidence.** *Recommend:* strict — exit 0 requires 200 +
  non-empty `PAYMENT-RESPONSE`; 200 alone is `settled-not-evidenced`
  exit 1. Alternative: trust 200 (rejected: seller withholds resource
  on settle-fail, but header absence on encode-failure is then
  indistinguishable from a fake/misconfigured seller).
- **D7 — Exit codes.** *Recommend:* 0/1/2 per §3.2. Alternative: binary
  0/1 (loses the refusal-vs-abort distinction operators need).
- **D8 — Gate-gap.** *Recommend:* note-only in this slice (Plan 35 §1.4
  + PR body); no `scripts/gates/**`, config, or pyproject edits.
  Alternative (future slice): add `scripts/` and root `tests/` to
  lint/coverage/CRAP scope — needs its own gate review (Plan 19 rules).

## 5. Test plan — `tests/test_smoke_live_x402.py` (offline, supplement)

All offline: fake transport (scripted replies, call log), fake
`KmsSignerPort` counting calls (through the **real** `Signer` +
`BudgetGuardCore` + `PaidCallExecutor` + `InMemoryLedger`), autouse
fixture blocking `socket.create_connection`/`socket.socket.connect`
(AssertionError) so accidental network fails loudly. **Never** constructs
`HttpxSellerTransport`/`boto3` except to assert live/dry-run paths do
not call the factories (monkeypatch-raise). Script loaded by path
importlib; importing it must perform zero transport/KMS calls.

| # | Test | Pins |
|---|---|---|
| T1 | `--help` | `main(["--help"])` → `SystemExit(0)` |
| T2 | dry-run default | `main([]) == 0`; stdout names `GET /offers`, unsigned aggregator request, both proof header names, redacted placeholder; transport factory never called; works with **all** envs unset |
| T3 | dry-run refusals | raw-key env present ⇒ exit 2 (value not printed); `--live --dry-run` ⇒ exit 2 |
| T4 | live refusal matrix (parametrized) | missing base URL / payer / KMS key id, zero payer, malformed payer, 64-hex KMS id, each raw-key env, fake signer port to live builder ⇒ exit 2, transport calls == 0, KMS calls == 0 |
| T5 | offers pins | valid `/offers` ⇒ proceed; price drift, wrong network/currency, missing route, `SELLER_ADDRESS` env ≠ `offers.seller`, zero seller ⇒ abort exit 1 **before** reserve (transport calls == 1, KMS == 0, `remaining` untouched) |
| T6 | happy offline path (fake facilitator semantics) | scripted offers→402→200+`PAYMENT-RESPONSE`: exit 0; call order offers→unsigned(**no** proof headers)→retry(**both** headers, same proof); KMS calls == 1; ledger `remaining == 0.0` (cap 0.01 spent); recorder == 0 |
| T7 | expected-A abort path | scripted offers→402→retry **402**: exit 1, reservation released (`remaining == 0.01` restored), recorder == 0, no settle claim in output |
| T8 | mismatch path | accepts amount drift ⇒ exit 1, KMS == 0, retry never sent, recorder == 1, remaining restored (ACC-034 leg, supplement) |
| T9 | blocked path | injected ledger with cap < price (run-seam) ⇒ exit 1, zero transport paid calls, KMS == 0 |
| T10 | unsigned≠402 | unsigned 200 ⇒ exit 1 error result, KMS == 0 |
| T11 | 200 without settle evidence | retry 200, no `PAYMENT-RESPONSE` ⇒ exit 1 `settled-not-evidenced` (D6) |
| T12 | import safety + socket block | module import and every test above run under the socket-blocking fixture; KMS/transport factories untouched at import |

Every refusal/abort predicate above gets its own killing assertion
(counts, remaining, call order) — these are the mutation fodder the
test gate actually runs, since the script itself is outside mutation
scope (§1.4). Frozen-suite non-regression is asserted by the existing
suite, not re-claimed here.

## 6. Exit criteria + PR evidence

Slice exit (scoped-green, ADR 0005 values): (1) `tests/test_smoke_live_x402.py`
green under the root test gate; (2) manual
`uv run ruff check scripts/smoke_live_x402.py tests/test_smoke_live_x402.py`
clean, output recorded in the PR (gate-missed scope, §1.4 — discipline,
not a gate claim); (3) `git status`/`git diff --stat` shows **only**
the three allowlisted paths; (4) **no live run claimed** — PR quotes
verbatim `--help` and dry-run output (placeholder values only) and one
refusal example (`--live` with envs unset ⇒ exit 2). A human-run
`--live` transcript may be attached by the operator later; it counts as
evidence only with `PAYMENT-RESPONSE` shown (D6), and under option A
the *expected* transcript is the T7 abort shape. Distinct clean-context
reviewer on diff + raw gate output (Plan 15); specifier-authored §5
tests are supplement, never sole acceptance.

## 7. Out of scope & risks

**Out:** any `apps/**`/`packages/**` change (incl. making the buyer
signer EIP-712-capable), `[evm]` dep or lock changes, facilitator
`/verify`-only mode (C), route choice beyond aggregator (D2), gates/
config edits to cover `scripts/` (D8), deployed-seller provisioning,
wallet funding, CI wiring of the script, frozen-feature deltas.

**Risks:**
1. **Live verify-reject is expected, not a bug out** — under A a
   `--live` run almost certainly ends `ABORT: retry_status_402`. The
   script's `--help`/dry-run text and this plan must say so plainly;
   quoting an A-run as "live payment works" would be an overclaim
   (Plan 23 §7 R2 precedent).
2. **Funded wallet:** a real `--live` settle/spend (only possible once B
   exists) requires the KMS key's address funded with Base Sepolia USDC
   (faucet) for ≥0.01 — and `BUYER_WALLET_ADDRESS` must be **that**
   address (the script cannot derive it from a key id); mismatch ⇒
   facilitator rejects even a well-formed B payload.
3. **Deployed seller required:** no deployed URL is invented here;
   `SELLER_ADDRESS` must match the deployed seller's configured pay_to
   or the signer refuses (`pay_to` mismatch) — by design (ADR 0003).
4. **Asset literal:** seller accepts carry `"USDC"`, not the contract
   address (Plan 18 V6) — a live facilitator may reject on asset
   resolution alone, independent of the signature shape. B's probe
   must answer this before any settle attempt.
5. **Gate blindness:** script lines escape lint/coverage/CRAP/mutation/
   duplication (§1.4). Mitigated only by §5 tests + manual ruff evidence;
   residual risk stands until a future scope slice (D8).
6. **Import-time env trap:** `signer.py` snapshots `X402_KMS_KEY_ID`/
   `SELLER_ADDRESS` at import (`:46-47`); a script relying on those
   constants would silently test stale env. Pinned: explicit args only
   (§3.2), T4/T5 cover the mismatch legs.
7. **Header-evidence gap:** `PAYMENT-RESPONSE` may be absent after a
   real settle if header encoding fails seller-side
   (`main.py:374-377`) — D6 then reports `settled-not-evidenced`
   (false negative, fail-safe direction; accepted).

## 8. Handoff

```
goal: docs/plans/35-live-smoke.md ONLY (this spec); no code/tests/features
acceptance: none — no frozen ACC touched, no Gherkin delta proposed
diff: this plan file only (slice implementation = scripts/smoke_live_x402.py
  + tests/test_smoke_live_x402.py, after human gate)
gates: none run (spec-only); probe was read-only (uv run import + installed
  source read; nothing installed)
loops: 0
pending: human gate on D1 (recommend A; B deferred to future gated slice;
  C not standalone) + D2–D8 as recommended in §4
risks: live verify-reject expected under A; funded KMS wallet + deployed
  seller + asset-literal resolution are operator/future-slice concerns;
  script outside lint/coverage/CRAP/mutation scope (§1.4, D8)
```
