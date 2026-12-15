# 40 — Facilitator wiring: contract asset + domain extra + script-local EIP-712 signer (working spec)

> **Status: APPROVED at human gate 2026-12-12** — freeze delta §2
> (incl. ACC-026 binding + conftest `BOUND_ACC_TAGS`), D1 signer
> deviation (§3.3, Plan 38 D1–D5 DECIDED 2026-12-12), and dependency
> decision D6′ (`x402[evm]` + sanctioned `uv.lock` regen) all approved
> as spec'd. Persisted by `gauntlet_main`. No `.feature` or code file is
> changed by this document; hardender applies §2 only.
> Authority: ADR 0005 (pinned gates only truth; frozen human acceptance
> before coding; author ≠ reviewer), ADR 0003 (signer refuses before
> signing; KMS seam — deviation scoped in §3.3), ADR 0001 (oracle sole
> price truth; `commit_order` carries no prices), Plan 38 (investigation:
> blockers B1–B3 probed; D1–D5 decided), Plan 35 (live-smoke script),
> Plan 18 (seller lifecycle), Plan 23/28 (buyer signer), Plan 15 (role
> protocol, loop caps), Plan 19 §2 (parallel slices).
> Provenance: `gauntlet_specifier`, 2026-12-12; base `main` @ `b9ccfb8`;
> branch `slice/facilitator-wiring`; loop count: 1 (specifier bounce,
> step-cap, prior invocation). Inventory re-verified this session
> against this worktree + pinned `.venv` `x402==2.31.0` source.
> Slice allowlist (principal-verified): `apps/seller-api/**`,
> `apps/buyer-api/**`, `scripts/smoke_live_x402.py`, test mirrors
> (`apps/*/tests/**`, `tests/**`), `.env.example`, this plan;
> `features/005-x402_seller_and_signer.feature` + `features/steps/**` +
> `features/conftest.py` **only** the approved §2 delta (hardender).
> Forbidden: `packages/**`, `infra/**`, `scripts/gates/**`, root configs
> (except sanctioned `uv.lock` regen, D6′), any private-key value anywhere.

**Human goal:** make this repo's seller+buyer pass the live x402.org
facilitator on Base Sepolia (`eip155:84532`) by fixing the three probed
blockers (Plan 38 §3.5): **B1** buyer proof is not an EIP-712
authorization, **B2** wire `asset:"USDC"` is not a contract address,
**B3** no EIP-712 domain `extra{name,version}`. First live settle proof
is a **human-run** manual script (Plan 38 D4) — agents never run live,
never settle, never handle a key value. Offline gates stay the only
acceptance truth (ADR 0005); the runbook (§7) is operator evidence.

## 1. Inventory (verified 2026-12-12, this worktree)

### 1.1 Seller (`apps/seller-api/src/seller_api/main.py`)

| Fact | Anchor |
|---|---|
| `NETWORK="eip155:84532"`, `USDC="USDC"` literal, `MAX_TIMEOUT_SECONDS=3600` | `:52-55` |
| `payment_requirements_for`: `PaymentRequirements(scheme="exact", asset=USDC, amount=10000/30000/20000, pay_to=seller, max_timeout_seconds=3600)` — **no `extra`** | `:79-89` |
| `GET /offers` free: `currency=USDC`, `network`, `seller`, routes/prices — **no asset field** | `:725-740` |
| `HttpFacilitatorAdapter`: URL arg → `FACILITATOR_URL` → lib default `https://x402.org/facilitator`; lazy `HTTPFacilitatorClientSync`; undecodable ⇒ invalid, transport errors propagate to gate (402) | `:499-510, 505-554` |
| `_requirements_match`: scheme/amount/asset/network/pay_to — **no extra leg today** | `:584-595` |
| `create_app` resolves seller from `SELLER_ADDRESS` env (default zero) | `:706-710` |

Seller needs **no transport change** (Plan 38 P6: pinned lib client
already talks to x402.org keyless). Deps: `x402[fastapi]==2.31.0`, no
`[evm]` — seller never needs EVM crypto (facilitator verifies).

### 1.2 Buyer (`apps/buyer-api/src/buyer_api/`)

| Fact | Anchor |
|---|---|
| `EXPECTED_ASSET="USDC"`, `EXPECTED_NETWORK="eip155:84532"` | `signer.py:48-49` |
| `_first_mismatch` order amount → asset → network → pay_to; `_mismatch_message` per field | `signer.py:73-97` |
| `verify_accepts` ADR 0003 three-way: unknown → reserved≠published → no-exact → first fully matching | `signer.py:172-202` |
| `build_x402_header`: `PaymentPayload(payload={"signature": <KMS hex>})`, requirements `asset=USDC`, **no extra**; KMS sha256 over canonical payload, **NOT EIP-712** (module docstring) | `signer.py:19-29, 204-246` |
| `paid._normalize_entry` **drops `extra`** on dict and object paths | `paid.py:218-243` |
| `parse_accepts` body-first, `PAYMENT-REQUIRED` header fallback; executor reserve→unsigned→verify→sign-once→retry both headers | `paid.py:259-275, 331-378` |

