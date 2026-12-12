# 38 — x402.org facilitator as live facilitator for Base Sepolia (investigation)

> **Status: INVESTIGATION COMPLETE — verdict GO-WITH-WIRING (not GO as-is,
> not NO-GO).** Human decisions D1–D5 recorded 2026-12-12 (§7); the
> wiring follow-up slice may now be specified — no wiring is authorized
> by this document itself. This document remains the only deliverable of
> this investigation slice: no production code, no settlement attempt, no
> wallet handling.
> Authority: ADR 0005 (pinned gates are the only truth; frozen human
> acceptance before coding), ADR 0003 (KMS signer seam, no raw private
> keys; signer refuses before signing), ADR 0001 (oracle sole price truth),
> Plan 12 (foundation order), Plan 15 (role protocol, loop caps),
> Plan 18 (seller facilitator lifecycle), Plan 23 (buyer signer),
> Plan 35 (live-smoke script + honest boundary: sha256 KMS proof ≠ EIP-712).
> Provenance: `gauntlet_main` (principal, operating as specifier for this
> investigation slice), 2026-12-12; base `main` @ `12af4c2` (fetched and
> verified: `origin/main` = `12af4c2056ee8a18a3768325b72faf63206d41d3` =
> worktree HEAD before this document); branch
> `slice/x402-facilitator-investigation`; loop count 0.
> Evidence classes used throughout: **probed** (live read-only request this
> session, response quoted), **documented** (fetched docs / installed pinned
> library source), **inferred** (reasoned from probed+documented facts).
> Human-supplied claims were treated as hypotheses and verified one by one
> (§2). One supplied claim is **wrong** and is corrected with on-chain
> evidence (§3.4).

**Human question:** can `https://x402.org/facilitator` serve as the live
facilitator for this repo's seller+buyer on Base Sepolia, and exactly what
wiring/env does it require?

**Answer in one paragraph:** yes for Base Sepolia `exact` — the endpoint is
live, keyless, and reachable through this repo's pinned `x402==2.31.0`
client (all **probed**). But nothing in this repo can pass its `/verify`
today: the buyer proof is not an EIP-712 authorization (**probed**:
`invalid_exact_evm_payload`), the seller's `asset:"USDC"` literal is not a
contract address (**probed**: viem rejects it), and the requirements carry
no EIP-712 domain `extra{name,version}` (**probed**:
`invalid_exact_evm_missing_eip712_domain`). Each blocker was isolated by a
deliberate invalid-payload probe that advanced the rejection reason one
stage at a time (§3.5). Wiring is a bounded follow-up slice (§6), gated on
the human decisions in §7 — most importantly the frozen-acceptance asset
pin (ACC-026/032 pin `asset == "USDC"`) and the ADR 0003 key-custody
deviation for a script-local signer.

## 1. Inventory of this repo (verified 2026-12-12, this worktree)

### 1.1 Seller (`apps/seller-api/src/seller_api/main.py`)

| Fact | Anchor |
|---|---|
| `NETWORK="eip155:84532"`, `USDC="USDC"` literal (Plan 18 V6, frozen ACC-026), `MAX_TIMEOUT_SECONDS=3600` | `:52-55` |
| `payment_requirements_for` builds `PaymentRequirements(scheme="exact", asset="USDC", amount=<10000/30000/20000>, pay_to=SELLER_ADDRESS, max_timeout_seconds=3600)` — **no `extra`** | `:79-89` |
| 402 body `PaymentRequired(x402_version=2, accepts=[…])` + `PAYMENT-REQUIRED` header; `GET /offers` free with `currency:"USDC"`, `network:"eip155:84532"`, `seller` | `:537-548, 702-717` |
| Proof read: non-empty `PAYMENT-SIGNATURE` wins, else `X-PAYMENT` | `:551-558` |
| Gate order: proof → replay (`sha256(proof)` in-memory store) → facilitator `verify` → re-check returned requirements vs expected (scheme/amount/asset/network/pay_to) → handler → `settle`; any failure/exception ⇒ 402, resource withheld | `:575-615` |
| `FacilitatorPort{verify,settle}` + `HttpFacilitatorAdapter` over `HTTPFacilitatorClientSync(FacilitatorConfig(url))`; URL = arg → `FACILITATOR_URL` → lib `DEFAULT_FACILITATOR_URL` (`https://x402.org/facilitator`); lazy client; undecodable proof ⇒ invalid, transport errors propagate to gate (402) | `:433-438, 467-531` |
| `SettleResult{success,response_header,error_reason,error_message}`; header = `encode_payment_response_header(response)` iff success (encoding failure ⇒ header absent, settlement stands); 200 carries `PAYMENT-RESPONSE` iff header present | `:425-430, 515-531, 618-622` |

Seller deps: `x402[fastapi]==2.31.0` (**no `[evm]`**) — `apps/seller-api/pyproject.toml:9`.

### 1.2 Buyer (`apps/buyer-api/src/buyer_api/`)

