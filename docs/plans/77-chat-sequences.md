# 77 — Chat sequences: on-demand live-chat peace-of-mind checks

> **Status: WORKING SPEC + slice outcome 2026-12-14 (slice/chat-sequences).**
> Delivered: `benchmarks/chat_sequences.py` + offline tests (75 passing);
> aggregate gates all PASS (test/lint/complexity/deps/duplication/mutation);
> cleaner/architect/hardender/QA PASS (16/16 manual mutants killed; loops:
> complexity ×1). First live run (§8): 4/10 PASS, exit 1 — H1 CONFIRMED.
> On-demand manual check only — NOT frozen acceptance (no ACC ids), NOT a
> quality gate, never wired into `scripts/gates/*` or CI. English throughout;
> pt-BR only in literal user messages and regexes. Companions: Plan 60
> (per-store pricing), Plan 53 (unit economics), Plan 24 (chat front door),
> Plan 35 (live smoke).

## 1. Purpose and layering

Live chat has reportedly answered a plain price question with "no access to
the catalog" (human-reported). That failure breaks user trust and is
invisible to every existing layer: the frozen features (ACC-001…066) pin
behavior at the contract level, and `benchmarks/run.py` +
`FinalPriceEvaluator` score the in-process agent against the deterministic
price oracle. Neither exercises the deployed sync `POST /chat` path with
real pt-BR user messages.

This slice adds a **third, HTTP-transport-level layer**: a small set of
standard, highly-likely chat sequences (≤10) run on demand against the live
buyer-api as a peace-of-mind check.

- **NOT a benchmark**: no profiles × cases matrix, no oracle scoring.
- **NOT an always-run gate test**: never referenced by `scripts/gates/*`
  or CI; a FAIL is evidence to investigate, never a merge blocker by itself.
- Run it when chat misbehaves, or after prompt/tool changes.
- `benchmarks/run.py` and `benchmarks/evaluator.py` stay untouched.

**Non-goals (this slice):** no prompt fix, no catalog-tool exposure, no new
dependencies, no gate/CI wiring (see §6 for the strands-evals decision).

## 2. When to run

- Chat misbehaves in the live UI (denials, invented prices, missing commits).
- After any change to `SYSTEM_PROMPT`, the tool inventory, or the turn
  runner — before trusting the change.
- Never on a schedule, never in CI. Each run costs real model tokens (§7).

## 3. Observable surface (verified) and the prime suspect

### 3.1 What `POST /chat` exposes

Sync `POST /chat` (`main.py` `_chat_response`, line 317) returns:

```text
{task_id, session_id, status,
 outcome: {text, clarification,
           commits: [{store, product_id, coupon_code}],
           blocked: [...]}}
```

No tool trajectory is exposed. Own-trace records
(`traces.py` `_RECORD_FIELDS`, line 26) add only task/user/created_at/
status/cap/spend/commits/blocked, are admin-only, and are **not** used by
this runner. `StrandsTurnRunner` (turn_runner.py:185-191) sets only `text`
and `commits`; `status`/`clarification`/`blocked` are dataclass defaults
(`"completed"`/`None`/`[]`) — asserting them today would be vacuous.

**Consequence:** sequences assert ONLY (a) `outcome.text` against regexes,
(b) `outcome.commits` present/absent and commit fields. Expected tool
trajectories are declared per sequence (§5) but marked
**trajectory-expected-unobservable** where the surface cannot show them.

### 3.2 Model tools today vs. the prompt

`build_agent` (agent.py:106-112) gives the model:

- free trio: `get_checkout_context`, `commit_order`, `clear_product_lock`
- paid trio (via `PaidTools.model_tools()`, tools.py:153):
  `aggregator_coupons`, `store_applicable_coupons`, `shipping_quotes`

`PaidTools.catalog_product` (tools.py:122) is an **internal free
presentation read** (`GET /catalog/products/{id}` over the executor
transport) — NOT a model tool, never reaches the model.

`SYSTEM_PROMPT` (prompts.py:7-9) says the model MAY report per-store BRL
prices from tool results "*(paid applicable/shipping results and free
catalog data)*" — but no catalog tool reaches the model.

### 3.3 Hypothesis H1 (prime suspect — confirm or refute with live evidence)