Production KMS signer is **unchanged in this slice** except refusal
checks + asset/extra consistency (D2′/D3′). KMS EIP-712 is a later slice
(Plan 38 D1). Deps: `x402==2.31.0` base only (`apps/buyer-api/pyproject.toml:10`).

### 1.3 Smoke script today (`scripts/smoke_live_x402.py`, Plan 35 D1=A)

KMS live path: `--kms-key-id`/`X402_KMS_KEY_ID` required in live;
`build_live_components` refuses non-`KmsSignerAdapter` ports (`:313-336`);
`run_smoke` does offers-first (`parse_offers` pins, signing==0 on drift)
then constructs `Signer(seller_address=expected_seller)` after offers
(`:416-420`); D6 exit 0 only on 200 + non-empty `PAYMENT-RESPONSE`;
exits 0/1/2. `RAW_KEY_ENVS` (PRIVATE_KEY/EVM_PRIVATE_KEY/ETH_PRIVATE_KEY/
PRIVATE_KEY_HEX/MNEMONIC/SEED_PHRASE) refused by name both modes, values
never printed (`:56-63,194-236`). This slice **replaces** the live KMS
path with the script-local EIP-712 path (§3.3) — the D1 deviation.

### 1.4 Pinned lib facts (`.venv` source read; eth deps absent)

- `x402/mechanisms/evm/default_assets.py:39-47`: Base Sepolia USDC =
  `0x036CbD53842c5426634e7929541eC2318f3dCF7e`, name `USDC`, version `2`
  (Plan 38 §3.4 on-chain correction of human-supplied `...CF7c`).
- `x402/mechanisms/evm/exact/client.py:69` `ExactEvmScheme.create_payment_payload`;
  `:245` `_sign_authorization`: domain `{name,version from requirements.extra,
  chainId:84532, verifyingContract:asset}`, `TransferWithAuthorization`,
  `validAfter="0"`, `validBefore=now+max_timeout`, 32-byte CSPRNG nonce,
  65-byte low-s signature `0x…`.
- `types.py:502` `AUTHORIZATION_TYPES`, `:514` `DOMAIN_TYPES` — confirmed.
- `signers.py:70` `EthAccountSigner` imports `eth_account` **and** `web3`
  at module top — hence the `[evm]` extra cost (§3.4/D6′).
- `x402[evm]` METADATA: `eth-abi>=5`, `eth-account>=0.13`, `eth-keys`,
  `eth-utils>=4`, `web3>=7.15`. **Probe reconfirmed**: `eth_account`,
  `eth_abi`, `web3` are ABSENT from the root env (`ImportError` on
  `x402.mechanisms.evm.exact.client`). No install performed in spec.

### 1.5 Frozen/binding state (`features/005`, `:14,29,75,89-92,132`)

ACC-026/031/032/065 pin `asset USDC` (B2 freeze friction, Plan 38 D2).
ACC-026 has **no bdd steps** and is absent from `BOUND_ACC_TAGS`
(`features/conftest.py:47-100`): the scenario collects as SKIP; its
execution today is the `apps/seller-api/tests/test_402_response.py`
mirror. §2 binds it for real in this slice (hardender). ACC-025 stays
unbound (unchanged shape, `currency=USDC` kept, §3.1).

## 2. Frozen disposition + freeze delta (DRAFT — human freezes at gate)

**Minimal delta; no new frozen scenario.** The extra-refusal leg (buyer
refuses missing/wrong `extra` before signing) is pinned by supplement +
mutation tests only (Plan 38 D3 buyer leg) — the human may optionally
request a new row at the gate, but the recommendation is **no**. Until
the human freezes this table, status stays "live-incompatible by frozen
design" (Plan 38 §8.6), not a bug. Hardender applies feature + bindings
**only after approval**, in this slice; coder never edits `features/**`.

### 2.1 Exact textual delta — `features/005-x402_seller_and_signer.feature`

