# 42 — CDP facilitator switch: env-selected CDP config in the seller adapter (working spec)

> **Status: DRAFT — human gate pending.** Nothing in this document
> changes behavior, frozen text, or dependencies until the human
> approves §4 (notably the precedence rule D1, the dependency decision
> D4, and the zero-delta frozen disposition D6). No `.feature`, code,
> or lockfile file is changed by this document; the coder implements
> §3 only after approval.
> Authority: ADR 0005 (pinned gates only truth; frozen human acceptance
> before coding; author ≠ reviewer), ADR 0001 (oracle sole price truth;
> `commit_order` carries no prices — untouched here), ADR 0003 (signer
> KMS seam — untouched; CDP API credentials are a facilitator credential
> class, **not** a wallet private key and not a signer input), Plan 40
> (§3.1 seller adapter boundary, §7 runbook — superseded only on the
> facilitator-env step, per §1.4 evidence), Plan 41 §3.1/§4 (live settle
> is the next step; "a dry signer float looks like a code bug" caveat),
> Plan 38 (keyless x402.org facilitator assumption — now falsified for
> settle by §1.4), Plan 18 (gate order proof → replay → verify →
> settle; fail-closed 402, ACC-063), Plan 19 §2 (parallel slices).
> Provenance: `gauntlet_specifier`, 2026-12-12; base `main` @ `566ab14`;
> loop count: 1 (initial spec). Inventory re-verified this session
> against this worktree + pinned `.venv` `x402==2.31.0` source (read-only).
> CDP-side facts in §1.3 are principal probe results (2026-12-12),
> quoted as provenance — the specifier ran **no** live call.
> Slice allowlist (proposed): `apps/seller-api/**` (adapter, pyproject,
> tests), `tests/test_seller_hardening.py` (root mutation mirror,
> §5–§6), `.env.example`, this plan; `uv.lock` **only** if D4 approves
> the `cdp-sdk` dependency (generated regen, no hand-edit).
> Forbidden: `features/**` (zero delta, D6), `packages/**`, `infra/**`,
> `apps/buyer-api/**`, `scripts/**`, root
> `pyproject.toml`, any key value anywhere (repo/docs/chat/logs).

**Human goal:** the x402.org facilitator hot wallet is drained of ETH,
so no settle can broadcast there (§1.4) even though our payload is
proven settleable. Switch the seller's facilitator to CDP
(`https://api.cdp.coinbase.com/platform/v2/x402`) by environment
selection inside the existing seller adapter: CDP credentials present
→ CDP config; absent → today's behavior byte-identical. First live
proof remains the **human-run** Plan 40 smoke (cheapest route 0.01),
preceded by an operator-side authenticated `/supported` probe (§7).
Agents never run live, never settle, never handle a CDP key **value**.
Offline gates stay the only acceptance truth (ADR 0005).

## 1. Inventory (verified 2026-12-12, this worktree)

### 1.1 Seller adapter today (`apps/seller-api/src/seller_api/main.py`)

| Fact | Anchor |
|---|---|
| `NETWORK="eip155:84532"`, `USDC_ASSET=0x036C…CF7e`, `extra{name,version}` emission (Plan 40 landed) | `:52-58, 82-93` |
| `HttpFacilitatorAdapter(facilitator_url=None, client=None)`: arg → `FACILITATOR_URL` env → lib `DEFAULT_FACILITATOR_URL`; lazy client built on first use | `:494-514` |
| Lazy build is exactly `HTTPFacilitatorClientSync(FacilitatorConfig(url=self._url))`, local import inside `_facilitator_client()` | `:509-514` |
| `verify`/`settle` faithfully return `invalid_reason`/`error_reason` (+ messages, payer) in `VerifyResult`/`SettleResult`; transport exceptions propagate | `:524-558` |
| Gate **discards** those reasons: `_check_payment`/`_settle_or_402` map every failure (incl. exceptions) to the same 402, nothing logged | `:617-643` |
| `create_app(*, facilitator=None, facilitator_url=None, …)`: injected `facilitator=` wins; else `HttpFacilitatorAdapter(facilitator_url)` | `:700-720` |
| No CDP reference anywhere: no `CDP_API_KEY_*`, no `cdp` import, no `create_headers` in `apps/`, `packages/`, root config, `.env.example` (grep-verified this session) | — |