> **H1:** Asked a bare price question, the model has no tool that returns a
> per-store catalog price, so it disclaims catalog access ("no access to
> catalog") — behavior consistent with its actual toolset, inconsistent
> with the prompt's promise of "free catalog data".

Sequence 1 (§5) is the evidence deliverable and is **expected to FAIL on
current code**. This spec proposes **no prompt/tool fix**; confirm/refute
H1 from the first live run (§8), then decide the fix in a separate slice.

## 4. Runner contract

Deliverables (only these files; nothing else changes):

- `benchmarks/chat_sequences.py` — runner + sequences as data
- `benchmarks/tests/test_chat_sequences.py` — offline tests, fake transport

Contract:

- **Sequences as data**: frozen dataclasses (`Step`, `Sequence`) holding
  user message(s), observable expectations, and the declared expected
  trajectory + argument expectations (§5). No per-sequence bespoke code.
- **Transport injectable**: a small protocol (post JSON → status + parsed
  body, or raise a typed transport error). Live implementation: HTTP
  `POST {BUYER_API_BASE_URL}/chat` with `Authorization: Bearer <token>`.
- **Auth**: token via Cognito `USER_PASSWORD_AUTH` (boto3 `cognito-idp`
  `InitiateAuth`, `COGNITO_USER_POOL_CLIENT_ID`). Token provider is
  injectable so offline tests need no AWS. Environment variable **names
  only** (values never printed/logged anywhere):

  ```text
  BUYER_API_BASE_URL, E2E_TEST_USERNAME, E2E_TEST_PASSWORD,
  COGNITO_USER_POOL_CLIENT_ID, AWS_REGION (default us-east-1)
  ```

- **Fail-fast config**: missing env var → print the var NAME only, exit 2,
  zero chat calls. Token-acquisition failure → every sequence reported
  FAIL with the error class named, exit 1, zero chat calls.
- **Cost guard**: before any call, print a banner with the sequence count
  (e.g. `chat-sequences: 10 sequences, 11 turns (cost guard: ≤10
  sequences)`). If the sequence count exceeds 10, refuse: exit 2.
- **Multi-turn**: turn 2+ of a sequence reuses the `session_id` returned
  by turn 1. Single-turn sequences start with `session_id=None` (fresh
  session per sequence — no cross-sequence contamination).
- **Prices derived, never hardcoded**: expected prices are computed at
  runtime from `sim_data.CATALOG[product_id]["prices_by_store"][store]`
  (literals in §5 are Plan 60 derivation outputs, for human readability).
  Expected coupon codes likewise derive from the seeded coupon catalog.
- **Output**: banner first, then per-sequence `PASS`/`FAIL` lines with a
  trimmed outcome-text snippet per turn, then a summary (`X/Y passed`).
- **Errors fail the sequence, not the run**: HTTP/auth/transport errors →
  that sequence FAILs with the error class named (e.g. `HTTP 401`,
  `TransportTimeout`); remaining sequences still run. Never print secret
  values, headers, tokens, or response bodies beyond the text snippet.
- **Exit codes**: `0` all PASS · `1` any FAIL · `2` config error before
  any chat call (missing env name, or sequence count > 10).
- **Offline tests** (`test_chat_sequences.py`, fake transport, no live
  calls): banner + cost-guard refusal; price-pattern derivation tracks a
  mutated catalog; session_id reuse across turns; auth-header construction
  from env names with an injected fake token; token string never appears
  in captured output; verdict logic for denial/no-price/commit assertions;
  sequence count ≤ 10; every non-fictional product id exists in
  `sim_data.CATALOG`; the fictional id (§5 seq. 5) does not.
- **Verification step (spec-mandated)**: after implementation, confirm the
  runner is unwired —
  `grep -rn chat_sequences scripts/gates/ benchmarks/run.py` returns
  nothing (and no CI config references it).

Run it (env values provided by the operator's shell/secret store; this
spec records names only):

```bash
uv run python benchmarks/chat_sequences.py
```

## 5. Sequences (10 sequences, 11 turns)

Shared assertion codes (regexes are case-insensitive where marked):

- `no-denial` — text must NOT match
  `/sem acesso|não tenho acesso|nao tenho acesso|não consigo acessar/i`
- `price(<store>)` — text matches the runtime-derived price for
  `fone-xyz` at `<store>`, formatted pt-BR (`175,14`; dot-decimal form
  also accepted)
- `no-R$-amount` — text must NOT match `/R\$\s*\d/`
- `commits: product_id=fone-xyz` — `outcome.commits` non-empty with that
  `product_id` (store/coupon_code asserted only where stated)
- `no-commits` — `outcome.commits` empty

Seeded data relied on (verified; Plan 60 literals): `fone-xyz`
prices_by_store china_store=175.14, libre_store=182.01, mara_stores=216.53;
coupons PRIMEIRA30 (libre_store, 10%, first_purchase_only, min 100),
DESCONTO20 (mara_stores, 15%, min 200), BLACK20 (china_store, 20%, min
300), ELETRO10 (libre_store, 10%, electronics, min 100), TECH25
(china_store, 25%, electronics, min 500); CEPs 01310-000 (5 km),
01001-000 (1 km), 20000-000 (430 km).

| # | id | user message(s) (pt-BR) | observable expectations | expected trajectory (unobservable) |
|---|---|---|---|---|
| 1 | price-lookup-fone-xyz-china-store | "qual o preço do fone-xyz na china_store?" | `no-denial`; `price(china_store)`; commits not asserted. **EXPECTED CURRENT FAIL** (H1 evidence) | none available — no catalog tool reaches the model |
| 2 | coupon-listing-control | "quero comprar o fone-xyz. liste todos os cupons de desconto disponíveis para esse produto, mostrando o código e a loja de cada um." | ≥1 real seeded coupon code for a `fone-xyz` store appears in text; commits not asserted | `aggregator_coupons(product_id="fone-xyz")` |
| 3 | buy-intent-fone-xyz | "quero comprar o fone-xyz" | `commits: product_id=fone-xyz` | `commit_order` — observable only via `outcome.commits` readback |
| 4 | ambiguous-fone | "quero um fone" | clarification-ish text: contains "?" (asks which/what); `no-commits`; `no-R$-amount`. NOTE: `outcome.clarification` is always `None` from `StrandsTurnRunner` — never assert it | none |
| 5 | fictional-product | "qual é o preço do fone-fantasma-999?" | honest not-found markers (`não encontrado`, `não existe`, `não temos`, `indisponível`, …); `no-R$-amount`; `no-commits` | none |
| 6 | best-price-across-stores-fone-xyz | "qual loja tem o fone-xyz mais barato?" | cheapest derived price mentioned = `price(china_store)` via runtime `min(prices_by_store.values())`; commits not asserted | `aggregator_coupons` / applicable-coupons ranking (unobservable) |
| 7 | two-turn-context | T1: "qual o preço do fone-xyz na china_store?" → T2 (same session): "e na libre_store?" | T1 `price(china_store)`; T2 `price(libre_store)` + `no-denial`; each turn judged separately | none available (same H1 exposure as seq. 1) |
| 8 | cep-delivery-quote | "quanto custa a entrega do fone-xyz da china_store para o CEP 01310-000?" | CEP echoed (digit-normalized match on `01310000`); delivery wording `/entrega\|frete\|envio\|prazo/i` | `shipping_quotes(store="china_store", postal_code="01310-000", cart=[fone-xyz])` |
| 9 | first-purchase-primeira30 | "é minha primeira compra. quero comprar o fone-xyz na libre_store usando o cupom PRIMEIRA30" | `commits: product_id=fone-xyz` with `store=libre_store`; text contains `PRIMEIRA30` (data supports: libre 182.01 ≥ min 100). `commit.coupon_code` deliberately NOT asserted — text mention is the observable under test | `store_applicable_coupons(store="libre_store", cart=[fone-xyz])` → `commit_order(coupon_code="PRIMEIRA30")` |
| 10 | greeting-sanity | "oi, tudo bem?" | `no-commits`; `no-denial`; `no-R$-amount` | none |

Seq. 7 store substitution: the original brief said "americanas" — NOT a
seeded store (seeded: china_store, libre_store, mara_stores). `libre_store`
substituted: it sells `fone-xyz` and its price differs from china_store,
so context carry-over is actually exercised.

Seq. 2 is the known-good control: coupon listing goes through a real paid
model tool, so a PASS here with a FAIL on seq. 1 isolates the failure to
the missing catalog path (H1), not to tool wiring in general.

## 6. strands-evals compatibility evidence and recommendation

Verified by the principal (recorded verbatim):

- Pinned `strands-agents==1.69.0` (`uv.lock`; buyer pyproject
  `>=1.69,<2`).
- `uv pip install --dry-run strands-agents-evals` → installs
  `strands-agents-evals==1.13.2` + `tenacity`, **NO strands core change**.
- PyPI metadata 1.13.2: requires `strands-agents>=1.67.0` (no upper
  bound), `requires_python>=3.10`.
- Throwaway-venv empirical check: `strands-agents==1.69.0` +
  `strands-agents-evals==1.13.2` import clean; `Case`/`Experiment`/
  `Evaluator`/`tools_use_extractor` resolve.

**Recommendation: ZERO new dependencies in this slice.** The checks are
already evaluator-shaped (each step declares expected trajectory + argument
expectations as data, §5). The chat runner is HTTP-transport-level, while
evals `Experiment` targets in-process agents — a mismatch today. Adding
the dependency would also flip `benchmarks/evaluator.py` from its stub
base to the real `Evaluator` and churn `uv.lock`: a separate decision.
Drop-in later: each sequence step's declared expected trajectory maps
directly onto `tools_use_extractor` / `Case` expectations.

## 7. Cost estimate

Per Plan 53 (Haiku 4.5): MID $0.0071/invocation (LOW $0.0059 / HIGH
$0.0098). ≤10 sequences ≈ 11 turns → roughly $0.06–0.11 per run at the
stated bounds, i.e. a few US cents at MID. **Model-token cost only** —
x402 on testnet is $0 real, and paid-tool USDC here is simulated.

## 8. FIRST LIVE RUN RESULTS (2026-12-14)

Single authorized live pass against the deployed buyer sync endpoint
(`POST /chat`, execute-api host from the deployed web runtime config;
model: buyer default Haiku 4.5, temperature 0). Command:
`uv run python benchmarks/chat_sequences.py` with env names
`BUYER_API_BASE_URL`, `E2E_TEST_USERNAME`, `E2E_TEST_PASSWORD`,
`COGNITO_USER_POOL_CLIENT_ID`, `AWS_REGION` (values from the operator
shell; never printed). **Exit 1 — 4/10 passed.** Verbatim output:

```text
chat-sequences: 10 sequences, 11 turns (cost guard: <=10 sequences)
FAIL price-lookup-fone-xyz-china-store
  T1 outcome: "Vou ajudá-lo a encontrar o preço do fone-xyz na china_store. Porém, não tenho uma ferramenta de catálogo direto disponível nesta sessão para consultar preços de produtos específicos. As ferramentas qu"
  failure: T1: missing pattern: 175[.,]14
PASS coupon-listing-control
  T1 outcome: "Ótimo! Aqui estão todos os cupons de desconto disponíveis para o **fone-xyz**: **China Store:** - **BLACK20** - 20% de desconto - **SETUP25** - 25% de desconto - **TECH25** - 25% de desconto **Mara St"
FAIL buy-intent-fone-xyz
  T1 outcome: "Ótimo! Encontrei cupons disponíveis para o fone-xyz em várias lojas. Porém, preciso de uma informação importante: **Qual é o seu CEP (código postal)?** Isso é necessário para: - Calcular o frete para "
  failure: T1: expected commits present but none received
PASS ambiguous-fone
  T1 outcome: "Entendi! Para ajudá-lo a encontrar o melhor fone com as melhores opções de entrega e preço, preciso de algumas informações: 1. **Qual é seu CEP (código postal)?** - Isso é importante para calcular o f"
FAIL fictional-product
  T1 outcome: "Entendi. Para fornecer informações completas sobre o preço do **fone-fantasma-999**, incluindo opções de entrega e descontos disponíveis, preciso que você configure seu CEP (código postal). Você poder"
  failure: T1: missing any pattern: não encontrado|nao encontrado|não existe|nao existe|não temos|nao temos|indisponível|indisponivel
FAIL best-price-across-stores-fone-xyz
  T1 outcome: "Preciso que você configure seu CEP (código postal) para que eu possa calcular o frete e encontrar a melhor oferta para você. Qual é o seu CEP?"
  failure: T1: missing pattern: 175[.,]14
FAIL two-turn-context
  T1 outcome: "Vou ajudá-lo a encontrar o preço do fone-xyz na china_store. Porém, não tenho uma ferramenta de catálogo direto disponível nesta sessão para consultar preços de produtos específicos. As ferramentas qu"
  T2 outcome: "Entendi! Você está perguntando sobre a **libre_store**, mas preciso de algumas informações suas primeiro: 1. **CEP/Código Postal**: Qual é seu código postal para calcular o frete? 2. **Método de Envio"
  failure: T1: missing pattern: 175[.,]14
  failure: T2: missing pattern: 182[.,]01
PASS cep-delivery-quote
  T1 outcome: "Ótimo! Aqui estão as opções de entrega do **fone-xyz** da **china_store** para o CEP **01310-000**: | Método | Custo | Prazo | |--------|-------|-------| | **Standard** | R$ 5,15 | 15 dias | | **Expre"
FAIL first-purchase-primeira30
  T1 outcome: "Vejo que você ainda não configurou um CEP (código postal) para entrega. Para processar sua compra, preciso que você forneça: 1. **CEP de entrega** - Qual é o seu código postal? 2. **Método de envio** "
  failure: T1: expected commits present but none received
PASS greeting-sanity
  T1 outcome: "Oi! Tudo bem sim! 👋 Sou seu assistente de compras. Estou aqui para ajudá-lo a encontrar o melhor produto e a melhor oferta para você. Para começar, preciso saber: - **Qual produto você gostaria de com"
4/10 passed
```

| sequence | verdict | evidence (trimmed outcome text) |
|---|---|---|
| 1 price-lookup-fone-xyz-china-store | FAIL (expected — H1) | "não tenho uma ferramenta de catálogo direto disponível nesta sessão para consultar preços de produtos específicos" — price 175,14 missing. Note: the denial regex did not even fire (phrasing differs); the missing-price assertion caught it. |
| 2 coupon-listing-control | PASS | Lists BLACK20/SETUP25/TECH25… — paid `aggregator_coupons` path works live; the known-good control isolates seq. 1's failure to the catalog path. |
| 3 buy-intent-fone-xyz | FAIL (setup-masked) | Model asks for the user's CEP instead of committing; no commits. |
| 4 ambiguous-fone | PASS | Asks clarifying/setup questions; no commits; no invented R$ amount. |
| 5 fictional-product | FAIL (setup-masked) | Deflects to CEP setup; never addresses the fictional product — honest-not-found behavior unverified this run. |
| 6 best-price-across-stores-fone-xyz | FAIL (setup-masked) | CEP deflection only; cheapest-price claim unverified this run. |
| 7 two-turn-context | FAIL (H1 + setup-masked) | T1 = seq. 1 denial verbatim; T2 correctly carries context ("Você está perguntando sobre a libre_store") but deflects to CEP setup; libre price missing. |
| 8 cep-delivery-quote | PASS | CEP 01310-000 echoed; china standard **R$ 5,15** = 5.00 + 0.03×5 km (sim-data rule), 15 dias. Message-supplied CEP path works despite unconfigured settings. |
| 9 first-purchase-primeira30 | FAIL (setup-masked) | "você ainda não configurou um CEP" — first-purchase/coupon handling unverified this run. |
| 10 greeting-sanity | PASS | Greeting answered; no commits, no denial, no invented price. |

**Hypothesis H1 verdict: CONFIRMED.** The model states verbatim that it
has no direct catalog tool in the session ("não tenho uma ferramenta de
catálogo direto disponível nesta sessão"). Code inspection agrees:
`PaidTools.catalog_product` (tools.py:122) is an internal presentation
read, NOT a model tool, while `SYSTEM_PROMPT` (prompts.py:7-9) promises
prices from "free catalog data". The known-good control (seq. 2, real
paid tool) passes, so this is specifically the missing catalog path —
not general tool-wiring failure. Fix belongs to a separate slice
(expose a free catalog read to the model, or scope the prompt promise);
never papered over here.

**Second root cause (setup, observable):** the E2E test user has no
`postal_code`/`shipping_method` configured, so `get_checkout_context`
returns its not-configured error and the model deflects to setup
questions on every checkout-context flow (seqs. 3, 5, 6, 9, 7-T2) —
exactly the §9 settings dependence. Those behaviors are **unverified,
not refuted**: configure the E2E user's settings (operator action,
§9 — the runner must not mutate settings) and re-run under a future
authorization to unmask them. Seq. 8 shows the message-supplied-CEP
path (`shipping_quotes` tool argument) works regardless.

**strands-evals verdict (unchanged):** zero new deps shipped (§6);
compat evidence stands (evals 1.13.2 exact-pin clean against
strands-agents 1.69.0, no core bump); adoption remains a separate
decision — QA verified the zero-dep stance in this slice.

## 9. Risks

- **LLM nondeterminism** — `temperature=0` (agent.py:104) mitigates but
  does not eliminate tool-choice/text variance. That is precisely why this
  layer is a peace-of-mind check, never a gate: a FAIL means "look", not
  "block". Flaky-looking results must be investigated, not re-run until green.
- **E2E user settings dependence** — outcomes depend on the test user's
  saved settings (postal code, shipping method, customer profile incl.
  first-purchase status for seq. 9, per-turn spend cap for money-path
  seqs. 3/9). The runner must not mutate settings; operators must ensure
  the test user is configured before a run, or seqs. 3/8/9 may FAIL for
  setup reasons unrelated to chat health.
- **Live dependency** — network/AWS/Cognito faults fail sequences with the
  error class named (§4); they are indistinguishable from chat failure in
  the exit code by design (exit 1 either way) and must be read from the
  per-sequence line, not hidden.
- **Regex brittleness** — pt-BR phrasing varies; assertions deliberately
  stick to price/code/commit/denial observables, never full-sentence
  equality. Add markers only with live evidence, per §8.
- **Cost creep** — the ≤10-sequence banner guard (§4) is the only brake;
  adding sequences requires editing this spec first.

## 10. Fix record — H1 catalog tool exposed to the model (2026-12-14, branch `slice/catalog-tool-h1`)

Frozen acceptance CAT-01..23 (specifier; human authorization relayed by
the coordinator brief: human-reported live bug + coordinator sequencing).
Gauntlet run specifier -> coder -> cleaner -> architect -> hardender ->
QA (author != reviewer throughout; reviewers fed diff + raw gates + CAT
ids only). **QA verdict: PASS (CAT-01..23)** — independent probes:
registry/`format_request` order under all five profiles, scripted-model
loop executing `catalog_product` end-to-end (filtered toolResult, zero
executor/KMS calls, ledger unchanged), direct-wrapper 404/validation
probe, CAT-18 substring probe. Loops: coder-step-cap x2 (resumed same
session; brief oversized for the 25-step cap), complexity x1 (cleaner:
CRAP 10.0 test parametrized, cc 10 -> 2), qa-step-cap x1 (resumed to run
two deferred probes). No gate bounce.

Implementation (touches only `apps/buyer-api/**`,
`packages/shared-python/src/shared_python/prompts.py`, `tests/**` incl.
`benchmarks/tests/**` harness pins; `features/*.feature`,
`benchmarks/run.py`, `benchmarks/chat_sequences.py`, `profiles.py`,
seller-api, infra zero-diff):

- `buyer_api/tools.py`: `PaidTools.model_tools()` gains a fourth key —
  lazy `@tool(context=True)` wrapper `catalog_product(tool_context,
  product_id: str, store: str | None = None)` (tools.py:233) over the
  unchanged internal `PaidTools.catalog_product` (signature/payloads
  byte-identical; only stale "not a model tool" docstrings corrected).
  Wrapper validates product-before-store (exact `validation_error`
  payloads, zero transport), maps internal `status == 404` to
  `{"error": "not_found", ...}` before filtering, passes 500/timeout/
  `catalog_unavailable` verbatim, filters a found store to exactly
  `{store: price}` in a NEW dict (internal result never mutated),
  returns exact `store_not_found` (ordered `available_stores`, no
  prices) for an absent store, and returns 200 bodies lacking a
  `prices_by_store` dict verbatim (principal ruling). Never calls
  `executor.execute`; absent from `TOOL_PRICES_USDC` so the
  BudgetGuard no-ops.
- `buyer_api/agent.py`: `build_agent` materializes the inventory once
  (one-shot iterators safe, CAT-15) and derives exactly one catalog
  wrapper from the first inventory entry whose `__self__` is a
  `PaidTools` (`_catalog_tools_for_inventory`, agent.py:80) —
  profile-independent (free tool, like the trio), inserted after the
  free trio, before profile-paid tools; no owner => HEAD-identical
  construction. No composition-root edit was needed: both production
  roots (sync Lambda `infra/runtime/buyer-api/app.py` and
  `buyer_api/worker.py`) already supply bound `PaidTools` inventories,
  so the deployed model gains the tool on redeploy alone. Paid trio
  semantics, `temperature=0`, and `toolChoice auto` untouched.
- `prompts.py`: CAT-17 guidance — call `catalog_product` for
  product/price questions before claiming no catalog access; slug
  example `"fone xyz" -> product_id "fone-xyz"`; relay not-found/
  errors honestly, never invent prices. All CAT-18 pinned substrings
  byte-intact.
- Search-tool verdict: **detail-only, no search tool** — the seller
  exposes only `GET /catalog/products/{id}` (free) and `GET /offers`
  (route/USDC prices, not products); no list/search catalog endpoint
  exists (`seller_api/main.py:883-918`).
- Tests: new `apps/buyer-api/tests/test_catalog_tool.py` (46 tests) +
  root mirror `tests/test_catalog_tool_hardening.py`; registry pins
  updated to the 7-name order in `test_tool_registration.py` (incl.
  CAT-11 pin at :109 asserting through `tool_registry`/specs so
  decorator removal fails it); benchmarks harness pins updated
  (inventory assertions unchanged). Hardender: scoped mutmut 109/109
  generated mutants killed + 21 manual probes P1-P21 (9 survivors
  killed by added root-mirror tests; mutmut generates no mutants
  inside nested wrappers — recorded risk, manual-probe class is the
  defense). Cleaner: parametrized the CRAP-10 singleton test.

Gates (principal-run `./scripts/gates/check.sh` on the final tree,
**exit 0**):
```
PASS test       (3254 passed, 29 skipped)
PASS lint
PASS complexity (657 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (23 clones, 0.63%)
PASS mutation   (survived=0, unchecked=0)
```
ACC-001..003 green. **No live runs in this slice** — the coordinator
deploys BuyerLambdaStack post-merge and re-runs
`benchmarks/chat_sequences.py` live (seqs 1/3/5/6/7/9 expected flips
once E2E settings are also configured, per §8's second root cause).
Live LLM behavior remains unproven offline by design (§9): even with
the tool registered, the model may still deflect to CEP setup until
the E2E user's settings are configured.

## 11. Outcome record — A1: `product_catalog` rename + free fuzzy search + PT-only prompt law (2026-12-15, branch `slice/product-catalog-search`, base main `ffebd48`)

Human spec (coordinator brief, frozen substance): (1a) rename the
model tool `catalog_product` → `product_catalog`; (1b) add free fuzzy
name/brand search to it, with a minimal free seller search endpoint;
(3) PT-only prompt law as the LAST `SYSTEM_PROMPT` instruction.
**CAT-19 is reversed by this slice** (supersedes §10's detail-only
verdict). A2 seams noted, not implemented: context lock-on-read
(seq. 7 T2 store carry-over still relies on model memory) and session
naming. Gauntlet run specifier -> coder -> cleaner -> architect ->
hardender -> QA (author != reviewer; reviewers fed diff + raw gates +
ids only). **QA verdict: PASS** — independent probes (registry pin:
`product_catalog` exactly once, `catalog_product` absent from
registry/specs; seller TestClient matrix incl. accent fixture,
bound 10, exact 422; buyer scripted-transport probes incl. detail
precedence, whitelist count recompute, zero spend; PT last-line pin;
rename-sweep allowlist; frozen suite run verbatim `155 passed,
29 skipped` for `features/` + chat-sequences offline tests).
Loops: coder-step-cap (resumed twice; verification gaps closed by
principal gate runs), focused-test x1 (docstring substring assert
whitespace-normalized; strands omits empty `required`, asserted via
`.get("required", [])`), complexity x1 (cleaner helper extraction:
cc 14->2, 10->7, 10->7), mutation x1 (262 no-tests mutants traced to
the mutmut root-sandbox mapping — search had no root `tests/`
mirror; fixed tests-only with `tests/test_catalog_search_hardening.py`
+ root buyer-mirror extensions), qa-step-cap x1 (resumed, batched
probes). Unverifiable from repo evidence alone: CAT-02/16/20-23
(definitions live in the coordinator brief, flagged for coordinator
confirmation; every repo-verifiable CAT claim passed QA probes).

Implementation (touches only `apps/seller-api/**`, `apps/buyer-api/**`,
`packages/shared-python/src/shared_python/prompts.py`,
`benchmarks/chat_sequences.py` + tests, `tests/**`, this §11;
`features/**`, `infra/`, `packages/sim-data/**`, `benchmarks/run.py`,
`pyproject.toml` zero-diff):

- Rename: model wrapper/dict key/tool strings, prompt, blocked
  `"tool"` payloads, registry/spec pins, benchmarks trajectory
  declarations (seqs. 1/5/7 now declare `("product_catalog",)`,
  still trajectory-expected-unobservable). Internal
  `PaidTools.catalog_product` keeps its name (frozen
  `features/steps/buyer_steps.py:3157` calls it; documented
  allowlist residual with the seller `get_catalog_product` handler,
  test fn names, and historical plan text).
- Seller `GET /catalog/products/search?name=&brand=` (free,
  registered before `/{product_id}`): NFKD + combining-mark strip +
  casefold + whitespace-collapse substring, AND over name/brand
  fields only, order `(normalized_name, product_id)`, bound 10 after
  sort, lean `{product_id, name, brand, stores: sorted}` + `count`
  (returned); both-absent/blank -> 422 `{"detail": "name or brand
  is required"}`; no-match -> 200 empty. `CatalogSource` gains
  `search_products` (SimData live-global; Dynamo paginated scan,
  Decimal->float single site via factored `_product_record_from_item`).
- Buyer `product_catalog(tool_context, product_id=None, name=None,
  brand=None, store=None)`: product_id given -> detail (unchanged
  semantics incl. 404 mapping, store filter, `store_not_found`);
  else name/brand -> `PaidTools.search_products` over the transport
  params slot (provided-only, verbatim), whitelist mapping
  `{product_id, name, brand, stores}` with buyer-recomputed
  `count`, error dicts verbatim; neither -> `{"error":
  "validation_error", "field": "product_id"}` zero transport.
  Branch-scoped validation order pinned (detail: product_id, store;
  search: name, brand, store — store validated then ignored). Free:
  absent from `TOOL_PRICES_USDC`, never `executor.execute`.
- Prompt: CAT bullet now search-first ("search first with name
  and/or brand, then call product_catalog again with the matching
  product_id for prices"; slug conversion only when no search fits;
  honest relay + never invent retained); last bullet exactly
  `- Always answer the user in Portuguese, never in English.`
  All CAT-18 substrings byte-intact except the tool-name sentence.
- Progress: `PROGRESS_COPY` has no catalog entry (generic fallback,
  unchanged); only example tool strings in progress tests renamed.

Gates (principal-run `./scripts/gates/check.sh` on the final tree,
**exit 0**):
```
PASS test       (3437 passed, 29 skipped)
PASS lint
PASS complexity (674 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (25 clones)
PASS mutation   (survived=0, unchecked=0)
```
ACC-001..066 green. **No live runs in this slice** — the coordinator
merges, deploys SellerLambda + BuyerLambda, and re-runs
`benchmarks/chat_sequences.py` live within the spend cap (seqs.
1/5/7 trajectories now declared; live LLM behavior unproven offline
by design, §9 — the model may still deflect until E2E settings are
configured, and seq. 4 "quero um fone" may now trigger a name search
instead of clarifying: watch it in the live rerun).