| # | Line (today) | Replacement (exact) |
|---|---|---|
| F1 | `:14` `Given the seller network is eip155:84532, the asset is USDC and the seller address is configured` | `Given the seller network is eip155:84532, the asset is the Base Sepolia USDC contract 0x036CbD53842c5426634e7929541eC2318f3dCF7e and the offers currency is USDC, and the seller address is configured` |
| F2 | `:29` `…asset USDC, amount <amount>…` | `And the accepts entry has scheme exact, network eip155:84532, asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e, amount <amount> and pay_to the seller address and extra with name USDC and version 2` |
| F3 | `:75` ACC-031 `asset USDC` | `asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e` (rest of step unchanged) |
| F4 | `:89` ACC-032 row `99999 \| USDC \| …` | `99999 \| 0x036CbD53842c5426634e7929541eC2318f3dCF7e \| eip155:84532 \| the seller address` |
| F5 | `:90` ACC-032 USDT row | **unchanged** (wrong-asset refusal) |
| F6 | `:91` ACC-032 row `20000 \| USDC \| eip155:1 \| …` | `20000 \| 0x036CbD53842c5426634e7929541eC2318f3dCF7e \| eip155:1 \| the seller address` |
| F7 | `:92` ACC-032 row `20000 \| USDC \| eip155:84532 \| a different address` | `20000 \| 0x036CbD53842c5426634e7929541eC2318f3dCF7e \| eip155:84532 \| a different address` |
| F8 | *(new row after `:92`)* | `20000 \| USDC \| eip155:84532 \| the seller address` — literal-asset regression for B2 (step parser receives the bare token `USDC` as `{asset}`) |
| F9 | `:132` ACC-065 `asset USDC` | `asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e` (rest unchanged) |

ACC-025 `:23` ("currency USDC") and ACC-027/028/029/030/033/034/063/064
wording are **untouched**. Amounts, network, `pay_to`, prices unchanged.

### 2.2 Binding delta (hardender, same slice, only after freeze)

- `features/steps/seller_steps.py:101` premise: the Background step
  template gains the currency clause — binding asserts the `{asset}`
  param `== seller_main.USDC_ASSET` (new constant, D1′) and (if the
  template names it) currency `== seller_main.USDC`; retire the
  `asset == seller_main.USDC == "USDC"` assertion.
- `features/steps/seller_steps.py:163` `_assert_paid_once`: assert
  `seen.asset == expected.asset == seller_main.USDC_ASSET` **and**
  `seen.extra == expected.extra`.
- **NEW ACC-026 steps** in `seller_steps.py` mirroring
  `apps/seller-api/tests/test_402_response.py`: unpaid call per route →
  HTTP 402, `x402_version=2`, `error="Payment required"`, accepts entry
  scheme `exact`, network `eip155:84532`, asset contract const, amount
  per examples, `pay_to` seller, `extra == {"name":"USDC","version":"2"}`.
- `features/conftest.py`: add `"ACC-026"` to `BOUND_ACC_TAGS` —
  **flagged here for explicit human approval in the freeze delta**
  (principal-resolved: amended ACC-026 must pass BY EXECUTION).
- `features/steps/buyer_steps.py` `_record_accepts` (`:371-380`): attach
  `"extra": {"name": "USDC", "version": "2"}` to every recorded entry.
  ACC-032 refusal rows still fire on amount/asset/network/pay_to first
  (D2′ order) — attaching correct extra does not affect them; ACC-031/
  ACC-065 passing entries now satisfy the extra leg. ACC-033 entry
  (`:472`, asset literal `USDC`, scheme `upto`): **keep as-is** — the
  no-exact-scheme refusal fires before any asset/extra check; noted so
  the hardender does not "fix" it silently.
- Hardender greps all `"USDC"` asset literals in `features/steps/**`
  and updates only the sites above; fake-facilitator `expected`
  requirements derive from `payment_requirements_for` (no new literal).

**Sequencing honesty:** coder stage runs ACC-026/031/032/065 legs RED
(frozen text lags code) until hardender applies §2.1+§2.2. Cleaner/
architect stages run scoped checks (ruff/CRAP/deps/unit) and record the
expected-red list; full `/gates` green is required only **after**
hardender. QA verifies amended ACC-026/031/032/065 pass by execution.

## 3. Slice content

### 3.1 Seller (`apps/seller-api/src/seller_api/main.py`, coder)

- Constants beside `:54` (keep `USDC="USDC"` — it now serves **only**
  `/offers` currency, ACC-025 unchanged):
  `USDC_ASSET="0x036CbD53842c5426634e7929541eC2318f3dCF7e"`,
  `USDC_NAME="USDC"`, `USDC_VERSION="2"`. Not env-overridable (Plan 38
  §5.3: CF7c/CF7e typo lesson; env typos silently break live payments).
- `payment_requirements_for` (`:79-89`): `asset=USDC_ASSET`,
  `extra={"name": USDC_NAME, "version": USDC_VERSION}` — a **fresh dict
  per call** (no shared mutable returned to callers/facilitator).
- `_requirements_match` (`:584-595`): append extra equality —
  `getattr(candidate,"extra",None) == expected.extra`. Rationale: the
  seller re-checks buyer-echoed `accepted` after facilitator verify;
  without the extra leg a split accepted/requirements domain could pass
  seller-side while the facilitator signed a different domain (Plan 38
  §3.6). Amounts/network/`pay_to`/scheme legs unchanged.