| Fact | Anchor |
|---|---|
| `Signer.verify_accepts`: ADR 0003 three-way check (unknown tool → reserved≠published → no-exact → first fully matching entry); `EXPECTED_ASSET="USDC"`, `EXPECTED_NETWORK="eip155:84532"` | `signer.py:48-49, 172-202` |
| `sign_payment_payload`: KMS `DIGEST` signature over `sha256(json canonical payload)`; module docstring: NOT EIP-712, live compatibility explicitly not claimed, `EthAccountSigner`/raw keys rejected (ADR 0003) | `signer.py:19-29, 204-208` |
| `build_x402_header` returns lib-encoded `PaymentPayload(payload={"signature": <KMS hex>})` — **no `authorization` object** | `signer.py:210-246` |
| `KmsSignerAdapter(key_id)`: `ECC_SECG_P256K1`, `MessageType=DIGEST`, `ECDSA_SHA_256`, lazy boto3; import-time env snapshots `X402_KMS_KEY_ID`, `SELLER_ADDRESS` | `signer.py:46-47, 118-170` |
| `PaidCallExecutor`: reserve → unsigned → 402 body-first parse → `verify_accepts` → sign once → retry with **both** `PAYMENT-SIGNATURE` + `X-PAYMENT` → 200 returns resource body only (headers discarded) | `paid.py:38-39, 281-378` |
| Prices `TOOL_PRICES_USDC {0.01/0.03/0.02}` single buyer-side source | `hooks.py:26-30` |

Buyer deps: `x402==2.31.0` **base only, no `[evm]` extra**;
`apps/buyer-api/pyproject.toml:10`. Probed in the pinned root env
(2026-12-12): `eth_account`, `eth_abi`, `eth_utils`, `web3` all absent;
`from x402.mechanisms.evm.exact.client import ExactEvmScheme` fails with
`ImportError: EVM mechanism requires ethereum packages. Install with:
pip install x402[evm]`; `HTTPFacilitatorClientSync` imports and works
(§3.3).

### 1.3 Live-smoke script (`scripts/smoke_live_x402.py`, Plan 35 D1=A)

Dry-run default (zero network/KMS); `--live` requires
`SELLER_BASE_URL`, `BUYER_WALLET_ADDRESS` (non-zero, well-formed),
`X402_KMS_KEY_ID`; refuses raw-key envs by name (`PRIVATE_KEY`,
`EVM_PRIVATE_KEY`, `ETH_PRIVATE_KEY`, `PRIVATE_KEY_HEX`, `MNEMONIC`,
`SEED_PHRASE`) in both modes; `FACILITATOR_URL` informational only;
exit 0 only on retry 200 + non-empty `PAYMENT-RESPONSE`. Expected live
outcome under A is the fail-closed abort (Plan 35 §3.3 step 4) — this
investigation confirms that expectation against the real facilitator
(probe P5, §3.5) instead of assuming it.

### 1.4 The three gaps (each probed in §3.5)

1. **Buyer proof shape:** `{"signature": …}` without `authorization` (Plan 35 §1.3).
2. **Asset literal:** seller+buyer use `"USDC"`; a live facilitator needs a contract address as `verifyingContract`/`asset`.
3. **Missing domain extra:** neither side sends `extra{name,version}`; the facilitator rejects before signature checks.
## 2. Human-supplied claims — verification table

| # | Claim (as supplied) | Verdict | Evidence class + basis |
|---|---|---|---|
| C1 | Verifies signatures + executes real on-chain settlement on Base Sepolia, **without API keys** | **True for `/supported`+`/verify` (probed keyless); settle execution documented, not probed by design** | probed: P1/P2 keyless 200s (§3.1/§3.2); documented: facilitators page "For testnet development, the x402.org facilitator requires no setup" |
| C2 | Implements `/verify`, `/settle`, `/supported` | **True** | probed: `/supported` 200 (P1), `/verify` 200 JSON (P2–P6); documented: pinned lib client calls exactly `{url}/verify|/settle|/supported` (`facilitator_client.py` in .venv) |
| C3 | `/verify` checks EIP-3009/Permit2 signature, price/recipient match, buyer USDC balance | **True in substance** (order/codes differ per stage) | probed: recipient/value/domain/signature stage codes (§3.5); documented: installed `ExactEvmServerScheme`/`facilitator.py` verify order + simulation incl. balance/nonce (source read, .venv) |
| C4 | `/settle` submits `transferWithAuthorization`, facilitator covers testnet ETH gas, returns tx hash | **Documented + inferred; deliberately not probed** (no `/settle` POST in this slice) | documented: lib facilitator settle calls `execute_transfer_with_authorization` with facilitator signer (`facilitator.py:571ff`); probed: `signers["eip155:*"]` advertised (P1). Inferred: TS server mirrors the reference scheme |
| C5 | Testnet-only (`eip155:84532`); mainnet needs CDP facilitator **with keys** | **True** | probed: P1 lists no `eip155:8453` kind; documented: x402 FAQ "switch to a production facilitator… does not support Base mainnet"; CDP docs "authenticates with your CDP API key ID and secret" |
| C6 | Base Sepolia USDC = `0x036CbD53842c5426634e7929541eC2318f3dCF7c` | **FALSE — corrected §3.4** | probed on-chain: `...CF7c` has no code; `...CF7e` returns `name()="USDC"`, `version()="2"` |
| C7 | Sources (thecodebarbarian, wordpress plugin, zread, solana docs, remix, FAQ, CDP) corroborate | **Partially relied upon** | documented: FAQ + CDP + facilitators pages fetched this session (§9); remaining supplied URLs not individually fetched — probed evidence supersedes them |

## 3. Live probes (2026-12-12, read-only, no keys, no settlement)

Egress was available. Every probe below was `GET` or an invalid-payload
`POST /verify` (zero-address payer, all-zero 65-byte signature). **No
`/settle` request was made; no payment was attempted; no key material
exists in any probe.**

### 3.1 P1 — `GET /facilitator/supported` (verbatim, trimmed to EVM-relevant kinds)