`facilitator_url` occurs **only** in `main.py` (grep-verified): no host
composition passes it today, so the env-only production path is
`create_app()` → adapter `facilitator_url=None` → `FACILITATOR_URL` →
lib default. Deps: `x402[fastapi]==2.31.0`, no CDP SDK, no direct
`cryptography` (`apps/seller-api/pyproject.toml:6-14`; `cryptography`
exists only as a transitive lock entry via other workspace members).

### 1.2 Pinned lib config surface (`.venv` source read, `x402==2.31.0`)

- `x402/http/facilitator_client_base.py:152-160`: `FacilitatorConfig`
  dataclass has `url`, `timeout`, `http_client`, `auth_provider`,
  `identifier`.
- `:171-192` (dict branch): `HTTPFacilitatorClientSync({"url": …,
  "create_headers": callable})` wraps the callable in
  `CreateHeadersAuthProvider` (`:56-87`) and produces per-path
  `AuthHeaders{verify, settle, supported, bazaar}`; a flat (non
  path-keyed) headers dict is rejected with `ValueError` (`:72-81`).
- `:227-249`: headers are fetched **per request** (`get_auth_headers()`
  inside each `_get_*_headers`), so JWTs are minted per operation —
  there is no adapter-side auth caching to get wrong.
- Sync client protocol exposes `get_supported()` (`:142-144`) — the
  operator probe in §7 uses the same builder + this call.

### 1.3 CDP facts (principal probe, 2026-12-12 — provenance, not re-probed)

| Fact | Value |
|---|---|
| Endpoint | `https://api.cdp.coinbase.com/platform/v2/x402`; unauthenticated `/supported` → **401** |
| Supported kinds | `eip155:84532` testnet + `exact` scheme (docs.cdp.coinbase.com/x402/seller/facilitator) — matches our frozen `NETWORK`/scheme pins |
| Pricing | first 1,000 onchain facilitator txs/month free; `verify` free |
| Python SDK | `cdp.x402.create_facilitator_config(api_key_id=None, api_key_secret=None)` reads env `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET`, returns `{"url": <CDP endpoint>, "create_headers": <per-path JWT ES256 headers for verify/settle/supported>}` — exactly the dict shape §1.2 consumes |
| JWT shape (SDK source, per principal) | ES256; claims `iss="cdp"`, `sub=<key id>`, `aud="cdp_service"`, `uri=<method host path>` per operation, plus standard time claims. Quoted here as diagnostics for the rejected hand-rolled alternative (D4) — under the recommendation the SDK owns this |

### 1.4 Why now (evidence, 2026-12-12)