- `/offers` shape unchanged: `currency=USDC`, no asset field (Plan 38
  §3.6 note). No transport/code-default changes; no hardcoded wallet
  addresses (runtime env composition only, §3.5).

### 3.2 Buyer signer + executor boundary (`apps/buyer-api/src/buyer_api/`)

- `signer.py:48`: `EXPECTED_ASSET="0x036CbD53842c5426634e7929541eC2318f3dCF7e"`
  (name kept); add `EXPECTED_EXTRA={"name":"USDC","version":"2"}` as the
  single source (constants `EXPECTED_ASSET_NAME/VERSION` inside the dict
  literal is acceptable only if `EXPECTED_EXTRA` is the one comparison
  source — no second copy to drift).
- `_first_mismatch` (`:73-85`): append extra **last** —
  `entry.get("extra") != EXPECTED_EXTRA → "extra"`; `_mismatch_message`
  gains `f"Unexpected extra: {entry.get('extra')}"`. **Strict dict
  equality**: missing/`None`/wrong name/wrong version/extra keys beyond
  name+version all mismatch (seller emits exactly two keys; strictness
  is the fail-closed choice — tradeoff recorded §9 R4). Field order
  overall: amount, asset, network, pay_to, extra.
- `build_x402_header` (`:233-240`): requirements `asset=EXPECTED_ASSET`,
  `extra=dict(EXPECTED_EXTRA)` (copy). Inner production payload stays
  `{"signature": <KMS hex>}` — documented NOT EIP-712 (module docstring
  unchanged in substance); this slice does not claim KMS live compat.
- `sign_payment_payload`/KMS adapter/three-way precedence: unchanged.
- `paid.py` `_normalize_entry` (`:218-243`): passthrough `extra` on
  **both** paths — dict: `entry.get("extra")`; object:
  `getattr(entry,"extra",None)` — normalized dict gains `"extra"` key
  (value as-is; `None` when absent, which the signer then refuses).
  Without this the executor path can never satisfy D3′ (seller emits
  extra in body and header; both currently drop it). Executor flow
  otherwise unchanged: verify-before-sign, sign once, dual headers.
- **Import discipline**: production `buyer_api`/`seller_api` modules
  import **no** `x402.mechanisms.evm.*` symbols at top level (D6′);
  `signer.py` top-level imports unchanged (base `x402` surface only).

### 3.3 Smoke script EIP-712 path (`scripts/smoke_live_x402.py`, coder) — core design

Deviation recorded (Plan 38 D1): script-local EIP-712 signer replaces
the Plan 35 KMS live path, scoped to the manual testnet script only.
Production KMS seam (ADR 0003) is untouched; KMS EIP-712 is follow-on.

**Key custody / config (exact):**

- Credential env name: **`BUYER_PRIVATE_KEY`** (name only in code/docs;
  **no CLI flag ever accepts key material** — argparse has no such flag,
  so smuggling one is a usage refusal exit 2).
- `parse_config` computes `buyer_private_key_present: bool` from the env
  mapping (`bool(env.get("BUYER_PRIVATE_KEY","").strip())`) and carries
  **only the bool** in `SmokeConfig` — the value never enters config,
  `repr`, logs, or dry-run lines beyond the boolean.
- `preflight_refusals`: legacy `RAW_KEY_ENVS` refused both modes
  (unchanged); `BUYER_PRIVATE_KEY` present non-empty in **dry-run** ⇒
  refusal exit 2 ("unset it for dry-run"; value never printed); in
  **live**, missing/empty ⇒ refusal exit 2.
- Value read **only** in `main`'s live branch, after preflight, via
  `load_eip712_signer(env, config)` which re-reads `env["BUYER_PRIVATE_KEY"]`
  from the mapping passed to `main` (test-injectable) — never stored on
  config. Malformed key (eth_account `from_key` raises) or derived-
  address mismatch (§3.3 cross-check) ⇒ refusal exit 2 **before any
  network call** (no transport constructed yet at that point in `main`).
- `--kms-key-id` flag **removed entirely** (argparse rejects it; dead
  config would hide the D1 swap). Existing smoke tests updated (§5).
  `X402_KMS_KEY_ID`/`_KMS_HEX_RE` logic deleted with it.
- `rpc_url` config field: env `RPC_URL` or default
  `https://sepolia.base.org` — **informational only** (printed in live
  preflight; the script never calls RPC — seller/facilitator do).
  `facilitator_url` stays informational-only (Plan 35 D4).

**Address derivation / cross-check:** `Account.from_key(key).address`
(checksummed) is payer/`from` and the executor `payer`. If
`BUYER_ADDRESS` env is set (new config field, env-only) **and/or**
`--buyer-wallet-address`/`BUYER_WALLET_ADDRESS` is set, the derived
address must equal **each** set value (case-insensitive) else refusal
exit 2. Loads of evm libs happen lazily inside `load_eip712_signer`
(never at module import — import-safety test §5).