```json
{"kinds":[
 {"x402Version":2,"scheme":"exact","network":"eip155:84532"},
 {"x402Version":2,"scheme":"upto","network":"eip155:84532","extra":{"facilitatorAddress":"0xd407e409E34E0b9afb99EcCeb609bDbcD5e7f1bf"}},
 {"x402Version":2,"scheme":"batch-settlement","network":"eip155:84532"},
 {"x402Version":2,"scheme":"exact","network":"solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1","extra":{"feePayer":"CKPKJWNdJEqa81x7CkZ14BVPiY6y16Sxs7owznqtWYp5","transactionVersions":[0,1],"features":{"smartWalletSupported":true}}},
 {"x402Version":2,"scheme":"exact","network":"algorand:SGO1GKSzyE7IEPItTxCByw9x8FmnrCDe","extra":{"feePayer":"G7QWRIJODICBDG6JAVXNKHNTCKTBJZBXTSCGQLSMXSCIKEJ5SNFPEJSFQQ"}},
 {"x402Version":2,"scheme":"exact","network":"aptos:2","extra":{"feePayer":"0x1be1a717b48c46c83a2a6a53205aff6123610961560b2b08968a344c4da24b1e"}},
 {"x402Version":2,"scheme":"exact","network":"stellar:testnet","extra":{"areFeesSponsored":true}},
 {"x402Version":2,"scheme":"exact","network":"hedera:testnet","extra":{"feePayer":"0.0.9185802"}},
 {"x402Version":2,"scheme":"exact","network":"xrpl:1","extra":{"areFeesSponsored":false}},
 {"x402Version":1,"scheme":"exact","network":"base-sepolia"},
 {"x402Version":1,"scheme":"exact","network":"solana-devnet","extra":{"feePayer":"CKPKJWNdJEqa81x7CkZ14BVPiY6y16Sxs7owznqtWYp5","transactionVersions":[0,1]}}],
 "extensions":["builder-code","eip2612GasSponsoring","erc20ApprovalGasSponsoring"],
 "signers":{"eip155:*":["0xd407e409E34E0b9afb99EcCeb609bDbcD5e7f1bf"],"solana:*":["CKPKJWNdJEqa81x7CkZ14BVPiY6y16Sxs7owznqtWYp5"],"algorand:*":["G7QWRIJODICBDG6JAVXNKHNTCKTBJZBXTSCGQLSMXSCIKEJ5SNFPEJSFQQ"],"aptos:*":["0x1be1a717b48c46c83a2a6a53205aff6123610961560b2b08968a344c4da24b1e"],"stellar:*":["GC6CSXBV4C6RL3HEDTW57KXYXSSXKAWKGYDEOSATXM3XNKXSR2VRYN3K","GC5OLUZ4WANPN6VT7YGTK2SRMZG762KOVKJXHWIO4K57UBASO2FMNRET"],"hedera:*":["0.0.9185802"],"xrpl:*":[]}}
```

HTTP 200, `content-type: application/json`, no auth headers sent.
Relevant entry for this repo: `{"x402Version":2,"scheme":"exact",
"network":"eip155:84532"}` — exactly our seller's scheme+network. No
`eip155:8453` (mainnet) kind is advertised (supports C5). No asset list is
advertised per kind; asset resolution is the facilitator's on-chain job
(documented: FAQ asset table "Base Sepolia … Any ERC-20 token").

### 3.2 Request contract the probes used (vs what our adapter sends)

Pinned lib (`x402==2.31.0`, .venv source read): `verify`/`settle` POST
`{"x402Version":2,"paymentPayload":{…camelCase…},"paymentRequirements":{…}}`
to `{url}/verify|/settle`, `Content-Type: application/json`, optional auth
headers only if an `AuthProvider` is configured (ours: none — keyless
works, P1/P2). `PaymentPayload{x402Version,payload,accepted,resource?,
extensions?}`; `PaymentRequirements{scheme,network,asset,amount,payTo,
maxTimeoutSeconds,extra}` (camelCase by-alias serialization).
`VerifyResponse{isValid,invalidReason,invalidMessage,payer}`;
`SettleResponse{success,errorReason,errorMessage,payer,transaction,
network,amount}` (documented schema; fields our adapter consumes are
`success/error_reason/error_message` + header encoding). Our seller
adapter drives exactly this client (`HttpFacilitatorAdapter`), so the
wire contract is **compatible by construction** — P6 proves it end-to-end.

### 3.3 P6 — pinned lib client against the live facilitator (probed)

`HTTPFacilitatorClientSync.get_supported()` → OK; kinds for
`eip155:84532`: v2 `exact`/`upto`/`batch-settlement`;
`signers["eip155:*"] = ["0xd407e409E34E0b9afb99EcCeb609bDbcD5e7f1bf"]`.
`verify()` with the current buyer payload (§3.5 P5) → parsed cleanly:
`is_valid=False, invalid_reason="invalid_exact_evm_payload"`. Conclusion:
transport, UA handling (httpx), JSON parsing and response modelling all
work against x402.org with the repo's pinned deps — the seller adapter
needs **no transport changes**. (Note: a raw urllib probe was
Cloudflare-blocked with `403 error code: 1010`; curl and the lib's httpx
client were not. Wiring-slice live runs must use the lib client, not
ad-hoc urllib.)

### 3.4 P7 — USDC contract address correction (probed on-chain, read-only RPC)

`eth_getCode`/`eth_call name()`(`0x06fdde03`)/`version()`(`0x54fd4d50`)
against Base Sepolia public RPC:

| Address | Code | name() | version() |
|---|---|---|---|
| `0x036CbD53842c5426634e7929541eC2318f3dCF7c` (human claim C6) | `0x` (none) | — | — |
| `0x036CbD53842c5426634e7929541eC2318f3dCF7e` (pinned lib `default_assets.py:41`) | deployed | `USDC` | `2` |