x402.org facilitator hot wallet `0xd407e409E34E0b9afb99EcCeb609bDbcD5e7f1bf`
holds `0x7653934d1b` wei (≈0.000000508 ETH) — **less than one settle's
≈0.000000514 ETH gas fee**; last broadcast tx 16:59 UTC. Our payload is
proven settleable (facilitator `/verify` valid; `eth_call` replay
succeeds on Base Sepolia), so the blocker is facilitator float, not
wire format — the Plan 41 §4 caveat ("a dry signer float looks like a
code bug") instantiated. Human decision (recorded by principal):
switch facilitator to CDP; human already has a CDP account; keys are
generated by the human into the local `.env` / host process env only —
**no key value ever enters repo, docs, chat, logs, or diffs**.

### 1.5 Test seams today

- `apps/seller-api/tests/test_facilitator_adapter.py:46-80`:
  `FakeSyncFacilitatorClient` injected via adapter `client=` seam —
  zero network, pins verify/settle passthrough + exception propagation.
- `apps/seller-api/tests/conftest.py:80-89`: `build_client()` wires
  `create_app(facilitator=FakeFacilitator)` — frozen seller scenarios
  execute against this port seam, never the real adapter.
- Plan 41 §4 blind spot stands: mutmut collects only root `tests/`, so
  selection logic needs a root mirror (`tests/test_seller_hardening.py`)
  or its mutants cannot be killed.

## 2. Frozen disposition (DRAFT — human acknowledges at gate)

**Zero delta. No new, amended, or retired frozen scenario.** Rationale:

1. The wire protocol is identical: same `/verify` + `/settle` bodies,
   same 402/`PAYMENT-REQUIRED`/`PAYMENT-RESPONSE` shapes, same
   requirements (`exact`, `eip155:84532`, contract asset, amounts,
   `extra{name,version}` — Plan 40). CDP differs only **below** the
   `FacilitatorPort` seam: transport URL + an `Authorization` header
   minted per request by the lib's auth provider (§1.2).
2. Every bound seller ACC injects fakes at the `FacilitatorPort`
   (`create_app(facilitator=…)`) or adapter `client=` seam (§1.5); the
   CDP branch never executes under bdd (port injected ⇒ adapter not
   built; env unset in the harness in any case). ACC-026/031/032/065
   (Plan 40 delta, landed) and all other frozen ACCs are untouched.
3. `/offers` shape, route prices, and gate order are unchanged; the
   CDP credential is host configuration, not externally visible seller
   behavior (a client cannot distinguish facilitator backends except
   by `PAYMENT-RESPONSE` settlement evidence, which is the x402
   contract either way).

Consequence: `features/**` is **forbidden** in this slice (allowlist
header). If the human prefers a frozen pin for the precedence rule, that
is a separate freeze review — the recommendation is **no** (precedence
is pinned by supplement + mutation tests, §5–§6, like Plan 40's
extra-refusal leg). The observability gap (§1.1, reasons discarded at
`:617-643`) is likewise **not** a frozen change: see D7.

## 3. Slice content

### 3.1 Selection precedence (the behavioral core)

Evaluated **lazily** inside `_facilitator_client()` on first paid use
(D2), in this exact order. First match wins; no other branch executes.

| # | Condition | Selected config |
|---|---|---|
| 1 | `client=` injected at construction (existing seam) | That client object; no config built, env never read |
| 2 | Explicit `facilitator_url` arg non-empty (`""`/None = not explicit, matching today's `or` chain `:504-506`) | Legacy object config `FacilitatorConfig(url=<arg>)` — byte-identical to today |
| 3 | **Both** `CDP_API_KEY_ID` and `CDP_API_KEY_SECRET` set non-empty after `.strip()` | CDP dict config from the factory (§3.2): `{"url": <CDP endpoint>, "create_headers": …}` passed through **unmodified** to `HTTPFacilitatorClientSync` |
| 4 | Both CDP vars absent/whitespace-only | Legacy object config `FacilitatorConfig(url=self._url)` where `_url` = `FACILITATOR_URL` env → lib default `https://x402.org/facilitator` — byte-identical to today |
| 5 | **Exactly one** CDP var set non-empty | **Fail closed:** raise `ValueError` naming both variable **names** (never values) at client-build time (§3.3). Never falls through to row 4 |

Deliberate consequences, stated so the human approves them knowingly:

- **Row 3 beats row 4's `FACILITATOR_URL`:** existing host envs may set
  `FACILITATOR_URL=https://x402.org/facilitator` (Plan 40 §7 runbook
  does). If the URL env won, an operator adding CDP keys would silently
  keep hitting the drained facilitator — the exact failure this slice
  exists to fix. CDP presence is the opt-in signal; the URL env is the
  legacy default. (Runbook §7 still recommends *unsetting*
  `FACILITATOR_URL` on the CDP host: precedence is the safety net, not
  the operating mode.)
- **Row 2 beats row 3:** an explicit constructor argument is code-level
  intent (tests, host composition) and must stay deterministic against
  ambient env. No production composition passes the arg today (§1.1).
- **Row 5 never falls back:** one key set is operator intent to use
  CDP with a misconfiguration; silently downgrading to x402.org would
  mask it (and, post-drain, fail live anyway). The raise propagates
  through `verify`/`settle` → gate maps to 402 (ACC-063 fail-closed);
  `/offers` and unpaid 402s are unaffected (D2).
- Any error **inside** row 3 (SDK missing/broken, malformed secret
  format rejected by the SDK, CDP 401/5xx at request time) propagates
  the same way. There is **no catch-and-fallback** from the CDP branch
  to x402.org under any circumstance.

### 3.2 Construction, seams, and pass-through

- The adapter gains two keyword-only injection seams, following the
  existing `client=` precedent (`:503`): `cdp_config_factory` (default:
  production builder that lazily imports `cdp.x402` and calls
  `create_facilitator_config()` with no args — the SDK reads the env
  itself) and `http_client_factory` (default: `HTTPFacilitatorClientSync`).
  Both default to `None` → production behavior; neither gains a CLI or
  `create_app` parameter (D3).
- Legacy rows (2/4) keep today's exact construction:
  `http_client_factory(FacilitatorConfig(url=…))` with the local
  `x402.http` import as today (`:511-513`). Row 3:
  `http_client_factory(cdp_config_factory())` — the dict is handed over
  as-is; adapter code never reads, copies, or mutates `create_headers`.
- Client construction remains **cached after first build** (today's
  `self._client` pattern, `:510-514`): env changes after the first paid
  call do not re-select — same snapshot semantics as `self._url` today.
  Restarting the seller picks up new env (§7 rollback = unset + restart).
- `create_app` signature and body are **unchanged** (`:700-720`
  forwards `facilitator_url` as today). Production CDP selection needs
  zero composition change — env only — which is the point of the slice.
- `verify`/`settle` bodies (`:524-558`), undecodable-payload handling,
  and reason passthrough are **unchanged in both modes**; the success
  header encoding path is untouched.
- No new seller route (no `/supported` debug endpoint — rejected, D3/D9):
  the operator probe (§7) is outside the seller process.

### 3.3 Key hygiene + lazy discipline

- **Values are never stored.** Selection reads presence only:
  `.strip()` non-empty booleans bound to locals inside
  `_facilitator_client()`, discarded on return. The secret value is
  never copied into `self`, the config dict (SDK-owned closure), any
  attribute, `repr`, exception message, or log line. The adapter has no
  `__repr__` today and gains none. (The lib client object necessarily
  holds the SDK closure; nothing in seller code surfaces it.)
- **Partial-env error text** is names-only, e.g. `CDP_API_KEY_ID and
  CDP_API_KEY_SECRET must both be set (or both unset)` — pinned by
  sentinel assertions (§5 C5).
- **Both-set-but-malformed** secrets are **not** pre-validated by
  adapter code (no PEM/base64 parsing seller-side): the SDK factory
  raises at build time → propagates fail-closed (§3.1 row 5 tail). This
  keeps all CDP-format knowledge in the SDK (D4) and all seller-side
  surface to presence booleans.
- **Lazy imports preserved:** `cdp` is imported only inside the
  production CDP factory, only when row 3 fires. Importing
  `seller_api.main`, constructing the adapter or the app, serving
  `/offers`, the injected-`client=` path, and both legacy rows perform
  **zero** `cdp` imports and zero CDP env reads (mirrors the lazy
  `boto3` precedent in `DynamoCatalogSource`, `:186-195`, and today's
  lazy `x402.http` import, `:511`). Pinned by §5 C3.
- CDP keys are **facilitator API credentials, not wallet keys**: ADR
  0003 signer refusals, `RAW_KEY_ENVS` smoke rules, and `BUYER_PRIVATE_KEY`
  handling (Plan 40) are unaffected and gain no CDP names — the smoke
  script never talks to CDP directly (seller-mediated only, §7).

### 3.4 Dependency decision (see D4 — gate item)

*Recommend (a) — official CDP Python SDK.* Add the `cdp-sdk` package
(exact pin resolved at implementation time from the registry,
recorded verbatim in the lock diff for the human's PR review) to
`apps/seller-api/pyproject.toml` + `uv.lock` regen via `uv`
(generated artifact — explicit gate approval, **no hand-edit**,
following the Plan 40 D6′ precedent; coder records the lock diff stat
and the resolved version in the PR body). The import stays lazy (§3.3),
so legacy/injected paths never load it.

Rejected *(b) hand-rolled ES256 JWT* with the already-transitive
`cryptography` (promoted to a direct seller dep): the signer is small
(EC P-256 + SHA-256 + base64url) but the correctness surface is not —
per-operation `uri` construction (§1.3), CDP key-secret formats
(PEM/escaped-newline quirks), `kid`/algorithm headers, clock-skew
windows — and **offline gates cannot validate any of it against real
CDP auth**; only the human `/supported` probe could, turning the first
live failure into our crypto bug report. This is the same judgment as
Plan 40 §3.4 (hand-rolled Keccak/secp256k1 rejected there): canonical
vendor code over hand-rolled auth crypto. The known cost — SDK weight
and lock churn — is accepted knowingly and bounded by a stop-condition:
if the resolved lock delta conflicts with pinned `x402==2.31.0` or the
human judges the weight unacceptable at PR review, implementation
**stops and returns to the human**; hand-rolling becomes a new explicit
decision, never a coder fallback. (Diagnostics in §1.3 are recorded so
that fallback decision, if ever taken, starts from the SDK's claims
rather than guesswork.)

### 3.5 Env names (`.env.example` append — D8)

Append at EOF (after the Plan 40 block, `.env.example:45-57`),
**names with empty values + comments only**; never touch existing
lines (the pre-existing `SELLER_ADDRESS` dup `:12/:29` remains
note-only, as in Plan 40):

```dotenv
# CDP facilitator (Plan 42) — names only; fill in a LOCAL copy of .env
# or the seller host process env, never commit values.
# Both set (non-empty) -> CDP facilitator selected, taking precedence
# over FACILITATOR_URL. Unset both to fall back to x402.org.
# Exactly one set -> paid calls fail closed (402), never a fallback.
CDP_API_KEY_ID=
CDP_API_KEY_SECRET=
```

## 4. Human decisions (recommendation-first)

- **D1 — Selection precedence.** *Recommend §3.1 exactly*: injected
  `client=`/`facilitator=` > explicit non-empty `facilitator_url` arg >
  both-CDP-env → CDP dict config > `FACILITATOR_URL` env > lib default;
  exactly-one-CDP-var → fail-closed raise at first paid call, never
  fallback. Alternative: `FACILITATOR_URL` env beats CDP env (rejected:
  Plan-40-style host envs set the URL explicitly, so CDP opt-in would
  silently no-op against the drained facilitator). Alternative: partial
  env falls back to x402.org (rejected: masks misconfiguration).
- **D2 — Lazy timing preserved.** *Recommend §3.2/§3.3*: selection and
  construction inside `_facilitator_client()` at first paid call;
  import/`create_app`/`/offers` never import `cdp`, never read CDP env,
  never raise for partial env. Alternative: validate at app startup
  (rejected: breaks `/offers`-always-up and today's lazy-transport
  invariant `:497-498`; a typo'd host env would take the free route
  down with the paid ones).
- **D3 — Seams.** *Recommend §3.2*: keyword-only `cdp_config_factory` +
  `http_client_factory` on the adapter (defaults = production), reusing
  the existing `FakeSyncFacilitatorClient`; `create_app` signature
  unchanged; no debug route. Alternatives: monkeypatching the
  method-local import (rejected: fragile patch target, against the
  construction-injection house style `:653-655`); new `create_app`
  params (rejected: production path is env-driven, scope).
- **D4 — Dependency (CRITICAL gate item).** *Recommend (a)* official
  `cdp-sdk` in `apps/seller-api/pyproject.toml` (exact resolved pin
  recorded at implementation) + sanctioned `uv.lock` regen (§3.4);
  reject (b) hand-rolled ES256 JWT. Stop-condition: lock conflict with
  `x402==2.31.0` or unacceptable weight at PR review → loop back to
  human, no silent pivot to (b).
- **D5 — Key hygiene.** *Recommend §3.3*: presence booleans only,
  values never stored/logged/repr'd, SDK reads env itself, no
  seller-side format pre-validation, partial-env message names-only.
- **D6 — Frozen disposition.** *Recommend zero delta* (§2): no
  `features/**` edits, no hardender delta, no re-freeze; human
  acknowledges wire/seam equivalence at this gate.
- **D7 — Observability of discard reasons.** *Recommend **exclude**
  from this slice; register as the immediate follow-on slice.* The
  seller today discards `invalid_reason`/`error_reason` at the gate
  (`:617-643`) — a real gap (Plan 40 §7.4's "quotes the facilitator
  `invalidReason` via seller logs" does not hold against current code;
  flagged here so no runbook relies on it). Excluded because: (i) this
  slice already carries the dep/lock decision (D4) — keep the diff
  reviewable around one risk; (ii) gate logging touches
  `_check_payment`/`_settle_or_402`, needing its own caplog pins to kill
  log-line mutants under the mutation gate; (iii) the §7 runbook does
  not need seller logs — the direct `/supported` probe, smoke exit
  evidence, and Basescan localize failures (401 = auth, unsupported
  kind, drained/insufficient CDP float). The human may override at the
  gate to include minimal reason logging; cost stated here so the
  override is informed (extra caplog test rows, §5 note).
- **D8 — `.env.example`.** *Recommend §3.5 block verbatim* (names only).
- **D9 — Live proof scope.** *Recommend §7*: operator authenticated
  `/supported` probe (verify-class, free, read-only) → seller restart
  with CDP env → Plan 40 smoke `--live` (0.01, seller-mediated) →
  Basescan + CDP counter check. Agents run **nothing** live; no CDP
  call from seller tests; `eip155:84532` + `exact` only (kind unchanged).

## 5. Offline test plan (supplement; frozen ACCs remain acceptance)

All offline: no network, no real `cdp` import on the paths under test
except C3's subprocess import-safety pin, no real key material
(sentinel strings only, never printed/committed). Coder owns
implementation + `apps/seller-api/tests/` rows; root-mirror rows go in
`tests/test_seller_hardening.py` (mutation, §6) reusing the existing
mirror pattern and the shared `FakeSyncFacilitatorClient`
(§1.5) — **no copied fake classes** (Plan 41 §4 duplication margin).

| # | Home | Pins |
|---|---|---|
| C1 | `apps/seller-api/tests/test_facilitator_adapter.py` (parametrized selection matrix) | Counting `cdp_config_factory` fake returns sentinel dict `{"url": CDP_URL, "create_headers": counting_callable}`; capturing `http_client_factory` records the config object. Rows: both CDP set → dict passed **by identity** (no key copy/drop; `create_headers` callable preserved, called 0× by adapter itself — per-request minting is the lib's, §1.2); both CDP set + `FACILITATOR_URL` set → CDP row wins, URL env unread for config; both CDP set + explicit `facilitator_url` arg → legacy `FacilitatorConfig(url=arg)`, CDP factory calls == 0; CDP absent + `FACILITATOR_URL` set → legacy config with env URL; CDP absent + nothing → lib default URL; whitespace-only CDP values → treated absent (legacy row); injected `client=` → both factories == 0 calls regardless of env. Laziness: factories == 0 before first `verify`, == 1 after two ops (cached) |
| C2 | adapter + `create_app` integration (TestClient) | Exactly-one-set (each direction): adapter construction + `create_app()` succeed, `/offers` → 200; first paid `verify` raises `ValueError` naming both vars; TestClient paid route → 402 (fail-closed shape), `PAYMENT-REQUIRED` body unchanged; legacy `FACILITATOR_URL` set simultaneously does **not** rescue (row 5 beats row 4 fallback) |
| C3 | import-safety (subprocess, Plan 40 T4 pattern) | Fresh interpreter: `import seller_api.main`, construct adapter/app, legacy-row verify with fake client → `"cdp"` not in `sys.modules`; CDP row with injected fake factory likewise never imports real `cdp` |
| C4 | mode-parametrized passthrough | With capturing factory + shared `FakeSyncFacilitatorClient`: CDP-selected adapter verify success/invalid (reason passthrough), settle success header + failure reason, undecodable ⇒ invalid without client call, client exception propagates — identical pins in both config modes (existing rows untouched; new rows run the same scripted client through the CDP selection path) |
| C5 | key hygiene (sentinels in env) | Sentinel ID/secret strings: absent from `repr(adapter)`, `str(exc)` on partial-env and factory-raising paths, captured logs/stdout/stderr; no attribute in `vars(adapter)` equals the sentinel or the config dict (factory-returned dict is not retained on `self`) |
| C6 | `create_app` seam regression | `create_app(facilitator=<fake port>)` + both CDP vars set → fake port serves (real adapter never built, factories n/a); `create_app(facilitator_url=X)` + CDP vars set → adapter `_url == X` legacy row (forwarding pin) |
| M* | `tests/test_seller_hardening.py` (root mirror) | C1 precedence rows + C2 partial-env rows mirrored as mutant-killing pins (§6); sentinel-absence row for the partial-env message |

If the human overrides D7 to include reason logging, add: caplog rows
asserting verify-invalid and settle-failure each emit exactly one record
carrying route + reason (never payload/proof/key sentinel), responses
byte-identical.

## 6. Mutation scope (hardender)

Repo mutation gate PASS required at hardender exit (ADR 0005). Named
killing tests (all root-mirror, §5 M*): both-present `and`→`or` mutant
(killed by whitespace/one-set C1 rows + C2); CDP-beats-`FACILITATOR_URL`
flip mutant (killed by C1 row 3-vs-4); explicit-arg-beats-CDP flip
mutant (killed by C1 row 2); partial-env raise→fallback mutant (killed
by C2, incl. no-rescue subcase); config-dict→URL-only mutant dropping
`create_headers` (killed by C1 identity assertion); eager-construction
mutant — factory called at `__init__` (killed by C1 laziness counts +
C3); error-message value-interpolation mutant (killed by C5 sentinel).
No mutation claim is made for SDK-internal JWT minting (vendor code,
outside the gate; live evidence is §7, human-run).

## 7. Runbook (human-run only; agents never execute live steps)

1. **Keys (human, CDP portal):** create/use a CDP API key scoped as
   narrowly as the portal allows for facilitator use; copy
   `CDP_API_KEY_ID` + `CDP_API_KEY_SECRET` **only** into the local
   `.env` / operator shell and the seller host process env. Never into
   chat, docs, PRs, or commits (names only everywhere else, §3.5).
2. **Authenticated `/supported` probe (operator-side, read-only, free):**
   with both vars exported in the operator shell, run the same builder
   production uses — no seller debug route exists (D3):
   `uv run python -c "from cdp.x402 import create_facilitator_config; from x402.http import HTTPFacilitatorClientSync; cfg = create_facilitator_config(); print(HTTPFacilitatorClientSync(cfg).get_supported())"`
   Expected: kinds include `{scheme: exact, network: eip155:84532}`.
   (Unauthenticated 401 is the known baseline, §1.3 — not a pass
   criterion. Print kinds only, never the config/headers.)
3. **Seller restart with CDP env:** restart the host seller process
   with `CDP_API_KEY_ID`/`CDP_API_KEY_SECRET` in its process env
   (code reads `os.getenv` — exported vars or the host's env file, not
   a committed `.env`). Recommendation: **unset `FACILITATOR_URL`** on
   this host (D1 precedence makes CDP win regardless; unsetting removes
   the confusion surface). Confirm `GET /offers` unchanged
   (currency/network/seller), and that a paid route without proof still
   returns the standard 402 (no auth attempt happens unpaid).
4. **Live smoke (Plan 40 §7 steps 3–4 verbatim, seller-mediated):**
   funded buyer wallet with ≥0.01 Base Sepolia USDC, `BUYER_PRIVATE_KEY`
   by name only in the local env, then
   `uv run python scripts/smoke_live_x402.py --live` — expected exit 0
   + `PAYMENT-RESPONSE` + Basescan tx (0.01, buyer→seller). The seller
   gate runs verify (free) before settle inside this path; no separate
   operator `/verify` probe is needed (it would require constructing a
   signed proof operator-side — the smoke already does, seller-mediated).
   Replay check: re-send the same signed retry ⇒ seller 402, no second
   settle. Any abort: diagnose from probe step 2 evidence + smoke output
   first (401/unsupported-kind/float), **not** seller logs (none today —
   D7 follow-on). Fail-closed 402 on genuine failure is correct
   behavior, not a pass. Check the CDP dashboard counter (1 onchain tx
   consumed of the 1,000/month free tier, §1.3).
5. **Rollback:** unset both CDP vars in the seller host env, restart →
   byte-identical legacy x402.org path (gates unaffected). Note honestly:
   while the x402.org drain persists (§1.4), rollback restores the
   *broken-live* state, not a working settle — it is a config revert,
   not a fix.
6. **Agents run nothing live in this slice:** no `/supported`, `/verify`,
   or `/settle` calls, no CDP key handling; gates are zero-network (§5).

## 8. Exit criteria

(1) Selection matrix C1 passes in full, legacy rows byte-identical
(existing adapter tests untouched and green without CDP env). (2)
Partial env fails closed (C2): paid 402, `/offers` 200, no fallback, no
value in any message. (3) Zero `cdp` import on legacy/injected paths
(C3); sentinel hygiene C5 holds. (4) Mutation + deps + lint/CRAP/
coverage + behavior gates PASS verbatim at hardender exit — scoped
green minimum; the pre-existing aggregate lint/complexity FAILs
(Plan 41 §1) may keep the full `/gates` exit at 1 and must be reported
as such, never quoted as slice failures or hidden. (5) QA clean-context
PASS on diff + raw gate output (incl. lock diff stat if D4 approved).
(6) Delivery only after QA PASS + gates: commit branch
`slice/cdp-facilitator`, push branch only, `gh` PR to `main`, no merge —
executed by the principal under explicit authorization (Plan 19 §1).
Settle is **proven** only when §7 step 4 produces a tx hash; no document
may quote this spec as live-working before then.

## 9. Out of scope & risks

**Out:** gate reason-logging (D7 follow-on slice — register
immediately after this slice lands; note Plan 40 §7.4's log claim is
inaccurate against current code), production KMS EIP-712 signer
(Plan 41 §3.4, unchanged), mainnet kinds or any `NETWORK` change
(`84532` only), CDP wallet APIs beyond `create_facilitator_config`,
seller debug/`/supported` route, CDP secret management beyond host env
(secret-manager embedding is a later infra decision), buyer/smoke-script
changes, `/offers` shape changes, root `pyproject.toml`, `packages/**`,
`infra/**`, `features/**`, agent-run live calls of any kind.

**Risks:**
1. **Dependency weight / lock churn** — `cdp-sdk` is a new, potentially
   heavy transitive tree against pinned `x402==2.31.0`; D4's
   stop-condition (conflict or unacceptable weight → loop back to
   human) is the mitigation. Lazy import (§3.3) bounds runtime cost on
   legacy paths, not install weight.
2. **Fallback confusion** — both `FACILITATOR_URL` and CDP vars set on a
   host: precedence (D1) makes CDP win; residual risk is operator
   surprise in the other direction (URL set *after* CDP keys, expecting
   URL to win). §7 step 3 (unset the URL) + §3.5 comments are the
   mitigation; the rule is test-pinned either way (C1).
3. **Silent-401 diagnosis without seller logs** — both-set-but-malformed
   secrets surface as propagated SDK/lib errors → 402 with no reason
   recorded (D7 gap). First-proof debugging leans on the §7 probes;
   accepted for this slice, tracked as the follow-on.
4. **JWT clock skew** — host/seller clock vs CDP acceptance windows;
   per-request minting (§1.2) keeps the exposure to instantaneous skew
   (NTP-disciplined hosts unaffected). No adapter-side mitigation exists
   or is needed.
5. **Free-tier counter** — 1,000 onchain facilitator txs/month free,
   verify free (§1.3); smoke consumes 1. Post-tier billing behavior is
   CDP-account territory, out of scope; runbook checks the counter.
6. **CDP account scoping / key blast radius** — a facilitator API secret
   is bearer auth against the human's CDP account/float. Least-privilege
   key creation (§7 step 1), host-env-only custody, rotation = portal +
   restart. Treat exactly like a private key despite the different name;
   the smoke script's `RAW_KEY_ENVS` rules do **not** cover CDP names
   (§3.3) because the script never uses them.
7. **Testnet-only kind** — `eip155:84532` + `exact` only; CDP mainnet
   support is not enabled, advertised, or tested by this slice.
8. **Rollback illusion** — unsetting CDP vars restores the drained
   x402.org path (§7 step 5): config-safe, live-broken until x402.org
   refloats or CDP is re-enabled.

## 10. Handoff

```
goal: docs/plans/42-cdp-facilitator.md ONLY (this working spec);
  no code, no features edits, no tests, no live calls
acceptance: none applied — zero-delta frozen disposition drafted in §2
  for human acknowledgment (D6); seller ACCs unaffected by construction
diff: this plan file only (slice implementation after human gate)
gates: none run (spec-only); evidence was read-only source reads
  (seller main.py/tests, pinned .venv x402 facilitator_client_base,
  pyproject/.env.example, CDP facts per principal probe 2026-12-12)
loops: 1 (initial spec)
pending: human gate on (i) D1 precedence incl. partial-env fail-closed,
  (ii) D4 cdp-sdk dependency + uv.lock regen exception (stop-condition
  included), (iii) D6 zero-delta acknowledgment, (iv) D7 logging
  exclusion (follow-on registration) or override to include;
  D2/D3/D5/D8/D9 as recommended in §4
next (not in slice): reason-logging follow-on (D7); Plan 40 §7 live
  proof then runs against CDP per §7 above
risks: SDK weight/lock conflict; fallback confusion (both envs set);
  silent-401 without seller logs; JWT clock skew; free-tier counter;
  CDP key scoping; rollback restores drained x402.org, not a fix
```