**Signer class `ScriptEip712Signer` (in the script file):**

- Construction point mirrors today (`:416-420`): inside `run_smoke`
  **after** `parse_offers` succeeds (so `seller_address` is the
  offers-pinned seller, never an import-time snapshot). `run_smoke`
  builds it as `ScriptEip712Signer(verifier_signer, account)` where
  `verifier_signer = Signer(kms_signer=<inert port whose sign() raises
  AssertionError>, seller_address=expected_seller)` — no boto3, no
  network at construction; the raising port makes any accidental KMS
  sign through this path fail loudly in tests.
- `verify_accepts(...)` delegates verbatim to
  `verifier_signer.verify_accepts(...)` (real ADR 0003 three-way check,
  incl. D2′ extra leg) and returns the matched entry.
- `build_x402_header(tool_name, reserved, accepts, payer)`: refuses
  (raise `ValueError` → abort exit 1) if `payer` != derived address
  (case-insensitive). Re-verifies via `verify_accepts` (signing count
  seam: tests count `sign_typed_data` calls — exactly 1 per build).
  Builds lib `PaymentRequirements` from the **matched normalized entry**
  (scheme/network/asset/amount/pay_to/`max_timeout_seconds` or 3600/
  `extra` from the entry), then
  `ExactEvmScheme(EthAccountSigner(account)).create_payment_payload(requirements)`
  (lazy imports), wraps `PaymentPayload(x402_version=2,
  accepted=requirements, payload=inner)`, returns
  `encode_payment_signature_header(...)`. Documented typed data:
  domain `{name:"USDC",version:"2",chainId:84532,
  verifyingContract:<asset>}`, primary `TransferWithAuthorization`
  `{from,to,value,validAfter:"0",validBefore:now+maxTimeout,nonce:
  32-byte CSPRNG hex}` (Plan 38 §4.1).

**`run_smoke`/`build_live_components` redesign:** replace the
`signer_port` KMS seam with `eip712_signer` injection (tests only, no
CLI reachability). `build_live_components(config, transport=None,
eip712_signer=None)` **refuses a non-`ScriptEip712Signer`** when one is
passed (parallel `isinstance` refusal — fakes exist only behind the
`run_smoke` seam); when `None` (CLI) it builds transport only and the
signer is supplied by `main`'s live branch. Preserved verbatim:
offers-first (signing calls == 0 before offers-drift abort), executor
reserve→unsigned 402→verify→sign-once→retry both headers, D6
`PAYMENT-RESPONSE` evidence for exit 0, exit codes 0/1/2, hardcoded
cheapest route (`aggregator_coupons` 0.01, Plan 38 D4),
`RecordingTransport` unchanged. Retry-402 abort text rewritten (no
more "expected under option A" — now a genuine failure).

**`dry_run_lines`:** `buyer_private_key_present: False` on any
successful dry-run (presence refuses, §3.3); sequence lines unchanged;
live note rewritten: script-local EIP-712 signer (D1), cheapest route,
human-run settle, key by env **name** only, `BUYER_PRIVATE_KEY` unset
for dry-run. No KMS lines remain.

### 3.4 Dependency decision (see D6′ — gate item)

`apps/buyer-api/pyproject.toml`: `"x402==2.31.0"` →
`"x402[evm]==2.31.0"` (pulls `eth-abi>=5`, `eth-account>=0.13`,
`eth-keys`, `eth-utils>=4`, `web3>=7.15`) + `uv.lock` regen via `uv`
(generated artifact — explicit gate approval; **no hand-edit** of
`uv.lock`; coder records the lock diff stat). Buyer-api is the only
in-scope workspace member flowing into the root gate env (root
`pyproject.toml` FORBIDDEN). Runtime effect: env weight only —
production modules import no evm symbols at top level (§3.2); evm
imports are lazy inside the script's live path. Rejected: (b) own
`eth_account`-only adapter (reinvents `ExactEvmScheme`; web3 weight is
the price of lib-canonical payloads) and (c) manual Keccak/secp256k1
(Plan 38 §4.2 — hand-rolled crypto rejected; stdlib `sha3_256` ≠ Keccak).

### 3.5 Env names (`.env.example` append — D5 / D8′) + public values

Append **names with empty values + comments only**; never touch
existing lines (pre-existing `SELLER_ADDRESS` dup `:12/:29` is
note-only here). Exact block (§4 D8′):

```dotenv
# Facilitator-wiring live-smoke (Plan 40) — names only; fill in a LOCAL
# copy of .env, never commit values.
# Testnet smoke script ONLY (human-local env at runtime); key NAME only,
# never repo/tests/diff/logs. Unset for --dry-run.
BUYER_PRIVATE_KEY=
# Public address derived from BUYER_PRIVATE_KEY (runbook §7).
BUYER_ADDRESS=
BUYER_WALLET_ADDRESS=
SELLER_BASE_URL=
# Code default when unset: https://x402.org/facilitator
FACILITATOR_URL=
# Code default when unset: https://sepolia.base.org (informational)
RPC_URL=
```