**Correct Base Sepolia USDC: `0x036CbD53842c5426634e7929541eC2318f3dCF7e`**
for domain `name="USDC", version="2", chainId=84532`. The supplied
`...CF7c` differs in the last hex digit and is not a contract. Any wiring
must use `...CF7e`; the follow-up slice should pin it as a named constant
with this probe recorded (never env-overridable — price/asset drift,
Plan 18 V7).

### 3.5 P2–P5 — invalid `/verify` probe ladder (each isolates one blocker)

All payloads: `authorization{from:0x00…00, to:0x1111…1111, value:"10000",
validAfter:"0", validBefore:"9999999999", nonce:0x00…00(32B)}`,
`signature:0x00…00`(65B), `amount:"10000"`, `payTo:0x1111…1111`,
`maxTimeoutSeconds:3600`, `network:"eip155:84532"`, `scheme:"exact"`
unless varied. HTTP 200 in every case (rejection is in-body, lib-parsed).

| Probe | Variation | Verbatim response body | Isolates |
|---|---|---|---|
| P2 | `asset=<CF7c claim>` **and** `asset="USDC"`, no `extra` | `{"isValid":false,"invalidReason":"invalid_exact_evm_missing_eip712_domain","payer":"0x0000000000000000000000000000000000000000"}` (identical both) | **Blocker B3**: domain `extra` is checked before asset/signature |
| P3 | `asset=<CF7c>`, `extra:{"name":"USDC","version":"2"}` | `{"isValid":false,"invalidReason":"invalid_exact_evm_signature",…}` | With domain present, next gate is the signature (garbage ⇒ invalid) |
| P4 | current buyer signer output verbatim (fake-KMS bytes `00..45`, built offline by real `Signer.build_x402_header`, posted via curl **and** via pinned lib client P6) | `{"isValid":false,"invalidReason":"invalid_exact_evm_payload","invalidMessage":"authorization must be an object"}` | **Blocker B1**: `{"signature":…}` shape rejected |
| P5 | `asset="USDC"`, `extra:{"name":"USDC","version":"2"}` | `{"isValid":false,"invalidReason":"unexpected_error","invalidMessage":"Address \"USDC\" is invalid.\n\n- Address must be a hex value of 20 bytes (40 hex characters).\n- Address must match its checksum counterpart.\n\nVersion: viem@2.48.11",…}` | **Blocker B2**: literal asset reaches address validation and fails (server is viem/TS) |
| P5b | `asset=<CF7e correct>`, same extra | `{"isValid":false,"invalidReason":"invalid_exact_evm_signature",…}` | Correct asset+domain pass all pre-signature stages; only the (deliberately garbage) signature fails — expected terminal state for an invalid probe |

Reading: the facilitator's stage order is payload-shape → domain-extra →
asset-address → recipient/value/timing → signature → on-chain simulation
(last documented, lib `facilitator.py`). A real signer + correct
asset/domain is the only combination that can reach the signature stage
with a passing result. No probe in this ladder can settle anything: payer
is the zero address with a null signature.
### 3.6 Contract mapping vs THIS repo (per-field verdict)

| Contract element | Facilitator (probed/documented) | This repo today | Verdict |
|---|---|---|---|
| Base URL / endpoints | `https://x402.org/facilitator` + `/verify /settle /supported`, keyless | `FACILITATOR_URL` → lib default = same URL; adapter calls lib client | **Compatible as-is** (P1/P6) |
| `scheme`/`network` | `exact` / `eip155:84532` (v2 kind) | `exact` / `eip155:84532` | **Compatible** |
| `amount` | string smallest units, **strict equality** with authorization `value` (documented; FAQ troubleshooting) | `"10000"/"30000"/"20000"` from `ROUTE_PRICES` | **Compatible** |
| `payTo` | must equal authorization `to` (recipient check) | `SELLER_ADDRESS`, buyer three-way check pins it | **Compatible** |
| `asset` | must be a 20-byte contract address (P5); used as EIP-712 `verifyingContract` | literal `"USDC"` both sides | **INCOMPATIBLE — B2** (§3.4 correct address) |
| `extra{name,version}` | **required** in `paymentRequirements.extra` (P2; lib facilitator source agrees) | absent (`extra={}`) both sides | **INCOMPATIBLE — B3**; fix: seller emits `extra={"name":"USDC","version":"2"}` |
| Payload inner | `{authorization{from,to,value,validAfter,validBefore,nonce}, signature:0x+65B}` | `{signature: <KMS sha256 hex>}` | **INCOMPATIBLE — B1** (§4) |
| `maxTimeoutSeconds` ↔ validity window | facilitator checks `validBefore > now+6s`, `validAfter ≤ now` (documented lib source); client sets `validBefore = now + max_timeout` | seller `3600`; buyer derives timeout from matched accepts (`signer.py:239`) | **Compatible once B1 signer exists**; clock-skew risk §8 |
| Headers request | `PAYMENT-SIGNATURE` (v2) documented | buyer emits both `PAYMENT-SIGNATURE`+`X-PAYMENT`; seller reads either | **Compatible** |
| Headers response | 402: `PAYMENT-REQUIRED`; 200: `PAYMENT-RESPONSE` (documented lifecycle) | seller emits both; smoke D6 requires `PAYMENT-RESPONSE` | **Compatible** |
| `/verify` response | `{isValid,invalidReason,invalidMessage,payer}` camelCase | adapter → `VerifyResult{is_valid,invalid_reason,invalid_message,payer}`; seller re-checks `decoded.accepted` vs expected (scheme/amount/asset/network/pay_to) | **Compatible** (P6 parses); note seller trusts buyer-echoed `accepted` for the re-check — with B2 fix, `accepted.asset` must be the contract address on both sides or translation is needed (§6 D2) |
| `/settle` response | `{success,errorReason,errorMessage,payer,transaction,network,amount}` (documented schema) | adapter → `SettleResult{success,response_header,error_reason,error_message}`; `transaction` surfaces only inside the encoded `PAYMENT-RESPONSE` header | **Compatible by schema**; settle execution itself **inferred** (C4), first live proof is the wiring slice's human runbook (§6.3) |
| Replay | on-chain consumed `nonce` (documented simulation) | seller in-memory `sha256(proof)` store, TTL 3600s, per-process | **Complementary**; multi-instance sellers share nothing (known, Plan 18 D2) |