Public values for the human runbook (addresses/URLs only — **runtime
env composition only, never hardcoded in code**; Plan 38 §5.3):
`BUYER_ADDRESS=0x5D2f91852Df73F3dC20355C202a2FA8DeA686b24`,
`SELLER_ADDRESS=0x965ce7380ef465177dBf3A0907C39f02Ff1A5e43`,
`FACILITATOR_URL=https://x402.org/facilitator`,
`RPC_URL=https://sepolia.base.org`.

## 4. Human decisions (recommendation-first; Plan 38 D1–D5 fixed)

Plan 38 **D1** script-local EIP-712 signer (key only in human-local env,
name `BUYER_PRIVATE_KEY`; deviation recorded), **D2** contract-constant
asset + freeze delta, **D3** seller emits `extra`, buyer refuses
missing/wrong before signing, **D4** cheapest route `aggregator_coupons`
0.01 only, human-run, **D5** append env names now — all DECIDED
2026-12-12 and treated as fixed below.

- **D1′ — Seller constants/emission.** *Recommend §3.1 exactly*:
  `USDC_ASSET/USDC_NAME/USDC_VERSION`, fresh `extra` per call,
  `USDC="USDC"` retained for `/offers` currency only. Alternative:
  reuse `USDC` name for asset (rejected: collision hides B2).
- **D2′ — Buyer refusal.** *Recommend §3.2*: `EXPECTED_ASSET` contract
  const (name kept), `EXPECTED_EXTRA` single source, extra appended
  **last** in `_first_mismatch`, strict dict equality, message
  `"Unexpected extra: …"`. Alternative: extra before pay_to (rejected:
  changes frozen ACC-032 diagnostic precedence for no gain).
- **D3′ — `paid` normalization.** *Recommend passthrough both paths*
  (§3.2). Alternative: signer-side raw-body read (rejected: breaks the
  transport-boundary normalization contract, Plan 23 §2.2).
- **D4′ — Smoke signer construction.** *Recommend §3.3*:
  `ScriptEip712Signer` built in `run_smoke` after `parse_offers`,
  delegate verify to real `Signer` with raising inert KMS port,
  `ExactEvmScheme(EthAccountSigner(account))` lazy. Alternative: signer
  taking `seller_address` from matched entry at build time (rejected:
  bypasses offers-pinned seller check; mirrors existing `:416-420`).
- **D5′ — Smoke key handling/CLI.** *Recommend §3.3*: bool-only config,
  value read only in `main` live branch via `load_eip712_signer(env,
  config)`, `--kms-key-id` **removed**, `RPC_URL` informational
  (default `https://sepolia.base.org`), `--buyer-wallet-address` kept
  (public address only). Alternative: keep `--kms-key-id` deprecated
  (rejected: dead config hides the D1 swap).
- **D6′ — Dependency (CRITICAL gate item).** *Recommend (a)*
  `x402==2.31.0` → `x402[evm]==2.31.0` in `apps/buyer-api/pyproject.toml`
  + `uv lock` regen (generated-artifact exception, explicit gate
  approval, no hand-edit; Plan 38 §6.1 anticipated principal lockfile
  regen). Reject (b) own adapter and (c) manual crypto (§3.4).
- **D7′ — Freeze delta + ACC-026 binding.** *Recommend §2 exactly*,
  incl. hardender binding ACC-026 (`BOUND_ACC_TAGS` conftest edit
  flagged for approval). Alternative: leave ACC-026 unbound/skipped
  (rejected by principal: amended pin must pass by execution).
- **D8′ — `.env.example`.** *Recommend §3.5 block verbatim* (Plan 38
  D5). No dedupe of the pre-existing `SELLER_ADDRESS` dup in this slice.
- **D9′ — Live proof scope.** *Recommend Plan 38 D4*: cheapest route
  only, human-run (§7); agents run **no** live/settle/probe calls in
  this slice (gates are zero-network; no `/supported`/`/verify` probe
  is needed — Plan 38 already probed the contract).

## 5. Offline test plan (supplement; frozen ACCs remain acceptance)

All offline (socket-block fixture; no network/KMS/facilitator). Coder
owns implementation + unit mirrors; hardender owns frozen bindings (§2.2)
+ root-mirror hardening (§6). Key material: throwaway `Account.generate()`
in-test only — never printed, committed, or used as a fixture value;
sentinel-value assertions prove the configured key string never appears
in stdout/stderr/`repr`.

| # | Home | Pins |
|---|---|---|
| S1 | `apps/seller-api/tests/` (402/offers) | `USDC_ASSET` exact `…CF7e` string (anti-CF7c regression); `payment_requirements_for` per route: `asset==USDC_ASSET`, `extra=={"name":"USDC","version":"2"}`, fresh dict (mutating returned extra does not poison next call); body + `PAYMENT-REQUIRED` header both carry extra; `/offers` `currency=="USDC"`, no asset field |
| S2 | seller verify tests | `_requirements_match` extra leg: candidate extra missing/wrong/extra-keys ⇒ False; exact ⇒ True; other legs unchanged |
| B1 | `apps/buyer-api/tests/test_signer.py` | verify passes contract+extra; refuses (fake KMS calls == 0 each): literal `USDC`, `…CF7c`, `USDT`, missing extra, `extra=None`, wrong name, wrong version, extra keys beyond name/version; amount/network/pay_to legs unchanged; `build_x402_header` accepted asset/extra = EXPECTED, inner payload still `{"signature":…}` shape |
| B2 | `apps/buyer-api/tests/test_paid_tools.py` | `_normalize_entry` dict path (`payTo` + `extra` passthrough) and lib-object header-fallback path (`extra` via `getattr`); executor happy path end-to-end vs seller TestClient with new constants (both headers, sign once) |
| T1 | `tests/test_smoke_live_x402.py` (rewrite) | `--help` exit 0; `--kms-key-id` rejected by argparse (exit 2); dry-run default exit 0, zero network (socket block + factories monkeypatched to raise), prints `buyer_private_key_present: False`; dry-run + `BUYER_PRIVATE_KEY` present ⇒ exit 2, sentinel value absent from stdout/stderr; legacy raw envs refused both modes |
| T2 | smoke live-refusal matrix (parametrized) | missing/empty `BUYER_PRIVATE_KEY`, malformed key, derived != `BUYER_ADDRESS`, derived != `--buyer-wallet-address`, missing base URL/payer, zero payer ⇒ exit 2, transport constructions == 0, sentinel never printed |
| T3 | smoke happy offline path | fake transport offers→402(contract+extra)→200+`PAYMENT-RESPONSE` with **real** `ScriptEip712Signer` over in-test `Account.generate()`: exit 0; decode proof — `authorization.from==generated`, `to==seller`, `value=="10000"`, `validAfter=="0"`, `validBefore ∈ [now+3600−Δ, now+3600+Δ]` (pinned tolerance), `nonce` matches `0x`+64hex, `signature` `0x`+130hex; two builds differ in nonce+signature; **recovery**: `eth_account` recover of EIP-712 typed data (domain USDC/2/84532/CF7e, `TransferWithAuthorization`) == `from`; fake-facilitator transport validates shape+recovery else returns 402 |
| T4 | smoke abort paths | bad accepts (missing extra / literal asset) ⇒ `price_mismatch` exit 1, signing calls == 0, retry never sent, recorder == 1; retry 402 ⇒ exit 1 released; 200-no-`PAYMENT-RESPONSE` ⇒ exit 1 `settled-not-evidenced`; import safety: importing the script performs zero evm/transport/KMS calls (lazy imports) |
| M* | mirrors updated in-slice | `apps/seller-api/tests/*`, `apps/buyer-api/tests/*`, `tests/test_seller_hardening.py`, `tests/test_buyer_hardening.py`: every `"USDC"` asset literal → `USDC_ASSET`/`EXPECTED_ASSET` import or the pinned contract string; `EXPECTED_ASSET` imports updated, no stray literals (grep-pinned) |

## 6. Mutation scope (hardender)

Repo mutation gate PASS required at hardender exit (ADR 0005). Named
killing tests: seller `USDC_ASSET` string mutant (S1 anti-CF7c pin),
extra name/version mutants (S1), extra-omission mutant (S1 body+header),
`_requirements_match` extra-branch mutant (S2); buyer
`EXPECTED_ASSET`/`EXPECTED_EXTRA` mutants and `_first_mismatch`
extra-branch (`return None`) mutant (B1 refusal legs, KMS==0 each);
`paid` extra-passthrough omission mutants — dict path and object path
separately (B2). Smoke script is **outside mutation scope** (Plan 35
§1.4 honest note): predicate tests only (T1–T4), no mutation claim.

## 7. Runbook (human-run only; agents never execute live steps)

1. Dry-run quote: `UV_NO_ENV_FILE=1 uv run python scripts/smoke_live_x402.py --dry-run`
   (suppress-only; with `BUYER_PRIVATE_KEY` **unset** locally) — quote verbatim.
2. Seller deploy env (public values §3.5): `SELLER_ADDRESS=
   0x965ce7380ef465177dBf3A0907C39f02Ff1A5e43`,
   `FACILITATOR_URL=https://x402.org/facilitator`; confirm
   `GET /offers` (currency USDC, seller matches).