`GET /offers` note: `/offers` carries **no asset field at all** today —
`currency:"USDC"`, `network`, `seller`, routes/prices only
(`main.py:703-717`). The asset question therefore lives entirely in the
402 `accepts` entry (and the buyer's `EXPECTED_ASSET` pin), not in
`/offers`. The human brief's "asset address in `/offers` accepts" phrasing
maps to the 402 accepts entry in this codebase.

## 4. Buyer signing gap — what a real signer must produce

### 4.1 Required artifact (documented: pinned lib client source, read in .venv)

`ExactEvmScheme.create_payment_payload` (EIP-3009 path, the default when
`extra.assetTransferMethod != "permit2"`):

- `authorization = {from: signer.address, to: requirements.pay_to,
  value: requirements.amount, validAfter: "0",
  validBefore: str(now + (max_timeout_seconds or 3600)),
  nonce: create_nonce()}` — 32 random bytes, hex `0x…`.
- EIP-712 typed data: domain `{name, version, chainId: 84532,
  verifyingContract: <asset contract>}` (name/version from
  `requirements.extra`, else lib `get_asset_info` fallback by contract
  address — **no fallback exists for `"USDC"`**, `find_default_asset`
  matches by contract address only); primary type
  `TransferWithAuthorization`; message fields typed
  (`value/validAfter/validBefore` uint256, `nonce` bytes32, addresses).
- `signature = "0x" + signer.sign_typed_data(domain, types,
  "TransferWithAuthorization", message)` — 65-byte `r‖s‖v`, canonical
  low-`s` (facilitator classifies/rejects non-canonical, documented).
- Inner payload `{authorization, signature}` wrapped by the lib into
  `PaymentPayload{x402Version:2, payload, accepted, …}`; wire header is
  the lib encoding — same header our buyer already emits, different inner
  payload.

`Permit2` is the alternative transfer method (`assetTransferMethod:
"permit2"` in extras): different typed data (Permit2 spender/deadline/
nonce), needs a one-time USDC→Permit2 approval (gas-sponsored extensions
exist). **Not recommended here**: EIP-3009 is the default path the
probes exercised, USDC on Base Sepolia supports it (probed `name/version`
+ documented `transferWithAuthorization` settle), and Permit2 adds an
approval precondition to the human checklist.

### 4.2 What pinned deps can/can't do today (probed)

- Buyer: `x402==2.31.0` base — `PaymentPayload`/`PaymentRequirements`/
  header encode-decode + `HTTPFacilitatorClientSync` work; the EVM
  mechanism (`ExactEvmScheme`, `EthAccountSigner`, EIP-712 hashing via
  `eth_abi`/`eth_utils`) **cannot even be imported** (`ImportError`
  above). No `eth_account` in either app's deps or the root gate env.
- Seller: `x402[fastapi]==2.31.0` — facilitator client only; server-side
  scheme crypto is never needed seller-side (facilitator verifies).
- Stdlib `hashlib.sha3_256` is NIST SHA-3, **not** Keccak-256 (Plan 35
  §1.3) — hand-rolled Keccak/EIP-712 in stdlib is rejected; a real signer
  needs the `[evm]` extra (pulls `eth_account`/`eth_abi`/`eth_utils`)
  in *some* package or script environment.

### 4.3 Design options (ranked for the follow-up; human decides §7)

**(a) Script-local raw-key signer — smoke proof only. Rank: 1st for the
next slice.** `scripts/smoke_live_x402.py` gains an opt-in mode where the
*operator's own shell* supplies a testnet private key by env var name
only (§5), the script builds the §4.1 payload behind the **existing**
Plan 35 preflight + `Signer.verify_accepts` gate (three-way check
unchanged; only the signing primitive behind it changes), and calls the
deployed seller. Key never enters the repo, tests, fixtures, or logs;
tests use a fake signer with recorded-shape fixtures (§6.2). Requires:
`x402[evm]` (or `eth_account`) in the script's runtime env — root dev
group or a script-scoped extra, human-gated dep change; **and** a
recorded human deviation from ADR 0003's KMS seam + Plan 35 D5's raw-key
refusal matrix, scoped to *"manual operator script, testnet only, key
funded with ≤ a few USDC of testnet value"*. Fastest path to a real
settle proof; proves seller+facilitator+chain end-to-end; proves nothing
about production key custody.

**(b) AWS KMS EIP-712 signing — production buyer path. Rank: 1st for
production, 2nd for the next slice.** Keep `KmsSignerAdapter` seam:
compute the §4.1 EIP-712 digest with `[evm]` hashing helpers, sign the
digest via KMS `DIGEST` (unchanged port), convert DER → `r‖s‖v`
(derive recovery id by ecrecover-parity against the payer address; needs
`eth_account` recover helpers — importable offline, no key material).
Matches ADR 0003, no custody deviation. Costs: the DER→v derivation +
low-`s` normalisation must be mutation-hardened (wrong `v` = silent
invalid signature); KMS wallet must be funded (§5); still needs `[evm]`
for hashing. This is Plan 35's deferred option B, now scoped by probes.

**(c) x402 python client wallet flow (`x402ClientSync` +
`ExactEvmScheme(EthAccountSigner)`). Rank: rejected as a production
flow; acceptable only as (a)'s implementation inside the smoke script.**
The lib client auto-retries on 402 — Plan 23 §1.4/§2.3 rejects wrappers
that bypass `BudgetGuardCore`+`Signer`. Embedding it in `buyer_api`
would break ADR 0003 (raw-key `EthAccountSigner`) and the executor's
single-sign accounting. Inside the manual script, behind the existing
preflight/verify gate, it is just (a) with less hand-rolled payload code.

**Nonce + window alignment (all options):** fresh 32-byte CSPRNG nonce
per signing (never derived from payload hash — two identical payments
must not collide; on-chain `authorizationState` is the replay backstop,
seller store is the first line); `validAfter="0"`,
`validBefore = now + maxTimeoutSeconds` from the matched accepts entry
(seller `3600`), facilitator requires `validBefore ≥ now+6` — sign
immediately before the retry, never cache a signed payload across
retries (executor already signs exactly once; keep that invariant).
## 5. Funds, gas, and the human env checklist

### 5.1 Who needs what (documented + inferred; no agent execution)

| Actor | Needs | Why |
|---|---|---|
| Buyer wallet | **Base Sepolia USDC ≥ amount** (0.01 cheapest route) | Facilitator simulation checks balance before settle (C3) |
| Buyer wallet | **No ETH for settle** under EIP-3009 exact | Facilitator signer submits `transferWithAuthorization` and pays gas (C4: documented lib settle + probed advertised signer `0xd407…f1bf`). ETH is still useful for faucet/swap steps below and if Permit2 were chosen |
| Seller wallet (`pay_to`) | **Nothing** (no USDC, no ETH) | Receives USDC via the authorization transfer; facilitator pays gas |
| Facilitator | Own Base Sepolia ETH float | Operator's problem; if x402.org's signer runs dry, settles fail closed with a facilitator error — seller withholds resource (§8) |

Exact-amount rule (documented, FAQ): the exact scheme requires strict
equality between authorization `value` and required `amount` — no
overpayment. Our amounts are fixed by `ROUTE_PRICES`, so this is already
satisfied by construction once B1–B3 land.

### 5.2 Human checklist (coordinator/operator executed; agents never handle keys or funds)

1. Create/choose the testnet buyer wallet in the human's other project;
   record **only its public address** for step 3.
2. Fund it: Base Sepolia ETH from a faucet (e.g. the Base Sepolia faucet
   linked from docs.base.org, or QuickNode's Base Sepolia faucet) — for
   wallet setup/swaps; USDC from Circle's faucet
   (`faucet.circle.com` → Base Sepolia) or by swapping ETH. Target
   balance: ≥ 0.03 USDC (one run of each route) plus slack. Verify on
   Basescan (address page shows token balances) — screenshot/quote the
   **address + balances only**.
3. Deploy/configure the seller with `SELLER_ADDRESS` = the receiving
   address (§5.3) and `FACILITATOR_URL=https://x402.org/facilitator`
   (already the code default; set explicitly for the live run).
4. Run the wiring slice's human runbook (§6.3): script `--dry-run`
   first, then `--live` against the deployed seller. Expected evidence:
   exit 0 + `PAYMENT-RESPONSE` header + tx hash on Basescan.
5. Mainnet is **out of scope** for x402.org (C5): a future mainnet move
   means CDP facilitator + API credentials + funded mainnet wallets —
   separate human decision, not this slice.

### 5.3 Env-var checklist — NAMES + public values only

No private-key **value** is requested, recorded, or committed anywhere in
this investigation. The private-key row names the variable the *human's
own shell* would set for option (a) only; the agent must never see it.

| Name | Value class | Required for | Notes |
|---|---|---|---|
| `FACILITATOR_URL` | public URL, default `https://x402.org/facilitator` | seller live run | already code default (`main.py:478`); set explicitly in the runbook |
| `SELLER_ADDRESS` | **public address** | seller `pay_to`; buyer expects it | exists in `.env.example` (twice, conflicting local values `0x` / `0x1111…` — wiring slice should dedupe comments; doc-only preference still applies here) |
| `SELLER_BASE_URL` | public URL | smoke `--live` | name already used by Plan 35 script |
| `BUYER_WALLET_ADDRESS` | **public address** of human test wallet | smoke `--live`, option (a)/(b) payer | must match the funded wallet (§5.2 step 2) |
| `EVM_PRIVATE_KEY` | **secret — NAME ONLY, option (a) only** | script-local raw-key signer | value lives only in the operator's shell env; **never** in repo/.env committed files/chat. Plan 35 currently *refuses* this name — option (a) needs the §7 deviation to lift that refusal for the smoke mode only |
| `X402_KMS_KEY_ID` | key **id** (not material) | option (b) / current Plan 35 `--live` | existing name (`signer.py:46`); 64-hex-shaped values refused by script preflight |

Deliberately **not** env vars: USDC contract address and domain
name/version (pin as code constants with §3.4 probe recorded — env
override would let a typo silently break every live payment, and the
CF7c/CF7e incident shows typos happen).

## 6. Proposed follow-up wiring slice (outline only — human gate §7 first)

Sequencing per Plan 12/15: specifier freeze → human approval → coder →
cleaner → architect → hardender → qa → human sign-off. One slice at a
time; this investigation authorizes none of it.

### 6.1 Seller + buyer contract changes (the B1–B3 fix)

- **Seller** (`main.py`): `payment_requirements_for` gains
  `extra={"name":"USDC","version":"2"}`; asset decision per D2 (§7):
  either (recommended) `asset` becomes the `...CF7e` contract constant
  in accepts **with a frozen-text delta** (ACC-026/032 pin `"USDC"` —
  human freeze call), or adapter-side translation keeps wire `"USDC"`
  and translates to contract+extra only when calling the facilitator
  (buyer then signs with `verifyingContract=CF7e` while echoing
  `accepted.asset="USDC"`; facilitator-side acceptance of that split is
  **inferred, not probed to signature stage** — the P5/P5b probes show
  the facilitator validates the *requirements* asset it receives).
  `/offers` shape unchanged either way (no asset field today).
- **Buyer signer** (`signer.py`): option (a) script-local first (§4.3a),
  option (b) KMS later; `verify_accepts` three-way check extended to
  also pin asset==contract (or the D2 translation) and domain extra
  presence; `build_x402_header` emits §4.1 inner payload; single-sign
  invariant and dual-header emit unchanged. `[evm]` extra added where
  the human gate assigns it (buyer deps for (b); script runtime env for
  (a)) with lockfile regeneration by the principal.
- **No gate loosening**: CRAP<10, mutation and frozen ACCs run offline
  exactly as today; live runs are operator evidence (§6.3), never gate
  inputs (ADR 0005).

### 6.2 Offline tests (supplement; frozen ACCs stay the acceptance)

Recorded-shape fixtures from this investigation's probes (no live calls):
buyer-shaped payload rejected (`invalid_exact_evm_payload`), missing
extra rejected, `asset:"USDC"` rejected at the (fake) facilitator
boundary, correct-shape payload accepted by a fake facilitator port
asserting authorization fields + domain + low-`s` (§4.1). Plus mutation
fodder: nonce freshness (two signings differ), `validBefore` derivation
from `max_timeout_seconds`, asset-constant pin (`...CF7e`, regression
test for the CF7c typo), DER→v derivation vectors for option (b).

### 6.3 Live runbook (human-executed, wiring slice exit evidence)

1. `uv run python scripts/smoke_live_x402.py --dry-run` — quote verbatim.
2. Fund wallet (§5.2); confirm USDC balance on Basescan.
3. Deploy seller with §5.3 env; `GET /offers` shows route+price+seller.
4. `--live` run (option (a) shell env, or (b) KMS): expect exit 0 only
   with 200 + `PAYMENT-RESPONSE`; quote the decoded header's
   `transaction` and the Basescan tx page (amount 0.01, from buyer, to
   seller). Any 402 abort path quotes the facilitator `invalidReason`
   via seller logs — fail-closed is correct behaviour, not a pass.
5. Replay check: re-send the same signed retry → seller 402 (replay
   store), no second settle.
## 7. Human decisions (recorded 2026-12-12) + original recommendations

> **Recorded 2026-12-12** (human answers given in the main coordinator
> session, relayed verbatim-adjacent; all five recommendations below were
> **accepted as written** — decision labels quoted from the human's
> answers):
>
> - **D1 — DECIDED: "Script-local EIP-712 signer (Recommended)"** —
>   script-local env-key signer for the smoke-proof wiring slice (key
>   only in human-local `.env` at runtime, never repo/tests), recorded
>   ADR 0003/Plan 35-D5 deviation scoped to the manual testnet script;
>   KMS EIP-712 production signer is follow-on.
> - **D2 — DECIDED: "Contract constant + freeze delta (Recommended)"** —
>   wire asset =
>   `0x036CbD53842c5426634e7929541eC2318f3dCF7e` + freeze delta for the
>   ACC-026/032 `"USDC"` pin in the wiring slice.
> - **D3 — DECIDED: "Seller emits extra (Recommended)"** — seller emits
>   `extra={"name":"USDC","version":"2"}` single-sourced with the asset
>   constant; buyer refuses accepts missing it before signing.
> - **D4 — DECIDED: "Cheapest route only (Recommended)"** — first settle
>   proof = `aggregator_coupons` 0.01 only.
> - **D5 — DECIDED: "Append names now"** — the wiring slice appends the
>   §5.3 env NAMES (empty values, no secrets ever) to `.env.example`
>   (the dedupe note for the doubled `SELLER_ADDRESS` in the human's
>   other project applies to their copy, not ours).
>
> The wiring slice is now unblocked for specifier work on D1–D5 as
> recorded; no other decision in §6 changes. Original recommendation
> text follows verbatim for the record:

- **D1 — Signer path.** *Recommend:* (a) script-local EIP-712 signer for
  the smoke-proof slice, (b) KMS EIP-712 as the follow-on production
  signer slice; reject (c) in `buyer_api`. (a) needs an explicit,
  recorded ADR 0003/Plan 35-D5 deviation scoped to the manual testnet
  script. Alternative: skip (a), go straight to (b) — slower, but no
  deviation; the facilitator contract risk is identical either way
  (§3.5 probes already de-risk it).
- **D2 — Asset representation.** *Recommend:* wire asset = contract
  constant `0x036CbD53842c5426634e7929541eC2318f3dCF7e` + freeze delta
  for ACC-026/032's `"USDC"` pin (Plan 18 V6 anticipated exactly this:
  "flagged as freeze-review item only if a real facilitator rejects the
  literal" — it does, P5). Alternative: adapter-side translation keeping
  wire `"USDC"` — preserves frozen text, but the facilitator seeing a
  split accepted/requirements asset is inferred-only until a live
  signature-stage probe confirms it.
- **D3 — Domain extra source.** *Recommend:* seller emits
  `extra={"name":"USDC","version":"2"}` in accepts (single source with
  the asset constant); buyer refuses accepts missing it (fail before
  signing). Alternative: buyer-side `get_asset_info` fallback only —
  works for the contract asset, but hides seller misconfiguration.
- **D4 — Scope of live proof.** *Recommend:* cheapest route only
  (`aggregator_coupons`, 0.01) for the first settle, per Plan 35 D2;
  other routes reuse the same signer/gate. Alternative: all three
  routes live in the wiring slice (2 extra funded runs, little added
  signal).
- **D5 — `.env.example`.** *Recommend:* doc-only (this plan lists names;
  no `.env.example` edit in this investigation slice). The wiring slice
  may append the §5.3 names with empty values + the dedupe note for the
  doubled `SELLER_ADDRESS` — human may also approve that append now;
  either way no secret values ever.

## 8. Risks

1. **Testnet-only facilitator.** x402.org has no mainnet EVM kind
   (probed P1; FAQ documented). Anything beyond Base Sepolia needs CDP
   (keys, fees) or another production facilitator — separate decision.
2. **Facilitator trust/availability.** A malicious or broken facilitator
   cannot forge settlement (buyer-signed payload, on-chain check —
   documented FAQ), but it *can* refuse, delay, or misreport: seller
   fails closed on any settle error (resource withheld), which is safe
   but makes x402.org an availability dependency for live runs. Its
   signer float running dry looks identical to a code bug — runbook
   quotes `invalidReason` before touching code.
3. **Replay/nonce.** Seller replay store is per-process memory (Plan 18
   D2): a restarted or multi-instance seller forgets proofs; on-chain
   nonce consumption is the backstop (second settle reverts). Buyer must
   never reuse a nonce (§4.3); seller must never prune before
   `validBefore` passes.
4. **Amount/address typos are silent-killers.** Strict-equality amounts
   and the probed CF7c/CF7e one-digit error (C6) show the failure mode:
   everything looks wired, facilitator says no. Mitigation: pinned
   constants + regression test (§6.2), Basescan verification (§5.2).
5. **Clock skew.** `validBefore = now+3600` with facilitator 6s buffer:
   a buyer clock minutes fast signs already-expired authorizations.
   Script/operator machines on NTP; signer derives `now` at sign time.
6. **Frozen-pin friction.** D2's delta touches ACC-026/032 wording;
   until the human freezes it, the honest status is "live-incompatible
   by frozen design", not a bug. ADR 0005 loop caps apply to the wiring
   slice's gates as usual (2 per cause → escalate).
7. **Evidence honesty.** `/settle` success remains *inferred* until the
   wiring slice's human runbook (§6.3) produces a tx hash. No document
   may quote this investigation as "live payment works" (Plan 35 §7 R1
   precedent).

## 9. Sources

- Probed 2026-12-12: `GET https://x402.org/facilitator/supported`;
  `POST /verify` ladder P2–P5b (curl + pinned lib client);
  Base Sepolia public RPC `eth_getCode`/`eth_call` for §3.4.
- Fetched 2026-12-12: `https://docs.x402.org/faq` (testnet-only x402.org,
  strict amount equality, seller refund note);
  `https://docs.x402.org/dev-tools/facilitators` ("Public testnet /
  quickstart: use the x402.org facilitator… requires no setup");
  `https://docs.cdp.coinbase.com/x402/seller/facilitator` (CDP auth +
  pricing + networks).
- Installed pinned source (read, .venv): `x402/http/facilitator_client*.py`
  (wire body, defaults), `x402/mechanisms/evm/exact/client.py` (§4.1
  payload construction), `.../exact/facilitator.py` (verify order, settle),
  `.../eip712.py` (domain/hash), `.../default_assets.py:39-47` (CF7e pin),
  `x402/schemas/{payments,responses}.py` (response fields).
- Repo anchors: §1 tables; Plan 18 V6/D1–D8, Plan 23 §1.3/§2.1, Plan 35
  §1.3/D1–D8. Supplied-but-not-fetched URLs (thecodebarbarian.com,
  wordpress.org plugin page, zread.ai, solana.com facilitator docs,
  remix-ide docs) are superseded by the probed evidence above; fetching
  them would add no contract fact this investigation lacks.

## 10. Handoff

```
goal: docs/plans/38-x402-org-facilitator.md ONLY (investigation + design);
  no code, no settlement, no wallet handling
acceptance: none — no frozen ACC touched, no Gherkin delta applied
  (DELTA for ACC-026/032 proposed in §7 D2 for human freeze)
diff: this plan file only
gates: none run (spec-only slice); probes were read-only live requests
  (P1 GET /supported; P2-P5b invalid POST /verify; P7 public-RPC reads;
  P6 pinned-lib-client GET /supported + invalid verify)
verdict: GO-WITH-WIRING — facilitator live+keyless+exact/84532 probed;
  B1 buyer payload shape, B2 asset literal, B3 missing domain extra each
  probed as blockers; C6 supplied USDC address corrected (CF7c→CF7e)
loops: 0
pending: D1-D5 DECIDED by human 2026-12-12 (§7 recorded block); ACC-026/032
  freeze delta (D2) and wiring slice specification are the next steps
risks: testnet-only; settle execution inferred until §6.3 runbook;
  frozen asset pin; ADR 0003 deviation needed for option (a)
```