3. Funded wallet (operator's own shell/.env, never repo): buyer wallet
   matching `BUYER_PRIVATE_KEY` with ≥ 0.01 Base Sepolia USDC
   (`BUYER_ADDRESS=0x5D2f91852Df73F3dC20355C202a2FA8DeA686b24`); no ETH
   needed for EIP-3009 settle (facilitator pays gas; Plan 38 §5.1).
   Set `BUYER_PRIVATE_KEY` (name only here), `SELLER_BASE_URL`,
   `RPC_URL=https://sepolia.base.org` in the **local** env.
4. `dotenvx run -- uv run --no-env-file python scripts/smoke_live_x402.py --live` — expected exit 0
   + `PAYMENT-RESPONSE` + Basescan tx (0.01, buyer→seller). Any abort
   quotes the facilitator `invalidReason` via seller logs; fail-closed
   402 is correct behaviour, not a pass. Replay check: re-send the same
   signed retry ⇒ seller 402, no second settle.
5. Agents run **nothing** live in this slice: gates zero-network, no
   probes needed (Plan 38 P1–P7 already probed the contract).

## 8. Exit criteria

(1) Amended ACC-026/031/032/065 pass **by execution** (ACC-026 newly
bound, §2.2); no other frozen ACC regresses. (2) Buyer refuses bad
accepts (literal asset, CF7c, missing/wrong extra) **before signing**
(KMS/signing calls == 0). (3) Smoke `--live` constructs a recoverable
EIP-712 payload offline (recovery == derived address, T3); `--dry-run`
unchanged-safe (zero network/KMS/key reads). (4) Mutation + deps +
lint/CRAP/coverage + behavior gates PASS verbatim (hardender exit;
`/gates` full-green after §2 lands). (5) QA clean-context PASS on diff +
raw gate output. (6) Delivery only after QA PASS + gates: commit branch
`slice/facilitator-wiring`, push branch only, `gh` PR to `main`, no
merge — executed by the principal under explicit authorization
(Plan 19 §1).

## 9. Out of scope & risks

**Out:** production KMS EIP-712 signer (follow-on), mainnet/CDP
facilitator, Permit2, `upto`/batch schemes, seller transport changes,
`/offers` shape changes, root `pyproject.toml`, `packages/**`,
`infra/**`, `scripts/gates/**` scope widening, new frozen scenarios,
agent-run live/settle calls.

**Risks:**
1. **Dep weight / lock churn** — `[evm]` pulls web3 et al. into the root
   gate env; lockfile regen must be gate-approved (D6′) or the slice
   cannot start. Production import discipline (§3.2) is the mitigation;
   architect verifies zero top-level evm imports in `buyer_api`.
2. **Frozen-pin friction** — until §2 is frozen, coder-stage ACCs are
   RED by design (§2.2 sequencing); quoting that as failure (or the
   mirror-only pass as acceptance) would both be dishonest.
3. **Settle still inferred until §7** — `/settle` success remains
   documented, not probed (Plan 38 C4). No document may quote this spec
   as "live payment works" before the human runbook produces a tx hash.
4. **Strict-extra tradeoff** — exact `{name,version}` equality refuses
   hypothetically harmless extra keys a future seller might add; the
   seller is ours and emits exactly two keys, so fail-closed wins.
5. **Clock skew / nonce** — `validBefore=now+3600`, facilitator 6s
   buffer (Plan 38 §8.5); fresh CSPRNG nonce per signing, sign
   immediately before retry (executor invariant kept). Seller replay
   store is per-process memory (Plan 18 D2); on-chain nonce is backstop.
6. **Key-handling accidents** — the bool-only config + lazy-read design
   (§3.3) fails if a future edit stores the value on config; T1/T2
   sentinel assertions are the regression pin. Key value must never
   appear in diffs/fixtures/logs/`repr` — hard rule, QA checks.
7. **Testnet-only facilitator** — x402.org has no mainnet kind (Plan 38
   P1); anything beyond Base Sepolia is a separate human decision.

## 10. Handoff

```
goal: docs/plans/40-facilitator-wiring.md ONLY (this working spec);
  no code, no features edits, no tests, no live calls
acceptance: none applied — freeze delta drafted in §2 for human gate
  (ACC-026/031/032/065 + new ACC-032 literal row + ACC-026 binding)
diff: this plan file only (slice implementation after human gate)
gates: none run (spec-only); probes were read-only source reads
  (pinned .venv x402 source + eth-dep absence reconfirmed)
loops: 1 (specifier bounce, step-cap — prior invocation)
pending: human gate on (i) §2 freeze delta incl. conftest ACC-026
  binding, (ii) D1 deviation scoped to manual testnet script,
  (iii) D6′ dependency + uv.lock regen exception; D1′–D9′ as
  recommended in §4 (Plan 38 D1–D5 already DECIDED)
risks: dep weight/lock churn; coder-stage RED until hardender applies
  delta; settle inferred until human runbook §7; strict-extra tradeoff
```
